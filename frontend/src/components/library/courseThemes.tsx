/**
 * 官方课程的「每门课一套设计」（2026-12-24 第四版）。
 *
 * 桌面卡片是这门课的主题色卡（浅色渐变 + 纸纹），卡片右侧放一本**教材书皮**：
 * 深色书皮 + 学科类别小字 + 大字简称 + 一条学科纹理 + 书脊。
 * 手机课程行、详情页头用的是同一本书皮的缩小/放大版，所以点进去看到的封面
 * 和外面那张是同一本。
 *
 * 一门课只写一个颜色：书皮底色 `cover.color`；卡片的浅色主题（bg1/bg2/light/mid）
 * 和描边/徽标用的 accent 全部由它派生，卡片和书皮永远同一个色系。
 */
import type { ReactNode } from "react";
import { hashKbName, KB_COVER_PALETTES } from "@/lib/kbCover";

export type CoverLayout = "v" | "h" | "s";

export type OfficialCourseTheme = {
  key: string;
  /** 课程名包含任一词即命中（按数组顺序先到先得） */
  keywords: string[];
  /** 卡片主题：底色两档渐变、高光、描边与徽标主色（都由书皮色派生） */
  card: { bg1: string; bg2: string; light: string; mid: string; accent: string };
  /** 书皮：底色 / 大字简称 / 学科类别 / 版式 / 底部纹理 */
  cover: {
    color: string;
    short: string;
    category: string;
    layout: CoverLayout;
    pattern: ReactNode;
  };
};

const pat = {
  viewBox: "0 0 120 40",
  fill: "none",
  stroke: "currentColor",
  strokeWidth: 1.6,
  strokeLinecap: "round" as const,
  strokeLinejoin: "round" as const,
  preserveAspectRatio: "xMidYMid slice",
  "aria-hidden": true,
};

/** 正弦曲线：函数与变化 */
const PAT_WAVE = (
  <svg {...pat}>
    <path d="M0 13c10-12 20-12 30 0s20 12 30 0 20-12 30 0 20 12 30 0" />
    <path d="M0 28c10-12 20-12 30 0s20 12 30 0 20-12 30 0 20 12 30 0" opacity=".65" />
  </svg>
);

/** 斜网格：线性变换 */
const PAT_GRID = (
  <svg {...pat}>
    <path d="M-10 40 30 0M10 40 50 0M30 40 70 0M50 40 90 0M70 40 110 0M90 40 130 0" />
    <path d="M130 40 90 0M110 40 70 0M90 40 50 0M70 40 30 0M50 40 10 0M30 40-10 0" opacity=".55" />
  </svg>
);

/** 同心圆：波与场 */
const PAT_RINGS = (
  <svg {...pat}>
    <circle cx="60" cy="46" r="14" />
    <circle cx="60" cy="46" r="27" />
    <circle cx="60" cy="46" r="40" opacity=".65" />
  </svg>
);

/** 时间刻度：时事与年份 */
const PAT_TICKS = (
  <svg {...pat}>
    <path d="M0 30h120" />
    <path d="M10 22v8M20 26v4M30 22v8M40 26v4M50 22v8M60 26v4M70 22v8M80 26v4M90 22v8M100 26v4M110 22v8" />
  </svg>
);

/** 树形点线：结构与层级 */
const PAT_TREE = (
  <svg {...pat}>
    <path d="M60 6 38 22M60 6 82 22M38 22 24 38M38 22 52 38M82 22 68 38M82 22 96 38" />
    <circle cx="60" cy="6" r="3" fill="currentColor" stroke="none" />
    <circle cx="38" cy="22" r="2.6" fill="currentColor" stroke="none" />
    <circle cx="82" cy="22" r="2.6" fill="currentColor" stroke="none" />
  </svg>
);

/** 四线三格：书写与语言 */
const PAT_LINES = (
  <svg {...pat}>
    <path d="M0 8h120M0 32h120" />
    <path d="M0 16h120M0 24h120" strokeDasharray="3 5" opacity=".7" />
  </svg>
);

/** 竹简竖线：规范与条目 */
const PAT_SLIPS = (
  <svg {...pat}>
    <path d="M10 4v36M26 4v36M42 4v36M58 4v36M74 4v36M90 4v36M106 4v36" />
    <path d="M0 12h120M0 30h120" opacity=".6" />
  </svg>
);

/** 年轮：时间与脉络 */
const PAT_RINGS_FLAT = (
  <svg {...pat}>
    <path d="M0 24h120" />
    <circle cx="18" cy="24" r="4" />
    <circle cx="60" cy="24" r="6" />
    <circle cx="102" cy="24" r="4" />
    <path d="M18 12v6M60 8v8M102 12v6" opacity=".7" />
  </svg>
);

/** 心电折线：情绪与节律 */
const PAT_PULSE = (
  <svg {...pat}>
    <path d="M0 24h28l6-13 8 25 8-19 5 7h65" />
    <path d="M0 36h120" opacity=".5" />
  </svg>
);

/** 节点网格：连接与协议 */
const PAT_NODES = (
  <svg {...pat}>
    <path d="M20 10 60 30 100 10M20 30 60 10 100 30" opacity=".7" />
    <circle cx="20" cy="10" r="3" fill="currentColor" stroke="none" />
    <circle cx="60" cy="30" r="3" fill="currentColor" stroke="none" />
    <circle cx="100" cy="10" r="3" fill="currentColor" stroke="none" />
    <circle cx="20" cy="30" r="3" fill="currentColor" stroke="none" />
    <circle cx="60" cy="10" r="3" fill="currentColor" stroke="none" />
    <circle cx="100" cy="30" r="3" fill="currentColor" stroke="none" />
  </svg>
);

/** 放射线：立场与方向 */
const PAT_RAYS = (
  <svg {...pat}>
    <path d="M60 46 0 14M60 46 18 0M60 46 40 0M60 46 60 0M60 46 80 0M60 46 102 0M60 46 120 14" />
  </svg>
);

/** 错位双波：意识与潜意识 */
const PAT_BRAIN = (
  <svg {...pat}>
    <path d="M0 14c8-10 16-10 24 0s16 10 24 0 16-10 24 0 16 10 24 0 16-10 24 0" />
    <path d="M0 30c8-10 16-10 24 0s16 10 24 0 16-10 24 0 16 10 24 0 16-10 24 0" opacity=".6" />
    <path d="M8 22h4M36 22h4M64 22h4M92 22h4" opacity=".8" />
  </svg>
);

/** 名单外的官方课程：平行线 + 圆点（不借用别门课的纹理） */
const PAT_GENERIC = (
  <svg {...pat}>
    <path d="M0 12h120M0 22h120M0 32h120" opacity=".8" />
    <circle cx="24" cy="12" r="3" fill="currentColor" stroke="none" />
    <circle cx="72" cy="22" r="3" fill="currentColor" stroke="none" />
    <circle cx="104" cy="32" r="3" fill="currentColor" stroke="none" />
  </svg>
);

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

/** 书皮色 → 卡片浅色主题：底色两档、高光、中间调、描边主色 */
function cardFrom(color: string): OfficialCourseTheme["card"] {
  return {
    bg1: mix(color, "#ffffff", 0.9),
    bg2: mix(color, "#ffffff", 0.78),
    light: mix(color, "#ffffff", 0.95),
    mid: mix(color, "#ffffff", 0.6),
    accent: color,
  };
}

type CourseSeed = {
  key: string;
  keywords: string[];
  color: string;
  short: string;
  category: string;
  layout: CoverLayout;
  pattern: ReactNode;
};

const SEEDS: CourseSeed[] = [
  { key: "gaoshu", keywords: ["高等数学", "高数", "微积分"], color: "#a2552b", short: "高数", category: "数学", layout: "v", pattern: PAT_WAVE },
  { key: "xiandai", keywords: ["线性代数", "线代"], color: "#2f6b52", short: "线代", category: "数学", layout: "h", pattern: PAT_GRID },
  { key: "wuli", keywords: ["大学物理", "普通物理", "物理"], color: "#2c5c8c", short: "大物", category: "物理", layout: "v", pattern: PAT_RINGS },
  { key: "xingshi", keywords: ["形势与政策", "形策"], color: "#6b4a86", short: "形策", category: "时政", layout: "h", pattern: PAT_TICKS },
  { key: "shuju", keywords: ["数据结构"], color: "#3a6d7c", short: "数据", category: "计算机", layout: "v", pattern: PAT_TREE },
  { key: "yingyu", keywords: ["英语读写", "大学英语", "英语"], color: "#a03e57", short: "英语", category: "外语", layout: "h", pattern: PAT_LINES },
  { key: "sixiu", keywords: ["思想道德", "思修", "法治"], color: "#8c6a22", short: "思修", category: "思政", layout: "v", pattern: PAT_SLIPS },
  { key: "shigang", keywords: ["中国近现代史", "中国近代史", "近代史", "史纲"], color: "#983a2e", short: "史纲", category: "历史", layout: "h", pattern: PAT_RINGS_FLAT },
  { key: "xinli", keywords: ["大学生心理健康", "心理健康"], color: "#2b7f76", short: "健康", category: "心理", layout: "v", pattern: PAT_PULSE },
  { key: "jiwang", keywords: ["计算机网络", "计网", "网络"], color: "#3f4b7a", short: "计网", category: "计算机", layout: "h", pattern: PAT_NODES },
  { key: "mayuan", keywords: ["马克思", "马原"], color: "#7a2626", short: "马原", category: "马列", layout: "v", pattern: PAT_RAYS },
  { key: "psych", keywords: ["心理学"], color: "#5e6b2f", short: "心理", category: "心理", layout: "s", pattern: PAT_BRAIN },
];

export const OFFICIAL_COURSE_THEMES: OfficialCourseTheme[] = SEEDS.map((s) => ({
  key: s.key,
  keywords: s.keywords,
  card: cardFrom(s.color),
  cover: {
    color: s.color,
    short: s.short,
    category: s.category,
    layout: s.layout,
    pattern: s.pattern,
  },
}));

/**
 * 按课程名取主题。
 * 名单外的官方课程：按名字哈希拿一套课本配色，简称取前两个字。
 * 书皮底色用配色里的深墨色（ink）而不是点缀色 —— 奶白字压在上面才够清楚。
 */
export function officialCourseTheme(name: string): OfficialCourseTheme {
  const n = (name || "").trim();
  for (const theme of OFFICIAL_COURSE_THEMES) {
    if (theme.keywords.some((k) => n.includes(k))) return theme;
  }
  const palette = KB_COVER_PALETTES[hashKbName(n) % KB_COVER_PALETTES.length];
  return {
    key: "generic",
    keywords: [],
    card: cardFrom(palette.ink),
    cover: {
      color: palette.ink,
      short: n.slice(0, 2) || "课程",
      category: "课程",
      layout: "h",
      pattern: PAT_GENERIC,
    },
  };
}
