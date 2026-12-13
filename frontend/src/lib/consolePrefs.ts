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
 *   light 暖米纸（默认）/ mint 薄荷纸 / blue 雾蓝纸 / rose 藕粉纸 / dark 深色。
 *
 * 浅色皮肤走 html[data-skin] 覆盖 :root 的色相令牌；深色走 html.dark class
 * （它有 92 处 .dark .xxx 补丁，不能改成属性）。两者互斥：写其中一个必摘另一个。
 * 老数据只有 "dark"/"light" 两个值，照旧能读 —— 读不到的一律当 light。
 */
export type Skin = "light" | "mint" | "blue" | "rose" | "dark";

export const SKINS: { value: Skin; label: string; hint: string }[] = [
  { value: "light", label: "暖米", hint: "默认 · 玉米纸的暖色" },
  { value: "mint", label: "薄荷", hint: "清爽的冷绿纸" },
  { value: "blue", label: "雾蓝", hint: "沉静的冷蓝纸" },
  { value: "rose", label: "藕粉", hint: "柔和的暖粉纸" },
  { value: "dark", label: "深色", hint: "夜间 · 暗底亮字" },
];

const SKIN_VALUES: Skin[] = ["light", "mint", "blue", "rose", "dark"];

/** 把任意存储值收敛成合法皮肤；未知值（含老的其它写法）一律 light */
export function normalizeSkin(raw: string | null | undefined): Skin {
  return SKIN_VALUES.find((s) => s === raw) ?? "light";
}

/**
 * 应用皮肤到 <html>。这是唯一的写入口：内联首帧脚本、设置页都走与它相同的规则，
 * 保证 data-skin 与 dark class 永远互斥（同时存在会让 .dark 之后写的规则赢，
 * 但首帧那一瞬可能闪一下另一种纸色）。
 */
export function applySkin(skin: Skin): void {
  if (typeof document === "undefined") return;
  const el = document.documentElement;
  if (skin === "dark") {
    el.classList.add("dark");
    el.removeAttribute("data-skin");
  } else {
    el.classList.remove("dark");
    if (skin === "light") el.removeAttribute("data-skin");
    else el.setAttribute("data-skin", skin);
  }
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
