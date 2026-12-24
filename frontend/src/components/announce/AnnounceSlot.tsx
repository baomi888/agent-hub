"use client";

import { useSyncExternalStore } from "react";

// 只在页面挂载、卸载时通知提示条。展开全文仍挂到 body。
let slot: HTMLDivElement | null = null;
const listeners = new Set<() => void>();
function bind(node: HTMLDivElement | null) {
  slot = node;
  listeners.forEach(notify => notify());
}

function subscribe(notify: () => void) {
  listeners.add(notify);
  return () => { listeners.delete(notify); };
}

export function useAnnounceSlot() {
  return useSyncExternalStore(subscribe, () => slot, () => null);
}

export default function AnnounceSlot() {
  return <div className="ann-inline" ref={bind} />;
}
