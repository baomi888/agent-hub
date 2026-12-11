"use client";

// 支付宝 · 设置页的一行（2026-12-11 从「分区 + 卡片」改成行）
//
// 交互没有变：点整行 → 移动端走 alipays 唤起、桌面走整页跳转；
// 移动端那条 AlipayLaunchOverlay 也原样保留（它是「唤起失败时给个手动入口」
// 的兜底，不能因为界面变简洁就砍掉）。
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/hooks/useAuth";
import AlipayLaunchOverlay, { appTargetOf, isMobile, launchAlipay } from "@/components/AlipayLaunchOverlay";
import { SettingRow } from "./SettingRow";

export default function AlipaySettings() {
  const auth = useAuth();
  const [state, setState] = useState<{ enabled: boolean; bound: boolean } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [launchUrl, setLaunchUrl] = useState<string | null>(null);
  useEffect(() => {
    let alive = true;
    api.alipay.status().then(result => {
      if (!alive) return;
      setState(result);
      const outcome = new URLSearchParams(window.location.search).get("alipay_result");
      if (outcome === "failed") setError("支付宝操作未完成。请确认还有其他登录方式，并使用正确的支付宝重新操作。");
      if (outcome === "bound") setNotice("支付宝已绑定");
      if (outcome === "unlinked") setNotice("支付宝已解绑，本站账号和数据仍保留。");
    }).catch(error => { if (alive) setError(error instanceof Error ? error.message : "读取失败"); });
    return () => { alive = false; };
  }, []);

  async function start(action: "bind" | "unlink") {
    if (action === "unlink" && auth.me?.user.has_password === false) {
      setError("请先通过安全邮箱验证设置本站密码，再解绑支付宝。");
      return;
    }
    if (action === "unlink" && !window.confirm("仅解除支付宝关联，不删除本站账号或数据。请用已绑定支付宝扫码确认解绑。")) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const mobile = isMobile();
      // 移动端走 alipays 唤起：state 自携带 browser+uid，回调无本站 cookie 也能完成。
      // 第三个参数区分原生包 / PWA，后端据此决定回调页跳 zhisui:// 还是 intent://。
      const result = await api.alipay.start(action, mobile, mobile ? appTargetOf() : undefined);
      if (mobile) {
        // 点一下直接进支付宝：不再先弹一个「打开支付宝」的引导层。
        setLaunchUrl(result.authorize_url);
        launchAlipay(result.authorize_url);
        setBusy(false);
      } else {
        window.location.assign(result.authorize_url);
      }
    } catch (error) {
      setError(error instanceof Error ? error.message : "操作失败，请重试"); setBusy(false);
    }
  }

  const sub = state
    ? !state.enabled
      ? "暂未开放，后续会在这里开"
      : state.bound
        ? undefined
        : "解绑保留账号与数据"
    : undefined;

  return (
    <>
      <SettingRow
        brand="alipay"
        label="支付宝"
        sub={sub}
        value={state ? (state.bound ? "已绑定" : "未绑定") : "读取中…"}
        tone={state ? (state.bound ? "ok" : "warn") : undefined}
        disabled={busy || !state?.enabled}
        onClick={() => void start(state!.bound ? "unlink" : "bind")}
      />
      {error && <p className="sic-alert" role="alert">{error}</p>}
      {notice && <p className="sic-alert ok" role="status">{notice}</p>}
      <AlipayLaunchOverlay
        url={launchUrl}
        onClose={() => setLaunchUrl(null)}
        label={state?.bound ? "解绑" : "绑定"}
        onDone={(action) => {
          // 结果已领回、会话已就地在原应用重签：刷新绑定状态与身份。
          api.alipay.status().then(result => setState(result)).catch(() => {});
          void auth.refresh();
          const outcome = action === "unlink" ? "unlinked" : "bound";
          setNotice(outcome === "unlinked" ? "支付宝已解绑，本站账号和数据仍保留。" : "支付宝已绑定");
        }}
      />
    </>
  );
}
