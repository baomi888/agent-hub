// 学习伙伴（对话页输入框右上沿的贴纸）选择：小玉米（默认）| 五百万。
//
// 两个维度互不影响：
//   · 主题 `zs.special` / `zs.series` 管整页画风（含「五百万」萌宠主题）
//   · 伙伴 `zs.buddy` 只管对话页那只贴纸（本文件）
// 所以只切主题不会替用户换伙伴，反之亦然。
//
// 存储：localStorage `zs.buddy` ∈ {"corn","cat"}，默认 corn；按设备生效
// （与现有 zs.* 偏好一致）。`?buddy=corn|cat` 是预览参数：优先于本地值、
// 不落盘，用于验收 / 截图；非法值回退 corn。

export type BuddyPet = "corn" | "cat";

export const BUDDY_KEY = "zs.buddy";
export const BUDDY_EVENT = "baomi:buddy";

export const BUDDY_NAMES: Record<BuddyPet, string> = {
  corn: "小玉米",
  cat: "五百万",
};

export function normalizeBuddy(v: unknown): BuddyPet {
  return v === "cat" ? "cat" : "corn";
}

/** 当前设备选的学习伙伴。读不到 / 值非法 → 小玉米（现役默认）。 */
export function readBuddy(): BuddyPet {
  if (typeof window === "undefined") return "corn";
  try {
    const preview = new URLSearchParams(window.location.search).get("buddy");
    if (preview != null) return normalizeBuddy(preview);
    return normalizeBuddy(window.localStorage.getItem(BUDDY_KEY));
  } catch {
    return "corn";
  }
}

/** 改选伙伴并广播：对话页若正挂着 StudyBuddy，会立刻换图（不用刷新）。 */
export function writeBuddy(next: BuddyPet): void {
  const pet = normalizeBuddy(next);
  try {
    window.localStorage.setItem(BUDDY_KEY, pet);
  } catch {
    /* 写失败也先在本次页面生效（由调用方 setState） */
  }
  try {
    window.dispatchEvent(new CustomEvent(BUDDY_EVENT, { detail: pet }));
  } catch {
    /* 忽略：事件只是加速同步，不承担状态 */
  }
}
