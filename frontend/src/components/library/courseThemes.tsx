/**
 * 官方课程的「每门课一套设计」（2026-12-24）。
 *
 * 以前官方课程只有 3 种卡片在循环，跟课程内容无关；现在每门课有自己的
 * 主题色（卡片渐变 + 封皮配色）和专属线描插画（按课程内容画：函数曲线、
 * 线性变换、原子轨道、二叉树…）。新增官方课程不在名单里时，按名字哈希
 * 落到一套封面色 + 通用课本插画，不会退回 3 种循环。
 *
 * 颜色只在这里写一份：桌面卡片通过内联 CSS 变量（--c-bg1 等）取，
 * 手机端封皮书用同一套 `cover` 调色板，两端不会出现「桌面绿、手机紫」。
 */
import type { ReactNode } from "react";
import { hashKbName, KB_COVER_PALETTES, type KbCoverPalette } from "@/lib/kbCover";

export type OfficialCourseTheme = {
  key: string;
  /** 课程名包含任一词即命中（按数组顺序先到先得） */
  keywords: string[];
  /** 卡片主题（桌面渐变卡 + 插画描线） */
  card: { bg1: string; bg2: string; light: string; mid: string; accent: string };
  /** 封皮书配色（手机端课程行） */
  cover: KbCoverPalette;
  art: ReactNode;
};

const svgProps = {
  className: "lib-cc-art",
  viewBox: "0 0 130 100",
  fill: "none",
  stroke: "currentColor",
  strokeWidth: 1.8,
  strokeLinecap: "round" as const,
  strokeLinejoin: "round" as const,
  "aria-hidden": true,
};

const ART_GAOSHU = (
  <svg {...svgProps}>
    <path d="M14 18v66h102" strokeWidth="2.2" />
    <path d="M24 26C44 66 74 70 104 30V80H24Z" fill="var(--c-light)" stroke="none" />
    <path d="M24 26C44 66 74 70 104 30" strokeWidth="2.2" />
    <path d="M48 54.5V80M82 51V80" strokeDasharray="3 4" opacity=".55" />
    <circle cx="48" cy="54.5" r="3.4" fill="currentColor" stroke="none" />
    <circle cx="82" cy="51" r="3.4" fill="currentColor" stroke="none" />
    <path d="M112 12v12M106 18h12" opacity=".8" />
  </svg>
);

const ART_XIANDAI = (
  <svg {...svgProps}>
    <path d="M26 76H86M26 76V22" strokeDasharray="3 4" opacity=".5" />
    <path d="M26 76 86 60 106 30 46 46Z" fill="var(--c-light)" strokeWidth="2" />
    <path d="M36 61 96 45M56 68 76 38" opacity=".5" />
    <path d="M26 76 86 60" strokeWidth="2.4" />
    <path d="M26 76 46 46" strokeWidth="2.4" />
    <path d="M76 58 86 60 78.5 66.5" fill="none" />
    <path d="M37.3 51 46 46 44.7 56" fill="none" />
    <circle cx="26" cy="76" r="3.6" fill="currentColor" stroke="none" />
    <path d="M104 14v12M98 20h12" opacity=".8" />
  </svg>
);

const ART_WULI = (
  <svg {...svgProps}>
    <g transform="translate(64 52)">
      <ellipse rx="44" ry="15" transform="rotate(28)" strokeWidth="1.7" />
      <ellipse rx="44" ry="15" transform="rotate(-28)" strokeWidth="1.7" />
      <ellipse rx="44" ry="15" strokeWidth="1.4" opacity=".7" />
      <circle r="10" fill="var(--c-mid)" strokeWidth="2" />
      <circle r="4" fill="currentColor" stroke="none" />
      <circle cx="30.4" cy="3.1" r="4.2" fill="currentColor" stroke="none" />
      <circle cx="-19.6" cy="23.5" r="4" fill="var(--c-light)" strokeWidth="1.7" />
      <circle cx="-41.3" cy="-5.1" r="3.6" fill="var(--c-mid)" strokeWidth="1.6" />
    </g>
    <path d="M112 12v12M106 18h12M18 76v10M13 81h10" opacity=".75" />
  </svg>
);

const ART_XINGSHI = (
  <svg {...svgProps}>
    <g transform="translate(46 48)">
      <circle r="32" fill="var(--c-light)" strokeWidth="2" />
      <ellipse rx="13" ry="32" strokeWidth="1.3" opacity=".6" />
      <path d="M-27-15Q0-21 27-15M-31 2Q0-3 31 2M-26 18Q0 13 26 18" strokeWidth="1.3" opacity=".6" />
    </g>
    <g transform="rotate(-7 98 66)">
      <rect x="72" y="44" width="50" height="42" rx="4" fill="#fffdf6" strokeWidth="1.8" />
      <path d="M79 53h22" strokeWidth="3" />
      <path d="M79 62h36M79 69h36M79 76h24" strokeWidth="1.5" opacity=".65" />
    </g>
    <path d="M112 12v12M106 18h12" opacity=".8" />
  </svg>
);

const ART_SHUJU = (
  <svg {...svgProps}>
    <path d="M65 17 40 45M65 17 90 45M40 45 26 75M40 45 56 75M90 45 74 75M90 45 104 75" opacity=".85" />
    <circle cx="65" cy="17" r="7.5" fill="var(--c-mid)" strokeWidth="2" />
    <circle cx="40" cy="45" r="7" fill="var(--c-light)" strokeWidth="1.8" />
    <circle cx="90" cy="45" r="7" fill="var(--c-light)" strokeWidth="1.8" />
    <circle cx="26" cy="75" r="6.5" fill="var(--c-light)" strokeWidth="1.8" />
    <circle cx="56" cy="75" r="6.5" fill="var(--c-mid)" strokeWidth="1.8" />
    <circle cx="74" cy="75" r="6.5" fill="var(--c-mid)" strokeWidth="1.8" />
    <circle cx="104" cy="75" r="6.5" fill="var(--c-light)" strokeWidth="1.8" />
    <path d="M112 12v12M106 18h12" opacity=".8" />
  </svg>
);

const ART_YINGYU = (
  <svg {...svgProps}>
    <path d="M24 20h62a10 10 0 0 1 10 10v16a10 10 0 0 1-10 10H44l-14 12V56h-6a10 10 0 0 1-10-10V30a10 10 0 0 1 10-10Z" fill="var(--c-light)" strokeWidth="2" />
    <text x="34" y="45" fontFamily="Georgia, 'Times New Roman', serif" fontSize="24" fontWeight="700" fill="currentColor" stroke="none">Aa</text>
    <path d="M72 50h40a9 9 0 0 1 9 9v12a9 9 0 0 1-9 9h-9v11L90 80H72a9 9 0 0 1-9-9V59a9 9 0 0 1 9-9Z" fill="#fffdf6" strokeWidth="1.8" />
    <path d="M74 62h30M74 70h20" strokeWidth="1.6" opacity=".65" />
    <path d="M114 12v10M109 17h10" opacity=".75" />
  </svg>
);

const ART_SIXIU = (
  <svg {...svgProps}>
    <path d="M62 42V84M38 86h48" />
    <path d="M22 42h80" strokeWidth="2" />
    <circle cx="62" cy="42" r="4.5" fill="var(--c-mid)" strokeWidth="1.8" />
    <path d="M62 30v8" strokeWidth="2" />
    <circle cx="62" cy="27" r="3.6" fill="currentColor" stroke="none" />
    <path d="M26 42 5 62M26 42l21 20M98 42 77 62M98 42l21 20" strokeWidth="1.4" />
    <path d="M5 62h42c0 12-9 20-21 20S5 74 5 62Z" fill="var(--c-light)" strokeWidth="1.8" />
    <path d="M77 62h42c0 12-9 20-21 20s-21-8-21-20Z" fill="var(--c-light)" strokeWidth="1.8" />
    <path d="M112 12v12M106 18h12" opacity=".8" />
  </svg>
);

const ART_SHIGANG = (
  <svg {...svgProps}>
    <g transform="rotate(-4 65 52)">
      <rect x="24" y="26" width="82" height="52" rx="2" fill="var(--c-light)" strokeWidth="1.8" />
      <rect x="15" y="20" width="15" height="64" rx="7.5" fill="var(--c-mid)" strokeWidth="1.8" />
      <rect x="100" y="20" width="15" height="64" rx="7.5" fill="var(--c-mid)" strokeWidth="1.8" />
      <path d="M39 39h52M39 49h52M39 59h32" strokeWidth="1.6" opacity=".65" />
      <rect x="83" y="55" width="13" height="13" rx="2.5" fill="currentColor" stroke="none" />
    </g>
    <path d="M112 10v10M107 15h10" opacity=".75" />
  </svg>
);

const ART_XINLI = (
  <svg {...svgProps}>
    <path d="M63 84C32 63 22 44 35 32c10-9 22-4 28 6 6-10 18-15 28-6 13 12 3 31-28 52Z" fill="var(--c-light)" strokeWidth="2.1" />
    <path d="M42 54h12l6-12 8 22 6-10h12" strokeWidth="2.1" />
    <path d="M110 18v12M104 24h12" opacity=".8" />
    <path d="M18 26v8M14 30h8" opacity=".6" />
  </svg>
);

const ART_JIWANG = (
  <svg {...svgProps}>
    <path d="M24 22H108V78H24Z" strokeDasharray="3 4" opacity=".4" />
    <path d="M65 50 24 22M65 50 108 22M65 50 24 78M65 50 108 78" opacity=".85" />
    <circle cx="24" cy="22" r="7" fill="var(--c-light)" strokeWidth="1.8" />
    <circle cx="108" cy="22" r="7" fill="var(--c-light)" strokeWidth="1.8" />
    <circle cx="24" cy="78" r="7" fill="var(--c-light)" strokeWidth="1.8" />
    <circle cx="108" cy="78" r="7" fill="var(--c-light)" strokeWidth="1.8" />
    <circle cx="65" cy="50" r="12" fill="var(--c-mid)" strokeWidth="2" />
    <path d="M57 50h16M65 42v16" strokeWidth="1.5" opacity=".75" />
    <path d="M114 12v10M109 17h10" opacity=".75" />
  </svg>
);

const ART_MAYUAN = (
  <svg {...svgProps}>
    <g transform="rotate(-5 65 52)">
      <rect x="88" y="24" width="10" height="56" rx="2" fill="var(--c-light)" strokeWidth="1.6" />
      <rect x="30" y="18" width="64" height="68" rx="5" fill="currentColor" strokeWidth="2" />
      <path d="M42 18v68" stroke="var(--c-light)" strokeWidth="2" opacity=".55" />
      <path d="M72 18v22l-6-5-6 5V18Z" fill="var(--c-light)" stroke="none" />
      <circle cx="63" cy="56" r="15" strokeWidth="4" strokeDasharray="3 6.2" fill="none" />
      <circle cx="63" cy="56" r="11.5" fill="#fffdf6" stroke="none" />
      <circle cx="63" cy="56" r="11.5" fill="none" strokeWidth="1.5" />
      <circle cx="63" cy="56" r="4.2" fill="currentColor" stroke="none" />
    </g>
    <path d="M112 12v12M106 18h12" opacity=".8" />
  </svg>
);

const ART_PSYCH = (
  <svg {...svgProps}>
    <path d="M18 92c4-14 20-22 40-22s36 8 40 22" fill="var(--c-light)" strokeWidth="1.8" />
    <circle cx="58" cy="48" r="24" fill="var(--c-light)" strokeWidth="2.1" />
    <path d="M58 24c0-7 2-12 6-16" strokeWidth="2.1" />
    <path d="M64 12c1-7 8-10 14-9-1 7-7 11-14 9Z" fill="var(--c-mid)" strokeWidth="1.8" />
    <path d="M60 10c-5-4-11-4-16-1 4 5 10 6 16 1Z" fill="var(--c-light)" strokeWidth="1.8" />
    <circle cx="50" cy="48" r="2.6" fill="currentColor" stroke="none" />
    <circle cx="68" cy="48" r="2.6" fill="currentColor" stroke="none" />
    <path d="M50 59c4 5 12 5 16 0" strokeWidth="2" />
    <path d="M108 24v12M102 30h12" opacity=".8" />
  </svg>
);

/** 名单外的官方课程：通用课本插画（不借用别门课的图案） */
const ART_GENERIC = (
  <svg {...svgProps}>
    <path d="M66 30c-12-7-25-8-36-4v46c11-4 24-3 36 4V30Z" fill="var(--c-light)" strokeWidth="2" />
    <path d="M66 30c12-7 25-8 36-4v46c-11-4-24-3-36 4V30Z" fill="var(--c-light)" strokeWidth="2" />
    <path d="M66 30v46" strokeWidth="2" />
    <path d="M40 42h16M40 52h16M76 42h16M76 52h16" strokeWidth="1.6" opacity=".6" />
    <path d="M112 12v12M106 18h12" opacity=".8" />
  </svg>
);

export const OFFICIAL_COURSE_THEMES: OfficialCourseTheme[] = [
  {
    key: "gaoshu",
    keywords: ["高等数学", "高数", "微积分"],
    card: { bg1: "#fcf4df", bg2: "#f8e5b6", light: "#fbecc6", mid: "#f3d58f", accent: "#a76809" },
    cover: { bg: "#ffdd8a", ink: "#6b450e", accent: "#c8892a" },
    art: ART_GAOSHU,
  },
  {
    key: "xiandai",
    keywords: ["线性代数", "线代"],
    card: { bg1: "#f0f6ed", bg2: "#e0eedd", light: "#e7f1e4", mid: "#c6dfc6", accent: "#4b8460" },
    cover: { bg: "#d8edda", ink: "#28573a", accent: "#4f8f68" },
    art: ART_XIANDAI,
  },
  {
    key: "wuli",
    keywords: ["大学物理", "普通物理", "物理"],
    card: { bg1: "#eef1fb", bg2: "#dfe6f8", light: "#e8ebfa", mid: "#c3cdf0", accent: "#566ba6" },
    cover: { bg: "#dce3fa", ink: "#31457f", accent: "#5d74b8" },
    art: ART_WULI,
  },
  {
    key: "xingshi",
    keywords: ["形势与政策", "形策"],
    card: { bg1: "#ecf4fa", bg2: "#dae8f5", light: "#e3eff8", mid: "#bcd9ef", accent: "#4a7fa8" },
    cover: { bg: "#d9eaf7", ink: "#28577e", accent: "#4c83ad" },
    art: ART_XINGSHI,
  },
  {
    key: "shuju",
    keywords: ["数据结构"],
    card: { bg1: "#f4f0fa", bg2: "#e9e0f6", light: "#efe6fa", mid: "#d3c0ee", accent: "#7758a6" },
    cover: { bg: "#e6dcf7", ink: "#543a80", accent: "#8466b5" },
    art: ART_SHUJU,
  },
  {
    key: "yingyu",
    keywords: ["英语读写", "大学英语", "英语"],
    card: { bg1: "#eaf5f3", bg2: "#d6ebe7", light: "#e0f2f0", mid: "#b7ded9", accent: "#2f8781" },
    cover: { bg: "#d3ece7", ink: "#1f5c55", accent: "#3f8c83" },
    art: ART_YINGYU,
  },
  {
    key: "sixiu",
    keywords: ["思想道德", "思修", "法治"],
    card: { bg1: "#faf0e8", bg2: "#f3ddcc", light: "#f4e5d8", mid: "#e4c4a8", accent: "#a9613b" },
    cover: { bg: "#ffe2cc", ink: "#7c4420", accent: "#c07a44" },
    art: ART_SIXIU,
  },
  {
    key: "shigang",
    keywords: ["中国近现代史", "近现代史", "史纲"],
    card: { bg1: "#f3f5e7", bg2: "#e8ecd0", light: "#edf0d8", mid: "#d3daa6", accent: "#6e7c33" },
    cover: { bg: "#e3e8c9", ink: "#4b5a20", accent: "#7d8f3f" },
    art: ART_SHIGANG,
  },
  {
    key: "xinli",
    keywords: ["大学生心理健康", "心理健康"],
    card: { bg1: "#fbf0f2", bg2: "#f6dfe4", light: "#fae4e9", mid: "#eebcc7", accent: "#b45872" },
    cover: { bg: "#f6dde2", ink: "#7d3145", accent: "#b45a72" },
    art: ART_XINLI,
  },
  {
    key: "jiwang",
    keywords: ["计算机网络", "计网", "网络"],
    card: { bg1: "#f8eff6", bg2: "#efddec", light: "#f3e4f1", mid: "#dfbfdb", accent: "#9b5f98" },
    cover: { bg: "#e8d9e8", ink: "#693666", accent: "#9b5f98" },
    art: ART_JIWANG,
  },
  {
    key: "mayuan",
    keywords: ["马克思", "马原"],
    card: { bg1: "#fbf0eb", bg2: "#f4dbd2", light: "#f8e4dc", mid: "#e7b7a5", accent: "#a4472f" },
    cover: { bg: "#f6d2c8", ink: "#6e2116", accent: "#a8402b" },
    art: ART_MAYUAN,
  },
  {
    key: "psych",
    keywords: ["心理学"],
    card: { bg1: "#edf5f7", bg2: "#d8e9ee", light: "#e2eff3", mid: "#b8d8e1", accent: "#3b7c8a" },
    cover: { bg: "#d6e9ee", ink: "#1f4f57", accent: "#3b7c8a" },
    art: ART_PSYCH,
  },
];

function hexRgb(hex: string): [number, number, number] {
  const h = hex.replace("#", "");
  const n = parseInt(h.length === 3 ? h.replace(/(.)/g, "$1$1") : h, 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

function mix(a: string, b: string, t: number): string {
  const [r1, g1, b1] = hexRgb(a);
  const [r2, g2, b2] = hexRgb(b);
  const c = (x: number, y: number) => Math.round(x + (y - x) * t).toString(16).padStart(2, "0");
  return `#${c(r1, r2)}${c(g1, g2)}${c(b1, b2)}`;
}

/** 按课程名取主题；名单外的按名字哈希拿一套协调配色 + 通用课本插画 */
export function officialCourseTheme(name: string): OfficialCourseTheme {
  const n = (name || "").trim();
  for (const theme of OFFICIAL_COURSE_THEMES) {
    if (theme.keywords.some((k) => n.includes(k))) return theme;
  }
  const cover = KB_COVER_PALETTES[hashKbName(n) % KB_COVER_PALETTES.length];
  return {
    key: "generic",
    keywords: [],
    card: {
      bg1: mix(cover.bg, "#ffffff", 0.62),
      bg2: cover.bg,
      light: mix(cover.bg, "#ffffff", 0.74),
      mid: mix(cover.bg, cover.ink, 0.16),
      accent: cover.accent,
    },
    cover,
    art: ART_GENERIC,
  };
}
