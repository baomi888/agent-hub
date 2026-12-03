/** 导图配色与版式（2026-12-03）
 *
 * 用户反馈原方案"层级分不清"：只有三档色阶（金根/米支/白叶），
 * 分支一多就糊成一片。这里改成**按一级分支着色**：
 *
 *   · 每条一级分支分配一套低饱和色（赭/青/黛/褐/紫/松），
 *     它的所有后代继承同色 —— 用户扫一眼就知道哪些节点属于同一块。
 *   · 底色仍走浅色纸感（米白 #F7F2E7），不破坏既定设计基调。
 *   · 节点左侧加一道 3px 色条，即使文字看不清也能按颜色分组。
 *
 * 版式：横版（左右展开）/ 竖版（上下展开）/ 方版（按形状自动）。
 * 用户选了 C2 —— 出图前会问一句要什么比例，这里只管"按选定的版式画"。
 */

export type Orientation = "h" | "v" | "auto";

/** 每条一级分支一色：色条 / 节点底 / 文字，全部低饱和，能在浅底上共存 */
export interface BranchColor {
  bar: string; // 左侧色条（饱和度最高，用来分组）
  fill: string; // 节点底
  ink: string; // 文字
  line: string; // 连线
}

export const BRANCH_COLORS: BranchColor[] = [
  { bar: "#C8892A", fill: "#FBF3E3", ink: "#6B4410", line: "#DCC49A" }, // 赭（玉米金，主色）
  { bar: "#3E7C8C", fill: "#E9F2F4", ink: "#255964", line: "#B7D2D8" }, // 青
  { bar: "#7A6BA8", fill: "#EFECF6", ink: "#4A3E6E", line: "#CFC7E4" }, // 黛
  { bar: "#8C6A4A", fill: "#F3EDE5", ink: "#5C422C", line: "#D8C8B6" }, // 褐
  { bar: "#5B8A5B", fill: "#EAF3EA", ink: "#335C34", line: "#BED8BE" }, // 松
  { bar: "#B06A6A", fill: "#F7ECEC", ink: "#6E3C3C", line: "#E2C4C4" }, // 赭红
];

export const ROOT_COLOR: BranchColor = {
  bar: "#C8892A",
  fill: "#C8892A",
  ink: "#FFFDF7",
  line: "#D6C7AE",
};

export const MAP_BG = "#F7F2E7";
export const MAP_LINE = "#D6C7AE";

export function colorOf(branchIndex: number): BranchColor {
  if (branchIndex < 0) return ROOT_COLOR;
  return BRANCH_COLORS[branchIndex % BRANCH_COLORS.length];
}

/**
 * 版式判定。
 * 用户显式选了横/竖就照办；选 auto 时按一级分支数判断：
 * 分支 ≥4 横向铺开太宽，改走竖版更稳。
 */
export function resolveOrientation(branches: number, choose: Orientation): "h" | "v" {
  if (choose === "h" || choose === "v") return choose;
  return branches >= 4 ? "v" : "h";
}

/** C2：出图前询问比例时给出的选项（前端提问气泡与后端提问共用同一份文案） */
export interface AspectOption {
  key: string;
  label: string; // 给用户看的
  desc: string;
  orientation: Orientation;
}

export const ASPECT_OPTIONS: AspectOption[] = [
  { key: "16:9", label: "横屏 16:9", desc: "适合投屏、电脑看", orientation: "h" },
  { key: "4:3", label: "横屏 4:3", desc: "适合打印、截图分享", orientation: "h" },
  { key: "9:16", label: "竖屏 9:16", desc: "适合手机全屏看", orientation: "v" },
];

/** 这句话是不是在回答"要什么比例" */
export function parseAspectChoice(text: string): AspectOption | null {
  const t = (text || "").replace(/\s+/g, "");
  if (!t) return null;
  if (/16[:：]9|横屏|横版|横图|宽的/.test(t)) return ASPECT_OPTIONS[0];
  if (/4[:：]3|方图|正方/.test(t)) return ASPECT_OPTIONS[1];
  if (/9[:：]16|竖屏|竖版|竖图|手机全屏/.test(t)) return ASPECT_OPTIONS[2];
  return null;
}