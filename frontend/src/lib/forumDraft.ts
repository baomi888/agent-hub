import type { EditorMode, ForumArticle } from "./forumArticle";

export interface ForumDraft {
  id: string; identity: string; title: string; article: ForumArticle; mode: EditorMode;
  cat: string; kb: string; tags?: string; imported: boolean; notices: string[];
}
type DraftStorage = Pick<Storage, "getItem" | "setItem" | "removeItem">;
const key = (identity: string, id: string) => `zhisui.forum.draft.v1.${encodeURIComponent(identity)}.${encodeURIComponent(id)}`;

export function draftIdentity(userId: string | null, deviceId: string) { return userId ? `user:${userId}` : `anon:${deviceId}`; }
export function browserDraftIdentity(userId: string | null): string {
  if (userId) return draftIdentity(userId, "");
  const name = "zhisui.forum.device";
  let device = sessionStorage.getItem(name);
  if (!device) { device = crypto.randomUUID(); sessionStorage.setItem(name, device); }
  return draftIdentity(null, device);
}
export function createDraft(identity: string, title: string, article: ForumArticle, imported = false, notices: string[] = []): ForumDraft {
  return { id: crypto.randomUUID(), identity, title, article, mode: "rich", cat: "", kb: "", imported, notices };
}
export function saveDraft(storage: DraftStorage, draft: ForumDraft): void { storage.setItem(key(draft.identity, draft.id), JSON.stringify(draft)); }
export function readDraft(storage: DraftStorage, identity: string, id: string): ForumDraft | null {
  try {
    const raw = storage.getItem(key(identity, id));
    if (!raw) return null;
    const draft = JSON.parse(raw) as ForumDraft;
    if (draft.identity !== identity || draft.id !== id || typeof draft.title !== "string" || draft.article?.version !== 1 || draft.article.doc?.type !== "doc" || !["rich", "blocks"].includes(draft.mode) || !Array.isArray(draft.notices) || typeof draft.cat !== "string" || typeof draft.kb !== "string") return null;
    return draft;
  } catch { return null; }
}
export function removeDraft(storage: DraftStorage, identity: string, id: string) { storage.removeItem(key(identity, id)); }
