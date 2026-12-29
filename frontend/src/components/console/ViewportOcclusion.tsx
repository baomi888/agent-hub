"use client";

/* Console viewport controller: keep browser toolbar, keyboard and safe-area
 * compensation in one place while preserving chat scroll anchoring. */
 
import "./chat-keyboard.css";
import { useEffect } from "react";
import { detectPlatform, getRuntimeMode } from "@/lib/pwa";
import { calculateViewport, readSafeInsets } from "@/lib/viewport";

const MAX_PX = 140;

/** 安卓底部系统手势条/三键导航的典型高度。env() 取不到时按这个兜底。 */
const ANDROID_NAV_FALLBACK = 24;

export default function ViewportOcclusion({ isChat }: { isChat: boolean }) {
  useEffect(() => {
    const root = document.documentElement;
    const vv = window.visualViewport;
    const android = detectPlatform() === "android";
    const mode = getRuntimeMode();
    root.dataset.consoleLayout = "true";
    // 仅在 Android 独立窗口请求浏览器随键盘收缩布局，保留原有缩放和安全区。
    const pwa = isChat && android && mode !== "native" && mode !== "browser";
    const meta = pwa ? document.querySelector<HTMLMetaElement>('meta[name="viewport"]') : null;
    const original = meta?.content ?? "";
    const resized = original + ", interactive-widget=resizes-content";
    if (meta && original && !/interactive-widget\s*=/i.test(original)) meta.content = resized;
    let width = window.innerWidth;
    let restingHeight = window.innerHeight;
    let keyboard = false;
    let lastHeight = -1;
    let lastTop = -1;
    let lastNav = -1;

    let raf = 0;
    let last = -1;

    const apply = () => {
      raf = 0;
      const focused = isChat && !!document.activeElement?.matches("textarea.composer-input");
      if (width !== window.innerWidth) {
        width = window.innerWidth;
        restingHeight = window.innerHeight;
      }
      // Keyboard state survives blur until the visible viewport actually recovers.
      const { height, top, unzoomed, keyboard: open, toolbar: px } = calculateViewport({
        innerHeight: window.innerHeight, visibleHeight: vv?.height,
        offsetTop: vv?.offsetTop, scale: vv?.scale, restingHeight,
        editing: focused, wasKeyboardOpen: isChat && keyboard,
        allowToolbar: mode === "browser" || android,
      });
      if (open) {
        // 仅在布局收缩前已位于底部时跟随，保留上翻中的阅读位置。
        const shrinking = !keyboard || height < lastHeight;
        const list = shrinking && document.activeElement?.closest(".zs-conversation")?.querySelector(".chat-scroll");
        const pinned = list && !list.querySelector('[data-streaming="true"]') &&
          list.scrollHeight - list.clientHeight - list.scrollTop <= 2;
        if (height !== lastHeight) {
          root.style.setProperty("--chat-visible-height", `${height}px`);
          lastHeight = height;
        }
        if (top !== lastTop) {
          root.style.setProperty("--chat-visible-top", `${top}px`);
          lastTop = top;
        }
        if (!keyboard) root.dataset.chatKeyboard = "open";
        keyboard = true;
        if (list && pinned) list.scrollTop = list.scrollHeight;
      } else {
        if (keyboard) clearKeyboard();
        if (unzoomed && (!focused || window.innerHeight > restingHeight)) {
          restingHeight = window.innerHeight;
        }
      }

      if (px !== last) {
        last = px;
        root.style.setProperty("--vv-occlusion", `${px}px`);
      }

      /* ★ 2026-12-03：安卓系统导航条补偿。
         安卓上 env(safe-area-inset-bottom) 普遍是 0（Android 15 edge-to-edge
         之前根本不提供），底栏的 padding-bottom 就只剩 3px，
         系统手势条/三键栏直接盖住「对话/论坛/打卡/更多」那一排。
         这里自己算：能测到遮挡就按实测补，测不到就按典型值兜底。
         已有 env 真值的机型（iOS、少数安卓）不参与，避免叠加两次。 */
      if (android && !open) {
        const safe = readSafeInsets().bottom;
        const nav =
          safe > 0 ? 0 : px > 0 ? Math.min(px, MAX_PX) : ANDROID_NAV_FALLBACK;
        if (nav !== lastNav) {
          root.style.setProperty("--android-nav-h", `${nav}px`);
          lastNav = nav;
        }
      }
    };

    const clearKeyboard = () => {
      keyboard = false;
      lastHeight = lastTop = -1;
      delete root.dataset.chatKeyboard;
      root.style.removeProperty("--chat-visible-height");
      root.style.removeProperty("--chat-visible-top");
    };

    const schedule = () => {
      if (!raf) raf = window.requestAnimationFrame(apply);
    };

    apply();
    document.addEventListener("focusin", schedule);
    document.addEventListener("focusout", schedule);
    vv?.addEventListener("resize", schedule);
    vv?.addEventListener("scroll", schedule);
    window.addEventListener("resize", schedule);
    window.addEventListener("orientationchange", schedule);
    window.addEventListener("pageshow", schedule);

    return () => {
      document.removeEventListener("focusin", schedule);
      document.removeEventListener("focusout", schedule);
      vv?.removeEventListener("resize", schedule);
      vv?.removeEventListener("scroll", schedule);
      window.removeEventListener("resize", schedule);
      window.removeEventListener("orientationchange", schedule);
      window.removeEventListener("pageshow", schedule);
      delete root.dataset.consoleLayout;
      if (raf) window.cancelAnimationFrame(raf);
      clearKeyboard();
      if (meta?.content === resized) meta.content = original;
      root.style.removeProperty("--android-nav-h");
      root.style.removeProperty("--vv-occlusion");
    };
  }, [isChat]);

  return null;
}
