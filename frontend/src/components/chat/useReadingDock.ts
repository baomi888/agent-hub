"use client";

import { useCallback, useEffect, useRef, useState, type PointerEvent } from "react";

export function useReadingDock(owner: string, enabled: boolean) {
  const [size, setSize] = useState(112);
  const [limit, setLimit] = useState(360);
  const key = useRef("");
  const previous = useRef(112);
  // collapse：这次拖动是否已经越过"拖到底收起"的阈值（松手时生效）。
  // 阈值取 24px（比最小高度 52 再往下 28px），拖动中视觉先停在 52，
  // 多拉这一截才算数 —— 避免只是想把输入框拖小一点就误收起。
  const drag = useRef<{ y: number; start: number; id: number; dock: HTMLElement; frame: number; next: number; collapse: boolean } | null>(null);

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
  function finish(e: PointerEvent<HTMLDivElement>, commit = false) {
    const d = drag.current;
    if (!d || d.id !== e.pointerId) return;
    drag.current = null;
    cancelAnimationFrame(d.frame);
    d.dock.style.removeProperty("--ask-height");
    d.dock.classList.remove("is-collapsing");
    d.dock.closest(".zs-conversation")?.toggleAttribute("data-compact", height < 100);
    if (commit) {
      // 拖到底：松手收起输入框（进入专注阅读）；顶部「展开输入框」或底部按钮都能回来
      if (d.collapse) { change(0); return; }
      const target = d.start + d.y - e.clientY;
      change(Math.abs(target - 112) < 6 ? 112 : target);
    }
  }
  const handle = {
    onPointerDown(e: PointerEvent<HTMLDivElement>) {
      const dock = e.currentTarget.closest<HTMLElement>(".chat-dock");
      if (!dock || drag.current || !e.isPrimary || e.button !== 0) return;
      e.currentTarget.setPointerCapture(e.pointerId);
      drag.current = { y: e.clientY, start: height, id: e.pointerId, dock, frame: 0, next: height, collapse: false };
    },
    onPointerMove(e: PointerEvent<HTMLDivElement>) {
      const d = drag.current;
      if (!d || d.id !== e.pointerId) return;
      const raw = d.start + d.y - e.clientY;
      d.next = Math.min(limit, Math.max(52, raw));
      d.collapse = raw <= 24;
      if (!d.frame) d.frame = requestAnimationFrame(() => {
        d.frame = 0;
        d.dock.style.setProperty("--ask-height", d.next + "px");
        d.dock.closest(".zs-conversation")?.toggleAttribute("data-compact", d.next < 100);
        d.dock.classList.toggle("is-collapsing", d.collapse);
      });
    },
    onPointerUp: (e: PointerEvent<HTMLDivElement>) => finish(e, true),
    onPointerCancel: (e: PointerEvent<HTMLDivElement>) => finish(e),
    onLostPointerCapture: (e: PointerEvent<HTMLDivElement>) => finish(e),
  };
  return { height, limit, handle, change, restore };
}
