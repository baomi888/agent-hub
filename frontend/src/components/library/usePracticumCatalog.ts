import { useCallback, useEffect, useState } from "react";
import type { Dispatch, SetStateAction } from "react";
import { readLibrarySnapshot, writeLibrarySnapshot } from "@/lib/librarySnapshot";
import { getAuthSnapshot } from "@/lib/authStore";

export type Course = {
  id: string; title: string; intro: string; requirements?: string; kb_id?: string;
  indexed?: boolean; uploaded_at: string; favorited: boolean; favorites: number;
};
export type Case = {
  id: string; course: string; title: string; intro: string; author: string;
  major: string; pages: number; video: boolean; sources: { id: string; name: string }[];
};
type Catalog = { courses: Course[]; cases: Case[] };

export function usePracticumCatalog(owner?: string) {
  const [loaded, setLoaded] = useState<{ owner: string; value: Catalog } | null>(null);
  const [failure, setFailure] = useState<{ owner: string; text: string } | null>(null);
  const data = loaded && loaded.owner === owner ? loaded.value : readLibrarySnapshot<Catalog>("practice", owner);
  const update: Dispatch<SetStateAction<Catalog | null>> = useCallback((next) => {
    if (!owner) return;
    setLoaded(previous => {
      const current = previous?.owner === owner ? previous.value : readLibrarySnapshot<Catalog>("practice", owner);
      const value = typeof next === "function" ? next(current) : next;
      return value ? { owner, value } : null;
    });
  }, [owner]);

  useEffect(() => {
    if (owner && loaded?.owner === owner) writeLibrarySnapshot("practice", owner, loaded.value);
  }, [loaded, owner]);

  useEffect(() => {
    if (!owner) return;
    const controller = new AbortController();
    fetch("/api/practicum", { credentials: "include", signal: controller.signal })
      .then(async response => {
        if (response.status === 401) window.dispatchEvent(new Event("baomi:unauthorized"));
        if (!response.ok) throw new Error("暂时无法读取实训资料");
        return response.json() as Promise<Catalog>;
      })
      .then(value => {
        if (controller.signal.aborted || getAuthSnapshot().me?.user.id !== owner) return;
        writeLibrarySnapshot("practice", owner, value);
        setLoaded({ owner, value });
        setFailure(null);
      })
      .catch(error => {
        if (!controller.signal.aborted) setFailure({ owner, text: error.message });
      });
    return () => controller.abort();
  }, [owner]);

  return { data, setData: update, error: !data && failure && failure.owner === owner ? failure.text : "" };
}
