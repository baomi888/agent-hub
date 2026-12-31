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

// 第三方网页授权会回到首页，仅在此标签页短暂保存已过滤的参数。
const key = "recruit.oauth";
export function rememberActivity() {
  const path = loginDestination(location.search);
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
    const match = saved?.match(
      /^(\d+):\/activities\/([0-9a-f]{32})(?:\?channel=([\w-]{1,64})|(\/channels))?$/,
    );
    if (!match) return null;
    const age = Date.now() - Number(match[1]);
    if (age >= 0 && age < 600000) return activityPath(match[2], match[3], !!match[4]);
  } catch {
    /* 存储不可用时留在首页 */
  }
  return null;
}

export function scanId(id: string, channel: string, fallback: string) {
  const name = "scan:" + id + ":" + channel;
  try {
    const event = sessionStorage.getItem(name) || fallback;
    sessionStorage.setItem(name, event);
    return event;
  } catch {
    return fallback;
  }
}
