"use client";

/* 浏览器底栏遮挡补偿。
 *
 * 问题：iOS Safari 的浮动底栏（地址/搜索那一坨）叠在页面之上，不参与布局，
 * 也**不体现在 env(safe-area-inset-bottom)** —— 那个值只反映 Home 指示条。
 * 结果就是贴底固定的 .tabbar 被压在栏下面，点不到。
 *
 * 为什么不写死一个 56px：栏高随 iOS 版本、横竖屏、是否收起在 44–60pt 之间变；
 * 写死之后只要栏一收，tab 上方就凭空多一条空白带，比被压住更难看。
 *
 * 这里用 visualViewport 现算：
 *     被压住的高度 = innerHeight − (visualViewport.height + visualViewport.offsetTop)
 * 它随栏的收放实时变，等于"问系统，不猜"。
 *
 * 三道闸门，缺一条就会误伤：
 *   ① PWA（standalone）里没有浏览器栏，但仍要响应聊天键盘；
 *   ② 小于 MIN 当噪声（圆角、亚像素、缩放），大于 MAX 当键盘 —— 键盘弹起时
 *      这个差值会飙到 300+，照着它抬 tab 会把导航顶到屏幕中间；
 *   ③ 只在值真的变了才写 CSS 变量，避免滚动时每帧触发样式重算。
 */

import "./chat-keyboard.css";
import { useEffect } from "react";
import { isInstalled } from "@/lib/pwa";

const MIN_PX = 24;
const MAX_PX = 140;

/** 安卓底部系统手势条/三键导航的典型高度。env() 取不到时按这个兜底。 */
const ANDROID_NAV_FALLBACK = 24;

/**
 * 读 env(safe-area-inset-bottom) 的当前真值。
 * 返回 0 表示这条环境"不提供安全区"（安卓默认就是这样）。
 */
function readSafeBottom(): number {
  const probe = document.createElement("div");
  probe.style.cssText =
    "position:absolute;left:-9999px;top:0;width:0;height:0;padding-bottom:env(safe-area-inset-bottom,0px);visibility:hidden;";
  document.body.appendChild(probe);
  const px = parseFloat(getComputedStyle(probe).paddingBottom) || 0;
  probe.remove();
  return px;
}

function isAndroid(): boolean {
  return /Android/i.test(navigator.userAgent || "");
}

export default function ViewportOcclusion({ isChat }: { isChat: boolean }) {
  useEffect(() => {
    const root = document.documentElement;
    const vv = window.visualViewport;
    const android = isAndroid();
    const installed = isInstalled() && !android;
    // 仅在 Android 独立窗口请求浏览器随键盘收缩布局，保留原有缩放和安全区。
    const pwa = isChat && android && !window.__zhisuiApp &&
      (window.matchMedia("(display-mode: standalone)").matches ||
       window.matchMedia("(display-mode: minimal-ui)").matches);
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
      // 两个视口可能分帧更新，不能让尚未更新的旧高度撑开工作台。
      const visible = vv?.height ?? window.innerHeight;
      const height = Math.round(pwa ? Math.min(visible, window.innerHeight) : visible);
      const top = Math.max(0, Math.round(vv?.offsetTop ?? 0));
      const focused = isChat && document.activeElement?.matches("textarea.composer-input");
      const unzoomed = Math.abs((vv?.scale ?? 1) - 1) < 0.01;
      // 有些 WebView 会连布局视口一起缩小。保留聚焦前的高度用于识别，
      // 实际布局直接用当前可视高度，避免重复减去键盘。
      if (width !== window.innerWidth) {
        width = window.innerWidth;
        restingHeight = window.innerHeight;
      }
      // 失焦可能先于键盘关闭；等视口恢复再恢复常规布局。
      const open = isChat && (focused || keyboard) && unzoomed &&
        Math.max(restingHeight, window.innerHeight) - height > MAX_PX;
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

      const overlap = Math.round(window.innerHeight - height - top);
      const px = !installed && !open && unzoomed && overlap >= MIN_PX && overlap <= MAX_PX ? overlap : 0;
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
        const safe = readSafeBottom();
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

    return () => {
      document.removeEventListener("focusin", schedule);
      document.removeEventListener("focusout", schedule);
      vv?.removeEventListener("resize", schedule);
      vv?.removeEventListener("scroll", schedule);
      window.removeEventListener("resize", schedule);
      window.removeEventListener("orientationchange", schedule);
      if (raf) window.cancelAnimationFrame(raf);
      clearKeyboard();
      if (meta?.content === resized) meta.content = original;
      root.style.removeProperty("--android-nav-h");
      root.style.removeProperty("--vv-occlusion");
    };
  }, [isChat]);

  return null;
}
