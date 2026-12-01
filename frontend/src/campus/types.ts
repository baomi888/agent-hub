/**
 * 校园工具集 · 共享类型
 *
 * 板块内所有类型收在这里，避免各工具各定义一套。
 * 与存储契约相关的字段说明见 campus/docs/02_数据与本地存储契约.md。
 */

import type { ReactNode } from "react";

/** GPA 换算算法：标准 4.0 / 北大 4.0 / 加权均分（不折算绩点） */
export type GpaAlgo = "std4" | "pku" | "wavg";

/** 归一化后的课程行（新结构，数值已转为 number） */
export interface GpaRow {
  name: string;
  /** 学分，无效输入按 0 计 */
  credit: number;
  /** 成绩；null 表示未填写，不计入统计 */
  score: number | null;
}

/**
 * 旧版存储行。
 * ⚠️ 字段是缩写且全部为字符串 —— 旧版直接存 input.value，没转数字。
 * 迁移时按字符串解析，不要假设是 number。
 */
export interface LegacyGpaRow {
  n?: string;
  c?: string;
  s?: string;
}

/** 工具标识 */
export type ToolId =
  | "gpa"
  | "pomodoro"
  | "schedule"
  | "words"
  | "deadline"
  | "draw"
  | "events";

/**
 * 课表课程（新结构）。
 *
 * `day` 是 0 基列号（周一 = 0，周日 = 6）。旧版 v1 存的是 `dayOfWeek % 7`
 * （周一 = 1、周日 = 0），读旧数据时必须回拨，见 logic/schedule.ts 的 normalizeLegacyDay。
 */
export interface Course {
  id: number;
  name: string;
  /** 课块颜色，十六进制；导入时按 id 轮转分配 */
  color: string;
  day: number;
  /** 节次，逐节列出并升序，如 [1, 2] */
  sections: number[];
  teacher: string;
  classroom: string;
  /** 上课周次；null 表示每周都上 */
  weeks: number[] | null;
  notes: string;
}

/** 学期设置：第 1 周周一的日期 + 总周数 */
export interface TermSetting {
  /** YYYY-MM-DD，第 1 周周一 */
  start: string;
  weeks: number;
}

/**
 * 一天的作息（B2 · 2026-11-06，需求 4.1 + A03）。
 *
 * 只存「每节几点开始」，不存结束时间 —— 结束时间由下一节推、最后一节按 `duration` 算。
 * 存两套时间一定会出现「第 1 节 08:00–09:40，第 2 节 09:30 开始」这种自相矛盾的存档，
 * 而用户真正要改的只有开始时间。
 */
export interface PeriodPlan {
  /** 每天几节（8–14）。这是「手机一屏看全」能否成立的关键变量 */
  count: number;
  /** 每节开始时间 `HH:MM`，长度恒等于 count */
  starts: string[];
  /** 每节课上多少分钟；算结束时间与「一键重排」用 */
  duration: number;
}

/** 课表存储快照 */
export interface ScheduleSnapshot {
  courses: Course[];
  /** 课程 id 自增游标，避免删课后 id 复用 */
  seq: number;
  /** 首访塞的示例课；真导入或添加后置 false */
  sample: boolean;
  term: TermSetting | null;
  /** 上次看的周次 */
  week: number;
  /**
   * 作息。0.6.1 之前没有这个字段，读取时由 `normalizePeriodPlan()` 补默认值
   * （需求 A07：缺字段不能报错，也不能让整张表的行高突然变成 0）。
   */
  periods: PeriodPlan;
}

/** 词库级别（来自 data/words/index.json） */
export interface WordLevel {
  id: string;
  name: string;
  count: number;
  groups?: number;
}

/**
 * 词条元组，顺序固定：`[单词, 释义, 例句?, 译文?]`。
 * 用元组而不是对象，是因为词库 JSON 本身就是这个形状，转一层没有收益。
 */
export type WordItem = [string, string, string?, string?];

/** 词卡练习进度 */
export interface WordsProgress {
  /** 上次练的级别 */
  lvl: string;
  /** 每个级别上次练到第几组 */
  last: Record<string, number>;
  /** 每个级别已练完的组号 */
  done: Record<string, number[]>;
}

/**
 * 复习本条目上的两档标记。
 *
 * 负责人 2026-11-08 定的口径：「翻看 ≥5 次」标**可能不熟悉**，「点过不认识」标**确定不熟悉** ——
 * 这是两个独立条件，任一成立就进复习本，但轻重必须看得出来：
 * 前者只是"看太多次了，八成没记住"，后者是用户自己承认记不住。
 * 两条都中时按「确定不熟悉」算（一个词只需要一个结论）。
 */
export type ReviewMark = "unsure" | "sure";

/**
 * 复习本条目。
 *
 * 为什么不直接存 WordItem：复习本要能把「这个词来自哪个级别、什么时候进的、
 * 当时翻了几次才收进来」一起显示出来，元组塞不下这些；而且词库换版本后
 * 复习本不能跟着失效，所以释义与例句在入本时**复制一份**留底。
 */
export interface ReviewEntry {
  /** 单词，作为唯一键 */
  w: string;
  def: string;
  egEn?: string;
  egZh?: string;
  /** 来自哪个级别（CET4 / CET6 / FALLBACK） */
  lvl: string;
  /** 入本时间戳（ms） */
  at: number;
  /** 入本时累计翻看次数，列表里显示「翻了 7 次」 */
  flips: number;
  /** 可能不熟悉 / 确定不熟悉 */
  mark: ReviewMark;
  /** 已掌握时间戳（ms）；只在 mastered 分区里有 */
  okAt?: number;
}

/**
 * 单词熟记档案（复习本的唯一数据源）。
 *
 * `watch` 是**入本前的计数表**：每次翻面 f+1、每次点「不认识」u+1。
 * 两条线各自独立判定（f ≥ 5 → 可能不熟悉；u ≥ 1 → 确定不熟悉），
 * 任一达标就转进 `items` 并从 watch 删掉 —— 所以 watch 里只有"还没资格进本"的词。
 */
export interface WordsMemory {
  v: 1;
  watch: Record<string, { f: number; u: number; t: number }>;
  items: ReviewEntry[];
  mastered: ReviewEntry[];
}

/** 倒计时事项 */
export interface DeadlineItem {
  name: string;
  /** 本地零点的毫秒时间戳，避免时区把「还剩几天」算偏 */
  date: number;
}

/** 番茄钟当日统计（0.2.0 遗留结构，保留仅为兼容旧数据） */
export interface PomodoroDaily {
  /** YYYY-MM-DD，跨天自动归零 */
  date: string;
  count: number;
}

/* ==================== 番茄钟 · 任务与会话 ==================== */

/** 计时方向：倒计时（番茄）/ 正计时（码表） */
export type FocusDirection = "countdown" | "countup";

/**
 * 提示音色。
 *
 * 五种全部是 Web Audio 实时合成，不加载任何音频文件（省体积、无版权问题、离线可用）；
 * `none` 表示静音。
 *
 * 「自定义音频链接」在 0.3.3 去掉了：能用的只是 `.mp3` 这类文件直链，
 * 而使用者想连的是歌单页 —— 那是一个网页，`<audio>` 拿不到里面的音频。
 * 保留它等于让用户反复试一个注定失败的入口，所以整条路径下掉。
 * 旧数据里可能还存着 `custom`，读出来会当成无效值回落到默认音色。
 */
export type ChimeId = "bell" | "marimba" | "musicbox" | "wind" | "drop" | "none";

/** 提示音偏好，存 `campus.pomodoro.sound.v1` */
export interface SoundPrefs {
  chime: ChimeId;
  /** 音量 0–1 */
  volume: number;
}

/**
 * 专注模式。
 * `immersive` / `strict` 本轮暂不启用（需求 R4 已暂缓），字段先留在结构里，
 * 这样将来补模式功能不用改存储结构、不用迁移历史数据。
 */
export type FocusMode = "normal" | "immersive" | "strict";

/** 会话结束原因 */
export type FocusEndReason = "finished" | "early" | "abandoned" | "stopped";

/**
 * 长期任务。
 *
 * `category` 是统计数据的分组维度（饼图按它聚合，如「高数」归入「数学」）。
 * 任务名可以随便写，但大类要保持少而稳定，否则饼图会碎成几十片。
 */
export interface FocusTask {
  id: string;
  name: string;
  /** 大类；手动指定优先，未指定时由 logic/focusCategory 按关键词猜 */
  category: string;
  /** 课块同源色板里的十六进制色，饼图与任务列表共用 */
  color: string;
  /** 归档而不删除：删了会丢历史统计的归属 */
  archived: boolean;
  createdAt: number;
  lastUsedAt: number;
  /**
   * 最后修改时间（改名 / 归档 / 改大类都会顶它），云同步「后写胜」的依据。
   * 0.5.0 之前的数据没有这个字段，读取时用 `taskUpdatedAt()` 退回 `lastUsedAt`。
   */
  updatedAt?: number;
}

/**
 * 一次专注会话 —— 所有统计的唯一数据源。
 *
 * 刻意冗余存 `taskName` 与 `category`：任务改名、改大类、归档之后，
 * 历史记录仍按当时的名字和大类统计，不会「一改任务名，去年记录就换了标签」。
 */
export interface FocusSession {
  id: string;
  taskId: string;
  taskName: string;
  category: string;
  startedAt: number;
  endedAt: number;
  /** 有效秒数，已扣除暂停；不从 endedAt - startedAt 反推，暂停过就对不上 */
  seconds: number;
  /** 计划时长；正计时为 0 */
  plannedSeconds: number;
  direction: FocusDirection;
  mode: FocusMode;
  pausedCount: number;
  /** 切走次数，仅 immersive / strict 统计；其他模式恒为 0 */
  awayCount: number;
  awaySeconds: number;
  endReason: FocusEndReason;
  /** 已同步到服务端的时间；本地未同步为 undefined（B6 云同步用） */
  syncedAt?: number;
}

/* ==================== 番茄钟 · 统计 ==================== */

/** 统计时间维度 */
export type StatsRange = "day" | "week" | "month" | "year";

/** 按大类聚合的一行 */
export interface CategoryStat {
  category: string;
  seconds: number;
  /** 会话条数 */
  count: number;
  /** 占区间总时长的比例，0–1；总时长为 0 时为 0 */
  ratio: number;
}

/** 按任务聚合的一行（大类饼图的下钻内容） */
export interface TaskStat {
  taskId: string;
  taskName: string;
  category: string;
  seconds: number;
  count: number;
  ratio: number;
}

/** 某一天的合计，用于趋势与连续天数 */
export interface DayStat {
  /** YYYY-MM-DD（本地时区） */
  date: string;
  seconds: number;
  count: number;
}

/** 一个时间区间的完整统计结果 */
export interface PeriodSummary {
  /** 区间起点（含），本地零点 */
  from: number;
  /** 区间终点（不含） */
  to: number;
  totalSeconds: number;
  sessionCount: number;
  /** 已按秒数降序 */
  categories: CategoryStat[];
  /** 已按秒数降序 */
  tasks: TaskStat[];
  /** 按日期升序 */
  byDay: DayStat[];
}

/**
 * 下钻结果里的任务行。
 *
 * 单独一个类型而不是复用 TaskStat，是因为 `ratio` 的语义不同：
 * TaskStat.ratio 是「占区间总时长」，DrilldownTask.ratio 是「在该大类内部」。
 * 共用一个类型迟早会有人读错，宁可多定义八行。
 */
export interface DrilldownTask {
  taskId: string;
  taskName: string;
  seconds: number;
  count: number;
  /** 在该大类内部的占比，0–1 */
  ratio: number;
}

/** 点开一个大类之后的明细（饼图下钻） */
export interface CategoryDrilldown {
  category: string;
  /** 该大类合计秒数 */
  totalSeconds: number;
  /** 该大类占区间总时长的比例，0–1 */
  ratioOfAll: number;
  /** 该大类下的任务，已按秒数降序 */
  tasks: DrilldownTask[];
}

/* ==================== 大学年历表（0.8.0） ==================== */

/**
 * 年历表分类。
 *
 * 归的是**参赛作品形态**，不是主办单位 —— 学生按「我手上有什么」找比赛，
 * 比按「谁办的」找快得多。8 个学科类之外单开一个 `career`（升学就业），
 * 因为考研、国考、省考不属于「比赛」，混进证书组会让人以为它们也要交作品。
 */
export type EventCategoryId =
  | "startup"
  | "csai"
  | "ee"
  | "science"
  | "language"
  | "business"
  | "design"
  | "general"
  | "career";

/**
 * 举办周期。
 *
 * 不存「哪一年办」而存规则，是因为年历表要能看任意年份：
 * 大挑奇数年、小挑偶数年，写死年份到 2027 年就整张表作废。
 */
export type EventCycle = "annual" | "odd" | "even" | "biennial-odd" | "biennial-even";

/** 条目种类：赛事 / 证书考试 / 升学就业考试 */
export type EventKind = "contest" | "cert" | "exam";

/**
 * 月份窗口。
 *
 * `from > to` 表示跨年（如 10 月报到次年 3 月）。**不存具体日期** ——
 * 各校院赛、校赛时间年年不同，存了也是一条会过期的假精确。
 * 只有 `exact` 放已核实的当年确切日期（如数学建模 2026-09-10）。
 */
export interface EventWindow {
  /** 起始月 1–12 */
  from: number;
  /** 结束月 1–12；小于 from 表示跨年 */
  to: number;
  /** 窗口内的一句补充，如「校赛 4–5 月」 */
  note?: string;
  /** 已核实的确切日期 YYYY-MM-DD，仅比赛窗口有 */
  exact?: string;
}

/** 一条赛事 / 考试 */
export interface EventItem {
  id: string;
  name: string;
  /** 日历格与色条上用的短名，2–6 字 */
  short: string;
  kind: EventKind;
  category: EventCategoryId;
  /** 副标签，如 ["AI"]、["英语"]、["广东"] */
  tags?: string[];
  cycle: EventCycle;
  /**
   * 报名窗口，可多段。
   * 四六级上半年 3 月、下半年 9–10 月各报一次，用单值装不下，
   * 装不下就只能丢掉一次 —— 而「错过报名」恰恰是信息差最贵的地方。
   */
  signup?: EventWindow[];
  /**
   * 发生窗口，至少一段。
   * 考证的一年两考（6 月 / 12 月）、赛事的校赛—省赛—国赛，
   * 都是同一件事在不同月份发生多次，用数组表达，日历上就都能看到。
   */
  runs: EventWindow[];
  /** 一句话性质：这是什么、含金量在哪 */
  intro: string;
  /** 适合哪类学生 */
  fitFor: string;
  /** 组队与门槛 */
  require?: string;
  officialUrl?: string;
  /** 广东赛区的补充说明（不单列成条目，挂在国赛下） */
  gdNote?: string;
  /**
   * 适合的年级（1–4）。**不填 = 全年级适合**。
   *
   * 只给「明显有年级门槛」的标：教资要大三才能报、考研是大四的事、专四在大二。
   * 其余赛事大一就能打，硬编一个范围反而是假精确 —— 大二拿 ACM 金牌的人不需要被劝退。
   */
  grades?: number[];
  /** 已核实的当年确切时间，标来源年份 */
  verified?: { year: number; text: string };
}

/**
 * 用户对某条目的处置。
 *
 * 三态而不是一个「已完成」：赛事只有「参加过」，证书才有「已通过」，
 * 合成一个词会让清单分不清「我比过」和「我考过」。
 */
export type EventMark = "attended" | "passed" | "skip";

/** 年历表存储快照 */
export interface EventsState {
  v: 1;
  /** 已处置条目：id → 状态 */
  marks: Record<string, EventMark>;
  /** 用户自己加的置顶提醒；note 为空时显示条目名 */
  pins: { id: string; note?: string }[];
  /** 年级；null 表示未设置（不猜、不标「适合你」） */
  grade: 1 | 2 | 3 | 4 | null;
  /** 大四的「只看升学就业」开关，默认关 */
  careerOnly: boolean;
  view: EventView;
  /** 上次看的月份，YYYY-MM */
  month: string;
  /**
   * 是否已看过使用说明。
   *
   * 不另存一个 storage 键：这份状态本来就是「这个人在这个工具里的处境」，
   * 拆成两个键会多出一处「清了一个没清另一个」的隐患。
   */
  introSeen: boolean;
}

/** 年历表三种看法 */
export type EventView = "calendar" | "timeline" | "mine";

/* ==================== 群抽签（0.9.0） ==================== */

/**
 * 一张签条的设置。
 *
 * `count` 是份数：抽组长时「否 ×9」是一次设置，不是九次输入。
 * 抽奖场景里所有人都填 1，签池就是「一人一根签」，行为与旧版一致。
 */
export interface DrawEntry {
  /** 稳定 id，用作 React key；不用 label 是因为改名后 key 会跳 */
  id: string;
  label: string;
  count: number;
}

/** 抽中的一根签。`entryId` 指回条目，用于把多根同名签合并成「否 ×3」 */
export interface Ticket {
  entryId: string;
  label: string;
}

/** 结果里的一条：同一条目抽中多根签时合并显示 */
export interface TallyLine {
  entryId: string;
  label: string;
  count: number;
}

/**
 * 抽签玩法。
 *
 * 四种都要，是因为它们各自适合不同人数：
 *  - `wheel`  转盘，人少事大（抽 1 个）最有仪式感；
 *  - `card`   翻卡，2–5 个时一张张翻开最清楚；
 *  - `roller` 滚动，人数多、只关心结果时最快；
 *  - `tube`   签筒，抽「是/否」这类签条最贴切。
 */
export type DrawStage = "wheel" | "card" | "roller" | "tube";

/**
 * 抽签存储快照。
 *
 * 抽签本来是「抽完就完事」的临时工具，旧版刻意不落盘。
 * 加了份数之后这条就站不住了 —— 「否 ×9」重配一次成本太高，
 * 所以改成**默认记住、可一键清空**，是否记住由用户自己那个开关决定。
 */
export interface DrawState {
  v: 1;
  title: string;
  entries: DrawEntry[];
  /** 抽取数量（人 / 根签） */
  need: number;
  stage: DrawStage;
  /** 是否把这份名单存在本机；关掉时立刻清掉已存内容 */
  remember: boolean;
}

/** 工具元信息（导航与状态展示用） */
export interface ToolMeta {
  id: ToolId;
  /** 导航短标签，两个到四个字 */
  label: string;
  /** 一句话说明它是干什么的 */
  hint: string;
  /**
   * 导航图标。
   *
   * 沿用旧版 tools.html 的内联 SVG（17×17，描边 currentColor），
   * 不引图标库：六个图标占不到 2 KB，装一整个库反而多背几十 KB。
   */
  icon: ReactNode;
  /** 是否已迁移到新实现；false 表示当前仍由旧静态页承载 */
  migrated: boolean;
}
