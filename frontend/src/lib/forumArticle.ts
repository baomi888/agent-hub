import { marked } from "marked";

export const ARTICLE_MAX = 20000;
export const ARTICLE_IMAGES_MAX = 9;
export type EditorMode = "rich" | "blocks";
export interface ArticleMark { type: string; attrs?: Record<string, unknown> }
export interface ArticleNode {
  type: string;
  text?: string;
  attrs?: Record<string, unknown>;
  marks?: ArticleMark[];
  content?: ArticleNode[];
}
export interface ForumArticle { version: 1; doc: ArticleNode }
export const emptyArticle = (): ForumArticle => ({ version: 1, doc: { type: "doc", content: [{ type: "paragraph" }] } });

export function safeArticleHref(raw: unknown): string | null {
  if (typeof raw !== "string" || /[\s\u0000-\u0020\u007f\\]/.test(raw)) return null;
  try {
    const url = new URL(raw);
    if (!["http:", "https:", "mailto:"].includes(url.protocol)) return null;
    if (url.username || url.password) return null;
    if (url.protocol === "mailto:" && (!url.pathname.includes("@") || url.host)) return null;
    return raw;
  } catch { return null; }
}

export function articleNodes(article: ForumArticle): ArticleNode[] {
  const visit = (node: ArticleNode): ArticleNode[] => [node, ...(node.content ?? []).flatMap(visit)];
  return visit(article.doc);
}

export function articleText(article: ForumArticle): string {
  const read = (node: ArticleNode): string => {
    if (node.type === "text") return node.text ?? "";
    if (node.type === "hardBreak") return "\n";
    if (node.type === "image") return String(node.attrs?.caption ?? "");
    const inline = ["paragraph", "heading", "codeBlock"].includes(node.type);
    return (node.content ?? []).map(read).join(inline ? "" : "\n");
  };
  return read(article.doc).trim();
}

export function imageNodes(article: ForumArticle) { return articleNodes(article).filter(n => n.type === "image"); }
export function unresolvedImages(article: ForumArticle) {
  return imageNodes(article).filter(n => !/^[0-9a-f]{16}$/.test(String(n.attrs?.hash ?? "")) || (n.attrs?.status && n.attrs.status !== "ready"));
}

export function publishArticle(article: ForumArticle): ForumArticle {
  if (unresolvedImages(article).length) throw new Error("图片尚未上传完成，请重试或删除失败图片");
  const clean = (node: ArticleNode): ArticleNode => {
    if (node.type === "image") {
      const a = node.attrs ?? {};
      return { type: "image", attrs: { hash: a.hash, ...(a.width ? { width: a.width } : {}), ...(a.height ? { height: a.height } : {}), caption: a.caption ?? "" } };
    }
    const allowed: Record<string, string[]> = { heading: ["level"], orderedList: ["start"], codeBlock: ["language"], tableHeader: ["colspan", "rowspan", "colwidth"], tableCell: ["colspan", "rowspan", "colwidth"] };
    const attrs = Object.fromEntries(Object.entries(node.attrs ?? {}).filter(([name]) => allowed[node.type]?.includes(name)));
    return { type: node.type, ...(node.text ? { text: node.text } : {}), ...(Object.keys(attrs).length ? { attrs } : {}), ...(node.marks?.length ? { marks: node.marks.map(mark => mark.type === "link" ? { type: "link", attrs: { href: mark.attrs?.href } } : { type: mark.type }) } : {}), ...(node.content ? { content: node.content.map(clean) } : {}) };
  };
  return { version: 1, doc: clean(article.doc) };
}

export function restoreArticle(article: ForumArticle): ForumArticle {
  const restore = (node: ArticleNode): ArticleNode => {
    if (node.type === "image") return { ...node, attrs: { ...node.attrs, status: node.attrs?.hash ? "ready" : "failed", error: node.attrs?.hash ? "" : "请重新选择这张图片" } };
    return { ...node, ...(node.content ? { content: node.content.map(restore) } : {}) };
  };
  return { version: 1, doc: restore(article.doc) };
}

interface MdToken {
  type: string; text?: string; raw?: string; depth?: number; lang?: string; href?: string; ordered?: boolean; start?: number;
  tokens?: MdToken[]; items?: MdToken[]; header?: { tokens: MdToken[] }[]; rows?: { tokens: MdToken[] }[][];
}
const textNode = (text: string, marks: ArticleMark[] = []): ArticleNode[] => text ? [{ type: "text", text, ...(marks.length ? { marks } : {}) }] : [];

function inline(tokens: MdToken[], marks: ArticleMark[] = []): ArticleNode[] {
  return tokens.flatMap(token => {
    const value = token.text ?? token.raw ?? "";
    if (token.type === "br") return [{ type: "hardBreak" }];
    const mark = ({ strong: "bold", em: "italic", del: "strike", codespan: "code" } as Record<string, string>)[token.type];
    if (mark) return inline(token.tokens ?? [{ type: "text", text: value }], [...marks, { type: mark }]);
    if (["link", "image"].includes(token.type)) {
      const href = safeArticleHref(token.href);
      return inline(token.tokens ?? [{ type: "text", text: value || "查看图片" }], href ? [...marks, { type: "link", attrs: { href } }] : marks);
    }
    if (token.tokens) return inline(token.tokens, marks);
    // Raw HTML remains text; it never becomes executable editor HTML.
    return textNode(value, marks);
  });
}

function blocks(tokens: MdToken[]): ArticleNode[] {
  return tokens.flatMap(token => {
    if (token.type === "space") return [];
    if (token.type === "heading") return [{ type: "heading", attrs: { level: Math.min(token.depth ?? 2, 3) }, content: inline(token.tokens ?? []) }];
    if (token.type === "code") return [{ type: "codeBlock", attrs: { language: token.lang?.split(/\s/)[0] ?? null }, content: textNode(token.text ?? "") }];
    if (token.type === "hr") return [{ type: "horizontalRule" }];
    if (token.type === "blockquote") return [{ type: "blockquote", content: blocks(token.tokens ?? []) }];
    if (token.type === "list") return [{ type: token.ordered ? "orderedList" : "bulletList", ...(token.ordered ? { attrs: { start: token.start || 1 } } : {}), content: (token.items ?? []).map(item => ({ type: "listItem", content: blocks(item.tokens ?? []) })) }];
    if (token.type === "table") {
      const row = (cells: { tokens: MdToken[] }[], header: boolean): ArticleNode => ({ type: "tableRow", content: cells.map(cell => ({ type: header ? "tableHeader" : "tableCell", content: [{ type: "paragraph", content: inline(cell.tokens) }] })) });
      return [{ type: "table", content: [row(token.header ?? [], true), ...(token.rows ?? []).map(cells => row(cells, false))] }];
    }
    return [{ type: "paragraph", content: inline(token.tokens ?? [{ type: "text", text: token.text ?? token.raw ?? "" }]) }];
  });
}

export function markdownArticle(markdown: string): ForumArticle {
  const content = blocks(marked.lexer(markdown, { gfm: true }) as unknown as MdToken[]);
  return { version: 1, doc: { type: "doc", content: content.length ? content : [{ type: "paragraph" }] } };
}

/**
 * 把一段对话正文变成文章草稿。
 *
 * 2026-12-02 抽出：原来只有「整段对话一键分享」用得到它（ShareConversation），
 * 现在多选态也要按选中的几轮生成，两边必须走同一套转换，
 * 否则标题规则、附件提示、参考来源的收法会各写一遍、慢慢走散。
 *
 * 传入的 messages 已经是"要分享的那几条"，本函数不再做筛选。
 */
function buildConversationArticle(title: string, messages: ShareMessage[]) {
  if (messages.some(m => m.streaming)) throw new Error("请等待回答完成后再分享到论坛");
  const notices: string[] = [];
  const content: ArticleNode[] = [];
  const sources = new Map<string, string>();
  for (const message of messages) {
    if (message.attachments?.length && !notices.length) notices.push("附件未随分享导入，可在正文中重新插入图片。");
    if (message.error || !message.content.trim()) continue;
    content.push({ type: "heading", attrs: { level: 2 }, content: textNode(message.role === "user" ? "我" : "知穗") });
    content.push(...(markdownArticle(message.content).doc.content ?? []));
    if (message.stopped) content.push({ type: "paragraph", content: textNode("（回答已中断）", [{ type: "italic" }]) });
    for (const source of message.webSources ?? []) {
      const href = safeArticleHref(source.url);
      if (href && /^https?:/.test(href)) sources.set(href, source.title || href);
    }
  }
  if (!content.length) throw new Error("当前对话还没有可以分享的内容");
  if (sources.size) {
    content.push({ type: "heading", attrs: { level: 2 }, content: textNode("参考来源") });
    for (const [href, label] of sources) content.push({ type: "paragraph", content: textNode(label, [{ type: "link", attrs: { href } }]) });
  }
  return { title: Array.from(title.trim() || "我的知穗学习笔记").slice(0, 60).join(""), article: { version: 1 as const, doc: { type: "doc", content } }, notices };
}

export interface ShareMessage {
  role: "user" | "assistant"; content: string; streaming?: boolean; stopped?: boolean; error?: string;
  attachments?: unknown[]; webSources?: { title?: string; url?: string }[];
  /** 消息时间（秒/毫秒皆可，只用来排序）。多选分享靠它把勾选顺序还原成对话顺序。 */
  at?: number;
}
export function conversationArticle(title: string, messages: ShareMessage[]) {
  return buildConversationArticle(title, messages);
}

/**
 * 多选态专用：只把用户勾中的那几条消息变成文章。
 *
 * 为什么需要它：原来右上角「分享到论坛」一点就把整段对话灌进编辑器，
 * 用户想留的往往只有其中一问一答，灌满之后还得手动删。
 * 多选态里勾完直接分享，编辑器里就只有他要的那几段。
 *
 * picked 是勾选的消息；顺序按它们在对话里出现的原顺序（调用方保证），
 * 不按勾选先后 —— 一篇文章的叙事顺序不该取决于用户点选顺序。
 */
export function pickedConversationArticle(title: string, messages: ShareMessage[]) {
  if (!messages.length) throw new Error("请先选择要分享的对话");
  // 调用方传进来的必须已经是对话原顺序（ChatArea 用 messages.filter 过滤，天然有序）。
  // 只在**每条都带 at 时间戳**时才按时间兜底排一遍：
  // UiMessage 本身没有时间字段，若无条件按 at 排，所有比较结果恒为 0 → 顺序不可控。
  // 宁可保持入参顺序，也不做这种假排序。
  const timed = messages.every((m) => typeof m.at === "number");
  const ordered = timed ? [...messages].sort((a, b) => (a.at as number) - (b.at as number)) : messages;
  return buildConversationArticle(title, ordered);
}
