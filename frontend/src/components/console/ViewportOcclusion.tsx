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
 *   ① PWA（standalone）里没有浏览器栏 → 直接写 0，别让 iPad 的窗口模式捣乱；
 *   ② 小于 MIN 当噪声（圆角、亚像素、缩放），大于 MAX 当键盘 —— 键盘弹起时
 *      这个差值会飙到 300+，照着它抬 tab 会把导航顶到屏幕中间；
 *   ③ 只在值真的变了才写 CSS 变量，避免滚动时每帧触发样式重算。
 */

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

export default function ViewportOcclusion() {
  useEffect(() => {
    const root = document.documentElement;
    const vv = window.visualViewport;
    if (!vv) return;

    // ① PWA / 原生壳：iOS 这里确实没有浏览器底栏可躲，直接 0。
    //    ★ 2026-12-03 修：安卓装了 PWA 之后**仍有系统手势条/三键导航**，
    //    而安卓的 env(safe-area-inset-bottom) 多数机型返回 0，
    //    于是 .tabbar 的 padding-bottom 只剩 3px，导航条直接压在上面
    //    （用户截图：底部一排图标被系统导航栏盖住）。
    //    所以安卓不走"直接 0"这条早退，改由下面按实测补 --android-nav-h。
    if (isInstalled() && !isAndroid()) {
      root.style.setProperty("--vv-occlusion", "0px");
      root.style.setProperty("--android-nav-h", "0px");
      return () => {
        root.style.removeProperty("--vv-occlusion");
        root.style.removeProperty("--android-nav-h");
      };
    }

    let raf = 0;
    let last = -1;

    const apply = () => {
      raf = 0;
      const overlap = Math.round(window.innerHeight - (vv.height + (vv.offsetTop || 0)));
      const px = overlap >= MIN_PX && overlap <= MAX_PX ? overlap : 0;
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
      if (isAndroid()) {
        const safe = readSafeBottom();
        const nav =
          safe > 0 ? 0 : px > 0 ? Math.min(px, MAX_PX) : ANDROID_NAV_FALLBACK;
        root.style.setProperty("--android-nav-h", `${nav}px`);
      }
    };

    const schedule = () => {
      if (!raf) raf = window.requestAnimationFrame(apply);
    };

    apply();
    vv.addEventListener("resize", schedule);
    vv.addEventListener("scroll", schedule);
    window.addEventListener("resize", schedule);
    window.addEventListener("orientationchange", schedule);

    return () => {
      vv.removeEventListener("resize", schedule);
      vv.removeEventListener("scroll", schedule);
      window.removeEventListener("resize", schedule);
      window.removeEventListener("orientationchange", schedule);
      if (raf) window.cancelAnimationFrame(raf);
      root.style.removeProperty("--vv-occlusion");
    };
  }, []);

  return null;
}
