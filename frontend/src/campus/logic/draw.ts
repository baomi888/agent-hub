/**
 * 校园工具集 · 抽签（纯函数）
 *
 * 抽签这件事，用户只有两个真实期待：**别重复**、**别被人说是内定**。
 * 后者决定了随机源不能用 `Math.random` 糊弄过去 —— 它既不是密码学随机，
 * 也没法向围观的人解释「为什么是这个结果」。所以这里：
 *  - 随机数走 `crypto.getRandomValues` + 拒绝采样，做到严格等概率；
 *  - 抽样用部分 Fisher-Yates，不再用 `sort(() => Math.random() - 0.5)`
 *    （那个写法分布不均，人一多就能看出偏）。
 *
 * 另一件事是「签条」而不是「人」：抽组长是 10 个人里 1 个「是」9 个「否」，
 * 抽奖是 10 个人各 1 份。两者用同一个模型表达 —— 每个条目带**份数**，
 * 展开成签池，抽几根就是几根。这样「否 ×9」是一次设置，不是九次输入。
 */

import type { DrawEntry, DrawStage, DrawState, TallyLine, Ticket } from "../types";

/* ==================== 随机源 ==================== */

/** 均匀整数发生器：`next(n)` 返回 [0, n) 上的整数 */
export interface Rng {
  next(maxExclusive: number): number;
}

const UINT32_RANGE = 0x1_0000_0000;

/**
 * 取 32 位随机无符号整数。
 *
 * 优先 crypto；没有时降级到 Math.random —— 宁可在极老的浏览器上退一步，
 * 也不要让按钮点下去没反应（现场抽签最丢人的是卡住，不是随机源不够学术）。
 */
function fillUint32(buf: Uint32Array): void {
  const c = typeof globalThis === "undefined" ? undefined : globalThis.crypto;
  if (c !== undefined && typeof c.getRandomValues === "function") {
    c.getRandomValues(buf);
    return;
  }
  for (let i = 0; i < buf.length; i += 1) {
    buf[i] = Math.floor(Math.random() * UINT32_RANGE);
  }
}

/**
 * 严格等概率的整数抽样。
 *
 * 为什么不能直接 `randomUint32 % n`：2^32 一般除不尽 n，余数小的那些值会多出现
 * 一点点。人少时看不出来，但这正是「抽签不公平」最容易被质疑的地方，
 * 所以用拒绝采样把落在尾巴上的那几个值丢掉重取。
 */
export const secureRng: Rng = {
  next(maxExclusive: number): number {
    if (!Number.isFinite(maxExclusive) || maxExclusive <= 1) return 0;

    const bound = Math.floor(maxExclusive);
    const limit = Math.floor(UINT32_RANGE / bound) * bound;
    const buf = new Uint32Array(1);

    // 重取次数有上限：理论上几次就中，真出意外也不能让按钮转圈卡死
    for (let guard = 0; guard < 64; guard += 1) {
      fillUint32(buf);
      if (buf[0] < limit) return buf[0] % bound;
    }
    return buf[0] % bound;
  },
};

/**
 * 确定性随机源（仅供自测脚本做可复现的统计检验）。
 *
 * 用 mulberry32：32 位状态、分布够均匀、实现只有几行。
 * 生产代码不要用它 —— 它是可预测的，能被人算出下一个结果。
 */
export function createSeededRng(seed: number): Rng {
  let state = seed >>> 0;
  return {
    next(maxExclusive: number): number {
      if (maxExclusive <= 1) return 0;
      state = (state + 0x6d2b79f5) >>> 0;
      let t = state;
      t = Math.imul(t ^ (t >>> 15), t | 1);
      t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
      const value = ((t ^ (t >>> 14)) >>> 0) / UINT32_RANGE;
      return Math.min(maxExclusive - 1, Math.floor(value * maxExclusive));
    },
  };
}

/* ==================== 签条与签池 ==================== */

/** 份数上限：够用（一个班 60 人）又不至于让签池大到卡住渲染 */
export const MAX_ENTRY_COUNT = 999;

/** 条目数上限：再多就不该用抽签页面了，该用导入文件 */
export const MAX_ENTRIES = 300;

/** 抽取数量上限。一个班抽 60 个已经顶天，再多界面上排不开 */
export const MAX_DRAW_NEED = 200;

/** 展开后的签池：每个条目按份数重复 */
export function expandTickets(entries: readonly DrawEntry[]): Ticket[] {
  const pool: Ticket[] = [];
  for (const entry of entries) {
    const copies = Math.max(1, Math.floor(entry.count));
    for (let i = 0; i < copies; i += 1) {
      pool.push({ entryId: entry.id, label: entry.label });
    }
  }
  return pool;
}

/** 签池总签数（界面上那句「共 10 根签」） */
export function poolSize(entries: readonly DrawEntry[]): number {
  let total = 0;
  for (const entry of entries) total += Math.max(1, Math.floor(entry.count));
  return total;
}

/**
 * 从签池抽 `count` 根签，不重复。
 *
 * 只做「部分洗牌」：抽 3 根就去定前 3 个位置，不对整个池子做全排列。
 * 结果等价（Fisher-Yates 的前 k 步就是均匀的 k-无放回抽样），
 * 但一千根签时省掉大量无意义的交换。
 */
export function drawTickets(
  entries: readonly DrawEntry[],
  count: number,
  rng: Rng = secureRng,
): Ticket[] {
  const pool = expandTickets(entries);
  if (pool.length === 0) return [];

  const wanted = Math.max(0, Math.min(Math.floor(count) || 0, pool.length));

  for (let i = 0; i < wanted; i += 1) {
    const j = i + rng.next(pool.length - i);
    const swap = pool[i];
    pool[i] = pool[j];
    pool[j] = swap;
  }

  return pool.slice(0, wanted);
}

/** 洗牌（保留给「抽完再决定下一步」之类的一般用途，返回新数组不改入参） */
export function shuffle<T>(items: readonly T[], rng: Rng = secureRng): T[] {
  const result = items.slice();
  for (let i = result.length - 1; i > 0; i -= 1) {
    const j = rng.next(i + 1);
    const swap = result[i];
    result[i] = result[j];
    result[j] = swap;
  }
  return result;
}

/**
 * 把抽中的签按条目合并，**保持首次抽中的顺序**。
 *
 * 顺序有意义：抽奖时「第一个抽出来的」往往是最大的奖，
 * 按字典序重排会把这份信息抹掉。同一条目抽中多根签时合并成「否 ×3」，
 * 抽 5 个签条不该在结果里铺成五行一样的字。
 */
export function tally(tickets: readonly Ticket[]): TallyLine[] {
  const lines: TallyLine[] = [];
  const index = new Map<string, TallyLine>();

  for (const ticket of tickets) {
    const hit = index.get(ticket.entryId);
    if (hit !== undefined) {
      hit.count += 1;
      continue;
    }
    const line: TallyLine = { entryId: ticket.entryId, label: ticket.label, count: 1 };
    index.set(ticket.entryId, line);
    lines.push(line);
  }

  return lines;
}

/* ==================== 输入解析 ==================== */

/**
 * 份数后缀，如「否 ×9」「否x9」「否*9」。
 *
 * 之所以支持中英文乘号混写：抄名单的人手上什么键盘都有可能，
 * 让用户为了一个符号去查怎么打，是界面在给人添麻烦。
 */
const COUNT_SUFFIX = /\s*[x×*✕]\s*(\d+)\s*$/i;

/**
 * 解析「添加签条」输入框。
 *
 * 支持在名字后面直接写份数：`否 ×9` → { label: "否", count: 9 }。
 * 这是「抽组长」场景的核心 —— 9 个「否」不该点九次。
 *
 * @returns 解析不出（空串）时为 null
 */
export function parseEntryInput(text: string): { label: string; count: number } | null {
  const trimmed = text.trim();
  if (trimmed === "") return null;

  const matched = COUNT_SUFFIX.exec(trimmed);
  if (matched === null) return { label: trimmed, count: 1 };

  const label = trimmed.slice(0, matched.index).trim();
  if (label === "") return null;

  const parsed = Number.parseInt(matched[1], 10);
  const count = Math.min(MAX_ENTRY_COUNT, Math.max(1, Number.isFinite(parsed) ? parsed : 1));
  return { label, count };
}

/**
 * 解析批量粘贴的名单。
 *
 * 旧版是 textarea 每行一个（模拟群接龙），这个口径必须保留 ——
 * 群里复制出来的就是一段一段的行。
 *
 * 与旧版的差别：每行也支持份数后缀（`否 ×9`），所以从表格里抄来的
 * 「名字 + 份数」可以直接整段贴进来。
 *
 * 去空、去重（同名只保留第一次，份数取两者较大值），保持原顺序。
 */
export function parseNames(text: string): { label: string; count: number }[] {
  const trimmed = text.trim();
  if (trimmed === "") return [];

  const lines = trimmed.split(/\r?\n/);
  const pieces =
    lines.length === 1 && /[,，、;；]/.test(trimmed) ? trimmed.split(/[,，、;；]+/) : lines;

  const index = new Map<string, { label: string; count: number }>();
  const result: { label: string; count: number }[] = [];

  for (const piece of pieces) {
    const parsed = parseEntryInput(piece);
    if (parsed === null) continue;

    const hit = index.get(parsed.label);
    if (hit !== undefined) {
      // 重名多半是粘贴时重复带上了，取较大的份数而不是相加 ——
      // 相加会让「否 ×9」被贴两次变成 18，结果比用户预期偏一倍
      hit.count = Math.max(hit.count, parsed.count);
      continue;
    }
    index.set(parsed.label, parsed);
    result.push(parsed);
  }

  return result;
}

/* ==================== 存档与归一化 ==================== */

/** 四种玩法的显示顺序与名字，导航与切换器共用一份 */
export const DRAW_STAGES: { id: DrawStage; label: string; hint: string }[] = [
  { id: "wheel", label: "转盘", hint: "指针停在哪就是谁，适合抽 1 个" },
  { id: "card", label: "翻卡", hint: "一张张翻开，适合抽 2–5 个" },
  { id: "roller", label: "滚动", hint: "名字快速滚动后急停，人多了最快" },
  { id: "tube", label: "签筒", hint: "从筒里抽签条，抽「是 / 否」最像真的" },
];

/** 默认抽查数量：一次抽一个，最常用的场景 */
export const DEFAULT_DRAW_NEED = 1;

export function emptyDrawState(): DrawState {
  return { v: 1, title: "", entries: [], need: DEFAULT_DRAW_NEED, stage: "wheel", remember: true };
}

function toEntry(raw: unknown): DrawEntry | null {
  if (typeof raw !== "object" || raw === null) return null;
  const record = raw as Record<string, unknown>;
  const label = typeof record.label === "string" ? record.label.trim() : "";
  if (label === "") return null;

  const rawCount = typeof record.count === "number" ? record.count : Number(record.count);
  const count = Number.isFinite(rawCount)
    ? Math.min(MAX_ENTRY_COUNT, Math.max(1, Math.floor(rawCount)))
    : 1;

  // 老数据可能没有 id（手写的脏数据）——用下标兜底，总比整条丢掉强
  const id = typeof record.id === "string" && record.id !== "" ? record.id : `e-${label}`;
  return { id, label, count };
}

/**
 * 读存档时的兜底。
 *
 * 原则与其他工具一致：**坏一个字段不能废掉整份名单**。
 * 用户手上有的是「否 ×9」这种配了几分钟的东西，丢掉比留个残缺更伤人。
 */
export function normalizeDrawState(raw: unknown): DrawState {
  const base = emptyDrawState();
  if (typeof raw !== "object" || raw === null) return base;
  const record = raw as Record<string, unknown>;

  const entries: DrawEntry[] = [];
  const seen = new Set<string>();
  if (Array.isArray(record.entries)) {
    for (const item of record.entries.slice(0, MAX_ENTRIES)) {
      const entry = toEntry(item);
      if (entry === null || seen.has(entry.id)) continue;
      seen.add(entry.id);
      entries.push(entry);
    }
  }

  const rawNeed = typeof record.need === "number" ? record.need : Number(record.need);
  const need = Number.isFinite(rawNeed)
    ? Math.min(MAX_DRAW_NEED, Math.max(1, Math.floor(rawNeed)))
    : DEFAULT_DRAW_NEED;

  const stage: DrawStage =
    record.stage === "wheel" || record.stage === "card" || record.stage === "roller" || record.stage === "tube"
      ? record.stage
      : base.stage;

  return {
    v: 1,
    title: typeof record.title === "string" ? record.title.slice(0, 60) : "",
    entries,
    need,
    // 只有明确写了 false 才算关掉：老数据没这个字段，默认应该是「记住」
    remember: record.remember !== false,
    stage,
  };
}

/**
 * 生成条目 id。
 *
 * 只在浏览器事件里调用，不参与首屏渲染 —— 所以不需要为 SSR 做确定性处理。
 * 用 randomUUID 是因为「复制一份名单」时 id 必须真的不同，
 * 时间戳在同一毫秒内会撞。
 */
export function makeEntryId(): string {
  const c = typeof globalThis === "undefined" ? undefined : globalThis.crypto;
  if (c !== undefined && typeof c.randomUUID === "function") return c.randomUUID();
  return `e${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`;
}
