"use client";

import { useState } from "react";
import { api } from "@/lib/api";

export default function ReferralSettings() {
  const [result, setResult] = useState<Awaited<ReturnType<typeof api.pointsReferral>>>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const shareUrl = result ? window.location.origin + result.path : "";

  async function load() {
    setBusy(true);
    setNotice("");
    try {
      setResult(await api.pointsReferral());
    } catch (error) {
      const message = error instanceof Error ? error.message : "邀请链接暂时无法获取";
      setNotice(message === "referral_unavailable" ? "好友邀请奖励暂未开放" : message);
    } finally {
      setBusy(false);
    }
  }

  async function copy() {
    try {
      await navigator.clipboard.writeText(shareUrl);
      setNotice("邀请链接已复制");
    } catch {
      setNotice("请选中并手动复制链接");
    }
  }

  return (
    <div className="card card-pad">
      <div className="fb-entry">
        <div className="fb-entry-main">
          <b>邀请好友</b>
          <p className="meta">好友验证邮箱注册并完成首次知识库学习，你可获得 20 积分。</p>
        </div>
        <button type="button" className="btn btn-primary btn-sm" disabled={busy} onClick={() => void load()}>
          {result ? "刷新进度" : "获取链接"}
        </button>
      </div>
      {result && (
        <>
          <label>
            邀请链接
            <input readOnly value={shareUrl} onFocus={(event) => event.currentTarget.select()} />
          </label>
          <button type="button" className="btn btn-sm" onClick={() => void copy()}>复制</button>
          <p className="meta">待学习 {result.pending} 人，已发奖 {result.rewarded} 人</p>
        </>
      )}
      {notice && <p role="status" className="meta">{notice}</p>}
    </div>
  );
}
