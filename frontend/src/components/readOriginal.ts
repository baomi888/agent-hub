export async function readOriginal(url: string, signal: AbortSignal) {
  const res = await fetch(url, { credentials: "include", signal });
  if (res.status === 401) window.dispatchEvent(new Event("baomi:unauthorized"));
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    throw new Error(body?.detail || "读取失败，请重试或下载原件");
  }
  return res;
}
