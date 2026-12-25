"use client";

/**
 * 一轮多题回答的题号导航条（豆包式）。
 *
 * 解决的事：拍照提问一页作业（比如第 6、7 题）时，回答会很长，用户想直接
 * 看第 7 题，不该一路往下翻。回复最前面给一排「第 6 题 / 第 7 题」，点一下
 * 就滚到对应分节，滚到哪儿当前题号也跟着亮。
 *
 * 两个刻意的边界：
 *   1. **只认标题形态，不认普通有序列表**。解题步骤里「1. 2. 3.」极常见，
 *      放行会把一道题的步骤误判成四道题，导航条立刻变成噪音。
 *   2. **少于 2 题不出现**。一道题的回答不需要导航条，多一个控件就是多一份干扰。
 *
 * 不改 content.tsx 的 markdown 渲染器：靠 DOM 扫描已渲染的 .md-h 标题打锚点，
 * 这样题号条是纯增量组件，回退只需删掉 Bubble.tsx 里的一行挂载。
 */

import { useCallback, useEffect, useMemo, useRef, useState, type RefObject } from "react";

export interface QuestionSection {
  /** 题号（如 6） */
  num: number;
  /** 展示文案（如「第 6 题」） */
  label: string;
}

// 三类标题形态，按优先级依次匹配单行：
//   ## 第 6 题 / ### 第6题：...
//   ## 6. 如图所示… / ## 7、…
//   **第 6 题**（无 # 的加粗分节）
const Q_HEAD_NUM = /^\s*#{1,6}\s*第\s*(\d{1,3})\s*题(?=$|[\s:：,，、.．)）\-—])/;
const Q_HEAD_ORD = /^\s*#{1,6}\s*(\d{1,3})\s*[.、)]\s+\S/;
const Q_BOLD_NUM = /^\s*\*\*\s*第\s*(\d{1,3})\s*题\s*\*\*/;

/**
 * 从助手正文里按顺序解析题号分节。去重、只保留 ≥2 题的结果。
 * 导出给守卫测试直接用，避免测试去猜正则。
 */
export function parseQuestionSections(text: string): QuestionSection[] {
  if (!text) return [];
  const seen = new Set<number>();
  const out: QuestionSection[] = [];
  for (const line of text.split(/\r?\n/)) {
    const m = Q_HEAD_NUM.exec(line) || Q_BOLD_NUM.exec(line) || Q_HEAD_ORD.exec(line);
    if (!m) continue;
    const num = Number(m[1]);
    // 题号 0 没有意义；>99 的通常是年份/页码而非题目
    if (!num || num > 99 || seen.has(num)) continue;
    seen.add(num);
    out.push({ num, label: `第 ${num} 题` });
  }
  return out.length >= 2 ? out : [];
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
}

export default function QuestionNav({ sections, bodyRef, onBeforeJump }: Props) {
  const [active, setActive] = useState<number>(sections[0]?.num ?? 0);
  const targetsRef = useRef<HTMLElement[]>([]);
  const rafRef = useRef(0);
  // 点题号后短暂锁住高亮：平滑滚动经过前一题时，别把刚点中的题号闪掉
  const lockUntil = useRef(0);

  const key = useMemo(() => sections.map((s) => s.num).join(","), [sections]);

  const syncActive = useCallback(() => {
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
  }, [bodyRef, sections]);

  // 流式输出时正文会不断长高：内容签名变了就重新打锚点。
  useEffect(() => {
    const root = bodyRef.current;
    if (!root || !sections.length) {
      targetsRef.current = [];
      return;
    }
    const targets = collectTargets(root, sections);
    targets.forEach((el, i) => {
      el.id = `qsec-${sections[i].num}`;
      el.dataset.qsec = String(sections[i].num);
    });
    targetsRef.current = targets;
    // 延迟一帧等布局稳定，避免按上一次的高度算 active
    const t = window.setTimeout(() => syncActive(), 60);
    return () => window.clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [bodyRef, key]);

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
      target.classList.add("is-q-hit");
      window.setTimeout(() => target.classList.remove("is-q-hit"), 1200);
    });
  };

  if (sections.length < 2) return null;

  return (
    <nav className="qnav" aria-label="题目导航">
      <span className="qnav-lead">共识别并解决了 {sections.length} 道题</span>
      <div className="qnav-list">
        {sections.map((s) => (
          <button
            key={s.num}
            type="button"
            className={`qnav-chip${active === s.num ? " is-on" : ""}`}
            title={`跳到${s.label}`}
            aria-label={`跳到${s.label}`}
            aria-current={active === s.num ? "true" : undefined}
            onClick={() => jump(s.num)}
          >
            {s.num}
          </button>
        ))}
      </div>
    </nav>
  );
}
