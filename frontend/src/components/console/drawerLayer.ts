import { useEffect, useState } from "react";

/**
 * 抽屉层宿主（2026-12-26）：手机/平板的会话抽屉、资料库面板、抽屉遮罩
 * 都 portal 进这个挂在 body 下的容器。
 *
 * ★ 为什么不能留在原位（main.workbench-main / .console-shell 里）：
 *   iOS 26 的 WebKit 会把 `position:fixed` 的浮层锚到 **main 的盒子**
 *   （main 带 overflow-hidden + position:relative，真机实测抽屉被锚成
 *   [safe-top+12, main底]——账号块被裁掉点不到，资料库面板最后一张卡被切；
 *   而直接挂在 .console-scroll 下的 tabbar 不受影响）。portal 到 body 后，
 *   fixed 的锚定与 tabbar 同一层，任何祖先的怪癖都够不着它。
 *
 * ★ 为什么是共享单例容器而不是直接 portal 到 body：
 *   侧栏/面板的大量样式走 `.console-shell .side-left …` 这类后代选择器
 *   （workspace.css / study-library.css / scenes.css）。portal 宿主挂上
 *   .drawer-layer 类后，这些选择器用 `:is(.console-shell, .drawer-layer)`
 *   同时覆盖两种挂载位置，一份规则两头通用。
 *
 * SSR 水合前返回 null（调用方回退为原地渲染——手机首帧抽屉本来就是
 * translateX 藏起来的，不闪）；mount 后返回宿主 div。
 */
let host: HTMLElement | null = null;

function ensureHost(): HTMLElement {
  if (!host || !host.isConnected) {
    host = document.querySelector<HTMLElement>("body > .drawer-layer");
    if (!host) {
      host = document.createElement("div");
      host.className = "drawer-layer";
      document.body.appendChild(host);
    }
  }
  return host;
}

export function useDrawerLayer(): HTMLElement | null {
  const [el, setEl] = useState<HTMLElement | null>(null);
  useEffect(() => {
    setEl(ensureHost());
  }, []);
  return el;
}
