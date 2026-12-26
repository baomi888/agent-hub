"use client";

/**
 * 一轮多题回答的题号导航条（豆包式）+ 两种阅读方式。
 *
 * 解决的事：拍照提问一页作业（比如第 6、7 题）时，回答会很长，用户想直接
 * 看第 7 题，不该一路往下翻。回复最前面给一排「第 6 题 / 第 7 题」。
 *
 * 两种阅读方式都保留（2026-12-25）：
 *   · 连排 long   —— 全部题解排成一整串，点题号滚到对应分节，滚到哪儿亮到哪儿；
 *   · 单题 single —— 一次只渲染一道题，点题号（或底部上一题/下一题）切换。
 *   默认规则在 Bubble：多题回答一律先给单题（用户点了切换才看连排）；
 *   用户点过切换后按本地偏好走（baomi.qmode），两个习惯都留得住。
 *
 * 两个刻意的边界：
 *   1. **只认标题形态，不认普通有序列表**。解题步骤里「1. 2. 3.」极常见，
 *      放行会把一道题的步骤误判成四道题，导航条立刻变成噪音。
 *   2. **少于 2 题不出现**。一道题的回答不需要导航条，多一个控件就是多一份干扰。
 *
 * 不改 content.tsx 的 markdown 渲染器：连排模式靠 DOM 扫描已渲染的 .md-h 打锚点；
 * 单题模式用 splitQuestionMarkdown 按同一套标题规则切原文，只渲染当前那一节。
 */

import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
  type RefObject,
} from "react";

export interface QuestionSection {
  /** 题号（如 6） */
  num: number;
  /** 展示文案（如「第 6 题」） */
  label: string;
}

/** 单题模式的一节：题号 + 从标题行起的 markdown 原文 */
export interface QuestionBlock extends QuestionSection {
  text: string;
}

export interface QuestionSplit {
  /** 第一道题标题之前的开场白（如「以下是这页作业的解答：」），没有就空串 */
  intro: string;
  /** 按出现顺序切好的题块；少于 2 题时为空数组（与 parseQuestionSections 同口径） */
  blocks: QuestionBlock[];
}

export type QuestionViewMode = "long" | "single";

// 三类标题形态，按优先级依次匹配单行：
//   ## 第 6 题 / ### 第6题：...
//   ## 6. 如图所示… / ## 7、…
//   **第 6 题**（无 # 的加粗分节）
const Q_HEAD_NUM = /^\s*#{1,6}\s*第\s*(\d{1,3})\s*题(?=$|[\s:：,，、.．)）\-—])/;
const Q_HEAD_ORD = /^\s*#{1,6}\s*(\d{1,3})\s*[.、)]\s+\S/;
const Q_BOLD_NUM = /^\s*\*\*\s*第\s*(\d{1,3})\s*题\s*\*\*/;

interface QuestionHead {
  num: number;
  /** 标题所在行下标 */
  line: number;
}

/**
 * 扫出题号分节标题行。去重、过滤无意义的题号；围栏代码块里的 # 不算标题
 * （与 content.tsx 的 renderMarkdown 解析顺序一致：``` 行开/关围栏）。
 * 解析与切分共用这一份扫描，保证导航条上的 chip 和单题块永远对得上。
 */
function scanQuestionHeads(text: string): { lines: string[]; heads: QuestionHead[] } {
  const lines = text ? text.split(/\r?\n/) : [];
  const seen = new Set<number>();
  const heads: QuestionHead[] = [];
  let fence = false;
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (/^\s*```/.test(line)) {
      fence = !fence;
      continue;
    }
    if (fence) continue;
    const m = Q_HEAD_NUM.exec(line) || Q_BOLD_NUM.exec(line) || Q_HEAD_ORD.exec(line);
    if (!m) continue;
    const num = Number(m[1]);
    // 题号 0 没有意义；>99 的通常是年份/页码而非题目
    if (!num || num > 99 || seen.has(num)) continue;
    seen.add(num);
    heads.push({ num, line: i });
  }
  return { lines, heads };
}

/**
 * 从助手正文里按顺序解析题号分节。去重、只保留 ≥2 题的结果。
 * 导出给守卫测试直接用，避免测试去猜正则。
 */
export function parseQuestionSections(text: string): QuestionSection[] {
  const out: QuestionSection[] = scanQuestionHeads(text).heads.map((h) => ({
    num: h.num,
    label: `第 ${h.num} 题`,
  }));
  return out.length >= 2 ? out : [];
}

/**
 * 按题号把整段 markdown 原文切成「开场白 + 每道题一节」。
 * 单题模式只把当前这一节的原文交给 renderMarkdown，所以数学公式、表格、列表
 * 都还是走原来的渲染器，不会因为切分掉格式。
 */
export function splitQuestionMarkdown(text: string): QuestionSplit {
  const { lines, heads } = scanQuestionHeads(text);
  if (heads.length < 2) return { intro: "", blocks: [] };
  const intro = lines.slice(0, heads[0].line).join("\n").trim();
  const blocks: QuestionBlock[] = heads.map((h, i) => {
    const end = i + 1 < heads.length ? heads[i + 1].line : lines.length;
    return {
      num: h.num,
      label: `第 ${h.num} 题`,
      text: lines.slice(h.line, end).join("\n").trim(),
    };
  });
  return { intro, blocks };
}

// DOM 里的 .md-h 已经渲染成纯文本（# 与 ** 都被 markdown 解析器吃掉），
// 所以定位标题要用"无标记"版本，不能拿源码正则直接套 textContent。
const Q_TEXT_NUM = /^\s*第\s*(\d{1,3})\s*题(?=$|[\s:：,，、.．)）\-—])/;
const Q_TEXT_ORD = /^\s*(\d{1,3})\s*[.、)]\s+\S/;

/** 与解析同序地从正文容器里找出对应标题节点 */
function collectTargets(root: HTMLElement, sections: QuestionSection[]): HTMLElement[] {
  const heads = Array.from(root.querySelectorAll<HTMLElement>(".md-h"));
  const out: HTMLElement[] = [];
  let from = 0;
  for (const s of sections) {
    const hit = heads.find((h, i) => {
      if (i < from) return false;
      const t = (h.textContent || "").trim().replace(/^\*\*|\*\*$/g, "");
      if (Q_TEXT_NUM.test(t)) return Number(Q_TEXT_NUM.exec(t)![1]) === s.num;
      if (Q_TEXT_ORD.test(t)) return Number(Q_TEXT_ORD.exec(t)![1]) === s.num;
      return false;
    });
    if (hit) {
      from = heads.indexOf(hit) + 1;
      out.push(hit);
    }
  }
  return out;
}

interface Props {
  sections: QuestionSection[];
  /** 包含导航条与正文的外层容器，用来定位 .md-h */
  bodyRef: RefObject<HTMLDivElement | null>;
  /** 跳转前回调（如展开被折叠的长文） */
  onBeforeJump?: () => void;
  /** 阅读方式：long=连排滚动跳转（默认，兼容旧调用）；single=一次只显示一题 */
  mode?: QuestionViewMode;
  /** single 模式下当前显示的题号 */
  activeNum?: number;
  /** single 模式下点了某个题号 */
  onSelect?: (num: number) => void;
  /** 切换阅读方式时回调，num 是切换后应该落在的题号 */
  onModeChange?: (mode: QuestionViewMode, num: number) => void;
  /** 是否显示「单题 / 连排」切换（流式期间不切，避免正文跳动） */
  canToggle?: boolean;
}

export default function QuestionNav({
  sections,
  bodyRef,
  onBeforeJump,
  mode = "long",
  activeNum,
  onSelect,
  onModeChange,
  canToggle = false,
}: Props) {
  const [active, setActive] = useState<number>(sections[0]?.num ?? 0);
  const targetsRef = useRef<HTMLElement[]>([]);
  const rafRef = useRef(0);
  // 点题号后短暂锁住高亮：平滑滚动经过前一题时，别把刚点中的题号闪掉
  const lockUntil = useRef(0);
  const prevMode = useRef<QuestionViewMode>(mode);
  const activeNumRef = useRef<number | undefined>(activeNum);
  activeNumRef.current = activeNum;

  const key = useMemo(() => sections.map((s) => s.num).join(","), [sections]);

  const syncActive = useCallback(() => {
    // 单题模式没有可滚动的多节正文，高亮由 activeNum 决定
    if (mode === "single") return;
    if (Date.now() < lockUntil.current) return;
    const targets = targetsRef.current;
    if (!targets.length) return;
    const root = bodyRef.current;
    // 找到真正滚动的祖先（消息区 .chat-scroll 或 window）
    let scroller: HTMLElement | null = root?.parentElement ?? null;
    while (scroller && scroller.scrollHeight <= scroller.clientHeight + 20) {
      scroller = scroller.parentElement;
    }
    const base = scroller ? scroller.getBoundingClientRect().top : 0;
    const line = base + (scroller ? Math.min(140, scroller.clientHeight * 0.28) : 120);
    let cur = Number(targets[0].dataset.qsec || sections[0]?.num || 0);
    for (const el of targets) {
      if (el.getBoundingClientRect().top <= line) {
        cur = Number(el.dataset.qsec || cur);
      }
    }
    setActive(cur);
  }, [bodyRef, sections, mode]);

  const flash = (target: HTMLElement) => {
    target.classList.add("is-q-hit");
    window.setTimeout(() => target.classList.remove("is-q-hit"), 1200);
  };

  // 流式输出时正文会不断长高：内容签名变了就重新打锚点。
  // 单题模式（连排→单题→连排 切回）时正文刚换回整篇，要按刚才在看的题号落位。
  useEffect(() => {
    const root = bodyRef.current;
    const cameFrom = prevMode.current;
    prevMode.current = mode;
    if (!root || !sections.length || mode === "single") {
      targetsRef.current = [];
      return;
    }
    const targets = collectTargets(root, sections);
    targets.forEach((el, i) => {
      el.id = `qsec-${sections[i].num}`;
      el.dataset.qsec = String(sections[i].num);
    });
    targetsRef.current = targets;
    if (cameFrom === "single" && activeNumRef.current != null) {
      const target = targets.find((el) => el.dataset.qsec === String(activeNumRef.current));
      if (target) {
        lockUntil.current = Date.now() + 1000;
        setActive(activeNumRef.current);
        window.requestAnimationFrame(() => {
          target.scrollIntoView({ block: "start" });
          flash(target);
        });
        return;
      }
    }
    // 延迟一帧等布局稳定，避免按上一次的高度算 active
    const t = window.setTimeout(() => syncActive(), 60);
    return () => window.clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [bodyRef, key, mode]);

  useEffect(() => {
    if (!sections.length) return;
    const scroller = (() => {
      let el: HTMLElement | null = bodyRef.current?.parentElement ?? null;
      while (el && el.scrollHeight <= el.clientHeight + 20) el = el.parentElement;
      return el;
    })();
    const poke = () => {
      if (rafRef.current) return;
      rafRef.current = window.requestAnimationFrame(() => {
        rafRef.current = 0;
        syncActive();
      });
    };
    (scroller || window).addEventListener("scroll", poke, { passive: true });
    window.addEventListener("resize", poke);
    return () => {
      (scroller || window).removeEventListener("scroll", poke);
      window.removeEventListener("resize", poke);
      if (rafRef.current) window.cancelAnimationFrame(rafRef.current);
    };
  }, [bodyRef, sections.length, syncActive]);

  const jump = (num: number) => {
    onBeforeJump?.();
    lockUntil.current = Date.now() + 1000;
    setActive(num);
    const target = targetsRef.current.find((el) => el.dataset.qsec === String(num));
    if (!target) return;
    // 展开折叠内容后要等一帧再滚，否则量到的是折叠态的位置。
    // block:"start" 把目标标题送到视口上沿（配合 scroll-margin-top 避开页头），
    // 这样滚动高亮判定线也会落在这一题上，不会跳回上一题。
    window.requestAnimationFrame(() => {
      target.scrollIntoView({ behavior: "smooth", block: "start" });
      flash(target);
    });
  };

  const handleChip = (num: number) => {
    if (mode === "single") {
      onSelect?.(num);
      return;
    }
    jump(num);
  };

  const switchMode = (next: QuestionViewMode) => {
    if (!canToggle || next === mode) return;
    // 连排 → 单题：落在当前滚到的那一题；单题 → 连排：落在正在看的那一题
    const num = next === "single" ? active : (activeNumRef.current ?? active);
    onModeChange?.(next, num);
  };

  const shownActive = mode === "single" ? (activeNum ?? active) : active;

  if (sections.length < 2) return null;

  return (
    <nav className="qnav" aria-label="题目导航" data-qmode={mode}>
      <div className="qnav-head">
        <span className="qnav-lead">共识别并解决了 {sections.length} 道题</span>
        {canToggle && (
          <div className="qnav-mode" role="group" aria-label="阅读方式">
            {/* 顺序跟默认值走：默认单题，选中项（实心）落在第一个按钮上 */}
            <button
              type="button"
              className="qnav-mode-btn"
              aria-pressed={mode === "single"}
              title="一次只看一道题，点题号切换"
              onClick={() => switchMode("single")}
            >
              单题
            </button>
            <button
              type="button"
              className="qnav-mode-btn"
              aria-pressed={mode === "long"}
              title="所有题解排成一长串，点题号跳转"
              onClick={() => switchMode("long")}
            >
              连排
            </button>
          </div>
        )}
      </div>
      <div className="qnav-list">
        {sections.map((s) => (
          <button
            key={s.num}
            type="button"
            className={`qnav-chip${shownActive === s.num ? " is-on" : ""}`}
            title={mode === "single" ? `只看${s.label}` : `跳到${s.label}`}
            aria-label={mode === "single" ? `只看${s.label}` : `跳到${s.label}`}
            aria-current={shownActive === s.num ? "true" : undefined}
            onClick={() => handleChip(s.num)}
          >
            {s.num}
          </button>
        ))}
      </div>
    </nav>
  );
}

/**
 * 单题模式的切题容器：把内容高度从旧题平滑过渡到新题，新题淡入。
 *
 * 为什么翻页条要放在这个容器**外面**：两题篇幅常常差很多（一题 3 行、一题
 * 两屏），如果只是直接换掉内部 DOM，翻页条会在切题瞬间被拽到另一个高度，
 * 看上去就是"横幅上下跳"。这里把正文单独包一层、动画它的 height，翻页条
 * 作为兄弟节点随容器高度一起滑动，就不会瞬移。切题途中 overflow:hidden，
 * 过渡结束还原成 auto，后续内容（图片/公式）变高不会被裁。
 */
export function QuestionSwap({ qkey, children }: { qkey: number; children: ReactNode }) {
  const ref = useRef<HTMLDivElement | null>(null);
  const prevKey = useRef<number | null>(null);
  const prevH = useRef(0);
  const animating = useRef(false);
  const heightTimer = useRef(0);
  const fadeTimer = useRef(0);

  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const inner = el.firstElementChild as HTMLElement | null;
    const reduce =
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const oldKey = prevKey.current;
    const oldH = prevH.current;
    const changed = oldKey !== null && oldKey !== qkey;
    // ★ 切题时先把外层高度钉在旧值，再去量新内容。
    //   如果先让外层变回 auto（新内容更短时 scrollHeight 立刻塌掉），浏览器会
    //   在这一步就把 .chat-scroll 的 scrollTop 夹回顶部——整页猛跳一下，
    //   翻页条也被甩到另一个位置，正是用户说的"横幅上下跳"。
    let from = 0;
    if (changed) {
      // 连点切题时上一次动画还没结束：从当前视觉高度接着走，不闪回旧题高度
      from = animating.current ? el.getBoundingClientRect().height : oldH;
      window.clearTimeout(heightTimer.current);
      heightTimer.current = 0;
      animating.current = false;
      el.style.transition = "none";
      el.style.height = `${from}px`;
      el.style.overflow = "hidden";
    }
    window.clearTimeout(fadeTimer.current);
    // 新题的自然高度从内层量（外层此刻钉着旧高度，不影响 inner 的自然排版）
    const to = inner ? inner.getBoundingClientRect().height : el.getBoundingClientRect().height;
    prevKey.current = qkey;
    prevH.current = to;

    if (!changed) {
      if (el.style.height) {
        el.style.transition = "none";
        el.style.height = "";
        el.style.overflow = "";
      }
      return;
    }
    // 触发新题内容的淡入（inner 以 qkey 为 key，切题即重新挂载）
    el.dataset.swap = "1";
    fadeTimer.current = window.setTimeout(() => {
      delete el.dataset.swap;
    }, 260);
    if (reduce || Math.abs(to - from) < 1) {
      el.style.transition = "";
      el.style.height = "";
      el.style.overflow = "";
      return;
    }

    // 旧高度已经写进去了，强制应用后再过渡到新高度
    void el.offsetHeight;
    el.style.transition = "height 240ms cubic-bezier(0.22, 0.61, 0.36, 1)";
    el.style.height = `${to}px`;
    animating.current = true;
    heightTimer.current = window.setTimeout(() => {
      animating.current = false;
      // 动画期间若又切了题，新一次 layout effect 已经把定时器清掉并接管
      el.style.transition = "";
      el.style.height = "";
      el.style.overflow = "";
      prevH.current = el.getBoundingClientRect().height;
      heightTimer.current = 0;
    }, 280);
  }, [qkey]);

  // 未动画时（字体/公式/图片晚到）保持记录的高度最新，下次切题起点才准
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => {
      if (animating.current) return;
      if (el.style.height) return;
      prevH.current = el.getBoundingClientRect().height;
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  useEffect(
    () => () => {
      window.clearTimeout(heightTimer.current);
      window.clearTimeout(fadeTimer.current);
    },
    []
  );

  return (
    <div ref={ref} className="qswap">
      <div key={qkey} className="qswap-in">
        {children}
      </div>
    </div>
  );
}

/**
 * 单题模式底部翻页条：上一题 / 第几题 共几题 / 下一题。
 * 一题答案很长时，看完在底部就能切下一题，不用滚回顶部找题号。
 */
export function QuestionPager({
  sections,
  activeNum,
  onSelect,
}: {
  sections: QuestionSection[];
  activeNum: number;
  onSelect: (num: number) => void;
}) {
  const idx = sections.findIndex((s) => s.num === activeNum);
  if (idx < 0 || sections.length < 2) return null;
  const prev = idx > 0 ? sections[idx - 1] : null;
  const next = idx + 1 < sections.length ? sections[idx + 1] : null;
  return (
    <div className="qnav-pager" role="group" aria-label="上一题 / 下一题">
      <button
        type="button"
        className="qnav-page-btn"
        disabled={!prev}
        onClick={() => prev && onSelect(prev.num)}
      >
        <span className="qnav-page-dir">上一题</span>
        <span className="qnav-page-num">{prev ? prev.label : "已到第一题"}</span>
      </button>
      <span className="qnav-page-pos" aria-live="polite">
        {idx + 1} / {sections.length}
      </span>
      <button
        type="button"
        className="qnav-page-btn is-next"
        disabled={!next}
        onClick={() => next && onSelect(next.num)}
      >
        <span className="qnav-page-dir">下一题</span>
        <span className="qnav-page-num">{next ? next.label : "已到最后一题"}</span>
      </button>
    </div>
  );
}
