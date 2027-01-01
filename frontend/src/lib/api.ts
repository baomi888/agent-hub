import type { RegistrationEmail } from "./types";
import type { PracticeAttempt } from "./types";
import type { PracticeSubmission } from "./practice";
// 后端 API 封装：统一错误处理 + 类型化（相对路径走 rewrites 代理）
import type { Conversation, KbInfo, KbFile, FilePreview, SearchResult, Defaults, Message } from "./types";
import type {
  PublicKbInfo,
  OfficialKbDetail,
  BoardData,
  BoardPost,
  AccessMode,
  FavoriteKbInfo,
  ForkResult,
  ForumCats,
  ForumDetail,
  ForumMinePage,
  ForumModQueue,
  ForumSort,
  ForumTopic,
  ForumTopicPage,
  ForumUpload,
} from "./types";
import type { KbProposal, KbProposalConfirmResult } from "./types";
import type { UserFeedbackItem } from "./types";
import type { FeedbackUnreadResp } from "./types";
import type { MyFeedbackThreadResp } from "./types";
import type { IssuedApproval } from "./types";
import type { DialogueCandidatesResp, ImportDialogueResult, CourseReminderState } from "./types";
import type { CalendarLink } from "./types";
import type {
  ReminderItem,
  ReminderSource,
  ReminderSummary,
  ReminderPrefs,
  ReminderDraft,
  ReminderPatchBody,
  ReminderFire,
} from "./types";
import type {
  Task,
  TaskBulkAction,
  TaskDraft,
  TaskListKey,
  TaskPatch,
  TaskSummary,
} from "./types";
import { detailToMessage } from "./errors";
import type { FollowUp, Prompt as TeachPrompt } from "./teach/session";
import type { MeOut, UserOut, Template, ApplyTemplateResult, UsageSummary } from "./types";
import type { ProfileSnapshot, TagTaxonomy, TemplateRecommend } from "./types";
import type { TodaySnapshot } from "./types";
import type { MailState, PushStatus, PushSubscribeBody, PushTestResult } from "./types";
import type { AttachmentPreviewData, CaptureParseResult } from "./types";
import type { RemindPref } from "./types";
import type { EnhanceResult } from "./types";
import type {
  AgentTool,
  DailyReport,
  Delegate,
  DelegateRun,
  ScheduleHealth,
  ScheduleJob,
  HybridLogRow,
  HybridRunDetail,
  HybridRunRow,
  RuleIn,
  RuleRow,
  WorkflowIn,
  WorkflowRow,
  CheckinStreak,
  CheckinHistoryItem,
  DashboardOverview,
  ApiRankResp,
  FailuresResp,
  RealUsersResp,
  AdminFeedbackResp,
  MyFeedbackResp,
  FeedbackDict,
  FeedbackStatsResp,
  FeedbackThreadResp,
  FeedbackThreadsResp,
} from "./types";

/**
 * 登录态失效的广播事件名。
 *
 * 后端现在默认对所有业务接口鉴权，过期 / 未登录一律 401。API 层自己不该
 * 跳页面（那是 UI 的事），所以统一在这里广播，由 useAuth 收听并把界面
 * 切回登录门 —— 否则用户看到的就是"点什么都没反应"。
 */
export const UNAUTHORIZED_EVENT = "baomi:unauthorized";

function notifyUnauthorized() {
  if (typeof window !== "undefined") {
    window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
  }
}

/**
 * 登录态「建立」的广播事件名 —— 与 UNAUTHORIZED_EVENT 对称。
 *
 * 为什么需要：四屏（/delegate /report /checkin /settings /flow）的页面组件
 * 自己持有数据加载 effect，而登录门在 ConsoleShell 那一层。未登录打开页面时
 * 页面 effect 照常执行、请求 401、进入降级态；而「登录完成」发生在
 * ConsoleShell 自己的 useAuth 实例里 —— 不广播的话页面感知不到，会一直停在
 * 登录前的失败结果上（界面显示「接口待上线」，直到用户手动刷新）。
 * 这里在凭证建立（登录/注册 200、cookie 已种上）时广播，让各 useAuth 实例
 * 和页面级数据重新拉一次。
 */
export const AUTHORIZED_EVENT = "baomi:authorized";

function notifyAuthorized() {
  if (typeof window !== "undefined") {
    window.dispatchEvent(new Event(AUTHORIZED_EVENT));
  }
}

/**
 * 带 HTTP 状态码的错误。
 *
 * 为什么要它：普通 Error 只剩 message。可「建库建议」这类卡片交互必须分清
 * **409 = 这条建议已经处理过了**、**410 = 建议过期**（两者都不该给"重试"）
 * 和「网络抖了一下」（该给重试）。只靠中文文案去猜，是在赌后端不改措辞 ——
 * 而这个仓库里 detail 的措辞是改过的（见 tryRequest 里那段注释）。
 * 全站统一附上 status，读取方用 `(e as ApiStatusError).status`。
 */
export type ApiStatusError = Error & { status?: number };

/** GET /api/kb/upload-jobs/{job_id} 的异步上传任务状态。 */
export interface UploadJob {
  job_id: string;
  kb_id: string;
  status: "processing" | "done" | "error";
  chunks: number;
  error: string | null;
  /** 入库提示（如扫描版 PDF 只转写了少量图，内容可能不全）；旧后端可能不返回 */
  warnings?: string[];
  attempts: number;
}

function httpErr(res: Response, message: string): ApiStatusError {
  return Object.assign(new Error(message), { status: res.status });
}

/**
 * 统一解析后端错误体：`detail` 可能是字符串（业务错误）也可能是数组（FastAPI 422），
 * 交给 `errors.ts::detailToMessage` 归一成人话 —— 直接 `new Error(body.detail)` 会把
 * 数组/对象转成 "[object Object]"，这正是委托页那个看不懂的报错气泡的成因。
 */
async function httpError(res: Response): Promise<ApiStatusError> {
  // 5xx 是服务端自己的事。用户看到「HTTP 500」只会以为自己填错了用户名密码，
  // 或者以为站点坏了——两种都不对。给一句能理解的话，真实状态码留给控制台。
  // 后端若在 5xx 里带了可读的 detail（如"上游模型超时"），下面那次解析会覆盖掉这句兜底。
  let detail = res.status >= 500 ? "服务暂时连不上，稍后再试" : `HTTP ${res.status}`;
  if (res.status >= 500) console.warn(`[api] ${res.status} ${res.url}`);
  if (res.status === 401) {
    notifyUnauthorized();
    return httpErr(res, "未登录或登录已过期，请重新登录");
  }
  // 429 有两种：每分钟限流带 retry_after，每日配额带 kind/limit。
  // 后端 detail 已是中文说明，这里只补一个"多久能再试"的可操作提示，
  // 避免用户把它当成"系统坏了"而不停重试。
  let retryAfter: number | undefined;
  try {
    const body = (await res.json()) as { detail?: unknown; retry_after?: number };
    detail = detailToMessage(body.detail, detail);
    retryAfter = typeof body.retry_after === "number" ? body.retry_after : undefined;
  } catch {
    /* 忽略非 JSON 错误体 */
  }
  if (res.status === 429) {
    const wait = retryAfter && retryAfter > 0 ? `（约 ${Math.ceil(retryAfter)} 秒后可重试）` : "";
    return httpErr(res, `${detail}${wait}`);
  }
  return httpErr(res, detail);
}

// 默认请求超时（毫秒）。后端部分端点同步跑 LLM（打卡/总结/委托执行约 20–40s），
// 一旦上游卡死，前端既不能取消也看不到"还要多久"——给一个上限，超时直接 fail，
// 页面转入错误提示而不是永远转圈。长操作（生成/执行）可传 opts.timeoutMs 单独放宽。
const DEFAULT_TIMEOUT_MS = 60000;

export async function request<T>(
  path: string,
  init?: RequestInit,
  opts?: { timeoutMs?: number }
): Promise<T> {
  // Next dev 对带尾斜杠的 /api/* 会 308 重定向，浏览器 fetch 跟随时偶尔丢 body/cookie，
  // 直接把尾斜杠去掉，请求落到 rewrite 目标，彻底绕开重定向。
  const cleanPath = path.length > 1 && path.endsWith("/") ? path.slice(0, -1) : path;
  const controller = new AbortController();
  const timer: ReturnType<typeof setTimeout> | undefined =
    opts?.timeoutMs !== 0
      ? setTimeout(() => controller.abort(), opts?.timeoutMs ?? DEFAULT_TIMEOUT_MS)
      : undefined;
  try {
    const res = await fetch(cleanPath, {
      // 登录态在 HttpOnly Cookie 里，同源也要显式带；不写这行浏览器会丢弃
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      ...init,
      signal: controller.signal,
    });
    if (!res.ok) {
      throw await httpError(res);
    }
    return res.json() as Promise<T>;
  } catch (e) {
    // 超时（AbortController 触发）转成可懂的提示，而不是一堆原生 abort 噪音
    if ((e as Error)?.name === "AbortError") {
      throw new Error("请求超时，请稍后重试或检查网络");
    }
    throw e;
  } finally {
    if (timer) clearTimeout(timer);
  }
}

/**
 * 业务侧 404（区别于「端点不存在」）。
 * 目前唯一的场景是 `GET /api/report/{date}` 的「今日总结尚未生成」——
 * 这不是错误，页面该渲染成「今天还没有总结 + 生成按钮」。
 */
export class BusinessNotFoundError extends Error {
  constructor(detail: string) {
    super(detail);
    this.name = "BusinessNotFoundError";
  }
}

/**
 * 探测式请求：把「后端还没有这个端点」和「真的出错了」分开。
 *
 * 为什么需要它：`/api/delegate`、`/api/report`、`/api/agent/tools`、`/api/schedule/*`
 * 目前只存在于队友的 `feat/ai-module-20261013` 分支，本分支跑起来会 404。
 * 页面要是把 404 当错误抛，用户看到一片红；要是静默吞掉，又变成「点了没反应」。
 * 所以显式区分：**端点不存在 → 返回 null**，页面亮一块「接口待上线」；
 * 其余错误照常抛，走正常的错误提示。
 *
 * 判定依据：FastAPI 找不到路由时 `detail` 恒为 `"Not Found"`。
 * 业务侧的 404（如 report 的「今日总结尚未生成」）detail 是中文说明，
 * 因此不会被误判成「未上线」。
 *
 * ⚠️ 这是**按字符串猜**，不是按契约问。代价不对称：把「业务 404」误判成「未上线」
 * 用户看不出差别，但反过来 —— 后端改了 detail 的大小写/空白，或合入的端点
 * 路径与这里拼写不一致 —— 一个**真实的集成 bug 会长得和一个还没做的功能一模一样**，
 * 不报错、不打日志。所以匹配刻意放宽：大小写不敏感 + 容忍首尾空白。
 * 终局解法是让后端给一份能力清单（见 docs/前后端可更新点_2026-10-14.md 后端 #2），
 * 与队友那批接口一起定契约时再换。
 */
async function tryRequest<T>(
  path: string,
  init?: RequestInit,
  opts?: { timeoutMs?: number }
): Promise<T | null> {
  const cleanPath = path.length > 1 && path.endsWith("/") ? path.slice(0, -1) : path;
  const controller = new AbortController();
  const timer: ReturnType<typeof setTimeout> | undefined =
    opts?.timeoutMs !== 0
      ? setTimeout(() => controller.abort(), opts?.timeoutMs ?? DEFAULT_TIMEOUT_MS)
      : undefined;
  try {
    const res = await fetch(cleanPath, {
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      ...init,
      signal: controller.signal,
    });
    if (res.ok) return res.json() as Promise<T>;
    if (res.status === 405 || res.status === 501) return null;
    if (res.status === 404) {
      // 否则 detail.trim() 会在数组上抛 TypeError，把一次普通 404 变成未捕获异常。
      let rawDetail: unknown = "";
      try {
        rawDetail = ((await res.json()) as { detail?: unknown }).detail ?? "";
      } catch {
        /* 非 JSON 错误体：当作未上线处理 */
      }
      const detail = typeof rawDetail === "string" ? rawDetail : "";
      // 空 detail：后端没给 JSON 错误体，多数也是路由未匹配
      // 其余按大小写不敏感匹配，理由见上方注释「按字符串猜」那一段
      if (detail === "" || /^not found$/i.test(detail.trim())) return null;
      // 业务 404：让调用方自己去认（report 页会转成「今天还没有总结」）
      throw new BusinessNotFoundError(detail);
    }
    throw await httpError(res);
  } catch (e) {
    // 超时（AbortController 触发）转成可懂的提示，而不是一堆原生 abort 噪音
    if ((e as Error)?.name === "AbortError") {
      throw new Error("请求超时，请稍后重试或检查网络");
    }
    throw e;
  } finally {
    if (timer) clearTimeout(timer);
  }
}

/**
 * 检索词校准预览（B3 接口）。**失败一律返回 null，绝不抛错。**
 *
 * 为什么和 api 里其它方法不一样：
 * 这是一个"用户每打一句话就可能在后台跑一次"的辅助能力，不是用户主动发起的业务操作。
 * 它挂在输入框上方，一旦限流（429）或超时就弹红字，用户会以为聊天坏了——
 * 而实际上换词只是个增益，没有它检索照样跑。
 *
 * 所以：连不上、被限流、没登录，全部静默降级为"不提示"。
 * 唯一例外是不传 signal：超时由 tryRequest 自己的 AbortController 管（8s），
 * 这个接口是纯本地计算，正常都在 20ms 内返回。
 */
export async function previewEnhance(
  text: string,
  withClarify = true
): Promise<EnhanceResult | null> {
  const q = text.trim();
  if (q.length < 2) return null;
  try {
    return await tryRequest<EnhanceResult>(
      "/api/query/enhance",
      { method: "POST", body: JSON.stringify({ text: q, with_clarify: withClarify }) },
      { timeoutMs: 8000 }
    );
  } catch {
    // 429 / 401 / 网络错误：提示条不出现就是了，不要打扰正在打字的人
    return null;
  }
}

export const teachApi = {
  capabilities: () =>
    request<{ available: boolean }>("/api/teach/capabilities", {}, { timeoutMs: 5000 }),
  question: ((topic, explanation) =>
    request<TeachPrompt>("/api/teach/question", {
      method: "POST",
      body: JSON.stringify({ topic, explanation }),
    }, { timeoutMs: 22000 })) satisfies FollowUp,
};

/**
 * 配图直链。
 *
 * hash 是内容指纹（sha256 前 16 位），所以同一个 URL 的内容永远不变 —— 后端
 * 给它配了 `immutable` 的强缓存，第二次打开帖子不会再走一次网络。
 */
export const forumImgUrl = (hash: string): string => `/api/forum/img/${hash}`;

export const api = {
  // ---------- S1 激励计划权益（2026-12-04）----------
  /** 卡包总览：VIP（**含未启用的**）、重置卡、身份牌、当前佩戴。
   *
   *  未启用的卡也返回，这是「先发后用」的前提：用户要能在卡包里看到
   *  「我有张 30 天 VIP 还没激活」，页面上才谈得上自己决定什么时候启用。 */
  getAssets: () =>
    request<{
      vip: {
        id: number;
        days: number;
        source: string;
        status: "idle" | "active" | "expired";
        starts_at: number | null;
        ends_at: number | null;
        days_left: number;
        created_at: number;
      }[];
      vip_until: number;
      reset_cards: number;
      badges: { code: string; event_code: string; granted_at: number }[];
      wearing: string | null;
    }>("/api/me/assets"),
  /** 启用一张 VIP 卡：从此刻起算 N 天。已有一张生效中会被拒（不叠加）。 */
  activateVip: (gid: number) =>
    request<{ id: number; status: string; ends_at: number; days_left: number }>(
      `/api/me/vip/${gid}/activate`, { method: "POST" }),
  /** 用一张重置卡，返回剩余数量。没卡时 400。 */
  useResetCard: () =>
    request<{ reset_cards: number }>("/api/me/reset-card/use", { method: "POST" }),
  /** 佩戴身份牌；code 传 null 表示取下。 */
  wearBadge: (code: string | null) =>
    request<{ wearing: string | null }>("/api/me/wear", {
      method: "POST", body: JSON.stringify({ code }),
    }),
  /** 日调用榜（近 7 天）。只返回前 10 名，且只给 昵称 + 名次 + 次数。 */
  getDailyBoard: () =>
    request<{
      rows: { uid: string; name: string; calls: number; rank: number; badge?: string; avatar?: string }[];
      days: number;
    }>("/api/me/daily-board"),

  // ---- S1 发卡后台（仅管理员；非管理员后端返回 404）----
  adminFindUsers: (q: string, limit = 50) =>
    request<{
      users: { uid: string; username: string; nickname: string; avatar?: string }[];
    }>(
      `/api/admin/cards/users?q=${encodeURIComponent(q)}&limit=${limit}`),

  adminGrantCards: (body: {
    uid: string;
    username?: string;
    badge?: string;
    vip_days?: number;
    reset_cards?: number;
  }) =>
    request<{ ok: boolean; uid: string; username: string; granted: string[] }>(
      "/api/admin/cards/grant", { method: "POST", body: JSON.stringify(body) }),
  submitPractice: (sid: string, artifactId: string, submission: PracticeSubmission) =>
    request<PracticeAttempt>(`/api/practice/${encodeURIComponent(sid)}/${encodeURIComponent(artifactId)}/attempts`, {
      method: "POST", body: JSON.stringify(submission),
    }),
  getPracticeAttempt: (sid: string, artifactId: string, attemptId: string) =>
    request<PracticeAttempt>(`/api/practice/${encodeURIComponent(sid)}/${encodeURIComponent(artifactId)}/attempts/${encodeURIComponent(attemptId)}`),
  exportPractice: (sid: string, artifactId: string, attemptId: string, kbId: string) =>
    request<{ artifact_id: string; attempt_id: string; kb_id: string }>(`/api/practice/${encodeURIComponent(sid)}/${encodeURIComponent(artifactId)}/export`, {
      method: "POST", body: JSON.stringify({ attempt_id: attemptId, kb_id: kbId }),
    }),
  /** 整组批阅（2026-12-04，方案 A1）：交卷后一次评完整组。
   *
   *  与单题评阅的区别：
   *    · 不需要导出到资料库（后端也不用 exported_kb_id）
   *    · 一次请求 → 一份总评 + 逐题讲解
   *    · 已批过的直接回放，不会重复烧模型 */
  batchReviewPractice: (sid: string, artifactId: string) =>
    request<{
      status: "done";
      overview: string;
      items: { question_id: string; verdict: string; feedback: string; reference_answer?: string }[];
    }>(`/api/practice/${encodeURIComponent(sid)}/${encodeURIComponent(artifactId)}/batch-review`, {
      method: "POST",
    }, { timeoutMs: 570_000 }),
  // ---------- 会话 ----------
  listSessions: () =>
    request<{ sessions: Conversation[] }>("/api/sessions/"),
  /** kbId 只在「从广场挂一个公开库」这种场景传：建会话时就把库绑好，
      免得用户进去后还要自己去右栏挑一次 */
  createSession: (title: string = "新对话", kbId?: string, requestId?: string) =>
    request<Conversation>("/api/sessions/", {
      method: "POST",
      body: JSON.stringify({ title, kb_id: kbId, request_id: requestId }),
    }),
  getSession: (sid: string) =>
    request<Conversation & { messages: Message[]; has_more?: boolean }>(`/api/sessions/${sid}/`),
  /** 往前翻更早的历史（「加载更早」）。beforeId 传上一页第一条的 dbId 作游标。 */
  getMessages: (sid: string, beforeId?: number, limitTurns?: number) => {
    const qs = new URLSearchParams();
    if (typeof beforeId === "number" && beforeId > 0) qs.set("before_id", String(beforeId));
    if (typeof limitTurns === "number" && limitTurns > 0) qs.set("limit_turns", String(limitTurns));
    const q = qs.toString();
    return request<{ messages: Message[]; has_more: boolean }>(
      `/api/sessions/${sid}/messages/${q ? `?${q}` : ""}`,
    );
  },
  renameSession: (sid: string, title: string) =>
    request<Conversation>(`/api/sessions/${sid}/`, {
      method: "PATCH",
      body: JSON.stringify({ title }),
    }),
  bindKb: (sid: string, kb_id: string | null) =>
    request<Conversation>(`/api/sessions/${sid}/`, {
      method: "PATCH",
      body: JSON.stringify({ kb_id }),
    }),
  pinSession: (sid: string, pinned: boolean) =>
    request<Conversation>(`/api/sessions/${sid}/`, {
      method: "PATCH",
      body: JSON.stringify({ pinned }),
    }),
  deleteSession: (sid: string) =>
    request<{ ok: boolean }>(`/api/sessions/${sid}/`, { method: "DELETE" }),
  deleteMessageTurn: (sid: string, msgId: number) =>
    request<{ ok: boolean; deleted: number }>(
      `/api/sessions/${sid}/messages/${msgId}/`,
      { method: "DELETE" }
    ),
  /** 批量删除多轮对话。后端是"全有或全无"：有一个 id 不属于本会话就整批 404。 */
  deleteMessageTurns: (sid: string, msgIds: number[]) =>
    request<{ ok: boolean; deleted: number }>(
      `/api/sessions/${sid}/messages/batch-delete`,
      { method: "POST", body: JSON.stringify({ msg_ids: msgIds }) }
    ),

  // ---------- 知识库 ----------
  listKbs: () => request<{ kbs: KbInfo[]; storage?: {used:number;limit:number|null} }>("/api/kb/"),
  // 设置公开状态（仅库主）。公开只放开「他人只读检索」，文件清单与写操作仍私有
  // 公开状态与广场简介。desc 不传 = 不动已有简介（收回时前端就不传）；传空串 = 清空
  /**
   * 公开 / 收回，并可选地设置"仅观看还是可下载"。
   * `access` 不传 = 不动已有设置（接收回公开这种只改一半的动作）。
   */
  setKbPublic: (kbId: string, isPublic: boolean, desc?: string, access?: AccessMode) =>
    request<{ kb_id: string; public: boolean; desc: string; access: AccessMode }>(
      `/api/kb/${encodeURIComponent(kbId)}/visibility`,
      {
        method: "POST",
        body: JSON.stringify({
          public: isPublic,
          ...(desc === undefined ? {} : { desc }),
          ...(access === undefined ? {} : { access }),
        }),
      }
    ),
  // 公开知识库广场：别人的公开库（后端已排除调用者自己的库）
  listPublicKbs: () => request<{ kbs: PublicKbInfo[] }>("/api/kb/public"),
  // 官方课程库详情（含文件清单）。非官方库打这条会 404 —— 用户分享的库不给清单
  getOfficialKb: (kbId: string) =>
    request<OfficialKbDetail>(`/api/kb/public/${encodeURIComponent(kbId)}`),
  // 官方库资料正文预览（Word / 文本 / 表格抽成纯文字；PDF 用下面的直链）
  getOfficialKbText: (kbId: string, name: string) =>
    request<{ name: string; truncated: boolean; content: string }>(
      `/api/kb/public/${encodeURIComponent(kbId)}/text?name=${encodeURIComponent(name)}`
    ),
  /**
   * 官方库原始文件的直链（给 <a download> 与 PDF 内嵌用）。
   *
   * 不走 request()：这条要的是浏览器自己处理字节流，而不是 JSON。
   * 登录态在 HttpOnly Cookie 里，同源直链会自然带上，所以不额外加 token。
   */
  officialKbFileUrl: (kbId: string, name: string, inline = false) =>
    `/api/kb/public/${encodeURIComponent(kbId)}/file?name=${encodeURIComponent(name)}` +
    (inline ? "&inline=1" : ""),
  // ---------- 公开库留言板（论坛式留言）----------
  /** 一页留言，最新在前。`before` 传上一页最后一条的 id 做游标（不是 offset） */
  getKbBoard: (kbId: string, before?: number) =>
    request<BoardData>(
      `/api/kb/public/${encodeURIComponent(kbId)}/board` + (before ? `?before=${before}` : "")
    ),
  postKbBoard: (kbId: string, body: string, replyTo?: number) =>
    request<{ post: BoardPost; thread: BoardPost }>(
      `/api/kb/public/${encodeURIComponent(kbId)}/board`,
      {
        method: "POST",
        // 不带 reply_to = 新开一楼；带了就是回复某条（后端两级封顶）
        body: JSON.stringify(replyTo ? { body, reply_to: replyTo } : { body }),
      }
    ),
  deleteKbBoardPost: (kbId: string, postId: number) =>
    // removed = 实际消失的条数（删楼主会连带它的回复），计数要按它减
    request<{ ok: boolean; id: number; removed: number }>(
      `/api/kb/public/${encodeURIComponent(kbId)}/board/${postId}`,
      { method: "DELETE" }
    ),
  // ---------- 论坛中心（/api/forum）----------
  //
  // 板块清单 + 计数一次拿齐：左栏要显示每个板块有几条，广场头部要显示总数，
  // 分成两条接口就是两次往返，而它们本来就是同一次聚合出来的。
  getForumCats: () => request<ForumCats>("/api/forum/cats"),
  /**
   * 话题列表。
   * `before` 只在 sort=new 下有效 —— 热榜按分数排序，分数一动游标就失效，
   * 后端直接忽略并返回 has_more=false（前端据此不显示「加载更多」）。
   */
  listForumTopics: (p: {
    cat?: string;
    sort?: ForumSort;
    before?: number;
    limit?: number;
    q?: string;
    solved?: boolean;
    tag?: string;
  } = {}) => {
    const q = new URLSearchParams();
    if (p.cat) q.set("cat", p.cat);
    if (p.sort) q.set("sort", p.sort);
    if (p.before) q.set("before", String(p.before));
    if (p.limit) q.set("limit", String(p.limit));
    if (p.q) q.set("q", p.q);
    if (p.solved !== undefined) q.set("solved", String(p.solved));
    if (p.tag) q.set("tag", p.tag);
    const qs = q.toString();
    return request<ForumTopicPage>("/api/forum/topics" + (qs ? `?${qs}` : ""));
  },
  getForumTopic: (id: number) => request<ForumDetail>(`/api/forum/topics/${id}`),
  createForumTopic: (p: {
    moment?: boolean;
    title: string;
    body: string;
    cat: string;
    kb_id?: string;
    images?: string[];
    tags?: string[];
    article?: import("./forumArticle").ForumArticle;
  }) =>
    request<{ topic: ForumTopic | null }>("/api/forum/topics", {
      method: "POST",
      body: JSON.stringify(p),
    }),

  /**
   * 上传一张配图。
   *
   * `headers: {}` 是必须的 —— `request` 默认塞 `Content-Type: application/json`，
   * 传 FormData 时这个头会让后端按 JSON 解析，multipart 直接 422。清空之后浏览器
   * 自己补 `multipart/form-data; boundary=...`。
   *
   * 超时给到 60s：弱网下 400KB 也可能传半分钟，用默认的 15s 会误判成失败。
   * 注意传进来的 `file` 应该是 `compressImage()` 的输出，不是用户选的原始文件。
   */
  uploadForumImage: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return request<ForumUpload>(
      "/api/forum/upload",
      { method: "POST", body: fd, headers: {} },
      { timeoutMs: 60_000 }
    );
  },
  replyForumTopic: (id: number, body: string, replyTo?: number, images?: string[]) =>
    request<{ post: BoardPost; reply_n: number }>(`/api/forum/topics/${id}/replies`, {
      method: "POST",
      body: JSON.stringify({ body, reply_to: replyTo, images }),
    }),
  deleteForumTopic: (id: number) =>
    request<{ ok: boolean; id: number; removed: number }>(`/api/forum/topics/${id}`, {
      method: "DELETE",
    }),
  /**
   * 这台设备发过的帖，**含已下架的**。
   *
   * 免登录没有收件箱，这就是"通知"的落点：作者回访时在这里看到哪条被判违规、
   * 原因是什么、能不能申诉。别把它写成"我的账号"——身份来自设备 cookie。
   */
  listMyForumTopics: () => request<ForumMinePage>("/api/forum/mine"),
  /** 申请复核。只能点一次，重复点后端返回 400（那是"已经申请过了"，不是故障） */
  appealForumTopic: (id: number) =>
    request<{ ok: boolean }>(`/api/forum/topics/${id}/appeal`, { method: "POST" }),
  /**
   * 举报一条帖。
   *
   * 重复举报**不是错误**：后端返回 200 + `dup: true`，只是不再计数。
   * 前端照常提示「已收到」即可 —— 弹一句「你举报过了」读起来像被拒绝，
   * 用户会换个理由再点一次。
   */
  reportForumTopic: (id: number, reason: string) =>
    request<{ ok: boolean; dup: boolean; count: number }>(
      `/api/forum/topics/${id}/report`,
      { method: "POST", body: JSON.stringify({ reason }) },
    ),
  getForumModQueue: () => request<ForumModQueue>("/api/forum/mod/queue"),
  /**
   * 管理员的判定。三个动作一个接口 —— 它们改的是同一行。
   * `remove` 必须带 reason（后端 REMOVE_KEYS 里的 key），不带直接 400。
   */
  reviewForumTopic: (
    id: number,
    action: "approve" | "remove" | "restore",
    reason = ""
  ) =>
    request<{ topic: ForumTopic }>(`/api/forum/mod/${id}`, {
      method: "POST",
      body: JSON.stringify({ action, reason }),
    }),
  // ---------- 论坛互动（2026-11-23） ----------
  /** 点赞/取消点赞（toggle）。返回最新 {liked, count} */
  likeForumTopic: (id: number) =>
    request<{ liked: boolean; count: number }>(`/api/forum/topics/${id}/like`, {
      method: "POST",
    }),
  /** 收藏/取消收藏（toggle）。返回最新 {favorited, count} */
  favoriteForumTopic: (id: number) =>
    request<{ favorited: boolean; count: number }>(
      `/api/forum/topics/${id}/favorite`,
      { method: "POST" },
    ),
  /** 关注/取消关注一条话题 */
  followForumTopic: (id: number) =>
    request<{ following: boolean; count: number }>(`/api/forum/topics/${id}/follow`, {
      method: "POST",
    }),
  /** 求助帖标记/取消已解决 */
  solveForumTopic: (id: number, solved: boolean) =>
    request<{ topic: ForumTopic }>(`/api/forum/topics/${id}`, {
      method: "PATCH",
      body: JSON.stringify({ solved }),
    }),
  /** 关注/取关（toggle）。followee 是对方 uid */
  followUser: (followee: string) =>
    request<{ following: boolean; count: number }>(
      `/api/forum/users/${encodeURIComponent(followee)}/follow`,
      { method: "POST" },
    ),
  /** 某人的关注状态（当前浏览者视角） */
  forumUserSocial: (uid: string) =>
    request<{ following: boolean; count: number }>(
      `/api/forum/users/${encodeURIComponent(uid)}/social`,
    ),
  /** 一条帖的点赞/收藏状态（当前浏览者视角） */
  forumTopicSocial: (id: number) =>
    request<{
      liked: boolean;
      likes: number;
      favorited: boolean;
      favorites: number;
      following_topic: boolean;
      followers: number;
    }>(`/api/forum/topics/${id}/social`),
  /** 我的通知列表 + 未读数 */
  listNotifications: () =>
    request<{
      items: {
        id: number;
        kind: string;
        actor_uid: string;
        actor_name: string;
        post_id: number | null;
        read: boolean;
        at: number;
      }[];
      unread: number;
    }>("/api/forum/notifications"),
  /** 标已读。before_id 空 = 全部 */
  markNotificationsRead: (beforeId?: number) =>
    request<{ read: number; unread: number }>("/api/forum/notifications/read", {
      method: "POST",
      body: JSON.stringify({ before_id: beforeId ?? null }),
    }),
  // ---------- 公开库收藏 ----------
  //
  // 用 PUT/DELETE 而不是一个 toggle：toggle 在网络重试时会翻来覆去，
  // 用户看到的状态和他以为的不一样。两条都是幂等的，重发安全。
  addFavorite: (kbId: string) =>
    request<{ kb_id: string; favorited: boolean; added: boolean; favs: number }>(
      `/api/kb/public/${encodeURIComponent(kbId)}/favorite`,
      { method: "PUT" }
    ),
  removeFavorite: (kbId: string) =>
    request<{ kb_id: string; favorited: boolean; removed: boolean; favs: number }>(
      `/api/kb/public/${encodeURIComponent(kbId)}/favorite`,
      { method: "DELETE" }
    ),
  /** 我收藏的公开库，最近收藏的在前。带来源与作者（官方 / 某某 的库） */
  listFavoriteKbs: () => request<{ kbs: FavoriteKbInfo[] }>("/api/kb/favorites"),
  /**
   * 把一个公开库复制成**自己的**库，之后可以往里加自己的资料。
   *
   * 不往源库里写（那会改到所有人看到的东西），而是复制一份：原件 + 预览件 +
   * 向量都在自己名下。同一个库重复复制 → 更新那个副本，不会堆出第二个。
   */
  forkPublicKb: (kbId: string, name?: string) =>
    request<ForkResult>(`/api/kb/public/${encodeURIComponent(kbId)}/fork`, {
      method: "POST",
      body: JSON.stringify(name ? { name } : {}),
    }),
  createKb: (name: string) =>
    request<{ kb_id: string; name: string }>("/api/kb/create", {
      method: "POST",
      body: JSON.stringify({ name }),
    }),
  renameKb: (kbId: string, name: string) =>
    request<{ kb_id: string; name: string }>(`/api/kb/${encodeURIComponent(kbId)}/name`, {
      method: "PATCH",
      body: JSON.stringify({ name }),
    }),
  deleteKb: (kbId: string) =>
    request<{ ok: boolean }>(`/api/kb/${kbId}/`, { method: "DELETE" }),
  uploadFiles: (kbId: string, files: FileList | File[], chunkSize = 500, chunkOverlap = 50) => {
    const fd = new FormData();
    Array.from(files).forEach((f) => fd.append("files", f));
    // 上传走裸 fetch（FormData 不能设 Content-Type），因此绕过了 request() 的超时。
    // 后端在请求内同步做「解析→切分→远程 embed→写库」，大文件几十秒很常见，
    // 但也不能无上限——后端真卡死时前端会永久转圈。给 180s：既容得下正常大文件，
    // 又不会让用户对着一个再也不动的按钮干等。（普通接口仍是 DEFAULT_TIMEOUT_MS=60s）
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 180_000);
    return fetch(
      `/api/kb/${kbId}/upload?chunk_size=${chunkSize}&chunk_overlap=${chunkOverlap}`,
      // FormData 请求不能手动设 Content-Type（boundary 会被覆盖），
      // 但 credentials 必须带上，否则上传会被当成未登录
      { method: "POST", body: fd, credentials: "include", signal: controller.signal }
    )
      .then(async (res) => {
        if (!res.ok) throw await httpError(res);
        return res.json() as Promise<{ kb_id: string; chunks: number; files: string[] }>;
      })
      .catch((e) => {
        // 断网 / 连接被重置时 fetch 抛 TypeError("Failed to fetch")，原样弹出用户只会
        // 看到一串英文。超时（AbortError）也要说清是「等太久」而不是「坏了」。
        if ((e as Error)?.name === "AbortError") {
          throw new Error("上传超时：文件较大时请耐心等待，或检查网络后重试");
        }
        if (e instanceof TypeError) {
          throw new Error("网络连接失败，请检查网络后重试");
        }
        throw e;
      })
      .finally(() => clearTimeout(timer));
  },
  // ---------- 异步上传（P2）：提交即返回 job_id，建库在 worker 后台做 ----------
  startUpload: (kbId: string, files: FileList | File[], chunkSize = 500, chunkOverlap = 50) => {
    const fd = new FormData();
    Array.from(files).forEach((f) => fd.append("files", f));
    // 提交很快（只落盘 + 写队列），但保留 180s 超时兜住"卡在落盘"的极端情况；
    // 错误中文化与 uploadFiles 一致（走 httpError + 网络错误转换）。
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 180_000);
    return fetch(
      `/api/kb/${kbId}/upload-async?chunk_size=${chunkSize}&chunk_overlap=${chunkOverlap}`,
      { method: "POST", body: fd, credentials: "include", signal: controller.signal }
    )
      .then(async (res) => {
        if (!res.ok) throw await httpError(res);
        return res.json() as Promise<{ job_id: string; run_id: string; kb_id: string; status: string }>;
      })
      .catch((e) => {
        if ((e as Error)?.name === "AbortError") {
          throw new Error("上传超时，请检查网络后重试");
        }
        if (e instanceof TypeError) {
          throw new Error("网络连接失败，请检查网络后重试");
        }
        throw e;
      })
      .finally(() => clearTimeout(timer));
  },
  /** 轮询异步上传任务状态；走 request 自动获得 401 广播 + detail 中文化。 */
  uploadJob: (jobId: string) =>
    request<UploadJob>(`/api/kb/upload-jobs/${encodeURIComponent(jobId)}`),
  /**
   * 轮询异步上传任务到终态。worker 每分钟 tick，间隔 1.5s 足够跟得上又不刷屏。
   * 10 分钟总上限兜住"worker 挂了导致永远 processing"——到点抛可读错误。
   */
  /**
   * 轮询建库任务。
   *
   * ★ 2026-12-03：加 onProgress。用户反馈「建库时只有一片灰，不知道要等多久」。
   * 后端 job 只给 status（queued/running/done/error）和 chunks，没有阶段字段，
   * 而建库是「解析 → 切分 → 生成向量」三步，慢在最后一步 ——
   * 所以这里用**已等待秒数**递进一个估算进度：既给用户一个会动的确定感，
   * 又不会因为加进度条去改后端接口（那是另一件事）。
   * 进度永远停在 92%，直到后端真的说 done：宁可停在 92% 也不假装 100%。
   */
  pollUploadJob: (
    jobId: string,
    onProgress?: (p: { elapsed: number; percent: number; stage: string; chunks?: number }) => void,
    /** 取消信号：abort 后停止轮询并 reject AbortError 语义的错。
     *  注意后端 job 不会被终止 —— 这里只让前端不再等它。 */
    signal?: AbortSignal,
  ): Promise<{ chunks: number; error: string | null; warnings: string[] }> =>
    new Promise((resolve, reject) => {
      const started = Date.now();
      const INTERVAL = 1500;
      const MAX_WAIT = 10 * 60 * 1000;
      if (signal?.aborted) {
        reject(new DOMException("已取消", "AbortError"));
        return;
      }
      const tick = async () => {
        if (signal?.aborted) {
          reject(new DOMException("已取消", "AbortError"));
          return;
        }
        try {
          const job = await request<UploadJob>(`/api/kb/upload-jobs/${encodeURIComponent(jobId)}`);
          if (onProgress) {
            const elapsed = (Date.now() - started) / 1000;
            // 0-4s 解析文件 / 4-12s 切分段落 / 12s+ 生成向量（最慢）
            const stage = elapsed < 4 ? "正在读取文件…" : elapsed < 12 ? "正在切分成段落…" : "正在生成向量…";
            // 渐近曲线：早段涨得快（给即时反馈），后段趋平（不撒谎）
            const percent = Math.min(92, Math.round(92 * (1 - Math.exp(-elapsed / 18))));
            onProgress({ elapsed, percent, stage, chunks: job.chunks });
          }
          if (job.status === "done") {
            resolve({ chunks: job.chunks, error: null, warnings: job.warnings ?? [] });
            return;
          }
          if (job.status === "error") {
            resolve({ chunks: 0, error: job.error || "建库失败，请重试", warnings: [] });
            return;
          }
        } catch (e) {
          reject(e);
          return;
        }
        if (Date.now() - started >= MAX_WAIT) {
          reject(new Error("建库耗时过长，请稍后到资料库页查看结果或重试"));
          return;
        }
        setTimeout(tick, INTERVAL);
      };
      setTimeout(tick, INTERVAL);
    }),
  // ---------- 知识库文件级管理 ----------
  listKbFiles: (kbId: string) =>
    request<{ kb_id: string; chunks: number; files: KbFile[] }>(`/api/kb/${kbId}/files`),
  deleteKbFile: (kbId: string, name: string) =>
    request<{ ok: boolean; removed: number; chunks: number }>(`/api/kb/${kbId}/files`, {
      method: "DELETE",
      body: JSON.stringify({ name }),
    }),
  rebuildKb: (kbId: string, chunkSize: number, chunkOverlap: number) =>
    request<{ kb_id: string; chunks: number; files: KbFile[] }>(`/api/kb/${kbId}/rebuild`, {
      method: "POST",
      body: JSON.stringify({ chunk_size: chunkSize, chunk_overlap: chunkOverlap }),
    }),
  // 预览库内文件正文（老库没有留档时后端会用向量片段拼回）
  getFileContent: (kbId: string, name: string, version?: string) =>
    request<FilePreview>(
      `/api/kb/${encodeURIComponent(kbId)}/file-content?name=${encodeURIComponent(name)}` +
        (version ? `&version=${encodeURIComponent(version)}` : "")
    ),
  searchPreview: (keyword: string, maxResults = 10) =>
    request<{ keyword: string; results: SearchResult[] }>(
      "/api/kb/import-search",
      { method: "POST", body: JSON.stringify({ keyword, max_results: maxResults }) }
    ),
  importUrls: (kbId: string, urls: string[]) =>
    request<{ total: number; ok: number; failed: number }>(
      `/api/kb/${kbId}/import-batch`,
      { method: "POST", body: JSON.stringify({ urls }) }
    ),
  // 单条抓：批量接口一次性跑完不给反馈，逐条调它才能报「正在抓第 3/10 篇」
  importUrl: (kbId: string, url: string, chunkSize = 500, chunkOverlap = 50) =>
    request<{ url: string; title: string; chunks: number; file: string }>(
      `/api/kb/${encodeURIComponent(kbId)}/import-url`,
      {
        method: "POST",
        body: JSON.stringify({
          url,
          chunk_size: chunkSize,
          chunk_overlap: chunkOverlap,
        }),
      }
    ),

  // ---------- 对话沉淀（手工那条路）----------
  // 这两个接口后端早就有、能跑通，和板块 D 的自动沉淀共用
  // `service.sediment.ingest_candidates()` —— 换句话说这是「三条路同一套入库逻辑」
  // 里最先能用的一条（见 docs/接口文档_…板块D… 第 179 行）。
  //
  // ★ 候选由后端拿 sid 重新提取，前端**只传下标**：这样前端伪造不了要入库的正文。
  //   所以必须先拉 candidates 再存，不能自己把 text 传上去。
  getDialogueCandidates: (sid: string) =>
    request<DialogueCandidatesResp>(
      `/api/kb/dialogue-candidates/${encodeURIComponent(sid)}`
    ),
  // 入库要现算向量，比普通接口慢，超时给到 120s（和下面的 confirm 同级）
  importDialogue: (kbId: string, sid: string, indexes: number[]) =>
    request<ImportDialogueResult>(
      `/api/kb/${encodeURIComponent(kbId)}/import-dialogue`,
      { method: "POST", body: JSON.stringify({ sid, indexes }) },
      { timeoutMs: 120000 }
    ),
  /**
   * 存「指定的这几条消息」——用户指着某句话按了保存。
   *
   * 和上面那条的区别：不走候选判据。判据是给批量预览排序用的正则，
   * 用户明确指定了哪一句时，它没有资格再否掉。
   */
  importDialogueMessages: (kbId: string, sid: string, messageIds: number[]) =>
    request<ImportDialogueResult>(
      `/api/kb/${encodeURIComponent(kbId)}/import-dialogue`,
      { method: "POST", body: JSON.stringify({ sid, message_ids: messageIds }) },
      { timeoutMs: 120000 }
    ),

  // ---------- 建库建议（板块 D，后端开发中）----------
  // 这三个端点在板块 D 落地前会 404。卡片组件已写好但**尚未挂载**（等 SSE
  // `kb_proposal` 上线再接），所以这里直接用 request 而不是 tryRequest ——
  // 真接上之后 404 就是集成 bug，应该被看见，不该静默变成"接口待上线"。
  //
  // confirm 超时给到 120s：它要建库 + 切分 + 逐条嵌入，比普通接口慢一个量级。
  // 用默认的 60s 会出现"前端报超时、后端其实成功了"——用户看到失败又点一次，
  // 第二次吃 409「已经处理过」，体验比慢更糟。
  confirmKbProposal: (proposalId: string, body?: { name?: string; bind?: boolean }) =>
    request<KbProposalConfirmResult>(
      `/api/kb/proposals/${encodeURIComponent(proposalId)}/confirm`,
      { method: "POST", body: JSON.stringify(body ?? {}) },
      { timeoutMs: 120_000 }
    ),
  dismissKbProposal: (proposalId: string) =>
    request<{ proposal_id: string; status: string }>(
      `/api/kb/proposals/${encodeURIComponent(proposalId)}/dismiss`,
      { method: "POST", body: JSON.stringify({}) }
    ),
  // 刷新后恢复卡片用：先按会话问"还有没有等我决定的建议"，拿到再用上面的按 id 查。
  // 为什么不能只按 id：刷新之后前端手上没有 id（它只活在内存里），
  // 所以恢复的入口必须是会话。返回 `{proposal: null}` 表示这个会话没有待办的，
  // 是 200 不是 404 —— 见后端注释（每条会话加载都会发一次，404 会把控制台刷成红的）。
  getPendingKbProposal: (sid: string) =>
    request<{ proposal: (KbProposal & { status: string; kb_id: string }) | null }>(
      `/api/kb/proposals?sid=${encodeURIComponent(sid)}`
    ),

  /**
   * L4：把「用户在卡片上点了允许」这个动作换成一次性 token。
   *
   * 为什么必须单独一趟请求：token 只能由**点击**触发签发。如果让前端在提问时
   * 自己编一个，模型（它就在同一条 SSE 的另一端）照样能自证，等于回到纸糊审批。
   *
   * 404 = 这条待确认已经过期、已被处理，或根本不属于当前账号。三种都不要再重试
   * —— 重试一万次也不会变。卡片上给的是「重新提问」，不是「重试」。
   */
  issueApproval: (requestId: string) =>
    request<IssuedApproval>("/api/chat/approval", {
      method: "POST",
      body: JSON.stringify({ request_id: requestId }),
    }),

  // ---------- 用户偏好（板块 D 的服务端开关）----------
  // ★ 与 usePrefs 的 localStorage 那套**不是一回事**：
  //   那边是"这台设备上界面怎么显示"，这里是"允不允许后台替你做事"。
  //   自动沉淀发生在 worker 里（没有浏览器），所以开关必须落服务端，
  //   存 localStorage 的话关掉只在当前这台机器上有效，后台照样在建库。
  getPrefs: () => request<{ auto_sediment: boolean; auto_create_kb: boolean }>("/api/prefs"),
  setPrefs: (body: { auto_sediment?: boolean; auto_create_kb?: boolean }) =>
    request<{ auto_sediment: boolean; auto_create_kb: boolean }>("/api/prefs", {
      method: "PUT",
      body: JSON.stringify(body),
    }),

  // ---------- 消息反馈（赞 / 踩）----------
  // 同一条消息重复提交是"改"不是"追加"：点赞再点踩后端只留最后一次。
  // comment 是「踩」时可选的改进原因，后端覆盖写入同一行。
  sendFeedback: (
    sid: string,
    messageId: number,
    rating: "up" | "down",
    comment?: string,
  ) =>
    request<{ ok: boolean; rating: string }>("/api/feedback/", {
      method: "POST",
      body: JSON.stringify({ sid, message_id: messageId, rating, comment: comment ?? "" }),
    }),

  // ---------- 配置 ----------
  defaults: () => request<Defaults>("/api/config/defaults"),

  // ---------- 聊天附件上传（图片理解）----------
  uploadChatAttachments: (files: FileList | File[]) => {
    const fd = new FormData();
    Array.from(files).forEach((f) => fd.append("files", f));
    return fetch("/api/chat/upload", {
      method: "POST",
      body: fd,
      credentials: "include",
    }).then(async (res) => {
      if (!res.ok) throw await httpError(res);
      return res.json() as Promise<{
        files: { filename: string; path: string; size: number; type: string }[];
      }>;
    });
  },

  // ---------- 登录 ----------
  authConfig: () => request<{ allow_signup: boolean; require_email: boolean; email_ready: boolean; wechat_enabled?: boolean; alipay_enabled?: boolean }>("/api/auth/config/"),
  wechat: {
    start: (action: "login" | "bind" | "unlink" = "login", app_flow = false, app_target?: "pwa" | "apk") =>
      request<{ authorize_url: string }>("/api/auth/wechat/start", {
        method: "POST",
        body: JSON.stringify(app_target ? { action, app_flow, app_target } : { action, app_flow }),
      }),
    status: () => request<{ enabled: boolean; bound: boolean }>("/api/auth/wechat/status"),
  },
  alipay: {
    start: (action: "login" | "bind" | "unlink" = "login", app_flow = false, app_target?: "pwa" | "apk") =>
      request<{ authorize_url: string }>("/api/auth/alipay/start", {
        method: "POST",
        body: JSON.stringify(app_target ? { action, app_flow, app_target } : { action, app_flow }),
      }),
    status: () => request<{ enabled: boolean; bound: boolean }>("/api/auth/alipay/status"),
    /** App 内授权完成后，原应用轮询领回结果；成功时后端已就地种上会话。 */
    poll: async (state: string) => {
      const result = await request<{
        status: "pending" | "ok" | "failed";
        action?: string;
        reason?: string;
      }>(`/api/auth/alipay/poll?state=${encodeURIComponent(state)}`);
      if (result.status === "ok") notifyAuthorized();
      return result;
    },
  },
  login: async (username: string, password: string) => {
    const u = await request<UserOut>("/api/auth/login/", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    });
    // cookie 已种上：广播「登录成功」，让页面级数据重新加载（与 401 的收回对称）
    notifyAuthorized();
    return u;
  },
  /** 邮箱验证码登录：send 拿 request_id，login 用验证码换会话（cookie 由后端种）。 */
  loginEmail: {
    send: (address: string) =>
      request<{ request_id: string; expires_in: number; resend_after: number; message: string }>(
        "/api/auth/login/email/send",
        { method: "POST", body: JSON.stringify({ address }) },
      ),
    login: async (requestId: string, code: string) => {
      const u = await request<UserOut>("/api/auth/login/email", {
        method: "POST",
        body: JSON.stringify({ request_id: requestId, code }),
      });
      notifyAuthorized();
      return u;
    },
  },
  register: async (username: string, password: string, emailProof?: RegistrationEmail) => {
    // ★ 2026-11-30：邮箱改为选填。
    //   不传 emailProof 时**根本不发 email 字段** —— 后端开了 extra="forbid"，
    //   发一个 email:undefined 会被 JSON.stringify 直接丢掉，正好等价；
    //   但显式分支更清楚，也免得以后有人把 undefined 序列化成 null 传过去。
    const u = await request<UserOut>("/api/auth/register/", {
      method: "POST",
      body: JSON.stringify(emailProof ? { username, password, ...emailProof } : { username, password }),
    });
    notifyAuthorized();
    return u;
  },
  logout: () => request<{ ok: boolean }>("/api/auth/logout/", { method: "POST" }),
  me: () => request<MeOut>("/api/auth/me/"),

  passwordReset: {
    send: (address: string) => request<{request_id:string; message:string; resend_after:number}>("/api/auth/password/reset/email/send", {
      method:"POST", body:JSON.stringify({address}),
    }),
    verify: (requestId: string, code: string) => request<{grant:string}>("/api/auth/password/reset/email/verify", {
      method:"POST", body:JSON.stringify({request_id:requestId,code}),
    }),
    finish: async (grant:string,newPassword:string,confirmPassword:string) => {
      const result=await request<{ok:boolean}>("/api/auth/password/reset", {
        method:"POST",body:JSON.stringify({grant,new_password:newPassword,confirm_password:confirmPassword}),
      });
      notifyUnauthorized();
      return result;
    },
  },
  registrationEmail: {
    send: (address: string) => request<{ request_id: string; expires_in: number; resend_after: number }>("/api/auth/register/email/send", {
      method: "POST", body: JSON.stringify({ address }),
    }),
    verify: (requestId: string, code: string) => request<{ grant: string }>("/api/auth/register/email/verify", {
      method: "POST", body: JSON.stringify({ request_id: requestId, code }),
    }),
  },
  securityEmail: {
    state: () => request<{ ready: boolean; bound: boolean; masked_email: string | null }>("/api/auth/security-email"),
    send: (purpose: "bind_email" | "change_email_old" | "change_email_new", flow: string, address?: string) =>
      request<{ request_id: string; flow: string; expires_in: number; resend_after: number }>("/api/auth/email/code/send", {
        method: "POST", body: JSON.stringify({ purpose, flow, address }),
      }),
    verify: (requestId: string, code: string) =>
      request<{ grant: string }>("/api/auth/email/code/verify", {
        method: "POST", body: JSON.stringify({ request_id: requestId, code }),
      }),
    bind: (grant: string) => request<{ ready: boolean; bound: boolean; masked_email: string | null }>("/api/auth/security-email/bind", {
      method: "POST", body: JSON.stringify({ grant }),
    }),
    change: (oldGrant: string, newGrant: string) =>
      request<{ ready: boolean; bound: boolean; masked_email: string | null }>("/api/auth/security-email/change", {
        method: "POST", body: JSON.stringify({ old_grant: oldGrant, new_grant: newGrant }),
      }),
  },
  // ---------- 账号自助 ----------
  // 三个都返回新的 MeOut，调用方拿到直接 set 进登录态即可，不用再拉一次 /me。
  // 注意**不带尾斜杠**：新端点统一规矩（见后端 main.py 的 normalize_api_slash）。
  /** 改昵称 / 选内置头像。不传的字段保持不变 */
  updateProfile: (body: { nickname?: string; avatar?: string }) =>
    request<MeOut>("/api/auth/profile", {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  /**
   * 改密码。后端会让**其它设备**的会话立即失效（令牌水位），当前这台会重签 Cookie。
   * 所以调用成功后不需要重新登录，但要提示用户"别的设备要重新登录"。
   */
  changePassword: (oldPassword: string, newPassword: string) =>
    request<MeOut>("/api/auth/password", {
      method: "POST",
      body: JSON.stringify({ old_password: oldPassword, new_password: newPassword }),
    }),
  /**
   * 上传头像。传上来的应该是**已经压过**的图（`lib/imageCompress.ts`），
   * 后端仍然会按 5MB / 4000px / 192×192 三层重新校验一遍 —— 前端压缩是省流量，
   * 不是安全边界。
   *
   * ★ 这里必须把 request 默认的 `Content-Type: application/json` 覆盖成空：
   *   multipart 的 boundary 只能由浏览器自己生成，手写一个会导致后端解析失败
   *   （表现为 FastAPI 报 422 "field required"，看起来像少传了文件）。
   */
  uploadAvatar: (blob: Blob, filename = "avatar.jpg") => {
    const fd = new FormData();
    fd.append("file", blob, filename);
    return request<MeOut>("/api/auth/avatar", {
      method: "POST",
      body: fd,
      headers: {},
    });
  },

  /** 改登录名。要验密码，且后端限制总次数 */
  changeUsername: (password: string, newUsername: string) =>
    request<MeOut>("/api/auth/username", {
      method: "POST",
      body: JSON.stringify({ password, new_username: newUsername }),
    }),

  // ---------- 用量与反馈看板 ----------
  usageSummary: () => request<UsageSummary>("/api/usage/summary"),

  // ---------- 用户反馈（DeepSeek 式：分类按钮 + 一段话）----------
  // 与下面的 admin.* 分开：这个走 /api/user-feedback（登录即可、只看自己的），
  // admin.* 走 /api/admin（非管理员后端返回 404，伪装成接口不存在）
  feedbackDict: () => request<FeedbackDict>("/api/user-feedback/dict"),
  submitFeedback: (
    body: { category: string; content: string; contact?: string; page?: string },
    photos: File[] = [],
  ) => {
    if (!photos.length) {
      return request<{ ok: boolean; id: number }>("/api/user-feedback/", {
        method: "POST",
        body: JSON.stringify(body),
      });
    }
    const form = new FormData();
    for (const [key, value] of Object.entries(body)) form.append(key, value);
    for (const photo of photos) form.append("photos", photo);
    return request<{ ok: boolean; id: number }>("/api/user-feedback/with-photos", {
      method: "POST",
      headers: {},
      body: form,
    });
  },
  myFeedback: (limit = 20, offset = 0) =>
    request<MyFeedbackResp>(`/api/user-feedback/mine?limit=${limit}&offset=${offset}`),
  /** 在**我这一条**反馈下面补一句话（后端校验归属，越权返回 404） */
  replyMyFeedback: (fid: number, text: string) =>
    request<{ ok: boolean; item: UserFeedbackItem }>(`/api/user-feedback/${fid}/reply`, {
      method: "POST",
      body: JSON.stringify({ text }),
    }),

  /** 我的反馈全会话流（左列表 + 右对话，2026-11-20）。
   *  items = 每条一行；messages = 全局时间序（顺序由后端给，前端别重排）。 */
  myFeedbackThread: () => request<MyFeedbackThreadResp>("/api/user-feedback/thread"),

  /** 我有没有"新回音"（首页提示条 + 入口红点用的轻接口，2026-11-20）。
   *  ★ 刻意只回摘要：首页每次加载都调它，不该顺带拉回复正文。 */
  feedbackUnread: () => request<FeedbackUnreadResp>("/api/user-feedback/unread"),

  /** 标记已读。fid=0 表示全部（打开"我的反馈"列表时用）。 */
  markFeedbackRead: (fid = 0) =>
    request<{ ok: boolean; updated: number }>("/api/user-feedback/read", {
      method: "POST",
      body: JSON.stringify({ fid }),
    }),

  // ---------- 开发者数据看板（仅管理员）----------
  admin: {
    overview: (days = 7) => request<DashboardOverview>(`/api/admin/overview?days=${days}`),
    apis: (days = 7, limit = 20, sort: "calls" | "slow" | "fail" = "calls") =>
      request<ApiRankResp>(`/api/admin/apis?days=${days}&limit=${limit}&sort=${sort}`),
    /** 失败明细 + 原因。分 需处理 / 可忽略 两栏，看板不用再去翻日志 */
    failures: (days = 7, limit = 20) =>
      request<FailuresResp>(`/api/admin/failures?days=${days}&limit=${limit}`),
    feedback: (status = "", limit = 20, offset = 0) =>
      request<AdminFeedbackResp>(
        `/api/admin/feedback?status=${encodeURIComponent(status)}&limit=${limit}&offset=${offset}`
      ),
    patchFeedback: (id: number, status: string) =>
      request<{ ok: boolean; status: string }>(`/api/admin/feedback/${id}`, {
        method: "PATCH",
        body: JSON.stringify({ status }),
      }),
    // 回复某条反馈。**单独一个 POST 而不是并进 patchFeedback**：
    // 改状态和"回一句话"是两件事，前者有流转表约束（会 409），后者没有。
    // 传空串 = 撤回回复。
    replyFeedback: (id: number, reply: string) =>
      request<{
        ok: boolean;
        reply: string;
        status: string;
        status_label: string;
        replied_at: number | null;
      }>(`/api/admin/feedback/${id}/reply`, {
        method: "POST",
        body: JSON.stringify({ reply }),
      }),
    dict: () => request<FeedbackDict>("/api/admin/dict"),
    /**
     * 会话列表（每个用户一条）。与 `feedback()` 并存：
     * 那个是按条的工单视图（导出用），这个是按人的对话视图（回复用）。
     */
    feedbackThreads: (status = "", limit = 60) =>
      request<FeedbackThreadsResp>(
        `/api/admin/feedback/threads?status=${encodeURIComponent(status)}&limit=${limit}`
      ),
    feedbackThread: (target: string) =>
      request<FeedbackThreadResp>(`/api/admin/feedback/thread/${encodeURIComponent(target)}`),
    /**
     * 在会话里回一句。挂在对方**最新一条**反馈下（后端 `reply_thread`），
     * 所以前端不需要传 fid —— 对话里看到的"最后一句"就是被回的那句。
     */
    /**
     * 在某个用户的会话里回一句。
     *
     * `fid` 指定挂到哪一条反馈下（2026-11-19 起每条反馈独立回复）；
     * 不传则挂最新一条 —— 老调用方仍然能跑，但后台新界面一律传 fid。
     */
    replyThread: (target: string, text: string, fid?: number) =>
      request<FeedbackThreadResp>(
        `/api/admin/feedback/thread/${encodeURIComponent(target)}/reply`,
        { method: "POST", body: JSON.stringify(fid ? { text, fid } : { text }) }
      ),
    feedbackStats: (days = 30) =>
      request<FeedbackStatsResp>(`/api/admin/feedback/stats?days=${days}`),
    /**
     * 一键导出反馈汇总（Word 附件），返回落地的文件名。
     *
     * `startDate`/`endDate` 都是 YYYY-MM-DD、含当天；都留空 = 全部。
     * 后端用业务时区解释日期，前端只负责把字符串带过去，不在浏览器里换算
     * （浏览器时区 ≠ 服务器业务时区，各算一次迟早对不上）。
     *
     * 为什么不用 `window.open(接口地址)`：未登录或非管理员时后端返回的是一段
     * JSON，window.open 会把它渲染成一个新标签页 —— 用户看到一屏乱码，
     * 以为下载坏了。走 fetch 才能把"没下载成功"变成一句人话。
     */
    exportFeedback: async (
      status = "",
      startDate = "",
      endDate = ""
    ): Promise<string> => {
      const qs = new URLSearchParams({ status });
      if (startDate) qs.set("start_date", startDate);
      if (endDate) qs.set("end_date", endDate);
      const res = await fetch(`/api/admin/feedback/export?${qs.toString()}`, {
        credentials: "include",
      });
      if (!res.ok) throw await httpError(res);
      const blob = await res.blob();
      // 文件名由后端给：中文名在 filename*（RFC 5987），ASCII 的 filename 是兜底。
      // ★ 走 fetch 时浏览器**不会**替我们应用 Content-Disposition，a.download
      //   叫什么全看这里。旧版只解析 filename，实测下载下来永远是 feedback.docx，
      //   跟界面上承诺的「11-18-11-19用户反馈」对不上（2026-11-19 修）。
      const cd = res.headers.get("Content-Disposition") || "";
      const ext = /filename\*=UTF-8''([^;]+)/i.exec(cd);
      let name = "feedback.docx";
      if (ext) {
        try {
          name = decodeURIComponent(ext[1].trim());
        } catch {
          // 编码损坏就留兜底名，不把 %E5... 这种原样扔给管理员
        }
      } else {
        const m = /filename="([^"]+)"/.exec(cd);
        if (m) name = m[1];
      }
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = name;
      document.body.appendChild(a);
      a.click();
      a.remove();
      // 立刻 revoke 会让 Safari 偶尔拿到空文件，延后一拍再释放
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      return name;
    },
    /**
     * 真实用户使用数据（排除内部/测试账号）。
     *
     * 单独一个端点而不是给 overview 加 `real=1`：两者分母不同，
     * 一个开关会让人以为"筛掉了数据"，实际是换了统计对象。
     */
    realUsers: (days = 7, limit = 20) =>
      request<RealUsersResp>(`/api/admin/real-users?days=${days}&limit=${limit}`),
    /** 标记 / 取消标记内部账号。后端 uid 不存在时 404（不确认存在性） */
    setUserInternal: (target: string, internal: boolean) =>
      request<{ ok: boolean; uid: string; internal: boolean }>(
        `/api/admin/users/${encodeURIComponent(target)}/internal`,
        { method: "POST", body: JSON.stringify({ internal }) }
      ),
  },

  // ---------- 模板广场 ----------
  templates: () =>
    request<{ templates: Template[]; recommended?: TemplateRecommend[] }>("/api/templates/"),
  applyTemplate: (id: string) =>
    request<ApplyTemplateResult>(`/api/templates/${id}/apply`, {
      method: "POST",
    }),

  // ---------- 用户兴趣标签（画像）----------
  //
  // 路径不带尾斜杠：后端路由是 ""/"/tags"，带斜杠会先吃一个 308。
  // saveTags 是覆盖式（PUT）：传什么就是最终选择，取消勾选靠"不传"表达。
  tagTaxonomy: () => request<TagTaxonomy>("/api/profile/tags"),
  myProfile: () => request<ProfileSnapshot>("/api/profile"),
  saveTags: (tags: string[]) =>
    request<ProfileSnapshot>("/api/profile/tags", {
      method: "PUT",
      body: JSON.stringify({ tags }),
    }),

  /* ==========================================================
     以下四组走 tryRequest：端点没上线时返回 null，由页面渲染
     「接口待上线」而不是抛错。契约见 types.ts 顶部说明。
     ========================================================== */

  // ---------- P4 每日委托 /api/delegate（7 端点）----------
  //
  // ⚠️ 路径**不带尾斜杠**（2026-10-14 实测确认）：
  //   GET /api/delegate  → 401（存在，只差登录）✅
  //   GET /api/delegate/ → 404（后端路由是 ""，不匹配）❌
  // 后端已把 5 处路由去掉尾斜杠、与项目其余 ~35 个端点统一，前端跟着统一。
  // 之前这里写的是带斜杠的版本 ⇒ 接口一上线列表就是空的（404 被 tryRequest 归一成 null
  // ⇒ 走「接口待上线」降级，看起来像后端没部署，实际是路径不对）。
  delegate: {
    list: () => tryRequest<unknown>("/api/delegate").then(unwrap<Delegate>("delegates")),
    create: (body: Record<string, unknown>) =>
      tryRequest<Delegate>("/api/delegate", { method: "POST", body: JSON.stringify(body) }),
    update: (id: string, body: Record<string, unknown>) =>
      tryRequest<Delegate>(`/api/delegate/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
    remove: (id: string) =>
      tryRequest<{ ok: boolean }>(`/api/delegate/${id}`, { method: "DELETE" }),
    runs: (id: string) =>
      tryRequest<unknown>(`/api/delegate/${id}/runs`).then(unwrap<DelegateRun>("items")),
    /**
     * dry_run=true = 只生成、不投递、不改 next_run_at。
     * 这是「先生成后确认」的落地：用户先看到内容，再决定投不投。
     * 生成内容在响应的 `content` 字段（此前这里按 text/output 取，永远是 undefined
     * ⇒ 预览弹层恒显示「后端未返回内容」）。
     */
    run: (id: string, dryRun: boolean) =>
      tryRequest<{ content?: string; delivered?: boolean }>(
        `/api/delegate/${id}/run${dryRun ? "?dry_run=true" : ""}`,
        { method: "POST" },
        { timeoutMs: 120000 }
      ),
  },

  // ---------- P5 每日总结 /api/report（3 端点）----------
  report: {
    today: () => tryRequest<DailyReport>("/api/report/today"),
    byDate: (date: string) => tryRequest<DailyReport>(`/api/report/${date}`),
    /** MVP 是同步生成（约 20–40 秒），前端要用「生成中」态兜住 */
    generate: (date?: string) =>
      tryRequest<DailyReport>("/api/report/generate", {
        method: "POST",
        body: JSON.stringify(date ? { date } : {}),
      }, { timeoutMs: 120000 }),
  },

  // ---------- 今日一屏 /api/today ----------
  //
  // 首屏「今天」那条的唯一数据源：打卡 / 四级计划 / 委托三件事压成一个请求。
  // 走 tryRequest 而不是 request：端点没部署时返回 null，首页就当"没有今天"
  // 整条不渲染 —— 比抛错让首页红一片好。（首屏是最不该出现报错的地方。）
  // 路径不带尾斜杠，与项目其余 ~62 个端点统一。
  today: () => tryRequest<TodaySnapshot>("/api/today"),

  // ---------- 推送 /api/push（4 端点）----------
  //
  // status 走 tryRequest：端点没部署时返回 null，前端就当"不支持推送"静默隐藏入口，
  // 而不是在首页弹一个红色的报错。subscribe / unsubscribe / test 是写操作，走 request。
  push: {
    status: () => tryRequest<PushStatus>("/api/push/status"),
    subscribe: (body: PushSubscribeBody) =>
      request<{ ok: boolean; devices: number }>("/api/push/subscribe", {
        method: "POST",
        body: JSON.stringify(body),
      }),
    unsubscribe: (endpoint: string) =>
      tryRequest<{ ok: boolean; removed: boolean; devices: number }>("/api/push/unsubscribe", {
        method: "POST",
        body: JSON.stringify({ endpoint }),
      }),
    test: () =>
      request<PushTestResult>("/api/push/test", {
        method: "POST",
        body: "{}",
      }, { timeoutMs: 30000 }),
    // 移除账号里的**另一台**设备（本机用自己的 unsubscribe，浏览器那边也要撤销）
    remove: (id: string) =>
      request<{ ok: boolean; removed: boolean; devices: number }>("/api/push/remove", {
        method: "POST",
        body: JSON.stringify({ id }),
      }),
  },

  // ---------- 邮件提醒 /api/mail（安卓唯一能收到的那条路）----------
  //
  // 语义是**兜底**：服务端只在推送一条都没送出去时才发信，所以这里没有
  // 「用邮件还是用通知」的选择，用户只管填地址。
  // 全部走 request 而不是 tryRequest：这几个动作都要给明确的失败原因
  // （地址格式、验证码错、今天发太多），静默返回 null 会让界面无法解释。
  mail: {
    get: () => tryRequest<MailState>("/api/mail"),
    start: (address: string) =>
      request<MailState & { expires_in: number }>("/api/mail", {
        method: "POST",
        body: JSON.stringify({ address }),
      }, { timeoutMs: 30000 }),
    verify: (code: string) =>
      request<MailState>("/api/mail/verify", {
        method: "POST",
        body: JSON.stringify({ code }),
      }),
    setEnabled: (enabled: boolean) =>
      request<MailState>("/api/mail", {
        method: "PATCH",
        body: JSON.stringify({ enabled }),
      }),
    remove: () => request<MailState>("/api/mail", { method: "DELETE" }),
  },

  // ---------- 提醒时刻 /api/remind（2 端点）----------
  //
  // 一个值同时决定 Web Push 的发送时刻和日历事件的起点，所以单独一组，
  // 不塞进 push 或 calendar —— 没用日历的人也有权改推送时间。
  // get 走 tryRequest：端点未部署时返回 null，设置页那一行整段不渲染。
  remind: {
    get: () => tryRequest<RemindPref>("/api/remind"),
    set: (hour: number, minute: number) =>
      request<RemindPref>("/api/remind", {
        method: "POST",
        body: JSON.stringify({ hour, minute }),
      }),
  },

  // ---------- 日历订阅 /api/calendar（4 端点）----------
  //
  // 现在前端只用课表那份。它是**安卓唯一还能到点响的路**：网页通知在国内
  // 走不通 FCM，而系统日历用本机定时，断网、关浏览器都不影响。
  // 走 tryRequest：端点没部署时返回 null，卡片整块不渲染，而不是亮一片红。
  calendar: {
    link: () => tryRequest<CalendarLink>("/api/calendar/link"),
  },

  // ---------- 上课提醒 /api/course-reminder（2 端点）----------
  //
  // 和上面那份日历文件并存，不是替换：iOS 装到主屏后能收到系统通知，
  // 走这条真正的定时提醒；安卓的网页通知在国内走不通，继续用日历。
  // 平台由前端判断（`lib/pwa.ts::detectPlatform`）—— 后端从 UA 猜
  // 「iPhone 还是 iPad」容易误伤，而 iPadOS 的 UA 写着 Macintosh。
  courseReminder: {
    get: () => tryRequest<CourseReminderState>("/api/course-reminder"),
    set: (patch: { enabled?: boolean; lead_minutes?: number }) =>
      request<CourseReminderState>("/api/course-reminder", {
        method: "PUT",
        body: JSON.stringify(patch),
      }),
  },

  // ---------- 提醒中心 /api/reminders（12 端点）----------
  //
  // 与上面 `remind` 的边界：那条只管「每日回顾这一个时刻」（老契约，日历仍在读它）；
  // 一人 N 条、各有重复规则的通用提醒全在这里。两者共用 reminders 表里
  // source='system' 的那一行，所以改这里的系统那条，老接口读到的时刻也跟着变。
  //
  // 读接口走 tryRequest：端点没部署时页面显示空态，而不是整页报错；
  // 写接口走 request：真失败要让用户看见，不能静默吞掉。
  reminders: {
    list: (scope: "today" | "week" | "all" | "paused" = "all") =>
      tryRequest<{ items: ReminderItem[]; scope: string; total: number }>(
        `/api/reminders?scope=${scope}`
      ),
    summary: () => tryRequest<ReminderSummary>("/api/reminders/summary"),
    sources: () =>
      tryRequest<{ sources: ReminderSource[]; selectable: ReminderSource[] }>(
        "/api/reminders/sources"
      ),
    /** 来源开关。返回里同时带 sources / selectable，切换后不必再拉一次 */
    setSource: (source: string, enabled: boolean) =>
      request<{ sources: ReminderSource[]; selectable: ReminderSource[] }>(
        "/api/reminders/sources",
        { method: "PUT", body: JSON.stringify({ source, enabled }) }
      ),
    prefs: () => tryRequest<ReminderPrefs>("/api/reminders/prefs"),
    savePrefs: (
      patch: Partial<Pick<ReminderPrefs, "quiet_start" | "quiet_end" | "daily_cap">>
    ) =>
      request<ReminderPrefs>("/api/reminders/prefs", {
        method: "PUT",
        body: JSON.stringify(patch),
      }),
    create: (body: ReminderDraft) =>
      request<ReminderItem>("/api/reminders", {
        method: "POST",
        body: JSON.stringify(body),
      }),
    patch: (id: string, body: ReminderPatchBody) =>
      request<ReminderItem>(`/api/reminders/${id}`, {
        method: "PATCH",
        body: JSON.stringify(body),
      }),
    remove: (id: string) =>
      request<{ ok: boolean; id: string }>(`/api/reminders/${id}`, { method: "DELETE" }),
    /** 稍后再说：只推这条的 next_fire_at，不改重复规则 */
    snooze: (id: string, minutes = 10) =>
      request<ReminderItem>(`/api/reminders/${id}/snooze`, {
        method: "POST",
        body: JSON.stringify({ minutes }),
      }),
    /** 「今天为什么没响」的第一现场 */
    fires: (id: string) =>
      tryRequest<{ items: ReminderFire[] }>(`/api/reminders/fires?reminder_id=${id}`),
    /**
     * 全部送达流水（新→旧）。
     *
     * 用来回答「今天到底响了几条」：`summary.today` 只看 `next_fire_at`，
     * 一条每天 08:00 的提醒响过之后 next_fire 就跳到明天了，今天这组立刻空掉。
     * 想显示「已响 / 已跳过」，只能回流水里捞当天那几条。
     */
    firesAll: (limit = 50) =>
      tryRequest<{ items: ReminderFire[] }>(`/api/reminders/fires?limit=${limit}`),
  },

  // ---------- 待办 /api/tasks（8 端点，2026-11-10）----------
  //
  // 与 reminders 的边界：**待办是「用户意图」，提醒是「投递规则」**。
  // 待办设了提醒时间时，后端在同一事务里建一条 source='task' 的 linked reminder，
  // 那条不进 /api/reminders 的列表（否则用户看到两条一样的「交高数作业」），
  // 也只能通过 /api/tasks 改 —— 这里不提供任何直接写 linked reminder 的方法。
  //
  // 读接口走 tryRequest：端点没上线时页面显示空态，而不是红一片。
  // 写接口走 request：真失败要让用户看见。
  tasks: {
    list: (scope: "today" | "upcoming" | "all" | "completed" = "today", limit = 100) =>
      tryRequest<{ items: Task[]; scope: string; total: number }>(
        `/api/tasks?scope=${scope}&limit=${limit}`
      ),
    summary: () => tryRequest<TaskSummary>("/api/tasks/summary"),
    create: (body: TaskDraft) =>
      request<Task>("/api/tasks", { method: "POST", body: JSON.stringify(body) }),
    /** 显式 `null` 能清空 due_at / remind_at（后端用 exclude_unset 收） */
    patch: (id: string, body: TaskPatch) =>
      request<Task>(`/api/tasks/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
    remove: (id: string) =>
      request<{ ok: boolean; id: string }>(`/api/tasks/${id}`, { method: "DELETE" }),
    complete: (id: string) =>
      request<Task>(`/api/tasks/${id}/complete`, { method: "POST", body: "{}" }),
    reopen: (id: string) =>
      request<Task>(`/api/tasks/${id}/reopen`, { method: "POST", body: "{}" }),
    /**
     * 一次写完整组新顺序（按数组顺序编号 10/20/30…），返回真正改动的条数。
     *
     * 只在传进来的 id 上写值 —— 组外那些行在别的 scope 里还有自己的顺序，
     * 后端不会替它们重新编号。
     */
    reorder: (ids: string[]) =>
      request<{ ok: boolean; changed: number }>("/api/tasks/reorder", {
        method: "POST",
        body: JSON.stringify({ ids }),
      }),
    /** 批量完成 / 重开 / 删除 / 改清单。`move` 必须带 `list_key`，否则 400 */
    bulk: (ids: string[], action: TaskBulkAction, list_key?: TaskListKey) =>
      request<{ ok: boolean; changed: number; action: string }>("/api/tasks/bulk", {
        method: "POST",
        body: JSON.stringify(list_key ? { ids, action, list_key } : { ids, action }),
      }),
  },

  // ---------- P6 打卡 /api/checkin（4 端点）----------
  //
  // 打卡语义 = 「那天有没有生成每日总结（status='ready'）」：数据全从 daily_reports 派生。
  // 端点**不带尾斜杠**（与项目 ~62 个端点统一，避免 308 黑洞）。
  // streak / history 走 tryRequest：端点未部署时返回 null，页面退回本地/演示数据；
  // generate / share 是写操作，走 request —— 真失败要让用户知道。
  checkin: {
    streak: () => tryRequest<CheckinStreak>("/api/checkin/streak"),
    /** 后端返回 { history: [...] }，这里直接解开成数组 */
    history: () =>
      tryRequest<{ history: CheckinHistoryItem[] }>("/api/checkin/history").then(
        (v) => (v ? v.history : null)
      ),
    /** 触发今日总结（同步，约 20–40 秒）；返回 {date, status, points} */
    generate: () =>
      request<{ date: string; status: string; points: number }>(
        "/api/checkin/generate",
        { method: "POST" },
        { timeoutMs: 120000 }
      ),
    /** 标记某天已分享（幂等 upsert） */
    share: (date: string) =>
      request<{ ok: boolean; date: string; shared: boolean }>("/api/checkin/share", {
        method: "POST",
        body: JSON.stringify({ date }),
      }),
  },

  // ---------- P7 设置：工具元数据 /api/agent/tools（2 端点）----------
  agent: {
    tools: () => tryRequest<unknown>("/api/agent/tools").then(unwrap<AgentTool>("items")),
  },

  // ---------- P7 设置：调度 /api/schedule（5 端点，2 个管理员）----------
  schedule: {
    health: () => tryRequest<ScheduleHealth>("/api/schedule/health"),
    jobs: () => tryRequest<unknown>("/api/schedule/jobs").then(unwrap<ScheduleJob>("jobs")),
    /** 全量执行历史（跨所有委托）。委托页的「执行历史」读它 —— 逐条去问 N 个委托要 N 次请求 */
    runs: () => tryRequest<unknown>("/api/schedule/runs").then(unwrap<DelegateRun>("items")),
    /** 仅管理员；非管理员 403 —— 页面据此只读展示 */
    runNow: (jobKey: string) =>
      tryRequest<{ ok: boolean }>("/api/schedule/run-now", {
        method: "POST",
        body: JSON.stringify({ job_key: jobKey }),
      }),
    retry: (runId: string) =>
      tryRequest<{ ok: boolean }>("/api/schedule/retry", {
        method: "POST",
        body: JSON.stringify({ run_id: runId }),
      }),
  },

  // ---------- P6 混合架构 /api/hybrid（12 端点）----------
  //
  // ⚠️ 后端截至 10-14 未推到任何远端分支，这一组是**照接口文档 v1 实现**的。
  //    全部走 tryRequest ⇒ 端点不存在时返回 null，页面自动退到演示数据。
  hybrid: {
    // 工作流定义 CRUD
    workflows: () => tryRequest<unknown>("/api/hybrid/workflows").then(unwrap<WorkflowRow>("items")),
    workflow: (id: string) => tryRequest<WorkflowRow>(`/api/hybrid/workflows/${id}`),
    createWorkflow: (body: WorkflowIn) =>
      tryRequest<WorkflowRow>("/api/hybrid/workflows", {
        method: "POST",
        body: JSON.stringify(body),
      }),
    /** ⚠️ 内置工作流（builtin=true）改删一律 404，界面要置灰而不是报错 */
    updateWorkflow: (id: string, body: WorkflowIn) =>
      tryRequest<WorkflowRow>(`/api/hybrid/workflows/${id}`, {
        method: "PUT",
        body: JSON.stringify(body),
      }),
    deleteWorkflow: (id: string) =>
      tryRequest<{ ok: boolean }>(`/api/hybrid/workflows/${id}`, { method: "DELETE" }),

    // 切换规则（系统默认 + 用户覆盖）
    /** ⚠️ 只返回 enabled=1 的规则；停用项会从列表消失，不是「显示成已停用」 */
    rules: () => tryRequest<unknown>("/api/hybrid/rules").then(unwrap<RuleRow>("items")),
    putRule: (name: string, body: RuleIn) =>
      tryRequest<{ ok: boolean }>(`/api/hybrid/rules/${name}`, {
        method: "PUT",
        body: JSON.stringify(body),
      }),
    /** 只能删用户覆盖；系统默认不可删（404） */
    deleteRule: (name: string) =>
      tryRequest<{ ok: boolean }>(`/api/hybrid/rules/${name}`, { method: "DELETE" }),

    // 执行记录与全链路日志
    /** limit 默认 20，上限 100 */
    runs: (limit = 20) =>
      tryRequest<unknown>(`/api/hybrid/runs?limit=${limit}`).then(unwrap<HybridRunRow>("items")),
    run: (runId: string) => tryRequest<HybridRunDetail>(`/api/hybrid/runs/${runId}`),
    /** limit 默认 500，上限 2000。刷新页面后靠它重建执行轨迹 */
    logs: (runId: string, limit = 500) =>
      tryRequest<unknown>(`/api/hybrid/runs/${runId}/logs?limit=${limit}`).then(
        unwrap<HybridLogRow>("items")
      ),
    /**
     * 人工接管。指令**不立即中断**：引擎在安全点（节点/事件边界）让出后才生效，
     * 随后会推一条 rule="manual" 的 mode_switch。
     * 409 = 任务已结束，界面据此提示「任务已结束，无需切换」而不是报错。
     */
    switchRun: (runId: string, action: "to_agent" | "to_workflow" | "terminate") =>
      tryRequest<{ ok: boolean }>(`/api/hybrid/runs/${runId}/switch`, {
        method: "POST",
        body: JSON.stringify({ action }),
      }),
  },
  /**
   * 一句话整理（v13 Phase B）。
   *
   * 只返回 proposal，**不写库** —— 勾选确认之后由页面逐条调 tasks.create /
   * reminders.create（Phase C）。所以这个调用失败时什么都不会脏，重试是安全的。
   *
   * 超时给到 45s：后端要排队 + 调一轮模型（本地实测 2–4s，高峰期更久）。
   * 用默认的 60s 也行，但 45s 能让"这次太久"早一点变成可重试的失败态，
   * 而不是让用户对着"正在整理…"发呆一分多钟。
   */
  capture: {
    parse: (text: string, nowMs?: number) =>
      request<CaptureParseResult>(
        "/api/capture/parse",
        {
          method: "POST",
          body: JSON.stringify(nowMs ? { text, now: Math.floor(nowMs / 1000) } : { text }),
        },
        { timeoutMs: 45000 }
      ),
    /** 语音输入接没接。没接就不渲染麦克风 —— 按钮摆在那儿、点下去弹"还没做"，
     *  比根本没有这个按钮更像半成品。
     *  `stream` 只表示支不支持**边说边出字**：它为 false 时麦克风照样要显示，
     *  内部退回一句话识别。把它当成语音总开关会让"少配一个 APPID"看起来像坏了。 */
    capabilities: () => request<{ voice: boolean; stream: boolean }>("/api/capture/capabilities"),
    /** 点附件预览正文：临时解析，不写资料库。图片不走这里（直接用 blob URL 放大）。 */
    previewAttachment: (file: File) => {
      const form = new FormData();
      form.append("file", file, file.name);
      return request<AttachmentPreviewData>(
        "/api/capture/preview",
        // FormData 的 Content-Type 必须留给浏览器加 boundary
        { method: "POST", body: form, headers: {} },
        { timeoutMs: 30000 }
      );
    },
    transcribe: (wav: Blob) => {
      const form = new FormData();
      form.append("file", wav, "voice.wav");
      return request<{ text: string }>(
        "/api/capture/transcribe",
        // headers 传空对象覆盖默认的 application/json：FormData 的 Content-Type
        // 必须留给浏览器加 boundary，手写会导致后端收不到文件
        { method: "POST", body: form, headers: {} },
        { timeoutMs: 30000 }
      );
    },
  },
};

/**
 * 把列表响应统一成数组。**认三种壳层**，页面侧不用各写一遍：
 *   1. 裸数组 `[...]`
 *   2. `{ [key]: [...] }`          —— 传 primary，如 `{items:[...]}` / `{delegates:[...]}`
 *   3. `{ items: [...] }` 兜底    —— 传 "items" 时额外认 `{runs:[...]}` / `{tools:[...]}`
 *
 * ⚠️ 为什么要第 3 条：后端这三个端点（/api/schedule/runs、/api/agent/tools、
 * /api/delegate/{id}/runs）实际都返回 `{"items":[...],"next_cursor":...}`，
 * 而当时我按直觉写成了各自的资源名（runs / tools）。契约联调前这层差异不致命
 * （页面有演示数据兜底），但**后端一上线就会静默变成空列表**——
 * 「不报错、只是永远空着」是最难查的一类问题。
 * 与其赌后端用哪个 key，不如这里多认几个候选。
 */
function unwrap<T>(key: string) {
  return (v: unknown): T[] | null => {
    if (v === null || v === undefined) return null;
    if (Array.isArray(v)) return v as T[];
    const rec = v as Record<string, unknown>;
    const primary = rec[key];
    if (Array.isArray(primary)) return primary as T[];
    // 兜底：任何值为数组的字段都认（只认一层，避免把分页元信息当数据）
    for (const k of Object.keys(rec)) {
      if (k === "next_cursor" || k === "total") continue;
      const val = rec[k];
      if (Array.isArray(val)) return val as T[];
    }
    return [];
  };
}
