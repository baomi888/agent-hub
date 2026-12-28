"use client";

/**
 * 校园工具集弹窗的焦点约定。
 *
 * 打开时把焦点送进卡片首控件；Tab / Shift+Tab 在卡片内循环；
 * Esc 关闭并把焦点还给打开前的触发元素；同时统一锁住 .campus-scroll。
 */

import { useEffect, useRef } from "react";
import { lockPageScroll } from "../logic/scrollLock";

const FOCUSABLE_SELECTOR = [
  "a[href]",
  "button:not([disabled])",
  "input:not([disabled])",
  "select:not([disabled])",
  "textarea:not([disabled])",
  '[tabindex]:not([tabindex="-1"])',
].join(",");

export function useDialogFocus(onClose: () => void) {
  const cardRef = useRef<HTMLDivElement>(null);
  const closeRef = useRef(onClose);

  useEffect(() => {
    closeRef.current = onClose;
  }, [onClose]);

  useEffect(() => {
    const card = cardRef.current;
    if (!card) return;

    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const release = lockPageScroll();
    const focusables = () =>
      Array.from(card.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)).filter(
        (el) => el.getClientRects().length > 0,
      );

    const first = focusables()[0];
    (first ?? card).focus({ preventScroll: true });

    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        closeRef.current();
        return;
      }
      if (event.key !== "Tab") return;

      const list = focusables();
      if (list.length === 0) {
        event.preventDefault();
        card.focus({ preventScroll: true });
        return;
      }

      const firstEl = list[0];
      const lastEl = list[list.length - 1];
      const active = document.activeElement;

      if (event.shiftKey) {
        if (active === firstEl || !card.contains(active)) {
          event.preventDefault();
          lastEl.focus({ preventScroll: true });
        }
      } else if (active === lastEl || !card.contains(active)) {
        event.preventDefault();
        firstEl.focus({ preventScroll: true });
      }
    };

    document.addEventListener("keydown", onKey, true);
    return () => {
      document.removeEventListener("keydown", onKey, true);
      release();
      if (previous?.isConnected) previous.focus({ preventScroll: true });
    };
  }, []);

  return cardRef;
}
