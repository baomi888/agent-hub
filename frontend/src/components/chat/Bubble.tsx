"use client";

// 消息气泡：用户气泡 + AI 回答（工具调用条 / 计划卡 / 引用溯源 / 操作条）
// memo 优化：流式回答时每个 token 都会更新 messages 数组，
// 已完成的旧消息对象引用不变，跳过重渲染，避免长对话越答越卡
import { memo, useEffect, useMemo, useRef, useState } from "react";
import type { ChatAttachment, UiMessage } from "./types";
import { TOOL_META, toolLabel } from "./constants";
import { parseRefs, renderContent, renderMarkdown } from "./content";
import { stripPhantomCitations } from "@/lib/citations";
import { quoteForRef } from "@/lib/quoteMatch";
import { MAP_PENDING_HINT, mkExtract, mkStrip, stripMapJson } from "@/lib/mindmapJson";
import CornIcon from "../CornIcon";
import PlanCard, { detectPlanTopic, isPlanRequest, parsePlan } from "./plan";
import { HybridTraceView } from "@/components/HybridTrace";
import WebSources from "./WebSources";
import KbProposalCard from "./KbProposalCard";
import ApprovalCard from "./ApprovalCard";
import type { IssuedApproval, ToolApprovalRequest, ToolEvent, WebSource } from "@/lib/types";
import { useCopy } from "@/lib/useCopy";
import HubMark from "./HubMark";
import SourcePreview from "./SourcePreview";
import { BlocksTrace } from "./BlocksTrace";
import MindMapView, { type MapNode } from "./MindMapView";
import MapAspectAsk from "./MapAspectAsk";
import { stripLegacyBlocks } from "./legacyBlocks";
import PracticeCard from "./PracticeCard";
import GGBFigureCard, { stripGgbCards } from "./GGBFigureCard";
import QuestionNav, { parseQuestionSections } from "./QuestionNav";
import { QuestionPager, QuestionSwap, splitQuestionMarkdown, type QuestionViewMode } from "./QuestionNav";
import type { KbInfo, PracticeAttempt } from "@/lib/types";

/** 多题回答的阅读方式偏好：用户手动切过就连排/单题一直按他的来 */
const QMODE_KEY = "baomi.qmode";

/**
 * 后端会把一次工具调用拆成两帧 SSE `tool`：调用帧带 input、结果帧带 output
 * （见 api/chat.py 的 ggb agent 分支与 orchestrator 的 tool_call 事件）。
 * 展示时把相邻同名的一对并成一条记录：否则一次作图会显示「共 2 次」，
 * 展开后也是同一工具的两张半截卡片。
 */
function mergeToolFrames(calls: ToolEvent[]): ToolEvent[] {
  const rows: ToolEvent[] = [];
  for (const c of calls) {
    const prev = rows[rows.length - 1];
    if (
      prev &&
      prev.name === c.name &&
      c.input === undefined &&
      c.output !== undefined &&
      prev.output === undefined
    ) {
      rows[rows.length - 1] = { ...prev, output: c.output };
    } else {
      rows.push({ ...c });
    }
  }
  return rows;
}

/** 工具明细里把 ggb_draw 的 dict 入参 / 内部标记翻成人话（只影响展示） */
function friendlyToolInput(name: string, raw: string): string {
  if (name !== "ggb_draw") return raw;
  const m = /['"]question['"]\s*:\s*(['"])([\s\S]*?)\1/.exec(raw);
  if (m && m[2].trim()) return `作图要求：${m[2].trim()}`;
  return raw.replace(/^\{|\}$/g, "").replace(/['"]/g, "");
}

function friendlyToolOutput(name: string, raw: string): string {
  if (name !== "ggb_draw") return raw;
  if (raw.startsWith("[GGB_TASK_CREATED]")) return "已创建画图任务，卡片开始作图";
  if (raw.startsWith("[GGB_TASK_DENIED]")) return "当前账号没有动态画图权限";
  if (raw.startsWith("[GGB_TASK_ERROR]")) return "作图任务创建失败";
  return raw;
}

const Bubble = memo(function Bubble({
  m,
  userQuestion,
  onCopy,
  onForward,
  onRetry,
  onCopyFail,
  onFeedback,
  onPreviewFile,
  onPreviewAttachment,
  onDeleteTurn,
  onEditTurn,
  editDisabled = false,
  onSediment,
  onKbSaved,
  onProposalSettle,
  onApproveTool,
  practice,
  /**
   * 这是不是当前会话最后一条助手回答。
   * 长回答折叠只作用于**历史**：用户刚问完、正盯着看的答案不能自己缩回去。
   * 页面层按 messages 下标传，刷新后最后一条同样不折（正文完整可读）。
   */
  isLast,
}: {
  m: UiMessage;
  userQuestion?: string;
  onCopy?: (text: string) => void;
  onForward?: (text: string) => void;
  onRetry?: (assistantId: string, question: string) => void;
  /** 剪贴板不可用等静默失败，交给上层出 toast */
  onCopyFail?: () => void;
  /** 赞/踩：按后端 messages 表的 id 落库，刷新后仍在（id 缺失时上层会静默跳过）。
   *  comment 是「踩」时可选的改进原因，留空则只记评分。 */
  onFeedback?: (msgDbId: number, rating: "up" | "down", comment?: string) => void;
  /** 打开该文件全文预览（未绑定资料库时不传，入口就不显示） */
  onPreviewFile?: (source: string, page?: number | null, text?: string | null, version?: string) => void;
  /** 点开用户消息里的附件预览（图片放大 / 文档抽正文） */
  onPreviewAttachment?: (a: ChatAttachment) => void;
  /** 删除该消息及其所在的一轮对话 */
  onDeleteTurn?: (msgDbId: number) => void;
  /** 编辑用户消息后重新发送：上层负责删掉这条及之后的旧对话，再用新文本提问 */
  onEditTurn?: (msgDbId: number, text: string) => Promise<boolean> | boolean;
  /** 正在生成回答 / 多选管理时禁止编辑（复制、删除不受影响） */
  editDisabled?: boolean;
  /**
   * 「存进资料库」：把这条消息里讲到的事收进知识库。
   *
   * ★ 只挂在**用户自己**的消息上，这是产品口径决定的（`kb/dialogue_import.py`
   *   默认只收 user 的话）。助手的长回答是按句生成的段落，整段进库既不可溯源
   *   也会把 top-k 占满；而用户说「负责的老陈工号 KX-3301」这种，才是资料。
   *   所以不做「存这条回答」，免得按钮承诺了后端给不了的东西。
   */
  /**
   * 打开「存进资料库」。
   *
   * 带 role 是因为两种消息的存法根本不同：用户的短句是「就这一句，
   * 原样存」；助手的回答是「一条里有好几节，每节单独成段」。
   * 弹层靠它决定显示单句还是分节列表。
   */
  onSediment?: (msgDbId: number, text: string, role: "user" | "assistant") => void;
  /** 建库建议卡确认成功后刷新资料库列表（否则侧栏还停在"还没有资料库"） */
  onKbSaved?: () => void;
  /**
   * ★ 2026-12-06 D3：某条建库建议已定案，交给上层写回消息对象。
   * 不传的话卡片只是本地下沉 —— 组件重新挂载时它还会回来
   * （用户看到的就是"点了不用了，回来还在问"）。
   */
  onProposalSettle?: (messageId: string, status: "confirmed" | "dismissed" | "expired") => void;
  /**
   * 高风险工具确认卡点了「允许执行」、且已拿到 token。
   * 父级负责带 token 重发本轮提问——这条链路不能放在卡片里，
   * 因为重发要复用的是页面级的发送流程（会话、播放器、中止句柄全在那儿）。
   */
  onApproveTool?: (issued: IssuedApproval, req: ToolApprovalRequest) => void;
  practice?: { sessionId: string; kbs: KbInfo[]; disabled: boolean;
    onAttempt: (artifactId: string, attempt: PracticeAttempt) => void;
    onReview: (artifactId: string, attemptId: string) => Promise<void>;
    /** 「再来一组」：按上一组题材再出一组同类练习（2026-12-04 补上，
     *  之前 PracticeCard 声明了这个 props 但调用方从没传，按钮点了没反应）。 */
    onAgain?: () => void };
  isLast?: boolean;
}) {
  /**
   * 长回答折叠：**只折历史消息里的普通正文**。
   * 阈值 240 字是按实测定的 —— 手机首屏那两条「今日六级待办」各约 400 字，
   * 会被折到 6 行；而"好的""我查到了"这种短答不该多出一个按钮。
   * 状态放组件本地，不落 localStorage：展开与否是"这条我想读完"的当下决定，
   * 下次进来重新收起才不会让老会话越攒越长。
   */
  const [bodyOpen, setBodyOpen] = useState(false);
  // 一轮多题导航条：只读取正文容器里的 .md-h，不改 markdown 渲染器
  const qaBodyRef = useRef<HTMLDivElement | null>(null);
  // 整条 AI 消息的根节点：单题模式切换题目后把题号导航条滚回眼前用
  const qaMsgRef = useRef<HTMLDivElement | null>(null);
  // 切题后延时检查题号条是否在屏幕里的定时器（等高度过渡播完再决定）
  const qScrollTimer = useRef(0);
  // 多题阅读方式：null=还没选过（默认规则：单题，点了切换才连排）
  const [qPref, setQPref] = useState<QuestionViewMode | null>(null);
  // 单题模式当前显示的题号；null=取第一题
  const [qActive, setQActive] = useState<number | null>(null);
  useEffect(() => {
    try {
      const saved = window.localStorage.getItem(QMODE_KEY);
      if (saved === "long" || saved === "single") setQPref(saved);
    } catch {
      /* 无痕模式读不到本地偏好，按默认规则即可 */
    }
  }, []);
  const [feedback, setFeedback] = useState<"like" | "dislike" | null>(null);
  // 「踩」后展开的改进原因输入框：点踩即记一票，这里只收集可选的文字补充
  const [comment, setComment] = useState("");
  const [showComment, setShowComment] = useState(false);
  // 用户消息行内编辑：点「编辑」后气泡原地变输入区，改完按新文本重新发送
  const [editing, setEditing] = useState(false);
  const [editText, setEditText] = useState("");
  const [editBusy, setEditBusy] = useState(false);
  const editRef = useRef<HTMLTextAreaElement | null>(null);
  const { copied, copy } = useCopy();
  // 溯源展开状态：同一时刻只展开一条，避免长回答把页面撑得太长
  const [openSrc, setOpenSrc] = useState<number | null>(null);
  // 必须放在提前 return 之前，保证 hooks 调用顺序恒定
  const refItems = useMemo(() => parseRefs(m.refs), [m.refs]);
  const srcMap = useMemo(
    () => new Map((m.sources ?? []).map((s) => [s.id, s])),
    [m.sources]
  );

  // C2：导图比例。存在组件本地即可 —— 它只是"这张图怎么排"的显示偏好，
  // 不需要落库，也不需要跨组件共享（刷新后回默认横版，用户点一下就能换）。
  // 之所以不放上层 messages：那要求 ChatArea 拿到 setMessages，
  // 而它并不持有（状态在页面层），为一个显示偏好去穿三层不划算。
  const [chosenAspect, setChosenAspect] = useState<string | null>(null);

  const handleCopy = async () => {
    const ok = await copy(m.content);
    if (ok) {
      onCopy?.(m.content);
    } else {
      // 非 HTTPS / 无剪贴板权限时会走到这里，原来是完全静默的
      onCopyFail?.();
    }
  };

  // 踩后提交改进原因：投票已在点击时记录，这里只把 comment 覆盖写回同一条反馈
  const submitComment = () => {
    const text = comment.trim();
    if (m.dbId && text) onFeedback?.(m.dbId, "down", text);
    setShowComment(false);
  };

  // 行内编辑框高度跟着内容长，超过上限后内部滚动
  const resizeEditInput = () => {
    const el = editRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 220)}px`;
  };
  // 进入编辑态：焦点落到文字末尾，省得用户再点一次输入框
  useEffect(() => {
    if (!editing) return;
    const el = editRef.current;
    if (!el) return;
    el.focus();
    const end = el.value.length;
    el.setSelectionRange(end, end);
    resizeEditInput();
  }, [editing]);

  const beginEdit = () => {
    if (!m.dbId || !onEditTurn || editDisabled) return;
    setEditText(m.content);
    setEditing(true);
  };
  const cancelEdit = () => {
    if (editBusy) return;
    setEditing(false);
    setEditText("");
  };
  const submitEdit = async () => {
    const text = editText.trim();
    if (!m.dbId || !onEditTurn || !text || editBusy) return;
    setEditBusy(true);
    try {
      const ok = await onEditTurn(m.dbId, text);
      // 上层返回 false = 没删成或没发出：留在编辑态，别把用户刚改的字丢掉
      if (ok !== false) {
        setEditing(false);
        setEditText("");
      }
    } catch {
      /* 失败提示由上层 toast 负责 */
    } finally {
      setEditBusy(false);
    }
  };

  if (m.role === "user") {
    // 动作排的能力判断：复制只要正文；编辑要有 dbId 且上层接了重发链路；
    // 「存进资料库」仍是不少于 6 个字才出现（「好的」「继续」挂上去只是噪音）。
    const canCopy = m.content.trim().length > 0;
    const canEdit = !!m.dbId && !!onEditTurn;
    const canSave = !!m.dbId && !!onSediment && m.content.trim().length >= 6;
    const canDelete = !!m.dbId && !!onDeleteTurn;
    return (
      <div className="zs-user-message flex justify-end">
        {/* 手机上放到 85%：390 宽下 75% 只有 243px，一句 20 字的话要折两行，
            而同一屏的 AI 正文每行能放 19 字 —— 提问反而比回答更挤，看着错位。 */}
        <div className={"max-w-[85%] sm:max-w-[75%]" + (editing ? " msg-edit-host" : "")}>
          {m.attachments && m.attachments.length > 0 && (
            <div className="msg-attachments">
              {m.attachments.map((a) => {
                // 同 ChatArea：用户上传图动态 URL，next/image 收益为负。
                // eslint-disable-next-line @next/next/no-img-element
                const img = <img src={a.url} alt={a.name} className="msg-img" />;
                const file = (
                  <>
                    <svg viewBox="0 0 24 24" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round">
                      <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
                      <path d="M14 2v6h6" />
                      <path d="M8 13h8M8 17h5" />
                    </svg>
                    <span className="max-w-[180px] truncate">{a.name}</span>
                  </>
                );
                if (!onPreviewAttachment) {
                  return <div key={a.id} className={a.type.startsWith("image/") ? "msg-img-wrap" : "msg-file"}>
                    {a.type.startsWith("image/") ? img : file}
                  </div>;
                }
                return (
                  <button
                    key={a.id}
                    type="button"
                    className={a.type.startsWith("image/") ? "msg-img-btn" : "msg-file msg-file-btn"}
                    title={`预览：${a.name}`}
                    aria-label={`预览附件：${a.name}`}
                    onClick={() => onPreviewAttachment(a)}
                  >
                    {a.type.startsWith("image/") ? img : file}
                  </button>
                );
              })}
            </div>
          )}
          {editing ? (
            /* 行内编辑：气泡原地变输入区，改完「发送」按新文本重问这一轮 */
            <div className="msg-edit">
              <textarea
                ref={editRef}
                className="msg-edit-input"
                rows={1}
                value={editText}
                aria-label="编辑这条消息"
                placeholder="修改后发送"
                disabled={editBusy}
                onChange={(e) => {
                  setEditText(e.target.value);
                  requestAnimationFrame(resizeEditInput);
                }}
                onKeyDown={(e) => {
                  if (e.key === "Escape") {
                    e.preventDefault();
                    cancelEdit();
                  } else if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
                    e.preventDefault();
                    void submitEdit();
                  }
                }}
              />
              <div className="msg-edit-actions">
                <button type="button" className="msg-edit-btn" onClick={cancelEdit} disabled={editBusy}>
                  取消
                </button>
                <button
                  type="button"
                  className="msg-edit-btn msg-edit-send"
                  onClick={() => void submitEdit()}
                  disabled={editBusy || !editText.trim()}
                >
                  {editBusy ? "发送中…" : "发送"}
                </button>
              </div>
            </div>
          ) : (
            <>
              {m.content && (
                <div className="bubble-user mt-1.5 px-4 py-3 leading-relaxed text-solid-text">
                  <div className="message-body">{renderContent(m.content)}</div>
                </div>
              )}
              {/* 用户消息下的轻量动作：复制 / 编辑 / 存进资料库 / 删除。
                  「存进资料库」只在不少于 6 个字时出现 —— 「好的」「继续」挂上去只是噪音。 */}
              {!m.streaming && (canCopy || canEdit || canSave || canDelete) && (
                <div className="mt-1 flex items-center justify-end gap-0.5">
                  {canCopy && (
                    <button
                      type="button"
                      onClick={handleCopy}
                      title={copied ? "已复制" : "复制"}
                      aria-label="复制这条消息"
                      className="msg-action-copy"
                    >
                      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" className="h-3.5 w-3.5">
                        <rect x="9" y="9" width="13" height="13" rx="2" />
                        <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />
                      </svg>
                      <span>{copied ? "已复制" : "复制"}</span>
                    </button>
                  )}
                  {canEdit && (
                    <button
                      type="button"
                      onClick={beginEdit}
                      disabled={editDisabled}
                      title={editDisabled ? "当前暂不可编辑" : "编辑后重新发送"}
                      aria-label="编辑这条消息"
                      className="msg-action-edit"
                    >
                      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" className="h-3.5 w-3.5">
                        <path d="M12 20h9" />
                        <path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z" />
                      </svg>
                      <span>编辑</span>
                    </button>
                  )}
                  {canSave && (
                    <button
                      type="button"
                      onClick={() => onSediment!(m.dbId!, m.content, "user")}
                      title="把这句话收进资料库，以后提问能查到"
                      className="msg-action-save"
                    >
                      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" className="h-3.5 w-3.5">
                        <path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z" />
                      </svg>
                      <span>存进资料库</span>
                    </button>
                  )}
                  {canDelete && (
                    <button
                      type="button"
                      onClick={() => onDeleteTurn!(m.dbId!)}
                      title="删除这轮对话"
                      aria-label="删除这轮对话"
                      className="msg-action-del"
                    >
                      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" className="h-3.5 w-3.5">
                        <polyline points="3 6 5 6 21 6" />
                        <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2" />
                      </svg>
                      <span>删除</span>
                    </button>
                  )}
                </div>
              )}
            </>
          )}
        </div>
      </div>
    );
  }

  const refId = (idx: string) => `${m.id}-ref-${idx}`;
  // 联网来源按 id 建索引：正文里的 [Wn] 要能直接找到对应网址。
  // 不用 useMemo —— 这里在用户消息的 early return 之后，放 hook 会违反调用规则；
  // 来源最多十来条，每次建 Map 的成本远小于一次依赖比较。
  const cites = new Map<number, WebSource>();
  const knownUrls = new Set<string>();
  for (const s of m.webSources ?? []) {
    cites.set(s.id, s);
    knownUrls.add(s.url);
  }
  // 资料库片段编号 → 锚点。命中才把正文里的 [n] 变成跳转角标：
  // 联网用 [Wn]、资料库用 [n]，两套编号在渲染层彻底分开（见 content.tsx 的注释）。
  // ★ 两个来源都要收：refItems 来自落库的 refs 文本（历史消息 / 刷新后重进），
  //   m.sources 来自本轮的 SSE sources 帧。只认前者的话，本轮刚问完、refs 还没
  //   回填的那一刻，正文里 [n] 会退回成裸方括号 —— 探针里就是这么翻车的。
  // 这个 Set 也顺带挡住了「正文写了 [7] 但本轮只有 3 条」这种越界编号。
  const refIdxs = new Set<number>();
  for (const r of refItems) refIdxs.add(Number(r.idx));
  for (const s of m.sources ?? []) refIdxs.add(s.id);
  const refAnchor = (n: number) => (refIdxs.has(n) ? refId(`${n}`) : null);
  // 指不到的引用编号一律不显示（含末尾那句无中生有的「依据：[1][2]」）。
  // 老会话里模型会跟着历史回答继续写 [1][2]，哪怕这轮根本没检索 —— 用户点了
  // 没反应，比不显示更糟。流式期间不清理：联网来源是收尾才下发的，中途清理会把
  // 真角标一起删掉、等来源到了又长回来，看着像在闪。
  // ★ 2026-11-23 历史兜底：本轮修复**之前**落库的老回答还带着
//   「【资料开始·用户上传】…score=0.721…【资料结束·用户上传】」整段。
//   用户选的口径是不刷线上库，所以在渲染这一层剥掉（只影响显示，绝不回写）。
//   新回答后端已经剥干净，这里对它们是 no-op（hasBlocks 提前返回原串）。
  // 流式期间不动：半截标签发出去再被吃掉，句子会接不上。
  const shownContent = m.streaming
    ? m.content
    : stripPhantomCitations(stripLegacyBlocks(m.content), {
        refIds: refIdxs,
        webIds: new Set(cites.keys()),
      });
  // ★ 2026-12-03 导图：正文里的 JSON 代码块不能给用户看。
  //   流式期间模型在吐 ```json，前端原来当普通代码块渲染 —— 用户看到一坨
  //   花括号以为是乱码（线上实测）。这里两条路都剥：
  //     · 流式：正在吐的那段整段隐藏，换成「正在生成思维导图…」
  //     · 定稿：从落库正文里剥掉隐藏标记（<!--mindmap:...-->），图由树重画
  //   注意剥的是**显示用**的副本，m.content 本身不动：
  //   赞踩/复制/存资料库都还要拿到原始内容。
  const mapSplit = stripMapJson(
    mkStrip(shownContent),
  );
  const shownFinal = mapSplit.text;
  // ★ 2027-01-02 画图卡片：正文里的隐藏标记（<!--ggbcard:...-->）不能给用户看。
  //   剥的是显示副本（m.content 不动，赞踩/复制/存库还要原始内容）。
  //   卡片列表两个来源：① 实时 SSE 挂上的 m.ggbCards（流式/刚答完那轮）；
  //   ② 正文标记（刷新/退出重进后只剩这个）—— 与导图的双来源同构。
  const ggbSplit = stripGgbCards(shownFinal);
  const shownBody = ggbSplit.text;
  const ggbCards = m.ggbCards && m.ggbCards.length > 0 ? m.ggbCards : ggbSplit.cards;
  /** 是否为"实时轮"的卡片：决定要不要自动开始画图（刷新恢复的卡片等用户点） */
  const ggbLiveCards = Boolean(m.ggbCards && m.ggbCards.length > 0);
  // 导图树有两个来源，都要认：
  //   ① done 帧的 m.mindmap —— 刚答完的这一轮有；
  //   ② 正文隐藏标记 —— **刷新 / 退出重进后只剩这个**（后端落库时嵌进去的）。
  // 只认 ① 的话用户一退出图就没了，正文里只剩那坨 JSON（线上实测）。
  const mapTree: MapNode | null = (() => {
    const fromMsg = m.mindmap?.ok ? (m.mindmap.tree as MapNode | undefined) : undefined;
    if (fromMsg) return fromMsg;
    // ★★ 2026-12-04 修「退出重进后导图消失」（用户反复实测）。
    //   mkExtract 返回的是**树本身** { text, children }，不是信封。
    //   这里原来按信封取 .ok / .tree —— 两个字段都不存在，
    //   条件恒假 → 返回 null → 刷新后导图永远不画。
    //   实时那一轮能看见，是因为走的是上面 m.mindmap（那个才是信封）。
    //   原来那句注释"只认 ① 的话用户一退出图就没了"写的就是这个 bug，
    //   但修的时候把两种形状搞混了，等于没修上。
    const fromBody = mkExtract(m.content);
    if (fromBody && typeof fromBody === "object") {
      // 兼容两种形状：信封 { ok, tree } / 裸树 { text, children }
      const env = fromBody as { ok?: boolean; tree?: MapNode; text?: string };
      if (env.tree) return env.tree;
      if (env.text) return fromBody as unknown as MapNode;
    }
    return null;
  })();
  // 正文已经内联了资料库角标时，末尾不再重复排一排同样的数字。
  // 老消息（改造前存的，正文里没有 [n]）仍然走末尾那排 —— 那是它唯一的入口。
  let inlineKbCited = false;
  if (refIdxs.size > 0) {
    // [n] 后面紧跟 ( 的是 markdown 链接 [文案](url)，不算引用，排除掉
    for (const hit of m.content.matchAll(/\[(\d{1,2})\](?!\()/g)) {
      if (refIdxs.has(Number(hit[1]))) {
        inlineKbCited = true;
        break;
      }
    }
  }
  const toolCalls = m.toolCalls ? mergeToolFrames(m.toolCalls) : [];
  const toolNames = Array.from(new Set(toolCalls.map((t) => toolLabel(t.name))));

  /**
   * 是否可折叠。几条硬约束，每条都对应一个实测过的坑：
   *   · 不能在流式期折 —— 正文还在长，折了用户看不到字在增加，像卡死；
   *   · 计划卡 / 导图 / 错误不是"可跳读的长文"，是这一轮的答案本体，藏起来等于没答；
   *   · 最后一条不折 —— 那是用户刚问完正盯着看的；
   *   · 练习卡那一轮正文只是引子，主体在卡片里。注意判据是「这一条有 parts」，
   *     不能只看 practice prop —— 它是"这个会话支持练习"的配置，开了之后每条
   *     消息都非空，用它判会把所有消息都排除掉（本地实测踩过）。
   * 240 字：手机首屏那两条「今日六级待办」各约 400 字，折后 6 行 ≈ 110px，
   * 首屏就能同时看到提问入口；短答不折，免得每条都多一个按钮。
   */
  const foldable =
    !m.streaming &&
    !m.error &&
    !m.stopped &&
    !m.proposal &&
    !mapTree &&
    !(practice && m.parts && m.parts.length > 0) &&
    !isPlanRequest(userQuestion) &&
    !isLast &&
    shownBody.length >= 240;
  const bodyCollapsed = foldable && !bodyOpen;
  const qSections = useMemo(() => parseQuestionSections(shownBody), [shownBody]);
  // 单题模式按同一套标题规则切原文，只把当前那一题交给 markdown 渲染器。
  // 流式期间不切：正文还在长、光标挂在 .bubble-ai 最后一个子元素上，写完再按偏好落位。
  const qSplit = useMemo(() => splitQuestionMarkdown(shownBody), [shownBody]);
  const qDual = !m.streaming && qSections.length >= 2 && qSplit.blocks.length >= 2;
  // 默认规则：多题回答一律先给单题（不把回答一次性排在一起），用户点了切换才看连排。
  // 用户手动切过（qPref）就按他的偏好，两类用户都留得住。
  const qMode: QuestionViewMode =
    qDual && (qPref ?? "single") === "single" ? "single" : "long";
  const qCurrent =
    qActive != null && qSplit.blocks.some((b) => b.num === qActive)
      ? qActive
      : (qSplit.blocks[0]?.num ?? 0);
  const qBlock = qSplit.blocks.find((b) => b.num === qCurrent) ?? null;
  const qBodyCollapsed = bodyCollapsed && qMode !== "single";

  // 回到题号导航条：单题切换后从新题开头读，而不是停在上一题滚到的位置
  const scrollToQNav = () => {
    window.requestAnimationFrame(() => {
      qaMsgRef.current
        ?.querySelector<HTMLElement>(".qnav")
        ?.scrollIntoView({ behavior: "smooth", block: "start" });
    });
  };
  // 切题后不立刻滚动：题号条本来就在眼前时，再 scrollIntoView 会让整条横幅
  // 往上跳一下（这也是"上下跳动"的一半来源）。等高度过渡播完（260ms）再看：
  // 题号条完整露出就不动；只有被滚出屏幕（长题底部点下一题）才平滑滚回它。
  const revealQNavIfOffscreen = () => {
    window.clearTimeout(qScrollTimer.current);
    qScrollTimer.current = window.setTimeout(() => {
      const nav = qaMsgRef.current?.querySelector<HTMLElement>(".qnav");
      if (!nav) return;
      let scroller: HTMLElement | null = nav.parentElement;
      while (scroller && scroller.scrollHeight <= scroller.clientHeight + 20) {
        scroller = scroller.parentElement;
      }
      const box = scroller ? scroller.getBoundingClientRect() : null;
      const top = box ? box.top : 0;
      const bottom = box ? box.bottom : window.innerHeight;
      const r = nav.getBoundingClientRect();
      if (r.top >= top + 4 && r.bottom <= bottom) return;
      nav.scrollIntoView({ behavior: "smooth", block: "start" });
    }, 260);
  };
  const pickQuestion = (num: number) => {
    setQActive(num);
    revealQNavIfOffscreen();
  };
  const changeQMode = (next: QuestionViewMode, num: number) => {
    if (num) setQActive(num);
    setQPref(next);
    try {
      window.localStorage.setItem(QMODE_KEY, next);
    } catch {
      /* 记不住偏好也不影响这次切换 */
    }
    if (next === "long") {
      // 切回连排时把历史折叠展开：用户要的就是一眼看到整串，不能只露 6 行
      setBodyOpen(true);
      // 连排视图会自己滚到刚才看的那一题（见 QuestionNav 的切回逻辑）
    } else {
      scrollToQNav();
    }
  };

  return (
    <div className="ai-msg zs-answer flex gap-3" ref={qaMsgRef}>
      {/* 尺寸由 .ai-mark 的 --ai-mark 决定：桌面 44（能看清眨眼 / 腮红 /
          思考时嘴变○），平板 32，手机 26 —— 手机上 44px 头像会把正文挤到
          每行 16.8 字（390×844 实测），这是"能看到的字太少"的主因之一。 */}
      <HubMark className="ai-mark" thinking={m.streaming} />
      <div className="zs-answer-content min-w-0 flex-1 pt-0.5">
        <div className="zs-answer-heading"><strong>知穗</strong>{m.streaming && <span>正在回答</span>}</div>
        {/* 工具调用条：进行中显形（转圈 + 已用工具），结束后收成可展开记录 */}
        {toolCalls.length > 0 && (
          m.streaming ? (
            <div className="tool-bar" role="status">
              <span className="tool-spin" aria-hidden="true" />
              <span>已调用 {toolNames.join("、")}</span>
            </div>
          ) : (
            <details className="tool-trace">
              <summary>
                调用记录：{toolNames.join("、")} · 共 {toolCalls.length} 次
              </summary>
              <div className="mt-2 flex flex-col gap-2">
                {toolCalls.map((t, i) => (
                  <div key={i} className="min-w-0">
                    <span className="tool-chip">
                      {TOOL_META[t.name]?.icon}
                      {toolLabel(t.name)}
                    </span>
                    {t.input && (
                      <div className="mt-1 truncate text-fs-xs opacity-80">
                        入参：{friendlyToolInput(t.name, t.input)}
                      </div>
                    )}
                    {t.output && (
                      <div className="mt-0.5 line-clamp-3 text-fs-xs opacity-80">
                        结果：{friendlyToolOutput(t.name, t.output)}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </details>
          )
        )}

        <div
          className="bubble-ai whitespace-pre-wrap text-text"
          // 覆盖**整个**流式期（含 content 为空的「思考中」阶段）。
          // 两个消费者：① 光标 ▍（kb.css）；② ChatArea 内容长高贴底 effect 的
          // 早退守卫（见那边的注释）。11-21 前这里要求 !!m.content，
          // 于是思考那几秒守卫失效，ResizeObserver 把刚锚到顶部的视野又拽回底部 ——
          // 用户第一眼看到的就成了「底部 + 留白」。思考阶段挂光标也正好表示在忙。
          data-streaming={m.streaming ? "true" : undefined}
        >
          {/* 混合架构执行轨迹（仅 mode=hybrid 的消息有）。
              放在正文之前 —— 与下面的依据提示条同一个道理：用户边流边读，
              「这一步是谁在执行」必须先于答案出现，否则读完整段答案才发现
              中途换了执行者，就来不及判断这段结果可不可信了。
              fallback = auto 判成「工作流起跑」但后端引擎开关关闭，静默退回智能体，
              必须明说，否则用户以为看到的就是混合轨迹。 */}
          {/* 资料检索痕迹（2026-11-23）：后端把模型复述进正文的资料块剥出来了，
              这里默认收起成一行「已参考的资料 · 2 份你上传的文件」。
              放在正文之前、和工具调用记录同一套位置逻辑：先告诉用户
              "这次参考了什么"，再给答案；但它默认收起，不占正文的地方。
              流式期间不渲染 —— 剥离只在 done 时定稿，中途还没有干净正文。 */}
          {!m.streaming && <BlocksTrace blocks={m.blocks} />}

          {/* 思维导图：只在真解析出树时渲染成图。
              树可以来自 done 帧，也可以来自正文隐藏标记（刷新后靠这个）。
              解析失败不画卡片 —— 正文本身就是兜底的大纲，不要多一块空壳。 */}
          {/* 流式期间就渲染：后端边吐边解析出半棵树就推过来，让用户看到"在长"。 */}
          {mapTree ? (
            <>
              <MindMapView
                tree={mapTree}
                fileName={mapTree.text || "思维导图"}
                aspect={chosenAspect}
              />
              {/* C2：用户明确要求"出导图前问一句要什么格式"。
                  做成可点卡片而不是让模型用文字反问 —— 点一下比打字快。
                  选完立刻按该比例重排，不等后端。
                  ★ 2026-12-03 修：**不能等 m.streaming 结束**。
                  用户实测："图出来了，但要等很久才问我格式；点一下中断
                  就立刻出现" —— 说明卡片早就在 DOM 里、被 !m.streaming
                  挡住了。图已经画出来就说明树已到手，这时就该能选，
                  否则用户盯着图干等十几秒。 */}
              {!chosenAspect ? <MapAspectAsk onPick={setChosenAspect} /> : null}
            </>
          ) : null}

          {(m.hybridTrace?.length || m.hybridMode || m.hybridRunId) && (
            <HybridTraceView
              items={m.hybridTrace ?? []}
              mode={m.hybridMode}
              running={m.streaming}
              fallback={m.hybridMode === "agent" && !m.hybridRunId}
            />
          )}

          {/* 依据不足提示条：没有一条片段达到"可以直接当依据"的水平。
              放在正文之前——用户是边流边读的，提示必须比答案先出现，
              否则等读完一段"看起来很自信"的回答才看到提示就晚了。
              两档话术不同：low=完全没找到，medium=只找到沾边内容。 */}
          {m.grounding?.weak && !m.error && (
            <div className="grounding-alert" role="status">
              <svg className="ga-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d="M12 9v4" />
                <path d="M12 17h.01" />
                <path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z" />
              </svg>
              <div className="ga-body">
                <span className="ga-title">
                  {m.grounding.evidence_issues?.length
                    ? "资料尚未覆盖全部问题条件"
                    : m.grounding.lexical_fallback_refs?.length
                    ? "向量依据不足，保留关键词候选"
                    : m.grounding.unscored
                    ? "部分资料需要核对原文"
                    : m.grounding.strength === "medium"
                    ? "只找到内容沾边的资料"
                    : "资料库里没有找到直接依据"}
                </span>
                {m.grounding.evidence_issues?.length
                  ? "检索到了候选资料，但部分对象、年份、事项或具体值尚未核实。回答应仅包含原文支持的部分。"
                  : m.grounding.lexical_fallback_refs?.length
                  ? "向量相关度未达闸门，已保留多词命中的资料片段。候选不等于结论，请核对原文。"
                  : m.grounding.unscored
                  ? "部分检索结果只有关键词命中，尚无可比较的向量评分。请核对原文是否支持结论。"
                  : m.grounding.strength === "low"
                  ? `已检索到 ${m.grounding.count} 条片段，但相似度都低于 0.45${
                      m.grounding.best !== null ? `（最高 ${m.grounding.best.toFixed(2)}）` : ""
                    }，下面的回答不构成资料依据。`
                  : `检索到 ${m.grounding.count} 条片段${
                      m.grounding.best !== null ? `（最高相似度 ${m.grounding.best.toFixed(2)}）` : ""
                    }，只是沾边、不够构成直接依据，请以你自己的判断为准。`}
                <span className="ga-hint">
                  补一份对口文档进这个资料库，或直接改用联网搜索，会更准。
                </span>
              </div>
            </div>
          )}
          {!!m.grounding?.policy_conflicts?.length && !m.error && (
            <div className="grounding-alert" role="status">
              <div className="ga-body">
                <span className="ga-title">资料版本可能存在冲突</span>
                同名资料的截止日期不一致，请核对引用 {m.grounding.policy_conflicts.map(
                  ([a, b]) => `[${a}] 与 [${b}]`
                ).join("、")} 的适用范围。
              </div>
            </div>
          )}
          {m.error ? (
            <div className="warn px-3 py-2 text-sm">
              <div className="flex items-center gap-1.5 font-semibold">
                <CornIcon name="warn" className="h-4 w-4 shrink-0" />
                暂时无法完成请求
              </div>
              {/* ★ 2026-12-02：真实原因**直接铺开**，不再藏在「查看详情」里。
                  用户反馈时只看到标题，得点开才知道是什么毛病；更糟的是
                  他还会把模型编的解释（「要 DeepSeek 最新模型 1017」）
                  当成结论。后端 describe_api_error 给的都是可操作的中文提示
                  （401/404/429/网络…），本来就该当正文读。 */}
              {m.error.includes("Agent token 预算耗尽") && <p className="mt-2">本次任务已达到处理上限，可以缩小问题范围后重试。</p>}
              <div className="message-body mt-1.5 text-xs opacity-90">
                {renderContent(m.error)}
              </div>
            </div>
          ) : !m.streaming && isPlanRequest(userQuestion) ? (
            (() => {
              const plan = parsePlan(m.content);
              if (!plan) return renderMarkdown(shownBody, false, cites, knownUrls, refAnchor);
              // 优先用后端回传的主题（能从历史推断）；没有才退回本句关键词匹配。
              // PlanCard 只用到 topic.name（抬头文案），hint 在这里给空串即可。
              const topic = m.planTopic
                ? { name: m.planTopic, hint: "" }
                : detectPlanTopic(userQuestion);
              return <PlanCard data={plan} content={m.content} topic={topic} onCopy={handleCopy} />;
            })()
          ) : m.streaming && !m.content && mapSplit.pending ? (
            // 导图流式：正文整段是 ```json，被藏起来了，给一句"正在生成思维导图"
            <div className="mm-stream-hint">
              <span className="mm-stream-dot" />
              {MAP_PENDING_HINT}
            </div>
          ) : m.streaming && !m.content ? (
            // 导图流式：模型正在吐 ```json，正文被整段藏起来了。
            // 这时候不能显示空白（用户以为卡住），给一句"正在生成思维导图"。
            <div className="thinking-loader">
              <div className="thinking-dots">
                <div className="thinking-dot" />
                <div className="thinking-dot" />
                <div className="thinking-dot" />
                <div className="thinking-dot" />
                <div className="thinking-dot" />
                <div className="thinking-dot" />
              </div>
              {/* 进度说明优先：带资料库提问时首帧要等十几秒，
                  "思考中..." 说不了"我在翻你的资料库"。文案在 lib/chatStatus 里翻译过 */}
              <span className="thinking-label">
                {m.status || "思考中..."}
              </span>
            </div>
          ) : (
            <>
              {/* ★ 折叠包在正文这一层，不包整个 .bubble-ai：
                  .bubble-ai[data-streaming] 的 :last-child::after 光标选择器靠
                  直接子元素定位（见 kb.css），套一层就找不到、光标消失。
                  流式期间 foldable 恒假，所以这层 wrapper 只在定稿的历史长文上出现。
                  max-height 用 lh 而非 line-clamp：全站 p 被重置成 flow-root，clamp 失效。 */}
              {/* 多题题号导航：挂在正文前、作为 .bubble-ai 的直接兄弟，
                  不额外套 wrapper —— 流式光标靠 :last-child::after 定位。 */}
              <QuestionNav
                sections={qSections}
                bodyRef={qaBodyRef}
                onBeforeJump={() => setBodyOpen(true)}
                mode={qMode}
                activeNum={qCurrent}
                onSelect={pickQuestion}
                onModeChange={changeQMode}
                canToggle={qDual}
              />
              <div ref={qaBodyRef} className={qBodyCollapsed ? "md-fold is-collapsed" : "md-fold"}>
                {/* AI 正文走 markdown 渲染：标题/列表/表格/代码块/链接都排出来。
                    单题模式只渲染当前这一题（+开场白），其余题不挂进 DOM。 */}
                {qMode === "single" && qBlock ? (
                  <>
                    {qSplit.intro && renderMarkdown(qSplit.intro, false, cites, knownUrls, refAnchor)}
                    {/* 正文高度平滑过渡；翻页条放在容器外，随高度一起滑动而不瞬移 */}
                    <QuestionSwap qkey={qBlock.num}>
                      {renderMarkdown(qBlock.text, false, cites, knownUrls, refAnchor)}
                    </QuestionSwap>
                    <QuestionPager sections={qSplit.blocks} activeNum={qBlock.num} onSelect={pickQuestion} />
                  </>
                ) : (
                  renderMarkdown(shownBody, !!m.streaming, cites, knownUrls, refAnchor)
                )}
                {m.stopped && <span className="stopped-tag">已停止生成</span>}
              </div>
              {/* 展开按钮在 wrapper 外 —— 放里面会被 max-height 一起裁掉。
                  文案带字数：用户判断"值不值得点开"要有个尺度，光写"展开全文"
                  面对一条两百字和一条两千字的回答是一模一样的按钮。 */}
              {foldable && qMode !== "single" && (
                <button
                  type="button"
                  className="md-fold-btn"
                  aria-expanded={bodyOpen}
                  onClick={() => setBodyOpen((v) => !v)}
                >
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                    <path d={bodyOpen ? "m18 15-6-6-6 6" : "m6 9 6 6 6-6"} />
                  </svg>
                  {bodyOpen ? "收起" : `展开全文 · ${shownBody.length} 字`}
                </button>
              )}
              {/* 流式光标不在这里渲染：它不是一段文字，是"这一句还没写完"的记号。
                  span 跟在 markdown 块后面会另起一行、单独挂个 ▍，很怪；
                  改由 .bubble-ai[data-streaming] 的 :last-child::after 挂在最后一个
                  句子的末尾（见 kb.css）。 */}
              {/* 引用角标：点一下跳到下面第 N 条参考片段。
                  正文里已经内联过带编号的（新消息多半如此）就不再排这一排 ——
                  同一批编号在一屏里出现两遍，读者会以为有两套参考资料。 */}
              {!m.streaming && refItems.length > 0 && !inlineKbCited && (
                <span className="ml-1 inline-flex flex-wrap items-center gap-1">
                  {refItems.map((r) => (
                    <a
                      key={r.idx}
                      href={`#${refId(r.idx)}`}
                      className="ref-note"
                      title={`跳到参考资料 ${r.idx}：${r.source}`}
                    >
                      {r.idx}
                    </a>
                  ))}
                </span>
              )}
            </>
          )}
        </div>

        {practice && m.parts?.map((part) => <PracticeCard key={part.part_id} part={part} {...practice} />)}

        {/* 动态画图卡片（2027-01-02）：不进 .bubble-ai —— 它是这轮回答的产物，
            流式期（甚至正文还没第一个字时）就可能已经出现。放在资料卡/建议卡
            同一层次。全局同一时刻只有一张卡处于交互演示态（LRU，见 ggbCardStore），
            最新卡自动活跃，旧卡退回静态预览，点「交互演示」用快照复活。 */}
        {ggbCards.map((card, idx) => (
          <GGBFigureCard
            key={`${m.id}:ggb:${idx}`}
            cardKey={`${m.id}:ggb:${idx}`}
            question={card.question}
            appMode={card.appMode}
            autoStart={ggbLiveCards}
          />
        ))}

        {/* 建库建议卡（板块 D）：回答结束后后端发来一帧 kb_proposal。
            不进 .bubble-ai 里面 —— 它不是回答内容的一部分，是"这一轮聊完，
            要不要把它存下来"的一个独立决定，视觉上也要从正文里分出来。
            卡片自己管四种状态（待确认/已建/已忽略/已过期），这里只给数据。 */}
        {!m.streaming && m.proposal && !m.proposal.settled && (
          <KbProposalCard
            proposal={m.proposal}
            onConfirmed={onKbSaved}
            onSettle={(pid, status) => onProposalSettle?.(m.id, status)}
          />
        )}

        {/* 高风险工具确认卡（L4）：模型要执行会改外部状态的动作，等用户点头。
            同样不进 .bubble-ai：它不是回答内容，是"要不要让它动手"的决定。
            必须等流结束才渲染 —— 卡片上的倒计时是从 expires_in 起算的，
            流还在跑时渲染只会让用户看到它白白少掉几秒。 */}
        {!m.streaming &&
          (m.approvals ?? []).map((a) => (
            <ApprovalCard key={a.request_id} approval={a} onApproved={onApproveTool ?? (() => {})} />
          ))}

        {/* 联网来源：与下面的资料库引用块并列，但不合并 ——
            那边每条带页码和相似度（本地文件），这边每条是网址（网页），
            混在一个列表里必然出现「文件名 + 外链」这种自相矛盾的条目 */}
        {!m.streaming && (m.webSources?.length ?? 0) > 0 && (
          <WebSources
            items={m.webSources ?? []}
            /* 同一屏里还有资料库来源时才加抬头：只有联网时多了这行是废话 */
            label={refIdxs.size > 0 ? "网页来源" : undefined}
          />
        )}

        {/* ★ 2026-11-21：参考资料和联网来源一样，等回答写完再显示。
            流式期间 sources 帧一到就插入这一大块，气泡高度突变 —— 顶边锚定
            刚把开头钉在视口，紧接着这块把内容往下顶，用户看到的就是"回答开头
            一闪 + 上下跳"。统一到 !m.streaming 后，流式中只有正文在长，来源在
            结束后一次性出现，配合顶边锚定，开头始终稳定可见。 */}
        {!m.streaming && ((m.refs && refItems.length > 0) || (m.sources?.length ?? 0) > 0) ? (
          <div className="ref-block zs-source-card">
            <div className="ref-head">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" className="h-3.5 w-3.5" aria-hidden="true">
                <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
                <path d="M14 2v6h6" />
              </svg>
              <span>参考资料 · {refItems.length || m.sources?.length} 条</span>
              <span className="ref-head-hint">
                {m.sources?.some(s => s.text) ? "可查看引用片段" : "历史引用摘要"}
              </span>
            </div>
            <div className="ref-list">
              {(refItems.length > 0 ? refItems : (m.sources ?? []).map((s) => ({
                idx: String(s.id),
                source: s.source + (s.page ? ` 第${s.page}页` : ""),
                score: typeof s.score === "number" ? s.score.toFixed(3) : "",
                preview: s.preview,
              }))).map((r) => {
                const idxNum = Number(r.idx);
                const live = srcMap.get(idxNum);
                const full = live?.text;
                // ★ ima 式引用（2026-12-26）：点「查看全文」不只打开文件，
                //   还带上页码与要高亮的原文——优先用回答句在片段里匹配出的
                //   摘句（句级精度），匹配不上降级为整段片段高亮。
                // 历史消息没有 sources 帧（srcMap 空），但落库 refs 文本里的
                // 来源带「 第N页」、预览有 60 字片段头——照样能跳页+标注。
                const histPage = Number(/第(\d+)页/.exec(r.source)?.[1] ?? 0) || null;
                const refPage = live?.page ?? histPage;
                const hlText = full
                  ? (quoteForRef(m.content, idxNum, full) ?? full)
                  : (r.preview || null);
                const open = openSrc === idxNum;
                // 取不带页码的纯文件名：老消息只有 refs 文本，里面的 source 带着「 第N页」
                const fileSource =
                  srcMap.get(idxNum)?.source ?? r.source.replace(/\s*第\d+页\s*$/, "");
                // 依据强度：后端判定为准。老消息（改造前存的）没有这个字段，
                // 退化成按相似度数值本地分级，避免历史记录里一片空白。
                // 0.45 这个线要和后端 RETRIEVE_LOW_SIM 保持一致。
                const strength =
                  srcMap.get(idxNum)?.strength ??
                  (r.score === ""
                    ? null
                    : Number(r.score) >= 0.45
                      ? "high"
                      : Number(r.score) > 0.25
                        ? "medium"
                        : "low");
                const strengthText =
                  strength === "high" ? "强" : strength === "medium" ? "中" : strength ? "弱" : "";
                const strengthTip =
                  strength === "high"
                    ? "这条相似度较高，可作为回答依据"
                    : strength === "medium"
                      ? "这条只是沾边，不足以独立支撑回答"
                      : "这条相似度过低，不足以作为回答依据";
                return (
                  <div key={r.idx} id={refId(r.idx)} className="ref-item">
                    <span className="ref-idx">{r.idx}</span>
                    <div className="ref-body">
                      <div className="ref-src">
                        {renderContent(r.source)}
                        {r.score && <span className="ref-meta">相似度 {r.score}</span>}
                        {strengthText && (
                          <span
                            className={`ref-strength${strength === "high" ? "" : " is-weak"}`}
                            title={strengthTip}
                          >
                            {strengthText}
                          </span>
                        )}
                      </div>
                      {r.preview && <div className="ref-preview">{renderContent(r.preview)}</div>}
                      {(full || (onPreviewFile && fileSource)) && (
                        <div className="ref-actions">
                          {full && (
                            <button
                              type="button"
                              className="ref-more"
                              aria-expanded={open}
                              aria-controls={`ref-full-${m.id}-${r.idx}`}
                              onClick={() => setOpenSrc(open ? null : idxNum)}
                            >
                              {open ? "收起原文" : "查看原文"}
                              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                                <path d={open ? "m18 15-6-6-6 6" : "m6 9 6 6 6-6"} />
                              </svg>
                            </button>
                          )}
                          {onPreviewFile && fileSource && (
                            <button
                              type="button"
                              className="ref-more"
                              title={`打开「${fileSource}」全文预览${refPage ? `（第 ${refPage} 页）` : ""}`}
                              onClick={() => onPreviewFile(fileSource, refPage, hlText, live?.original_digest)}
                            >
                              {full ? "查看全文" : "查看原文"}
                              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                                <path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6" />
                                <polyline points="15 3 21 3 21 9" />
                                <line x1="10" y1="14" x2="21" y2="3" />
                              </svg>
                            </button>
                          )}
                        </div>
                      )}
                      {(live?.effective_from || live?.effective_through) && (
                        <div className="ref-meta ref-evidence-meta">
                          生效 {live.effective_from ?? "未知"} · 有效截止 {live.effective_through ?? "未知"}
                        </div>
                      )}
                      {live?.lexical_fallback && <div className="ref-meta ref-evidence-meta">词面候选 · 向量依据不足</div>}
                      {live?.supplemental && <div className="ref-meta ref-evidence-meta">补查候选 · 请核对原文</div>}
                      {live?.section_path && (
                        <div className="ref-meta">章节 · {live.section_path}</div>
                      )}
                      {live?.char_start != null && live.char_end != null && (
                        <div className="ref-meta">
                          {live.page ? `第${live.page}页内` : "解析文本"}
                          第 {live.char_start + 1}–{live.char_end} 个字符
                        </div>
                      )}
                      {full && open && (
                        <SourcePreview id={`ref-full-${m.id}-${r.idx}`} source={fileSource} page={srcMap.get(idxNum)?.page}
                          text={full} onClose={() => setOpenSrc(null)}
                          onFull={onPreviewFile && fileSource ? () => {setOpenSrc(null);onPreviewFile(fileSource, refPage, hlText, live?.original_digest);} : undefined}/>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        ) : null}

        {/* 兜底：refs 存在但格式不认识时按原文展示（同样等回答写完） */}
        {!m.streaming && m.refs && refItems.length === 0 && (m.sources?.length ?? 0) === 0 && (
          <div className="ref-block zs-source-card">
            <div className="message-body text-xs leading-relaxed text-muted">{renderContent(m.refs)}</div>
          </div>
        )}

        {!m.streaming && !m.error && (
          <>
            {/* ★ 常显，不放进 hover 工具条（2026-11-01）。
                `.msg-actions` 默认 opacity:0，桌面端不悬停就什么都看不见——
                把「存这条回答」藏进去，等于这个功能不存在。用户原话是
                「得让用户能知晓」，不是「技术上有个按钮」。
                复制/转发这类工具动作仍留在 hover 条里，它们不需要被发现。 */}
            {m.dbId && onSediment && m.content.trim().length >= 80 && (
              <div className="mt-2 flex">
                <button
                  type="button"
                  onClick={() => onSediment(m.dbId!, m.content, "assistant")}
                  title="把这条回答收进资料库，以后提问能查到"
                  className="msg-action-save"
                >
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" className="h-3.5 w-3.5">
                    <path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z" />
                  </svg>
                  <span>存进资料库</span>
                </button>
              </div>
            )}

            <div className="msg-actions text-faint">
            <button
              onClick={handleCopy}
              title={copied ? "已复制" : "复制"}
              className="flex items-center gap-1 rounded-lg border border-line px-2.5 py-1 text-xs transition hover:border-line-strong hover:bg-fill-2 hover:text-ink"
            >
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" className="h-3.5 w-3.5">
                <rect x="9" y="9" width="13" height="13" rx="2" />
                <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />
              </svg>
              <span>{copied ? "已复制" : "复制"}</span>
            </button>

            <button
              onClick={() => onForward?.(m.content)}
              title="转发到输入框"
              className="flex items-center gap-1 rounded-lg border border-line px-2.5 py-1 text-xs transition hover:border-line-strong hover:bg-fill-2 hover:text-ink"
            >
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" className="h-3.5 w-3.5">
                <path d="M4 12v8a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8" />
                <polyline points="16 6 12 2 8 6" />
                <line x1="12" y1="2" x2="12" y2="15" />
              </svg>
              <span>转发</span>
            </button>

            {/* ★ 2026-12-02：断连/切走导致只写了一半时，给一个「继续写完」。
                和「重试」的区别是先说清楚代价：
                  · 重试 —— 丢掉这半截，从问题重新答一遍（费一次完整 token）
                  · 继续 —— 接着这半截往下写（省 token，但有可能接重复）
                以前只有「重试」，用户看到半截只有一个选择：从头再来。 */}
            {m.stopped && onRetry && userQuestion && (
              <button
                onClick={() =>
                  onRetry(
                    m.id,
                    "刚才那条回答没写完就断了。请接着上面已经写的部分**继续往下写完**，" +
                      "不要重复已经写过的内容，也不要重新开头，直接从断掉的地方续。",
                  )
                }
                title="接着这半截往下写完（不会重新开头）"
                className="flex items-center gap-1 rounded-lg border border-accent-line px-2.5 py-1 text-xs text-accent-ink transition hover:border-accent hover:bg-accent-soft"
              >
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" className="h-3.5 w-3.5">
                  <polyline points="9 18 15 12 9 6" />
                </svg>
                <span>继续写完</span>
              </button>
            )}

            {onRetry && userQuestion && (
              <button
                onClick={() => onRetry(m.id, userQuestion ?? "")}
                title="重新生成"
                className="flex items-center gap-1 rounded-lg border border-line px-2.5 py-1 text-xs transition hover:border-line-strong hover:bg-fill-2 hover:text-ink"
              >
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" className="h-3.5 w-3.5">
                  <path d="M21 12a9 9 0 1 1-3-6.7L21 8" />
                  <path d="M21 3v5h-5" />
                </svg>
                <span>重试</span>
              </button>
            )}

            {m.dbId && onDeleteTurn && (
              <button
                type="button"
                onClick={() => onDeleteTurn(m.dbId!)}
                title="删除这轮对话"
                aria-label="删除这轮对话"
                className="flex items-center gap-1 rounded-lg border border-line px-2.5 py-1 text-xs text-faint transition hover:border-red/50 hover:bg-red/5 hover:text-red-ink"
              >
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" className="h-3.5 w-3.5">
                  <polyline points="3 6 5 6 21 6" />
                  <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2" />
                </svg>
                <span>删除</span>
              </button>
            )}

            <div className="mx-1 h-3 w-px bg-line-strong" />

            <button
              onClick={() => {
                const next = feedback === "like" ? null : "like";
                setFeedback(next);
                if (next && m.dbId) onFeedback?.(m.dbId, "up");
              }}
              title="赞"
              className={`flex items-center gap-1 rounded-lg border px-2.5 py-1 text-xs transition hover:bg-fill-2 ${
                feedback === "like"
                  ? "border-accent bg-accent text-white"
                  : "border-line text-faint hover:border-line-strong hover:text-ink"
              }`}
            >
              <svg viewBox="0 0 24 24" fill={feedback === "like" ? "currentColor" : "none"} stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" className="h-3.5 w-3.5">
                <path d="M7 10v12" />
                <path d="M15 5.88 14 10h5.83a2 2 0 0 1 1.92 2.56l-2.33 8A2 2 0 0 1 17.5 22H4a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2h2.76a2 2 0 0 0 1.79-1.11L12 2a3.13 3.13 0 0 1 3 3.88Z" />
              </svg>
            </button>

            <button
              onClick={() => {
                const next = feedback === "dislike" ? null : "dislike";
                setFeedback(next);
                if (next && m.dbId) {
                  // 先记一票：原因框只是可选的补充，不能因为没填就不计数
                  onFeedback?.(m.dbId, "down");
                  setShowComment(true);
                } else {
                  setShowComment(false);
                }
              }}
              title="踩"
              className={`flex items-center gap-1 rounded-lg border px-2.5 py-1 text-xs transition hover:bg-fill-2 ${
                feedback === "dislike"
                  ? "border-solid bg-solid text-solid-text"
                  : "border-line text-faint hover:border-line-strong hover:text-ink"
              }`}
            >
              <svg viewBox="0 0 24 24" fill={feedback === "dislike" ? "currentColor" : "none"} stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" className="h-3.5 w-3.5">
                <path d="M17 14V2" />
                <path d="M9 18.12 10 14H4.17a2 2 0 0 1-1.92-2.56l2.33-8A2 2 0 0 1 6.5 2H20a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-2.76a2 2 0 0 0-1.79 1.11L12 22a3.13 3.13 0 0 1-3-3.88Z" />
              </svg>
            </button>

            <span className="ml-auto text-fs-xs text-faint">{m.content.length} 字</span>
          </div>

          {/* 踩后的改进原因：投票已记录，这里只收可选文字。提交会按同一条消息覆盖写入，
              看板「最近反馈」就能直接显示用户踩的理由。 */}
          {showComment && feedback === "dislike" && m.dbId && (
            <div className="fb-comment">
              <label className="fb-comment-label" htmlFor={`fb-c-${m.dbId}`}>
                这条回答哪里不太对？（可选，帮你我复盘改进）
              </label>
              <textarea
                id={`fb-c-${m.dbId}`}
                className="fb-comment-input"
                value={comment}
                autoFocus
                rows={2}
                maxLength={300}
                placeholder="例如：引用来源不清晰 / 步骤有跳步 / 和我的资料矛盾 / 语气太绝对…"
                onChange={(e) => setComment(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) submitComment();
                }}
              />
              <div className="fb-comment-actions">
                <button
                  type="button"
                  className="fb-comment-skip"
                  onClick={() => setShowComment(false)}
                >
                  跳过
                </button>
                <button
                  type="button"
                  className="btn-new fb-comment-submit"
                  onClick={submitComment}
                >
                  提交反馈
                </button>
              </div>
            </div>
          )}
          </>
        )}
      </div>
    </div>
  );
});

export default Bubble;
