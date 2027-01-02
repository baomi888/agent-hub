// 后端错误体的统一降级：把 `detail` 归一成一句人能读的话。
//
// 为什么单独一个模块：api.ts（普通请求）与 sse.ts（流式请求）都要用同一套规则。
// 两份各写一份必然漂移，所以抽出来共用。

/**
 * 把后端错误体里的 `detail` 归一成一句人能读的话。
 *
 * 为什么必须做：FastAPI 的 **422 校验失败**返回的 `detail` 是一个**数组**
 * （`[{loc:["body","deliver_sid"], msg:"Field required", ...}]`），而 429/业务
 * 错误返回的 `detail` 是字符串。若直接把 `body.detail` 丢给 `new Error()`,
 * JS 会把数组/对象转成字符串 "[object Object]" —— 用户看到的报错就是这个，
 * 既看不出错在哪个字段，也看不出是校验失败。契约漂移、少传字段、越界……
 * 只要撞上 422，界面上就是一坨 "[object Object]"。
 *
 * 所以这里统一：字符串原样用；数组按 `字段: 原因` 拼装；其余对象退化成 JSON；
 * 都没有则用 fallback（通常是 `HTTP <status>`）。
 */
export function detailToMessage(detail: unknown, fallback: string): string {
  if (typeof detail === "string") {
    const kbErrors: Record<string, string> = {
      kb_unlock_required: "请到知识库详情页用积分解锁使用",
      kb_download_required: "请先解锁该知识库的下载权限",
      kb_download_forbidden: "库主未开放原件下载",
      kb_originals_missing: "此知识库没有可下载的原件",
      kb_points_unavailable: "知识库积分购买暂未开放",
      referral_unavailable: "邀请链接不可用",
      referral_self_invite: "不能使用与邀请人相同的邮箱参加邀请奖励",
      referral_already_registered: "此邮箱已参加过邀请奖励，请使用正常注册入口",
    };
    return kbErrors[detail] || detail.trim() || fallback;
  }
  if (Array.isArray(detail)) {
    const parts = detail
      .map((item) => {
        if (!item || typeof item !== "object") return typeof item === "string" ? item : "";
        const rec = item as { loc?: unknown; msg?: unknown; type?: unknown };
        // loc 形如 ["body", "deliver_sid"]：去掉 body 这一层，只留用户认识的字段名
        const loc = Array.isArray(rec.loc)
          ? rec.loc.filter((seg) => seg !== "body").join(".")
          : "";
        const msg =
          typeof rec.msg === "string" ? rec.msg : typeof rec.type === "string" ? rec.type : "";
        return loc ? `${loc}: ${msg}` : msg;
      })
      .filter(Boolean);
    if (parts.length > 0) return `请求参数有误：${parts.join("；")}`;
    // 空数组 / 解析不出字段：别把 "[]" 丢给用户，退回 fallback
    return fallback;
  }
  if (detail && typeof detail === "object") {
    try {
      return JSON.stringify(detail);
    } catch {
      /* 循环引用等极端情况：退回 fallback */
    }
  }
  return fallback;
}

/**
 * 把 fetch / SSE 连接层抛出的异常翻成用户能看懂、能行动的中文。
 *
 * 为什么必须做：浏览器在长连接被掐断时给的错误 message 是各家自己的英文黑话
 * —— `network error`（2026-12-01 安卓用户实测的原文）、`Failed to fetch`、
 * `Load failed`、`Network request failed`。原样塞进气泡就是那句光秃秃的英文，
 * 用户既不知道发生了什么也不知道该怎么办。
 *
 * 只翻连接层的固定几种；业务错误（后端 SSE error 帧的 detail）走
 * detailToMessage，不在此处处理，避免把正常中文提示误伤成网络提示。
 */
export function describeFetchError(e: unknown): string {
  const raw = e instanceof Error ? e.message : String(e);
  const msg = raw.trim().toLowerCase();
  // 用 includes 不用 ===：异常 message 常带 "TypeError: " 前缀
  // （Chrome 真身是 `TypeError: Failed to fetch`），精确匹配会漏掉。
  if (
    msg.includes("network error") ||
    msg.includes("failed to fetch") ||
    msg.includes("load failed") ||
    msg.includes("networkrequestfailed") ||
    msg.includes("network request failed")
  ) {
    return "连接中断了，可能是网络波动或手机切了后台。请检查网络后重试。";
  }
  // AbortError 由调用方单独处理（视为用户主动停止，不算错误），
  // 这里兜底保留原文，别把别的原因错认成网络问题。
  return raw;
}
