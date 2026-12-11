// 全站断点 · 唯一真相源
//
// 为什么要有这个文件：
//   2026-12-11 之前，外壳（ConsoleLayout / console.css）用 900，而设置页原型用
//   640 / 1024。同一台 iPad 竖屏（834）被外壳判成「手机」、被页面判成「平板」，
//   结果是外壳给底部 Tab、页面给双列 —— 两边代码各自都对，合起来错。
//   断点不是「一个数」，它同时回答三个问题：用什么导航、内容排几列、触控目标多大。
//   这三件事必须由同一处定义。
//
// 三档（只有这三档，不许再出现第四档）：
//   phone   < 640     底部 Tabbar + 抽屉侧栏
//   tablet  640–1023  64px 图标栏（常驻折叠），无 Tabbar
//   desktop ≥ 1024    240px 侧栏（可收起），无 Tabbar
//
// 改这里之前先看两件事：
//   1. CSS 里的媒体查询**不能**引用这些常量（CSS 变量不能用在 @media 条件里），
//      所以 styles/*.css 里的 639 / 1023 / 1024 是手写值，必须与这里同步。
//      搜索 `断点` 能找到所有标注过的位置。
//   2. 手机横屏（844×390）宽度落在 tablet 档。实测过：不构成问题 ——
//      平板档只改导航形态（64px 图标栏、无底部 Tab），不改内容列数，
//      矮而宽的视口拿到的是「窄一点的侧栏」，不会像双列那样被压扁。
//      所以**没有**加 min-height 联合条件（原先设想的例外，实测不必要）。

export const BP = {
  /** phone 档的上界（含），即 max-width:639px */
  phone: 639,
  /** desktop 档的下界（含），即 min-width:1024px */
  desktop: 1024,
} as const;

export const MQ = {
  /** < 640：手机 */
  phone: "(max-width: 639px)",
  /** 640–1023：平板竖屏 / 窄窗口 */
  tablet: "(min-width: 640px) and (max-width: 1023px)",
  /** ≥ 1024：桌面 / iPad 横屏 */
  desktop: "(min-width: 1024px)",
  /** ≥ 640：不是手机（平板 + 桌面共用，用于「不需要区分平板和桌面」的规则） */
  notPhone: "(min-width: 640px)",
} as const;

export type Tier = "phone" | "tablet" | "desktop";

/** 由视口宽度判断档位。SSR 首帧给 desktop（与既有 getServerSnapshot 行为一致，避免闪跳）。 */
export function tierOf(width: number): Tier {
  if (width <= BP.phone) return "phone";
  if (width < BP.desktop) return "tablet";
  return "desktop";
}
