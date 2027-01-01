"use client";
import { takePage } from "@/lib/pageQuestion";

// 中央对话区：书本打开效果 + 欢迎页 + 底部输入框
// 视觉：暖米黄书本风格 · 大圆角 · 柔阴影 · 金色点缀
//
// 2026-09 重构：消息类型/常量/正文渲染/计划卡片/Bubble/Field 拆到 ./chat/*，
// 本文件只保留主组件（顶栏 + 欢迎页 + 消息区 + 输入区）。
import AnnounceSlot from "@/components/announce/AnnounceSlot";
import { useCallback, useEffect, useMemo, useRef, useState, type RefObject } from "react";
import { knowledgeLink } from "@/lib/libraryPins";
import { useRouter } from "next/navigation";
import ShareConversation from "./forum/ShareConversation";
import { pickedConversationArticle } from "@/lib/forumArticle";
import { browserDraftIdentity, createDraft, saveDraft } from "@/lib/forumDraft";
import { useAuth } from "@/lib/hooks/useAuth";
import StudyBuddy from "./chat/StudyBuddy";
import StudyHome from "./chat/StudyHome";
import InputToolsMenu from "./chat/InputToolsMenu";
import VoiceInputBar from "./chat/VoiceInputBar";
import NavIcon from "./NavIcon";
import { api } from "@/lib/api";
import type { IssuedApproval, KbInfo, PracticeAttempt, ToolApprovalRequest } from "@/lib/types";
import { TOOLS_URL, CHAT_ACCEPT, IMAGE_ACCEPT } from "./chat/constants";
import { isPlanRequest } from "./chat/plan";
import { useReadingDock } from "./chat/useReadingDock";
import { clearDraft, useDraft } from "@/lib/hooks/useDraft";
import CapToggles, { type CapValue } from "./chat/CapToggles";
import Bubble from "./chat/Bubble";
import BubbleErrorBoundary from "./chat/BubbleErrorBoundary";
import TurnOutline from "./chat/TurnOutline";
import QueryEnhance from "./chat/QueryEnhance";
import FeedbackModal from "./feedback/FeedbackModal";
import type { ChatAttachment, UiMessage } from "./chat/types";
import ScreenshotCropper, { type CropRect } from "./chat/ScreenshotCropper";
import FilePreviewModal from "./FilePreviewModal";
import AttachmentPreviewModal from "./chat/AttachmentPreviewModal";
import { useVoiceInput } from "./reminders/useVoiceInput";
import {
  clearRecentImages,
  loadRecentImages,
  saveRecentImages,
  type RecentImage,
} from "@/lib/recentImages";
// 与资料库共用同一套大小口径：单文件 100MB / 单次总量 200MB（对齐 api/chat.py、config.UPLOAD_TOTAL_MB）
import { UPLOAD_SINGLE_MB, UPLOAD_TOTAL_MB } from "@/lib/uploadLimits";

// 兼容导出：page.tsx 仍从 "@/components/ChatArea" 引入这些符号
export type { UiMessage, ChatAttachment } from "./chat/types";
export { stripPlanHint } from "./chat/plan";

const aid = () => Math.random().toString(36).slice(2, 10);

const stopMediaStream = (stream: MediaStream | null) => {
  stream?.getTracks().forEach((track) => track.stop());
};

const canvasToBlob = (
  canvas: HTMLCanvasElement,
  type: string,
  quality?: number
): Promise<Blob> =>
  new Promise((resolve, reject) => {
    canvas.toBlob(
      (blob) => (blob ? resolve(blob) : reject(new Error("canvas_to_blob_failed"))),
      type,
      quality
    );
  });

const captureFileName = (prefix: string, ext: string) => {
  const now = new Date();
  const pad = (value: number) => String(value).padStart(2, "0");
  const stamp =
    `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}` +
    `-${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}`;
  return `${prefix}-${stamp}.${ext}`;
};

/**
 * 回答顶边与视口顶部之间留的空隙。
 * 不留会顶到边框上，读第一行时眼睛没有落点；留太多又会显得内容被"推下去"。
 */
const ANCHOR_GAP = 14;

/**
 * 跟随阶段回答底边与视口底部之间留的空隙。
 * 贴死会显得最后一行被裁掉半截，留 18px 读起来有收尾感。
 */
const TAIL_PAD = 18;

/**
 * 锚定后「先让开头留在视口里」的时长（毫秒）。
 *
 * 2026-11-02：原来写死 320ms，实测在手机上几乎等于没有 —— 回答长得比眼睛快，
 * 刚锚好就被下一帧顶走，用户根本来不及确认"这是开头"。1400ms 大约够读完 3 行，
 * 之后才转入跟随。不是越长越好：太长会让"正在写"的反馈断掉。
 */
const ANCHOR_HOLD_MS = 1400;

/**
 * 跟随滚动「追平一段落差」所用的时长（毫秒）。
 *
 * 2026-11-02 第三轮：手机上一行中文约 25~33px，每 0.3~0.4 秒来一行。
 * 原来的「每帧走剩余量 1/3、最多 6 帧」会在 100ms 内把一整行走完然后停 300ms ——
 * 节奏是"弹一下、静一下"，用户原话"一抽一抽"。
 *
 * 现在不管落差多大都用固定时长匀速走完：25px 摊到 280ms，每帧只动 1~2px，
 * 和"下一行什么时候来"基本同拍，观感是内容匀速上移。
 * 取 280ms 而不是更长：再长就跟不上新行，视野会被越拖越远。
 */
const SCROLL_DURATION_MS = 280;

/**
 * 「一屏以上」的落差直接落位，不播动画（2026-11-18）。
 *
 * 上面的匀速追平是为**流式跟随**调的：一行 33px、0.28 秒走完，每帧 1~2px，
 * 眼睛看到的是内容自己往上淌。可它被复用到了「进会话」那条路上 ——
 * 从别的页面回到对话时，`messages` 从空变成整段历史，`scrollHeight` 一口气
 * 多出几千像素，`programScroll` 照样按 280ms 匀速走完：5000px / 280ms ≈ 18px/ms，
 * 一屏内容在一瞬间刷过去。用户的原话是「返回对话框时会出现极强的滑动效果」。
 *
 * 落差的语义本来就分两种：
 *   · 小落差 = 内容长了，视野跟着走 → 该有动画（否则一顿一顿）；
 *   · 大落差 = 换了一个视野（进会话 / 切会话 / 回到最新）→ 动画只会让人晕。
 * 所以用一屏当界：超过 0.9 屏就 `scrollTop = target`，一帧到位、零位移感。
 * 为什么是 0.9 而不是 1：留一点提前量，键盘收起/地址栏伸缩导致可视区变高时
 * 那点差额不该被判成"大落差"。
 */
const JUMP_SCREENS = 0.9;

/* 一次提问的字数上限，必须与后端 ChatRequest.question 的 max_length 对齐
   （api/chat.py 里是 8000）。两边谁改了，这里要跟着改 ——
   前端拦早一步，用户看到的是人话；漏到后端就是 422 + 一串英文。 */
const MAX_QUESTION_CHARS = 8000;

/**
 * 检索条数也换成白话档位。
 * 「topK = 5」没人看得懂，「参考 5 段资料」一看就明白，
 * 顺带把「多参考 = 更全但更慢」的取舍讲清楚。
 */
const TOP_K_MODES = [
  { value: 3, hint: "更快" },
  { value: 5, hint: "均衡" },
  { value: 8, hint: "更全" },
] as const;

/** 输入区拖动把手的首次提示：每台设备只弹一次（2026-12-30 输入区体验优化）。 */
const DOCK_HINT_KEY = "zs.dock.hint.v2";

interface Props {
  messages: UiMessage[];
  sending: boolean;
  /**
   * 回答是否还在**逐字播放**（网络已结束，打字机还在按 18~50 字/秒往外放）。
   *
   * ★ 为什么要单独传：`sending` 只跟网络请求的生死。1300 字的回答模型 2 秒推完，
   *   播放器还要放 30 秒 —— 这 30 秒里 `sending` 已经是 false，停止键就变回了发送键，
   *   而字还在一个个往外冒。用户点"截断"根本找不到按钮，这就是「截断不可用」的真身。
   */
  playing?: boolean;
  /**
   * 两枚能力开关的当前值（受控）。2026-10-31 批 B：四档模式条下架后，
   * 它成了输入区上方**唯一**的能力入口，所以是必填 —— 它要进请求体
   * （use_kb / use_web），住在本组件内部的 state 里就发不出去了。
   */
  capValue: CapValue;
  /** 开关变化。页面层写进 usePrefs，下一轮请求体生效 */
  onCapChange?: (next: CapValue) => void;
  onSend: (question: string, attachments?: ChatAttachment[], display?: string, plan?: boolean, accepted?: () => void, failed?: (sid: string) => void) => void;
  onGeneratePractice?: () => void;
  practiceKbs?: KbInfo[];
  onPracticeAttempt?: (artifactId: string, attempt: PracticeAttempt) => void;
  onPracticeReview?: (artifactId: string, attemptId: string) => Promise<void>;
  onStop: () => void;
  /** 重新生成：传入目标助手消息 id 与原始问题，覆盖原答案而不是追加 */
  onRetry?: (assistantId: string, question: string) => void;
  /** 轻量反馈出口：复制失败、赞踩等，交给页面出 toast */
  onNotice?: (type: "success" | "error" | "info", msg: string) => void;
  topK: number;
  /** 检索条数变化。资料怎么切片是「建库时」的事，在右侧资料库面板按库设置 */
  onTopKChange: (v: number) => void;
  sessionTitle?: string | null;
  onResumeSession?: (sid: string) => void;
  boundKb?: string | null;
  /** 该用户拥有的资料库总数：>0 且当前未绑定时，顶栏给「未绑定」引导提示 */
  kbCount?: number;  kbNameMap?: Record<string, string>;
  onUnbindKb?: () => void;
  kbPanelOpen?: boolean;
  onPickLibrary?: () => void;
  onToggleKbPanel?: () => void;
  /** 窄屏下打开会话列表抽屉 */
  onOpenSidebar?: () => void;
  /** 外部把建议问题预填进输入框（如联网建库后），不自动发送 */
  prefill?: { text: string; ts: number };
  /** 删除某条消息及其所在的一轮对话（user + 后续 assistant） */
  onDeleteTurn?: (msgDbId: number) => void;
  /** 编辑用户消息后重新发送：删除这条及之后的旧对话，再用新文本提问 */
  onEditTurn?: (msgDbId: number, text: string) => Promise<boolean> | boolean;
  /**
   * 批量删除多轮对话（多选模式用）。
   *
   * 返回实际删掉的消息条数，失败返回 null —— 组件用它在删除后决定
   * 「退出选择态」还是「留在原地让用户重试」。不传 = 不显示「管理」入口：
   * 没有删除能力却摆一个选择模式的按钮，比没有这个功能更糟。
   */
  onDeleteTurns?: (msgDbIds: number[]) => Promise<number | null>;
  /** 还有更早的历史没加载：为真才显示「加载更早」。长会话默认只回最近 30 轮 */
  hasMore?: boolean;
  loadingEarlier?: boolean;
  /** 往前翻一页更早的历史（组件负责保住滚动位置，不让视口跳走） */
  onLoadEarlier?: () => Promise<void>;
  /**
   * 把某条用户消息收进资料库。
   *
   * 入口长在消息自己的动作排里（不是右栏、不是资料库页）——这个功能最难的地方
   * 不是能不能存，而是用户想不起来它存在。它必须出现在「刚刚说清楚一件事」
   * 的那一刻，而那一刻用户的视线就在自己那条消息下面。
   */
  onSediment?: (msgDbId: number, text: string, role: "user" | "assistant") => void;
  /**
   * 建库建议卡点了「建库并存入」之后要做什么。
   *
   * 必须由上层刷新资料库列表：卡片只知道「我建成了」，右侧面板和顶部「资料库 N」
   * 各自持有一份早先拉到的列表，不刷新就会出现「卡片说已存进，面板说还没有资料库」
   * —— 用户会以为没成功，又点一遍。
   */
  onKbSaved?: () => void;
  /**
   * ★ 2026-12-06 D3：某条建库建议已定案（建库/忽略/过期），把状态写回消息对象。
   * 不写回的话，终态只活在卡片组件的 useState 里 —— 组件重新挂载就回到初始值，
   * 卡片原样弹回来，用户看到的就是"点了不用了，回来还在问"。
   */
  onProposalSettle?: (messageId: string, status: "confirmed" | "dismissed" | "expired") => void;
  /**
   * 高风险工具确认卡点了「允许执行」并拿到 token（L4）。
   * 透传到 Bubble → ApprovalCard；重发这件事只有页面层能做（会话 / 播放器 /
   * 中止句柄都在那儿），所以这一层只负责往下递，不实现任何逻辑。
   */
  onApproveTool?: (issued: IssuedApproval, req: ToolApprovalRequest) => void;
  /** 地理定位开关状态（开启后发送消息自动带坐标） */
  geoEnabled?: boolean;
  /** 当前定位城市（角标展示用，可能为 null） */
  geoCity?: string | null;
  /** 定位请求进行中：等授权 + IP 兜底最长要 18 秒，期间按钮禁用并转圈 */
  geoPending?: boolean;
  /** 切换定位开关（请求权限 / 关闭），由页面层处理权限与缓存 */
  onToggleGeo?: () => void;
  /** 手填城市的输入框是否展开（定位拿不到时由页面层直接展开，不弹报错） */
  cityEditOpen?: boolean;
  onCityEditOpenChange?: (v: boolean) => void;
  /** 保存手填的城市；传空串表示撤销手填，回到自动定位 */
  onSaveCity?: (name: string) => void;
  /** 当前会话 id：赞踩要按「会话 + 消息 id」落库，否则后端无从归档 */
  pageTicket?: string;
  sessionId?: string | null;
  /** ★ 2026-11-18：额度不再进对话区 —— 顶栏胶囊已拆，见设置页的「今日额度」。
  /** 当前用户 id：新手引导条的「已关闭」状态按人存，换人登录要重新看到 */
  userId?: string | null;
  /**
   * 单次附件份数上限；undefined = 不限（管理员）。
   * 选文件时就在前端拦，避免用户挑完一堆才吃后端 400。
   */
  maxAttachments?: number;
}

export default function ChatArea({
  messages,
  sending,
  playing = false,
  capValue,
  onCapChange,
  onSend,
  // ★ 2026-12-03 重新启用：模型名校验已改成允许覆盖，链路能跑通了，
  // 「快速练习」胶囊接回 composer-acts，不再是未使用参数。
  onGeneratePractice,
  practiceKbs,
  onPracticeAttempt,
  onPracticeReview,
  onStop,
  onRetry,
  onNotice,
  topK,
  onTopKChange,
  sessionTitle,
  boundKb,
  kbCount,
  kbNameMap,
  onUnbindKb,
  kbPanelOpen,
  onPickLibrary,
  onToggleKbPanel,
  onOpenSidebar,
  prefill,
  onDeleteTurn,
  onEditTurn,
  onDeleteTurns,
  hasMore = false,
  loadingEarlier = false,
  onLoadEarlier,
  onSediment,
  onKbSaved,
  onProposalSettle,
  onApproveTool,
  geoEnabled = false,
  geoCity = null,
  geoPending = false,
  onToggleGeo,
  cityEditOpen = false,
  onCityEditOpenChange,
  onSaveCity,
  pageTicket,
  sessionId = null,
  userId = null,
  maxAttachments,
  onResumeSession,
}: Props) {
  const [input, setInput] = useState("");
  // 草稿：切到论坛 / 资料库逛一圈再回来，写了一半的问题还在（内测反馈②）。
  // 必须在 input 之后立刻调用 —— 它要在别的 effect 之前拿到最新的 input 值。
  const slot = sessionId ?? (userId ? "new:" + userId : null);
  useDraft(slot, input, setInput);
  /* ★ 2026-12-02：本地就能拦下的问题（目前是"问题太长"）。
     不弹 alert：那会打断输入、还会丢焦点。放在输入框上方一条即可。
     （合并说明：// 2026-12-01 那版"编辑时才浮出"的 composerFocused
       已按用户要求撤掉，胶囊恢复常驻，这里不再有那个状态。） */
  const [notice, setNotice] = useState<string | null>(null);
  const [showParams, setShowParams] = useState(false);
  // 「自己填」展开：想直接敲数字的少数人才会点
  const [advancedTopK, setAdvancedTopK] = useState(false);
  const [pending, setPending] = useState<ChatAttachment[]>([]);
  /**
   * pending 的同步镜像。setPending 的 updater 里不能做副作用（StrictMode 会跑两遍，
   * toast 会弹两次），所以把「改列表」收敛到 applyPending：先改 ref，再给 React 拷贝。
   */
  const pendingRef = useRef<ChatAttachment[]>([]);
  const applyPending = (next: ChatAttachment[]) => {
    pendingRef.current = next;
    setPending(next);
  };
  const filesBySlot = useRef(new Map<string, ChatAttachment[]>());
  useEffect(() => {
    if (!slot) return;
    applyPending(filesBySlot.current.get(slot) ?? []);
    filesBySlot.current.delete(slot);
    return () => {
      if (pendingRef.current.length) filesBySlot.current.set(slot, pendingRef.current);
    };
  }, [slot]);
  const currentSlot = useRef(slot);
  useEffect(() => { currentSlot.current = slot; }, [slot]);
  const scrollRef = useRef<HTMLDivElement>(null);
  /** 「加载更早」的哨兵：滚到它进视口就自动续一页 */
  const earlierSentinelRef = useRef<HTMLDivElement | null>(null);
  const loadEarlierRef = useRef<() => void>(() => {});
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const attachRef = useRef<HTMLInputElement>(null);
  const galleryRef = useRef<HTMLInputElement>(null);
  const cameraPickerRef = useRef<HTMLInputElement>(null);
  const attachButtonRef = useRef<HTMLButtonElement>(null);
  const desktopAttachRef = useRef<HTMLDivElement>(null);
  const mobileAttachRef = useRef<HTMLDivElement>(null);
  const cameraVideoRef = useRef<HTMLVideoElement>(null);
  const cameraStreamRef = useRef<MediaStream | null>(null);
  const [attachMenuOpen, setAttachMenuOpen] = useState(false);
  const [cameraOpen, setCameraOpen] = useState(false);
  /**
   * 截图框选。getDisplayMedia 只能拿到整帧，所以先把整帧存在 ref 里，
   * 把 dataURL 交给框选层；确认时从同一张 canvas 裁，不再解码第二遍。
   */
  const [shotSource, setShotSource] = useState<{ url: string; width: number; height: number } | null>(null);
  const shotCanvasRef = useRef<HTMLCanvasElement | null>(null);

  /**
   * 语音输入。后端没配密钥就不渲染麦克风 —— 按钮摆着点下去说「还没做」
   * 比根本没有更糟。stream 只是「边说边出字」的增强，缺 APPID 时自动降级。
   */
  const [voiceOn, setVoiceOn] = useState(false);
  const [streamOn, setStreamOn] = useState(false);
  const [voiceLive, setVoiceLive] = useState("");
  useEffect(() => {
    let alive = true;
    api.capture
      .capabilities()
      .then((c) => {
        if (!alive) return;
        setVoiceOn(Boolean(c.voice));
        setStreamOn(Boolean(c.stream));
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, []);
  const voice = useVoiceInput({
    streaming: streamOn,
    onText: (said) => {
      const text = said.trim();
      if (!text) return;
      // 追加而不是覆盖：先打了一半再用说的，不该把打过的字吞掉
      setInput((prev) => (prev.trim() ? `${prev.replace(/\s+$/, "")} ${text}` : text));
      setVoiceLive("");
    },
    onError: (msg) => {
      setVoiceLive("");
      onNotice?.("error", msg);
    },
    onFrame: (frame) => {
      if (frame.type === "partial" || frame.type === "segment") setVoiceLive(frame.text);
      if (frame.type === "done") setVoiceLive("");
    },
  });
  /**
   * 「最近使用」图片（方案 A）：用户选过的图片存本地 IndexedDB，
   * 点「+」第一屏直接铺出来勾选，不用每次都走系统弹窗。
   * recentUrlMap 管理 objectURL 生命周期，面板关闭/卸载时统一 revoke。
   */
  const [recentImages, setRecentImages] = useState<Array<RecentImage & { url: string }>>([]);
  const recentUrlMap = useRef<Map<string, string>>(new Map());
  // 输入历史：↑/↓ 在历史里前后翻，Esc 清空输入框
  // 本地历史用惰性初始值读，不在 effect 里 setState（会触发 react-hooks/set-state-in-effect）
  const [history, setHistory] = useState<string[]>(() => {
    try {
      const raw = typeof localStorage === "undefined" ? null : localStorage.getItem("baomi.history");
      if (!raw) return [];
      const arr = JSON.parse(raw);
      return Array.isArray(arr) ? arr.filter((x) => typeof x === "string").slice(0, 50) : [];
    } catch {
      // 历史是锦上添花，读不到（隐私模式下 localStorage 不可用）不影响主流程
      return [];
    }
  });
  const histIdxRef = useRef(-1); // -1 = 正在编辑草稿
  const draftRef = useRef("");
  /**
   * 多选删除模式（内测反馈③：一个对话里几十条问答，只能一条一条删）。
   *
   * 为什么要"模式"而不是在每条消息上挂勾选框：勾选框常驻会把每条气泡
   * 都往左挤 24px，正常读对话时这些框全是噪音 —— 打字、复制、划选都会碰到。
   */
  const [selectMode, setSelectMode] = useState(false);
  const router = useRouter();
  /** 选中的消息 dbId。存消息而不是"轮"，因为一轮的头是 user 那条，勾的就是它 */
  const [selected, setSelected] = useState<Set<number>>(() => new Set());
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const stickRef = useRef(true);
  const [atBottom, setAtBottom] = useState(true);
  /** 已经锚定过顶部的助理消息 id：锚定只做一次，之后回到正常跟随 */
  const anchoredRef = useRef<string | null>(null);
  /** 程序自己设的 scrollTop 目标：onScroll 靠它区分"用户在滚"和"我们在滚" */
  const progTopRef = useRef<number | null>(null);
  /** 平滑滚动的截止时刻：期间不把滚动事件算成用户意图 */
  const smoothUntilRef = useRef(0);
  /** 锚定后的开头保护截止时刻：这段时间内不跟随，让"开头"在视口里停一会儿 */
  const anchorUntilRef = useRef(0);
  /** 锚定落地的 scrollTop：跟随阶段不能比它更靠上，否则回答还没长满一屏开头就被顶走 */
  const anchoredPosRef = useRef<number | null>(null);
  const scrollRafRef = useRef<number | null>(null);
  /** 我们最后一次把 scrollTop 设成的值。onScroll 用它认领"这是我们自己滚的" ——
   *  比时间窗可靠：手机上 rAF 慢、scroll 事件有延迟，时间窗经常开错。 */
  const appliedTopRef = useRef<number | null>(null);
  /** 本轮正在流式的消息 id。留下它才能分辨"内容自己长高"和"历史加载完" */
  const streamIdRef = useRef<string | null>(null);
  /** 本会话里出现过流式消息。之后的内容长高不许再被"贴底 RO"接管 */
  const everStreamedRef = useRef(false);
  /** 回答顶边的绝对文档坐标：留白/字体/状态条变化时用它把顶边放回原处 */
  const anchorAbsRef = useRef<number | null>(null);
  /** 消息末尾的留白元素：让"回答不足一屏"时也滚得到顶部（详见下方 effect） */
  const tailRef = useRef<HTMLDivElement | null>(null);
  // 从引用角标打开的全文预览（文件名来自 RefSource，kb 用当前会话绑定的）。
  // ★ 2026-12-26 ima 式引用：除文件名外带上页码与原文片段——
  //   预览打开后直接落到引用那一页，并把命中的原文用荧光标出来。
  interface PreviewTarget { name: string; page: number | null; text: string | null; version?: string }
  const [previewFile, setPreviewFile] = useState<PreviewTarget | null>(null);
  /** 待发送 / 已发消息里的附件：点开走本地图片放大或后端临时抽正文 */
  const [previewAttachment, setPreviewAttachment] = useState<ChatAttachment | null>(null);

  // 顶栏「反馈」弹窗。**必须是 useCallback**：FeedbackModal 的 Esc / 焦点 effect
  // 依赖 onClose，每次渲染都换引用会让 effect 反复重跑、把焦点从文本框里抢回来。
  const [fbOpen, setFbOpen] = useState(false);
  const closeFeedback = useCallback(() => setFbOpen(false), []);
  // 联网建库后把建议问题预填进输入框：渲染期基于 prop 调整 state（用 state 去重，避免 ref 在渲染期被读写），
  // 不自动发送，让用户确认/补充后再发
  const [appliedPrefillTs, setAppliedPrefillTs] = useState<number>(-1);
  if (prefill && prefill.ts !== appliedPrefillTs) {
    setAppliedPrefillTs(prefill.ts);
    setInput(prefill.text);
  }

  // 高度自适应统一在这里做：历史回填时也会跟着变高
  useEffect(() => {
    const el = inputRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = Math.min(el.scrollHeight, 160) + "px";
  }, [input]);

  // 进来就能打字：省掉"先点一下输入框"这一步
  useEffect(() => {
    if (window.matchMedia("(pointer:fine)").matches) inputRef.current?.focus({preventScroll:true});
  }, []);

  // 预填建议问题后把焦点送进输入框（仅副作用，不在此 setState）
  useEffect(() => {
    if (!prefill) return;
    inputRef.current?.focus();
  }, [prefill]);

  // 面板打开时才读本地缓存（点「+」的瞬间铺出最近图片）；关闭即释放 objectURL。
  // 用 cancelled 守卫异步回填，避免打开→关闭→再打开时旧请求覆盖新结果。
  useEffect(() => {
    if (!attachMenuOpen) {
      recentUrlMap.current.forEach((url) => URL.revokeObjectURL(url));
      recentUrlMap.current.clear();
      return;
    }
    let cancelled = false;
    void loadRecentImages().then((rows) => {
      if (cancelled) return;
      setRecentImages(
        rows.map((r) => {
          const url = URL.createObjectURL(r.blob);
          recentUrlMap.current.set(r.id, url);
          return { ...r, url };
        }),
      );
    });
    return () => {
      cancelled = true;
    };
  }, [attachMenuOpen]);

  // 卸载兜底：组件销毁时把还活着的 objectURL 全放掉
  useEffect(
    () => () => {
      recentUrlMap.current.forEach((url) => URL.revokeObjectURL(url));
      recentUrlMap.current.clear();
    },
    [],
  );

  useEffect(() => {
    if (!attachMenuOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      setAttachMenuOpen(false);
      requestAnimationFrame(() => attachButtonRef.current?.focus());
    };
    const onPointerDown = (e: PointerEvent) => {
      const target = e.target as Node;
      if (desktopAttachRef.current?.contains(target)) return;
      if (mobileAttachRef.current?.contains(target)) return;
      setAttachMenuOpen(false);
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("pointerdown", onPointerDown);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("pointerdown", onPointerDown);
    };
  }, [attachMenuOpen]);

  // 按时段问候：SSR 与水合各算一次可能跨过整点，首帧用安全默认值，挂载后再校准
  const [greeting, setGreeting] = useState("你好呀");
  useEffect(() => {
    // 挂载后校准问候语：SSR 与水合各算一次时间可能跨过整点，首帧用安全默认值。
    // 这是「客户端才知道的外部状态」的一次性同步，不是派生状态（React 认可的场景）。
    const h = new Date().getHours();
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setGreeting(
      h < 6 ? "夜深了" : h < 11 ? "早上好" : h < 13 ? "中午好" : h < 18 ? "下午好" : "晚上好"
    );
  }, []);

  const pendingImageCount = pending.filter((a) => a.type.startsWith("image/")).length;
  const pendingOtherCount = pending.length - pendingImageCount;
  // 有上限时显示 "3/9"，管理员不限则只显示张数
  const attachCap = maxAttachments ? `/${maxAttachments}` : "";
  const attachNote =
    pendingImageCount > 0 && pendingOtherCount > 0
      ? `${pendingImageCount}${attachCap} 张图片 + ${pendingOtherCount} 个文档将一起解析`
      : pendingImageCount > 0
        ? `${pendingImageCount}${attachCap} 张图片将上传，由视觉模型结合问题一起分析`
        : `${pendingOtherCount} 个文件将提取文字和图片内容`;

  // capValue 是受控 props（页面层持有）：它要进请求体，住在这里就发不出去。
  // 输入框下面那行提示跟着它变 —— 这是四档模式条下架后用户唯一能看到的
  // "这一轮会怎么答"的说明，所以两枚开关的四种组合都要说清楚。
  // 每句都控制在 9 字以内：这行右侧还钉着「Enter 发送 · ↑ 上一条 · Esc 清空」，
  // 390px 下超了就被截成「…」（第一版「先翻你的资料库，不够再上网」就被截）


  // 程序滚动：同一帧里多次触发只落一次，且把目标值记下来供 onScroll 认领
  //
  // ★ 2026-11-02 第二次重做（手机端「还是在底部一抽一抽」）：
  //   上一版是「每帧走剩余量的 1/3，最多 6 帧后直接 snap 到位」。线上采样暴露了问题：
  //   一行中文约 33px，先在 ~100ms 内一口气走完 6 帧，然后停 300ms 等下一行 ——
  //   节奏是「弹一下、静一下、弹一下」。桌面一行字多（~40 字），0.9 秒才弹一次，
  //   察觉不到；手机一行只有 21 字，0.4 秒弹一次，就成了"一抽一抽"。
  //   实测位移分布：一共 732 个 50ms 采样点，只有 108 个点在动（15%），
  //   动的那些中位 16.5px、90 分位 25px —— 典型的"脉冲式"位移。
  //
  //   现在的做法：**匀速追平**。不管落差是 25px 还是 800px，都在固定的
  //   SCROLL_DURATION_MS 内以恒定速度走完 —— 每帧的步长完全一样，
  //   视觉上是一条匀速上移的带子，而不是"起步一冲、尾巴拖沓"。
  //
  //   ★ 为什么不用指数缓动（试过，不行）：指数缓动第一帧就走掉剩余量的 20%，
  //     25px 的一行会变成「100ms 内冲 20px，然后 3px、1px」—— 还是起步一顿。
  //     实测缓动版：25px 分成 20/3/1 三段；匀速版每一帧都是 1~2px。
  //   ★ 为什么必须按时间算、不能按帧数算：手机 60fps、ProMotion 120fps、
  //     无头浏览器甚至 240fps，同一个"每帧走固定比例"在不同设备上速度差 4 倍。
  //     （这条是踩出来的：探针里量到帧间隔中位 4.2ms ≈ 240fps。）
  const programScroll = useCallback((el: HTMLDivElement, top: number) => {
    const max = Math.max(0, el.scrollHeight - el.clientHeight);
    const target = Math.max(0, Math.min(top, max));
    progTopRef.current = target;
    // 一屏以上的落差直接落位（见 JUMP_SCREENS 的注释）。
    // 必须先撤掉还在跑的动画：否则它下一帧读到新的 progTopRef 会从半路接着走。
    if (Math.abs(target - el.scrollTop) > el.clientHeight * JUMP_SCREENS) {
      if (scrollRafRef.current != null) {
        cancelAnimationFrame(scrollRafRef.current);
        scrollRafRef.current = null;
      }
      el.scrollTop = target;
      appliedTopRef.current = el.scrollTop;
      return;
    }
    // 已经在追赶：让循环自己读最新的 progTopRef，不要重排（重排会把
    // 走了一半的位移丢掉，反而更抖）
    if (scrollRafRef.current != null) return;

    let lastT = 0;
    const tick = (now: number) => {
      scrollRafRef.current = null;
      const goal = progTopRef.current;
      if (goal == null) return;
      // 追赶途中用户可能已经接管了（手指比 rAF 快），这时立刻让开
      if (!stickRef.current) return;
      // 首帧没有上一帧时间，按 16ms 估；切后台再回来 dt 可能上千毫秒，
      // 夹到 64ms 免得一下子跳过头
      const dt = lastT ? Math.min(now - lastT, 64) : 16;
      lastT = now;
      const cur = el.scrollTop;
      const diff = goal - cur;
      if (Math.abs(diff) <= 0.6) {
        el.scrollTop = goal;
        appliedTopRef.current = el.scrollTop;
        return;
      }
      // 速度 = 剩余量 / 固定时长；落差越大走得越快，但**全程匀速**。
      // 下限 0.02px/ms 只为避免极小落差拖太久。
      const speed = Math.max(0.02, Math.abs(diff) / SCROLL_DURATION_MS);
      const step = Math.sign(diff) * Math.min(Math.abs(diff), dt * speed);
      el.scrollTop = cur + step;
      // 记下"我们刚把它设成了多少"，onScroll 靠这个认领自己的位移。
      // 比时间窗可靠：手机上 rAF 慢、scroll 事件有延迟，时间窗经常开错。
      appliedTopRef.current = el.scrollTop;
      scrollRafRef.current = requestAnimationFrame(tick);
    };
    scrollRafRef.current = requestAnimationFrame(tick);
  }, []);

  // 直接落位：不播动画、不等下一帧（2026-11-18）。
  //
  // 和 programScroll 的分工：programScroll 回答「内容长了，视野怎么跟」，
  // 这里回答「换了一个视野」（进会话 / 切会话 / 从别的页面回来）。
  // 后者不能有动画 —— 落差几千像素时，任何"走完"的过程都是一次白光。
  // 顺手把 appliedTopRef 写上，onScroll 才不会把这一下当成用户接管。
  const settleScroll = useCallback((el: HTMLDivElement, top: number) => {
    const max = Math.max(0, el.scrollHeight - el.clientHeight);
    const target = Math.max(0, Math.min(top, max));
    if (scrollRafRef.current != null) {
      cancelAnimationFrame(scrollRafRef.current);
      scrollRafRef.current = null;
    }
    progTopRef.current = target;
    el.scrollTop = target;
    appliedTopRef.current = el.scrollTop;
  }, []);

  // 尾部留白：让「回答不足一屏」时也滚得到顶部（2026-11-02 重做版）
  //
  // 为什么必须有它：内容总高不足一屏时 maxScrollTop 太小，把回答顶边锚到视口顶
  // 会被浏览器 clamp 掉 —— 结果回答只能贴在视口最下方一字一字长出来，
  // 用户看到的就是"回答一直在屏幕最下面"。实测（390×844）：回答 121px 时
  // 顶边停在 y=505（视口 580），而不是应有的 y=75。
  //
  // ★ 为什么上一版会"一抽一抽"、这一版不会：
  //   上一版在渲染 effect 里每帧 `getBoundingClientRect()` 量一次气泡高度。
  //   DOM 还没更新时量到旧值或 0，tail 就瞬间跳几百像素（实测单次 517px）；
  //   tail 一改 scrollHeight，浏览器立刻把 scrollTop 夹回去 —— 这就是抽搐。
  //   这版改用 ResizeObserver：只在气泡**尺寸真的变了**之后才回调，量的是新值。
  //   于是「气泡高度 + 留白 = 一屏」恒成立，scrollHeight 恒定，scrollTop 不动。
  //
  //   效果：回答在下方"填满"这段留白，顶边稳稳停在视口顶部，一直到写满一屏
  //   才开始跟随 —— 正是豆包那种从上往下淌的观感。
  const lastMsg = messages[messages.length - 1];
  const lastId = lastMsg?.id ?? "";
  const lastStreaming = !!lastMsg?.streaming;
  useEffect(() => {
    const el = scrollRef.current;
    const tail = tailRef.current;
    if (!el || !tail) return;
    const node =
      lastStreaming && lastId
        ? el.querySelector<HTMLElement>(`[data-mid="${lastId}"]`)
        : null;
    if (!node) {
      tail.style.height = "0px";
      return;
    }
    const apply = () => {
      const bh = node.getBoundingClientRect().height;
      const h = Math.max(0, Math.round(el.clientHeight - bh));
      if (Math.abs((parseFloat(tail.style.height) || 0) - h) > 1) {
        tail.style.height = `${h}px`;
      }
      // ★ 11-21 第五次修正：tail 一改，scrollHeight 立刻变，浏览器会把贴着底的
      // scrollTop 夹回去。线上探针实测：气泡从「思考中」换成第一个字时高度少 100px，
      // top 82389 → 82332（新 max），onScroll 拿它和上一次写入值一比就判成"用户接管"，
      // stick 关掉，后面 12 秒的流式内容再也不跟 —— 这正是"只在拆解任务时跳一下，
      // 之后停在原处 + 一直上下跳"的真身。留白是我们改的，这一下必须当场认领：
      // 把视野放回锚点（保护期内）或至少把当前值登记成"我们设的"。
      if (stickRef.current && streamIdRef.current === lastId) {
        const target =
          performance.now() < anchorUntilRef.current && anchorAbsRef.current != null
            ? Math.max(
                0,
                Math.min(anchorAbsRef.current - ANCHOR_GAP, el.scrollHeight - el.clientHeight)
              )
            : null;
        if (target != null) el.scrollTop = target;
        appliedTopRef.current = el.scrollTop;
        progTopRef.current = el.scrollTop;
      }
    };
    apply();
    const ro = new ResizeObserver(apply);
    ro.observe(node);
    return () => ro.disconnect();
    // 只在「哪一条在流式」变化时重建，内容增长交给 ResizeObserver ——
    // 依赖 messages 会让每个 token 都重建一次 observer。
  }, [lastId, lastStreaming]);

  // 新消息 / 新一段文字进来时的视野策略（2026-11-01 重写）
  //
  // 改动前是每来一个字 `scrollTop = scrollHeight` —— 实测 131 个采样点里 130 个
  // 「距底 ≤2px」。1080×629 的窗口下可视区只有 350px，一条 953px 的回答从第一个字
  // 开始，顶边就在视口上方 185px：用户从头到尾只看得见最后一行。这不是流式坏了，
  // 是视野落点错了。
  //
  // 现在的策略（对齐豆包）：
  //   ① 一条回答的**第一个字**出现时，把这条气泡的顶边放到视口顶部（留 14px），
  //      而不是贴底 —— 贴底意味着第 1 行永远落在视口最下方，越写越往上跑。
  //      回答不足一屏时靠尾部留白（见上方 effect）补出滚动余量，同样能锚到顶。
  //   ② 锚完先停 ANCHOR_HOLD_MS，让开头在视口里待够，再转入跟随；
  //   ③ 跟随阶段让回答底边贴视口底，文字由 typewriter 按阅读速度往外放；
  //   ④ 用户一旦上滚（stickRef=false）就彻底冻结，视野归他。
  //
  // 空态（欢迎页）仍然跳过：欢迎页比可视区高，滚到底会把标题推出视口。
  useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    if (messages.length === 0) {
      anchoredRef.current = null;
      anchoredPosRef.current = null;
      programScroll(el, 0);
      return;
    }
    const last = messages[messages.length - 1];
    // ★ 只有「本轮正在流式」的那条才锚定（2026-11-02 第四次修正，11-21 第五次补强）。
    //   历史消息落库后 streaming=false，切会话的落点由下面那条 effect 负责 ——
    //   所以只看 streaming 就能把历史排除掉，不必再额外要求 content 有字。
    //   ★ 关键（11-21）：去掉 content.length>0。
    //   空回答刚插入时是 thinking-loader（content 还是 ""），此刻就该锚到顶部；
    //   原来的判定要等第一个字才锚，实测那几秒视野停在上一轮底部，
    //   用户第一眼看到的是「思考中 + 大片留白」，正是"流式结束后才跳转"的真身。
    const isNewStream =
      last?.role === "assistant" && last.streaming && anchoredRef.current !== last.id;
    if (isNewStream) {
      streamIdRef.current = last.id;
      everStreamedRef.current = true;
    }
    // 新一轮开始就重新接管视野：正常提问的 submit() 已经设了 stickRef，
    // 但「重新生成」「L4 允许重发」直接走页面层 sendMessage，绕过 submit ——
    // 这里兜住它们，否则用户上滚看历史后重试，锚定会被 stickRef 门控挡掉。
    if (isNewStream && !stickRef.current) {
      stickRef.current = true;
      setAtBottom(true);
    }
    if (!stickRef.current) return;

    if (isNewStream) {
      const node = el.querySelector<HTMLElement>(`[data-mid="${last.id}"]`);
      if (node) {
        // ★ 标记必须放在"确认拿到节点"之后（2026-11-02）：
        //   原来先设 anchoredRef 再找节点，第一个 token 那一帧如果 DOM 还没挂上
        //   （querySelector 返回 null），这次锚定机会就**永久丢掉**了 ——
        //   后续每一帧都因为 id 相同而跳过锚定，回答只能贴在最底下长出来。
        anchoredRef.current = last.id;
        // ★ 先把留白**同步**补上，再算滚动范围（2026-11-02 关键修复）。
        //   留白平时由 ResizeObserver 异步设置，第一个 token 落地那一帧它还是 0，
        //   于是这一刻的 scrollHeight 少了一段，max 不够，锚定被 clamp ——
        //   实测回答顶停在 y=503（视口 580）而不是 y=76，看起来就是"贴着最底下写"。
        //   写 style 后立刻读 scrollHeight 会强制一次同步 layout，取到的就是新值。
        const tailEl = tailRef.current;
        if (tailEl) {
          const th = Math.max(
            0,
            Math.round(el.clientHeight - node.getBoundingClientRect().height)
          );
          tailEl.style.height = `${th}px`;
        }
        const rect = node.getBoundingClientRect();
        const elRect = el.getBoundingClientRect();
        // 绝对坐标先记下来：后面 tail / 字体 / 状态条改高度时，靠它把顶边放回来。
        anchorAbsRef.current = rect.top - elRect.top + el.scrollTop;
        const max = Math.max(0, el.scrollHeight - el.clientHeight);
        // ★ 用「相对当前位置的增量」而不是「绝对 scrollTop」（2026-11-02 第三次修正）。
        //   绝对值的算法依赖 rel 与 max 的精确对齐，tail 是异步写入的，
        //   差一截就被 clamp，实测偏移 428px（回答顶停在 504 而不是 76）。
        //   增量只关心"回答顶边现在在视口哪儿、要上移多少"，不受 scrollHeight 影响。
        const delta = rect.top - elRect.top - ANCHOR_GAP;
        const target = Math.max(0, Math.min(el.scrollTop + delta, max));
        if (typeof window !== "undefined") {
          (window as unknown as Record<string, unknown>).__anchorDbg = {
            rectTop: Math.round(rect.top),
            elTop: Math.round(elRect.top),
            delta: Math.round(delta),
            from: Math.round(el.scrollTop),
            to: Math.round(target),
            max,
            sh: el.scrollHeight,
            ch: el.clientHeight,
            tail: tailEl ? tailEl.style.height : "no-tail",
          };
        }
        // ★ 必须同步落地，不能排进 rAF：下一个 token 通常 16ms 内就到，
        //   进来又会调 programScroll 把排队的这一帧 cancel 掉 ——
        //   实测就是这样：锚定永远被取消，用户看到的仍是 -113px 的末尾。
        progTopRef.current = target;
        if (scrollRafRef.current != null) {
          cancelAnimationFrame(scrollRafRef.current);
          scrollRafRef.current = null;
        }
        el.scrollTop = target;
        // 同上：这一下也是我们自己设的，onScroll 必须认得，否则锚定刚落地的
        // scroll 事件会把 stick 关掉，后面每个字都不再跟随。
        appliedTopRef.current = el.scrollTop;
        anchoredPosRef.current = target;
        // 开头护住一会儿：内容长得比视线快，刚锚好就被下一帧顶走的话，
        // 用户连"这行是开头"都没看清。
        anchorUntilRef.current = performance.now() + ANCHOR_HOLD_MS;
        return;
      }
    }
    // 还没到跟随时间：让开头留在视口里
    if (performance.now() < anchorUntilRef.current) return;

    // ★★ 11-21 第六次修正：跟随目标从「底边贴视口底」改成「顶边钉在 ANCHOR_GAP」。
    //
    //   为什么必须改：全程探针实测（390×633，回答从 6 字涨到 499 字）——
    //     顶边 lastTop: 14 →(7s)45 →(16s)-26 →(25s)-544
    //   旧目标 want = 气泡底边 - 视口高 + TAIL_PAD。气泡一旦长过一屏，底边贴底
    //   就意味着顶边必然被顶出视口。用户看到的正是「开头一闪而过、视野钉在回答
    //   末尾、文字还在往上跑」——和"只在完成后才跳 / 定位到错误位置"是同一个病。
    //   锚定 effect 把顶边钉到 14，跟随 effect 又按底边把它拽走：两个目标打架。
    //
    //   新做法：每帧量当前气泡顶边的绝对文档坐标，滚动到让它停在 ANCHOR_GAP。
    //   顶边坐标 = 视口内相对位置 + scrollTop，和 el.scrollTop 无关，稳定可复现。
    //   tail 撑出的余量保证短回答也滚得到这个位置（见上方 tail effect）。
    //   气泡已经整条装进视口（底边 < 视口底 - TAIL_PAD）时不再滚，避免空转。
    const node = last ? el.querySelector<HTMLElement>(`[data-mid="${last.id}"]`) : null;
    if (node) {
      const box = node.getBoundingClientRect();
      const elBox = el.getBoundingClientRect();
      // ★ 顶边锚定只用于「本会话流过的那条」。历史消息进入 / 切会话时本会话没流过，
      //   anchorAbsRef 是 null —— 这时必须沿用底边贴底，否则历史最后一条被锚到视口
      //   顶部 14px，长会话一进来就停在半截（实测 70 条会话 top=0、离底部 68632px）。
      if (anchorAbsRef.current != null && streamIdRef.current === last.id) {
        const topAbs = box.top - elBox.top + el.scrollTop; // 气泡顶边的绝对文档坐标
        const want = topAbs - ANCHOR_GAP;
        const floor = anchoredPosRef.current ?? 0;
        // 气泡底边还在视口内、留白够：说明整条已可见，不必再动滚动条。
        const bottomInView = box.bottom - elBox.top <= el.clientHeight - TAIL_PAD;
        if (bottomInView) {
          programScroll(el, Math.max(0, Math.min(want, floor)));
        } else {
          programScroll(el, Math.max(floor, want));
        }
      } else {
        // 历史消息 / 无锚点：底边贴视口底，和切会话贴底 effect 一致。
        const bottom = box.bottom - elBox.top + el.scrollTop;
        programScroll(el, Math.max(0, bottom - el.clientHeight + TAIL_PAD));
      }
      return;
    }
    programScroll(el, el.scrollHeight);
  }, [messages, programScroll]);

  // 切换会话 / 再次进入对话时强制回到底部，否则会停在上一会话的滚动位置。
  // ★ 11-21：主键改用页面层传进来的 sessionId，而不是只认首条消息 id ——
  //   「新建会话 → 第一条消息 + 回答占位同一帧到达」时，锚定 effect（在前面）刚
  //   把视野放到回答顶部，首条消息 id 的变化又让这里贴回底部；两条 effect 抢同一个
  //   scrollTop，表现就是"只在思考阶段跳一下，后面钉在底部"。sessionId 是换会话的
  //   事实来源，firstId 只作为「同一会话历史从空回填」的兜底。
  const firstId = messages[0]?.id ?? "";
  const prevFirstRef = useRef(firstId);
  const prevSessionRef = useRef(sessionId);
  useEffect(() => {
    const sessionChanged = sessionId !== prevSessionRef.current;
    const firstChanged = firstId !== prevFirstRef.current;
    if (!sessionChanged && !firstChanged) return;
    prevSessionRef.current = sessionId;
    prevFirstRef.current = firstId;
    const tailMsg = messages[messages.length - 1];
    const streamActive = tailMsg?.role === "assistant" && tailMsg.streaming;
    stickRef.current = true;
    anchoredRef.current = null;
    anchoredPosRef.current = null;
    everStreamedRef.current = !!streamActive;
    if (streamActive) {
      // 新一轮已经由上面的 effect 锚好了；这里再贴底会把锚点冲掉。
      // 锚定坐标也留着 —— 下一帧 tail 改高度时靠它把回答顶边放回去。
      streamIdRef.current = tailMsg.id;
      return;
    }
    anchorAbsRef.current = null;
    streamIdRef.current = null;
    anchorUntilRef.current = 0;
    // 换视野是外部事件（会话 id 变了），不是派生状态；这里同步收起按钮不会级联。
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setAtBottom(true);
    const el = scrollRef.current;
    // ★ 2026-11-18：这里必须直接落位，不能走 programScroll。
    //   它是「从别的页面回到对话」时唯一会滚的一次 —— 历史从空到满，
    //   落差常常几千像素，交给 280ms 匀速动画就是用户说的"极强的滑动效果"。
    if (el) settleScroll(el, el.scrollHeight);
  }, [sessionId, firstId, messages, settleScroll]);

  // 内容**自己**长高之后继续贴底（2026-11-18）
  //
  // 上面那条 effect 只在「首条消息换了」那一刻落一次位，可那一刻的 scrollHeight
  // 并不是最终的：自托管字体是 swap 的，先用回退字体排一遍版，字体到位后整段重排。
  // 实测（390×844，线上 164 条的会话）：落位时 scrollHeight=79952、scrollTop=79319
  // 正好贴底；260ms 后 scrollHeight 变成 82405 —— scrollTop 一动不动，
  // 于是视野停在离末尾 1802px 的地方。用户的原话是「强制刷新后停在中间某条
  // 历史对话上」，看到的就是这几屏。
  //
  // 谁来收这个尾：ResizeObserver 盯内容容器（不是滚动容器 —— 后者的盒子尺寸
  // 不随内容变）。只在三种情况下按住不动：
  //   ① 用户自己上滚过（stickRef=false）→ 视野归他，不许拽回来；
  //   ② 还在流式 → 锚定/跟随那套有自己的节奏，这里插手会和它打架；
  //   ③ 空态欢迎页（没有 [data-mid]）→ 它比一屏高，拽到底会把标题顶出视口。
  // `data-streaming` 是 DOM 里"这一条正在流式"的唯一事实来源（见 chat/Bubble.tsx），
  // 用它而不是 React state：Observer 回调可能赶在 effect 之前跑，读 state 会拿到旧值。
  useEffect(() => {
    const el = scrollRef.current;
    const inner = el?.firstElementChild as HTMLElement | null;
    if (!el || !inner) return;
    const ro = new ResizeObserver(() => {
      if (!stickRef.current) return;
      if (!el.querySelector("[data-mid]")) return;
      if (el.querySelector('[data-streaming="true"]')) return;
      // ★ 11-21：本会话流过一次之后，回答末尾的工具条 / 操作按钮 / 来源卡还会
      // 陆续落地，RO 每一下都贴 scrollHeight 就会把刚锚好的视野反复拽到底 ——
      // 用户说的"输出时一直上下跳"。这个 RO 只负责「进入会话时历史加载完」那一截。
      if (everStreamedRef.current) return;
      settleScroll(el, el.scrollHeight);
      // 贴回去了就把「回到最新」收掉：它只在 onScroll 里更新，而这一下是程序滚的
      // （onScroll 认领之后直接 return），不补这一句就会出现"已经在最底下，
      // 按钮还挂着说回到最新"—— 实测截图里就是这样。
      setAtBottom(true);
    });
    ro.observe(inner);
    return () => ro.disconnect();
  }, [settleScroll]);

  const onScroll = useCallback(() => {
    const el = scrollRef.current;
    if (!el) return;
    // ① 这就是我们上一帧刚设进去的值 —— 认领，直接返回。
    //   ★ 原来判的是「落点离目标 <= 4px」，但平滑追赶途中 scrollTop 离目标
    //     还有几十像素，判定必然失败 → 被当成"用户接管" → cancelAnimationFrame
    //     把正在跑的动画掐掉。手机上 rAF 慢，动画本来就跑不完，于是每次都是
    //     「挪一点 → 被掐 → 攒够再挪一点」，这就是底部那种一抽一抽。
    //     改成比对"我们设过的值"，和动画进行到哪一步无关。
    const applied = appliedTopRef.current;
    if (applied != null && Math.abs(el.scrollTop - applied) <= 2) return;

    // 平滑滚动途中（点「回到最新」）：朝目标靠近的过程不该算成"用户接管"，
    // 否则按钮会在中途闪一下又冒出来
    if (smoothUntilRef.current && performance.now() < smoothUntilRef.current) {
      const goal = progTopRef.current ?? 0;
      if (Math.abs(el.scrollTop - goal) <= 2) {
        smoothUntilRef.current = 0;
        progTopRef.current = null;
      }
      return;
    }

    // ★ 11-21：这里**不再**用位置去猜"用户在滚"。
    //   流式时 tail / 气泡 / 字体每帧都在改 scrollHeight，浏览器夹一次 scrollTop
    //   就会和 appliedTopRef 差几十像素；在位置层面无从分辨"用户上滚"和"被夹了一下"。
    //   线上实测就是后者把 stick 关掉，导致整轮回答不再跟随。用户接管改由滚轮 /
    //   触摸 / 方向键这些**输入事件**显式判定（见 takeOver），scroll 事件只更新按钮。
    const near = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
    setAtBottom((prev) => (prev === near ? prev : near));
  }, []);

  // 用户主动接管视野：只有真实输入才走到这里，程序改高度导致的 clamp 不会误伤。
  const takeOver = useCallback(() => {
    if (!stickRef.current) return;
    stickRef.current = false;
    anchorUntilRef.current = 0;
    appliedTopRef.current = null;
    progTopRef.current = null;
    if (scrollRafRef.current != null) {
      cancelAnimationFrame(scrollRafRef.current);
      scrollRafRef.current = null;
    }
  }, []);

  // 键盘翻页也算用户接管（输入框里打字不算 —— 那是发问题，不是看历史）。
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if (t?.closest("input,textarea,[contenteditable='true']")) return;
      if (["ArrowUp", "ArrowDown", "PageUp", "PageDown", "Home", "End", " "].includes(e.key)) {
        takeOver();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [takeOver]);

  const scrollToBottom = useCallback(() => {
    const el = scrollRef.current;
    if (!el) return;
    stickRef.current = true;
    setAtBottom(true);
    const target = Math.max(0, el.scrollHeight - el.clientHeight);
    progTopRef.current = target;
    smoothUntilRef.current = performance.now() + 700;
    el.scrollTo({ top: target, behavior: "smooth" });
  }, []);

  // ---- 对话目录（跳回前面某一问）----
  // 只把「用户提问」当锚点：回答归到它上面那一问，和 DeepSeek 的目录一致。
  const turns = useMemo(
    () =>
      messages
        .filter((m) => m.role === "user")
        .map((m, i) => ({
          mid: m.id,
          n: i + 1,
          text: (m.content || "").replace(/\s+/g, " ").trim() || "（附件提问）",
        })),
    [messages]
  );
  // 刻度位置随内容变化，流式期间每来一批 token 都得重量（组件内防抖 120ms）
  const outlineKey = `${messages.length}:${messages[messages.length - 1]?.content?.length ?? 0}`;

  const jumpToTurn = useCallback((mid: string) => {
    const el = scrollRef.current;
    if (!el) return;
    const node = el.querySelector<HTMLElement>(`[data-mid="${mid}"]`);
    if (!node) return;
    const top = node.getBoundingClientRect().top - el.getBoundingClientRect().top + el.scrollTop;
    const target = Math.max(0, Math.min(top - ANCHOR_GAP, el.scrollHeight - el.clientHeight));
    // ★ 先把「跟随」关掉再滚：回答还在流式时，跟随逻辑每来一个字就会把视野拽回底部,
    //   不关的话用户刚跳上去立刻被拉下来 —— 这正是最容易回归的地方。
    stickRef.current = false;
    anchoredRef.current = null;
    anchorUntilRef.current = 0;
    if (scrollRafRef.current != null) {
      cancelAnimationFrame(scrollRafRef.current);
      scrollRafRef.current = null;
    }
    progTopRef.current = null;
    // 清掉「上一帧是我们设的」那条豁免，让 onScroll 按新位置重算 stick
    appliedTopRef.current = null;
    el.scrollTo({ top: target, behavior: "smooth" });
  }, []);

  const addFiles = (files: FileList | File[]) => {
    const arr = Array.from(files);
    if (arr.length === 0) return;
    const next = [...pendingRef.current];
    const singleLimit = UPLOAD_SINGLE_MB * 1024 * 1024;
    const totalLimit = UPLOAD_TOTAL_MB * 1024 * 1024;
    let overflow = 0;
    let tooBig = 0;
    let totalOver = 0;
    for (const f of arr) {
      // 先去重再看上限：满额时重选同一批不该被算成「多出来的」
      if (next.some((a) => a.name === f.name && a.size === f.size)) continue;
      // 选完当场挡：别等传完 100MB 才被后端拒绝，白等还费流量
      if (f.size > singleLimit) {
        tooBig += 1;
        continue;
      }
      if (maxAttachments !== undefined && next.length >= maxAttachments) {
        overflow += 1;
        continue;
      }
      const used = next.reduce((s, a) => s + a.size, 0);
      if (used + f.size > totalLimit) {
        totalOver += 1;
        continue;
      }
      next.push({
        id: aid(),
        name: f.name,
        type: f.type || "application/octet-stream",
        size: f.size,
        url: URL.createObjectURL(f),
        file: f,
      });
    }
    const notices: string[] = [];
    if (tooBig > 0) {
      notices.push(`单个附件最大 ${UPLOAD_SINGLE_MB}MB，有 ${tooBig} 个超过上限没有加上`);
    }
    if (totalOver > 0) {
      notices.push(`本次附件总大小超过 ${UPLOAD_TOTAL_MB}MB，有 ${totalOver} 个没有加上，请分批发送`);
    }
    if (overflow > 0) {
      notices.push(`一次最多上传 ${maxAttachments} 个附件，多出来的 ${overflow} 个没有加上`);
    }
    if (notices.length > 0) onNotice?.("info", notices.join("；"));
    applyPending(next);
    // 图片存进「最近使用」缓存（非阻塞、失败静默），下次点「+」可直接勾选。
    // 只对真正加进去的图片做缓存：被去重/超限挡掉的不该占据最近列表。
    const addedImages = arr.filter(
      (f) => f.type.startsWith("image/") && next.some((a) => a.name === f.name && a.size === f.size),
    );
    if (addedImages.length > 0) void saveRecentImages(addedImages);
  };

  useEffect(() => {
    const ticket = sessionId || pageTicket;
    if (!ticket || !userId) return;
    const item = takePage(userId, ticket);
    if (item) {
      addFiles([item.file]);
      queueMicrotask(() => setInput(old => old.trim() ? old + "\n" + item.prompt : item.prompt));
    }
  }, [sessionId, pageTicket, userId, addFiles]);

  const chooseAttachments = (ref: RefObject<HTMLInputElement | null>) => {
    setAttachMenuOpen(false);
    ref.current?.click();
  };

  const openCamera = () => {
    setAttachMenuOpen(false);
    if (window.matchMedia("(max-width: 899px)").matches) {
      cameraPickerRef.current?.click();
      return;
    }
    setCameraOpen(true);
  };

  const captureScreenshot = async () => {
    setAttachMenuOpen(false);
    if (!navigator.mediaDevices?.getDisplayMedia) {
      onNotice?.("info", "当前浏览器不支持截图提问，请改用上传图片");
      return;
    }
    let stream: MediaStream | null = null;
    try {
      // ★ 不传 preferCurrentTab：传了会把浏览器选择器锁死在当前标签页，
      // 别的软件窗口和整个屏幕都选不到（用户反馈「只能截平台自己的内容」）。
      // 留空约束，让 Edge/Chrome 自己列出「标签页 / 窗口 / 整个屏幕」三种。
      stream = await navigator.mediaDevices.getDisplayMedia({ video: true, audio: false });
      const video = document.createElement("video");
      video.srcObject = stream;
      video.muted = true;
      video.playsInline = true;
      await video.play();
      if (video.videoWidth === 0 || video.videoHeight === 0) {
        await new Promise<void>((resolve) => {
          video.addEventListener("loadedmetadata", () => resolve(), { once: true });
        });
      }
      await new Promise<void>((resolve) => requestAnimationFrame(() => resolve()));
      const longest = Math.max(video.videoWidth, video.videoHeight);
      const scale = longest > 2400 ? 2400 / longest : 1;
      const canvas = document.createElement("canvas");
      canvas.width = Math.max(1, Math.round(video.videoWidth * scale));
      canvas.height = Math.max(1, Math.round(video.videoHeight * scale));
      const ctx = canvas.getContext("2d");
      if (!ctx) throw new Error("canvas_context_failed");
      ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
      // 先停共享再弹框选层：否则浏览器顶部的「正在共享」条会压在框选层上面。
      shotCanvasRef.current = canvas;
      setShotSource({
        url: canvas.toDataURL("image/png"),
        width: canvas.width,
        height: canvas.height,
      });
    } catch (error) {
      const name = error instanceof DOMException ? error.name : "";
      if (name !== "NotAllowedError" && name !== "AbortError") {
        onNotice?.("error", "截取画面失败，请重试或改用上传图片");
      }
    } finally {
      stopMediaStream(stream);
    }
  };

  const closeScreenshot = () => {
    shotCanvasRef.current = null;
    setShotSource(null);
  };

  const confirmScreenshot = async (rect: CropRect) => {
    const source = shotCanvasRef.current;
    if (!source) return;
    const out = document.createElement("canvas");
    out.width = Math.max(1, Math.min(rect.w, source.width - rect.x));
    out.height = Math.max(1, Math.min(rect.h, source.height - rect.y));
    const ctx = out.getContext("2d");
    if (!ctx) return;
    ctx.drawImage(source, rect.x, rect.y, out.width, out.height, 0, 0, out.width, out.height);
    try {
      const blob = await canvasToBlob(out, "image/png");
      const file = new File([blob], captureFileName("截图", "png"), { type: "image/png" });
      addFiles([file]);
      onNotice?.("success", "截图已添加，可继续补充问题后发送");
    } catch {
      onNotice?.("error", "截取画面失败，请重试或改用上传图片");
    } finally {
      closeScreenshot();
    }
  };

  useEffect(() => {
    if (!cameraOpen) return;
    let cancelled = false;
    const open = async () => {
      if (!navigator.mediaDevices?.getUserMedia) {
        setCameraOpen(false);
        onNotice?.("info", "当前浏览器无法打开相机，请改为上传图片");
        return;
      }
      try {
        const stream = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: "user" },
          audio: false,
        });
        if (cancelled) {
          stopMediaStream(stream);
          return;
        }
        cameraStreamRef.current = stream;
        if (cameraVideoRef.current) {
          cameraVideoRef.current.srcObject = stream;
          await cameraVideoRef.current.play();
        }
      } catch {
        if (cancelled) return;
        setCameraOpen(false);
        onNotice?.("info", "无法打开相机，请检查浏览器权限或直接上传图片");
      }
    };
    void open();
    return () => {
      cancelled = true;
      stopMediaStream(cameraStreamRef.current);
      cameraStreamRef.current = null;
    };
  }, [cameraOpen, onNotice]);

  const captureCameraPhoto = async () => {
    const video = cameraVideoRef.current;
    if (!video || video.videoWidth === 0 || video.videoHeight === 0) {
      onNotice?.("info", "相机画面还没准备好，请稍等再拍");
      return;
    }
    try {
      const canvas = document.createElement("canvas");
      canvas.width = video.videoWidth;
      canvas.height = video.videoHeight;
      const ctx = canvas.getContext("2d");
      if (!ctx) throw new Error("canvas_context_failed");
      ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
      const blob = await canvasToBlob(canvas, "image/jpeg", 0.9);
      const file = new File([blob], captureFileName("拍照", "jpg"), { type: "image/jpeg" });
      addFiles([file]);
      setCameraOpen(false);
      onNotice?.("success", "照片已添加，可继续补充问题后发送");
    } catch {
      onNotice?.("error", "拍照失败，请重试或改为上传图片");
    }
  };

  const removeAttachment = (id: string) => {
    const t = pendingRef.current.find((a) => a.id === id);
    if (t) URL.revokeObjectURL(t.url);
    applyPending(pendingRef.current.filter((a) => a.id !== id));
  };

  // 点「最近使用」里的图：把缓存的 blob 还原成 File 走同一条 addFiles 链路
  // （复用去重 + 上限 + 提示逻辑），避免另起一套状态导致行为分叉。
  const pickRecentImage = (r: RecentImage & { url: string }) => {
    const file = new File([r.blob], r.name, { type: r.type });
    addFiles([file]);
    URL.revokeObjectURL(r.url);
    recentUrlMap.current.delete(r.id);
  };

  const clearRecent = () => {
    void clearRecentImages().then(() => {
      recentUrlMap.current.forEach((url) => URL.revokeObjectURL(url));
      recentUrlMap.current.clear();
      setRecentImages([]);
      onNotice?.("info", "最近使用已清空");
    });
  };

  const pushHistory = (q: string) => {
    if (!q) return;
    setHistory((prev) => {
      const next = [q, ...prev.filter((x) => x !== q)].slice(0, 50);
      try {
        localStorage.setItem("baomi.history", JSON.stringify(next));
      } catch {
        /* 存不下就不持久化，本次会话内仍可用 */
      }
      return next;
    });
  };

  // dir = -1 往上翻（更早/更新的一条），dir = 1 往下翻回草稿
  const recallHistory = (dir: -1 | 1) => {
    if (history.length === 0) return;
    let idx = histIdxRef.current;
    if (dir === -1) {
      if (idx === -1) {
        draftRef.current = input; // 第一次上翻，先把草稿留住
        idx = 0;
      } else if (idx < history.length - 1) {
        idx += 1;
      } else {
        return;
      }
    } else {
      if (idx <= -1) return;
      idx -= 1; // 回到 -1 即草稿
    }
    histIdxRef.current = idx;
    setInput(idx === -1 ? draftRef.current : history[idx]);
    // 回填后把光标放到末尾，否则长文本会停在开头
    requestAnimationFrame(() => {
      const el = inputRef.current;
      if (!el) return;
      el.setSelectionRange(el.value.length, el.value.length);
    });
  };

  const submit = () => {
    const q = input.trim();
    if ((!q && pending.length === 0) || sending) return;
    /* ★ 2026-12-02：后端 ChatRequest.question 的 max_length 是 8000，
       超了直接回 422。前端此前没有任何拦阻，用户粘一段长文就被拒，
       而 422 的 detail 是一串 field/type/loc 的英文，气泡上只剩
       「暂时无法完成请求」。他自己读不出原因，只会以为「这个功能坏了」。
       在本地先拦下并说人话：不把这段请求发出去，也就不会白占一次流。 */
    if (q.length > MAX_QUESTION_CHARS) {
      setNotice(
        `这段太长了（${q.length} 字），一次最多 ${MAX_QUESTION_CHARS} 字。` +
          `拆成几段问，或者把长文存进资料库再让我读。`,
      );
      return;
    }
    const atts = pending;
    onSend(q, atts, undefined, isPlanRequest(q), () => {
      setInput("");
      // 发出去了就把草稿清掉，否则下次进这个会话会把已发送的内容填回来
      clearDraft(slot);
      // ★ 2026-12-16：必须走 applyPending 同步 pendingRef，只 setPending([]) 会让
      //   ref 里残留上一轮附件；下一轮 addFiles 从 pendingRef 拷贝，就把旧附件
      //   一起带出去（线上"发送后不消失、下次和新增文件一起发"）。这里不 revoke
      //   objectURL：刚发出去的气泡还在用同一份 url。
      applyPending([]);
      pushHistory(q);
      histIdxRef.current = -1;
      draftRef.current = "";
      // 自己发的内容一定要看到，重置为贴底跟随
      stickRef.current = true;
      setAtBottom(true);
    }, sid => {
      if (currentSlot.current !== sid && currentSlot.current !== slot) return;
      setInput(old => old || q);
      if (!pendingRef.current.length && atts.length) applyPending(atts);
    });
  };

  const reading = useReadingDock(userId ?? "guest", !!lastMsg && !selectMode);
  const { restore } = reading;
  const hiddenDock = !reading.height && !selectMode && voice.phase !== "recording";
  const compact = reading.height < 100;
  const [quote, setQuote] = useState("");
  useEffect(() => {
    function changed() {
      const selection = document.getSelection();
      const root = scrollRef.current;
      setQuote(root && selection && root.contains(selection.anchorNode) && root.contains(selection.focusNode)
        ? selection.toString().trim().slice(0, 4000) : "");
    }
    document.addEventListener("selectionchange", changed);
    return () => document.removeEventListener("selectionchange", changed);
  }, []);
  const handleForward = useCallback((text: string) => {
    restore();
    setInput(text);
    requestAnimationFrame(() => inputRef.current?.focus());
  }, [restore]);

  // 用 useCallback 固定引用，否则每次渲染都会让 Bubble 的 memo 失效
  const handleCopyFail = useCallback(
    () => onNotice?.("error", "复制失败，请手动选择文本"),
    [onNotice]
  );
  // 赞踩落库：失败不影响界面（本地高亮已经点了），只提示一声让用户知道没存上
  const handleFeedback = useCallback(
    async (msgDbId: number, rating: "up" | "down", comment?: string) => {
      if (!sessionId) return;
      try {
        await api.sendFeedback(sessionId, msgDbId, rating, comment);
        onNotice?.(
          "success",
          rating === "up"
            ? "已记录：这条回答有帮助"
            : comment
              ? "已记录：谢谢你的补充，我会用来看板里复盘"
              : "已记录：这条回答不太行"
        );
      } catch {
        onNotice?.("error", "反馈没能保存，稍后可再点一次");
      }
    },
    [sessionId, onNotice]
  );
  // 从引用角标跳到全文预览：引用块只给文件名，kb 用当前会话绑定的那个
  const openPreviewFile = useCallback(
    (source: string, page?: number | null, text?: string | null, version?: string) =>
      setPreviewFile({ name: source, version, page: page ?? null, text: text ?? null }),
    [setPreviewFile]
  );

  /**
   * 只有真会走检索的模式才提示"检索词会被怎么理解"。
   * llm 模式不检索、工具路径走工具调用，在它们下面提示换词是纯粹的噪音。
   * auto 目前按"有没有绑库"估：绑了库时后端会强制检索（含闲聊），
   * 没绑库只可能走工具或直接答，不会检索。判断口径见 core/router.py。
   */
  // 检索词校准面板只在「这一轮真的会检索」时出现：
  // 开了开关 + 会话确实绑了库。只判断开关不够 —— 没绑库时检索必然空，
  // 提前让用户校准检索词是空承诺。
  const willRetrieve = capValue.kb && !!boundKb;

  // ---------- 多选删除（内测反馈③）----------
  /** 只有落库的消息才有 dbId；正在流式生成的那条还没有，删不了 */
  const selectable = useMemo(
    () => messages.filter((m) => typeof m.dbId === "number"),
    [messages]
  );
  /**
   * 真正可提交的选中项 = 选中集合 ∩ 当前消息里的 dbId。
   *
   * 用读时求交集，而不是"切会话时在 effect 里 setState 清空"：
   * 后者会被 react-hooks/set-state-in-effect 判错，而且中间会闪一帧旧选中。
   */
  const selIds = useMemo(
    () => selectable.map((m) => m.dbId as number).filter((id) => selected.has(id)),
    [selectable, selected]
  );
  const allSelected = selectable.length > 0 && selIds.length === selectable.length;

  const exitSelect = useCallback(() => {
    setSelectMode(false);
    setSelected(new Set());
    setConfirmOpen(false);
  }, []);

  const toggleSelect = useCallback((dbId: number) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(dbId)) next.delete(dbId);
      else next.add(dbId);
      return next;
    });
  }, []);

  const toggleSelectAll = useCallback(() => {
    setSelected((prev) => {
      if (selectable.length > 0 && prev.size >= selectable.length) return new Set();
      return new Set(selectable.map((m) => m.dbId as number));
    });
  }, [selectable]);

  /**
   * 把选中的那几轮对话带去论坛编辑器（2026-12-02）。
   *
   * 和右上角「分享到论坛」的区别：那个一点就把整段对话灌进编辑器，
   * 用户想留的往往只有其中一问一答，灌完还得手动删。多选态直接分享，
   * 编辑器里只有勾中的内容。
   *
   * 顺序按对话里的原始先后（不是勾选先后）—— 文章的叙事顺序
   * 不该取决于用户点选的顺序。
   */
  const auth = useAuth();
  const [sharing, setSharing] = useState(false);
  const [shareError, setShareError] = useState("");
  const shareSelected = useCallback(async () => {
    if (!selIds.length || sharing) return;
    setShareError("");
    const picked = selected;
    const pickedMsgs = messages.filter((m) => m.dbId != null && picked.has(m.dbId as number));
    if (!pickedMsgs.length) { setShareError("请选择要分享的对话"); return; }
    try {
      const converted = pickedConversationArticle(sessionTitle || "", pickedMsgs);
      // ★ 2026-12-03 修：这里原来写的是 browserDraftIdentity(null)，固定按"未登录"存，
      // 而写作页读草稿时用的是真实用户 id（user:xxx），readDraft 一比对身份不符
      // 就直接返回 null → 用户看到「草稿已丢失」。必须和 ShareConversation 用同一个口径。
      const identity = browserDraftIdentity(auth.me?.user.id ?? null);
      const draft = createDraft(identity, converted.title, converted.article, true, converted.notices);
      saveDraft(sessionStorage, draft);
      setSharing(true);
      exitSelect();
      router.push(`/forum/writing?draft=${encodeURIComponent(draft.id)}`);
    } catch (cause) {
      setSharing(false);
      setShareError(cause instanceof Error ? cause.message : "草稿保存失败，请检查浏览器存储空间后重试");
    }
  }, [selIds, selected, messages, sessionTitle, sharing, exitSelect, router, auth.me]);

  // Esc 分层退出：先关确认框，再退出多选。一次 Esc 把两层一起关掉，
  // 用户会以为自己点错了地方（他只按了一下）。
  useEffect(() => {
    if (!selectMode) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      if (confirmOpen) {
        setConfirmOpen(false);
        return;
      }
      exitSelect();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [selectMode, confirmOpen, exitSelect]);

  const runDelete = async () => {
    if (!onDeleteTurns || !selIds.length || deleting) return;
    setDeleting(true);
    try {
      const deleted = await onDeleteTurns(selIds);
      if (deleted === null) {
        // 失败的提示已经在 useSessions 里弹过；这里停在选择态，
        // 用户可以直接再点一次删除，而不用从头勾一遍
        setConfirmOpen(false);
        return;
      }
      exitSelect();
      onNotice?.("success", `已删除 ${deleted} 条消息`);
    } finally {
      setDeleting(false);
    }
  };

  /** 「加载更早」：先记滚动高度，旧消息插进来以后把差值补回 scrollTop。
   *  不补的话，内容是从上方"顶"进来的，用户的视线会被推着往下跳一格，
   *  看起来就像点了按钮反而滚到了别的地方。 */
  const handleLoadEarlier = async () => {
    const el = scrollRef.current;
    const before = el ? el.scrollHeight : 0;
    await onLoadEarlier?.();
    if (!el) return;
    // 等一帧：新增节点的高度要等这次渲染提交完才量得准
    requestAnimationFrame(() => {
      const grew = el.scrollHeight - before;
      if (grew > 0) el.scrollTop += grew;
    });
  };

  // 观察器里的回调只认 ref：handleLoadEarlier 每次渲染都是新函数，
  // 进 deps 会让观察器在滚动过程中反复重建（每次重建都立刻重放一次触发判断）。
  useEffect(() => {
    loadEarlierRef.current = () => void handleLoadEarlier();
  });

  /** 滚到顶自动续一页。
   *
   * 只在「还有更早 + 没在加载」时挂观察器：一次可见性变化只换一页，
   * 加载完我们把 scrollTop 补回去，哨兵退出视口，不会连环拉取。
   * 哨兵保留 96px 提前量 —— 等真滚到最顶才动，用户会先看到上方一片空白。
   */
  useEffect(() => {
    const root = scrollRef.current;
    const node = earlierSentinelRef.current;
    if (!root || !node || !hasMore || loadingEarlier) return;
    if (typeof IntersectionObserver === "undefined") return;
    const io = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) loadEarlierRef.current();
      },
      { root, rootMargin: "96px 0px 0px 0px", threshold: 0 },
    );
    io.observe(node);
    return () => io.disconnect();
  }, [hasMore, loadingEarlier]);

  const home = messages.length === 0 && !sending;
  // 首次进入对话给拖动把手一个提示气泡（拖一下或 6 秒后自动收掉，只弹一次）。
  // localStorage 不能放进 useState 初始值：SSR 没有 window，水合会对不上。
  const [dockHint, setDockHint] = useState(false);
  const dismissDockHint = useCallback(() => {
    setDockHint(false);
    try { localStorage.setItem(DOCK_HINT_KEY, "1"); } catch { /* 隐私模式只影响本次 */ }
  }, []);
  useEffect(() => {
    if (home || selectMode) return;
    try { if (localStorage.getItem(DOCK_HINT_KEY) === "1") return; } catch { /* 隐私模式仍展示 */ }
    setDockHint(true);
    const timer = window.setTimeout(dismissDockHint, 6000);
    return () => window.clearTimeout(timer);
  }, [home, selectMode, dismissDockHint]);
  const expanded = pending.length > 0 || showParams;
  const voiceBar = <VoiceInputBar phase={voice.phase} seconds={voice.seconds} level={voice.level}
    text={voiceLive} stop={() => void voice.stop()} cancel={() => { voice.cancel(); setVoiceLive(""); }}/>;
  const voiceControl = voiceOn ? <button className="zs-voice-control" aria-label={voice.phase === "recording" ? "停止录音" : "语音输入"}
    title="语音输入" disabled={voice.phase === "finishing" || voice.phase === "transcribing"}
    onClick={() => {
      if (voice.phase === "recording") { void voice.stop(); return; }
      inputRef.current?.blur(); setVoiceLive(""); void voice.start();
    }}>
    <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.7" aria-hidden="true">
      <rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v3M9 21h6"/>
    </svg>
  </button> : null;
  const fields = <>
          <input
            ref={attachRef}
            type="file"
            multiple
            // 与后端 api/chat.py 的支持格式对齐：图片 + 常见文档。
            // 内容由后端抽取文字/图片后交给 DeepSeek 视觉模型分析。
            accept={CHAT_ACCEPT}
            className="hidden"
            onChange={(e) => {
              const fs = e.target.files;
              if (fs && fs.length > 0) addFiles(fs);
              if (attachRef.current) attachRef.current.value = "";
            }}
          />
          <input
            ref={galleryRef}
            type="file"
            accept={IMAGE_ACCEPT}
            multiple
            aria-hidden="true"
            tabIndex={-1}
            className="hidden"
            onChange={(e) => {
              const fs = e.target.files;
              if (fs && fs.length > 0) addFiles(fs);
              if (galleryRef.current) galleryRef.current.value = "";
            }}
          />
          <input
            ref={cameraPickerRef}
            type="file"
            accept={IMAGE_ACCEPT}
            capture="environment"
            aria-hidden="true"
            tabIndex={-1}
            className="hidden"
            onChange={(e) => {
              const fs = e.target.files;
              if (fs && fs.length > 0) addFiles(fs);
              if (cameraPickerRef.current) cameraPickerRef.current.value = "";
            }}
          />
          <textarea
            ref={inputRef}
            value={input}
            onChange={(e) => {
              setInput(e.target.value);
              // 用户一动键盘就撤掉上一次的本地提示，别让它一直挂着
              if (notice) setNotice(null);
            }}
            onPaste={(e) => {
              const items = e.clipboardData?.items;
              if (!items) return;
              const files: File[] = [];
              for (const it of Array.from(items)) {
                if (it.kind === "file") {
                  const f = it.getAsFile();
                  if (f) files.push(f);
                }
              }
              if (files.length > 0) {
                e.preventDefault();
                addFiles(files);
              }
            }}
            onKeyDown={(e) => {
              // 输入法组合期间的按键是"选候选词"，一律不拦
              if ((e.nativeEvent as KeyboardEvent).isComposing) return;
              const el = e.currentTarget;
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                submit();
                return;
              }
              if (e.key === "Escape") {
                if (input) {
                  e.preventDefault();
                  histIdxRef.current = -1;
                  setInput("");
                  // Esc 是"我不要这段字了"，草稿也跟着清 —— 留着它下次又冒出来
                  clearDraft(slot);
                } else if (pending.length > 0) {
                  e.preventDefault();
                  pendingRef.current.forEach((a) => URL.revokeObjectURL(a.url));
                  applyPending([]);
                }
                return;
              }
              if (e.key === "ArrowUp" && !e.shiftKey) {
                // 光标在开头（或输入框是空的）才取历史，否则交给 textarea 正常移动光标
                if (input === "" || (el.selectionStart === 0 && el.selectionEnd === 0)) {
                  e.preventDefault();
                  recallHistory(-1);
                }
                return;
              }
              if (e.key === "ArrowDown" && !e.shiftKey) {
                if (el.selectionStart === input.length && el.selectionEnd === input.length) {
                  e.preventDefault();
                  recallHistory(1);
                }
              }
            }}
            rows={1}
            onFocus={() => {
              // 紧凑条（52px）只是临时收起：一点输入框就回到标准高度（112），
              // 不然一行高的输入框连第二行字都看不到。拖动把手仍可随时调回去。
              if (!home && reading.height > 0 && reading.height < 100) reading.change(112);
            }}
            placeholder={home ? "问问知穗…" : "随便问点什么…"}
            aria-label="输入问题"
            className="composer-input max-h-40 flex-1 resize-none bg-transparent text-msg leading-relaxed text-text outline-none placeholder:text-faint"
          />
  </>;
  // 首页输入框只保留「检索 / 智能联网 / 工具集」三颗胶囊，工具集直接作胶囊放在能力开关旁边。
  const toolsChip = (
    <a
      href={TOOLS_URL}
      target="_blank"
      rel="noopener noreferrer"
      className="cap-chip cap-chip-tools"
      aria-label="工具集：GPA 计算、番茄钟、课程表（免登录，独立页，新开标签）"
      title="工具集：GPA 计算 · 番茄钟 · 课表……（免登录，独立页）"
    >
      <span className="cap-ico">
        <NavIcon name="tools" />
      </span>
      <span className="cap-txt">工具集</span>
    </a>
  );
  const composerTools = <div className="composer-bar chat-bar-gap flex flex-wrap items-center gap-2">
          {/* 2026-10-31 批 B：四档模式条下架，两枚能力开关常驻。
              原因：模式条把「检索 / 联网 / 走流程」混在一个字段里，用户选「检索」
              其实还想不想联网、允不允许调工具都说不清；后端新契约只有两个开关，
              与其做四档→两开关的翻译，不如直接让用户回答这两个问题。 */}
          <CapToggles value={capValue} onChange={onCapChange ?? (() => {})} />
          {/* ★ 2026-12-02：这里原有「根据对话生成练习」按钮，已下架。
              两个原因，都要记下：
              ① 它点下去必然失败 —— 走的是 service/practice_deepseek.py 那条
                 练习链路，MODEL 硬编码成 deepseekv4.1flash-1017（DeepSeek 没有
                 这个模型），后端直接抛「练习模型必须配置为…」→ 422。
                 功能没做完，按用户要求不放在页面上。
              ② 它在窄屏上是个**视觉灾难**：360px 时被 flex 压到 39px 宽，
                 中文整句竖排成一根 170px 高的柱子，横在消息正文上面
                 （用户截图里那串一字一行的字就是它，不是输入框）。
                 之前误判成"输入框被挤窄"，改了 .composer-input 的 min-width，
                 那是另一个真问题，但没碰到这根柱子。
              `onGeneratePractice` 这个 prop 先保留但不渲染，等练习链路真正修好
              （模型名对上、能跑通）再按设计重新放回来，届时要连窄屏折行一起验。 */}
          {/* 「反馈」和「工具集」编成一组（.composer-acts）：两颗都是"发消息前后
              顺手要做的一件事"，所以并排。工具集 11-07 从独占的那一行挪过来 ——
              之前它右对齐浮在一行空白上，跟下面这排按钮没有关系，看着像个孤儿标签。
              ★ 成组还有第二个原因：窄屏放不下时两颗**一起**折行，
              不会出现"反馈留在第一行、工具集掉到第二行"的散架样子。 */}
          <div className="composer-acts flex items-center gap-2">
            {/* 反馈：紧贴能力开关右侧，不塞回顶栏那排灰图标里。
                理由：想说话的那一刻人正在输入框这儿（刚被答错、刚发现按钮不好用），
                顶栏右上的小图标太不显眼，内测第一批人的意见最容易在这里丢掉。
                内容和设置页共用 FeedbackCard，只是装在弹窗里。 */}
            {/* ★ 2026-12-04 按用户要求**去掉「快速练习」按钮**。
                用户原话：「把一开始的快速出题的这个按钮给去掉，变成是用户触发这个
                功能才会出题，而且是根据用户的描述来出题」。
                也就是说出题不再是"点一下就按当前对话猜一组"，而是：
                用户在输入框里说清楚要什么（哪一科、第几章、什么题型），后端
                识别出意图后按他说的出。
                识别逻辑在 service/practice.py 的 detect_practice_intent，
                已经支持「给我出几道」「帮我出题」「考考我」等说法。 */}
            {false && onGeneratePractice && (
              <button
                type="button"
                onClick={onGeneratePractice}
                disabled={sending}
                title="按当前对话出一组练习题"
                aria-label="快速练习：按当前对话出一组练习题"
                className="fb-mode-cta"
              >
                <NavIcon name="feedback" size={18} />
                <span className="fb-mode-text">快速练习</span>
              </button>
            )}
            <button
              type="button"
              onClick={() => setFbOpen(true)}
              title="每条意见开发者都会看"
              aria-label="提交反馈"
              aria-haspopup="dialog"
              className="fb-mode-cta"
            >
              <NavIcon name="feedback" size={18} />
              {/* 只写「反馈」：原来 30px 宽的「内测反馈」在窄屏要缩成另一份文案，
                  现在两个宽度都放得下，就不必再留一份 .fb-mode-text-sm 的影子副本。 */}
              <span className="fb-mode-text">反馈</span>
            </button>
            {/* 工具集：GPA / 番茄钟 / 课程表 / 单词卡 / 倒计时 / 抽签，独立单页且免登录。
                title 里保留全名 —— 胶囊上只写「工具集」（和左边导航同一个名字），
                完整的「校园工具集」留给落地页和那一页自己的标题。
                ★ 图标和文字各包一层 span：360px 上四颗药丸并排放不下，要单独摘掉图标
                  （见 chat.css 的 ≤380 一档）。直接对 svg 写 display:none 不管用 ——
                  CornIcon 的 svg 自带内联 style="display:block"，内联样式优先于样式表，
                  这个坑 10-31 在「只留圆点」那版上踩过一次。 */}
            <a
              href={TOOLS_URL}
              target="_blank"
              rel="noopener noreferrer"
              className="tools-link"
              aria-label="工具集：GPA 计算、番茄钟、课程表（免登录，独立页，新开标签）"
              title="工具集：GPA 计算 · 番茄钟 · 课表……（免登录，独立页）"
            >
              <span className="tools-ico">
                <NavIcon name="tools" size={18} />
              </span>
              <span className="tools-txt">工具集</span>
            </a>
          </div>
          <button
            onClick={() => setShowParams((s) => !s)}
            title="检索参数设置"
            aria-label="检索参数设置"
            aria-expanded={showParams}
            className={`gear ml-auto ${showParams ? "text-accent" : ""}`}
          >
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <circle cx="12" cy="12" r="3" />
              <path d="M12 1v6M12 17v6M4.2 4.2l4.3 4.3M15.5 15.5l4.3 4.3M1 12h6M17 12h6M4.2 19.8l4.3-4.3M15.5 8.5l4.3-4.3" />
            </svg>
          </button>

        </div>;
  const dock = <>
      {/* 检索设置：只留「参考几段资料」。
          切片参数是建库时的事，已经移到右侧资料库面板按库单独设置 */}
      {showParams && (
        <div className="chat-measure chat-px mx-auto pb-2">
          <div className="fade-up rounded-xl border border-line-strong bg-panel p-4">
            <div className="flex items-baseline justify-between gap-2">
              <span className="text-sm font-medium text-ink">每次回答参考几段资料？</span>
              <button
                type="button"
                onClick={() => setAdvancedTopK((a) => !a)}
                aria-expanded={advancedTopK}
                className="shrink-0 text-xs text-faint transition hover:text-ink"
              >
                {advancedTopK ? "收起" : "自己填"}
              </button>
            </div>

            <div className="mt-2 grid grid-cols-3 gap-2" role="group" aria-label="参考资料段数">
              {TOP_K_MODES.map((m) => {
                const on = topK === m.value;
                return (
                  <button
                    key={m.value}
                    type="button"
                    onClick={() => onTopKChange(m.value)}
                    aria-pressed={on}
                    className={`flex flex-col items-center gap-px rounded-lg border py-2 transition ${
                      on
                        ? "border-accent bg-accent-soft"
                        : "border-line bg-bg hover:border-line-strong hover:bg-fill-2"
                    }`}
                  >
                    <span className="text-sm font-medium text-ink">{m.value} 段</span>
                    <span className="text-fs-badge text-faint">{m.hint}</span>
                  </button>
                );
              })}
            </div>

            <p className="mt-2 text-xs text-faint">
              参考得多，答得全但更慢；参考得少，答得快，但可能漏掉资料里的细节。
            </p>

            {advancedTopK && (
              <label className="mt-2 flex items-center gap-2 rounded-lg border border-line bg-fill-3 px-2 py-1.5">
                <span className="text-fs-badge text-muted">精确段数</span>
                <input
                  type="number"
                  min={1}
                  max={10}
                  value={topK}
                  onChange={(e) => {
                    const v = Number(e.target.value);
                    if (!Number.isNaN(v)) onTopKChange(v);
                  }}
                  className="underline-input w-16 py-0.5 text-xs"
                />
              </label>
            )}

            <p className="mt-2 border-t border-line pt-2 text-xs text-faint">
              资料怎么分段、切多细，在右侧「资料库」里按每个库单独设置。
            </p>
          </div>
        </div>
      )}

      {/* 多选操作条：贴在消息区与输入区之间，不遮住正在看的内容。
          输入框在多选态下直接收起 —— 一边勾选一边打字，是两种互斥的意图。 */}
      {selectMode && (
        <div className="ms-bar">
          <span className="ms-count">
            已选 <strong>{selIds.length}</strong> 轮
          </span>
          <span className="ms-gap" />
          <button type="button" className="ms-link" onClick={toggleSelectAll}>
            {allSelected ? "取消全选" : "全选"}
          </button>
          <button type="button" className="ms-link" onClick={exitSelect}>
            取消
          </button>
          {/* 分享选中内容到论坛（2026-12-02，用户提的）。
              金色实心 = 正向动作；删除仍是红字，两者视觉上分开，
              免得勾完一看两个按钮都"危险色"，点错。
              没勾任何东西时禁用，点它不会带着空草稿跳走。 */}
          <button
            type="button"
            className="ms-share"
            disabled={!selIds.length || sharing}
            onClick={() => void shareSelected()}
            title={selIds.length ? `把选中的 ${selIds.length} 轮带到论坛编辑器` : "先选择要分享的对话"}
          >
            {sharing ? "正在打开…" : "分享到论坛"}
          </button>
          <button
            type="button"
            className="ms-danger"
            disabled={!selIds.length || deleting}
            onClick={() => setConfirmOpen(true)}
          >
            删除
          </button>
        </div>
      )}
      {shareError && (
        <p className="ms-share-error" role="alert">{shareError}</p>
      )}

      {confirmOpen && (
        <div className="ms-mask" onClick={() => setConfirmOpen(false)}>
          <div
            className="ms-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="ms-modal-title"
            onClick={(e) => e.stopPropagation()}
          >
            <p className="ms-modal-title" id="ms-modal-title">
              删除 {selIds.length} 轮对话？
            </p>
            <p className="ms-modal-text">
              选中的每条消息都会连同<strong>它所在的一整轮</strong>一起删掉，删完无法恢复。
            </p>
            <div className="ms-modal-actions">
              <button type="button" className="ms-cancel" onClick={() => setConfirmOpen(false)}>
                再想想
              </button>
              <button type="button" className="ms-danger" onClick={() => void runDelete()} disabled={deleting}>
                {deleting ? "删除中…" : "确认删除"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 底部：能力开关 + 反馈 / 工具集 + 输入框。
          ★ 内边距走 --chat-px / --chat-dock-pb：手机档的底部留白要叠 iOS
            安全区（home 指示条），写死 pb-5 的话输入框会被压在横条上。 */}
      <div className={"chat-measure chat-px chat-dock mx-auto" + (selectMode ? " hidden" : "")}>
        {!home && !selectMode && <div className="zs-dock-controls">
          {/* 2026-12-30 第四版（用户选定方案①+②）：控制条只留拖动把手 ——
              原「收起」按钮挪到顶栏右侧「专注阅读」图标（.zs-focus-toggle）；
              收起的快捷手势并进把手：往下拖到底，或双击把手。
              把手居中，只画一条 64×5（手机 72×5）的横框，不带常驻文字。 */}
          <div role="separator" aria-label="调整输入框高度" aria-orientation="horizontal"
            aria-valuemin={52} aria-valuemax={reading.limit} aria-valuenow={reading.height}
            tabIndex={0} title="上下拖动调整高度；拖到底或双击收起输入框"
            {...reading.handle}
            onPointerDown={(e) => { dismissDockHint(); reading.handle.onPointerDown(e); }}
            onDoubleClick={() => reading.change(0)}
            onKeyDown={e => {
              if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return;
              e.preventDefault();
              reading.change(reading.height + (e.key === "ArrowUp" ? 16 : -16));
            }}>
            <span className="zs-grip" aria-hidden="true" />
          </div>
          {dockHint && <div className="zs-dock-hint" role="status">按住上下拖动调高度，拖到底或双击收起</div>}
        </div>}
        {/* ★ gap 只留一档（8px）：四颗胶囊是同一权重的开关，原来桌面档是
            gap-2 组内 8 + sm:gap-3 组间 12，「检索·智能联网」与「反馈·工具集」
            两对之间的节奏不一致，同一行出现两种间距。2026-11-15 第 18 批去掉 sm:gap-3。 */}
        {/* 本地拦截的提示（目前只有"问题太长"）。
            放在胶囊上方单独一行，不挤占那排开关；用户改短后自动消失。 */}
        {notice && (
          <p className="chat-notice" role="status">
            {notice}
          </p>
        )}
        {onOpenSidebar && <div className="zs-mobile-capabilities">
          <CapToggles value={capValue} onChange={onCapChange ?? (() => {})}/>
          {/* 2026-12-30：输入区能力行右侧的「⋯」更多菜单已整体下架（用户要求）。
              检索参数 / 语音 / 定位 / 工具集 / 反馈 / 解绑资料库 不在这里重复出现。 */}
        </div>}

        {pending.length > 0 && (
          <div className="attach-strip">
            {/* 豆包式：附件自己内部滚动，输入行和发送键永远留在视口里 */}
            <div className="attach-items">
            {pending.map((a) => (
              <div key={a.id} className="attach-item">
                {/* 豆包/DeepSeek 式：点缩略图或文件名就预览，删除是独立按钮，不嵌套 button */}
                <button
                  type="button"
                  className="attach-preview-trigger"
                  title={`预览：${a.name}`}
                  aria-label={`预览附件：${a.name}`}
                  onClick={() => setPreviewAttachment(a)}
                >
                  {a.type.startsWith("image/") ? (
                    // 用户上传图的动态 URL（blob / 上传地址）：next/image 要配
                    // remotePatterns + 已知宽高，聊天缩略图场景改了反而布局跳动。
                    // eslint-disable-next-line @next/next/no-img-element
                    <img src={a.url} alt="" />
                  ) : (
                    <span className="attach-file-badge">
                      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round">
                        <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
                        <path d="M14 2v6h6" />
                        <path d="M8 13h8M8 17h5" />
                      </svg>
                    </span>
                  )}
                  <span className="max-w-[150px] truncate">{a.name}</span>
                </button>
                <button
                  onClick={() => removeAttachment(a.id)}
                  title="移除附件"
                  aria-label={`移除附件：${a.name}`}
                  className="attach-rm"
                >
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" aria-hidden="true">
                    <path d="M6 6l12 12M18 6L6 18" />
                  </svg>
                </button>
              </div>
            ))}
            </div>
            <p className="attach-note">
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <circle cx="12" cy="12" r="9" />
                <path d="M12 16v-4M12 8h.01" />
              </svg>
              {attachNote}
            </p>
          </div>
        )}

        {/* 手填城市的一行输入。定位拿不到时页面层直接把它展开 ——
            不弹「定位失败」，因为那是环境限制（http 下浏览器不给坐标 / 服务端没配 key），
            不是用户做错事，红字只会让人以为应用坏了。给出路比说原因有用。 */}
        {cityEditOpen ? (
          <form
            className="geo-edit"
            onSubmit={(e) => {
              e.preventDefault();
              const el = e.currentTarget.elements.namedItem("city") as HTMLInputElement | null;
              onSaveCity?.((el?.value || "").trim());
            }}
          >
            <label htmlFor="geo-city">你在哪个城市？</label>
            <input
              id="geo-city"
              name="city"
              defaultValue={(geoCity || "").split("·")[0].trim()}
              placeholder="例如 茂名 / 大理 / 北京"
              maxLength={20}
              autoComplete="off"
              autoFocus
            />
            <button type="submit" className="geo-edit-ok">
              用这个
            </button>
            <button
              type="button"
              className="geo-edit-cancel"
              onClick={() => onCityEditOpenChange?.(false)}
            >
              取消
            </button>
          </form>
        ) : (
          geoEnabled &&
          geoCity && (
            /* 角标只说地名（「茂名 · 茂南区」）。原来前面挂着「定位已开启，当前在」——
               定位开着这件事，左边那根定位针已经用金色实心说清楚了，再写一遍就是废话，
               而且把地名挤到窄屏第二行。地名拿不到时整块不出现（针仍是金色，状态没丢）。 */
            <div className="geo-badge" role="status" aria-live="polite">
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d="M12 21s7-6.4 7-11a7 7 0 1 0-14 0c0 4.6 7 11 7 11z" />
                <circle cx="12" cy="10" r="2.6" />
              </svg>
              <span>
                {/* geoCity 由上层用 formatPlace() 拼成两级：「茂名 · 茂南区」 */}
                {geoCity}
              </span>
              {/* 屏幕上只剩地名，读屏仍要听得出这是什么 —— 补一句不可见的前缀。
                  必须放在地名 span **之后**：视觉上靠 clip 隐藏、不占位，
                  DOM 顺序上又不影响「第一个 span 就是地名」这条约定。 */}
              <span className="geo-sr">当前定位</span>
              {onCityEditOpenChange && (
                <button
                  type="button"
                  className="geo-badge-edit"
                  onClick={() => onCityEditOpenChange(true)}
                  title="定位不准？自己填一个城市"
                >
                  改
                </button>
              )}
            </div>
          )
        )}

        {/* 检索词校准（B5）：锚点高度 0，面板向上弹出，不推挤输入框 */}
        {willRetrieve && (
          <div className="qe-anchor">
            <QueryEnhance text={input} />
          </div>
        )}

        {voiceBar}

        <div className="input-row">
          {!onOpenSidebar && <button
            onClick={onToggleGeo}
            disabled={geoPending}
            title={
              geoPending
                ? "正在获取定位…"
                : geoEnabled
                  ? "定位已开启：发送时附带你的位置"
                  : "开启定位：问天气无需手输城市"
            }
            aria-label={geoPending ? "正在获取定位" : geoEnabled ? "关闭定位" : "开启定位"}
            aria-pressed={geoEnabled}
            aria-busy={geoPending}
            className={`geo-btn ${geoEnabled ? "on" : ""} ${geoPending ? "busy" : ""}`}
          >
            {/* 定位针：开启时填充实心，关闭时空心，与「+ 我的文件」同一套线条语言 */}
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <path d="M12 21s7-6.4 7-11a7 7 0 1 0-14 0c0 4.6 7 11 7 11z" />
              <circle cx="12" cy="10" r="2.6" />
            </svg>
          </button>}
          <div className="attach-anchor" ref={desktopAttachRef}>
            <button
              ref={attachButtonRef}
              type="button"
              onClick={() => setAttachMenuOpen((open) => !open)}
              title="添加图片、文件或截图"
              aria-label="添加图片、文件或截图"
              aria-haspopup="menu"
              aria-expanded={attachMenuOpen}
              className={`attach ${attachMenuOpen ? "open" : ""}`}
            >
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
                <path d="M12 5v14M5 12h14" />
              </svg>
            </button>
            {attachMenuOpen && (
              <div className="attach-popover" role="menu" aria-label="添加内容">
                <p className="attach-menu-label">添加</p>
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => chooseAttachments(attachRef)}
                  className="attach-menu-item"
                >
                  <span className="attach-menu-icon">
                    <svg viewBox="0 0 24 24" aria-hidden="true">
                      <path d="M12 16V4M7 9l5-5 5 5" />
                      <path d="M4 15v4a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-4" />
                    </svg>
                  </span>
                  <span>
                    <strong>上传文件或图片</strong>
                    <small>PDF、Word、表格和图片</small>
                  </span>
                </button>
                <button
                  type="button"
                  role="menuitem"
                  onClick={openCamera}
                  className="attach-menu-item"
                >
                  <span className="attach-menu-icon">
                    <svg viewBox="0 0 24 24" aria-hidden="true">
                      <path d="M4 7h3l1.5-2h7L17 7h3v12H4z" />
                      <circle cx="12" cy="13" r="3.5" />
                    </svg>
                  </span>
                  <span>
                    <strong>拍照</strong>
                    <small>用当前设备的相机</small>
                  </span>
                </button>
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => void captureScreenshot()}
                  className="attach-menu-item"
                >
                  <span className="attach-menu-icon">
                    <svg viewBox="0 0 24 24" aria-hidden="true">
                      <path d="M8 4H4v4M16 4h4v4M20 16v4h-4M8 20H4v-4" />
                      <path d="M7 12h10" />
                    </svg>
                  </span>
                  <span>
                    <strong>截图提问</strong>
                    <small>选窗口或整屏，再框选一块</small>
                  </span>
                </button>
              </div>
            )}
          </div>
          {fields}
          {!onOpenSidebar && composerTools}
          {!!lastMsg && <StudyBuddy key={userId} owner={userId ?? "guest"}
            reading={sending && !!lastMsg.streaming && !lastMsg.content} />}
          {onOpenSidebar && <button type="button" className="zs-chat-camera" title="拍照提问" aria-label="拍照提问" onClick={() => chooseAttachments(cameraPickerRef)}>
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h3l2-3h6l2 3h3v14H4z"/><circle cx="12" cy="13" r="3.5"/></svg>
          </button>}
          {voiceOn ? (
            <button
              type="button"
              className={`voice-mic ${voice.phase === "recording" ? "recording" : ""}`}
              data-rec={voice.phase === "recording" ? "1" : undefined}
              title={
                voice.phase === "recording"
                  ? "停止录音并转成文字"
                  : voice.phase === "transcribing" || voice.phase === "finishing"
                    ? "正在听写"
                    : "用说的代替打字"
              }
              aria-label={
                voice.phase === "recording"
                  ? "停止录音"
                  : voice.phase === "transcribing" || voice.phase === "finishing"
                    ? "正在听写"
                    : "用说的代替打字"
              }
              aria-busy={voice.phase === "transcribing" || voice.phase === "finishing"}
              disabled={voice.phase === "transcribing" || voice.phase === "finishing"}
              onClick={() => {
                if (voice.phase === "recording") {
                  void voice.stop();
                  return;
                }
                // 手机键盘会盖住「正在听」那条提示，申请麦克风前先收起
                inputRef.current?.blur();
                setVoiceLive("");
                void voice.start();
              }}
            >
              {voice.phase === "recording" ? (
                <span className="voice-mic-stop" aria-hidden="true" />
              ) : (
                <svg viewBox="0 0 24 24" aria-hidden="true">
                  <rect x="9" y="3" width="6" height="11" rx="3" />
                  <path d="M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v3M9 21h6" />
                </svg>
              )}
            </button>
          ) : null}
          {sending || playing ? (
            <button
              onClick={onStop}
              title={
                sending
                  ? "停止生成（截断当前输出，保留已生成内容）"
                  : "立即全部显示（不再逐字播放）"
              }
              aria-label={sending ? "停止生成，截断当前输出" : "立即全部显示"}
              className="send stop"
            >
              <svg viewBox="0 0 24 24" fill="currentColor" className="h-3.5 w-3.5" aria-hidden="true">
                <rect x="6" y="6" width="12" height="12" rx="2" />
              </svg>
            </button>
          ) : (
            <button
              onClick={submit}
              disabled={!input.trim() && pending.length === 0}
              title="发送"
              aria-label="发送"
              className="send"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d="M12 19V5" />
                <path d="M5 12l7-7 7 7" />
              </svg>
            </button>
          )}
        </div>

        {/* 键盘提示从 placeholder 里挪出来：placeholder 要短，才像"随便问点什么" */}

      </div>

  </>;
  return (<>
    {home ? (
    <StudyHome greeting={greeting} names={kbNameMap ?? {}}
      scope={boundKb ? (kbNameMap?.[boundKb] || "已关联") + (capValue.kb ? "" : " · 未检索") : "选择资料库"}
      voiceControl={voiceControl} voiceBar={voiceBar}
      capabilities={<CapToggles value={capValue} onChange={onCapChange ?? (() => {})} />} ready={!!input.trim()} notice={notice}
      pickLibrary={onPickLibrary} openMenu={onOpenSidebar} onKb={onToggleKbPanel} kbOpen={kbPanelOpen}
      expanded={expanded} canCollapse={!pending.length}
      collapse={() => { setShowParams(false); }}
      unbind={boundKb ? onUnbindKb : undefined}
      send={submit}
      toolsChip={toolsChip}
      attach={() => chooseAttachments(attachRef)} camera={() => chooseAttachments(cameraPickerRef)}
      draft={text => {setInput(prev => prev.trim() ? text + prev : text); inputRef.current?.focus();}}
      resume={onResumeSession}>
      {expanded ? dock : fields}
    </StudyHome>
    ) : (
    <section className="zs-conversation book-spine flex h-full min-w-0 flex-1 flex-col"
      data-reading={hiddenDock || undefined} data-compact={compact || undefined}
      style={{ "--ask-height": reading.height + "px" } as React.CSSProperties}>
      {/* 顶栏。
          ★ 2026-11-14 第七批：左右内边距改走 --chat-px，和下面消息区、输入区
            同一条竖线。三处原来各自写 px-5 / px-6 / px-6，手机上标题比正文
            还靠外 1px，看着像两套栅格。
          ★ 2026-12-12：顶栏补上 chat-measure —— 上面只统一了内边距，漏了版心。
            实测 1440 下顶栏横跨整个中间栏（940px、x=240），而消息区/输入区
            都是 736px 居中（x=342）：标题左缘 264、正文左缘 366，差 102px，
            底边那条 border-b 也横贯出纸面一截。手机/平板是满宽看不出来，
            只有桌面档露馅。三处容器现在共用同一个 .chat-measure 版心。 */}
      <div className="chat-measure chat-px chat-topbar mx-auto flex items-center gap-2 border-b border-line">
        {onOpenSidebar && (
          <button
            onClick={onOpenSidebar}
            title="打开会话列表"
            aria-label="打开会话列表"
            className="icon-btn hamburger -ml-1 shrink-0"
          >
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <path d="M3 6h18M3 12h18M3 18h18" />
            </svg>
          </button>
        )}
        {/* 标题：图标 + 会话名（2026-11-18）。
            图标与「底栏 · 对话」和功能页页头是同一个图案（NavIcon 的 chat），
            合并外壳之后，从对话点到打卡再回来，左边那一竖列（图标位）
            不会忽有忽无。会话名本身可长可短，所以用 truncate 而不是放大字号 ——
            它替代不了功能页那种 28px 的版块标题，那是"这是哪一页"，
            这里回答的是"这是哪一段对话"。 */}
        {/* ★ 2026-12-02：标题改成 flex-1 吃满剩余宽度。
            原来标题是自然宽度、后面跟一个空的 flex-1 占位，
            手机上一排六个元素时，空占位和标题抢空间，标题只剩 60px
            → 渲染成「P...」。现在空占位删掉，标题自己撑开。 */}
        <span className="chat-title chat-title--fill min-w-0">
          <NavIcon name="chat" className="chat-title-ic" />
          <span className="chat-title-copy"><span className="chat-title-text">{sessionTitle ?? "新对话"}</span>
            {onOpenSidebar && boundKb && <button type="button" className="zs-chat-subtitle zs-bound-context" onClick={() => router.push(knowledgeLink(boundKb))} title="打开当前资料库">{kbNameMap?.[boundKb] ?? "已关联资料库"}<span aria-hidden="true">›</span></button>}
          </span>
        </span>
        {quote && !selectMode ? <button className="zs-ask-again"
          onMouseDown={e => e.preventDefault()} onClick={() => {
            restore();
            setInput(old => (old ? old + "\n" : "") + "关于「" + quote + "」：");
            document.getSelection()?.removeAllRanges();
            requestAnimationFrame(() => inputRef.current?.focus({preventScroll:true}));
          }}>问知穗</button> : null}
        {onOpenSidebar ? <InputToolsMenu label="对话选项">        {boundKb ? (
          /* ★ 2026-12-02：手机上这排被 6 个元素挤满，标题只剩 60px，
             渲染成「P...」（用户截图）。改成图标 + 状态点：
               · 已绑定 = 金色描边 + 实心点 + 书签形图标，不给文字也看得出来
               · 完整库名放 title / aria-label，点开或长按可见
             按钮本身就是"解绑"入口，和原来的 × 一个功能，只是不再多占一截宽度。 */
          <button
            type="button"
            className="kb-chip kb-chip--on"
            title={`已绑定资料库：${kbNameMap?.[boundKb] ?? boundKb}（点击切换）`}
            aria-label={`当前资料库：${kbNameMap?.[boundKb] ?? boundKb}，点击切换`}
            onClick={onToggleKbPanel}
          >
            <svg viewBox="0 0 24 24" aria-hidden="true" className="kb-chip-ic">
              <path d="M6 4h9l3 3v13H6z" />
              <path d="M9 9h6M9 13h6" />
            </svg>
            <span className="dot" /><span>切换资料库</span>
          </button>
        ) : (kbCount ?? 0) > 0 && onToggleKbPanel ? (
          // P3：手上有资料库却没绑到本会话 —— 必须说出来，否则用户以为资料"丢了"
          // （线上复现：传过资料的库还在，模型却说当前会话没绑定）。
          // 一个库都没有时不提示：没东西可绑，提示只会变成噪音。
          <button
            type="button"
            onClick={onToggleKbPanel}
            className="kb-chip kb-chip-unbound min-w-0 max-w-[38vw] sm:max-w-[44vw]"
            title="当前会话未绑定资料库，点此从右侧选择"
            aria-label="当前会话未绑定资料库，点此选择"
          >
            <span className="kb-chip-name min-w-0 truncate">
              未绑定资料库 · 点此选择
            </span>
          </button>
        ) : null}
        {/* 这里原本有个空的 <div className="flex-1" /> 把标题往左挤。
            2026-12-02 删掉：空间要留给标题，右侧按钮自己排就行。 */}
        {/* 多选删除入口（内测反馈③）。
            位置在顶栏右侧、资料库开关左边：它和"管理这个会话"是同一类动作，
            丢进消息菜单或设置页都找不到。只在有可删消息且上层接了删除能力时出现。 */}
        {onDeleteTurns && selectable.length > 0 && (
          <button
            type="button"
            onClick={() => (selectMode ? exitSelect() : setSelectMode(true))}
            className={`ms-toggle${selectMode ? " is-on" : ""}`}
            title={selectMode ? "退出多选" : "多选删除对话记录"}
            aria-pressed={selectMode}
          >
            {selectMode ? "完成" : "管理"}
          </button>
        )}

</InputToolsMenu> : <>        {boundKb ? (
          <button
            type="button"
            className="kb-chip kb-chip--on"
            title={`已绑定资料库：${kbNameMap?.[boundKb] ?? boundKb}（点击打开）`}
            aria-label={`当前资料库：${kbNameMap?.[boundKb] ?? boundKb}，点击打开`}
            onClick={() => router.push(knowledgeLink(boundKb))}
          >
            <svg viewBox="0 0 24 24" aria-hidden="true" className="kb-chip-ic">
              <path d="M6 4h9l3 3v13H6z" />
              <path d="M9 9h6M9 13h6" />
            </svg>
            <span className="dot" /><span className="zs-bound-name">{kbNameMap?.[boundKb] ?? "当前资料库"}</span>
          </button>
        ) : (kbCount ?? 0) > 0 && onToggleKbPanel ? (
          // P3：手上有资料库却没绑到本会话 —— 必须说出来，否则用户以为资料"丢了"
          // （线上复现：传过资料的库还在，模型却说当前会话没绑定）。
          // 一个库都没有时不提示：没东西可绑，提示只会变成噪音。
          <button
            type="button"
            onClick={onToggleKbPanel}
            className="kb-chip kb-chip-unbound min-w-0 max-w-[38vw] sm:max-w-[44vw]"
            title="当前会话未绑定资料库，点此从右侧选择"
            aria-label="当前会话未绑定资料库，点此选择"
          >
            <span className="kb-chip-name min-w-0 truncate">
              未绑定资料库 · 点此选择
            </span>
          </button>
        ) : null}
        {/* 这里原本有个空的 <div className="flex-1" /> 把标题往左挤。
            2026-12-02 删掉：空间要留给标题，右侧按钮自己排就行。 */}
        {/* 多选删除入口（内测反馈③）。
            位置在顶栏右侧、资料库开关左边：它和"管理这个会话"是同一类动作，
            丢进消息菜单或设置页都找不到。只在有可删消息且上层接了删除能力时出现。 */}
        {onDeleteTurns && selectable.length > 0 && (
          <button
            type="button"
            onClick={() => (selectMode ? exitSelect() : setSelectMode(true))}
            className={`ms-toggle${selectMode ? " is-on" : ""}`}
            title={selectMode ? "退出多选" : "多选删除对话记录"}
            aria-pressed={selectMode}
          >
            {selectMode ? "完成" : "管理"}
          </button>
        )}

</>}
        <ShareConversation title={sessionTitle} messages={messages} busy={sending || playing} />
        {/* ★ 2026-11-18：「今天还能问 N 次」从对话区搬进设置页。
            用户的原话是「不应出现在对话框内，建议移至系统设置中」，
            而且它确实带来一处滑动干扰：额度是个会变的数字，胶囊宽度跟着变，
            顶栏右侧那几个按钮每刷新一次就平移一次。
            现在它住在 设置 → 今日额度（components/settings/QuotaCard.tsx），
            要看就去看，不在聊天时飘在眼前。 */}
        {/* 顶栏「能力」快捷弹层与它的触发按钮已在 2026-10-31 批 B 删除：
            它提供的是「切模式 + 预填示例」，而模式条已下架、能力由两枚开关表达。
            留着它等于教用户点一个已经不存在的概念（还带着"算数"这种已删工具）。 */}
        {onToggleKbPanel && (
          <button
            onClick={onToggleKbPanel}
            title={kbPanelOpen ? "收起资料库" : "展开资料库"}
            aria-label={kbPanelOpen ? "收起资料库" : "展开资料库"}
            aria-expanded={!!kbPanelOpen}
            className="icon-btn"
          >
            <NavIcon name="book" size={20} />
          </button>
        )}
        {/* 2026-12-30 第四版（用户选定方案①+②）：收起 / 展开输入框挪到顶栏右端。
            输入区那一行（胶囊 + 居中把手 + 吉祥物）之前塞着「收起」太挤，且取消文字后
            仍会把把手压窄；这里做成图标按钮，收起态变向上的箭头 + 金色高亮，可再点回来。
            把手上的快捷手势（往下拖到底 / 双击）与它等价。 */}
        {!home && !selectMode && voice.phase !== "recording" && (
          <button
            type="button"
            className={`icon-btn zs-focus-toggle${reading.height ? "" : " is-on"}`}
            title={reading.height ? "专注阅读：收起输入框" : "展开输入框"}
            aria-label={reading.height ? "收起输入框，专注阅读" : "展开输入框"}
            aria-pressed={!reading.height}
            onClick={() => {
              if (reading.height) { reading.change(0); return; }
              restore();
              requestAnimationFrame(() => inputRef.current?.focus({preventScroll:true}));
            }}
          >
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <path d={reading.height ? "m5 9 7 7 7-7" : "m5 15 7-7 7 7"} />
            </svg>
          </button>
        )}
      </div>

      <AnnounceSlot />
      {/* 消息区 */}
      <div className="zs-thread-landscape relative min-h-0 flex-1">
        {/* overflow-x-hidden 是兜底：一长串不可断的字符（文件名、URL、表格）
            只要把子元素顶宽，移动端整页就能横向拖动、观感像“画幅歪了”。
            宁可在这里裁掉，也不许把文档撑宽。

            [overflow-anchor:none] 关掉浏览器的「滚动锚定」：流式时内容每帧都在长，
            浏览器会自作主张微调 scrollTop 来保持可见位置，和我们自己的平滑滚动互相拉扯，
            也是手机端抖动的来源之一。 */}
        <div
          ref={scrollRef}
          onScroll={onScroll}
          onWheel={takeOver}
          onPointerDown={(e) => {
            // 点气泡里的按钮不是"接管视野"：复制 / 重试 / 赞踩都会发 pointerdown。
            if (!(e.target as HTMLElement).closest("button,a,input,textarea,summary")) takeOver();
          }}
          className="chat-scroll h-full overflow-y-auto overflow-x-hidden [overflow-anchor:none]"
        >
          <div className="chat-measure chat-px chat-msgpad mx-auto flex min-h-full flex-col">
            <div className="chat-msgs">
              {/* 「加载更早」：会话只回最近 30 轮，更早的要自己往前翻。
                  放在列表最上方而不是顶栏 —— 它跟在历史断点的位置上，
                  用户想知道"上面还有没有"时，眼睛本来就在扫这一处。
                  ★ 滚到顶会自动续一页（见下面的 IntersectionObserver），
                    这颗按钮留着当显式入口：自动加载被浏览器省电模式掐掉、
                    或者用户就是想自己点的时候，它还在。 */}
              {onLoadEarlier && hasMore && (
                <div className="chat-earlier-sentinel" ref={earlierSentinelRef} aria-hidden="true" />
              )}
              {onLoadEarlier && hasMore && (
                <div className="chat-earlier">
                  <button
                    type="button"
                    className="chat-earlier-btn"
                    onClick={() => void handleLoadEarlier()}
                    disabled={loadingEarlier}
                  >
                    {loadingEarlier ? "加载中…" : "加载更早的对话"}
                  </button>
                </div>
              )}
              {messages.map((m, idx) => {
                let userQ: string | undefined;
                if (m.role === "assistant") {
                  for (let i = idx - 1; i >= 0; i--) {
                    if (messages[i].role === "user") {
                      userQ = messages[i].content;
                      break;
                    }
                  }
                }
                const canPick = selectMode && typeof m.dbId === "number";
                const picked = canPick && selected.has(m.dbId as number);
                return (
                  // 错误边界：一条坏消息渲染抛错时只降级这一条，不白屏整个会话
                  // data-mid：滚动锚定要按 id 找到这条气泡的顶边，没有它只能贴底
                  // ms-row-pick：多选态下整行可点（点的不是气泡本身，是"选中这一轮"）
                  <div
                    key={m.id}
                    data-mid={m.id}
                    className={
                      "min-w-0" +
                      (selectMode ? " ms-row ms-row-pick" : "") +
                      (picked ? " is-selected" : "")
                    }
                    onClick={
                      canPick
                        ? (e) => {
                            // 行内的链接/按钮（复制、存进资料库、定位跳转）仍然是它们自己的
                            // 行为：点"复制"却把这一行选上，是这次改动最容易造的误伤
                            const el = e.target as HTMLElement | null;
                            if (el?.closest("a,button,input,textarea,select,[role='button']")) return;
                            toggleSelect(m.dbId as number);
                          }
                        : undefined
                    }
                  >
                    {canPick && (
                      // label 不再包 input：点勾选框会冒泡成两次 toggle（一次 input、一次行）
                      <span className="ms-check" aria-hidden="true">
                        <input
                          type="checkbox"
                          className="ms-check-box"
                          checked={picked}
                          onChange={() => toggleSelect(m.dbId as number)}
                          tabIndex={-1}
                        />
                      </span>
                    )}
                    <BubbleErrorBoundary>
                      <Bubble
                        m={m}
                        userQuestion={userQ}
                        onForward={handleForward}
                        onCopyFail={handleCopyFail}
                        onFeedback={handleFeedback}
                        onRetry={onRetry}
                        onPreviewFile={boundKb ? openPreviewFile : undefined}
                        onPreviewAttachment={setPreviewAttachment}
                        onDeleteTurn={onDeleteTurn}
                        onEditTurn={onEditTurn}
                        editDisabled={sending || selectMode}
                        onSediment={onSediment}
                        onKbSaved={onKbSaved}
                        onProposalSettle={onProposalSettle}
                        onApproveTool={onApproveTool}
                        // 折叠只作用于历史长文：最后一条消息正在被用户盯着看，
                        // 哪怕它是长回答也不能自己缩起来（含流式中的那条）。
                        isLast={idx === messages.length - 1}
                        practice={sessionId && onPracticeAttempt && onPracticeReview ? {
                          sessionId, kbs: practiceKbs ?? [], disabled: sending || playing,
                          onAttempt: onPracticeAttempt, onReview: onPracticeReview,
                          // ★ 2026-12-04 用户实测：「点『再来一组』没有反应」。
                          //   根因是 PracticeCard 里 onAgain 是可选 props，
                          //   而这里从来没传过 —— 按钮渲染出来了，onClick 却是 undefined。
                          //   现在接上：按**上一组的题材**再出一组（用户要的是"同类变式"，
                          //   不是随机新题）。用输入框同一条发送链路，落进对话历史，
                          //   这样"再来一组"本身也变成一条可回看的消息。
                          onAgain: () => {
                            if (sending || playing) return;
                            // 走和输入框同一条发送链路：既出题，也把"再来一组"
                            // 本身留成一条可回看的消息（用户能顺着历史再练）
                            onSend("再来一组同类的练习题");
                          },
                        } : undefined}
                      />
                    </BubbleErrorBoundary>
                  </div>
                );
              })}
              {/* 尾部留白：高度 = 一屏 − 本条回答高度，只在流式且不足一屏时给。
                  没有它，回答不足一屏就没有滚动余量，只能贴在视口最下方 ——
                  用户看到的就是"回答一直在屏幕最下面长出来"。 */}
              <div className="chat-tail" ref={tailRef} aria-hidden="true" />
            </div>
          </div>
        </div>
        {/* 回到最新：放回消息区底部居中（原来缩在顶栏右角只剩一个小箭头，手机上看不见）。
            生成中不换文案 —— 按钮永远叫「回到最新」，新内容在下面长用呼吸金点提示。 */}
        {!atBottom && (
          <button
            type="button"
            onClick={scrollToBottom}
            className="zs-latest"
            aria-label={messages.some((m) => m.streaming) ? "回到最新消息，正在生成" : "回到最新消息"}
          >
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M12 5v14" />
              <path d="M19 12l-7 7-7-7" />
            </svg>
            <span className="zs-latest-txt">回到最新</span>
            {messages.some((m) => m.streaming) && <span className="zs-latest-dot" aria-hidden="true" />}
          </button>
        )}
        {hiddenDock && (
          <div className="zs-reading-footer">
            <button className="zs-ask-again" aria-label="展开输入框，继续提问" onClick={() => {
              restore();
              requestAnimationFrame(() => inputRef.current?.focus({preventScroll:true}));
            }}>
              <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
                <path d="M8 18H6a3 3 0 0 1-3-3V7a3 3 0 0 1 3-3h12a3 3 0 0 1 3 3v8a3 3 0 0 1-3 3h-5l-5 4zM8 9h8M8 13h5"/>
              </svg>
              继续提问
              <svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                <path d="m6 15 6-6 6 6"/>
              </svg>
            </button>
          </div>
        )}
        {/* 对话目录：桌面走右侧页边刻度，手机走右下胶囊 + 半屏目录。
            放在滚动容器外面 —— 它要贴住视口，不能跟着内容滚走 */}
        <TurnOutline turns={turns} scrollRef={scrollRef} onJump={jumpToTurn} layoutKey={outlineKey} />
      </div>

      {!hiddenDock && dock}
    </section>
    )}

      {attachMenuOpen && (
        <>
          <button
            type="button"
            className="attach-sheet-backdrop"
            aria-label="关闭添加内容"
            onClick={() => setAttachMenuOpen(false)}
          />
          <section
            ref={mobileAttachRef}
            className="attach-sheet"
            role="dialog"
            aria-modal="true"
            aria-labelledby="attach-sheet-title"
          >
            <span className="attach-sheet-grab" aria-hidden="true" />
            <header className="attach-sheet-head">
              <div>
                <h2 id="attach-sheet-title">添加到对话</h2>
                <p>
                  {pending.length > 0
                    ? `已选择 ${pending.length}${attachCap} 个附件`
                    : recentImages.length > 0
                      ? "点最近图片直接添加，或选新图片"
                      : "图片会先预览，可左右滑动查看"}
                </p>
              </div>
              <button
                type="button"
                className="attach-sheet-close"
                aria-label="关闭"
                onClick={() => setAttachMenuOpen(false)}
              >
                <svg viewBox="0 0 24 24" aria-hidden="true">
                  <path d="M6 6l12 12M18 6L6 18" />
                </svg>
              </button>
            </header>

            {recentImages.length > 0 && (
              <div className="attach-sheet-recent" aria-label="最近使用的图片">
                <div className="attach-sheet-recent-head">
                  <b>最近使用</b>
                  <button type="button" onClick={clearRecent}>清空</button>
                </div>
                <div className="attach-sheet-recent-row">
                  {recentImages.map((r) => (
                    <button
                      type="button"
                      className="attach-sheet-recent-item"
                      key={r.id}
                      aria-label={`选用最近图片：${r.name}`}
                      onClick={() => pickRecentImage(r)}
                    >
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img src={r.url} alt="" />
                    </button>
                  ))}
                </div>
              </div>
            )}

            {pending.length > 0 ? (
              <div className="attach-sheet-preview-row" aria-label="待发送附件">
                {pending.map((a) => (
                  <div className="attach-sheet-preview" key={a.id}>
                    <button
                      type="button"
                      className="attach-sheet-preview-open"
                      title={`预览：${a.name}`}
                      aria-label={`预览附件：${a.name}`}
                      onClick={() => setPreviewAttachment(a)}
                    >
                      {a.type.startsWith("image/") ? (
                        // eslint-disable-next-line @next/next/no-img-element
                        <img src={a.url} alt="" />
                      ) : (
                        <span className="attach-sheet-file">
                          <svg viewBox="0 0 24 24" aria-hidden="true">
                            <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
                            <path d="M14 2v6h6M8 13h8M8 17h5" />
                          </svg>
                          <b>{a.name}</b>
                        </span>
                      )}
                    </button>
                    <button
                      type="button"
                      className="attach-sheet-remove"
                      aria-label={`移除附件：${a.name}`}
                      onClick={() => removeAttachment(a.id)}
                    >
                      <svg viewBox="0 0 24 24" aria-hidden="true">
                        <path d="M6 6l12 12M18 6L6 18" />
                      </svg>
                    </button>
                  </div>
                ))}
              </div>
            ) : (
              <div className="attach-sheet-empty">
                <svg viewBox="0 0 24 24" aria-hidden="true">
                  <rect x="3" y="5" width="18" height="14" rx="2" />
                  <circle cx="8.5" cy="10" r="1.5" />
                  <path d="M5 17l5-5 3.5 3.5 2-2L19 17" />
                </svg>
                <span>选一张图片或文件开始</span>
              </div>
            )}

            <div className="attach-sheet-actions">
              <button type="button" onClick={openCamera}>
                <span>
                  <svg viewBox="0 0 24 24" aria-hidden="true">
                    <path d="M4 7h3l1.5-2h7L17 7h3v12H4z" />
                    <circle cx="12" cy="13" r="3.5" />
                  </svg>
                </span>
                <b>拍照</b>
              </button>
              <button type="button" onClick={() => chooseAttachments(galleryRef)}>
                <span>
                  <svg viewBox="0 0 24 24" aria-hidden="true">
                    <rect x="3" y="5" width="18" height="14" rx="2" />
                    <circle cx="8.5" cy="10" r="1.5" />
                    <path d="M5 17l5-5 3.5 3.5 2-2L19 17" />
                  </svg>
                </span>
                <b>相册</b>
              </button>
              <button type="button" onClick={() => chooseAttachments(attachRef)}>
                <span>
                  <svg viewBox="0 0 24 24" aria-hidden="true">
                    <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
                    <path d="M14 2v6h6" />
                  </svg>
                </span>
                <b>文件</b>
              </button>
            </div>
          </section>
        </>
      )}

      {cameraOpen && (
        <div className="camera-capture-mask" role="dialog" aria-modal="true" aria-labelledby="camera-capture-title">
          <div className="camera-capture-card">
            <header>
              <div>
                <h2 id="camera-capture-title">拍照添加</h2>
                <p>调整好画面后拍下这一帧</p>
              </div>
              <button type="button" aria-label="关闭拍照" onClick={() => setCameraOpen(false)}>
                <svg viewBox="0 0 24 24" aria-hidden="true">
                  <path d="M6 6l12 12M18 6L6 18" />
                </svg>
              </button>
            </header>
            <div className="camera-capture-view">
              <video ref={cameraVideoRef} muted playsInline />
            </div>
            <footer>
              <button type="button" className="camera-capture-cancel" onClick={() => setCameraOpen(false)}>
                取消
              </button>
              <button type="button" className="camera-capture-shutter" onClick={() => void captureCameraPhoto()}>
                <span aria-hidden="true" />
                拍下
              </button>
            </footer>
          </div>
        </div>
      )}

      {shotSource && (
        <ScreenshotCropper
          imageUrl={shotSource.url}
          width={shotSource.width}
          height={shotSource.height}
          onCancel={closeScreenshot}
          onConfirm={(rect) => void confirmScreenshot(rect)}
        />
      )}

      {previewFile && boundKb && (
        <FilePreviewModal
          kbId={boundKb}
          fromChat
          name={previewFile.name}
          version={previewFile.version}
          initialPage={previewFile.page}
          highlightText={previewFile.text}
          onClose={() => setPreviewFile(null)}
        />
      )}

      {previewAttachment && (
        <AttachmentPreviewModal
          attachment={previewAttachment}
          onClose={() => setPreviewAttachment(null)}
        />
      )}

      {/* ★ 2026-11-18（合并外壳）：上手说明与更新公告不再挂在这里。
          对话页进了 (console) 路由组，两者由外壳统一挂载
          （components/console/ConsoleLayout.tsx）—— 两个渲染点会让弹窗
          有机会叠两次，而它们的"已读"标记是同一个 localStorage key，
          将来改成"每次更新都弹"就是真的两条。 */}

      {/* 顶栏「反馈」打开的弹窗：内容与设置页是同一个 FeedbackCard，
          区别只是这里没有外层卡片（chrome=false） */}
      <FeedbackModal open={fbOpen} onClose={closeFeedback} page="/" />
    </>
  );
}
