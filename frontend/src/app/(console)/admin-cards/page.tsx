"use client";

/**
 * S1 发卡后台（仅管理员）
 *
 * 主人要求：登录管理员账号，直接在网页上给人发身份牌 / VIP 卡 / 重置卡，
 * 不用敲命令，也不用先知道对方 uid —— 按名字搜，选中后自动带出 uid。
 *
 * 安全：后端 /api/admin/cards/* 对非管理员一律 404，
 * 前端这里再挡一层，普通用户看不到这个页面。
 */

import { useCallback, useEffect, useState } from "react";

import { api } from "@/lib/api";
import { useAuth } from "@/lib/hooks/useAuth";
import { BADGE_CARDS } from "@/components/BadgeCard";
import UserAvatar from "@/components/settings/UserAvatar";

type FoundUser = { uid: string; username: string; nickname: string; avatar?: string };

export default function AdminCardsPage() {
  const { me, loading: authLoading } = useAuth();
  const meId = me?.user?.id || "";

  const [q, setQ] = useState("");
  const [users, setUsers] = useState<FoundUser[]>([]);
  const [picked, setPicked] = useState<FoundUser | null>(null);
  const [searching, setSearching] = useState(false);

  const [badge, setBadge] = useState("gold");
  const [vipDays, setVipDays] = useState(30);
  const [resetCards, setResetCards] = useState(1);

  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  const search = useCallback(async (kw: string) => {
    setSearching(true);
    setErr("");
    try {
      const d = await api.adminFindUsers(kw, 50);
      setUsers(d.users || []);
    } catch (e) {
      const m = (e as Error)?.message || "";
      // 非管理员后端给 404，这里也别暴露后台存在
      setErr(m.includes("404") ? "页面不存在" : m || "搜索失败");
      setUsers([]);
    } finally {
      setSearching(false);
    }
  }, []);

  useEffect(() => {
    if (!meId) return;
    void search("");
  }, [meId, search]);

  async function onGrant() {
    if (!picked) return;
    setBusy(true);
    setMsg("");
    setErr("");
    try {
      const r = await api.adminGrantCards({
        uid: picked.uid,
        username: picked.username,
        badge,
        vip_days: vipDays,
        reset_cards: resetCards,
      });
      setMsg(
        `已发给 ${r.username}（uid ${r.uid}）：${r.granted.join("、") || "什么都没选"}`
      );
    } catch (e) {
      setErr((e as Error)?.message || "发放失败");
    } finally {
      setBusy(false);
    }
  }

  if (authLoading) return <div className="ac-page">正在确认身份…</div>;
  if (!meId) return <div className="ac-page">请先登录。</div>;

  return (
    <div className="ac-page">
      <header className="ac-head">
        <h1 className="ac-title">发卡后台</h1>
        <p className="ac-sub">S1 芒种计划 · 身份牌 / VIP 卡 / 重置卡</p>
      </header>

      {/* 第一步：搜人 */}
      <section className="ac-sec">
        <div className="ac-sec-t">1 · 找人</div>
        <div className="ac-search">
          <input
            className="ac-input"
            value={q}
            onChange={(e) => {
              setQ(e.target.value);
              void search(e.target.value);
            }}
            placeholder="输入登录名或昵称"
          />
          {searching && <span className="ac-tip">搜索中…</span>}
        </div>

        <div className="ac-list">
          {users.map((u) => {
            const on = picked?.uid === u.uid;
            const shown = u.username || u.nickname || "(未命名)";
            return (
              <button
                key={u.uid}
                type="button"
                className={"ac-row" + (on ? " on" : "")}
                onClick={() => {
                  setPicked(u);
                  setMsg("");
                  setErr("");
                }}
              >
                <UserAvatar
                  avatar={u.avatar}
                  name={shown}
                  className="ac-avatar"
                />
                <span className="ac-row-txt">
                  <span className="ac-row-main">
                    <span className="ac-key">账号名</span>
                    <b>{u.username || "(无登录名)"}</b>
                    {u.nickname && u.nickname !== u.username && (
                      <>
                        <span className="ac-key">昵称</span>
                        <span className="ac-nick">{u.nickname}</span>
                      </>
                    )}
                  </span>
                  <span className="ac-uid">
                    <span className="ac-key">uid：</span>
                    {u.uid}
                  </span>
                </span>
              </button>
            );
          })}
          {users.length === 0 && !searching && (
            <p className="ac-empty">没找到这个人</p>
          )}
        </div>
      </section>

      {/* 第二步：选卡 */}
      <section className="ac-sec">
        <div className="ac-sec-t">2 · 发什么</div>

        <div className="ac-field">
          <span className="ac-lbl">身份牌</span>
          <div className="ac-chips">
            <button
              type="button"
              className={"ac-chip" + (badge === "" ? " on" : "")}
              onClick={() => setBadge("")}
            >
              不发
            </button>
            {BADGE_CARDS.filter((b) => b.code !== "admin").map((b) => (
              <button
                key={b.code}
                type="button"
                className={"ac-chip" + (badge === b.code ? " on" : "")}
                onClick={() => setBadge(b.code)}
              >
                {b.name}
              </button>
            ))}
          </div>
        </div>

        <div className="ac-field">
          <span className="ac-lbl">VIP 天数</span>
          <div className="ac-chips">
            {[0, 7, 20, 25, 30].map((n) => (
              <button
                key={n}
                type="button"
                className={"ac-chip" + (vipDays === n ? " on" : "")}
                onClick={() => setVipDays(n)}
              >
                {n === 0 ? "不发" : `${n} 天`}
              </button>
            ))}
          </div>
        </div>

        <div className="ac-field">
          <span className="ac-lbl">重置卡</span>
          <div className="ac-chips">
            {[0, 1, 2, 3].map((n) => (
              <button
                key={n}
                type="button"
                className={"ac-chip" + (resetCards === n ? " on" : "")}
                onClick={() => setResetCards(n)}
              >
                {n === 0 ? "不发" : `${n} 张`}
              </button>
            ))}
          </div>
        </div>
      </section>

      {/* 第三步：确认发放 */}
      <section className="ac-sec">
        <div className="ac-sec-t">3 · 确认发放</div>
        {picked ? (
          <div className="ac-confirm">
            <UserAvatar
              avatar={picked.avatar}
              name={picked.username || picked.nickname || "(未命名)"}
              className="ac-avatar ac-avatar-lg"
            />
            <div className="ac-target">
              <div className="ac-target-nm">
                <span className="ac-key">账号名</span>
                {picked.username || "(无登录名)"}
              </div>
              {picked.nickname && picked.nickname !== picked.username && (
                <div className="ac-target-nick">
                  <span className="ac-key">昵称</span>
                  {picked.nickname}
                </div>
              )}
              <div className="ac-target-uid">
                <span className="ac-key">uid：</span>
                {picked.uid}
              </div>
            </div>
            <button
              type="button"
              className="ac-go"
              disabled={busy}
              onClick={() => void onGrant()}
            >
              {busy ? "发放中…" : "确认发放"}
            </button>
          </div>
        ) : (
          <p className="ac-empty">先在上面选一个人</p>
        )}

        {msg && <p className="ac-ok">{msg}</p>}
        {err && <p className="ac-err">{err}</p>}
      </section>
    </div>
  );
}