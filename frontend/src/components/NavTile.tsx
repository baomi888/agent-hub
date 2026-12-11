"use client";

/**
 * 导航图标：iOS App 图标质感的彩色底座 + Phosphor Fill 实心白色图形（2026-12-11 定稿）。
 *
 * 视觉语言：
 *   · 底座 = 超椭圆圆角 + 三色对角渐变(light→base→dark) + 顶部玻璃高光
 *           + 底部背光 + 边缘光 + 外投影，像一块有厚度的果冻
 *   · 图形 = Phosphor Fill 实心图（用户从三套图标库对照中选定，最接近 SF Symbols）
 *
 * 图形 body 自带 fill="currentColor"，白色由 .navtile 的 color:#fff 提供。
 * viewBox=256 与 Phosphor 网格一致（硬约束：body 坐标不能拿 24 网格的 svg 裁）。
 *
 * 与设置页 SettingRow 分开：设置页固定 29px；导航底座按槽位分档
 * （侧栏 26 / 底栏 24 / 面板 24）。
 * ★ 底座尺寸只由 CSS 的 --nt-size 决定（硬约束 34），组件不写死 px。
 */
import { NAV_GLYPHS, NAV_TONE, NAV_GRAD } from "./navGlyphs";

type Props = {
  name: string;
  className?: string;
};

export default function NavTile({ name, className = "" }: Props) {
  const body = NAV_GLYPHS[name] ?? NAV_GLYPHS.more;
  const grad = NAV_GRAD[name] ?? NAV_GRAD.more;
  const tone = NAV_TONE[name] ?? NAV_TONE.more;
  return (
    <i
      className={"navtile " + className}
      style={{
        ["--nt-l" as string]: grad.light,
        ["--nt" as string]: grad.base,
        ["--nt-d" as string]: grad.dark,
        ["--nt-ink" as string]: tone,
      }}
      aria-hidden="true"
    >
      <svg
        viewBox="0 0 256 256"
        fill="currentColor"
        dangerouslySetInnerHTML={{ __html: body }}
      />
    </i>
  );
}
