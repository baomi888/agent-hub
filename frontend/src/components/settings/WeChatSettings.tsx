"use client";

// 微信登录 · 设置页的一行（2026-12-11 从「分区 + 卡片」改成行）
//
// 交互没有变：点整行 → start("bind"|"unlink") → 跳微信授权页回来。
// 变的是承载形式 —— 原来这一块占一张卡（标题 + 两段说明 + 按钮 + 提示），
// 现在是一行「图标 + 标题 + 状态 + 箭头」，说明只在需要时以副标题出现。
// 出错的文案仍然原样给出（走行下方的提示条），不吞掉任何一条提示。
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/hooks/useAuth";
import { SettingRow } from "./SettingRow";

export default function WeChatSettings() {
  const auth = useAuth();
  const [state, setState] = useState<{ enabled: boolean; bound: boolean } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  useEffect(() => {
    let alive = true;
    api.wechat.status().then(result => {
      if (!alive) return;
      setState(result);
      const outcome = new URLSearchParams(window.location.search).get("wechat_result");
      if (outcome === "failed") setError("微信操作未完成。请确认还有其他登录方式，并使用正确的微信重新操作。");
      if (outcome === "bound") setNotice("微信已绑定");
      if (outcome === "unlinked") setNotice("微信已解绑，本站账号和数据仍保留。");
    }).catch(error => { if (alive) setError(error instanceof Error ? error.message : "读取失败"); });
    return () => { alive = false; };
  }, []);

  async function start(action: "bind" | "unlink") {
    if (action === "unlink" && auth.me?.user.has_password === false) {
      setError("请先通过安全邮箱验证设置本站密码，再解绑微信。");
      return;
    }
    if (action === "unlink" && !window.confirm("仅解除微信关联，不删除本站账号或数据。请用已绑定微信扫码确认解绑。")) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const result = await api.wechat.start(action);
      window.location.assign(result.authorize_url);
    } catch (error) {
      setError(error instanceof Error ? error.message : "操作失败，请重试"); setBusy(false);
    }
  }

  // 副标题只在「有额外信息要说」时出现：
  //   未绑定 → 告诉他解绑不会丢数据（这是最常被问的一句）
  //   未上线 → 直说，别让他点了个没反应的箭头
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
        brand="wechat"
        label="微信登录"
        sub={sub}
        value={state ? (state.bound ? "已绑定" : "未绑定") : "读取中…"}
        tone={state ? (state.bound ? "ok" : "warn") : undefined}
        disabled={busy || !state?.enabled}
        onClick={() => void start(state!.bound ? "unlink" : "bind")}
      />
      {error && <p className="sic-alert" role="alert">{error}</p>}
      {notice && <p className="sic-alert ok" role="status">{notice}</p>}
    </>
  );
}
