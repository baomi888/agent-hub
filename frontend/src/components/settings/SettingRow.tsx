"use client";

// 设置页的行 / 组容器（2026-12-11 重构）
//
// 背景：原设置页是 16 个「分区标题 + 一张卡」竖着堆，手机整页 5351px，
// 用户要滑四五屏才看到底部的隐私入口。新版把功能收成 5 组 17 行，
// 每行一个控件，组内用 1px 细线分隔 —— 也就是 iOS 设置 / 微信「我-设置」
// 那种结构。功能一个都没删，只是从「每块一张卡」变成「每组一张卡」。
//
// 三条硬规则（改之前先读）：
//   1. **有开关的行不放 chevron**。开关本身已经表示「这一行可操作」，
//      再挂箭头会和开关抢右边那点宽度，副标题被迫折行（踩过）。
//   2. **可点的行必须是 button / a**，不是加了 onClick 的 div ——
//      键盘 Tab 要能到，读屏要报「按钮」。
//   3. **分隔线从文字左边缘起**（left: 57px = 14 padding + 29 图标 + 14 间距），
//      不是通栏。通栏会让整列看起来被切成一块块。
import NavIcon from "@/components/NavIcon";
import Link from "next/link";
import type { ReactNode } from "react";
import BrandIcon, { type Brand } from "./BrandIcon";
import { GLYPHS, type GlyphName } from "./glyphs";

/**
 * iOS 系统色。用官方值而不是自己调：
 * 用户对这个色板有肌肉记忆（蓝=账号、绿=通讯、橙=显示、红=警示），
 * 换一套自调色反而会让人觉得「这个 App 的图标是山寨的」。
 */
export const SYS = {
  blue: "#3478F6",
  green: "#34C759",
  orange: "#FF9500",
  red: "#FF3B30",
  purple: "#AF52DE",
  indigo: "#5856D6",
  teal: "#32ADE6",
  gray: "#8E8E93",
  dark: "#48484A",
} as const;

/* ---------------- 图标底座 ---------------- */

/**
 * 29×29 圆角底座 + 白色实心图形。
 *
 * 立体感来自三层叠加，缺一层就会「平」：
 *   ① 顶部 24% 白 → 52% 透明的竖向渐变（受光面）
 *   ② 纯色底（品牌色 / 系统色）
 *   ③ 底部 7% 黑（背光面）
 * 再加 1px 外投影 + 0.5px 内描边收边。
 */
export function IconBase({
  glyph,
  brand,
  color = SYS.gray,
}: {
  glyph?: GlyphName;
  brand?: Brand;
  color?: string;
}) {
  // 品牌标识自带底色（官方 App 图标就是「品牌色方块 + 白色图形」），
  // 再垫一层我们的渐变会把它糊掉，所以走裸渲染。
  if (brand) {
    return (
      <i className="sic sic--brand">
        <BrandIcon brand={brand} size={29} />
      </i>
    );
  }
  if (glyph === "library") return <NavIcon name="book" size={29} />;
  if (glyph === "msg") return <NavIcon name="feedback" size={29} />;
  if (glyph === "user") return <NavIcon name="profile" size={29} />;
  const g = glyph ? GLYPHS[glyph] : null;
  // 没给图标就**什么都不画**。原来这里照样渲染一个空底座，退出登录那行
  // 左边就挂着一个 29×29 的灰方块 —— 它不指向任何东西，读起来像图没加载出来。
  if (!g) return null;
  return (
    <i className="sic" style={{ ["--sic" as string]: color }}>
      <svg viewBox={g.vb} fill="currentColor" aria-hidden="true">
        {g.d.map((d, i) => (
          <path key={i} d={d} />
        ))}
      </svg>
    </i>
  );
}

/* ---------------- 行 ---------------- */

const Chevron = () => (
  <i className="sic-ch" aria-hidden="true">
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
      <path d="m9 18 6-6-6-6" />
    </svg>
  </i>
);

export interface SettingRowProps {
  /** Phosphor 图标名；和 brand 二选一 */
  glyph?: GlyphName;
  /** 品牌图标（微信 / 支付宝 / QQ 邮箱） */
  brand?: Brand;
  color?: string;
  label: string;
  /** 第二行小字。有它行高会自己长高，不用改 min-height */
  sub?: string;
  /** 右侧只读值。允许 null：接口里 masked_email 这类字段可能是空 */
  value?: string | null;
  /** 值的语气：ok 绿 / warn 金 */
  tone?: "ok" | "warn";
  /** 开关等控件。给了它就不画 chevron */
  control?: ReactNode;
  /** 危险操作：文字转朱砂 */
  danger?: boolean;
  /** 整行可点。有 control 时忽略（button 里不能嵌 button） */
  onClick?: () => void;
  /** 跳转。和 onClick 二选一 */
  href?: string;
  disabled?: boolean;
  id?: string;
}

export function SettingRow({
  glyph,
  brand,
  color,
  label,
  sub,
  value,
  tone,
  control,
  danger,
  onClick,
  href,
  disabled,
  id,
}: SettingRowProps) {
  const showChevron = !control && (!!onClick || !!href);

  const inner = (
    <>
      <IconBase glyph={glyph} brand={brand} color={color} />
      <span className="sic-lb">
        {label}
        {sub && <small>{sub}</small>}
      </span>
      {value && (
        /* 语气类名必须带 is- 前缀：`.warn` 在 kb.css 里是一条全局的警示条样式
           （淡红底 + 红边框），裸用会把「未绑定」这三个字画成一个报警药丸。
           这类全局单类名（.warn / .ok / .info）以后还会有人踩，别省这两个字符。 */
        <span className={"sic-vl" + (tone ? " is-" + tone : "")}>{value}</span>
      )}
      {control}
      {showChevron && <Chevron />}
    </>
  );

  const cls =
    "sic-row" +
    (danger ? " danger" : "") +
    (disabled ? " dis" : "") +
    // 可点的行才给指针和 hover。带控件的行不算 —— 它自己不是按钮
    ((onClick || href) && !control ? " act" : "");

  // 有控件的行不能是 button —— Switch 自己就是 <button>，嵌套是非法的，
  // 浏览器会把内层按钮甩到外面。这种行只做静态容器。
  if (control) {
    return (
      <div className={cls} id={id}>
        {inner}
      </div>
    );
  }
  if (href) {
    return (
      <Link className={cls} href={href} id={id}>
        {inner}
      </Link>
    );
  }
  if (onClick) {
    return (
      <button type="button" className={cls} onClick={onClick} disabled={disabled} id={id}>
        {inner}
      </button>
    );
  }
  return (
    <div className={cls} id={id}>
      {inner}
    </div>
  );
}

/* ---------------- 组 ---------------- */

export function SettingGroup({
  title,
  note,
  children,
  id,
}: {
  title?: string;
  /** 标题右侧的补充说明，例如「00:00 重置」 */
  note?: string;
  children: ReactNode;
  id?: string;
}) {
  return (
    <section className="sgrp" id={id}>
      {title && (
        <p className="sgrp-t">
          {title}
          {note && <em>{note}</em>}
        </p>
      )}
      <div className="sgrp-list">{children}</div>
    </section>
  );
}
