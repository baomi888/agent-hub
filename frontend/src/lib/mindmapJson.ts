/**
 * 导图 JSON 的正文剥离（2026-12-03）
 *
 * 问题：模型按提示词输出 ```json 代码块，流式过程中前端把这段原文当普通
 * Markdown 渲染，用户看到一坨花括号，第一反应是"乱码/出错了"。
 *
 * 解法：在**渲染层**把导图 JSON 段切出去，只渲染其余文字；JSON 本身
 * 由 done 帧里的结构化树负责画图。不改流式逻辑，风险最小。
 *
 * 三个必须守住的点：
 *  1. **流式半截**：```json 已开始但还没闭合时，后面整段都算 JSON，
 *     不能等闭合才切（否则半截代码会闪出来）。
 *  2. **误伤**：普通代码块（```python / ```text）不是导图，必须原样保留。
 *  3. **非导图 JSON**：用户问"给我一段 JSON 示例"时也要保留。
 *     所以判定不只看"是 json"，还要求看起来像导图树（有 title/text + children）。
 */

export interface SplitResult {
  /** 要正常渲染的正文 */
  text: string;
  /** 剥离掉的导图 JSON 段数量 */
  stripped: number;
  /** 是否正处于"正在吐 JSON"的中间态（流式时用来显示占位） */
  pending: boolean;
}

const FENCE_RE = /```([a-zA-Z0-9_-]*)[ \t]*\r?\n([\s\S]*?)```/g;
// 未闭合的围栏：```json 之后一直没等到 ```
const OPEN_FENCE_RE = /```([a-zA-Z0-9_-]*)[ \t]*\r?\n([\s\S]*)$/;

/** 这段内容像不像一棵导图树（而不是随便一段 JSON） */
export function looksLikeMapTree(body: string): boolean {
  const t = body.trim();
  if (!t.startsWith("{") && !t.startsWith("[")) return false;
  // 必须有 children，且带 title/text/name 之一 —— 这是导图节点的最小特征
  if (!/"children"\s*:/.test(t)) return false;
  return /"(?:title|text|name)"\s*:/.test(t);
}

/**
 * 把正文里的导图 JSON 段切掉。
 *
 * @param raw 模型原文（可能正在流式、可能已完整）
 */
export function stripMapJson(raw: string): SplitResult {
  if (!raw || !raw.includes("```")) {
    return { text: raw || "", stripped: 0, pending: false };
  }

  let stripped = 0;
  // 先处理**已闭合**的围栏：只切"json 语言标记 + 内容是导图树"的那种
  let text = raw.replace(FENCE_RE, (whole, lang: string, body: string) => {
    const isJson = /^json$/i.test((lang || "").trim());
    if (isJson && looksLikeMapTree(body)) {
      stripped += 1;
      return "";
    }
    return whole;
  });

  // 再处理**未闭合**的围栏（流式中间态）
  let pending = false;
  const open = OPEN_FENCE_RE.exec(text);
  if (open) {
    const lang = (open[1] || "").trim();
    const body = open[2] || "";
    // 只有明确是 json 且已经开始像导图才判定（避免把刚开始的 ```json 也切掉）
    if (/^json$/i.test(lang) && (looksLikeMapTree(body) || body.trim().startsWith("{"))) {
      text = text.slice(0, open.index);
      pending = true;
    }
  }

  return { text: text.replace(/\n{3,}/g, "\n\n").trim(), stripped, pending };
}

/** 流式占位文案：让用户知道"在画图"，不是卡住了 */
export const MAP_PENDING_HINT = "正在生成思维导图…";

// ==================== 落库隐藏标记（与 core/mindmap_marker.py 对齐） ====================
// 后端把导图树编码在正文末尾：<!--mindmap:{"ok":true,"tree":{...}}-->
// 前端两件事：① 显示前剥掉它；② 刷新后从它还原出树重画图。

const MARKER_RE = /\n?<!--mindmap:(\{[\s\S]*?\})-->\s*$/;

/** 剥掉正文末尾的隐藏标记（幂等）。 */
export function mkStrip(content: string): string {
  if (!content || !content.includes("<!--mindmap:")) return content || "";
  return content.replace(MARKER_RE, "").trimEnd();
}

/** 从正文里取出导图 payload；没有或解析失败返回 null。 */
export function mkExtract(content: string): { ok?: boolean; tree?: unknown } | null {
  if (!content || !content.includes("<!--mindmap:")) return null;
  const m = MARKER_RE.exec(content);
  if (!m) return null;
  try {
    const obj = JSON.parse(m[1].replace(/\\u003c/g, "<").replace(/\\u003e/g, ">"));
    return obj && typeof obj === "object" ? obj : null;
  } catch {
    return null; // 坏标记当没有：宁可少一张图，也不能把整条消息搞崩
  }
}