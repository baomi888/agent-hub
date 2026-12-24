import type { CSSProperties } from "react";
import { kbCoverFor, kbCoverLines, type KbCoverPalette } from "@/lib/kbCover";

/**
 * 按库名生成的课本封面（纯 CSS/内联 SVG，不依赖图片文件）。
 * 配色、纹样、封面书名都由库名哈希决定：同名永远同一张，学生自定义命名也有专属封面。
 */
function Art({ variant }: { variant: number }) {
  switch (variant) {
    case 0:
      return (
        <>
          <circle cx="14" cy="14" r="4" />
          <circle cx="33" cy="11" r="3" />
          <circle cx="27" cy="27" r="3.2" />
          <circle cx="13" cy="33" r="2.6" />
          <path d="M17.6 15.6 30 13M17 17.5l7.6 7M30.5 13.5l-2.6 10.8M24.6 29.2l-9 3.2" />
        </>
      );
    case 1:
      return (
        <>
          <path d="M24 9 40 16 24 23 8 16Z" />
          <path d="M8 23.5 24 30.5 40 23.5" />
          <path d="M8 31 24 38 40 31" />
        </>
      );
    case 2:
      return (
        <>
          <path d="M7 17c4-4 8-4 12 0s8 4 12 0 7-4 10-1" />
          <path d="M7 25c4-4 8-4 12 0s8 4 12 0 7-4 10-1" />
          <path d="M7 33c4-4 8-4 12 0s8 4 12 0 7-4 10-1" />
        </>
      );
    case 3:
      return (
        <>
          {[11, 20.5, 30, 39.5].map((x) =>
            [11, 20.5, 30, 39.5].map((y) => (
              <circle key={`${x}-${y}`} cx={x} cy={y} r={x === 20.5 || x === 30 ? 1.5 : 1.1} fill="currentColor" stroke="none" />
            )),
          )}
        </>
      );
    case 4:
      return (
        <>
          <path d="M24 8 40 36H8Z" />
          <circle cx="24" cy="25" r="7" />
          <path d="M12 12 36 38" />
        </>
      );
    default:
      return (
        <>
          <path d="M8 13h13c2 0 3 1 3 3v20c0-2-1-3-3-3H8Z" />
          <path d="M40 13H27c-2 0-3 1-3 3v20c0-2 1-3 3-3h13Z" />
          <path d="M13 20h6M13 26h6M29 20h6M29 26h6" />
        </>
      );
  }
}

/**
 * `palette` / `label` / `art` 可覆盖按名字哈希出的封面要素：
 * 官方课程要和卡片主题同一套配色、同一个两字简称与纹样（手机行首、卡片右侧、详情页头共用）。
 */
export default function KbCover({
  name,
  className = "",
  title,
  palette: paletteOverride,
  label: labelOverride,
  art: artOverride,
}: {
  name: string;
  className?: string;
  title?: string;
  palette?: KbCoverPalette;
  label?: string;
  art?: number;
}) {
  const generated = kbCoverFor(name, paletteOverride);
  const palette = generated.palette;
  const art = artOverride ?? generated.art;
  const label = labelOverride ?? generated.label;
  const lines = labelOverride ? kbCoverLines(labelOverride) : generated.lines;
  const style = {
    "--kbc-bg": palette.bg,
    "--kbc-ink": palette.ink,
    "--kbc-accent": palette.accent,
  } as CSSProperties;
  return (
    <span
      className={`kbcov kbcov-art-${art}${className ? ` ${className}` : ""}`}
      style={style}
      title={title ?? name}
      aria-hidden="true"
    >
      <svg className="kbcov-pattern" viewBox="0 0 48 48" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
        <Art variant={art} />
      </svg>
      <span className="kbcov-label">
        {lines.map((line, i) => (
          <b key={i}>{line}</b>
        ))}
      </span>
      <span className="kbcov-sr">{label}</span>
    </span>
  );
}
