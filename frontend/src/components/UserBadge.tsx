"use client";

// 身份牌徽章。<UserBadge code="gold" /> → 名字旁边一枚金穗小牌。
//
// 为什么要有它：论坛的身份牌现在在**两处各写各的**，而且写法还不一样 ——
//   列表页 app/forum/page.tsx:581   <span className="tb-tag gold">管理员</span>  （名字后面）
//   详情页 app/forum/[postId]/page.tsx:348  <span className="kb-role">管理员</span>  （名字前面）
// 两套类名、两种位置，所以同一个管理员在列表和帖子里看起来不是一个人。
// 组件化是唯一根治办法。
//
// 设计约束（与 s1.css 的卡面配色对齐，但不搬整张卡）：
//   金穗 / 银穗 / 青穗 / 知穗 / 管理员 → 五种牌，各自一个小徽章
//   徽章只做「颜色 + 名称」，不画纹章 —— 帖子列表里塞一张卡会撑爆行高。
//
// ★ 本文件是**新增**，没有改任何现有页面。
//   要生效需要在两处替换，那一步等主人放行。

const BADGE_META: Record<string, { label: string; cls: string; title: string }> = {
  gold: { label: "金穗", cls: "ub-gold", title: "芒种计划第 1 名" },
  silver: { label: "银穗", cls: "ub-silver", title: "芒种计划第 2 名" },
  green: { label: "青穗", cls: "ub-green", title: "芒种计划第 3 名" },
  zhi: { label: "知穗", cls: "ub-zhi", title: "参加 S1 即得" },
  admin: { label: "管理员", cls: "ub-admin", title: "知穗 · 站务" },
  orange: { label: "橙子", cls: "ub-orange", title: "专属定制" },
};

/** 身份牌的展示名与配色，页面外也复用（比如「我的」页） */
export function badgeMeta(code?: string | null) {
  if (!code) return null;
  return BADGE_META[code] || null;
}

/** 牌位优先级：管理员优先展示，其次奖项，最后知穗 */
/* orange 是专属定制牌，给它的主人最高优先级 —— 主人要的是「戴上就看见橙子」 */
const PRIORITY = ["orange", "admin", "gold", "silver", "green", "zhi"];

/**
 * 从一堆牌里挑一枚最该展示的。
 *
 * 一个人可能同时有管理员和金穗。名字旁边只放得下一枚，
 * 按站方 > 奖项 > 参与的次序挑，比"数组第一个"更符合直觉。
 */
export function pickBadge(codes?: (string | null | undefined)[] | null): string | null {
  if (!codes || !codes.length) return null;
  const set = new Set(codes.filter(Boolean) as string[]);
  for (const p of PRIORITY) {
    if (set.has(p)) return p;
  }
  return null;
}

interface Props {
  /** 身份牌 code：gold | silver | green | zhi | admin */
  code?: string | null;
  /** 紧凑模式：列表页用，字号更小 */
  compact?: boolean;
}

export default function UserBadge({ code, compact = false }: Props) {
  const meta = badgeMeta(code);
  if (!meta) return null;

  return (
    <span
      className={`ub ${meta.cls}${compact ? " ub-sm" : ""}`}
      title={meta.title}
    >
      {meta.label}
    </span>
  );
}