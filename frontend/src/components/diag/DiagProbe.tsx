"use client";

/* 设备探针（/diag）。
 *
 * 为什么要有这一页：iOS 的「Safari 浮动底栏占多高」「PWA 窗口边缘有没有内阴影」
 * 这两件事都没有任何 Web API 能直接问出来 —— env(safe-area-inset-bottom) 只反映
 * Home 指示条，不含浏览器栏。所以我们不能猜一个 56px 写死，只能让真机把数报上来。
 *
 * 三条色带负责"看"，下面的数字负责"量"：
 *   · 纯纸色带：和我们底色一致，雾在这里如果可见 → 雾盖在内容上
 *   · 纯黑带：系统做透光/玻璃时，黑边最容易看出亮度差
 *   · 8px 棋盘格：只要边缘的格子被抹成一片灰，就能反推模糊半径（糊掉几格 = 几 px）
 *
 * 输出必须是可截图的一屏：用户在 iPad 上没法复制粘贴给我，只能拍照。
 * 所以数字面板用 <pre> 固定格式，不做折叠、不做分页。
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { getRuntimeMode } from "@/lib/pwa";
import { readSafeInsets } from "@/lib/viewport";

type Sample = {
  displayStandalone: boolean;
  displayBrowser: boolean;
  navStandalone: string;
  innerW: number;
  innerH: number;
  vvW: number;
  vvH: number;
  vvOffsetTop: number;
  vvScale: number;
  screenW: number;
  screenH: number;
  dpr: number;
  insetTop: number;
  insetRight: number;
  insetBottom: number;
  insetLeft: number;
  innerHMax: number;
  barCollapse: number;
  ua: string;
  inputBox?: { top: number; bottom: number };
};

const ZERO: Sample = {
  displayStandalone: false,
  displayBrowser: false,
  navStandalone: "?",
  innerW: 0,
  innerH: 0,
  vvW: 0,
  vvH: 0,
  vvOffsetTop: 0,
  vvScale: 1,
  screenW: 0,
  screenH: 0,
  dpr: 1,
  insetTop: 0,
  insetRight: 0,
  insetBottom: 0,
  insetLeft: 0,
  innerHMax: 0,
  barCollapse: 0,
  ua: "",
};

export default function DiagProbe() {
  const [s, setS] = useState<Sample>(ZERO);
  const hMax = useRef(0);
  const width = useRef(0);
  const input = useRef<HTMLInputElement>(null);
  const [keyboardSample, setKeyboardSample] = useState<Sample | null>(null);
  const [copyStatus, setCopyStatus] = useState("");

  const [env, setEnv] = useState({
    shell: "(读中)",
    inApp: "-",
    standalone: "-",
    webview: "-",
    occlusion: "(无)",
    tabbarH: "(无)",
    chrome: "(无)",
    tabbarState: "(无)",
  });

  const measure = useCallback(() => {
    const vv = window.visualViewport;
    const ins = readSafeInsets();
    if (width.current !== window.innerWidth) {
      width.current = window.innerWidth;
      hMax.current = 0;
      setKeyboardSample(null);
    }
    // 当前方向内的最大高度，仅用于对比，可能包含地址栏或键盘变化。
    hMax.current = Math.max(hMax.current, window.innerHeight);
    const nav = (navigator as Navigator & { standalone?: boolean }).standalone;
    const sample: Sample = {
      displayStandalone: window.matchMedia("(display-mode: standalone)").matches,
      displayBrowser: window.matchMedia("(display-mode: browser)").matches,
      navStandalone: nav === undefined ? "undefined" : String(nav),
      innerW: window.innerWidth,
      innerH: window.innerHeight,
      vvW: Math.round(vv?.width ?? 0),
      vvH: Math.round(vv?.height ?? 0),
      vvOffsetTop: Math.round(vv?.offsetTop ?? 0),
      vvScale: Math.round((vv?.scale ?? 1) * 100) / 100,
      screenW: window.screen?.width ?? 0,
      screenH: window.screen?.height ?? 0,
      dpr: Math.round(window.devicePixelRatio * 100) / 100,
      insetTop: ins.top,
      insetRight: ins.right,
      insetBottom: ins.bottom,
      insetLeft: ins.left,
      innerHMax: hMax.current,
      barCollapse: hMax.current - window.innerHeight,
      ua: navigator.userAgent,
      inputBox: input.current ? {
        top: Math.round(input.current.getBoundingClientRect().top),
        bottom: Math.round(input.current.getBoundingClientRect().bottom),
      } : undefined,
    };
    setS(sample);
    if (document.activeElement === input.current && input.current) {
      setKeyboardSample(previous => {
        const visible = (value: Sample) => Math.min(value.innerH, value.vvH || value.innerH);
        return !previous || visible(sample) <= visible(previous) ? sample : previous;
      });
    }
    const cs = getComputedStyle(document.documentElement);
    const v = (n: string) => cs.getPropertyValue(n).trim() || "(无)";
    setEnv({
      shell: (window as unknown as { __zhisuiApp?: boolean }).__zhisuiApp === true ? "true" : "false/未注入",
      inApp: document.documentElement.classList.contains("in-app") ? "有" : "无",
      standalone: getRuntimeMode(),
      // 安卓 WebView 的 UA 会带 "; wv)"，浏览器不会
      webview: /\bwv\b/.test(navigator.userAgent) ? "是" : "否",
      occlusion: v("--vv-occlusion"),
      tabbarH: v("--tabbar-h"),
      chrome: v("--chat-dock-chrome"),
      tabbarState: document.documentElement.dataset.tabbar || "(无)",
    });
  }, []);


  useEffect(() => {
    let raf = 0;
    const onAny = () => {
      if (raf) return;
      raf = window.requestAnimationFrame(() => {
        raf = 0;
        measure();
      });
    };
    onAny();
    window.addEventListener("resize", onAny);
    window.addEventListener("scroll", onAny, { passive: true });
    window.addEventListener("pageshow", onAny);
    document.addEventListener("focusin", onAny);
    document.addEventListener("focusout", onAny);
    window.visualViewport?.addEventListener("resize", onAny);
    window.visualViewport?.addEventListener("scroll", onAny);
    return () => {
      window.removeEventListener("resize", onAny);
      window.removeEventListener("scroll", onAny);
      window.removeEventListener("pageshow", onAny);
      document.removeEventListener("focusin", onAny);
      document.removeEventListener("focusout", onAny);
      window.visualViewport?.removeEventListener("resize", onAny);
      window.visualViewport?.removeEventListener("scroll", onAny);
      if (raf) window.cancelAnimationFrame(raf);
    };
  }, [measure]);

  const report = () => {
    const { ua: _ua, ...current } = s;
    void _ua;
    const focused = keyboardSample ? {
      innerH: keyboardSample.innerH, vvH: keyboardSample.vvH, vvOffsetTop: keyboardSample.vvOffsetTop,
      vvScale: keyboardSample.vvScale, innerW: keyboardSample.innerW, inputBox: keyboardSample.inputBox,
    } : null;
    // UA hints are best-effort (OEM browsers may identify as Chrome).
    const browserHint = s.ua.match(/(?:MicroMessenger|MQQBrowser|UCBrowser|Quark|HuaweiBrowser|VivoBrowser|HeyTapBrowser|MiuiBrowser|SamsungBrowser|EdgA|EdgiOS|FxiOS|Firefox|CriOS|Chrome|Version)\/[\d.]+/gi) ?? [];
    return JSON.stringify({ runtime: env.standalone, browserHint, current, focused, capabilities: {
      visualViewport: !!window.visualViewport, dvh: !!window.CSS?.supports("height", "100dvh"),
      has: !!window.CSS?.supports("selector(:has(*))"), clipboard: !!navigator.clipboard,
    } }, null, 2);
  };

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(report());
      setCopyStatus("报告已复制");
    } catch {
      setCopyStatus("无法自动复制，请长按下方报告手动复制");
    }
  };

  return (
    <main className="dg-stage">
      <header className="dg-head">
        <h1 className="dg-title">设备探针</h1>
        <p className="dg-sub">
          把这一屏截图发我：上面三条色带看边缘，下面的数字是要抄的。
          <br />
          请在发生异常的浏览器或独立窗口中测量，并通过下方测试输入框复现键盘问题。
        </p>
      </header>

      {/* 色带：满幅、无内边距，故意铺到窗口最边上 */}
      <div className="dg-band dg-band--paper">
        <span>① 纸色 #EDE4C8</span>
      </div>
      <div className="dg-band dg-band--black">
        <span>② 纯黑 #000</span>
      </div>
      <div className="dg-band dg-band--checker">
        <span>③ 8px 棋盘格（边缘糊掉几格 = 模糊几个 px）</span>
      </div>

      <section className="dg-panel">
        <div className="dg-panel-head">
          <span>实测值</span>
          <button type="button" className="dg-btn" onClick={measure}>
            重新测量
          </button>
        </div>
        {/* 一行摘要：拍照给对方看的时候，最上面这行字足够大就能读清，
            下面的等宽表是给"要抄准"时用的 */}
        <p className="dg-key">
          H {s.innerH} · VV {s.vvH} · 高度差 {s.barCollapse} · 安全区下 {s.insetBottom} · PWA{" "}
          {s.displayStandalone ? "是" : "否"}
        </p>
        <pre className="dg-pre">{`显示模式 standalone : ${s.displayStandalone ? "是" : "否"}
显示模式 browser    : ${s.displayBrowser ? "是" : "否"}
navigator.standalone: ${s.navStandalone}

窗口 innerWidth×innerHeight : ${s.innerW} × ${s.innerH}
会话内最大 innerHeight     : ${s.innerHMax}
窗口高度较峰值缩小       : ${s.barCollapse} px

visualViewport     : ${s.vvW} × ${s.vvH}
visualViewport 顶偏移 : ${s.vvOffsetTop}
visualViewport 缩放   : ${s.vvScale}

screen             : ${s.screenW} × ${s.screenH}
devicePixelRatio   : ${s.dpr}

safe-area-inset 上/右/下/左 : ${s.insetTop} / ${s.insetRight} / ${s.insetBottom} / ${s.insetLeft} px`}</pre>
      </section>

      <section className="dg-panel">
        <div className="dg-panel-head"><span>键盘兼容性测试</span></div>
        <div className="dg-test">
          <label htmlFor="dg-keyboard-test">点击输入框弹出键盘（不需要输入文字）</label>
          <input id="dg-keyboard-test" ref={input} onFocus={() => setKeyboardSample(null)} type="text" autoComplete="off" placeholder="测试键盘" />
          <p>{keyboardSample ? `聚焦时窗口 ${keyboardSample.innerH} / 可视区 ${keyboardSample.vvH}px` : "尚未记录聚焦状态"}</p>
          <button type="button" className="dg-btn" onClick={copy}>复制诊断报告</button>
          <p role="status">{copyStatus}</p>
          <details><summary>查看可手动复制的报告</summary><pre className="dg-pre">{s.innerH > 0 ? report() : "等待测量"}</pre></details>
        </div>
      </section>

      <section className="dg-panel">
        <div className="dg-panel-head">
          <span>UA（判断系统版本用）</span>
        </div>
        <pre className="dg-pre dg-pre--ua">{s.ua}</pre>
      </section>

      <p className="dg-foot">这一页不需要登录，也不写任何数据。看完可以直接关掉。</p>

      {/* ★ 2026-12-01：应用端（Expo WebView）反馈「底部还有问题」时加的。
          判断壳/浏览器靠的是 window.__zhisuiApp，判断底部让位靠的是
          env(safe-area-inset-bottom) 与 --vv-occlusion。这三者只要有一项
          和真实情况不符，底部就会留白或被压 —— 与其猜，不如让这页自己报。 */}
      <section className="dg-panel">
        <div className="dg-panel-head"><span>环境判断（应用端问题先用这页定位）</span></div>
        <pre className="dg-pre">{`原生壳 __zhisuiApp : ${env.shell}
html.in-app          : ${env.inApp}
运行模式             : ${env.standalone}
UA 含 wv（安卓壳）    : ${env.webview}

--vv-occlusion       : ${env.occlusion}
--tabbar-h           : ${env.tabbarH}
--chat-dock-chrome   : ${env.chrome}
data-tabbar          : ${env.tabbarState}`}</pre>
      </section>
    </main>
  );
}
