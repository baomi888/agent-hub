"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/hooks/useAuth";
import { conversationArticle, type ShareMessage } from "@/lib/forumArticle";
import { browserDraftIdentity, createDraft, saveDraft } from "@/lib/forumDraft";

export default function ShareConversation({ title, messages, busy }: { title?: string | null; messages: ShareMessage[]; busy?: boolean }) {
  const router = useRouter();
  const auth = useAuth();
  const [error, setError] = useState("");
  const [sharing, setSharing] = useState(false);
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
  return <div className="fw-share-wrap"><button type="button" className="fw-share-chat" disabled={sharing || auth.loading || generating} title={generating ? "请等待回答完成后分享" : "把当前对话带入论坛编辑器"} onClick={share}>{sharing ? "正在打开…" : "分享到论坛"}</button>{error && <p role="alert" className="fw-share-error">{error}</p>}</div>;
}
