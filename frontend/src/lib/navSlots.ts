/**
 * 底部导航偏好的读写（2026-12-21）。
 *
 * 登录后走 /api/nav-prefs 账号级同步（换设备还在）；未登录或接口不可用时
 * 退回 localStorage，登录后以服务端为准 —— 不能让一个过期的本机值盖掉账号设置。
 *
 * 单独成文件是为了让 ConsoleTabBar 只管交互：这里集中处理"脏数据别炸页面"
 * 和"网络失败不影响本次切换"。
 */
import { DEFAULT_NAV_SLOTS, type NavSlots } from "./nav";

const KEY = "baomi.navSlots";

function clean(raw: unknown): NavSlots {
  if (!raw || typeof raw !== "object") return { ...DEFAULT_NAV_SLOTS };
  const obj = raw as Record<string, unknown>;
  const norm = (v: unknown): string | null => {
    if (typeof v !== "string") return null;
    const s = v.trim();
    return s.startsWith("/") && s.length <= 128 ? s : null;
  };
  return { slot2: norm(obj.slot2), slot3: norm(obj.slot3) };
}

export function readLocalSlots(): NavSlots {
  try {
    const text = localStorage.getItem(KEY);
    return text ? clean(JSON.parse(text)) : { ...DEFAULT_NAV_SLOTS };
  } catch {
    return { ...DEFAULT_NAV_SLOTS };
  }
}

export function writeLocalSlots(slots: NavSlots): void {
  try {
    localStorage.setItem(KEY, JSON.stringify(clean(slots)));
  } catch {
    /* 隐私模式写不进去：本次仍然生效，只是下次不记住 */
  }
}

/** 返回 null 表示"这次拿不到服务端偏好"（未登录 401 / 网络失败）。 */
export async function fetchNavSlots(): Promise<NavSlots | null> {
  try {
    const r = await fetch("/api/nav-prefs", { credentials: "same-origin" });
    if (!r.ok) return null;
    return clean(await r.json());
  } catch {
    return null;
  }
}

/** true = 已同步到账号；false = 只存在本机（下次登录会以后端为准）。 */
export async function saveNavSlots(slots: NavSlots): Promise<boolean> {
  writeLocalSlots(slots);
  try {
    const r = await fetch("/api/nav-prefs", {
      method: "PUT",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(clean(slots)),
    });
    return r.ok;
  } catch {
    return false;
  }
}
