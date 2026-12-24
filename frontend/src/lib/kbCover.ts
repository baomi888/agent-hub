/**
 * 资料库课程模板与「按库名生成的课本封面」。
 *
 * 两件事合在一处：
 * 1. `kbCoverFor(name)` —— 不必给每个库单独配图：同一个库名永远得到同一套
 *    配色 + 纹样 + 封面书名，学生自己起的名字（如「王老师的高数笔记」）也会有一张
 *    像课本的封面，刷新、换端都不变。纯前端哈希，不动后端与数据库。
 * 2. `KB_COURSE_TEMPLATES` —— 大学常见课程清单，建库时可以直接挑一门课当模板
 *    （名字即课程名，封面仍由同一个函数按名字生成）。
 */

export type KbCoverPalette = { bg: string; ink: string; accent: string };

/** 12 套暖调课本配色（底色柔和、文字够深，保持纸面感，不用荧光色）。 */
export const KB_COVER_PALETTES: KbCoverPalette[] = [
  { bg: "#ffdd8a", ink: "#6b450e", accent: "#c8892a" },
  { bg: "#d8edda", ink: "#28573a", accent: "#4f8f68" },
  { bg: "#dce3fa", ink: "#31457f", accent: "#5d74b8" },
  { bg: "#ffe2cc", ink: "#7c4420", accent: "#c07a44" },
  { bg: "#e6dcf7", ink: "#543a80", accent: "#8466b5" },
  { bg: "#d3ece7", ink: "#1f5c55", accent: "#3f8c83" },
  { bg: "#f6dde2", ink: "#7d3145", accent: "#b45a72" },
  { bg: "#d9eaf7", ink: "#28577e", accent: "#4c83ad" },
  { bg: "#f0e2c2", ink: "#66491a", accent: "#a37c36" },
  { bg: "#e3e8c9", ink: "#4b5a20", accent: "#7d8f3f" },
  { bg: "#efd7c4", ink: "#7a4023", accent: "#b36d45" },
  { bg: "#e8d9e8", ink: "#693666", accent: "#9b5f98" },
];

/** 稳定哈希（FNV-1a）：同一个名字在任何端、任何时候都得到同一张封面。 */
export function hashKbName(name: string): number {
  let h = 2166136261;
  for (const ch of (name || "").trim()) {
    h ^= ch.codePointAt(0) ?? 0;
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

/** 长课名压成封面上放得下的 2–4 个字（只用于封面装饰，完整名字始终显示在旁边）。 */
const COVER_SHORT: Record<string, string> = {
  大学英语四级: "四级",
  大学英语六级: "六级",
  概率论与数理统计: "概统",
  计算机组成原理: "计组",
  马克思主义基本原理: "马原",
  毛泽东思想和中国特色社会主义理论体系概论: "毛概",
  思想道德与法治: "思修",
  中国近现代史纲要: "史纲",
  形势与政策: "形策",
  复变函数与积分变换: "复变",
  数学分析: "数分",
  数值分析: "数值",
  离散数学: "离散",
  高等数学: "高数",
  线性代数: "线代",
  大学物理: "物理",
  大学化学: "化学",
  大学语文: "语文",
  微观经济学: "微观",
  宏观经济学: "宏观",
  管理学原理: "管理学",
  会计学原理: "会计",
  操作系统: "操作",
  计算机网络: "网络",
  数据库系统: "数据库",
  软件工程: "软工",
  编译原理: "编译",
  人工智能导论: "AI",
  机器学习: "ML",
  信息安全基础: "信安",
  电路分析基础: "电路",
  模拟电子技术: "模电",
  数字电子技术: "数电",
  信号与系统: "信号",
  通信原理: "通信",
  自动控制原理: "自控",
  系统工程: "系统",
  "C 语言程序设计": "C语",
  "Python 程序设计": "Py",
  "Java 程序设计": "Java",
  "面向对象程序设计": "面向",
  算法设计与分析: "算法",
  常微分方程: "常微",
  计算机图形学: "图形",
  英汉翻译: "翻译",
  学术英语写作: "学术",
  考研英语: "考研",
  系统解剖学: "解剖",
  生理学: "生理",
  病理学: "病理",
  药理学: "药理",
  医学免疫学: "免疫",
  生物化学: "生化",
  有机化学: "有机",
  物理化学: "物化",
  教育学原理: "教育学",
  社会学概论: "社会学",
  法学导论: "法学",
  心理学导论: "心理学",
  逻辑学: "逻辑",
  // 官方课程在封面/卡片上的两字简称（避免同名截断，2026-12-24）
  大学生心理健康: "健康",
  英语读写: "英语",
  马克思原理: "马原",
  心理学: "心理",
};

export function kbCoverLabel(name: string): string {
  const raw = (name || "").trim();
  if (!raw) return "资料";
  if (COVER_SHORT[raw]) return COVER_SHORT[raw];
  const cleaned = raw.replace(/[\s·:：\-—_()（）【】[\]]/g, "");
  if (COVER_SHORT[cleaned]) return COVER_SHORT[cleaned];
  const stripped = cleaned.replace(/^(大学|高等|考研|新编|实用|现代|基础)/, "") || cleaned;
  const chars = Array.from(stripped);
  return chars.length <= 4 ? stripped : chars.slice(0, 4).join("");
}

/** 封面上最多两行、每行两个字。 */
export function kbCoverLines(label: string): string[] {
  const chars = Array.from(label || "资料");
  if (chars.length <= 2) return [label || "资料"];
  return [chars.slice(0, 2).join(""), chars.slice(2, 4).join("")];
}

export function kbCoverFor(name: string, palette?: KbCoverPalette) {
  const h = hashKbName(name);
  const label = kbCoverLabel(name);
  return {
    palette: palette ?? KB_COVER_PALETTES[h % KB_COVER_PALETTES.length],
    art: Math.floor(h / KB_COVER_PALETTES.length) % 6,
    label,
    lines: kbCoverLines(label),
  };
}

export const KB_TEMPLATE_CATEGORIES = ["全部", "数学", "计算机", "外语", "理工", "经管", "人文", "医学"] as const;
export type KbTemplateCategory = (typeof KB_TEMPLATE_CATEGORIES)[number];

export type KbCourseTemplate = { name: string; category: Exclude<KbTemplateCategory, "全部"> };

/**
 * 大学常见课程库模板（68 门）。
 * 只存「课程名 + 分类」：封面/配色由 kbCoverFor(name) 按名字生成，
 * 和手动命名建出来的库是同一套样式，不额外维护图片。
 */
export const KB_COURSE_TEMPLATES: KbCourseTemplate[] = [
  // 数学
  { name: "高等数学", category: "数学" },
  { name: "线性代数", category: "数学" },
  { name: "概率论与数理统计", category: "数学" },
  { name: "离散数学", category: "数学" },
  { name: "数学分析", category: "数学" },
  { name: "复变函数与积分变换", category: "数学" },
  { name: "常微分方程", category: "数学" },
  { name: "数值分析", category: "数学" },
  // 计算机
  { name: "数据结构", category: "计算机" },
  { name: "算法设计与分析", category: "计算机" },
  { name: "计算机组成原理", category: "计算机" },
  { name: "操作系统", category: "计算机" },
  { name: "计算机网络", category: "计算机" },
  { name: "数据库系统", category: "计算机" },
  { name: "编译原理", category: "计算机" },
  { name: "软件工程", category: "计算机" },
  { name: "C 语言程序设计", category: "计算机" },
  { name: "Python 程序设计", category: "计算机" },
  { name: "Java 程序设计", category: "计算机" },
  { name: "面向对象程序设计", category: "计算机" },
  { name: "人工智能导论", category: "计算机" },
  { name: "机器学习", category: "计算机" },
  { name: "计算机图形学", category: "计算机" },
  { name: "信息安全基础", category: "计算机" },
  // 外语
  { name: "大学英语四级", category: "外语" },
  { name: "大学英语六级", category: "外语" },
  { name: "考研英语", category: "外语" },
  { name: "学术英语写作", category: "外语" },
  { name: "英语听力", category: "外语" },
  { name: "英语口语", category: "外语" },
  { name: "英汉翻译", category: "外语" },
  // 理工
  { name: "大学物理", category: "理工" },
  { name: "大学化学", category: "理工" },
  { name: "电路分析基础", category: "理工" },
  { name: "模拟电子技术", category: "理工" },
  { name: "数字电子技术", category: "理工" },
  { name: "信号与系统", category: "理工" },
  { name: "通信原理", category: "理工" },
  { name: "自动控制原理", category: "理工" },
  { name: "工程力学", category: "理工" },
  { name: "材料力学", category: "理工" },
  { name: "理论力学", category: "理工" },
  { name: "有机化学", category: "理工" },
  // 经管
  { name: "微观经济学", category: "经管" },
  { name: "宏观经济学", category: "经管" },
  { name: "管理学原理", category: "经管" },
  { name: "会计学原理", category: "经管" },
  { name: "财务管理", category: "经管" },
  { name: "市场营销学", category: "经管" },
  { name: "统计学", category: "经管" },
  { name: "计量经济学", category: "经管" },
  { name: "金融学", category: "经管" },
  // 人文
  { name: "马克思主义基本原理", category: "人文" },
  { name: "毛泽东思想和中国特色社会主义理论体系概论", category: "人文" },
  { name: "中国近现代史纲要", category: "人文" },
  { name: "思想道德与法治", category: "人文" },
  { name: "大学语文", category: "人文" },
  { name: "逻辑学", category: "人文" },
  { name: "心理学导论", category: "人文" },
  { name: "教育学原理", category: "人文" },
  { name: "社会学概论", category: "人文" },
  { name: "法学导论", category: "人文" },
  // 医学
  { name: "系统解剖学", category: "医学" },
  { name: "生理学", category: "医学" },
  { name: "病理学", category: "医学" },
  { name: "药理学", category: "医学" },
  { name: "医学免疫学", category: "医学" },
  { name: "生物化学", category: "医学" },
];

export function findCourseTemplate(name: string): KbCourseTemplate | null {
  const key = (name || "").trim();
  if (!key) return null;
  return KB_COURSE_TEMPLATES.find((t) => t.name === key) ?? null;
}
