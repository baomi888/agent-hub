"use client";

// P4 · 每日委托
//
// 页面任务：让「知穗主动来找你」这件事**可配置、可预期、可追溯**。
//   · 可配置 —— 点「新建委托」弹窗出表单（2026-11-19 改：原来表单常驻页面，
//     手机上一进视口就在屏幕底钉一条 fixed 动作条，深色+阴影看着像坏了的黑条；
//     表单约 1000px 高，常驻还把「我的委托」挤到一屏之外）。弹窗用 DialogShell，
//     关掉后页面只剩列表，干净。
//   · 可预期 —— 每条都写清「什么时候触发」和「下次什么时候」
//   · 可追溯 —— 执行历史按 trigger 区分定时 / 手动，排查「今天为什么没收到」看这一列
//
// 关键设计点：**「预览」不投递**。
// 后端给的是 `POST /{id}/run?dry_run=true`（只生成、不改 next_run_at），
// 这正好是产品方向文档要的「系统先跑一遍，人再确认」—— 先看到内容，再决定投不投。
import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import PageShell from "@/components/console/PageShell";
import CornIcon from "@/components/CornIcon";
import DialogShell from "@/components/settings/DialogShell";
import { Callout, Field, NotReady, Seg, SkeletonLines, Switch, ToastHost } from "@/components/console/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/hooks/useAuth";
import { DEMO_DELEGATES, DEMO_RUNS } from "@/lib/consoleDemo";
import { errProbe, toProbe, type ProbeState } from "@/lib/probe";
import { fmtDate, fmtDuration, fmtHM, fmtNum, fmtRemaining, fmtWhen, toMs } from "@/lib/time";
import { useToast } from "@/lib/hooks/useToast";
import type {
  Conversation,
  Delegate,
  DelegateFreq,
  DelegateKind,
  DelegateRun,
  DelegateRunStatus,
  KbInfo,
} from "@/lib/types";

/** 启用中的委托上限。写在页面上，别让用户撞到 400 才知道 */
const MAX_ACTIVE = 5;
/** 执行历史默认露几条：再多的收进「查看全部」（2026-11-17） */
const HIST_PEEK = 3;
const TZ = "Asia/Shanghai";

const KIND_OPTIONS: { value: DelegateKind; label: string }[] = [
  { value: "study_plan", label: "学习计划" },
  { value: "review", label: "复盘" },
  { value: "encourage", label: "鼓励" },
  { value: "custom", label: "自定义" },
];
const KIND_LABEL: Record<DelegateKind, string> = {
  study_plan: "学习计划",
  review: "复盘",
  encourage: "鼓励",
  custom: "自定义",
};

const FREQ_OPTIONS: { value: DelegateFreq; label: string; hint: string }[] = [
  { value: "daily", label: "每天", hint: "每天同一时刻" },
  { value: "weekdays", label: "工作日", hint: "周一到周五" },
  { value: "weekly", label: "每周", hint: "每周固定一天" },
  { value: "interval", label: "间隔", hint: "每隔 N 分钟一次" },
];

// 下标即后端 weekday 取值：0=周一 … 6=周日（见 api/delegate.py 的 ScheduleIn.weekday）。
// 顺序刻意从「一」开始：第 0 项必须和「周一」对上，否则每周委托整体错一天。
const WEEKDAYS = ["一", "二", "三", "四", "五", "六", "日"];

const RUN_TAG: Record<DelegateRunStatus, [string, string]> = {
  succeeded: ["ok", "成功"],
  failed: ["bad", "失败"],
  running: ["info", "运行中"],
  pending: ["info", "排队中"],
  skipped: ["warn", "已跳过"],
};

/** 一条委托的「当前状态」。四档，对应四种要分开说的处境：
 *  正常 / 已暂停 / 出错（worker 自动停用）/ 待首次（刚建好还没派发过）。
 *  ★ 第 4 档以前被错归到「已暂停」——开关明明是开的，用户以为坏了。 */
type DelState = "ok" | "off" | "bad" | "wait";

const DEL_STATE_LABEL: Record<DelState, string> = {
  ok: "正常",
  off: "已暂停",
  bad: "出错",
  wait: "待首次",
};

function delState(d: Delegate): DelState {
  if (!d.enabled) return "off";
  if (d.last_error) return "bad";
  if (!d.next_run_at) return "wait";
  return "ok";
}

/* 分钟级「现在」：首屏刻度用。
   服务端没有"此刻"可言，快照返回 null，客户端挂载后再补 —— 这样不会水合不一致。 */
const subscribeMinute = (onChange: () => void) => {
  const t = window.setInterval(onChange, 60_000);
  return () => window.clearInterval(t);
};
const nowMinute = () => Math.floor(Date.now() / 60_000) * 60_000;

/** 「今天 / 明天 / 后天 / 10 月 13 日」——首屏大号时刻下面那一行，
 *  只回答「哪一天」，时刻已经用 44px 写在上面了，不再重复。 */
function dayWord(ts: number, now = new Date()): string {  const x = new Date(toMs(ts));
  const key = (v: Date) => `${v.getFullYear()}-${v.getMonth()}-${v.getDate()}`;
  const diff = Math.round((new Date(key(x)).getTime() - new Date(key(now)).getTime()) / 86400000);
  if (diff === 0) return "今天";
  if (diff === 1) return "明天";
  if (diff === 2) return "后天";
  return `${x.getMonth() + 1} 月 ${x.getDate()} 日`;
}

/** 把结构化 schedule 翻译成一句人话。用户不该看到 cron。 */
function scheduleText(d: Delegate): string {
  const s = d.schedule;
  const at = s.at ?? "—";
  if (s.freq === "interval") return `每 ${s.every_minutes ?? "?"} 分钟`;
  if (s.freq === "daily") return `每天 ${at}`;
  if (s.freq === "weekdays") return `工作日 ${at}`;
  return `每周${WEEKDAYS[s.weekday ?? 0]} ${at}`;
}

/** 列表里的一行：要么是分组标题，要么是一条委托。拍平成一个数组，
 *  渲染时只写一次委托卡 JSX —— 分层嵌套写两遍最容易两边改漏一边。 */
type DelRow =
  | {
      kind: "head";
      key: string;
      title: string;
      note: string;
      count: number;
      collapsible: boolean;
      open: boolean;
    }
  | { kind: "item"; key: string; d: Delegate; i: number };

interface FormState {
  /** null = 新建 */
  id: string | null;
  name: string;
  kind: DelegateKind;
  freq: DelegateFreq;
  at: string;
  weekday: number;
  everyMinutes: number;
  sessionId: string;
  kbId: string;
  instruction: string;
  tone: string;
  maxChars: number;
  enabled: boolean;
}

const BLANK_FORM: FormState = {
  id: null,
  name: "",
  kind: "review",
  freq: "daily",
  at: "21:00",
  weekday: 0,
  everyMinutes: 60,
  sessionId: "",
  kbId: "",
  instruction: "",
  tone: "neutral",
  maxChars: 600,
  enabled: true,
};

function toForm(d: Delegate): FormState {
  return {
    id: d.id,
    name: d.name,
    kind: d.kind,
    freq: d.schedule.freq,
    at: d.schedule.at ?? "21:00",
    weekday: d.schedule.weekday ?? 0,
    everyMinutes: d.schedule.every_minutes ?? 60,
    sessionId: d.session_id ?? "",
    kbId: d.kb_id ?? "",
    instruction: d.instruction,
    tone: d.tone,
    maxChars: d.max_chars,
    enabled: d.enabled,
  };
}

export default function DelegatePage() {
  const { toasts, showToast } = useToast();
  const auth = useAuth();
  const authedId = auth.me?.user.id ?? null;
  const [list, setList] = useState<ProbeState<Delegate[]>>({ state: "loading" });
  const [runs, setRuns] = useState<ProbeState<DelegateRun[]>>({ state: "loading" });
  const [sessions, setSessions] = useState<Conversation[]>([]);
  const [kbs, setKbs] = useState<KbInfo[]>([]);
  const [form, setForm] = useState<FormState>(BLANK_FORM);
  /** 表单弹窗是否打开。form 本身不能当开关：编辑和新建都用同一个 form 对象，
   *  关掉弹窗后 form 里还留着上次的值（下次新建会 setForm(BLANK_FORM) 覆盖），
   *  但「是否显示」必须是独立的一位状态。 */
  const [formOpen, setFormOpen] = useState(false);
  const [preview, setPreview] = useState<{ name: string; text: string } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  /** 执行历史是否展开成全量（默认只看最近 HIST_PEEK 条） */
  const [histOpen, setHistOpen] = useState(false);

  /** 打开表单：新建传 BLANK_FORM、编辑传 toForm(d)、示例预填传算好的对象。
   *  统一走这里，避免某处只 setForm 忘了 setFormOpen（点了没反应的老毛病）。 */
  const openForm = useCallback((next: FormState) => {
    setForm(next);
    setFormOpen(true);
  }, []);

  /* ---- 首次进委托页的一次性提示 ----
     用户 B 的原话：「创建委托需要先创建一个对话，我找了一分钟左右才知道这个创建对话
     是什么玩意」。首选方案（点按钮直接出表单）已经做了，但**他不知道**，所以点之前
     仍在原地找"先建对话"的入口。这条提示只解决一件事：告他不用先建任何东西。
     每个账号只出现一次，点 × 或建完第一条委托都算看过。 */
  const tipKey = authedId ? `baomi.delegate.tip.v1.${authedId}` : "";
  const [tip, setTip] = useState(false);
  useEffect(() => {
    if (!tipKey) return;
    try {
      // 从 localStorage 恢复状态：渲染期读浏览器存储在 SSR 下必炸，
      // 「effect 里读完同步 setState」是 React 认可的恢复姿势（见 React 文档
      // You Might Not Need an Effect · 初值来自外部存储的例外）。规则这条拦的是
      // 误用，这里不是。
      // eslint-disable-next-line react-hooks/set-state-in-effect
      if (!localStorage.getItem(tipKey)) setTip(true);
    } catch {
      /* 隐私模式：读不到就当没看过，提示多出现几次不算问题 */
    }
  }, [tipKey]);
  const dismissTip = useCallback(() => {
    setTip(false);
    try {
      if (tipKey) localStorage.setItem(tipKey, "1");
    } catch {
      /* ignore */
    }
  }, [tipKey]);
  /* 窄屏这把提示条收成一行，展开态只在本次会话里有效：
     它不是设置项，没必要进 localStorage（真记住「展开过」反而更怪）。 */
  const [tipOpen, setTipOpen] = useState(false);

  const loadList = useCallback(() => {
    api.delegate
      .list()
      .then((d) => setList(toProbe(d)))
      .catch((e) => setList(errProbe(e)));
    // 执行历史读全量表（/api/schedule/runs），不是逐条去问每个委托
    api.schedule
      .runs()
      .then((d) => setRuns(toProbe(d)))
      .catch(() => setRuns({ state: "absent" }));
  }, []);

  useEffect(() => {
    // 未登录不发请求：这一页自己的 useAuth 实例挂载时还没确认完身份
    // （外壳的登录门只保证「登录后才会挂载本页」，不解决这一份实例的时序），
    // 此时发出去必然是 401。登录成功会经 AUTHORIZED_EVENT 同步进 auth.me
    // （见 useAuth / api.ts），依赖变化后自动补加载。
    if (!authedId) return;
    loadList();
    api
      .listSessions()
      .then((r) => setSessions(r.sessions))
      .catch(() => {
        /* 拉不到会话就退化成「默认会话」，不影响列表展示 */
      });
    api
      .listKbs()
      .then((r) => setKbs(r.kbs))
      .catch(() => {
        /* 同上 */
      });
  }, [authedId, loadList]);

  /**
   * 接住从模板广场带过来的预填（`/delegate?new=1` + sessionStorage）。
   *
   * 模板广场的「设为每日委托」会把指令写进 sessionStorage 再跳过来 ——
   * 那条 `baomi:delegate-preset` 读完立刻删掉，否则下次用户自己点「新建委托」
   * 还会莫名其妙冒出一段模板文案。
   *
   * ⚠️ 两个刻意之处，改动前先看这里：
   *  · setState 推在 `setTimeout(..., 0)` 里 —— 本项目的 react-hooks/set-state-in-effect
   *    不允许在 effect 体内直接 setState。
   *  · **故意不返回 cleanup**。如果写成 `return () => clearTimeout(t)`，那么只要
   *    effect 的依赖（showToast）变了、effect 重跑，cleanup 就会把这个定时器取消掉，
   *    而 sessionStorage 已经在同步阶段删过了 —— 结果是预填永远不生效。
   *    防重入改由 presetGuard 这个 ref 承担（它一旦置位，后续重跑一律早退）。
   */
  const presetGuard = useRef(false);
  useEffect(() => {
    if (presetGuard.current) return;
    if (typeof window === "undefined") return;
    if (new URLSearchParams(window.location.search).get("new") !== "1") return;

    let raw: string | null = null;
    try {
      raw = sessionStorage.getItem("baomi:delegate-preset");
      if (raw) sessionStorage.removeItem("baomi:delegate-preset");
    } catch {
      return; // 隐私模式禁了 sessionStorage：没有预填可用，静默放过
    }
    if (!raw) return;

    let preset: { from?: string; instruction?: string } | null = null;
    try {
      preset = JSON.parse(raw) as { from?: string; instruction?: string };
    } catch {
      return; // 存进去的不是合法 JSON，当没这回事
    }
    if (!preset?.instruction) return;

    presetGuard.current = true;
    const from = preset.from ?? "模板";
    const instruction = preset.instruction;
    window.setTimeout(() => {
      openForm({ ...BLANK_FORM, name: from.slice(0, 32), instruction });
      // URL 上的 ?new=1 用完就清：刷新页面不该再预填一次
      window.history.replaceState(null, "", "/delegate");
      // 表单改弹窗后不用滚页面 —— openForm 已经把弹窗打开了
      showToast("info", `已按「${from}」填好指令，确认频率后保存`);
    }, 0);
  }, [openForm, showToast]);

  // 预览浮层的 Esc 关闭 + 焦点归还。
  //
  // 全项目 7 处弹层都支持 Esc，唯独这个浮层之前没有 —— 键盘用户按 Esc 毫无反应，
  // 只能 Tab 到关闭按钮。写法与 FilePreviewModal 保持一致：
  //  · 监听挂在 document 上且用 capture，确保浮层内任何焦点位置都能收到；
  //  · cleanup 里把焦点还给触发元素，否则关掉浮层后键盘用户会被甩回页面开头。
  //    ⚠️ 这里是在 effect 里读 `document.activeElement` 的写法，成立的前提是
  //    **本浮层没有任何 autoFocus/自动聚焦**。若将来给浮层加了自动聚焦，
  //    必须改成在用户点击「预览」的那一刻捕获 opener —— 否则读到的会是浮层内的元素，
  //    焦点归还就静默失效了（FilePreviewModal 正因此改用惰性 useState 抓 opener）。
  useEffect(() => {
    if (!preview) return;
    const opener = document.activeElement;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.stopPropagation();
      setPreview(null);
    };
    document.addEventListener("keydown", onKey, true);
    return () => {
      document.removeEventListener("keydown", onKey, true);
      if (opener instanceof HTMLElement) opener.focus?.();
    };
  }, [preview]);

  // 后端没上线时用演示数据顶住版面，但界面上会挂「演示数据」标记
  const isDemo = list.state === "absent";
  // useMemo 包住：条件分支会换数组引用，不包的话下面四个 useMemo 的依赖
  // 每次渲染都在变，缓存等于没有（lint: exhaustive-deps「conditional」警告）。
  const items = useMemo(
    () => (list.state === "ready" ? list.data : isDemo ? DEMO_DELEGATES : []),
    // 依赖整个 state 对象（useState 持有、引用稳定）：ProbeState 是判别联合，
    // 在 deps 里无条件取 .data 过不了类型检查（data 只在 ready 分支存在）。
    [list, isDemo]
  );
  const runItems = useMemo(
    () => (runs.state === "ready" ? runs.data : isDemo ? DEMO_RUNS : []),
    [runs, isDemo]
  );

  const activeCount = useMemo(() => items.filter((d) => d.enabled).length, [items]);

  /* 执行历史的一行汇总。原来这块只列时间，用户得自己数有多少次失败；
     改成「近 N 次 · 成功 X · 失败 Y」之后，那 50 行可以放心折叠。 */
  const runOk = runItems.filter((r) => r.status === "succeeded").length;
  const runBad = runItems.filter((r) => r.status === "failed").length;

  /* ---- 首屏主角：下一次会替你做的那一条（2026-12-14）----
     这一页的全部价值是「它会自己来找我」，那么进页面第一件事应该是
     「下一次是什么时候、做什么」，而不是先读一串委托行。
     取「启用中 + 算得出下次时间」里最快的；算不出下次的（刚建好）不参与。 */
  /* 首屏刻度的「现在」。
     用 useSyncExternalStore 而不是 useEffect + setState：服务端快照给 null（不画刻度），
     客户端挂载后拿到分钟级时间戳，天然没有水合差异，也不用在 effect 里 setState。
     每分钟走一格 —— 这一屏只有「还有多久」随时间变，秒级刷新是浪费。 */
  const nowTs = useSyncExternalStore(subscribeMinute, nowMinute, () => null);

  const nextUp = useMemo(() => {
    const cand = items.filter((d) => d.enabled && d.next_run_at);
    if (!cand.length) return null;
    return cand.reduce((a, b) => ((a.next_run_at ?? 0) <= (b.next_run_at ?? 0) ? a : b));
  }, [items]);

  const nextAt = nextUp?.next_run_at ?? 0;


  /* 今天跑了没有、跑成没有 —— 用户真正会问的是「今天为什么没收到」。
     只数**已经跑完**的（成功 / 失败）：排队中和运行中的还没结果，
     算进「已跑 N 次」会让这个数字跳来跳去，也和下面的失败数对不上。
     普通用户也看得到这一行（执行历史表才限管理员）。 */
  const todayStat = useMemo(() => {
    const key = fmtDate(new Date());
    const done = runItems.filter(
      (r) =>
        r.planned_at &&
        fmtDate(r.planned_at) === key &&
        (r.status === "succeeded" || r.status === "failed")
    );
    return {
      total: done.length,
      ok: done.filter((r) => r.status === "succeeded").length,
      bad: done.filter((r) => r.status === "failed").length,
    };
  }, [runItems]);

  /* 执行历史只对管理员整块展开：普通用户要的不是「第 37 次执行的 tokens_out」，
     而是「它上次到底跑没跑成」—— 那一句已经并进每条委托的行内（见 .dele-last）。
     整张历史表留给排障，普通用户看了只会多一个疑问。 */
  const isAdmin = Boolean(auth.me?.is_admin);

  /* 每条委托的「上次执行」：run 记录的 subject_id 就是 delegation_id
     （见 service/daily.py 的 _dispatch_one）。取最近一条，
     这样行内不用再单独请求一次，也不会和 runItems 的口径不一致。 */
  const lastRunOf = useMemo(() => {
    const m = new Map<string, DelegateRun>();
    const at = (r: DelegateRun) => r.finished_at ?? r.started_at ?? r.planned_at ?? 0;
    for (const r of runItems) {
      const sid = r.subject_id;
      if (!sid) continue;
      const cur = m.get(sid);
      if (!cur || at(r) > at(cur)) m.set(sid, r);
    }
    return (id: string) => m.get(id) ?? null;
  }, [runItems]);

  /* 这一轮走到哪了：把「还有 1 小时 37 分」画成一条会慢慢填满的进度条。
     委托是周期性的，用户真正想知道的是"这一轮还剩多少"。
     ★ 起点优先用**真实的上次执行时间**（lastRunOf），没有记录才按周期反推 ——
       反推出来的时刻只是"理论上该跑的时间"，拿它冒充"上次跑了"是骗人的。
     ★ 一开始画的是 24 小时刻度，结果 18:06 和 19:43 两个点挤在右端几乎重合；
       固定一天做尺子，对"每两小时一次"这种短周期完全没有分辨率。改成按周期算比例。 */
  const nextLastRun = useMemo(
    () => (nextUp ? lastRunOf(nextUp.id) : null),
    [nextUp, lastRunOf]
  );

  const scale = useMemo(() => {
    const s = nextUp?.schedule;
    if (!nextAt || nowTs === null || !s) return null;
    const period =
      s.freq === "daily"
        ? 86_400_000
        : s.freq === "weekly"
          ? 7 * 86_400_000
          : s.freq === "interval" && s.every_minutes
            ? s.every_minutes * 60_000
            : null;
    if (!period) return null;
    const lastMs = nextLastRun?.planned_at ? toMs(nextLastRun.planned_at) : null;
    // 记录太旧（超过 1.5 个周期）就说明这一轮还没真正跑过，别拿它当起点
    const fresh = lastMs !== null && lastMs > toMs(nextAt) - period * 1.5;
    const startMs = fresh ? (lastMs as number) : toMs(nextAt) - period;
    const total = toMs(nextAt) - startMs;
    if (total <= 0) return null;
    const pct = Math.min(100, Math.max(0, ((nowTs - startMs) / total) * 100));
    const tag = nextLastRun ? RUN_TAG[nextLastRun.status] : null;
    /* 宽屏第二个焦点：把「还有 1 小时 34 分」拆成 数 / 单位 / 余数 三段，
       数才能上到展示级字号（整串 14px 时，右半边永远只是一行灰字）。
       窄屏不渲染（.del-eta 默认 display:none）—— 328 宽下多一块就把比例拉方，
       那里 meta 行已经写着「还有 1 小时 34 分」。 */
    const mins = Math.round((toMs(nextAt) - nowTs) / 60000);
    const eta =
      mins <= 0
        ? { big: "随时", unit: "触发", rest: "" }
        : mins < 60
          ? { big: String(mins), unit: "分钟", rest: "" }
          : Math.floor(mins / 60) < 24
            ? {
                big: String(Math.floor(mins / 60)),
                unit: "小时",
                rest: mins % 60 ? `${mins % 60} 分` : "",
              }
            : { big: String(Math.floor(mins / 1440)), unit: "天", rest: "" };
    return {
      pct,
      fresh,
      eta,
      startLabel: `${dayWord(startMs, new Date(nowTs))} ${fmtHM(startMs)}`,
      /* 右端必须带「哪天」：删掉顶部小标签行后，这里只剩裸时刻时，
         明天 21:00 和今天 21:00 长得一模一样 —— 线上真实数据第一眼就撞上了。
         now 传 nowTs 而不是 new Date()，避免跨午夜时两端各算各的。 */
      atLabel: `${dayWord(nextAt, new Date(nowTs))} ${fmtHM(nextAt)}`,
      lastLabel: fresh && tag ? tag[1] : null,
      lastBad: fresh && nextLastRun?.status === "failed",
    };
  }, [nextAt, nowTs, nextUp, nextLastRun]);

  /** 正在编辑的那条（删除 / 预览要拿到完整对象，表单里只有字段） */
  const editingItem = useMemo(
    () => (form.id ? items.find((d) => d.id === form.id) ?? null : null),
    [items, form.id]
  );

  /* ---- 列表分组 ----
     原来是一张平铺的单子，用户看不出「哪些还在跑、哪些已经停了」——
     而这一页的全部价值就是"它会自己来找我"，看不出在不在跑，等于看不出有没有用。
     ★ 后端没有 status 字段，只有 enabled / next_run_at：委托是**周期性**的，
       不存在"已完成"这种终态。所以只分「正在跑」「停下来了」两组，
       不硬造一个永远为空的"已完成"组 —— 空的分类比没有分类更让人困惑。 */
  const [openPaused, setOpenPaused] = useState(false);
  const rows = useMemo(() => {
    const running = items.filter((d) => d.enabled);
    const paused = items.filter((d) => !d.enabled);
    // 组内排序：正在跑的按下次触发升序（最快来的在前，还没算出下次的垫底）；
    // 停下来的按创建时间倒序（刚停的最可能被找回来）
    const FAR = Number.MAX_SAFE_INTEGER;
    running.sort((a, b) => (a.next_run_at ?? FAR) - (b.next_run_at ?? FAR));
    paused.sort((a, b) => (b.created_at ?? 0) - (a.created_at ?? 0));
    const out: DelRow[] = [];
    if (running.length) {
      out.push({
        kind: "head",
        key: "g-run",
        title: "正在跑",
        note: "",
        count: running.length,
        collapsible: false,
        open: true,
      });
      running.forEach((d, i) => out.push({ kind: "item", key: d.id, d, i }));
    }
    if (paused.length) {
      out.push({
        kind: "head",
        key: "g-pause",
        title: "停下来了",
        note: openPaused ? "不会再触发，直到你重新打开开关" : "不会再触发",
        count: paused.length,
        collapsible: true,
        open: openPaused,
      });
      if (openPaused) paused.forEach((d, i) => out.push({ kind: "item", key: d.id, d, i }));
    }
    return out;
  }, [items, openPaused]);

  /** 演示模式下所有写操作都要明说没生效，不能假装成功 */
  const demoGuard = useCallback(
    (what: string): boolean => {
      if (!isDemo) return false;
      showToast("info", `接口待上线，${what}未提交。合入 feat/ai-module 分支后自动生效。`);
      return true;
    },
    [isDemo, showToast],
  );

  const patch = (p: Partial<FormState>) => setForm((f) => ({ ...f, ...p }));

  const submit = async () => {
    if (!form.name.trim() || form.name.trim().length < 3) {
      showToast("error", "名称至少 3 个字");
      return;
    }
    if (!form.instruction.trim()) {
      showToast("error", "生成指令不能为空 —— 它是知穗每次要照做的事");
      return;
    }
    if (form.id === null && form.enabled && activeCount >= MAX_ACTIVE) {
      showToast("error", `启用中的委托最多 ${MAX_ACTIVE} 条，请先暂停一条`);
      return;
    }
    if (demoGuard(form.id ? "保存" : "创建")) return;

    const body = {
      kind: form.kind,
      schedule: {
        freq: form.freq,
        at: form.freq === "interval" ? null : form.at,
        weekday: form.freq === "weekly" ? form.weekday : null,
        every_minutes: form.freq === "interval" ? form.everyMinutes : null,
        tz: TZ,
      },
      session_id: form.sessionId || null,
      kb_id: form.kbId || null,
      instruction: form.instruction.trim(),
      tone: form.tone,
      max_chars: form.maxChars,
      enabled: form.enabled,
    };

    setBusy("submit");
    try {
      if (form.id) {
        // name 建后不可改，所以更新时不带它进去
        await api.delegate.update(form.id, body);
        showToast("success", "已保存");
      } else {
        await api.delegate.create({ ...body, name: form.name.trim() });
        showToast("success", `已创建「${form.name.trim()}」`);
      }
      setForm(BLANK_FORM);
      setFormOpen(false);
      // 能成功建成一条，说明他早就过了"要不要先建对话"这道坎，这条提示不用再出现
      dismissTip();
      loadList();
    } catch (e) {
      showToast("error", e instanceof Error ? e.message : "提交失败，请稍后重试");
    } finally {
      setBusy(null);
    }
  };

  const toggleEnabled = async (d: Delegate, next: boolean) => {
    if (next && activeCount >= MAX_ACTIVE) {
      showToast("error", `启用中的委托最多 ${MAX_ACTIVE} 条，请先暂停一条`);
      return;
    }
    if (demoGuard(next ? "启用" : "暂停")) return;
    setBusy(`toggle-${d.id}`);
    try {
      await api.delegate.update(d.id, { enabled: next });
      loadList();
    } catch (e) {
      showToast("error", e instanceof Error ? e.message : "操作失败");
    } finally {
      setBusy(null);
    }
  };

  const doRemove = async (d: Delegate) => {
    if (!window.confirm(`删除「${d.name}」？委托本身会被移除，但它的执行记录会保留，便于回看。`)) return;
    if (demoGuard("删除")) return;
    setBusy(`del-${d.id}`);
    try {
      await api.delegate.remove(d.id);
      showToast("info", "已删除");
      if (form.id === d.id) {
        setForm(BLANK_FORM);
        setFormOpen(false);
      }
      loadList();
    } catch (e) {
      showToast("error", e instanceof Error ? e.message : "删除失败");
    } finally {
      setBusy(null);
    }
  };

  /** dryRun=true 只生成不投递；false 才是真的发到会话里 */
  const doRun = async (d: Delegate, dryRun: boolean) => {
    if (dryRun) {
      // 预览浮层 z60，DialogShell 的遮罩 portal 到 body、z97 —— 两个同时开会把
      // 预览压在弹窗底下。预览时先关表单弹窗，看完再点编辑继续改。
      setFormOpen(false);
    }
    if (demoGuard(dryRun ? "预览" : "立即执行")) {
      setPreview({
        name: d.name,
        text:
          "（演示内容）今天的复盘：\n\n你今天把二叉树三种遍历的递归实现自己写出来了，中序遍历为什么能得到有序序列也说清楚了。\n\n最该补的是线索二叉树 —— 你知道它省了栈，但说不出哪种场景下比递归更划算。\n\n明天的一条动作：找一道需要频繁找前驱/后继的题，分别用递归和线索化各做一遍，对比代码量和栈深度。",
      });
      return;
    }
    setBusy(`run-${d.id}`);
    try {
      const r = await api.delegate.run(d.id, dryRun);
      if (dryRun) {
        setPreview({ name: d.name, text: r?.content ?? "（后端未返回内容）" });
      } else {
        showToast("success", "已执行，结果存好了，回首页就能看到");
        loadList();
      }
    } catch (e) {
      showToast("error", e instanceof Error ? e.message : "执行失败");
    } finally {
      setBusy(null);
    }
  };

  const editing = form.id !== null;

  return (
    <PageShell
      title="每日委托"
      // 页头说明整句退场（2026-11-17）：「让知穗在固定时间替你复盘…」原来占两行。
      // 说的是这一页能干什么，而列表里每条委托自己就写着"每天 21:00 · 下次 …"。
      // 宽度：单列页面，980 是「两列表单 + 一行委托卡」都还读得下去的上限。
      width={980}
      actions={
        <>
          <span className="ctag">
            启用中 <b style={{ fontWeight: 700, marginLeft: 3 }}>{activeCount}</b> / {MAX_ACTIVE}
          </span>
          <button type="button" className="btn btn-primary" onClick={() => openForm(BLANK_FORM)}>
            <CornIcon name="plus" />
            新建委托
          </button>
        </>
      }
    >
      {tip && (
        /* 手机上这段说明占 190px（四条正文 + 一个关闭叉），把 hero 顶到第二屏。
           窄屏默认只留一行「第一次用？看怎么下委托」，点开才展开；宽屏 summary
           隐藏、正文常显，桌面端和原来一模一样（见 console.css 的 .del-tip-sum）。 */
        <div className={`del-tip${tipOpen ? " is-open" : ""}`}>
          <button
            type="button"
            className="del-tip-sum"
            aria-expanded={tipOpen}
            onClick={() => setTipOpen((v) => !v)}
          >
            第一次用？看怎么下委托
            <span className="del-tip-chev" aria-hidden="true" />
          </button>
          <div className="del-tip-body">
            <b>直接说你要做什么就行。</b>
            比如「每天早上 7 点提醒我背 20 个单词」。点「新建委托」直接出表单，不用先建别的。
          </div>
          <button
            type="button"
            className="del-tip-x"
            onClick={dismissTip}
            aria-label="知道了，不再提示"
          >
            ×
          </button>
        </div>
      )}
      {list.state === "loading" && (
        <div className="card card-pad">
          <SkeletonLines widths={["70%", "50%", "84%"]} />
        </div>
      )}

      {list.state === "error" && (
        <Callout icon="warn">
          委托列表读不到：{list.message}
          <button type="button" className="btn btn-ghost btn-sm" style={{ marginLeft: 10 }} onClick={loadList}>
            重试
          </button>
        </Callout>
      )}

      {(list.state === "ready" || isDemo) && (
        <>
          {isDemo && (
            <div style={{ marginBottom: 14 }}>
              <NotReady
                what="每日委托接口（/api/delegate，7 个端点）"
                note="下面的列表与历史是设计稿的演示数据，按钮点了不会真的提交。"
              />
            </div>
          )}

          {/* 2026-11-17：两栏收成一条纵列 —— 我的委托 → 新建委托 → 执行历史。
              手机上原来执行历史（最多 50 行）夹在中间，把新建表单推到了三四屏之外。 */}
          {/* 首屏主角：下一个时刻（2026-12-14 二版）。
              这一页的价值是「它会自己来找我」，所以第一屏只回答一件事：
              下一次什么时候、做什么、还要等多久。
              ★ 不用强调色铺底：金色在这个产品里是「可点的动作」的颜色，
                整块铺开就把按钮和提示条一起稀释了。这里用纸面层级 + 一条细线，
                把强调色留给大号时刻、主按钮和刻度上那个点（占画面远不到 10%）。 */}
          {nextUp && (
            <section className="del-hero" aria-label="下一次委托">
              <div className="del-hero-main">
                <span className="del-hero-hm">{fmtHM(nextAt)}</span>
                <p className="del-hero-name">{nextUp.name}</p>
                <p className="del-hero-meta">
                  {scheduleText(nextUp)}
                  {/* 「· 还有 1 小时 34 分」整段跟着分隔符一起搬进 span：
                      宽屏有右侧的 .del-eta 大字说同一件事，这里整段隐藏，
                      不能把「·」单独留在行尾（那正是这一版要消灭的残字）。 */}
                  <span className="del-hero-left"> · {fmtRemaining(nextAt)}</span>
                </p>
              </div>

              {scale && (
                <div className="del-scale" aria-hidden="true">
                  <div className="del-scale-track">
                    <span className="del-scale-fill" style={{ width: `${scale.pct}%` }} />
                    <span className="del-scale-at" style={{ left: `${scale.pct}%` }} />
                  </div>
                  <div className="del-scale-labels">
                    <span className={scale.lastBad ? "is-bad" : undefined}>
                      {scale.fresh ? "上次" : "这一轮"} {scale.startLabel}
                      {scale.lastLabel && ` · ${scale.lastLabel}`}
                    </span>
                    {/* 右端补上「下次」：上一版这行写在小标签里（「下一次 · 今天」），
                        去掉那行后语义得在这里接住，否则只剩一个裸时刻。 */}
                    <span>下次 {scale.atLabel}</span>
                  </div>
                </div>
              )}

              {/* 右半区（仅宽屏）：还剩多久的大字 + 两颗动作，竖着叠成一列。
                  原来按钮单独挂在右中，530px 的横向空间里只有两颗 44 高的按钮，
                  中间整片是空的 —— 现在这一列有 54 + 44 的内容，卡片不再是扁条。 */}
              <div className="del-hero-side">
                {scale && (
                  <div className="del-eta">
                    <span className="del-eta-label">还剩</span>
                    <span className="del-eta-val">
                      <b>{scale.eta.big}</b>
                      <span className="del-eta-unit">{scale.eta.unit}</span>
                      {scale.eta.rest && <span className="del-eta-rest">{scale.eta.rest}</span>}
                    </span>
                  </div>
                )}

                <div className="del-hero-acts">
                  <button
                    type="button"
                    className="btn btn-primary btn-sm"
                    disabled={busy === `run-${nextUp.id}`}
                    onClick={() => void doRun(nextUp, true)}
                  >
                    预览这次
                  </button>
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm"
                    onClick={() => openForm(toForm(nextUp))}
                  >
                    改设置
                  </button>
                </div>
              </div>
            </section>
          )}

          <div className="del-page">
            <div>
              <p className="sec-label del-sec">
                我的委托{isDemo && <span className="ctag warn" style={{ marginLeft: 6 }}>演示数据</span>}
                <span className="del-today">
                  今天已跑 {todayStat.total} 次
                  {todayStat.total === 0
                    ? " · 还没到点"
                    : todayStat.bad > 0
                      ? ` · 失败 ${todayStat.bad}`
                      : " · 全部成功"}
                </span>
              </p>

              <div className="card card-pad">
                {items.length === 0 ? (
                  <div style={{ padding: "10px 2px" }}>
                    <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                      <CornIcon name="clock" className="h-7 w-7" />
                      <div>
                        <div className="card-title">让知穗每天主动找你一次</div>
                        <div className="meta" style={{ marginTop: 3 }}>
                          比如每晚 21:00 把当天学过的东西复盘成一段话，存到你的复习记录里。
                        </div>
                      </div>
                    </div>
                    <button
                      type="button"
                      className="btn btn-ghost btn-sm"
                      style={{ marginTop: 12 }}
                      onClick={() =>
                        openForm({
                          ...BLANK_FORM,
                          name: "每日学习复盘",
                          kind: "review",
                          instruction:
                            "根据我今天的学习产出给一段复盘：先说清我今天掌握了什么，再指出一个最该补的漏洞，最后给明天一条具体到动作的建议。",
                        })
                      }
                    >
                      <CornIcon name="plus" />
                      用这个示例填一份
                    </button>
                  </div>
                ) : (
                  rows.map((r) => {
                    if (r.kind === "head") {
                      return (
                        <button
                          key={r.key}
                          type="button"
                          className={`del-group-head${r.collapsible ? " is-collapsible" : ""}`}
                          aria-expanded={r.open}
                          onClick={() => {
                            if (r.collapsible) setOpenPaused((v) => !v);
                          }}
                        >
                          <span className="del-group-title">
                            {r.title}
                            <em>{r.count}</em>
                          </span>
                          <span className="del-group-note">{r.note}</span>
                          {r.collapsible && (
                            <span className="del-group-toggle">{r.open ? "收起" : "展开"}</span>
                          )}
                        </button>
                      );
                    }
                    const d = r.d;
                    const dState = delState(d);
                    const last = lastRunOf(d.id);
                    /* 上面那块 hero 讲的就是这一条：时刻、频率、还剩多久、下次是哪天。
                       列表里再写一遍，是同一句话在 200px 内说两次（手机首屏为此多花
                       近 100px）。主角卡只留「状态 + 上一轮去哪了 + 两个动作」，
                       排期一律归 hero —— 一条信息在全页只出现一次。 */
                    const isHero = nextUp?.id === d.id;
                    const [lastCls, lastLabel] = last
                      ? RUN_TAG[last.status] ?? ["warn", last.status]
                      : ["", ""];
                    // 「下次什么时候」这件事有四种状态，必须分开说：
                    //   · 关掉了 → 已暂停
                    //   · worker 自动停用 → 说清原因（last_error）
                    //   · 刚建好、还没派发过 → next_run_at 是 NULL，但**不是暂停**
                    //   · 正常 → 下次时间 + 还有多久
                    // ★ 第 3 种以前被错归到「已暂停」，开关明明是开的，用户以为坏了。
                    //   next_run_at=NULL 在后端语义里是「待首次派发」（save_delegation 注释）。
                    return (
                    <div key={d.id}>
                      {r.i > 0 && <div className="divide" />}
                      <div className="dele">
                        <div className="dele-main">
                          <div className="dele-name">
                            {d.name}
                            <span className="dele-kind">{KIND_LABEL[d.kind] ?? d.kind}</span>
                          </div>
                          <div className="dele-when">
                            <span className={`del-st ${dState}`}>{DEL_STATE_LABEL[dState]}</span>
                            {/* 主角卡不复述 hero 已经说过的排期（频率 / 下次 / 还剩多久）。
                                出错原因例外：那是 hero 没有的事，必须留在这一行。 */}
                            {!isHero && (
                              <span className="sched">
                                <CornIcon name={d.schedule.freq === "weekly" ? "calendar" : "clock"} />
                                {scheduleText(d)}
                              </span>
                            )}
                            {/* 状态用一枚标签先说完（正常 / 已暂停 / 出错 / 待首次），
                                后面才是细节：出错说原因、正常说下次、待首次说一句解释。
                                原来这四种处境都是一行灰字，扫一眼分不出哪条出了问题。 */}
                            {dState === "bad" && <span className="dele-bad">{d.last_error}</span>}
                            {!isHero && dState === "ok" && d.next_run_at && (
                              <span className="next">
                                下次 {fmtWhen(d.next_run_at)}
                                {/* 相对时间（还有 5 小时）只有 24h 内才直观，
                                    窄屏放不下就让位，绝对时刻已经说清了 */}
                                <span className="dele-remain">（{fmtRemaining(d.next_run_at)}）</span>
                              </span>
                            )}
                            {!isHero && dState === "wait" && <span className="dele-wait">等第一次执行</span>}
                            {/* 这一行原本写着「每天 21:00 · 下次 今天 21:00（还有 1 小时）」
                                —— 与上面的 hero 一字不差。删掉后如果不作声，读起来像
                                「这条少了下次时间」，所以补一句指路，而不是把信息搬回来。 */}
                            {isHero && <span className="dele-wait">下一次就在上面</span>}
                          </div>
                          {/* 上次执行 / 结果去处：合成一行次要信息。
                              分开写时每条委托要读四行字，列表读起来像文档；
                              合成一行后，一屏能多看见一条委托。 */}
                          {(last || d.session_title || d.kb_name) && (
                            <div className="dele-foot">
                              {last && (
                                <span className="dele-foot-item">
                                  上次 {last.planned_at ? fmtWhen(last.planned_at) : "—"}
                                  <span className={`ctag ${lastCls}`} style={{ marginLeft: 6 }}>
                                    {lastLabel}
                                  </span>
                                  {last.trigger === "manual" && <span className="dele-dim">手动</span>}
                                  {last.error && <span className="dele-bad"> · {last.error}</span>}
                                </span>
                              )}
                              {d.session_title && (
                                <span className="dele-foot-item">
                                  结果放回 <b>{d.session_title}</b>
                                </span>
                              )}
                              {d.kb_name && (
                                <span className="dele-foot-item">
                                  只参考 <b>{d.kb_name}</b>
                                </span>
                              )}
                            </div>
                          )}
                        </div>
                        <div className="dele-side">
                          <Switch
                            checked={d.enabled}
                            disabled={busy === `toggle-${d.id}`}
                            label={`${d.name} 启用`}
                            onChange={(v) => void toggleEnabled(d, v)}
                          />
                        </div>
                        <div className="dele-acts">
                          <button
                            type="button"
                            className="btn btn-ghost btn-sm"
                            disabled={busy === `run-${d.id}`}
                            onClick={() => void doRun(d, false)}
                          >
                            <CornIcon name="bolt" />
                            立即执行
                          </button>
                          <button
                            type="button"
                            className="icon-btn"
                            title="编辑"
                            aria-label={`编辑 ${d.name}`}
                            onClick={() => openForm(toForm(d))}
                          >
                            <CornIcon name="pencil" />
                          </button>
                        </div>
                      </div>
                    </div>
                    );
                  })
                )}
              </div>

              {/* ============ 新建 / 编辑表单：弹窗（2026-11-19）============
                  表单不再常驻页面：原来 1000px 的字段把列表挤出首屏，还在手机底部
                  钉一条 fixed 动作条（就是用户看到的"黑条+按钮"）。现在点「新建委托」
                  或列表里的「编辑」才弹出来，关掉后页面只剩列表和历史。 */}
              {formOpen && (
                <DialogShell
                  open={formOpen}
                  wide
                  title={editing ? "编辑委托" : "新建委托"}
                  desc="写清楚知穗每次要做什么、什么时候做。名字建好后不能改。"
                  busy={busy === "submit"}
                  onClose={() => setFormOpen(false)}
                  footer={
                    <div className="del-dlg-foot">
                      <button
                        type="button"
                        className="btn btn-ghost"
                        disabled={busy === "submit"}
                        onClick={() => setFormOpen(false)}
                      >
                        取消
                      </button>
                      <button
                        type="button"
                        className="btn btn-primary"
                        disabled={busy === "submit"}
                        onClick={() => void submit()}
                      >
                        <CornIcon name="check" />
                        {editing ? "保存" : "创建"}
                      </button>
                    </div>
                  }
                >
                <div className="del-form-grid">
                  <Field className="wide" label="名称（3–32 字，建后不可改）">
                    <input
                      className="input"
                      value={form.name}
                      maxLength={32}
                      disabled={editing}
                      placeholder="例如：每日学习复盘"
                      onChange={(e) => patch({ name: e.target.value })}
                    />
                  </Field>

                  <div className="field">
                    <span className="f">类型</span>
                    <Seg
                      ariaLabel="委托类型"
                      options={KIND_OPTIONS}
                      value={form.kind}
                      onChange={(v) => patch({ kind: v })}
                    />
                  </div>

                  <div className="field">
                    <span className="f">频率</span>
                    <Seg
                      ariaLabel="触发频率"
                      options={FREQ_OPTIONS}
                      value={form.freq}
                      onChange={(v) => patch({ freq: v })}
                      stretch
                    />
                  </div>

                  {form.freq === "interval" ? (
                    <Field label="每多少分钟一次" hint="最小 60 分钟（1 小时），最多 1440">
                      <input
                        className="input"
                        type="number"
                        min={60}
                        max={1440}
                        value={form.everyMinutes}
                        onChange={(e) => patch({ everyMinutes: Number(e.target.value) || 60 })}
                      />
                    </Field>
                  ) : (
                    <div className="row field wide">
                      <div style={{ flex: 1 }}>
                        <Field label="触发时间">
                          <input
                            className="input"
                            type="time"
                            value={form.at}
                            onChange={(e) => patch({ at: e.target.value })}
                          />
                        </Field>
                      </div>
                      <div style={{ flex: 1 }}>
                        <Field label="时区" hint="当前只支持一个时区">
                          <input className="input" value={TZ} disabled />
                        </Field>
                      </div>
                    </div>
                  )}

                  {form.freq === "weekly" && (
                    <div className="field">
                      <span className="f">星期几</span>
                      <Seg
                        ariaLabel="星期几"
                        options={WEEKDAYS.map((w, i) => ({ value: String(i), label: w }))}
                        value={String(form.weekday)}
                        onChange={(v) => patch({ weekday: Number(v) })}
                        stretch
                      />
                    </div>
                  )}

                  <Field label="结果放在哪" hint="不选就放默认位置">
                    <select
                      className="input"
                      value={form.sessionId}
                      onChange={(e) => patch({ sessionId: e.target.value })}
                    >
                      <option value="">默认位置（不用选）</option>
                      {sessions.map((s) => (
                        <option key={s.id} value={s.id}>
                          {s.title}
                        </option>
                      ))}
                    </select>
                  </Field>

                  <Field label="绑定资料库（可选）" hint="绑了之后生成时只参考这个库">
                    <select
                      className="input"
                      value={form.kbId}
                      onChange={(e) => patch({ kbId: e.target.value })}
                    >
                      <option value="">不绑定</option>
                      {kbs.map((k) => (
                        <option key={k.kb_id} value={k.kb_id}>
                          {k.name}
                        </option>
                      ))}
                    </select>
                  </Field>

                  <Field className="wide" label="生成指令" hint="知穗每次要照做的事，写得越具体结果越稳">
                    <textarea
                      className="input"
                      value={form.instruction}
                      maxLength={1000}
                      placeholder="例如：根据我今天的学习产出给一段复盘，先说掌握了什么，再指出一个最该补的漏洞。"
                      onChange={(e) => patch({ instruction: e.target.value })}
                    />
                  </Field>

                  <div className="row field wide">
                    <div style={{ flex: 1 }}>
                      <Field label="语气">
                        <select
                          className="input"
                          value={form.tone}
                          onChange={(e) => patch({ tone: e.target.value })}
                        >
                          <option value="neutral">中性</option>
                          <option value="warm">温和</option>
                          <option value="strict">严格</option>
                        </select>
                      </Field>
                    </div>
                    <div style={{ flex: 1 }}>
                      <Field label="长度上限（字）">
                        <input
                          className="input"
                          type="number"
                          min={200}
                          max={2000}
                          step={50}
                          value={form.maxChars}
                          onChange={(e) => patch({ maxChars: Number(e.target.value) || 600 })}
                        />
                      </Field>
                    </div>
                  </div>

                  <div
                    className="field wide"
                    style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}
                  >
                    <span style={{ fontSize: "var(--fs-sm)", color: "var(--text-2)" }}>
                      {editing ? "启用这条委托" : "创建后立即启用"}
                    </span>
                    <Switch
                      checked={form.enabled}
                      label="启用"
                      onChange={(v) => patch({ enabled: v })}
                    />
                  </div>

                  {/* 预览与删除：从行内挪到编辑面板里。
                      行内只留「开关 + 立即执行」两件事（任务型布局），
                      预览是「配置时验证」的动作、删除是不可逆的破坏性动作，
                      两者都属于「打开这一条再动手」，摆在列表上每行重复一遍只是噪音。 */}
                  {editing && editingItem && (
                    <div className="form-tools wide">
                      <button
                        type="button"
                        className="btn btn-ghost btn-sm"
                        disabled={busy === `run-${editingItem.id}`}
                        onClick={() => void doRun(editingItem, true)}
                      >
                        先预览一次
                      </button>
                      <button
                        type="button"
                        className="btn btn-danger btn-sm"
                        disabled={busy === `del-${editingItem.id}`}
                        onClick={() => void doRemove(editingItem)}
                      >
                        <CornIcon name="trash" />
                        删除这条
                      </button>
                    </div>
                  )}
                  {editing && (
                    <p className="hint wide" style={{ marginTop: 8 }}>
                      「先预览一次」只生成内容给你看一遍，不会发到会话里，也不会改下次触发时间。
                    </p>
                  )}

                  <p className="hint wide">
                    启用中的委托上限 {MAX_ACTIVE} 条；名字撞上已有的会自动提醒你换一个。
                  </p>
                
                
                </div>
                </DialogShell>
              )}

              {/* ---- 执行历史：只给管理员 ----
                  普通用户要的是「它上次跑成没有」，那一句已经并进每条委托的行内；
                  整张表的价值在排障（哪次定时、耗时多少、烧了多少 token）。

                  ★ 2026-11-17 换了显示方式：默认只露最近 3 条 + 一行汇总，
                    其余收进「查看全部」。原来最多 50 条平铺，一条 40px，
                    光这一块就 2000px —— 手机上要划六屏才到底，
                    而每天真正要看的是「最近跑成没有」这 3 条。 */}
              {isAdmin && (
                <>
                  <p className="sec-label del-hist-head" style={{ marginTop: 22 }}>
                    执行历史
                    <span className="del-hist-sum">
                      近 {runItems.length} 次 · 成功 {runOk}
                      {runBad > 0 ? ` · 失败 ${runBad}` : ""}
                    </span>
                  </p>
                  <div className="card card-pad">
                    {runItems.length === 0 ? (
                      <p className="hint" style={{ marginTop: 0 }}>
                        还没有执行记录。第一次触发之后，这里会显示每次的结果和耗时。
                      </p>
                    ) : (
                      <>
                        <div className="del-hist-list">
                          {(histOpen ? runItems : runItems.slice(0, HIST_PEEK)).map((r) => {
                            const [cls, label] = RUN_TAG[r.status] ?? ["warn", r.status];
                            const dur = fmtDuration(r.started_at, r.finished_at);
                            return (
                              <div className="run run--tight" key={r.run_id}>
                                <span className="when">
                                  {r.planned_at ? fmtWhen(r.planned_at) : "—"}
                                </span>
                                <span>
                                  <span className={`ctag ${cls}`}>{label}</span>{" "}
                                  <span className="meta">
                                    {r.trigger === "manual" ? "手动" : "定时"}
                                    {dur ? ` · ${dur}` : ""}
                                    {r.error ? ` · ${r.error}` : ""}
                                  </span>
                                </span>
                                <span className="meta">
                                  {r.tokens_out ? `${fmtNum(r.tokens_out)} tok` : ""}
                                </span>
                              </div>
                            );
                          })}
                        </div>
                        {runItems.length > HIST_PEEK && (
                          <button
                            type="button"
                            className="del-hist-more"
                            aria-expanded={histOpen}
                            onClick={() => setHistOpen((v) => !v)}
                          >
                            {histOpen ? "收起" : `查看全部 ${runItems.length} 条`}
                          </button>
                        )}
                      </>
                    )}
                  </div>
                </>
              )}
            </div>

          </div>
        </>
      )}

      {/* ---- 预览浮层：dry_run 的产物，只给人看 ---- */}
      {preview && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="预览生成内容"
          style={{
            position: "fixed",
            inset: 0,
            background: "rgba(0,0,0,.42)",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            padding: 20,
            zIndex: 60,
          }}
          onClick={() => setPreview(null)}
        >
          <div
            className="card card-pad"
            style={{ maxWidth: 560, width: "100%", maxHeight: "80vh", overflowY: "auto" }}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="card-head">
              <span className="card-title">预览 · {preview.name}</span>
              <button
                type="button"
                className="icon-btn"
                aria-label="关闭预览"
                onClick={() => setPreview(null)}
              >
                <CornIcon name="close" />
              </button>
            </div>
            <p className="hint" style={{ marginTop: 4 }}>
              这是 <code>dry_run</code> 的结果：没有真的执行，也没有改下次触发时间。
            </p>
            <div
              style={{
                marginTop: 12,
                whiteSpace: "pre-wrap",
                fontSize: "var(--fs-lg)",
                lineHeight: "var(--lh-loose)",
              }}
            >
              {preview.text}
            </div>
          </div>
        </div>
      )}

      <ToastHost toasts={toasts} />
    </PageShell>
  );
}
