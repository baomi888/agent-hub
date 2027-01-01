// 仅重建本站招新路径，绝不接受任意 next URL。
export function activityPath(id: string, channel?: string | null, report = false) {
  if (!/^[0-9a-f]{32}$/.test(id)) return "/";
  const path = "/activities/" + id;
  if (report) return path + "/channels";
  return channel && /^[A-Za-z0-9_-]{1,64}$/.test(channel) ? path + "?channel=" + channel : path;
}

export function loginDestination(search: string) {
  const query = new URLSearchParams(search);
  return activityPath(query.get("activity") ?? "", query.get("channel"), query.get("view") === "channels");
}

// 邀请码放在 fragment 中，不随页面请求发送给服务器。
export function parseInvite(hash: string) {
  const match = hash.match(/^#([A-Za-z0-9_-]{1,64})\/([A-Za-z0-9_-]{32})$/);
  return match ? { space: match[1], code: match[2] } : null;
}

// 第三方网页授权会回到首页，仅在此标签页短暂保存已过滤的参数。
const key = "recruit.oauth";
export function rememberActivity() {
  const path =
    location.pathname === "/spaces/invite" && parseInvite(location.hash)
      ? "/spaces/invite" + location.hash
      : loginDestination(location.search);
  try {
    sessionStorage.removeItem(key);
    if (path !== "/") sessionStorage.setItem(key, Date.now() + ":" + path);
  } catch {
    /* 隐私模式下仍可正常登录 */
  }
}

export function takeActivity() {
  try {
    const saved = sessionStorage.getItem(key);
    sessionStorage.removeItem(key);
    if (!saved) return null;
    const split = saved.indexOf(":");
    const age = Date.now() - Number(saved.slice(0, split));
    if (!Number.isFinite(age) || age < 0 || age >= 600000) return null;
    const path = saved.slice(split + 1);
    if (path.startsWith("/spaces/invite#") && parseInvite(path.slice("/spaces/invite".length))) return path;
    const match = path.match(/^\/activities\/([0-9a-f]{32})(?:\?channel=([\w-]{1,64})|(\/channels))?$/);
    if (match) return activityPath(match[1], match[2], !!match[3]);
  } catch {
    /* 存储不可用时留在首页 */
  }
  return null;
}

export function scanId(id: string, channel: string, fallback: string) {
  const name = "scan:" + id;
  let event = fallback;
  try {
    // 沿用旧版本已发送的当前渠道编号。
    event = sessionStorage.getItem(name + ":" + channel) || fallback;
  } catch {
    // 浏览器可能禁用会话存储。
  }
  for (const storage of ["localStorage", "sessionStorage"] as const) {
    try {
      event = globalThis[storage].getItem(name) || event;
      globalThis[storage].setItem(name, event);
      break;
    } catch {
      // 持久存储不可用时尝试会话存储。
    }
  }
  return event;
}
