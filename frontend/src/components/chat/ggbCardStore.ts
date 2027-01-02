"use client";

/**
 * 主聊天气泡画图卡片的"唯一活画布"注册表（LRU 式管理）。
 *
 * 背景：GeoGebra 画布是 WebGL 实例，同一页面同时活着的画布数量有浏览器硬上限
 * （一般 ~16 个），而且每开一个都是实打实的内存。聊天里画几轮图如果每条气泡都
 * 挂一个活画布，旧画布很快会被挤成 context lost 黑屏。
 *
 * 规则（用户定的）：
 *   · 全局只有一个卡片处于"交互演示"状态（活跃卡片）；
 *   · 最新完成的卡片自动成为活跃卡片；
 *   · 旧卡片自动退回"静态预览"（PNG），点「交互演示」可以复活（抢走活跃位）。
 *
 * 实现就是一把最朴素的模块级单键 + 订阅：不需要 zustand，
 * useSyncExternalStore 挂上去就行。谁活跃是**全局事实**，不归任何一条消息管。
 */

let activeKey: string | null = null;
const subs = new Set<() => void>();

export function subscribeActiveGgbCard(fn: () => void): () => void {
  subs.add(fn);
  return () => {
    subs.delete(fn);
  };
}

export function getActiveGgbCard(): string | null {
  return activeKey;
}

/** 把活跃位交给 key（传 null = 全部退回静态）。旧活跃卡会通过订阅自动降级。 */
export function setActiveGgbCard(key: string | null): void {
  if (activeKey === key) return;
  activeKey = key;
  subs.forEach((fn) => fn());
}

/** StrictMode 双挂载防抖：同一张卡片只自动启动一次（手动点击不受限）。 */
const autoStarted = new Set<string>();

export function tryMarkAutoStarted(key: string): boolean {
  if (autoStarted.has(key)) return false;
  autoStarted.add(key);
  return true;
}
