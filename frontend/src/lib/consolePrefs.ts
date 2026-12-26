"use client";

// 设置页对本地偏好的读写。
//
// 为什么单独一层：`baomi.prefs` 曾有两套读写实现、行为不一致 —— 设置页走这里的
// 「读进来 → 改这一项 → 写回去」，而 page.tsx 的 usePrefs 是整对象覆盖写，
// 且读端只回 3 个字段、写端却写 6 个：设置页刚设好的 topK / chunkSize / chunkOverlap
// 一回工作台就被默认值静默重置（用户设置永久丢失，且不易察觉）。
// ⇒ 两边**必须共用**本文件的 readPrefs / patchPrefs（usePrefs 已改为复用）。
const PREFS_KEY = "baomi.prefs";
const THEME_KEY = "theme";

/** 检索条数默认值。须与后端 core/config.py::TOP_K_DEFAULT 一致，改一处要改两处 */
export const DEFAULT_TOP_K = 3;

/**
 * 字号档位。
 *
 * 2026-12-03 改：原来是三档写死（标准 100% / 大 112.5% / 特大 125%），
 * 用户要的是「像调音量那样连续可调，能拖也能按加减」。
 * 所以真正生效的改成 html 上的 --fs-scale（百分比数字，90–130），
 * 三档退化成它的三个预设点 —— 老值照旧能读，不会丢用户设置。
 *   m → 100   l → 112   xl → 125   auto → 跟随系统（不设根字号）
 */
export type FontScale = "auto" | "m" | "l" | "xl";

/** 用户可调范围（百分比）。下限 90 再小就压到 13px 以下，与"字太小"的反馈相反。 */
export const FS_MIN = 90;
export const FS_MAX = 130;
export const FS_DEFAULT = 100;

/** 三档对应的百分比。保留这个名字给老代码用。 */
export const FONT_SCALE_OPTIONS: { value: FontScale; label: string }[] = [
  { value: "auto", label: "跟随系统" },
  { value: "m", label: "标准" },
  { value: "l", label: "大" },
  { value: "xl", label: "特大" },
];

const PRESET_PERCENT: Record<Exclude<FontScale, "auto">, number> = { m: 100, l: 112, xl: 125 };

/** 档位名 → 百分比（auto 返回 null，表示"别设根字号，交给系统"）。 */
export function presetToPercent(f: FontScale): number | null {
  return f === "auto" ? null : PRESET_PERCENT[f];
}

/** 百分比 → 最接近的档位名。用于兼容老代码与"跟随系统"按钮的选中态。 */
export function percentToPreset(pct: number | null): FontScale {
  if (pct == null) return "auto";
  let best: FontScale = "m";
  let gap = Infinity;
  for (const [k, v] of Object.entries(PRESET_PERCENT)) {
    const d = Math.abs(v - pct);
    if (d < gap) { gap = d; best = k as FontScale; }
  }
  return best;
}

/** 把任意来源的百分比收敛到合法区间（整数）。 */
export function normalizePercent(v: unknown): number {
  const n = typeof v === "number" ? v : Number(v);
  if (!Number.isFinite(n)) return FS_DEFAULT;
  return Math.round(Math.min(FS_MAX, Math.max(FS_MIN, n)));
}

/** 把任何来源的档位值收敛到合法值。"s" 是旧档位名，等价于标准。 */
export function normalizeFontScale(v: unknown): FontScale {
  if (v === "l" || v === "xl" || v === "auto") return v;
  return "m";
}

function read(): Record<string, unknown> {
  try {
    const raw = localStorage.getItem(PREFS_KEY);
    return raw ? (JSON.parse(raw) as Record<string, unknown>) : {};
  } catch {
    /* 隐私模式 / 脏数据：按空处理，不让设置页白屏 */
    return {};
  }
}

export function readPrefs(): Record<string, unknown> {
  return read();
}

/** 只覆盖传进来的键，其余原样保留 */
export function patchPrefs(patch: Record<string, unknown>): void {
  try {
    localStorage.setItem(PREFS_KEY, JSON.stringify({ ...read(), ...patch }));
  } catch {
    /* 写不进去就算了：这只是偏好，不是数据 */
  }
}

/**
 * 主题皮肤（2026-12-13）。存 localStorage.theme，取值：
 *   light 暖米纸（默认）/ mint 薄荷纸 / blue 雾蓝纸 / rose 藕粉纸 / dark 深色
 *   2026-12-24 新增二次元专区两款独立皮肤：nahida 小草神 / elaina 伊蕾娜。
 *   2026-12-25 二次元专区扩到 7 款：新增 miku 初音未来 / madoka 魔法少女小圆 /
 *   bocchi 孤独摇滚 / lemon 柠檬树下 / seabed 海底午后，各自一套插画与配色。
 *   它们不走「纸张 × 系列」组合：各自的插画与配色是成对的一套，根节点同时打
 *   data-series="anime"，让原系列专属的缩放/滤镜规则不落到它们身上。
 *
 * 浅色皮肤走 html[data-skin] 覆盖 :root 的色相令牌；深色走 html.dark class
 * （它有 92 处 .dark .xxx 补丁，不能改成属性）。两者互斥：写其中一个必摘另一个。
 * 老数据只有 "dark"/"light" 两个值，照旧能读 —— 读不到的一律当 light。
 */
export type Skin =
  | "light"
  | "mint"
  | "blue"
  | "rose"
  | "dark"
  | "nahida"
  | "elaina"
  | "miku"
  | "madoka"
  | "bocchi"
  | "lemon"
  | "seabed";

/** 二次元专区：独立于三档纸张的五套皮肤之外，收在「更多 → 二次元」里 */
// artist：主题插画的原画师署名（2026-12-25，按每张原画在交接聊天里的先后顺序对应）；
// 专区卡片逐款展示并在专区底部声明版权归原作者，避免无署名使用带来侵权风险。
export const ANIME_SKINS: { value: Skin; label: string; hint: string; thumb: string; artist?: string }[] = [
  { value: "nahida", label: "小草神", hint: "二次元 · 林间薄荷与暖光", thumb: "/themes/nahida/face.webp" },
  { value: "elaina", label: "伊蕾娜", hint: "二次元 · 奶油纸与灰蓝", thumb: "/themes/elaina/face.webp" },
  { value: "miku", label: "初音未来", hint: "二次元 · 晴空青与雪白", thumb: "/themes/miku/face.webp", artist: "シャオ" },
  { value: "madoka", label: "魔法少女小圆", hint: "二次元 · 星夜羽与蔷薇粉", thumb: "/themes/madoka/face.webp", artist: "鵺こころ（nueco）" },
  { value: "bocchi", label: "孤独摇滚", hint: "二次元 · 夕阳电车与暖红", thumb: "/themes/bocchi/face.webp", artist: "中柴" },
  { value: "lemon", label: "柠檬树下", hint: "二次元 · 柠檬黄与叶影绿", thumb: "/themes/lemon/face.webp", artist: "Ashima" },
  { value: "seabed", label: "海底午后", hint: "二次元 · 靛蓝海水与橘色晚霞", thumb: "/themes/seabed/face.webp", artist: "いちご" },
];

export const SKINS: { value: Skin; label: string; hint: string }[] = [
  { value: "light", label: "暖米", hint: "默认 · 玉米纸的暖色" },
  { value: "mint", label: "薄荷", hint: "清爽的冷绿纸" },
  { value: "blue", label: "雾蓝", hint: "沉静的冷蓝纸" },
  { value: "rose", label: "藕粉", hint: "柔和的暖粉纸" },
  { value: "dark", label: "深色", hint: "夜间 · 暗底亮字" },
];

const SKIN_VALUES: Skin[] = [
  "light", "mint", "blue", "rose", "dark",
  "nahida", "elaina", "miku", "madoka", "bocchi", "lemon", "seabed",
];

/** 二次元专区皮肤（7 款：现有插画主题各自独立，不参与「纸张 × 系列」） */
const ANIME_VALUES: string[] = ANIME_SKINS.map((o) => o.value);
export function isAnimeSkin(skin: string | null | undefined): boolean {
  return !!skin && ANIME_VALUES.includes(skin);
}

/**
 * 特别主题「五百万」（2026-12-24）：独立于三档纸张 × 系列与二次元专区之外的
 * 第 16 款，归在主题类别「萌宠」里。存 localStorage.zs.special（不是 theme），
 * 根节点打 data-special="wubaiwan"；激活期间不改写 theme / zs.series / zs.motion，
 * 所以退出或刷新后都能回到原来的普通组合。
 */
export type SpecialTheme = "wubaiwan";
export const SPECIAL_KEY = "zs.special";
export const SPECIAL_THEMES: { value: SpecialTheme; label: string; hint: string; thumb: string }[] = [
  { value: "wubaiwan", label: "五百万", hint: "窗边有只猫，陪你读一会儿。", thumb: "/themes/wubaiwan/face.webp" },
];
const SPECIAL_VALUES: SpecialTheme[] = ["wubaiwan"];

/** 是否合法特别主题值；非法值按没有特别主题处理（回退普通逻辑） */
export function isSpecialTheme(raw: string | null | undefined): raw is SpecialTheme {
  return !!raw && (SPECIAL_VALUES as string[]).includes(raw);
}

/** 当前生效的特别主题：以根节点 data-special 为准（URL 预览也只打到根节点） */
export function readSpecial(): SpecialTheme | null {
  if (typeof document === "undefined") return null;
  const v = document.documentElement.getAttribute("data-special");
  return isSpecialTheme(v) ? v : null;
}

/** 存储里上次选中的普通主题（特别主题激活期间 theme 键保持不动） */
export function storedSkin(): Skin {
  try {
    return normalizeSkin(localStorage.getItem(THEME_KEY));
  } catch {
    return "light";
  }
}

/** 存储里上次的普通系列（layer / wash / real，永不写 anime / pet） */
export function storedSeries(): "layer" | "wash" | "real" {
  try {
    const s = localStorage.getItem("zs.series");
    return s === "real" || s === "wash" ? s : "layer";
  } catch {
    return "layer";
  }
}

/**
 * 激活特别主题：只写 zs.special 与根节点 data-special，并摘掉 dark / data-skin /
 * data-series —— 旧主题的深色补丁、系列缩放与滤镜一条都不许残留；
 * 按浅色渲染。data-motion 与存储里的 theme / zs.series / zs.motion 原样保留。
 */
export function applySpecialTheme(value: SpecialTheme = "wubaiwan"): void {
  if (typeof document === "undefined") return;
  const el = document.documentElement;
  el.classList.remove("dark");
  el.removeAttribute("data-skin");
  el.removeAttribute("data-series");
  el.setAttribute("data-special", value);
  try {
    localStorage.setItem(SPECIAL_KEY, value);
  } catch {
    /* 偏好写不进去只影响本次刷新后的记忆 */
  }
}

/** 离开特别态：清根节点标记与存储键（theme / zs.series 不动） */
function leaveSpecial(): void {
  document.documentElement.removeAttribute("data-special");
  try {
    localStorage.removeItem(SPECIAL_KEY);
  } catch {
    /* ignore */
  }
}

/** 恢复上次普通组合：读回特别主题期间从未被改写的 theme 与 zs.series */
export function restoreStoredTheme(): { skin: Skin; series: string } {
  const skin = storedSkin();
  applySkin(skin);
  return { skin, series: isAnimeSkin(skin) ? "anime" : storedSeries() };
}

/** 把任意存储值收敛成合法皮肤；未知值（含老的其它写法）一律 light */
export function normalizeSkin(raw: string | null | undefined): Skin {
  return SKIN_VALUES.find((s) => s === raw) ?? "light";
}

/**
 * 应用皮肤到 <html>。这是唯一的写入口：内联首帧脚本、设置页都走与它相同的规则，
 * 保证 data-skin 与 dark class 永远互斥（同时存在会让 .dark 之后写的规则赢，
 * 但首帧那一瞬可能闪一下另一种纸色）。
 * data-series 一并收口：二次元皮肤写 "anime"，其余写回存储里的普通系列。
 * 选任何普通皮肤都会先退出特别主题（摘 data-special 与 zs.special）。
 */
export function applySkin(skin: Skin): void {
  if (typeof document === "undefined") return;
  const el = document.documentElement;
  leaveSpecial();
  if (skin === "dark") {
    el.classList.add("dark");
    el.removeAttribute("data-skin");
  } else {
    el.classList.remove("dark");
    if (skin === "light") el.removeAttribute("data-skin");
    else el.setAttribute("data-skin", skin);
  }
  el.setAttribute("data-series", isAnimeSkin(skin) ? "anime" : storedSeries());
}

export function readSkin(): Skin {
  if (typeof document === "undefined") return "light";
  if (document.documentElement.classList.contains("dark")) return "dark";
  return normalizeSkin(document.documentElement.getAttribute("data-skin"));
}

export function writeSkin(skin: Skin): void {
  applySkin(skin);
  try {
    localStorage.setItem(THEME_KEY, skin);
  } catch {
    /* 偏好写不进去就算了 */
  }
}

/** 向后兼容：设置页旧代码把主题当布尔用。dark 为 true 当且仅当深色皮肤。 */
export function readTheme(): boolean {
  return readSkin() === "dark";
}

export function writeTheme(dark: boolean): void {
  writeSkin(dark ? "dark" : "light");
}

/**
 * 应用字号。
 *
 * 2026-12-03：真正的旋钮是 html 上的 --fs-scale（百分比）。tokens.css 里
 * `html { font-size: calc(100% * var(--fs-scale) / 100) }`，所有 rem 字号
 * 跟着整体缩放，一处生效、不动任何既有规则。
 * data-fs 继续写（保留 s/m/l/xl 的语义），给还在读它的老样式兜底。
 *
 * 传 null = 跟随系统：只删变量，不设根字号，尊重浏览器/系统的默认字号。
 */
export function applyFontScale(f: FontScale | number | null): void {
  const root = document.documentElement;
  const pct = typeof f === "number" ? normalizePercent(f) : f === null ? null : presetToPercent(f);
  if (pct == null) {
    root.style.removeProperty("--fs-scale");
    root.dataset.fs = "auto";
  } else {
    root.style.setProperty("--fs-scale", String(pct));
    root.dataset.fs = percentToPreset(pct);
  }
  patchPrefs({ fontScale: pct == null ? "auto" : pct });
}

/** 读当前生效的百分比；auto 返回 null。给滑块的初始值用。 */
export function readFontPercent(): number | null {
  if (typeof document === "undefined") return null;
  const raw = document.documentElement.style.getPropertyValue("--fs-scale").trim();
  if (!raw) return null;
  const n = Number(raw);
  return Number.isFinite(n) ? normalizePercent(n) : FS_DEFAULT;
}
