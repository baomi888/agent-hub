"use client";

// 会话域：会话列表 CRUD、当前会话消息加载、整轮删除、首屏加载/重试
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { uid } from "@/lib/id";
import { stripPlanHint } from "@/components/ChatArea";
import type { Conversation, PracticePart, WebSource } from "@/lib/types";
import type { ChatAttachment, UiMessage } from "@/components/chat/types";
import type { ShowToast } from "./useToast";

/**
 * 后端 messages.status（2026-11 新增，配合"空壳先行"的流式落库）：
 *   done        正常结束，普通消息
 *   interrupted 生成到一半断了（断连 / 用户停止 / 进程重启），正文只有前半截
 *               → 复用现有的 `stopped` 标记，气泡上挂"已停止生成"
 *   streaming   另一台设备正在生成这一条。**整条跳过**：自己这一路已经有
 *               本地占位气泡，而对方那条正文还在变，渲染出来会是一个
 *               不断跳动的半截回答，看着像"回答坏了"
 */

/** 后端 batch-delete 单次最多接受 200 个 id（api/sessions.py 的 Field 上限） */
const BATCH_DELETE_MAX = 200;

/**
 * 后端 messages.attachments → 前端 ChatAttachment。
 *
 * ★ 2026-12-02：修「退出再进 / 换设备 后图片消失」。后端现在会把附件元数据
 * 跟着消息一起返回（{name, type, size, path, index}），这里拼成可渲染的形态。
 *
 * 没有 url 的老消息（attachments 为 []）不会走到这里 —— 它们在库里就是空的，
 * 界面上什么都不显示，不报错。
 */
function toUiAttachments(raw: unknown): ChatAttachment[] | undefined {
  if (!Array.isArray(raw) || raw.length === 0) return undefined;
  const out: ChatAttachment[] = [];
  raw.forEach((a, i) => {
    if (!a || typeof a !== "object") return;
    const rec = a as Record<string, unknown>;
    const name = typeof rec.name === "string" ? rec.name : "";
    const type = typeof rec.type === "string" ? rec.type : "";
    if (!name) return;
    out.push({
      id: `${i}-${name}`,
      name,
      type,
      size: typeof rec.size === "number" ? rec.size : 0,
      // 后端存的是绝对路径（data/chat_uploads/xxx.jpg），URL 只要最后一段文件名。
      // 2026-12-02 新增 GET /api/chat/uploads/{name}，带归属校验。
      url:
        typeof rec.path === "string" && rec.path
          ? `/api/chat/uploads/${encodeURIComponent(String(rec.path).replace(/^.*[\\/]/, ""))}`
          : "",
    });
  });
  return out.length ? out : undefined;
}

function toUi(
  role: string,
  content: string,
  refs?: string,
  dbId?: number,
  webSources?: WebSource[],
  status?: string,
  parts?: PracticePart[],
  attachments?: unknown,
): UiMessage | null {
  if (role === "system") return null;
  if (status === "streaming" && !parts?.length) return null;
  return {
    id: uid(),
    role: role === "user" ? "user" : "assistant",
    content: stripPlanHint(content),
    refs,
    dbId,
    parts,
    webSources: webSources?.length ? webSources : undefined,
    attachments: toUiAttachments(attachments),
    ...(status === "interrupted" ? { stopped: true } : {}),
  };
}

function toUiList(
  messages: {
    role: string;
    content: string;
    refs?: string;
    id?: number;
    web_sources?: WebSource[];
    status?: string;
    parts?: PracticePart[];
    attachments?: unknown;
  }[],
) {
  return messages
    .map((m) =>
      toUi(m.role, m.content, m.refs, m.id, m.web_sources, m.status, m.parts, m.attachments),
    )
    .filter(Boolean) as UiMessage[];
}

/** 把「还在等我决定的建库建议」挂回它对应的那条回答上。
 *
 * 为什么必须做：建议卡不是历史内容，但**那条待确认的记录是真实存在的**
 * （后端 kb_proposals 里一条 pending，带 72 小时有效期）。刷新之后如果只在内存里
 * 丢掉卡片，用户会遇到两件说不通的事：① 刚才那张"要不要建库"的卡凭空消失了；
 * ② 10 分钟内再问同一个会话，因为冷却判定还能看到那条 pending，**不会再出新的建议**
 * —— 功能看起来就是坏的。
 *
 * 挂错人比不挂更糟，所以严格按 `answer_message_id` 对号；那条回答要是被删了
 * （用户删掉了整轮对话）就对不上，宁可不显示。
 */
async function attachProposal(sid: string, list: UiMessage[]): Promise<UiMessage[]> {
  try {
    const res = await api.getPendingKbProposal(sid);
    const p = res?.proposal;
    if (!p || p.status !== "pending") return list;
    const mid = Number(p.answer_message_id || 0);
    if (!mid) return list;
    const idx = list.findIndex((m) => m.dbId === mid);
    if (idx < 0) return list;
    const next = list.slice();
    next[idx] = { ...next[idx], proposal: p };
    return next;
  } catch {
    // 恢复失败绝不能连累看历史消息：这是锦上添花的一条请求
    return list;
  }
}

export function useSessions(showToast: ShowToast) {
  const [sessions, setSessions] = useState<Conversation[]>([]);
  const [activeSid, setActiveSid] = useState<string | null>(null);
  const [messages, setMessages] = useState<UiMessage[]>([]);
  // 首屏会话列表还没回来：侧栏渲染骨架，避免先闪一下"还没有会话"
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  /** 当前会话 id 的影子：批量删除是异步的，await 回来时 activeSid 可能已经换了人 */
  const activeSidRef = useRef<string | null>(null);
  /** 还有没有更早的历史（详情接口回的 has_more）。长会话只回最近 30 轮，
      没有这个标记前端就只能瞎猜「加载更早」要不要显示 */
  const [hasMore, setHasMore] = useState(false);
  const [loadingEarlier, setLoadingEarlier] = useState(false);
  /** messages 的影子：加载更早要在 await 之前读「当前第一条」，
      直接进 deps 会让这个回调每次渲染都换引用 */
  const messagesRef = useRef<UiMessage[]>([]);
  const loadingEarlierRef = useRef(false);

  const refreshSessions = useCallback(async () => {
    try {
      const { sessions: list } = await api.listSessions();
      setSessions(list);
    } catch (e) {
      console.error(e);
      // 同文件里 rename / delete 失败都会 toast，只有这里静默：
      // 改完名刷新失败，侧栏还显示旧名，用户会以为改名没生效。
      showToast("error", "会话列表刷新失败，请稍后重试");
    }
  }, [showToast]);

  // 初始化：拉会话列表（与知识库/defaults 的请求由各自 hook 并发发起）
  useEffect(() => {
    let alive = true;
    (async () => {
      const s = await api.listSessions().catch(() => null);
      if (!alive) return;
      if (s) setSessions(s.sessions);
      setLoadError(s ? null : "会话列表加载失败");
      setLoading(false);
      // 自动落进最近一个会话。少了这一步 activeSid 会一直是 null，
      // 而「绑定资料库」这类按会话生效的操作会静默失败——点了没反应，
      // 用户只会以为那个勾选框是坏的（10-04 实测：不点会话直接勾，一个请求都不发）。
      const recent = s?.sessions?.[0];
      if (!recent) return;
      setActiveSid(recent.id);
      try {
        const detail = await api.getSession(recent.id);
        if (!alive) return;
        const base = toUiList(detail.messages);
        setMessages(base);
        setHasMore(Boolean(detail.has_more));
        // 建议卡要等消息落地之后才知道挂哪条，所以先显示消息、再补挂
        void attachProposal(recent.id, base).then((next) => {
          if (!alive || next === base) return;
          setMessages((prev) => (prev === base ? next : prev));
        });
      } catch (e) {
        console.error(e);
        if (alive) showToast("error", "会话历史加载失败，请稍后重试");
      }
    })();
    return () => {
      alive = false;
    };
  }, [showToast]);

  // 新建会话
  const createSession = async () => {
    try {
      const conv = await api.createSession();
      setSessions((prev) => [conv, ...prev]);
      setActiveSid(conv.id);
      setMessages([]);
    } catch {
      showToast("error", "新建会话失败，请稍后重试");
    }
  };

  // 选择会话并加载历史
  const selectSession = async (sid: string) => {
    setActiveSid(sid);
    setMessages([]);
    // 换会话先关掉「加载更早」：留着上一段会话的按钮，点了会翻到别的对话里去
    setHasMore(false);
    try {
      const detail = await api.getSession(sid);
      const base = toUiList(detail.messages);
      setMessages(base);
      setHasMore(Boolean(detail.has_more));
      // 切回一个还有待确认建议的会话时，卡片要跟着回来（见 attachProposal 的注释）。
      // 用 `prev === base` 做守卫：这期间用户可能已经发了新消息，
      // 那就不能再拿旧的 base 覆盖回去。
      void attachProposal(sid, base).then((next) => {
        if (next === base) return;
        setMessages((prev) => (prev === base ? next : prev));
      });
    } catch (e) {
      console.error(e);
      // 历史加载失败时主区是空的，不说一声用户只会以为这个会话本来就没聊过
      showToast("error", "会话历史加载失败，请稍后重试");
    }
  };

  const renameSession = async (sid: string, title: string) => {
    try {
      await api.renameSession(sid, title);
      setSessions((prev) => prev.map((c) => (c.id === sid ? { ...c, title } : c)));
    } catch {
      showToast("error", "重命名失败，请稍后重试");
    }
  };

  /** 置顶 / 取消置顶：先改本地再发请求，失败了回滚并说明，避免点了像没反应 */
  const togglePin = async (sid: string, pinned: boolean) => {
    const prev = sessions.find((c) => c.id === sid);
    if (!prev || prev.pinned === pinned) return;
    setSessions((list) => list.map((c) => (c.id === sid ? { ...c, pinned } : c)));
    try {
      const conv = await api.pinSession(sid, pinned);
      // 后端是唯一排序口径；回填结果保证 pinned / updated_at 与它一致
      setSessions((list) => list.map((c) => (c.id === sid ? conv : c)));
      showToast("success", pinned ? "已置顶会话" : "已取消置顶");
    } catch (e) {
      console.error(e);
      setSessions((list) => list.map((c) => (c.id === sid ? prev : c)));
      showToast("error", pinned ? "置顶失败，请稍后重试" : "取消置顶失败，请稍后重试");
    }
  };

  const deleteSession = async (sid: string) => {
    try {
      await api.deleteSession(sid);
      setSessions((prev) => prev.filter((c) => c.id !== sid));
      if (activeSid === sid) {
        setActiveSid(null);
        setMessages([]);
      }
    } catch {
      showToast("error", "删除失败，请稍后重试");
    }
  };

  /** 删除某条消息及其所在的一轮对话（user + 后续连续 assistant） */
  const deleteTurn = async (msgDbId: number) => {
    if (!activeSid || !msgDbId) return;
    try {
      const r = await api.deleteMessageTurn(activeSid, msgDbId);
      if (r.ok) {
        // 重新拉取最新消息列表，保证前端与后端一致
        const detail = await api.getSession(activeSid);
        setMessages(toUiList(detail.messages));
        setHasMore(Boolean(detail.has_more));
      }
    } catch {
      showToast("error", "删除失败，请稍后重试");
    }
  };

  /** 按 id 重新拉一遍消息（批量删除后同步界面）。
   *
   * 用 ref 判断"还是不是同一个会话"：await 期间用户可能已切走，
   * 这时把旧会话的消息写进 messages，屏幕上会出现两个对话拼在一起。
   */
  const reloadMessages = useCallback(async (sid: string) => {
    try {
      const detail = await api.getSession(sid);
      if (activeSidRef.current !== sid) return;
      const base = toUiList(detail.messages);
      setMessages(base);
      setHasMore(Boolean(detail.has_more));
      void attachProposal(sid, base).then((next) => {
        if (next === base) return;
        if (activeSidRef.current !== sid) return;
        setMessages((prev) => (prev === base ? next : prev));
      });
    } catch {
      // 拉取失败不额外弹 toast：调用方（批量删除）已经在说"正在刷新"
    }
  }, []);

  /** 批量删除多轮对话，返回实际删掉的**消息**条数；失败返回 null。
   *
   * 返回条数而不是布尔：一轮是"一问一答"，用户选了 3 轮却听到"已删除 3 条"，
   * 会以为有两轮没删掉。所以界面上说的是消息条数，或者干脆只说"已删除"。
   */
  const deleteTurns = async (msgDbIds: number[]): Promise<number | null> => {
    const sid = activeSidRef.current;
    if (!sid) return null;
    const ids = Array.from(new Set(msgDbIds.filter((x) => Number.isFinite(x) && x > 0)));
    if (!ids.length) return null;

    let deleted = 0;
    try {
      // 后端单次上限 200：超出就分片，别让"选了 260 条"直接 422
      for (let i = 0; i < ids.length; i += BATCH_DELETE_MAX) {
        const chunk = ids.slice(i, i + BATCH_DELETE_MAX);
        const r = await api.deleteMessageTurns(sid, chunk);
        deleted += Number(r.deleted) || 0;
      }
    } catch {
      // 失败也要把列表拉回真实状态：全有或全无保证了"这一片一条没删"，
      // 但分片时前面几片可能已经成功，界面不刷新就会显示已经删掉的轮次
      showToast("error", "删除未完成，正在刷新对话列表");
      await reloadMessages(sid);
      return null;
    }

    await reloadMessages(sid);
    return deleted;
  };

  // activeSid 的影子必须跟着状态走，否则 deleteTurns / reloadMessages 里读到的
  // 永远是挂载时那一个（ref 初始化后不会自己更新）
  useEffect(() => {
    activeSidRef.current = activeSid;
  }, [activeSid]);

  useEffect(() => {
    messagesRef.current = messages;
  }, [messages]);

  /** 往前加载一页更早的历史（「加载更早」）。
   *
   * 游标是当前第一条**已落库**的消息 id：本地乐观插入的行没有 dbId，
   * 拿它当游标会让后端从错误的位置往前翻。await 回来若已切走会话就整页丢弃，
   * 否则旧会话的历史会被拼到新会话头上。
   */
  const loadEarlier = useCallback(async (): Promise<void> => {
    const sid = activeSidRef.current;
    if (!sid || loadingEarlierRef.current) return;
    loadingEarlierRef.current = true;
    setLoadingEarlier(true);
    try {
      const first = messagesRef.current.find((m) => typeof m.dbId === "number");
      const res = await api.getMessages(sid, first?.dbId);
      if (activeSidRef.current !== sid) return;
      const older = toUiList(res.messages);
      if (older.length) setMessages((prev) => [...older, ...prev]);
      setHasMore(Boolean(res.has_more));
    } catch {
      // 加载失败保留现有内容，只说明一声：直接清空会让用户以为记录没了
      showToast("error", "更早的对话加载失败，请稍后重试");
    } finally {
      loadingEarlierRef.current = false;
      setLoadingEarlier(false);
    }
  }, [showToast]);

  // 列表有内容但还没选中任何会话时，自动落进最近一个。
  // 覆盖的是 init effect 管不到的场景：登录门后面请求被 401 挡掉，
  // 登录成功后补拉的列表如果不选一个，activeSid 就一直是 null，
  // 「绑定知识库」这类按会话生效的操作又会变成"点了没反应"（10-04 的老坑）。
  useEffect(() => {
    if (activeSid || !sessions.length) return;
    // 推迟到下一个宏任务：effect 体里同步 setState 会被判成级联渲染
    const t = window.setTimeout(() => void selectSession(sessions[0].id), 0);
    return () => window.clearTimeout(t);
    // selectSession 每次渲染都是新引用，进 deps 会让这个 effect 反复触发
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessions, activeSid]);

  // 首屏加载失败后手动重试：清掉错误态并重新拉一次
  const reloadSessions = useCallback(async () => {
    setLoadError(null);
    try {
      const { sessions: list } = await api.listSessions();
      setSessions(list);
    } catch {
      setLoadError("会话列表加载失败");
    }
  }, []);

  return {
    sessions,
    setSessions,
    activeSid,
    setActiveSid,
    messages,
    setMessages,
    loading,
    loadError,
    refreshSessions,
    createSession,
    selectSession,
    renameSession,
    togglePin,
    deleteSession,
    deleteTurn,
    deleteTurns,
    hasMore,
    loadingEarlier,
    loadEarlier,
    reloadSessions,
  };
}
