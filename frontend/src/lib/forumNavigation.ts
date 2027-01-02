import type { ForumCat, ForumSort, ForumTopic } from "./types";

interface ForumListSnapshot {
  scrollTop: number;
  cats: ForumCat[];
  stat: { total: number; replies: number; today: number };
  topics: ForumTopic[];
  pinned: ForumTopic[];
  hot: ForumTopic[];
  hasMore: boolean;
  sort: ForumSort;
  cat: string;
  tag: string;
  q: string;
  dq: string;
  socMap: Record<number, ForumTopic>;
}

// Keep the loaded posts in memory and tie them to the originating history entry.
let saved: { key: number; state: ForumListSnapshot } | undefined;
let enteringPost: number | undefined;
let sequence = 0;

export function saveForumList(postId: number, state: ForumListSnapshot) {
  const key = ++sequence;
  saved = { key, state };
  enteringPost = postId;
  window.history.replaceState({ ...window.history.state, forumListKey: key }, "");
}

export function readForumList() {
  if (typeof window !== "undefined" && saved?.key === window.history.state?.forumListKey) {
    return saved?.state;
  }
}

export function markForumPostEntry(postId: number) {
  if (enteringPost !== postId || !saved) return;
  enteringPost = undefined;
  window.history.replaceState({ ...window.history.state, forumPostFromList: saved.key }, "");
}

export function forumPostEnteredFromList() {
  return Boolean(saved && window.history.state?.forumPostFromList === saved.key);
}
