"use client";

/**
 * 主聊天气泡里的动态画图卡片。
 *
 * 数据流（后端 ggb_draw 工具 → SSE ggb_card 帧 → 这里）：
 *   1. 卡片刚出现：自动抢占活跃位（setActiveGgbCard），挂 /aiggb/card.html iframe；
 *   2. iframe 内先加载 GeoGebra 引擎（GGBCanvas 内部自动重试脚本/applet 启动），
 *      就绪后发 ggb-card-canvas-ready，再跑 /api/ggb/agent/stream 画图；
 *   3. 完成后默认保持「交互演示」——最新卡片就是活跃卡片；
 *   4. 当另一张卡片抢走活跃位，本卡片通过 export 协议取走 png/xml 后卸载 iframe，退回静态预览；
 *   5. 点「交互演示」重新挂全新 iframe，用保存的 XML 恢复图形（不重复调模型）。
 *
 * 可靠性保障：
 *   - 分阶段看门狗：页面脚本（app-ready，20s）与画布引擎（canvas-ready，70s）各有超时；
 *   - 画布就绪前的加载故障、以及纯快照恢复故障自动重试最多 2 次（每次全新 iframe 实例）；
 *     已进入 Agent 作图阶段的失败绝不自动重跑（避免模型已被调用过却重烧 token），交用户手动重试；
 *   - 主动停止/降级时由父页面用 keepalive 发 /agent/cancel（iframe 内 JS 在卸载时不保证执行）；
 *   - 非配额类错误提供醒目的「重试」，恢复失败额外提供「重新生成」兜底。
 */

import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";

import {
  getActiveGgbCard,
  setActiveGgbCard,
  subscribeActiveGgbCard,
  tryMarkAutoStarted,
} from "./ggbCardStore";

/* 内联小图标（本项目聊天组件不用图标库，跟随 Bubble 的内联 SVG 风格） */
const IconSpinner = () => (
  <svg viewBox="0 0 24 24" fill="none" className="h-3 w-3 animate-spin" aria-hidden="true">
    <circle cx="12" cy="12" r="9" stroke="currentColor" strokeWidth="3" opacity="0.25" />
    <path d="M21 12a9 9 0 0 0-9-9" stroke="currentColor" strokeWidth="3" strokeLinecap="round" />
  </svg>
);
const IconExpand = () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className="h-3 w-3" aria-hidden="true">
    <path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7" />
  </svg>
);
const IconStop = () => (
  <svg viewBox="0 0 24 24" fill="currentColor" className="h-3 w-3" aria-hidden="true">
    <rect x="6" y="6" width="12" height="12" rx="1.5" />
  </svg>
);
const IconPointer = () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" className="h-5 w-5" aria-hidden="true">
    <path d="M9 3.5v9.4L5.8 10a1.8 1.8 0 0 0-2.6 2.4l5.6 7.3a3 3 0 0 0 2.4 1.2h4.9a3 3 0 0 0 2.9-2.2l1.5-5.4a2 2 0 0 0-1.6-2.5l-6.4-1.2" />
    <path d="M9 3.5v9" />
  </svg>
);
const IconAlert = () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className="h-5 w-5 flex-none text-red-500" aria-hidden="true">
    <circle cx="12" cy="12" r="9" />
    <path d="M12 8v4M12 16h.01" />
  </svg>
);

export interface GgbCardRuntime {
  png: string | null;
  xml: string | null;
  b64?: string | null;
  appMode: "2d" | "3d";
}

type CardPhase = "idle" | "boot" | "running" | "live" | "static";
type LoadStage = "page" | "engine" | "agent" | "restore";

interface CardMessage {
  type: string;
  ok?: boolean;
  png?: string;
  xml?: string;
  b64?: string | null;
  appMode?: "2d" | "3d";
  restored?: boolean;
  partial?: boolean;
  retryable?: boolean;
  name?: string;
  status?: string;
  message?: string;
  session_id?: string | null;
}

type ActivateInit =
  | { restore: GgbCardRuntime; runQuestion?: undefined; runAppMode?: "2d" | "3d" }
  | { restore?: undefined; runQuestion: string; runAppMode?: "2d" | "3d" };

const CARD_URL = "/aiggb/card.html";
/** 等 iframe 回 export 的窗口：太短会拿不到状态，太长切卡会卡手 */
const EXPORT_TIMEOUT_MS = 2000;
/** iframe HTML/JS 就绪（app-ready）最长等待 */
const APP_READY_TIMEOUT_MS = 20000;
/** GeoGebra 引擎就绪（canvas-ready）最长等待（iframe 内单次 20s 快速失败 + SDK 脚本加载） */
const CANVAS_READY_TIMEOUT_MS = 40000;
/** 瞬时加载/连接错误自动重试次数上限 */
const MAX_AUTO_RETRY = 2;

export function stripGgbCards(content: string): {
  text: string;
  cards: { question: string; appMode?: "2d" | "3d" }[];
} {
  const cards: { question: string; appMode?: "2d" | "3d" }[] = [];
  const segRe = /<!--ggbcard:([\s\S]*?)-->/g;
  let m: RegExpExecArray | null;
  while ((m = segRe.exec(content)) !== null) {
    const seg = m[1];
    const i = seg.indexOf("[");
    const j = seg.lastIndexOf("]");
    if (i < 0 || j <= i) continue;
    try {
      const data = JSON.parse(
        seg.slice(i, j + 1).replace(/\\u003c/g, "<").replace(/\\u003e/g, ">")
      );
      if (Array.isArray(data)) {
        for (const item of data) {
          if (item && typeof item === "object" && typeof item.question === "string") {
            cards.push({
              question: item.question,
              appMode: item.appMode === "3d" ? "3d" : item.appMode === "2d" ? "2d" : undefined,
            });
          }
        }
      }
    } catch {
      /* 残缺标记跳过，与后端 extract 行为一致 */
    }
  }
  const text = content
    .replace(/\n?<!--ggbcard:[\s\S]*?-->/g, "")
    .replace(/\[GGB_TASK_(CREATED|DENIED|ERROR)\]\s*/g, "")
    .trimEnd();
  return { text, cards };
}

function defaultRetryable(msg: string): boolean {
  return !/权限|无权|配额|quota|403|401|限流|rate.?limit|429|余额|insufficient/i.test(msg);
}

/** 由父页面直接发取消（带 keepalive，不依赖即将卸载的 iframe 内部 fetch） */
function cancelRunOnServer(sessionId: string | null) {
  if (!sessionId) return;
  try {
    void fetch("/api/ggb/agent/cancel", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      keepalive: true,
      body: JSON.stringify({ session_id: sessionId }),
    }).catch(() => {});
  } catch {
    /* 忽略 */
  }
}

export function GGBFigureCard({ cardKey, question, appMode, autoStart }: {
  cardKey: string;
  question: string;
  /** 目标画布维度（来自 ggb_draw 的 app_mode 或后端关键词兜底），缺省 2D */
  appMode?: "2d" | "3d";
  /** SSE 实时到达的卡片自动开始画图；刷新恢复的卡片等用户点 */
  autoStart: boolean;
}) {
  const active = useSyncExternalStore(subscribeActiveGgbCard, getActiveGgbCard) === cardKey;

  const [phase, setPhase] = useState<CardPhase>("idle");
  const [stage, setStage] = useState<LoadStage>("page");
  const [iframeMounted, setIframeMounted] = useState(false);
  const [iframeKey, setIframeKey] = useState(0);
  const [iframeSrc, setIframeSrc] = useState(`${CARD_URL}?appMode=${appMode === "3d" ? "3d" : "2d"}`);
  const [png, setPng] = useState<string | null>(null);
  const [runtime, setRuntime] = useState<GgbCardRuntime>({ png: null, xml: null, appMode: "2d" });
  const [toolCount, setToolCount] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [retryHint, setRetryHint] = useState<string | null>(null);

  const iframeRef = useRef<HTMLIFrameElement | null>(null);
  const initSentRef = useRef(false);
  const appReadySeenRef = useRef(false);
  const canvasReadySeenRef = useRef(false);
  const pendingExportRef = useRef<((d: CardMessage | null) => void) | null>(null);
  const appTimerRef = useRef<number | null>(null);
  const canvasTimerRef = useRef<number | null>(null);
  const retryTimerRef = useRef<number | null>(null);
  const autoRetryCountRef = useRef(0);
  const genRef = useRef(0); // 每次 activate 递增：作废所有旧代次的定时器/异步回调
  const lastInitRef = useRef<ActivateInit | null>(null);
  const sessionIdRef = useRef<string | null>(null);

  const phaseRef = useRef<CardPhase>(phase);
  phaseRef.current = phase;
  const activeRef = useRef(active);
  activeRef.current = active;
  const iframeMountedRef = useRef(iframeMounted);
  iframeMountedRef.current = iframeMounted;
  const pngRef = useRef(png);
  pngRef.current = png;
  const runtimeRef = useRef(runtime);
  runtimeRef.current = runtime;

  const clearTimers = useCallback(() => {
    if (appTimerRef.current !== null) { window.clearTimeout(appTimerRef.current); appTimerRef.current = null; }
    if (canvasTimerRef.current !== null) { window.clearTimeout(canvasTimerRef.current); canvasTimerRef.current = null; }
  }, []);

  const postToCard = useCallback((msg: Record<string, unknown>) => {
    iframeRef.current?.contentWindow?.postMessage(msg, window.location.origin);
  }, []);

  const doActivate = useCallback((init: ActivateInit, keepRetryCount: boolean) => {
    clearTimers();
    if (retryTimerRef.current !== null) { window.clearTimeout(retryTimerRef.current); retryTimerRef.current = null; }
    genRef.current += 1;
    const myGen = genRef.current;
    if (!keepRetryCount) autoRetryCountRef.current = 0;
    lastInitRef.current = init;
    sessionIdRef.current = null;

    setActiveGgbCard(cardKey);
    const bootMode = init.restore ? init.restore.appMode : init.runAppMode;
    setIframeSrc(`${CARD_URL}?appMode=${bootMode === "3d" ? "3d" : "2d"}`);

    initSentRef.current = false;
    appReadySeenRef.current = false;
    canvasReadySeenRef.current = false;
    setError(null);
    setRetryHint(null);
    setToolCount(0);
    setStage(init.restore ? "restore" : "page");
    setPhase(init.restore ? "boot" : "running");
    setIframeKey(k => k + 1);
    setIframeMounted(true);

    appTimerRef.current = window.setTimeout(() => {
      if (myGen !== genRef.current || appReadySeenRef.current || !activeRef.current) return;
      handleFailureRef.current("画布页面加载超时（未能收到就绪信号）", true);
    }, APP_READY_TIMEOUT_MS);
    canvasTimerRef.current = window.setTimeout(() => {
      if (myGen !== genRef.current || canvasReadySeenRef.current || !activeRef.current) return;
      handleFailureRef.current("GeoGebra 画布引擎加载超时", true);
    }, CANVAS_READY_TIMEOUT_MS);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cardKey, clearTimers]);

  const handleFailure = useCallback((message: string, retryable: boolean) => {
    clearTimers();
    // 只有「还没开始调模型的阶段」（iframe 页面 / GeoGebra 引擎加载）或「纯快照恢复」
    // 才允许自动重试；一旦 canvas-ready 已发出（即将或已经调用模型），自动重跑会重复消耗 token。
    const canAutoRetrySafely =
      !!lastInitRef.current &&
      (!!lastInitRef.current.restore || !canvasReadySeenRef.current);
    if (retryable && canAutoRetrySafely && autoRetryCountRef.current < MAX_AUTO_RETRY && lastInitRef.current) {
      autoRetryCountRef.current += 1;
      const n = autoRetryCountRef.current;
      const myGen = genRef.current;
      setError(null);
      setRetryHint(`画布加载异常，正在自动重试（${n}/${MAX_AUTO_RETRY}）…`);
      setIframeMounted(false); // 立即释放失败实例（尤其 3D WebGL context）
      setPhase("boot");
      retryTimerRef.current = window.setTimeout(() => {
        retryTimerRef.current = null;
        if (myGen !== genRef.current || !lastInitRef.current) return;
        doActivate(lastInitRef.current, true);
      }, 1200 * n);
      return;
    }
    setRetryHint(null);
    setError(message);
    setIframeMounted(false);
    setPhase(pngRef.current || runtimeRef.current.xml || runtimeRef.current.b64 ? "static" : "idle");
  }, [clearTimers, doActivate]);

  const handleFailureRef = useRef(handleFailure);
  handleFailureRef.current = handleFailure;

  const activateWith = useCallback((init: ActivateInit) => doActivate(init, false), [doActivate]);

  // 自动启动（仅一次）：新卡片出现时抢占活跃位 → 旧活跃卡自动降级
  useEffect(() => {
    if (autoStart && tryMarkAutoStarted(cardKey)) {
      activateWith({ runQuestion: question, runAppMode: appMode });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // 组件卸载清理所有定时器
  useEffect(() => {
    return () => {
      genRef.current += 1;
      clearTimers();
      if (retryTimerRef.current !== null) window.clearTimeout(retryTimerRef.current);
      pendingExportRef.current?.(null);
      pendingExportRef.current = null;
    };
  }, [clearTimers]);

  // 失去活跃位：导出当前状态 → 取消仍在跑的后端会话 → 卸载 iframe → 静态预览
  useEffect(() => {
    if (active) return;
    const ph = phaseRef.current;
    if (ph !== "live" && ph !== "running" && ph !== "boot") return;
    const myGen = genRef.current;
    let cancelled = false;
    clearTimers();
    if (retryTimerRef.current !== null) { window.clearTimeout(retryTimerRef.current); retryTimerRef.current = null; }

    const exported = new Promise<CardMessage | null>((resolve) => {
      pendingExportRef.current = resolve;
      window.setTimeout(() => resolve(null), EXPORT_TIMEOUT_MS);
    });
    postToCard({ type: "ggb-card-export-request" });

    // 父窗口直接通知后端停止（iframe 即将销毁，内部请求不可靠）
    cancelRunOnServer(sessionIdRef.current);

    void exported.then((d) => {
      pendingExportRef.current = null;
      if (cancelled || myGen !== genRef.current || activeRef.current) return;
      const got = !!(d && d.ok !== false && (d.png || d.xml || d.b64));
      const finalPng = (got && d?.png) || pngRef.current;
      const finalXml = (got && d?.xml) || runtimeRef.current.xml;
      const finalB64 = (got && d?.b64) || runtimeRef.current.b64 || null;
      if (finalPng || finalXml || finalB64) {
        setPng(finalPng || null);
        setRuntime({
          png: finalPng || null,
          xml: finalXml || null,
          b64: finalB64,
          appMode: d?.appMode === "3d" ? "3d" : runtimeRef.current.appMode,
        });
      }
      setIframeMounted(false);
      setPhase(finalPng || finalXml || finalB64 ? "static" : "idle");
    });
    return () => {
      cancelled = true;
      pendingExportRef.current = null;
    };
  }, [active, clearTimers, postToCard]);

  // iframe 消息（通过 ref 读取最新状态，避免频繁重绑监听）
  useEffect(() => {
    if (!iframeMounted) return;
    const onMsg = (e: MessageEvent) => {
      if (e.source !== iframeRef.current?.contentWindow) return;
      const d = e.data as CardMessage | null;
      if (!d || typeof d !== "object") return;
      switch (d.type) {
        case "ggb-card-app-ready": {
          if (initSentRef.current) return;
          initSentRef.current = true;
          appReadySeenRef.current = true;
          if (appTimerRef.current !== null) { window.clearTimeout(appTimerRef.current); appTimerRef.current = null; }
          const init = lastInitRef.current;
          if (!init) return;
          setStage(init.restore ? "restore" : "engine");
          if (init.restore) {
            postToCard({
              type: "ggb-card-init",
              mode: "restore",
              xml: init.restore.xml || "",
              b64: init.restore.b64 || null,
              appMode: init.restore.appMode,
            });
          } else {
            setPhase("running");
            postToCard({
              type: "ggb-card-init",
              mode: "run",
              question: init.runQuestion,
              appMode: init.runAppMode === "3d" ? "3d" : "2d",
            });
          }
          break;
        }
        case "ggb-card-canvas-ready": {
          canvasReadySeenRef.current = true;
          if (canvasTimerRef.current !== null) { window.clearTimeout(canvasTimerRef.current); canvasTimerRef.current = null; }
          setStage(lastInitRef.current?.restore ? "restore" : "agent");
          break;
        }
        case "ggb-card-session": {
          if (d.session_id) sessionIdRef.current = d.session_id;
          break;
        }
        case "ggb-card-tool": {
          if (d.status === "running") setToolCount((n) => n + 1);
          break;
        }
        case "ggb-card-done": {
          clearTimers();
          autoRetryCountRef.current = 0;
          if (d.session_id) sessionIdRef.current = d.session_id;
          const nextXml = d.xml || runtimeRef.current.xml || null;
          const nextB64 = d.b64 || runtimeRef.current.b64 || null;
          const nextPng = d.png || pngRef.current;
          setPng(nextPng);
          setRuntime({
            png: nextPng,
            xml: nextXml,
            b64: nextB64,
            appMode: d.appMode === "3d" ? "3d" : "2d",
          });
          setError(null);
          setRetryHint(null);
          setPhase(activeRef.current ? "live" : "static");
          break;
        }
        case "ggb-card-error": {
          const msg = d.message || "画图出错";
          handleFailureRef.current(msg, typeof d.retryable === "boolean" ? d.retryable : defaultRetryable(msg));
          break;
        }
        case "ggb-card-export": {
          pendingExportRef.current?.(d);
          pendingExportRef.current = null;
          break;
        }
        default:
          break;
      }
    };
    window.addEventListener("message", onMsg);
    return () => window.removeEventListener("message", onMsg);
  }, [iframeMounted, clearTimers, postToCard]);

  const stopRun = useCallback(() => {
    // 先让后端停掉模型/工具循环，再借 setActiveGgbCard(null) 走「导出部分成果 → 静态预览」统一路径
    cancelRunOnServer(sessionIdRef.current);
    postToCard({ type: "ggb-card-cancel" });
    setActiveGgbCard(null);
  }, [postToCard]);

  const openFullscreen = useCallback(() => {
    window.open("/ggb", "_blank");
  }, []);

  const retryLast = useCallback(() => {
    if (lastInitRef.current) activateWith(lastInitRef.current);
    else activateWith({ runQuestion: question, runAppMode: appMode });
  }, [activateWith, appMode, question]);

  const regenerateFresh = useCallback(() => {
    activateWith({ runQuestion: question, runAppMode: appMode });
  }, [activateWith, appMode, question]);

  const showSpinner = phase === "boot" || phase === "running";
  const stageLabel =
    retryHint
      ? retryHint
      : stage === "page"
        ? "加载画布页面…"
        : stage === "engine"
          ? "加载 GeoGebra 画布引擎…"
          : stage === "restore"
            ? "画布已就绪 · 正在恢复图形…"
            : "画布已就绪 · Agent 作图中";

  const lastWasRestore = lastInitRef.current?.restore != null;
  const showBigError = !iframeMounted && !!error;

  return (
    <div className="ggb-card mt-2 overflow-hidden rounded-xl border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-900">
      <div className="ggb-card-stage relative h-72 w-full bg-white sm:h-96 dark:bg-slate-950">
        {iframeMounted ? (
          <iframe
            key={iframeKey}
            ref={iframeRef}
            src={iframeSrc}
            title="GeoGebra 画图卡片"
            className="h-full w-full border-0"
          />
        ) : showBigError && !png ? (
          <div className="flex h-full w-full flex-col items-center justify-center gap-3 px-6 text-center">
            <IconAlert />
            <p className="line-clamp-3 text-xs leading-relaxed text-slate-600 dark:text-slate-300">{error}</p>
            <div className="flex flex-wrap items-center justify-center gap-2">
              <button
                type="button"
                onClick={retryLast}
                className="rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-sky-500"
              >
                重试
              </button>
              {lastWasRestore && (
                <button
                  type="button"
                  onClick={regenerateFresh}
                  className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs text-slate-700 hover:bg-slate-50 dark:border-slate-600 dark:text-slate-200 dark:hover:bg-slate-800"
                >
                  重新生成
                </button>
              )}
            </div>
          </div>
        ) : png ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={png} alt={`GeoGebra 图形：${question.slice(0, 40)}`} className="h-full w-full object-contain" />
        ) : (
          <div className="flex h-full w-full flex-col items-center justify-center gap-2 text-sm text-slate-500 dark:text-slate-400">
            {showSpinner ? <IconSpinner /> : <IconPointer />}
            <span>{showSpinner ? stageLabel : "图形尚未生成（页面刷新后不保留交互快照）"}</span>
          </div>
        )}

        {showSpinner && iframeMounted && (
          <div className="pointer-events-none absolute inset-x-0 bottom-3 flex justify-center">
            <div className="inline-flex items-center gap-2 rounded-full bg-slate-900/80 px-3 py-1.5 text-xs text-slate-100">
              <IconSpinner />
              <span>
                {stageLabel}
                {!retryHint && toolCount > 0 ? ` · 已 ${toolCount} 步` : ""}
              </span>
            </div>
          </div>
        )}

        {phase === "live" && (
          <div className="absolute right-2 top-2 flex items-center gap-1.5">
            <span className="rounded-full bg-emerald-600/90 px-2 py-0.5 text-[11px] font-medium text-white">
              交互演示中
            </span>
            <button
              type="button"
              title="在新窗口打开完整画板工作台"
              onClick={openFullscreen}
              className="rounded-full bg-slate-900/70 p-1.5 text-white hover:bg-slate-900"
            >
              <IconExpand />
            </button>
          </div>
        )}

        {error && png && !iframeMounted && (
          <div className="absolute inset-x-0 top-2 mx-auto flex max-w-[94%] items-center justify-between gap-2 rounded-lg bg-red-600/90 px-3 py-1.5 text-xs text-white shadow">
            <span className="line-clamp-2">{error}</span>
            <button
              type="button"
              onClick={retryLast}
              className="flex-none rounded bg-white/20 px-2 py-0.5 font-medium hover:bg-white/30"
            >
              重试
            </button>
          </div>
        )}
      </div>

      <div className="ggb-card-bar flex items-center justify-between gap-2 border-t border-slate-200 px-3 py-2 dark:border-slate-700">
        <span className="truncate text-xs text-slate-500 dark:text-slate-400" title={question}>
          {question}
        </span>
        <div className="flex flex-none items-center gap-1.5">
          {showSpinner && (
            <button
              type="button"
              onClick={stopRun}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-2 py-1 text-xs text-slate-600 hover:bg-slate-50 dark:border-slate-600 dark:text-slate-300 dark:hover:bg-slate-800"
            >
              <IconStop /> 停止
            </button>
          )}
          {phase === "live" ? (
            <button
              type="button"
              onClick={() => setActiveGgbCard(null)}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-2 py-1 text-xs text-slate-600 hover:bg-slate-50 dark:border-slate-600 dark:text-slate-300 dark:hover:bg-slate-800"
            >
              收起为预览
            </button>
          ) : !showBigError ? (
            <button
              type="button"
              onClick={() =>
                activateWith(
                  runtime.xml || runtime.b64
                    ? { restore: runtime }
                    : { runQuestion: question, runAppMode: appMode }
                )
              }
              className="inline-flex items-center gap-1 rounded-lg bg-sky-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-sky-500"
            >
              {runtime.xml || runtime.b64 ? "交互演示" : "生成图形"}
            </button>
          ) : null}
        </div>
      </div>
    </div>
  );
}

export default GGBFigureCard;
