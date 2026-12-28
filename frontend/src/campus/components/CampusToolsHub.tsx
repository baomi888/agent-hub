"use client";

/**
 * 校园工具集 · 板块容器
 *
 * 职责只有两件：工具切换（含地址栏 ?tool= 状态）、渲染当前工具。
 * 任何具体业务逻辑都不写在这里 —— 这一层要薄，薄到换工具时不需要动它。
 *
 * 六个工具已全部迁移到新实现，旧的静态页 /tools.html 仍然保留但不再被这里引用。
 * 以后新增工具：在 ToolNav 的 TOOL_LIST 里加一条、在下面的 PANELS 里加一行即可。
 *
 * ★ 页头与滚动容器都**不在这里**（2026-11-13 第三轮）：
 *   页面并进了 (console) 路由组，滚动由 .console-scroll 提供、页头由 PageShell 提供、
 *   返回入口由侧栏 / 底部 tab 提供。这一层只管「切哪个工具」。
 *   再在这里开一层 height:100dvh 的话，就是外壳里套外壳 —— 两层滚动条。
 */

import { useCallback, useEffect, useRef, useState } from "react";
import type { ComponentType } from "react";
import GpaTool from "../tools/gpa/GpaTool";
import PomodoroTool from "../tools/pomodoro/PomodoroTool";
import ScheduleTool from "../tools/schedule/ScheduleTool";
import WordsTool from "../tools/words/WordsTool";
import DeadlineTool from "../tools/deadline/DeadlineTool";
import DrawTool from "../tools/draw/DrawTool";
import EventsTool from "../tools/events/EventsTool";
import ToolNav, { TOOL_LIST } from "./ToolNav";
import { subscribeExternalWrite } from "../storage";
import { CAMPUS_KEYS } from "../storage/keys";
import { pullCampusState } from "../sync";
import type { ToolId } from "../types";

const PANELS: Record<ToolId, ComponentType> = {
  gpa: GpaTool,
  pomodoro: PomodoroTool,
  schedule: ScheduleTool,
  words: WordsTool,
  deadline: DeadlineTool,
  draw: DrawTool,
  events: EventsTool,
};

const DEFAULT_TOOL: ToolId = "gpa";
const VALID_TOOLS = new Set<ToolId>(TOOL_LIST.map((tool) => tool.id));

/**
 * 从当前地址读工具 id；缺失或非法都返回 null，由调用方回退到默认工具。
 *
 * 只在客户端读（`window` 不存在时返回 null）：SSR 期间没有 URL 查询串，
 * 若在渲染期直接读，服务端渲染 gpa、客户端渲染番茄钟，会触发 hydration
 * mismatch。所以调用方放在 mount effect 里，不在渲染期调。
 *
 * 提醒的「开始专注」也靠它一步到位：通知点开带着 `?tool=pomodoro`，
 * 落地就在番茄钟上，不用用户自己再找一次。
 */
function toolFromLocation(): ToolId | null {
  if (typeof window === "undefined") return null;
  const raw = new URLSearchParams(window.location.search).get("tool");
  return raw !== null && VALID_TOOLS.has(raw as ToolId) ? (raw as ToolId) : null;
}

/** 用查询参数保存当前工具，保留 theme 等其他参数；push 用于用户切换，replace 用于首屏补齐 */
function writeToolToLocation(tool: ToolId, mode: "push" | "replace"): void {
  if (typeof window === "undefined") return;
  const url = new URL(window.location.href);
  if (url.searchParams.get("tool") === tool) return;
  url.searchParams.set("tool", tool);
  if (mode === "push") window.history.pushState({ tool }, "", url);
  else window.history.replaceState({ tool }, "", url);
}

/**
 * 哪些 localStorage 键归哪个工具管。
 *
 * 与 `sync.ts` 的 SYNC_KEYS 逐项对应（那份名单是「能上云的」，这份是「刷新时该叫醒谁」）。
 * 没列在这里的工具（GPA / 番茄钟 / 抽签）不走云同步 —— 番茄钟有自己的 focusSync，
 * 也绝不能因为一条外部通知被重挂：计时中的番茄钟重挂就等于清零。
 */
const TOOL_KEYS: Partial<Record<ToolId, readonly string[]>> = {
  schedule: [CAMPUS_KEYS.schedule, CAMPUS_KEYS.week, CAMPUS_KEYS.term],
  words: [CAMPUS_KEYS.words],
  deadline: [CAMPUS_KEYS.deadline],
};

/**
 * 此刻能不能**静默**重挂。
 *
 * 工具只在 mount effect 里读一次 localStorage（ScheduleTool / DeadlineTool / WordsTool 都是），
 * 所以「重新读」这件事只能靠重挂实现；而重挂会丢掉对话框里没提交的草稿、输入框里没保存的文字。
 * 因此三个条件任一成立就不许静默刷新：
 *
 *  1. 面板里开着弹窗（三个工具的弹窗都是 `[role="dialog"]` + `.campus-modal`）；
 *  2. 焦点在可输入元素上（光标在，说明用户正在写）；
 *  3. 本次挂载后已经产生过 input/change 事件（手机上没有稳定焦点，靠这条兜住）。
 */
function canRefreshQuietly(root: HTMLElement | null, typed: boolean): boolean {
  if (typed) return false;
  if (!root) return true;
  if (root.querySelector('[role="dialog"], .campus-modal')) return false;
  const el = document.activeElement as HTMLElement | null;
  if (!el || !root.contains(el)) return true;
  const tag = el.tagName;
  return !(
    tag === "INPUT" ||
    tag === "TEXTAREA" ||
    tag === "SELECT" ||
    el.isContentEditable
  );
}

export default function CampusToolsHub() {
  const [active, setActive] = useState<ToolId>(DEFAULT_TOOL);
  /** 自增即重挂当前工具：它自己的 mount effect 会重新读一次 localStorage */
  const [reload, setReload] = useState(0);
  /** 有外部更新但不适合静默刷新 —— 不动界面，挂一条提示等用户点 */
  const [stale, setStale] = useState(false);
  const panelRef = useRef<HTMLDivElement>(null);
  /** 本次挂载后用户在这个面板里输入过没有 */
  const typedRef = useRef(false);

  // 挂载时拉一次云端快照（规格 2.3）。未登录 / 接口没上线 / 断网都会被
  // `pullCampusState` 静默跳过 —— 这一页的核心承诺是"不登录也能用"，
  // 所以同步失败不能冒泡成任何可见错误。
  useEffect(() => {
    void pullCampusState();
  }, []);

  // 当前工具与地址栏 ?tool= 双向同步：首屏从 URL 恢复（提醒里的
  // ?tool=pomodoro 也走这条），用户切换时 push 一条历史，浏览器后退再读回来。
  // setState 推在 setTimeout(0) 里：本项目开了 react-hooks/set-state-in-effect，
  // 在 effect 体里同步 set 会判红（MailAccess 的倒计时是同一套处理）。
  useEffect(() => {
    let timer: number | undefined;
    const fromUrl = toolFromLocation();
    if (fromUrl === null) {
      writeToolToLocation(DEFAULT_TOOL, "replace");
    } else if (fromUrl !== DEFAULT_TOOL) {
      timer = window.setTimeout(() => setActive(fromUrl), 0);
    }
    const onPop = () => {
      setActive(toolFromLocation() ?? DEFAULT_TOOL);
    };
    window.addEventListener("popstate", onPop);
    return () => {
      window.removeEventListener("popstate", onPop);
      if (timer !== undefined) window.clearTimeout(timer);
    };
  }, []);

  const Panel = PANELS[active] ?? GpaTool;

  /*
   * 两个「会让工具重新读一次存档」的动作都从这里走。
   *
   * 不复位的事交给 effect 做会被 react-hooks/set-state-in-effect 判红（同步 setState
   * 在 effect 里等于级联渲染）；而这两个状态本来就和「重挂」是同一件事，
   * 放在触发点复位既更直接，也不会出现「先渲染一帧旧状态再纠正」。
   */
  const bumpReload = useCallback(() => {
    typedRef.current = false;
    setStale(false);
    setReload((n) => n + 1);
  }, []);

  const changeTool = useCallback(
    (id: ToolId) => {
      if (id === active) return;
      typedRef.current = false;
      setStale(false);
      setActive(id);
      writeToolToLocation(id, "push");
    },
    [active],
  );

  // 「用户正在用这个面板」的判定：面板内任何 input/change 都算（捕获阶段，React 拦不住）
  useEffect(() => {
    const el = panelRef.current;
    if (!el) return;
    const mark = () => {
      typedRef.current = true;
    };
    el.addEventListener("input", mark, true);
    el.addEventListener("change", mark, true);
    return () => {
      el.removeEventListener("input", mark, true);
      el.removeEventListener("change", mark, true);
    };
  }, [active, reload]);

  // 云端那份落地（或换账号被清空）时决定「怎么让眼前这份跟着变」。
  // 只处理当前挂着的工具：别的工具切过去时本来就重挂，会自己读到新值。
  useEffect(() => {
    const watched = new Set(TOOL_KEYS[active] ?? []);
    if (watched.size === 0) return;
    return subscribeExternalWrite((key) => {
      if (!watched.has(key)) return;
      if (canRefreshQuietly(panelRef.current, typedRef.current)) {
        bumpReload();
      } else {
        setStale(true);
      }
    });
  }, [active, bumpReload]);

  const label = TOOL_LIST.find((t) => t.id === active)?.label ?? "数据";

  return (
    /*
     * 根节点就是 .campus-shell —— 它承载六支工具身份色（--t-gpa 等）和按键配色，
     * 面板里的每一个颜色变量都从这里继承，所以这一层不能去。
     * 但它的 padding 在内嵌时是 0（见 campus.css 的 .campus-shell 注释）：
     * 外壳的 .console-scroll / .console-page 已经给过内边距，再叠一层就多出 28px。
     *
     * 不用 <main>：ConsoleLayout 里已经有一个 <main class="console-page">，
     * 一个页面只能有一个 main。
     */
    <div className="campus-shell">
      <ToolNav active={active} onChange={changeTool} />

      {/*
       * 外面这层 div 是 `display: contents`（campus.css 的 .campus-panel-slot），
       * 不产生盒子，所以版式与「Panel 直接挂在 shell 下」完全一致；
       * 它存在的唯一目的是给宿主一个可以 `contains()` 的边界（判焦点、判弹窗）。
       * 面板的 id / aria-labelledby 在各自工具根节点上，ToolNav 的 aria-controls
       * 直接指向它 —— 外层这里不再重复挂 id，避免同屏两个 campus-panel-* 撞 id。
       */}
      <div ref={panelRef} className="campus-panel-slot">
        <Panel key={reload} />
      </div>

      {stale ? (
        <div className="campus-remote" role="status">
          <span className="campus-remote-text">
            {label}在别处（另一台设备或另一个账号）已经变了。你正在这里编辑，先没动它。
          </span>
          <button
            type="button"
            className="campus-btn is-ghost campus-remote-btn"
            onClick={bumpReload}
          >
            载入新的
          </button>
          <button
            type="button"
            className="campus-remote-dismiss"
            onClick={() => setStale(false)}
          >
            先不看
          </button>
        </div>
      ) : null}
    </div>
  );
}
