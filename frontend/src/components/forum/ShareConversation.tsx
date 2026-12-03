"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/hooks/useAuth";
import { conversationArticle, type ShareMessage } from "@/lib/forumArticle";
import { browserDraftIdentity, createDraft, saveDraft } from "@/lib/forumDraft";

export default function ShareConversation({ title, messages, busy }: { title?: string | null; messages: ShareMessage[]; busy?: boolean }) {
  const router = useRouter();
  const auth = useAuth();
  const [error, setError] = useState("");
  const [sharing, setSharing] = useState(false);
  /**
   * ★ 2026-12-03 修「第二遍点了没反应」。
   *
   * 分享时会 setSharing(true) 然后 router.push 去写作页；但用户从写作页
   * 返回聊天时，Next.js 的路由缓存会复用同一个组件实例（不重新挂载），
   * sharing 仍是 true，按钮 disabled={sharing || ...} 就一直点不动。
   * 表现就是：第一遍正常，第二遍完全没反应。
   *
   * 处理：页面重新变成可见（pageshow / visibilitychange）时把状态清掉。
   * 不清 error：上一次的失败原因留着更有用，用户能看见为什么没成。
   */
  useEffect(() => {
    const reset = () => setSharing(false);
    const onVisible = () => { if (document.visibilityState === "visible") reset(); };
    window.addEventListener("pageshow", reset);
    // bfcache 恢复（手机浏览器从后台切回来最常见）不一定触发 pageshow，
    // focus 兜一道，保证状态一定被清掉。
    window.addEventListener("focus", reset);
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      window.removeEventListener("pageshow", reset);
      window.removeEventListener("focus", reset);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, []);
  if (!messages.length) return null;
  const generating = busy || messages.some(message => message.streaming);
  const share = () => {
    if (sharing || auth.loading || generating) return;
    setError("");
    try {
      const imported = conversationArticle(title || "", messages);
      const identity = browserDraftIdentity(auth.me?.user.id ?? null);
      const draft = createDraft(identity, imported.title, imported.article, true, imported.notices);
      saveDraft(sessionStorage, draft);
      setSharing(true);
      router.push(`/forum/writing?draft=${encodeURIComponent(draft.id)}`);
    } catch (cause) { setError(cause instanceof Error ? `无法带入写作页：${cause.message}` : "草稿保存失败，请检查浏览器存储空间后重试"); }
  };
  return <div className="fw-share-wrap"><button type="button" className="fw-share-chat" disabled={sharing || auth.loading || generating} title={generating ? "请等待回答完成后分享" : "把当前对话带入论坛编辑器"} aria-label="分享到论坛" onClick={share}>
    {/* ★ 2026-12-02：手机顶栏挤得标题只剩 60px（渲染成「P...」）。
        这个按钮原来是纯文字，手机上收成图标，桌面照旧显示文字。
        文字并没有丢，只是进了 .fw-share-label，窄屏隐藏、读屏仍读 aria-label。 */}
    <svg viewBox="0 0 24 24" aria-hidden="true" className="fw-share-ic">
      <path d="M12 16V4" />
      <path d="M8 8l4-4 4 4" />
      <path d="M5 15v4h14v-4" />
    </svg>
    <span className="fw-share-label">{sharing ? "正在打开…" : "分享到论坛"}</span>
  </button>{error && <p role="alert" className="fw-share-error">{error}</p>}</div>;
}
