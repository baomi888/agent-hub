"use client";

import Link from "next/link";
import { useEffect, useState, useSyncExternalStore, type FormEvent } from "react";
import { AuthLoading } from "@/components/boot/BootSplash";
import AuthGate from "@/components/AuthGate";
import DownloadQR from "@/components/DownloadQR";
import { useAuth } from "@/lib/hooks/useAuth";
import { parseInvite } from "@/lib/activityLinks";
import { request, type ApiStatusError } from "@/lib/api";
import styles from "../../activities/[aid]/activity.module.css";

type Space = { id: string; name: string; role: string; status: string };
type Invitation = { id: string; code: string; expires_at: number };
const expiry = (seconds: number) => new Date(seconds * 1000).toLocaleString("zh-CN");
function subscribe(change: () => void) {
  window.addEventListener("hashchange", change);
  return () => window.removeEventListener("hashchange", change);
}

export default function Page() {
  const auth = useAuth();
  const hash = useSyncExternalStore(
    subscribe,
    () => location.hash,
    () => "",
  );
  const invite = parseInvite(hash);
  if (auth.loading) return <AuthLoading />;
  if (!auth.me)
    return (
      <AuthGate allowSignup={auth.allowSignup} onLogin={auth.login} onRegister={auth.register} backHref="/" />
    );
  return (
    <main className={styles.page}>
      <article key={auth.me.user.id + hash}>
        <header>
          <Link href="/">知穗</Link>
          <Link href="/settings">设置</Link>
        </header>
        <h1>{hash ? "加入空间" : "空间邀请"}</h1>
        {!hash ? (
          <CreateInvite />
        ) : invite ? (
          <Join {...invite} />
        ) : (
          <p role="alert">邀请链接无效，请联系管理员。</p>
        )}
      </article>
    </main>
  );
}

function CreateInvite() {
  const [spaces, setSpaces] = useState<Space[]>();
  const [duration, setDuration] = useState("24");
  const [issued, setIssued] = useState<Invitation & { space: string; name: string }>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    request<Space[]>("/api/spaces")
      .then((rows) => setSpaces(rows.filter((s) => s.status === "active" && s.role === "admin")))
      .catch(() => setError("空间加载失败，请刷新重试。"));
  }, []);
  useEffect(() => {
    if (!issued) return;
    const timer = setTimeout(
      () => {
        setIssued(undefined);
        setError("二维码已过期，请重新生成。");
      },
      issued.expires_at * 1000 - Date.now(),
    );
    return () => clearTimeout(timer);
  }, [issued]);
  async function issue(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const fields = new FormData(event.currentTarget);
    const space = spaces?.find((s) => s.id === fields.get("space"));
    if (!space) return;
    setBusy(true);
    setError("");
    try {
      const info = await request<Invitation>("/api/ops/spaces/" + space.id + "/invites", {
        method: "POST",
        body: JSON.stringify({ ttl_hours: Number(duration || fields.get("hours")) }),
      });
      setIssued({ ...info, space: space.id, name: space.name });
    } catch {
      setError("生成失败，请检查权限和有效期。");
    } finally {
      setBusy(false);
    }
  }
  async function revoke() {
    if (!issued || busy) return;
    setBusy(true);
    try {
      await request("/api/ops/spaces/" + issued.space + "/invites/" + issued.id, { method: "DELETE" });
      setError("邀请已撤销。");
    } catch (e) {
      if ((e as ApiStatusError).status !== 404) {
        setError("撤销失败，请重试。");
        return;
      }
      setError("邀请码已使用或已失效。");
    } finally {
      setBusy(false);
    }
    setIssued(undefined);
  }
  if (!spaces) return <p>{error || "正在加载空间…"}</p>;
  if (!spaces.length) return <p>只有空间管理员可以生成邀请二维码。</p>;
  return (
    <>
      <p>每张二维码限一人加入，使用后立即失效。请只发给受邀人。</p>
      {issued ? (
        <section>
          <h2>{issued.name}</h2>
          <p>有效至 {expiry(issued.expires_at)}</p>
          <DownloadQR
            key={issued.id}
            privateLink
            href={location.origin + "/spaces/invite#" + issued.space + "/" + issued.code}
            name={issued.name}
          />
          <button disabled={busy} onClick={revoke}>
            撤销邀请
          </button>
          <button
            disabled={busy}
            onClick={() => {
              setIssued(undefined);
              setError("");
            }}
          >
            再生成一张（保留原码）
          </button>
        </section>
      ) : (
        <form onSubmit={issue}>
          <label>
            邀请加入
            <select name="space">
              {spaces.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            有效期
            <select value={duration} onChange={(e) => setDuration(e.target.value)}>
              <option value="1">1 小时</option>
              <option value="24">1 天</option>
              <option value="168">1 周</option>
              <option value="">自定义时长</option>
            </select>
          </label>
          {!duration && (
            <label>
              小时数（1–168）
              <input type="number" name="hours" min="1" max="168" step="1" required />
            </label>
          )}
          <p>有效期从生成时算起，最晚到管理员权限到期时。</p>
          <button disabled={busy}>{busy ? "正在生成…" : "生成邀请二维码"}</button>
        </form>
      )}
      {error && <p role="status">{error}</p>}
    </>
  );
}

function Join({ space, code }: { space: string; code: string }) {
  const [info, setInfo] = useState<{ name: string; expires_at: number }>();
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const url = "/api/spaces/" + space;
  const invalid = "邀请已过期、已使用或不可用，请联系管理员。";
  useEffect(() => {
    request<{ name: string; expires_at: number }>(url + "/invites/preview", {
      method: "POST",
      body: JSON.stringify({ code }),
    })
      .then(setInfo)
      .catch(() => setMessage(invalid));
  }, [url, code]);
  async function accept() {
    setBusy(true);
    try {
      await request(url + "/joins", { method: "POST", body: JSON.stringify({ code }) });
      setMessage("已加入 " + info?.name);
    } catch (e) {
      setMessage((e as ApiStatusError).status === 409 ? "你已经是该空间成员。" : invalid);
    } finally {
      setBusy(false);
    }
  }
  if (message) return <p role="status">{message}</p>;
  if (!info) return <p>正在核对邀请…</p>;
  return (
    <section>
      <h2>{info.name}</h2>
      <p>有效至 {expiry(info.expires_at)}</p>
      <button disabled={busy} onClick={accept}>
        确认加入
      </button>
    </section>
  );
}
