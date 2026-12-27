import { useMemo, useSyncExternalStore } from "react";
import type { KbInfo } from "./types";

export function knowledgeLink(id?: string | null) {
  return id ? "/knowledge?kb=" + encodeURIComponent(id) : "/knowledge";
}

function subscribe(update: () => void) {
  window.addEventListener("storage", update);
  window.addEventListener("zs:kb-pins", update);
  return () => {
    window.removeEventListener("storage", update);
    window.removeEventListener("zs:kb-pins", update);
  };
}

function read(key: string) {
  try { return localStorage.getItem(key) ?? "[]"; } catch { return "[]"; }
}

function parse(raw: string) {
  try {
    const ids: unknown = JSON.parse(raw);
    if (Array.isArray(ids)) return [...new Set(ids.filter((v): v is string => typeof v === "string"))].slice(0,3);
  } catch { /* Ignore damaged local preferences. */ }
  return [];
}

export function useLibraryPins(owner: string | null, libraries: KbInfo[]) {
  const key = "zs.library.pins." + owner;
  const raw = useSyncExternalStore(subscribe, () => owner ? read(key) : "[]", () => "[]");
  const pins = useMemo(() => parse(raw).filter(id => libraries.some(k => k.kb_id === id)), [raw,libraries]);
  const ordered = useMemo(() => [
    ...pins.map(id => libraries.find(k => k.kb_id === id)!),
    ...libraries.filter(k => !pins.includes(k.kb_id)),
  ], [pins,libraries]);
  function save(ids: string[]) {
    if (!owner) return false;
    try {
      localStorage.setItem(key, JSON.stringify(ids.slice(0,3)));
      window.dispatchEvent(new Event("zs:kb-pins"));
      return true;
    } catch { return false; }
  }
  return { pins, ordered, save };
}
