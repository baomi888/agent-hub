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

export default function ViewportOcclusion() {
  useEffect(() => {
    const root = document.documentElement;
    const vv = window.visualViewport;
    if (!vv) return;

    // ① PWA / 原生壳：没有浏览器底栏可躲
    if (isInstalled()) {
      root.style.setProperty("--vv-occlusion", "0px");
      return () => root.style.removeProperty("--vv-occlusion");
    }

    let raf = 0;
    let last = -1;

    const apply = () => {
      raf = 0;
      const overlap = Math.round(window.innerHeight - (vv.height + (vv.offsetTop || 0)));
      const px = overlap >= MIN_PX && overlap <= MAX_PX ? overlap : 0;
      if (px === last) return;
      last = px;
      root.style.setProperty("--vv-occlusion", `${px}px`);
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
