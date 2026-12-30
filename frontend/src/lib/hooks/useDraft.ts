"use client";

import { useEffect, useRef } from "react";

// 输入框草稿：切页、刷新、换会话都不再丢字。
//
// 为什么需要：ChatArea 的输入框一直是 `useState("")`（ChatArea.tsx:227）——
// 只要组件被卸载，没发出去的字就当场蒸发（打开论坛、模板广场、校园工具集
// 都会让对话区卸载）。用户在论坛里逛两分钟回来，写了一半的问题已经没了（内测反馈②）。
//
// 存法：localStorage，key = `baomi.draft:{sid}`，value = JSON {t, v}。
//   · t 是写入时间戳，只用来在超过 20 份时淘汰最旧的那份（会话多的用户不然会攒出几十 MB）；
//   · v 截断到 8000 字：输入框本身也不指望粘贴几万字，而 localStorage 单域名有 5MB 硬顶。
//   · 空串不存 —— 存一个空草稿没有意义，还会让「有没有草稿」这个判断变复杂。

const PREFIX = "baomi.draft:";
const MAX_LEN = 8000;
const MAX_KEYS = 20;
const DEBOUNCE_MS = 300;
// 还没建会话时（侧栏「新对话」、首屏）sessionId 是 null，但那段字同样会丢：
// 用户在空白输入框里写了三行、点一下论坛、回来就没了 —— 正是反馈②的场景。
// 所以给「未落库的新对话」留一个固定槽位，建成会话后自然接续到那个 id 上。
const NEW_SLOT = "_new";

type Stored = { t: number; v: string };

function keyOf(sid: string | null): string | null {
  if (typeof window === "undefined") return null;
  return PREFIX + (sid || NEW_SLOT);
}

/** 读草稿；没有 / 读坏了 / 环境不支持都返回空串，绝不抛。 */
export function readDraft(sid: string | null): string {
  const key = keyOf(sid);
  if (!key) return "";
  try {
    const raw = window.localStorage.getItem(key);
    if (!raw) return "";
    const parsed = JSON.parse(raw) as Stored;
    return typeof parsed?.v === "string" ? parsed.v : "";
  } catch {
    return "";
  }
}

/** 写草稿；空内容等价于删除。 */
export function writeDraft(sid: string | null, text: string): void {
  const key = keyOf(sid);
  if (!key) return;
  try {
    if (!text) {
      window.localStorage.removeItem(key);
      window.dispatchEvent(new Event("zs-draft"));
      return;
    }
    const payload: Stored = { t: Date.now(), v: text.slice(0, MAX_LEN) };
    window.localStorage.setItem(key, JSON.stringify(payload));
    window.dispatchEvent(new Event("zs-draft"));
  } catch {
    // 配额满 / 隐私模式禁用存储：草稿是锦上添花，不能因此把发送流程拖崩
    return;
  }
  pruneDrafts();
}

export function clearDraft(sid: string | null): void {
  const key = keyOf(sid);
  if (!key) return;
  try {
    window.localStorage.removeItem(key);
    window.dispatchEvent(new Event("zs-draft"));
  } catch {
    /* 同上，忽略 */
  }
}

/**
 * 清掉这台浏览器上的**全部**草稿，退出登录时调用。
 *
 * 草稿是明文存在 localStorage 的，而 localStorage 是「按浏览器」不是「按账号」：
 * A 退出、B 在同一台机器登录，B 打开新对话就会看到 A 写了一半的问题。
 * `_new` 槽位更严重 —— 它不属于任何会话 id，换账号也不会自然失效。
 *
 * 和 authStore.logout 里的 resetCampusLocal() 同一条理由：换账号不能把上一个人的
 * 东西留给下一个人。
 */
export function clearAllDrafts(): void {
  if (typeof window === "undefined") return;
  try {
    const keys: string[] = [];
    for (let i = 0; i < window.localStorage.length; i += 1) {
      const k = window.localStorage.key(i);
      if (k && k.startsWith(PREFIX)) keys.push(k);
    }
    keys.forEach((k) => window.localStorage.removeItem(k));
  } catch {
    /* 存储被禁用时本来也没有草稿可清 */
  }
}

/** 只保留最近 MAX_KEYS 份草稿；解析失败的条目顺手清掉。 */
function pruneDrafts(): void {
  try {
    const entries: { k: string; t: number }[] = [];
    for (let i = 0; i < window.localStorage.length; i += 1) {
      const k = window.localStorage.key(i);
      if (!k || !k.startsWith(PREFIX)) continue;
      let t = 0;
      try {
        t = (JSON.parse(window.localStorage.getItem(k) || "{}") as Stored).t || 0;
      } catch {
        t = 0;
      }
      entries.push({ k, t });
    }
    if (entries.length <= MAX_KEYS) return;
    entries
      .sort((a, b) => a.t - b.t)
      .slice(0, entries.length - MAX_KEYS)
      .forEach(({ k }) => window.localStorage.removeItem(k));
  } catch {
    /* 淘汰失败不影响主流程 */
  }
}

/**
 * 把输入框接到草稿上。
 *
 * @param sid   当前会话 id（还没加载出来时传 null，此时什么也不做）
 * @param value 当前的输入值
 * @param apply 回填函数（一般是 setInput）
 *
 * 三个时机各管一段，缺一个就会漏：
 *   1. 换会话 → 先把上一份落盘，再读新的回填；
 *   2. 输入变化 → 300ms 防抖落盘（每个按键都写 localStorage 在手机上会卡输入）；
 *   3. 组件卸载（整页跳转）→ 把最后一帧同步写下去，跳转前来不及防抖也不丢。
 */
export function useDraft(
  sid: string | null,
  value: string,
  apply: (v: string) => void
): void {
  // 卸载时那一帧的 effect 读不到最新的 state（闭包是旧的），所以留一份 ref。
  // 同步动作放在 effect 里而不是渲染期：渲染期写 ref 在并发渲染下会写脏，
  // 而且 react-hooks/refs 直接判错。这个 effect 注册在「卸载落盘」之前，
  // 卸载时它的 cleanup 先于下面那个跑，读到的就是最后一帧的值。
  const valueRef = useRef(value);
  useEffect(() => {
    valueRef.current = value;
  }, [value]);
  const loadedSidRef = useRef<string | null>(null);

  useEffect(() => {
    if (!sid || loadedSidRef.current === sid) return;
    const prev = loadedSidRef.current;
    if (prev) writeDraft(prev, valueRef.current);
    loadedSidRef.current = sid;
    const saved = readDraft(sid);
    if (saved) apply(saved);
    // 之前确实在别的会话里 → 换过来要清空，否则上一段问题会跟着跑到新会话里。
    // 首次落进会话（prev 为 null）且没有草稿时不动输入框：那时用户可能已经在打字了。
    else if (prev) apply("");
  }, [sid, apply]);

  useEffect(() => {
    if (!sid || loadedSidRef.current !== sid) return;
    const t = window.setTimeout(() => writeDraft(sid, value), DEBOUNCE_MS);
    return () => window.clearTimeout(t);
  }, [sid, value]);

  useEffect(
    () => () => {
      const last = loadedSidRef.current;
      if (last) writeDraft(last, valueRef.current);
    },
    []
  );
}
