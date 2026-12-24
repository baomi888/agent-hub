import type { CSSProperties } from "react";
import { officialCourseTheme } from "./courseThemes";

/**
 * 官方课程的书皮封面（2026-12-24）。
 *
 * 桌面卡片右侧、手机课程行、详情页头三处共用同一本书皮：底色、简称、类别、纹理
 * 都来自 `officialCourseTheme(name)`，所以外面看到哪本，进去还是哪本。
 *
 * 尺寸走 CSS 变量（--cc-w / --cc-h / --cc-glyph），手机端用媒体查询覆盖成小号，
 * 不需要在这里判断视口。
 */
export default function CourseCover({
  name,
  size = "md",
  className = "",
}: {
  name: string;
  size?: "sm" | "md" | "lg";
  className?: string;
}) {
  const theme = officialCourseTheme(name);
  const style = { "--cc": theme.cover.color } as CSSProperties;
  const chars = Array.from(theme.cover.short);
  // 单字版式只放第一个字：两字横排在窄书皮上会挤到边框
  const glyph = theme.cover.layout === "s" ? chars.slice(0, 1) : chars;
  return (
    <span
      className={`ccov ccov--${theme.cover.layout} ccov--${size}${className ? ` ${className}` : ""}`}
      style={style}
      aria-hidden="true"
    >
      <span className="ccov-frame" />
      <span className="ccov-cat">{theme.cover.category}</span>
      <b className="ccov-glyph">
        {glyph.map((ch, i) => (
          <span key={i}>{ch}</span>
        ))}
      </b>
      <span className="ccov-pat">{theme.cover.pattern}</span>
    </span>
  );
}
