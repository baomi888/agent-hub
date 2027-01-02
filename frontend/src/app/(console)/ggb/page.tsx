"use client";

/**
 * GeoGebra 动态画板工作台（iframe 隔离挂载 AiGGB 原生双栏工作台）。
 *
 * - 画板本体由 nginx 在 /aiggb/ 直伺服独立构建产物，与 Next.js 的 CSS/JS 完全隔离；
 * - 权限与配额在服务端强制：进入前先查 /api/ggb/access 提示用户，真正的拦截在
 *   /api/ggb/v1/chat/completions 代理层（即使绕过本页直接调接口也照样拦）；
 * - 画板内请求同源 /api/ggb/v1，浏览器自动携带 HttpOnly 登录 Cookie。
 */

import Link from "next/link";
import { useEffect, useState } from "react";
import { request } from "@/lib/api";

type AccessResp = {
  allowed: boolean;
  reason: "admin" | "open_window" | "vip" | "trial" | "vip_required";
  trial_remaining_sec: number;
  vip_until: number;
};

export default function GgbStudioPage() {
  const [access, setAccess] = useState<AccessResp | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    request<AccessResp>("/api/ggb/access")
      .then((res) => {
        if (alive) setAccess(res);
      })
      .catch((e) => {
        if (alive) setErr(e instanceof Error ? e.message : "加载画板权限失败");
      });
    return () => {
      alive = false;
    };
  }, []);

  if (err || (access && !access.allowed)) {
    return (
      <div style={{ padding: "48px 24px", maxWidth: 560, margin: "0 auto" }}>
        <h1 style={{ fontSize: 20, fontWeight: 500, marginBottom: 12 }}>动态画板</h1>
        <p style={{ fontSize: 14, lineHeight: 1.7, color: "var(--muted-foreground, #666)" }}>
          {err || "动态画板当前仅对 VIP 开放（新用户注册前 3 天可免费体验；期末周开放期全员可用）。"}
        </p>
        <p style={{ marginTop: 16 }}>
          <Link href="/me/assets" style={{ fontSize: 14, textDecoration: "underline" }}>
            查看我的会员与权益 →
          </Link>
        </p>
      </div>
    );
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", height: "calc(100dvh - 96px)", minHeight: 560 }}>
      {access?.reason === "trial" && (
        <div style={{ fontSize: 12, padding: "6px 12px" }}>
          新手免费体验中（剩余约 {Math.max(1, Math.ceil(access.trial_remaining_sec / 3600))} 小时），到期后需开通 VIP 继续使用。
        </div>
      )}
      <iframe
        src="/aiggb/hub.html"
        title="GeoGebra 动态画板"
        style={{ flex: 1, width: "100%", border: "none", minHeight: 520 }}
        allow="clipboard-read; clipboard-write"
      />
    </div>
  );
}
