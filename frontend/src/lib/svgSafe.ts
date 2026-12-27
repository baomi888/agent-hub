/**
 * 前端 SVG 题图消毒（2026-12-27 带图第三档）。
 *
 * 权威消毒在后端（core/svg_safe.py，元素白名单），但 diagram 会随练习卡
 * 数据进本地缓存/导出文件，渲染时再用同一套黑名单兜一遍 —— 两层防线，
 * 后端被绕过或历史脏数据都到不了 DOM。
 *
 * 策略与后端对齐：剥 script/事件属性/外链 href/写死颜色（fill=none 保留），
 * 结构不合规返回 null。题图颜色统一由 .pqs-diagram CSS 按主题注入。
 */

const MAX_LENGTH = 20000;

/** 成对危险元素（连内容一起删）：script 正文也是 payload */
const PAIRED_DANGEROUS_RE = /<\s*(script|foreignObject|iframe|object|embed|animate|animateTransform|animateMotion|set|handler|a)\b[^>]*>[\s\S]*?<\s*\/\s*\1\s*>/gi;
/** 孤立/自闭合危险元素 */
const SOLO_DANGEROUS_RE = /<\s*(script|foreignObject|iframe|object|embed|image|use|animate|animateTransform|animateMotion|set|handler|a)\b[^>]*\/?>/gi;
const COMMENT_RE = /<!--[\s\S]*?-->/g;
/** 事件属性：onclick/onload/onerror/... */
const EVENT_ATTR_RE = /\son[a-zA-Z]+\s*=\s*("[^"]*"|'[^']*'|[^\s>]+)/gi;
/** 外链引用属性：值不以 # 开头的一律剥 */
const HREF_ATTR_RE = /\s(xlink:href|href|src)\s*=\s*("[^"]*"|'[^']*'|[^\s>]+)/gi;
/** 写死颜色（fill=none 与 url(#id) 内部引用保留） */
const COLOR_ATTR_RE = /\s(fill|stroke|stop-color|flood-color|lighting-color)\s*=\s*("(?!none\b)(?!url\(\s*#)[^"]*"|'(?!none\b)(?!url\(\s*#)[^']*')/gi;
/** style 里的颜色声明 */
const STYLE_COLOR_RE = /(fill|stroke|background|color)\s*:\s*[^;"']*/gi;

export function sanitizeDiagram(raw: string): string | null {
  if (!raw) return null;
  let s = raw.trim();
  if (s.length > MAX_LENGTH) return null;
  const low = s.toLowerCase();
  if (!low.startsWith("<svg") || !low.endsWith("</svg>")) return null;
  if (low.includes("<script") || low.includes("javascript:") || low.includes("data:")) {
    return null;
  }

  s = s.replace(COMMENT_RE, "").replace(PAIRED_DANGEROUS_RE, "").replace(SOLO_DANGEROUS_RE, "");
  s = s.replace(EVENT_ATTR_RE, "");

  s = s.replace(HREF_ATTR_RE, (match, _attr, value: string) => {
    const v = value.replace(/^["']|["']$/g, "");
    return v.startsWith("#") ? match : "";
  });
  s = s.replace(COLOR_ATTR_RE, "");
  s = s.replace(/\sstyle\s*=\s*("[^"]*"|'[^']*')/gi, (match) => match.replace(STYLE_COLOR_RE, ""));

  if (!s.trim() || !s.toLowerCase().includes("<svg")) return null;
  return s.trim();
}
