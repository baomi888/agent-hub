"use client";

// S1 身份牌 · 真卡面组件。
//
// ★ DOM 结构逐行照搬设计稿 cards-page.html（第 900-914 行），类名一个没改。
//   样式直接用 s1.css（已搬进 styles/s1-cards.css）。**没有重画任何东西** ——
//   上一版我用圆点色块代替卡面，主人一眼就看出「和设计稿一点都不一样」。
//
// 卡面四层（s1.css 的设计说明）：
//   1) 底色渐变 5 档   2) 机刻纹 guilloche
//   3) 细颗粒 grain     4) 单光源：柔光 + 斜扫 + 暗角
// 中间盾章 = 锥形渐变金属环 + 下沉内芯 + 烫金纹章。

import type { CSSProperties } from "react";

/** 六档身份牌。code 与后端 user_badge.code 一致；tier 是 s1.css 的配色类。
 *
 *  ★ orange「橙子」是**定制牌**，全球只有一位用户拥有。
 *    它只出现在该用户自己的「我的」里 —— 后端 /api/me/assets 只返回
 *    「当前登录者自己的牌」，所以别的账号天然看不到。 */
export const BADGE_CARDS = [
  { code: "gold", name: "金穗", cond: "芒种计划第 1 名", no: "No.1", tier: "s1card--gold" },
  { code: "silver", name: "银穗", cond: "芒种计划第 2 名", no: "No.2", tier: "s1card--silver" },
  { code: "green", name: "青穗", cond: "芒种计划第 3 名", no: "No.3", tier: "s1card--jade" },
  { code: "zhi", name: "知穗", cond: "参加 S1 即得", no: "No.S1", tier: "s1card--ink" },
  { code: "admin", name: "管理员", cond: "知穗 · 站务", no: "No.0", tier: "s1card--admin" },
  { code: "orange", name: "橙子", cond: "专属定制", no: "No.★", tier: "s1card--orange" },
] as const;

export function badgeCard(code?: string | null) {
  return BADGE_CARDS.find((b) => b.code === code) || null;
}

/** 麦穗纹章（lucide/wheat 官方 path），与设计稿一致 */
const WHEAT_PATH = (
  <>
    <path d="M2 22 16 8" />
    <path d="M3.47 12.53 5 11l1.53 1.53a3.5 3.5 0 0 1 0 4.94L5 19l-1.53-1.53a3.5 3.5 0 0 1 0-4.94m4-4L9 7l1.53 1.53a3.5 3.5 0 0 1 0 4.94L9 15l-1.53-1.53a3.5 3.5 0 0 1 0-4.94m4-4L13 3l1.53 1.53a3.5 3.5 0 0 1 0 4.94L13 11l-1.53-1.53a3.5 3.5 0 0 1 0-4.94M20 2h2v2a4 4 0 0 1-4 4h-2V6a4 4 0 0 1 4-4" />
    <path d="M11.47 17.47 13 19l-1.53 1.53a3.5 3.5 0 0 1-4.94 0L5 19l1.53-1.53a3.5 3.5 0 0 1 4.94 0m4-4L17 15l-1.53 1.53a3.5 3.5 0 0 1-4.94 0L9 15l1.53-1.53a3.5 3.5 0 0 1 4.94 0m4-4L21 11l-1.53 1.53a3.5 3.5 0 0 1-4.94 0L13 11l1.53-1.53a3.5 3.5 0 0 1 4.94 0" />
  </>
);

/** 橙子纹章（定制牌「橙子」专用）。
 *  做法：一颗带蒂叶的橙子轮廓 + 瓣线，线框风格和其它麦穗一致，
 *  不填充，靠 currentColor 取主题色，所以配色全交给 CSS。 */
const ORANGE_PATH = (
  <>
    {/* 果身 */}
    <circle cx="12" cy="13.5" r="7.2" />
    {/* 蒂 */}
    <path d="M12 6.3c.3-1.5 1-2.4 2.2-2.9" />
    {/* 叶 */}
    <path d="M14.2 3.4c1.9-.6 3.4.1 4.1 1.5-1.7.9-3.3.6-4.1-1.5Z" />
    {/* 果瓣：三条经线 */}
    <path d="M12 6.4v14.2M7.1 9.6c2.4 1.6 2.4 6.2 0 7.8M16.9 9.6c-2.4 1.6-2.4 6.2 0 7.8" opacity=".55" />
  </>
);
const MARK = (
  <svg className="c-mark" viewBox="0 0 200 200" fill="none" stroke="currentColor">
    <circle cx="100" cy="100" r="96" strokeWidth=".7" />
    <circle cx="100" cy="100" r="88" strokeWidth=".35" />
    <circle cx="100" cy="100" r="76" strokeWidth="3" strokeDasharray="1.5 10" />
    <circle cx="100" cy="100" r="62" strokeWidth=".5" />
    <circle cx="100" cy="100" r="44" strokeWidth=".35" />
  </svg>
);

interface Props {
  code: string;
  /** 还没拿到这张牌：灰化 + 盖「未获得」 */
  locked?: boolean;
  /** 小号，对应 s1.css 的 .card--sm */
  small?: boolean;
  onClick?: () => void;
  width?: number;
  className?: string;
  /** 正在播放翻牌动画 */
  flipping?: boolean;
  /** 当前佩戴的就是这块 */
  worn?: boolean;
}

/**
 * 一张身份牌。
 *
 * 用 button：整张牌就是可点目标，键盘也能操作。
 * 未获得时 disabled —— 点了没意义，但牌还是要摆出来，
 * 让用户知道「还有这几张可以拿」。
 */
export default function BadgeCard({
  code, locked = false, small = false, onClick, width, className = "",
  flipping = false, worn = false,
}: Props) {
  const meta = badgeCard(code);
  if (!meta) return null;

  const style: CSSProperties = width
    ? ({ "--cw": `${width}px` } as CSSProperties)
    : {};

  return (
    <button
      type="button"
      onClick={onClick}
      disabled={locked}
      className={[
        "s1card",
        meta.tier,
        small ? "s1card--sm" : "",
        locked ? "s1card--locked" : "",
        "s1-card-btn",
        flipping ? "is-flipping" : "",
        worn ? "is-worn" : "",
        className,
      ].filter(Boolean).join(" ")}
      style={style}
      aria-label={`${meta.name}${locked ? "（未获得）" : worn ? "（佩戴中，点击取下）" : ""}`}
      aria-pressed={worn}
    >
      <div className="safeline" />
      <div className="c-top">
        <span className="c-chip">S1</span>
        <span className="pips"><i /><i /><i /><i /></span>
      </div>
      {MARK}
      <div className="c-mid">
        <div className="s1seal">
          <div className="s1seal__halo" />
          <div className="s1seal__ring" />
          <div className="s1seal__core">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor"
                 strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round">
              {meta.code === "orange" ? ORANGE_PATH : WHEAT_PATH}
            </svg>
          </div>
        </div>
        <div className="c-title">
          <div className="c-kicker">知穗 · S1</div>
          <div className="c-name">{meta.name}</div>
          <div className="c-cond">{meta.cond}</div>
        </div>
      </div>
      <div className="c-foot">
        <span>{meta.no}</span>
        <span>永久身份牌</span>
      </div>
      {locked && <span className="s1-lock-tag">未获得</span>}
    </button>
  );
}