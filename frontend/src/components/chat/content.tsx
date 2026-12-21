// 消息正文渲染：URL 自动 linkify + **粗体** + 换行；引用 refs 文本解析
// 从 ChatArea.tsx 拆出（2026-09 重构），全部是纯函数，适合单测
import type { ReactNode } from "react";
import { looksLikeMath, MathTex, splitMath } from "@/lib/math";
import type { WebSource } from "@/lib/types";
import LinkCluster, { type LinkItem } from "./LinkCluster";
import CodeBlock from "./CodeBlock";

// 排除空白与常见分隔符；中文标点也要排除，否则「https://xxx。」会把句号吞进链接
const URL_RE = /https?:\/\/[^\s<>"{}|\\^`\[\]。，、；：！？（）【】《》「」『』]+/gi;

/** 展示用 URL：把百分号编码解码回中文/原文，href 仍用原始值，跳转不受影响 */
function decodeUrl(url: string): string {
  try {
    return decodeURI(url);
  } catch {
    return url; // 含非法 % 序列时保持原文
  }
}

/**
 * 正文里显示的链接文字：长网址只留「域名/首段…」。
 *
 * 一行里塞一条 60 字的网址会把整段排版搅烂（中文行被撑开、换行点在乱七八糟
 * 的地方），这正是用户说的"正文被链接塞满"。href 本来就是完整地址，显示上
 * 缩短不影响任何功能 —— 想看全文可以悬停（title 给完整地址）。
 */
function displayUrl(url: string): string {
  const full = decodeUrl(url);
  if (full.length <= 36) return full;
  try {
    const u = new URL(url);
    const tail = (u.hostname.replace(/^www\./, "") + (u.pathname === "/" ? "" : u.pathname));
    return tail.length <= 36 ? tail : `${tail.slice(0, 34)}…`;
  } catch {
    return `${full.slice(0, 34)}…`;
  }
}

/**
 * 仅放行安全协议的外链。
 *
 * 模型（或它抓来的网页内容）可能输出 `[点我](javascript:alert(1))` 这类伪链接；
 * 裸 URL 的正则已限定 http(s)，但 **markdown 链接的目标 `[^)\s]+` 什么都收**，
 * 直接写进 href 就是一个 XSS 面。这里做协议白名单，白名单外一律降级为纯文本。
 */
const SAFE_HREF_RE = /^(https?:\/\/|mailto:|tel:)/i;
export function safeHref(url: string): string | null {
  const u = url.trim();
  return SAFE_HREF_RE.test(u) ? u : null;
}

export function splitByUrl(text: string): Array<{ type: "text" | "url"; value: string }> {
  const out: Array<{ type: "text" | "url"; value: string }> = [];
  let rest = text;
  while (rest) {
    const m = URL_RE.exec(rest);
    if (!m) {
      out.push({ type: "text", value: rest });
      break;
    }
    if (m.index > 0) out.push({ type: "text", value: rest.slice(0, m.index) });
    out.push({ type: "url", value: m[0] });
    rest = rest.slice(m.index + m[0].length);
    URL_RE.lastIndex = 0;
  }
  return out;
}

export function renderContent(text: string): ReactNode {
  // 用户消息里也可能有公式（截图粘贴的题目、手打的 LaTeX），一并交给 KaTeX
  const segs = splitMath(text);
  if (segs.every((s) => s.type === "text")) return renderContentPlain(text);
  return segs.map((s, i) =>
    s.type === "text" ? (
      <span key={i}>{renderContentPlain(s.value)}</span>
    ) : (
      <MathTex key={i} tex={s.value} display={s.type === "block"} />
    )
  );
}

function renderContentPlain(text: string): ReactNode {
  return text.split("**").map((part, i) => {
    const isBold = i % 2 === 1;
    const children = splitByUrl(part).map((seg, j) => {
      if (seg.type === "url") {
        return (
          <a
            key={j}
            href={seg.value}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-link"
            title={decodeUrl(seg.value)}
          >
            {displayUrl(seg.value)}
          </a>
        );
      }
      const lines = seg.value.split("\n").map((line, k, arr) => (
        <span key={k}>
          {line}
          {k < arr.length - 1 && <br />}
        </span>
      ));
      return <span key={j}>{lines}</span>;
    });
    return isBold ? <strong key={i}>{children}</strong> : <span key={i}>{children}</span>;
  });
}

// ============ Markdown 渲染（AI 回答正文专用） ============
// 模型输出大量使用标题/列表/表格/代码块，旧 renderContent 只认 **粗体**+URL，
// 排版全丢。这里做一个轻量块级解析器，输出 React 节点（不碰 innerHTML，天然防注入）。
// 设计取舍：
// - 单个换行按 <br/> 处理（聊天场景惯例，模型经常单换行分点）
// - 无序列表收 [-*•]，有序列表收 \d+[.、)]（中文场景「1、」很常见）
// - 流式渲染时未闭合的 ** 或 ` 走正则匹配不到 → 原样显示，不会崩
// - 小输入（引用预览/用户消息）仍走旧 renderContent，不强行 markdown 化

const MD_INLINE_BASE =
  /(`[^`\n]+`)|(\*\*[^*\n]+\*\*)|(\[[^\]\n]+\]\([^)\s]+\))|(~~[^~\n]+~~)|(\[W\d{1,3}\])|(\[\d{1,2}\])|(https?:\/\/[^\s<>"{}|\\^`\[\]。，、；：！？（）【】《》「」『』]+)/gi;

// ★ 行内公式必须作为**同一层 token**参与解析，不能像旧版那样先用 splitMath
// 把整段切开、再对各碎片跑 **/[]/链接正则。真实反例（线上消息 1705）：
//   → 所以 **$ f'(x) < 0 $ 是 $ f $ 单调减的充分条件**。
// splitMath 先把 `**` 和结尾 `**` 分到两个碎片里，两边都配不上对，
// 用户看到的就是截图里那两个孤零零的星号。
// 这三个 token 的边界与 lib/math.tsx 保持一致（不吞 $$ 的左半、不吞 $5）。
const INLINE_MATH_TOKEN = String.raw`\$(?![$])((?:[^$\\]|\\.){1,300}?)(?<!\\)\$(?![\d$])`;
const BLOCK_MATH_TOKEN = String.raw`\$\$([\s\S]+?)\$\$`;
const PAREN_MATH_TOKEN = String.raw`\\\(([\s\S]+?)\\\)`;
const BRACKET_MATH_TOKEN = String.raw`\\\[([\s\S]+?)\\\]`;
const MD_INLINE_RE = new RegExp(
  `${MD_INLINE_BASE.source}|(${BLOCK_MATH_TOKEN})|(${BRACKET_MATH_TOKEN})|(${PAREN_MATH_TOKEN})|(${INLINE_MATH_TOKEN})`,
  "gi"
);

/** token 是公式吗？是则交给 MathTex；$5 / $VAR 这类仍按普通文本 */
function asMathToken(tok: string): { value: string; display: boolean } | null {
  // 用切片而不是正则取内容：连续反斜杠在正则字面量里极易少写一个，
  // 这里直接按分隔符切，边界就是 token 自身的首尾。
  if (tok.startsWith("\\(") && tok.endsWith("\\)")) {
    return { value: tok.slice(2, -2), display: false };
  }
  if (tok.startsWith("\\[") && tok.endsWith("\\]") && tok.length > 4) {
    const value = tok.slice(2, -2).trim();
    return value ? { value, display: true } : null;
  }
  if (tok.startsWith("$$") && tok.endsWith("$$") && tok.length > 4) {
    const value = tok.slice(2, -2).trim();
    return value ? { value, display: true } : null;
  }
  if (tok.startsWith("$") && tok.endsWith("$") && tok.length > 2) {
    const value = tok.slice(1, -1);
    return looksLikeMath(value) ? { value, display: false } : null;
  }
  return null;
}

/** 行内元素：行内代码 / 粗体 / 链接 / 删除线 / 引用角标 / 裸 URL */
export function renderInline(
  text: string,
  keyPrefix = "i",
  cites?: Map<number, WebSource>,
  refAnchor?: (n: number) => string | null
): ReactNode[] {
  // 整段一次过正则：公式、粗体、链接在同一层切，粗体里的 $...$ 才能保住 ** 配对。
  // 递归时（**...** / ~~...~~ / [文案](url) 的内部）回到这里，数学片段在
  // renderInlinePlain 的 token 分支里交给 MathTex。
  return renderInlinePlain(text, keyPrefix, cites, refAnchor);
}

function renderInlinePlain(
  text: string,
  keyPrefix = "i",
  cites?: Map<number, WebSource>,
  refAnchor?: (n: number) => string | null
): ReactNode[] {
  const out: ReactNode[] = [];
  let last = 0;
  let k = 0;
  for (const m of text.matchAll(MD_INLINE_RE)) {
    if (m.index! > last) out.push(<span key={`${keyPrefix}-t${k++}`}>{text.slice(last, m.index)}</span>);
    const tok = m[0];
    const key = `${keyPrefix}-m${k++}`;
    // 公式优先：整段 token 交给 KaTeX，不再被 splitMath 从中间切断
    const math = asMathToken(tok);
    if (math) {
      out.push(<MathTex key={key} tex={math.value} display={math.display} />);
      last = m.index! + tok.length;
      continue;
    }
    if (tok.startsWith("`")) {
      out.push(<code key={key} className="md-code">{tok.slice(1, -1)}</code>);
    } else if (tok.startsWith("**")) {
      out.push(<strong key={key}>{renderInline(tok.slice(2, -2), key, cites, refAnchor)}</strong>);
    } else if (tok.startsWith("~~")) {
      out.push(<del key={key}>{renderInline(tok.slice(2, -2), key, cites, refAnchor)}</del>);
    } else if (tok.startsWith("[")) {
      // ★ 两套编号，在**字符层面**就分开，不指望模型自己记得引的是哪一套：
      //   [Wn] 联网网页   → 金色圆点，点开去外面
      //   [n]  资料库片段 → 深色方角，点一下跳到本回答下方第 n 条
      // 2026-11-03 混合场景取证：两套都从 1 起时，正文「根据资料库文档[1]」
      // 被渲染成指向 gov.cn 的补贴新闻，5 个角标里 4 个指错。
      // 前缀是唯一的硬隔离 —— 提示词只是降低概率，渲染层必须自己认得出。
      const wsHit = /^\[W(\d{1,3})\]$/i.exec(tok);
      const wsCited = wsHit ? cites?.get(Number(wsHit[1])) : undefined;
      if (wsHit && wsCited) {
        const chref = safeHref(wsCited.url);
        if (chref) {
          out.push(
            <a
              key={key}
              href={chref}
              target="_blank"
              rel="noopener noreferrer"
              className="ws-cite"
              title={`W${wsHit[1]} · ${wsCited.title || wsCited.domain}（打开原网页）`}
            >
              {wsHit[1]}
            </a>
          );
          last = m.index! + tok.length;
          continue;
        }
      }
      // 普通 [n]：只有本条回答真有资料库来源、且 n 命中时才变锚点。
      // 命中不了保持原样 —— 正文里「第[1]步」「[1] 先做…」这类编号很多，
      // 一律加框会变成满屏彩色小块，比不加更糟。
      const kbHit = wsHit ? null : /^\[(\d{1,2})\]$/.exec(tok);
      const anchor = kbHit && refAnchor ? refAnchor(Number(kbHit[1])) : null;
      if (kbHit && anchor) {
        out.push(
          <a
            key={key}
            href={`#${anchor}`}
            className="ref-inline"
            title={`跳到参考资料 ${kbHit[1]}（本回答下方）`}
          >
            {kbHit[1]}
          </a>
        );
        last = m.index! + tok.length;
        continue;
      }
      // [文案](https://…)：目标必须过协议白名单，否则只留文案、丢掉链接
      const mm = /\[([^\]]+)\]\(([^)\s]+)\)/.exec(tok);
      const href = mm ? safeHref(mm[2]) : null;
      if (mm && href) {
        out.push(
          <a key={key} href={href} target="_blank" rel="noopener noreferrer" className="inline-link" title={decodeUrl(href)}>
            {renderInline(mm[1], key, cites, refAnchor)}
          </a>
        );
      } else if (mm) {
        out.push(<span key={key}>{renderInline(mm[1], key, cites, refAnchor)}</span>);
      } else {
        out.push(<span key={key}>{tok}</span>);
      }
    } else {
      // 裸 URL：正则已限定 http(s)，仍再走一次白名单兜底
      const href = safeHref(tok);
      out.push(
        href ? (
          <a key={key} href={href} target="_blank" rel="noopener noreferrer" className="inline-link" title={decodeUrl(href)}>
            {displayUrl(href)}
          </a>
        ) : (
          <span key={key}>{tok}</span>
        )
      );
    }
    last = m.index! + tok.length;
  }
  if (last < text.length) out.push(<span key={`${keyPrefix}-t${k++}`}>{text.slice(last)}</span>);
  return out;
}

// 表格单元格等复用的行内渲染在 renderMarkdown 内部定义（要带上 cites 才认得出角标）

// ============ 列表层级（2026-12-02 修复"缩进被吃掉"） ============
// 旧实现把 `- ` 之后的缩进用 replace(/^\s*[-*•]\s+/, "") 直接丢掉，
// 三行缩进的子树渲染成三个平级圆点 —— 模型给出的层级信息在渲染层被销毁。
// 现场截图（江蓉版线代第三章，"4.1 本章学习任务清单 / 4.1.1 …"）就是这形态。
//
// 还原规则（刻意保守，宁可少嵌套也不乱嵌套）：
//   - 用**空格数**判定层级，tab 按 2 空格折算；每 2 空格算一层，最多 4 层；
//   - 只有缩进**严格大于**当前栈顶时才开子列表；缩进回到某层就弹回该层；
//   - 缩进不规整（比如 1 空格）按就近层级对齐，不会抛错也不会丢文字；
//   - 列表类型可以交错（无序里嵌有序），子列表用**当前行自己的标记类型**。
const LIST_ITEM_RE = {
  ul: /^(\s*)[-*•]\s+(.*)$/,
  ol: /^(\s*)\d+[.、)]\s*(.*)$/,
} as const;

export interface ListNode {
  text: string;
  children: ListNode[];
  /** 这一层子列表是 ul 还是 ol —— 由第一个子项自己的写法决定 */
  childType: "ul" | "ol";
  /** 有序列表项的原始序号（1. / 2. / …）。渲染 <ol start> 用，避免每段都从 1 重数 */
  num?: number;
}

function indentWidth(ws: string): number {
  let n = 0;
  for (const ch of ws) n += ch === "\t" ? 2 : 1;
  return n;
}

function matchListItem(
  line: string,
  type: "ul" | "ol"
): { indent: number; text: string; num?: number } | null {
  if (type === "ol") {
    // ★ 2026-12-16：连原始序号一起解析。模型常在每道题后插「解析：…」段落，
    //   列表被段段打断，每段都是新的 <ol>；不把序号传给 start，浏览器会每段都从 1 开始，
    //   100 道题显示成「1. 1. 1.…」（线上用户截图反馈）。
    const m = /^(\s*)(\d+)[.、)]\s*(.*)$/.exec(line);
    return m ? { indent: indentWidth(m[1]), text: m[3], num: Number(m[2]) } : null;
  }
  const m = LIST_ITEM_RE.ul.exec(line);
  return m ? { indent: indentWidth(m[1]), text: m[2] } : null;
}

/** 从 lines[start] 起收集一个完整列表（含嵌套），返回树与结束下标 */
function collectListItems(
  lines: string[],
  start: number,
  type: "ul" | "ol"
): { items: ListNode[]; end: number } {
  const root: ListNode[] = [];
  // 栈里记录每一层的缩进与它挂着的兄弟数组。
  // ★ 栈底用第 0 项的缩进值，不是 -1：用 -1 会让第 2 个同级项（indent 0 > -1）
  //   被误判成"缩进变深"，平铺列表凭空长出一层嵌套。
  const firstIndent = matchListItem(lines[start], type)?.indent ?? 0;
  const stack: Array<{ indent: number; arr: ListNode[] }> = [{ indent: firstIndent, arr: root }];
  let i = start;

  while (i < lines.length) {
    const line = lines[i];
    // 空行：列表内部允许空行（模型分层时常空一行），但空行后必须仍是列表项
    if (!line.trim()) {
      const peek = lines.slice(i + 1).find((l) => l.trim());
      if (peek === undefined) break;
      const next = matchListItem(peek, type) ?? matchListItem(peek, type === "ul" ? "ol" : "ul");
      if (!next) break;
      i++;
      continue;
    }
    // 本行属于哪种标记优先按本行自己判定，允许 ul/ol 交错嵌套
    let hit = matchListItem(line, type);
    let hitType = type;
    if (!hit) {
      const alt = type === "ul" ? "ol" : "ul";
      const altHit = matchListItem(line, alt);
      if (!altHit) break;
      hit = altHit;
      hitType = alt;
    }

    const prevArr = stack[stack.length - 1].arr;
    const node: ListNode = {
      text: hit.text,
      children: [],
      childType: "ul",
      ...(hitType === "ol" && hit.num !== undefined ? { num: hit.num } : {}),
    };

    // 缩进变深 → 作为上一项的子树
    if (hit.indent > stack[stack.length - 1].indent && prevArr.length > 0) {
      const parent = prevArr[prevArr.length - 1];
      parent.childType = hitType;
      parent.children.push(node);
      stack.push({ indent: hit.indent, arr: parent.children });
      i++;
      continue;
    }

    // 否则弹回到不深于当前缩进的那一层，作为同级追加
    while (stack.length > 1 && hit.indent < stack[stack.length - 1].indent) stack.pop();
    stack[stack.length - 1].arr.push(node);
    // 硬上限 4 层：更深的缩进直接并入第 4 层，不丢文字
    if (stack.length > 4) stack.length = 4;
    i++;
  }
  return { items: root, end: i };
}

/** 递归渲染列表节点：文本交给 inlineOf（公式/粗体/角标照常） */
function renderListNode(
  node: ListNode,
  key: string,
  inlineOf: (s: string, k: string) => ReactNode
): ReactNode {
  const kids = node.children.length ? (
    node.childType === "ol" ? (
      <ol className="md-ol" start={node.children[0]?.num ?? 1}>
        {node.children.map((c, i) => renderListNode(c, `${key}-${i}`, inlineOf))}
      </ol>
    ) : (
      <ul className="md-ul">{node.children.map((c, i) => renderListNode(c, `${key}-${i}`, inlineOf))}</ul>
    )
  ) : null;
  return (
    <li key={key}>
      {inlineOf(node.text, key)}
      {kids}
    </li>
  );
}

/** 解析一行表格单元格：| a | b | → [a, b]（容忍首尾无竖线） */
function splitTableRow(line: string): string[] {
  return line
    .replace(/^\s*\|/, "")
    .replace(/\|\s*$/, "")
    .split("|")
    .map((c) => c.trim());
}

const isTableSep = (line: string) => /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$/.test(line);

// ============ 末尾链接收口 ============
// 联网搜完之后，模型常把整排检索结果贴在回答最后（有时夹在要点之间）。
// 一整屏 https://… 会把结论挤没，用户也分不出哪条值得点。
// 做法：只把**末尾**那一串摘出来折成「N 个链接」胶囊，内容一条不丢。

const URL_ONLY_RE = /https?:\/\/[^\s<>"{}|\\^`\[\]。，、；：！？（）【】《》「」『』]+/g;

/** 一行是不是「几乎只有一条链接」：去掉链接与列表符号后，剩下的字很少 */
function asLinkLine(line: string): LinkItem | null {
  const t = line.trim();
  if (!t) return null;
  const hits = t.match(URL_ONLY_RE);
  // 一行里有两条以上链接时判断不了该留哪条做标题，交给行内渲染，别硬收
  if (!hits || hits.length !== 1) return null;
  const url = hits[0];
  if (!safeHref(url)) return null;
  // 网址**必须在行尾**才算"一条链接"。
  // 反例：「可以看这篇 https://… 讲得很细」——链接夹在句子里，两边都是正文，
  // 这种行一旦被当成来源收走，用户就再也读不到那句话了（改造前就会，2026-11-03
  // 补测试时暴露）。行尾只允许留收尾标点。
  const after = t.slice(t.indexOf(url) + url.length).replace(/[）)】\]。，,、；;：:\s]/g, "");
  if (after) return null;
  const label = t
    .replace(URL_ONLY_RE, " ")
    .replace(/^[-*•]\s*/, "")
    .replace(/^\d+[.、)]\s*/, "")
    .trim()
    // 「（链接）」「详见：」这类前缀是噪声，去掉
    .replace(/^[（(【\[]?\s*(链接|原文|来源|详见|参考|点击此处|点击)[：:]?\s*/, "")
    .replace(/[：:，,。.、;；\-—|]+$/g, "")
    .trim();
  // 剩下的字数超过 16：说明这行有实质内容，是一句话而不是一条链接
  if (label.length > 16) return null;
  return { url, label };
}

/** 链接上一行若是「- 日華琪爽炊（茂南区…）：这是它的页面」，取括号/冒号前那截当标题 */
function guessLabel(prev?: string): string {
  const t = (prev ?? "").trim();
  if (!t || !/^([-*•]|\d+[.、)])\s/.test(t)) return "";
  const body = t.replace(/^([-*•]|\d+[.、)])\s*/, "");
  const m = /^([^（(：:]{2,14})/.exec(body);
  return m ? m[1].trim() : "";
}

/**
 * 把回答末尾成串的裸链接摘出来。
 *
 * 只处理末尾：这是「先讲结论、末尾排来源」的典型形态。
 * 中途成串的链接不摘 —— 那里信息密度最高，硬收会把论点一起藏起来。
 * 摘不满 2 条就整体放弃：单条链接是正文的一部分，不是「一堆链接」。
 */
export function splitTrailingLinks(text: string): { body: string; links: LinkItem[] } {
  const byBlock = splitNumberedBlocks(text);
  if (byBlock.links.length >= 2) return byBlock;
  const empty = { body: text, links: [] as LinkItem[] };
  if (!text) return empty;
  const lines = text.split("\n");
  const links: LinkItem[] = [];
  let cut = lines.length;
  for (let i = lines.length - 1; i >= 0; i--) {
    const t = lines[i].trim();
    if (!t) continue; // 链接之间 / 末尾的空行不算阻断
    const hit = asLinkLine(t);
    if (!hit) break;
    if (!hit.label) hit.label = guessLabel(lines[i - 1]);
    links.unshift(hit);
    cut = i;
  }
  if (links.length < 2) return empty;
  // 末尾常还挂着一行「参考资料：」，一起收掉，否则正文里留个突兀的冒号
  let end = cut;
  while (end > 0 && !lines[end - 1].trim()) end--;
  if (end > 0 && REF_HEAD_RE.test(lines[end - 1].trim())) end--;
  return { body: lines.slice(0, end).join("\n"), links };
}

// ============ 编号块收口（联网搜索结果的真实形态） ============
// web_search 交给模型的是「**[1]** 标题 / 摘要 / 网址」这种交错块，模型照抄后
// 正文末尾长这样：
//     **[1]** 茂名旅游攻略
//        滨海城市，适合两日游。
//        https://…
//     **[2]** 知乎讨论
//        …
//        https://…
// 这种形态**永远进不了上面那套纯链接行规则**：从末尾往上第一行是网址（收下），
// 第二行开始就是摘要，立刻 break —— 只收到 1 条，然后整体放弃。
// 结果就是「明明写了收口，用户还是看到满屏链接」，2026-11-03 的录屏反馈就是它。
//
// 所以这里换一种切法：按**编号行**切块，一块 = 编号标题 + 到下一个编号行之间的
// 一切（摘要、网址），只认「含网址」的块，并且这些块必须一路连续到文末。

/** 编号行：`**1** 标题` / `[1] 标题` / `1. 标题` / `1、标题` / `**[W1]** 标题`
 *  （W 是联网来源的前缀，资料库仍是纯数字；数字最多三位，避免吞「2026 年」） */
const NUM_HEAD_RE = /^[\s>*]*(?:\*\*)?\s*\[?([Ww]?\d{1,3})\]?\s*(?:\*\*)?\s*[.、:：)）]?\s+(.+)$/;

/** 「参考资料：」这类抬头，收口时一起收掉，否则正文里留个突兀的冒号 */
const REF_HEAD_RE =
  /^[#>*\s]*(参考(资料|来源|链接)?|来源|相关链接|网页来源|引用|链接)[：:]?\s*(?:\*\*)?\s*$/;

interface SrcBlock {
  title: string;
  url: string;
  start: number;
  end: number;
}

/**
 * 模型偶尔会把下一个编号粘在上一行的网址后面。真实样本（2026-11-03，茂名马拉松）
 * 里出现过 `https://reg.zuicool.com/13190**[W9]** 人民保险・2026茂名马拉松赛`：
 * 前一块按「编号行往下 4 行内必有网址」把这一行当成自己的结尾，而 W9 剩下的
 * 摘要和网址没有编号开头，收不到 —— 正文开头就留下一段没头没尾的摘要 + 一条裸链接。
 * 这里先按 `**[Wn]**` 把行切开，让每个编号都从行首开始，后面就不必考虑粘连。
 * 只切带粗体的 `**[Wn]**`：正文里裸出现的 [1][2] 是正常文字，不能动。
 */
function splitGluedHeads(lines: string[]): string[] {
  const HEAD = /\*\*\[[Ww]?\d{1,3}\]\*\*/g;
  const out: string[] = [];
  for (const line of lines) {
    const marks = [...line.matchAll(HEAD)].map((m) => m.index ?? 0);
    if (marks.length === 0 || (marks.length === 1 && marks[0] === 0)) {
      out.push(line);
      continue;
    }
    if (marks[0] > 0) out.push(line.slice(0, marks[0]));
    for (let i = 0; i < marks.length; i++) {
      out.push(line.slice(marks[i], marks[i + 1] ?? line.length));
    }
  }
  return out;
}

/** 扫全文找「编号块」：编号行往下 4 行内出现的第一条网址就算这个块的出处 */
function findNumberedBlocks(lines: string[]): SrcBlock[] {
  const out: SrcBlock[] = [];
  for (let i = 0; i < lines.length; i++) {
    const m = NUM_HEAD_RE.exec(lines[i].trim());
    if (!m) continue;
    const limit = Math.min(i + 4, lines.length - 1);
    for (let j = i; j <= limit; j++) {
      const hit = lines[j].match(URL_ONLY_RE);
      if (hit && hit[0] && safeHref(hit[0])) {
        out.push({ title: m[2].replace(/\*\*/g, "").trim(), url: hit[0], start: i, end: j });
        break;
      }
      // 撞到下一个编号行 = 本块没有网址，不收，别把下一块的地址算到它头上
      if (j > i && NUM_HEAD_RE.test(lines[j].trim())) break;
    }
  }
  return out;
}

/**
 * 收掉正文里的「来源块串」：连续 ≥2 个「编号标题 + 摘要 + 网址」块，连同它们的
 * 「参考资料：」抬头一起抽走，正文只留结论。
 *
 * ★ 不再限定"必须在文末"。2026-11-03 用一次**真实联网回答**验证时发现：
 *   模型把 8 条搜索结果整段抄在回答**开头**，然后才写正文（一、海滨 二、山林…）。
 *   只认末尾的版本对这条回答一条都收不到 —— 而它正是用户抱怨的那种回答。
 *   编号块本身的形态足够特征（行首 [n]/n. + 标题 + 四行内必有网址），
 *   误伤正文的风险来自"编号步骤列表"，而那种列表里没有网址，进不了这里。
 *
 * 块与块之间只隔空行才算同一串：中间夹着正文就断开，不做跨段的贪婪合并。
 */
function splitNumberedBlocks(text: string): { body: string; links: LinkItem[] } {
  const empty = { body: text, links: [] as LinkItem[] };
  if (!text) return empty;
  const lines = splitGluedHeads(text.split("\n"));
  const all = findNumberedBlocks(lines);
  if (all.length < 2) return empty;

  const runs: SrcBlock[][] = [];
  let cur: SrcBlock[] = [];
  for (const b of all) {
    if (cur.length) {
      const prev = cur[cur.length - 1];
      if (lines.slice(prev.end + 1, b.start).some((l) => l.trim())) {
        if (cur.length >= 2) runs.push(cur);
        cur = [];
      }
    }
    cur.push(b);
  }
  if (cur.length >= 2) runs.push(cur);
  if (!runs.length) return empty;

  const drop = new Set<number>();
  for (const run of runs) {
    let from = run[0].start;
    // 串上方若挂着「参考资料：」抬头，一起删掉，否则正文里剩个孤零零的冒号
    let probe = from - 1;
    while (probe >= 0 && !lines[probe].trim()) probe--;
    if (probe >= 0 && REF_HEAD_RE.test(lines[probe].trim())) from = probe;
    for (let i = from; i <= run[run.length - 1].end; i++) drop.add(i);
  }

  const links = runs.flatMap((run) =>
    // 标题截到 60 字：卡片标题区只有一行多的宽度，再长也显示不出来
    run.map((b) => ({ url: b.url, label: (b.title || "").slice(0, 60) }))
  );
  const kept = lines.filter((_, i) => !drop.has(i));
  // 抽走整段后会留下连续空行，压回一个段落间隔
  const body = kept.join("\n").replace(/\n{3,}/g, "\n\n").trim();
  return { body, links };
}

export function renderMarkdown(
  text: string,
  streaming = false,
  cites?: Map<number, WebSource>,
  /** 已在「来源卡片」里展示过的网址：正文收口时不再重复列一遍 */
  knownUrls?: Set<string>,
  /** 资料库片段编号 → 锚点 id；命中才把正文里的 [n] 渲染成跳转角标 */
  refAnchor?: (n: number) => string | null
): ReactNode {
  // 把一段文本拆成行内节点；带上 cites 之后，正文里的 [Wn] 才能变成可点徽标，
  // 带上 refAnchor 之后 [n] 才能跳到下方参考资料
  const inlineOf = (s: string, kp: string) => renderInline(s, kp, cites, refAnchor);
  // 流式期间不摘：最后一条链接还在一个字一个字地长，摘了会来回跳（胶囊数字乱变）
  const split = streaming ? { body: text, links: [] as LinkItem[] } : splitTrailingLinks(text);
  // 后端已经给出「来源卡片」的那几条，不要再在下面列一遍：同一条链接出现两个
  // 可点入口（一枚"2 个链接"胶囊 + 一枚"2 个来源"胶囊），用户只会觉得重复。
  // 只滤掉重复项，模型自己补进来的、来源里没有的链接仍然收口保留。
  const restLinks = knownUrls ? split.links.filter((l) => !knownUrls.has(l.url)) : split.links;
  const lines = split.body.split("\n");
  const out: ReactNode[] = [];
  let i = 0;
  let key = 0;
  const nk = () => `md-${key++}`;

  while (i < lines.length) {
    const line = lines[i];

    // 围栏代码块 ```（流式未闭合时收到底）
    if (/^\s*```/.test(line)) {
      const lang = line.replace(/^\s*```/, "").trim();
      const buf: string[] = [];
      i++;
      while (i < lines.length && !/^\s*```/.test(lines[i])) buf.push(lines[i++]);
      i++; // 跳过闭合 ```（不存在则已到底）
      out.push(
        <CodeBlock key={nk()} code={buf.join("\n")} lang={lang} />
      );
      continue;
    }

    // 跨行的块级公式：$$ 或 \[ 开头，一直收到同符号收尾。
    // 必须先于段落处理：否则多行公式会被拆成若干段落，$ 与 \frac 散落在正文里。
    const mOpen = /^\s*(\$\$|\\\[)(.*)$/.exec(line);
    if (mOpen) {
      const closer = mOpen[1] === "$$" ? "$$" : "\\]";
      let rest = mOpen[2] ?? "";
      i++;
      if (rest.trim().endsWith(closer)) {
        rest = rest.trim().slice(0, -closer.length);
      } else {
        const buf: string[] = rest.trim() ? [rest] : [];
        while (i < lines.length) {
          const cur = lines[i++];
          if (cur.trim().endsWith(closer)) {
            buf.push(cur.trim().slice(0, -closer.length));
            break;
          }
          buf.push(cur);
        }
        rest = buf.join("\n");
      }
      if (rest.trim()) out.push(<MathTex key={nk()} tex={rest.trim()} display />);
      continue;
    }

    // 标题 # ~ ####
    const h = /^(#{1,4})\s+(.*)$/.exec(line);
    if (h) {
      const lvl = h[1].length;
      const content = inlineOf(h[2], nk());
      out.push(
        lvl === 1 ? <h3 key={nk()} className="md-h md-h1">{content}</h3>
        : lvl === 2 ? <h4 key={nk()} className="md-h md-h2">{content}</h4>
        : <h5 key={nk()} className="md-h md-h3">{content}</h5>
      );
      i++;
      continue;
    }

    // 分隔线
    if (/^\s*(-{3,}|\*{3,}|_{3,})\s*$/.test(line)) {
      out.push(<hr key={nk()} className="md-hr" />);
      i++;
      continue;
    }

    // 表格：当前行含 | 且下一行是分隔行
    if (line.includes("|") && i + 1 < lines.length && isTableSep(lines[i + 1]) && !/^\s*[-*•]\s/.test(line)) {
      const head = splitTableRow(line);
      // 表头去掉 markdown 记号后的纯文本，写进每格的 data-label。
      // 手机端表格会转成"标签 + 值"的竖排卡片（见 components.css 的 ≤560 档），
      // 那时 thead 是 display:none，每个值靠这个属性说明自己属于哪一列。
      const labels = head.map((c) =>
        c.replace(/[*`]/g, "").replace(/\[([^\]]*)\]\([^)]*\)/g, "$1").trim()
      );
      const rows: string[][] = [];
      i += 2;
      while (i < lines.length && lines[i].includes("|") && lines[i].trim()) rows.push(splitTableRow(lines[i++]));
      out.push(
        <div key={nk()} className="md-table-wrap">
          <table className="md-table">
            <thead>
              <tr>{head.map((c, ci) => <th key={ci}>{inlineOf(c, `${ci}-h`)}</th>)}</tr>
            </thead>
            <tbody>
              {rows.map((r, ri) => (
                <tr key={ri}>
                  {r.map((c, ci) => (
                    <td key={ci} data-label={labels[ci] ?? ""}>
                      {/* 手机端 td 是 flex（标签::before + 值），而 inlineOf() 返回的是
                          span / strong / 角标等多个节点 —— 不包一层，它们会各自成为
                          flex item 被 gap 横向拉开，带 **加粗** 的解析格就会错列。 */}
                      <span className="md-cell">{inlineOf(c, `${ri}-${ci}`)}</span>
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
      continue;
    }

    // 引用块 >
    if (/^\s*>\s?/.test(line)) {
      const buf: string[] = [];
      while (i < lines.length && /^\s*>\s?/.test(lines[i])) buf.push(lines[i++].replace(/^\s*>\s?/, ""));
      out.push(<blockquote key={nk()} className="md-quote">{inlineOf(buf.join("\n"), nk())}</blockquote>);
      continue;
    }

    // 无序列表（连续行收成一组，按缩进还原层级 —— 见 collectListItems）
    if (/^\s*[-*•]\s+/.test(line)) {
      const collected = collectListItems(lines, i, "ul");
      i = collected.end;
      out.push(
        <ul key={nk()} className="md-ul">
          {collected.items.map((node, ii) => renderListNode(node, `${ii}-u`, inlineOf))}
        </ul>
      );
      continue;
    }

    // 有序列表（1. / 1、 / 1)）
    if (/^\s*\d+[.、)]\s*/.test(line)) {
      const collected = collectListItems(lines, i, "ol");
      i = collected.end;
      out.push(
        <ol key={nk()} className="md-ol" start={collected.items[0]?.num ?? 1}>
          {collected.items.map((node, ii) => renderListNode(node, `${ii}-o`, inlineOf))}
        </ol>
      );
      continue;
    }

    // 空行：段落分隔
    if (!line.trim()) {
      i++;
      continue;
    }

    // 普通段落：连续非空、且不属于上面任何块级的行合成一段；段内单换行 → <br/>
    const buf: string[] = [];
    while (
      i < lines.length &&
      lines[i].trim() &&
      !/^\s*```/.test(lines[i]) &&
      // ★ 块级公式必须能打断段落。真实反例（线上消息 1705）：
      //   "...使得  \n$$\nf(x)=...\n$$\n若 f'... "
      // 旧版段落循环只排除了代码/标题/列表/引用/分隔线，`$$` 会被并进
      // 这个 <p>，于是上面那个专门的块公式分支永远走不到——用户看到
      // 的就是截图里原样的 `$$` + 反斜杠公式。
      !/^\s*\$\$/.test(lines[i]) &&
      !/^\s*\\\[/.test(lines[i]) &&
      !/^(#{1,4})\s+/.test(lines[i]) &&
      !/^\s*[-*•]\s+/.test(lines[i]) &&
      !/^\s*\d+[.、)]\s*/.test(lines[i]) &&
      !/^\s*>\s?/.test(lines[i]) &&
      !/^\s*(-{3,}|\*{3,}|_{3,})\s*$/.test(lines[i])
    ) {
      buf.push(lines[i++]);
    }
    if (buf.length) {
      out.push(
        <p key={nk()} className="md-p">
          {buf.map((l, li) => (
            <span key={li}>
              {inlineOf(l, `${li}-p`)}
              {li < buf.length - 1 && <br />}
            </span>
          ))}
        </p>
      );
    } else {
      // 兜底：不属于任何已知块级又进不了段落（理论到不了），跳过防死循环
      i++;
    }
  }

  return (
    <div className="md">
      {out}
      {restLinks.length > 0 && <LinkCluster items={restLinks} />}
    </div>
  );
}

// ============ 引用角标：解析后端 refs 字符串 ============
// 格式：**[1]** 文件名.pdf 第2页 ｜ score=0.812 ｜ 预览片段...
export interface RefItem {
  idx: string;
  source: string;
  score: string;
  preview: string;
}

export function parseRefs(refs?: string): RefItem[] {
  if (!refs) return [];
  return refs
    .split(/\n{2,}/)
    .map((s) => s.trim())
    .filter(Boolean)
    .map((line) => {
      const m = line.match(/^\*\*\[(\d+)\]\*\*\s*([\s\S]*)$/);
      const idx = m?.[1] ?? "";
      const parts = (m?.[2] ?? line).split("｜").map((s) => s.trim());
      const source = parts[0] ?? "";
      const scorePart = parts.find((s) => s.startsWith("score="));
      return {
        idx,
        source,
        score: scorePart ? scorePart.replace("score=", "") : "",
        preview: parts.filter((s) => s !== source && s !== scorePart).join(" "),
      };
    })
    .filter((r) => r.idx);
}
