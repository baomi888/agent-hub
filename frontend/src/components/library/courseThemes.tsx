/**
 * 官方课程的「每门课一套设计」（2026-12-24 第五版）。
 *
 * 一门课 = 一套浅色课本配色（底色 / 墨字 / 纹样主色）+ 封面两字简称 + 封面纹样。
 * 桌面卡片的渐变底色、卡片右侧的书皮、手机课程行首的小书皮、详情页头的大书皮
 * 全部由这一套配色派生 —— 点进去看到的就是外面那本。
 *
 * 配色取自 v7 设计稿（12 门官方课各一套，与「资料库」页按库名生成的课本封面
 * 共用 KbCover 的造型；只有配色与简称由课程指定，不随名字哈希漂移）。
 */
import { KB_COVER_PALETTES, hashKbName, kbCoverFor, type KbCoverPalette } from "@/lib/kbCover";

export type OfficialCourseTheme = {
  key: string;
  /** 课程名包含任一词即命中（按数组顺序先到先得） */
  keywords: string[];
  /** 书皮配色：底色 / 墨字 / 纹样主色（卡片渐变也由 bg 与 accent 派生） */
  palette: KbCoverPalette;
  /** 书皮上的两字简称 */
  label: string;
  /** 书皮纹样（0–5，对应 KbCover 的 6 种线描） */
  art: number;
};

type CourseSeed = {
  key: string;
  keywords: string[];
  palette: KbCoverPalette;
  label: string;
  art: number;
};

const SEEDS: CourseSeed[] = [
  { key: "gaoshu", keywords: ["高等数学", "高数", "微积分"], palette: { bg: "#ffdd8a", ink: "#6b450e", accent: "#c8892a" }, label: "高数", art: 5 },
  { key: "xiandai", keywords: ["线性代数", "线代"], palette: { bg: "#d8edda", ink: "#28573a", accent: "#4f8f68" }, label: "线代", art: 4 },
  { key: "wuli", keywords: ["大学物理", "普通物理", "物理"], palette: { bg: "#dce3fa", ink: "#31457f", accent: "#5d74b8" }, label: "物理", art: 4 },
  { key: "xingshi", keywords: ["形势与政策", "形策"], palette: { bg: "#d9eaf7", ink: "#28577e", accent: "#4c83ad" }, label: "形策", art: 0 },
  { key: "shuju", keywords: ["数据结构"], palette: { bg: "#e6dcf7", ink: "#543a80", accent: "#8466b5" }, label: "数据", art: 2 },
  { key: "yingyu", keywords: ["英语读写", "大学英语", "英语"], palette: { bg: "#d3ece7", ink: "#1f5c55", accent: "#3f8c83" }, label: "英语", art: 2 },
  { key: "sixiu", keywords: ["思想道德", "思修", "法治"], palette: { bg: "#ffe2cc", ink: "#7c4420", accent: "#c07a44" }, label: "思修", art: 1 },
  { key: "shigang", keywords: ["中国近现代史", "中国近代史", "近代史", "史纲"], palette: { bg: "#f0e2c2", ink: "#66491a", accent: "#a37c36" }, label: "史纲", art: 0 },
  { key: "xinli", keywords: ["大学生心理健康", "心理健康"], palette: { bg: "#f6dde2", ink: "#7d3145", accent: "#b45a72" }, label: "健康", art: 1 },
  { key: "jiwang", keywords: ["计算机网络", "计网", "网络"], palette: { bg: "#dcdff2", ink: "#2f3a63", accent: "#5566a6" }, label: "计网", art: 3 },
  { key: "mayuan", keywords: ["马克思", "马原"], palette: { bg: "#f6d2c8", ink: "#6e2116", accent: "#a8402b" }, label: "马原", art: 2 },
  { key: "psych", keywords: ["心理学"], palette: { bg: "#e3e8c9", ink: "#4b5a20", accent: "#7d8f3f" }, label: "心理", art: 0 },
];

export const OFFICIAL_COURSE_THEMES: OfficialCourseTheme[] = SEEDS.map((s) => ({
  key: s.key,
  keywords: s.keywords,
  palette: s.palette,
  label: s.label,
  art: s.art,
}));

/**
 * 按课程名取主题。
 * 名单外的官方课程：退回按库名哈希生成的课本封面（配色 / 简称 / 纹样都由哈希决定），
 * 和「同学分享」「我的收藏库」里的 KbCover 保持同一套规则。
 */
export function officialCourseTheme(name: string): OfficialCourseTheme {
  const n = (name || "").trim();
  for (const theme of OFFICIAL_COURSE_THEMES) {
    if (theme.keywords.some((k) => n.includes(k))) return theme;
  }
  const fallback = kbCoverFor(n);
  // 哈希取色与 kbCoverFor 一致；显式写出来，避免某天改了哈希内部实现时漂移
  const palette = KB_COVER_PALETTES[hashKbName(n) % KB_COVER_PALETTES.length];
  return {
    key: "generic",
    keywords: [],
    palette,
    label: fallback.label,
    art: fallback.art,
  };
}
