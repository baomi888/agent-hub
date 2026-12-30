"use client";

import { useCallback, useEffect, useRef, useState, type PointerEvent } from "react";

export function useReadingDock(owner: string, enabled: boolean) {
  const [size, setSize] = useState(112);
  const [limit, setLimit] = useState(360);
  const key = useRef("");
  const previous = useRef(112);
  const drag = useRef<{ y: number; start: number; saved: number } | null>(null);

  useEffect(() => {
    function measure() {
      const width = window.innerWidth;
      const height = window.visualViewport?.height ?? window.innerHeight;
      const tablet = matchMedia("(pointer:coarse)").matches;
      const narrow = width <= 740;
      const landscape = width > window.innerHeight;
      const bucket = narrow ? "small" : tablet ? "tablet" : "desktop";
      const next = `zs.dock.${owner}.${bucket}.${landscape ? "wide" : "tall"}`;
      setLimit(Math.max(52, Math.floor(height * (narrow ? .4 : tablet ? .45 : .5))));
      if (next === key.current) return;
      key.current = next;
      let initial = narrow || (tablet && landscape) ? 52 : tablet ? 104 : 120;
      try {
        const saved = Number(localStorage.getItem(next));
        if (saved >= 52 && saved < 2000) initial = saved;
      } catch {}
      previous.current = initial;
      setSize(initial);
    }
    measure();
    window.addEventListener("resize", measure);
    window.visualViewport?.addEventListener("resize", measure);
    return () => {
      window.removeEventListener("resize", measure);
      window.visualViewport?.removeEventListener("resize", measure);
    };
  }, [owner]);

  const change = useCallback((value: number) => {
    const next = value < 26 ? 0 : Math.min(limit, Math.max(52, value));
    if (next) {
      previous.current = next;
      try { localStorage.setItem(key.current, String(next)); } catch {}
    }
    setSize(next);
  }, [limit]);
  const restore = useCallback(() => setSize(previous.current), []);
  useEffect(() => {
    if (!enabled) return;
    function toggle(e: KeyboardEvent) {
      if (e.altKey && e.shiftKey && e.code === "KeyL") {
        e.preventDefault();
        setSize(current => current ? 0 : previous.current);
      }
    }
    window.addEventListener("keydown", toggle);
    return () => window.removeEventListener("keydown", toggle);
  }, [enabled]);
  const height = Math.min(size, limit);
  const handle = {
    onPointerDown(e: PointerEvent<HTMLDivElement>) {
      if (!e.isPrimary || e.button !== 0) return;
      e.currentTarget.setPointerCapture(e.pointerId);
      drag.current = { y: e.clientY, start: height, saved: size };
    },
    onPointerMove(e: PointerEvent<HTMLDivElement>) {
      const d = drag.current;
      if (d && e.isPrimary) setSize(Math.min(limit, Math.max(52, d.start + d.y - e.clientY)));
    },
    onPointerUp(e: PointerEvent<HTMLDivElement>) {
      const d = drag.current;
      if (!d || !e.isPrimary) return;
      drag.current = null;
      const target = d.start + d.y - e.clientY;
      change(Math.abs(target - 112) < 6 ? 112 : target);
    },
    onLostPointerCapture() {
      if (drag.current) setSize(drag.current.saved);
      drag.current = null;
    },
  };
  return { height, limit, handle, change, restore };
}
