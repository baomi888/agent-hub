"use client";

// 右侧资料库面板：标题 + 导入按钮 + 知识库列表
// 视觉：暖米黄书本风格 · 大圆角 · 柔阴影 · 金色点缀
import NavIcon from "@/components/NavIcon";
import KbCover from "./knowledge/KbCover";
import { useRef, useState, type RefObject } from "react";
import { knowledgeLink } from "@/lib/libraryPins";
import Link from "next/link";
import type { KbInfo, PublicKbInfo, SearchResult, FavoriteKbInfo } from "@/lib/types";
import {
  CHUNK_PROFILES,
  DEFAULT_PROFILE_ID,
  describeParams,
  getProfile,
  profileParams,
  type ChunkParams,
  type ChunkProfileId,
} from "@/lib/chunkProfiles";
import FilePreviewModal, { shortName } from "./FilePreviewModal";
import CornIcon from "./CornIcon";
import { fmtWhen } from "@/lib/time";
import { validateUpload } from "@/lib/uploadLimits";

/** 面板里「处理方式」的选择结果：三档之一，或用户改过数字后的自定义 */
type ReadMode = ChunkProfileId | "custom";

/**
 * 处理方式选择器。
 *
 * 之前这里直接写着「分段 500 字 / 重叠 50 字」——那是 RAG 的实现细节，
 * 用户既不知道 500 字是几段话，也不知道调大调小会怎样。
 * 现在默认只给三个能凭直觉选的档位，原始数字收进「高级设置」。
 */
function ReadModePicker({
  value,
  onPick,
  advanced,
  onToggleAdvanced,
  size,
  overlap,
  onSizeChange,
  onOverlapChange,
}: {
  value: ReadMode;
  onPick: (id: ChunkProfileId) => void;
  advanced: boolean;
  onToggleAdvanced: () => void;
  size: number;
  overlap: number;
  onSizeChange: (v: number) => void;
  onOverlapChange: (v: number) => void;
}) {
  // 高级设置里要显示「当前档位对应的数字」——选了完整就该看到 1000/100，
  // 而不是永远显示全局兜底值；改数字即刻转成自定义档
  const prof = getProfile(value);

  const hint =
    value === "custom"
      ? `自定义：每段约 ${size} 字，相邻两段重叠 ${overlap} 字`
      : `${prof.examples}，${prof.benefit}`;

  return (
    <div className="mt-0.5">
      <div className="flex items-baseline justify-between gap-2">
        <span className="text-fs-xs text-muted">这份资料想怎么读？</span>
        <button
          type="button"
          onClick={onToggleAdvanced}
          aria-expanded={advanced}
          className="shrink-0 text-fs-xs text-faint transition hover:text-ink"
        >
          {advanced ? "收起" : "高级设置"}
        </button>
      </div>

      <div className="mt-1.5 grid grid-cols-3 gap-1.5" role="group" aria-label="资料处理方式">
        {CHUNK_PROFILES.map((p) => {
          const on = value === p.id;
          return (
            <button
              key={p.id}
              type="button"
              onClick={() => onPick(p.id)}
              aria-pressed={on}
              title={`${p.examples}（每段约 ${p.size} 字）`}
              className={`flex flex-col items-center gap-px rounded-lg border py-1.5 transition ${
                on
                  ? "border-accent bg-accent-soft"
                  : "border-line bg-bg hover:border-line-strong hover:bg-fill-2"
              }`}
            >
              <span className="text-fs-xs font-medium text-ink">{p.label}</span>
              <span className="text-fs-badge text-faint">{p.short}</span>
            </button>
          );
        })}
      </div>

      <p className="mt-1.5 text-fs-xs text-faint">{hint}</p>

      {advanced && (
        <div className="mt-2 rounded-lg border border-line bg-fill-3 p-2">
          <div className="grid grid-cols-2 gap-2">
            <label className="flex flex-col">
              <span className="text-fs-badge text-muted">每段字数</span>
              <input
                type="number"
                min={100}
                max={2000}
                value={size}
                onChange={(e) => {
                  const v = Number(e.target.value);
                  if (!Number.isNaN(v)) onSizeChange(v);
                }}
                className="underline-input mt-0.5 py-1 text-fs-xs"
              />
            </label>
            <label className="flex flex-col">
              <span className="text-fs-badge text-muted">重叠字数</span>
              <input
                type="number"
                min={0}
                max={500}
                value={overlap}
                onChange={(e) => {
                  const v = Number(e.target.value);
                  if (!Number.isNaN(v)) onOverlapChange(v);
                }}
                className="underline-input mt-0.5 py-1 text-fs-xs"
              />
            </label>
          </div>
          <p className="mt-1 text-fs-badge text-faint">
            相邻两段共享的字数，防止一句话正好被切在中间。不清楚就保持默认
          </p>
        </div>
      )}
    </div>
  );
}

interface Props {
  home?: boolean;
  kbs: KbInfo[];
  /** 全站公开库（别人的，只读检索源）。不传/为空就不渲染这个分组 */
  publicKbs?: PublicKbInfo[];
  /**
   * 我收藏的公开库。默认收起全站公开库、只把这组摆出来 ——
   * 用户原话："一开始不要在这设置所有全站公开库，不是每个用户都需要全部"。
   */
  favKbs?: FavoriteKbInfo[];
  /** 收藏 / 取消收藏（星标点了要立刻亮，乐观更新在 hook 里做） */
  onToggleFavorite?: (kbId: string, on: boolean) => void;
  boundKb: string | null;
  onUpload: (kbId: string, files: File[], size?: number, overlap?: number) => Promise<void>;
  onSearch: (keyword: string) => Promise<SearchResult[]>;
  /** 联网建库：逐条抓并回调进度，完成后由页面层自动绑定 + 预填问题 */
  onWebImport: (
    kbName: string,
    urls: string[],
    onProgress: (i: number, total: number, title: string) => void,
    params?: ChunkParams
  ) => Promise<string>;
  onDeleteKb: (kbId: string) => void;
  /** 删除库内单个文件（只清它的片段） */
  onDeleteFile?: (kbId: string, name: string) => void;
  /** 按这个库自己的处理方式重新整理整库 */
  onRebuildKb?: (kbId: string) => void;
  /** 该库上次用的处理方式（浏览器本地），用于列表标签与重新整理 */
  kbChunkOf?: (kbId: string) => ChunkParams;
  onBind: (kbId: string | null) => void;
  chunkSize: number;
  chunkOverlap: number;
  onCollapse?: () => void;
  /** 中屏及以下作为浮层抽屉渲染 */
  overlay?: boolean;
  /** 抽屉是否展开（仅 overlay 时有意义） */
  open?: boolean;
  /** 抽屉容器引用，用于打开时接管焦点 */
  containerRef?: RefObject<HTMLElement | null>;
  /** 首屏还在拉资料库列表 */
  loading?: boolean;
  /**
   * 当前会话。给「从对话里收几条」用 —— 有这个才做得到「不先选会话、直接看候选」。
   * 为空时弹层第一步会退化成让用户自己挑一段对话。
   */
  sid?: string | null;
  /**
   * 打开沉淀弹层。
   *
   * 弹层本身搬到了页面层：用户消息下的「存进资料库」也要开它，而且进来时
   * 得带上那条消息的 id 才能自动勾选。面板若能自己开一个，就会出现两个实例、
   * 两套勾选状态 —— 同一件事在两处各记一份，迟早对不上。
   */
  onOpenSediment?: () => void;
}

export default function KnowledgePanel({
  home = false,
  kbs,
  publicKbs,
  favKbs,
  onToggleFavorite,
  boundKb,
  onUpload,
  onSearch,
  onWebImport,
  onDeleteKb,
  onDeleteFile,
  onRebuildKb,
  kbChunkOf,
  onBind,
  chunkSize,
  chunkOverlap,
  onCollapse,
  open = false,
  containerRef,
  loading = false,
  onOpenSediment,
}: Props) {
  const [feed, setFeed] = useState<"upload" | "web" | null>(null);
  const [uploadKb, setUploadKb] = useState("");
  const [keyword, setKeyword] = useState("");
  const [results, setResults] = useState<SearchResult[]>([]);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [importKb, setImportKb] = useState("");
  const [busy, setBusy] = useState(false);
  // 联网建库逐条抓取时的进度：「正在抓第 3/10 篇」
  const [importProgress, setImportProgress] = useState<{ i: number; total: number; title: string } | null>(null);
  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [netError, setNetError] = useState<string | null>(null);
  // 删除资料库会连带丢掉它的全部片段，先确认再删
  const [confirmDelId, setConfirmDelId] = useState<string | null>(null);
  // 展开哪个库的文件清单
  const [showLibraries, setShowLibraries] = useState(false);
  const [expandedKb, setExpandedKb] = useState<string | null>(null);
  /** 全站公开库那一组默认收起：铺开会把用户自己的库挤到看不见 */
  const [pubOpen, setPubOpen] = useState(false);
  // 待确认删除的单个文件，格式 `${kb_id}::${name}`
  const [confirmFile, setConfirmFile] = useState<string | null>(null);
  // 正在预览的文件（kb_id + 原始文件名 + 片段数）
  const [preview, setPreview] = useState<{
    kbId: string;
    name: string;
    chunks: number | null;
  } | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  // 这份资料的「处理方式」：默认均衡；用户改过数字才转成自定义
  const [readMode, setReadMode] = useState<ReadMode>(DEFAULT_PROFILE_ID);
  const [customSize, setCustomSize] = useState<number | null>(null);
  const [customOverlap, setCustomOverlap] = useState<number | null>(null);
  const [advanced, setAdvanced] = useState(false);
  // 刚建好的库名：给一句「接下来怎么用」。很多用户卡在建完之后不知道下一步
  const [justBuilt, setJustBuilt] = useState<string | null>(null);

  // 当前生效的参数：自定义档用输入框的值，其余按档位查表
  const effSize = customSize ?? chunkSize;
  const effOverlap = customOverlap ?? chunkOverlap;
  const activeParams: ChunkParams =
    readMode === "custom"
      ? { size: effSize, overlap: effOverlap }
      : profileParams(readMode);

  const pickReadMode = (id: ChunkProfileId) => setReadMode(id);
  const changeSize = (v: number) => {
    setCustomSize(v);
    setReadMode("custom");
  };
  const changeOverlap = (v: number) => {
    setCustomOverlap(v);
    setReadMode("custom");
  };

  /** 库里上次用的处理方式；没记录过（老库）就用面板当前这套 */
  const chunkOf = (kbId: string): ChunkParams => kbChunkOf?.(kbId) ?? activeParams;

  const fmtSize = (bytes: number) => {
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
  };

  const toggle = (href: string) => {
    const next = new Set(selected);
    if (next.has(href)) next.delete(href);
    else next.add(href);
    setSelected(next);
  };

  const doSearch = async () => {
    if (!keyword.trim()) return;
    setBusy(true);
    setNetError(null);
    try {
      const r = await onSearch(keyword.trim());
      setResults(r);
      setSelected(new Set());
    } catch (e) {
      setNetError(e instanceof Error ? e.message : "搜索失败，请稍后重试");
    } finally {
      setBusy(false);
    }
  };

  const doImport = async () => {
    if (!importKb.trim() || selected.size === 0) return;
    setBusy(true);
    setNetError(null);
    try {
      const urls = Array.from(selected);
      await onWebImport(
        importKb.trim(),
        urls,
        (i, total, title) => {
          setImportProgress({ i, total, title });
        },
        activeParams
      );
      setImportProgress(null);
      setJustBuilt(importKb.trim());
      setResults([]);
      setSelected(new Set());
      setImportKb("");
    } catch (e) {
      setNetError(e instanceof Error ? e.message : "导入失败，请稍后重试");
    } finally {
      setBusy(false);
    }
  };

  const onFileChange = (files: FileList | null) => {
    if (!files || files.length === 0) return;
    setUploadError(null);
    const arr = Array.from(files);
    // 用共享规则：单文件 100MB / 总量 200MB / 格式白名单，选完当场挡掉，
    // 不再等传完 + 建完库才被后端拒绝（2026-11-18 用户反馈）。
    const invalid = validateUpload(arr);
    if (invalid) {
      setUploadError(invalid);
      if (fileRef.current) fileRef.current.value = "";
      return;
    }
    setSelectedFiles(arr);
    if (uploadKb.trim()) {
      doUpload(arr);
    }
  };

  const doUpload = async (files?: File[]) => {
    const list = files ?? selectedFiles;
    if (list.length === 0 || !uploadKb.trim()) return;
    setBusy(true);
    setUploadError(null);
    try {
      await onUpload(uploadKb.trim(), list, activeParams.size, activeParams.overlap);
      setSelectedFiles([]);
      setJustBuilt(uploadKb.trim());
      if (fileRef.current) fileRef.current.value = "";
    } catch (e) {
      const msg = e instanceof Error ? e.message : "上传失败";
      setUploadError(msg);
    } finally {
      setBusy(false);
    }
  };

  return (
    <aside
      ref={containerRef}
      tabIndex={-1}
      className={`side-right flex h-full shrink-0 flex-col px-4 py-5 ${open ? "open" : ""}`}
      aria-label="资料库"
      aria-busy={loading}
      inert={!open}
    >
      {/* 头部 */}
      <div className="flex items-center justify-between">
        <h2 className="flex items-baseline gap-2.5">
          <span className="font-serif text-fs-xl font-bold text-ink"><NavIcon name="book" className="nav-heading"/>资料库</span>
          <span className="h-px w-6 bg-line-strong" />
        </h2>
        <div className="flex items-center gap-1">
          {/* 这块面板管的是「当前对话用哪个库」，改名/删库/看每个库装了什么
              都太挤（190px 宽）。这些事挪到了独立页 /knowledge，
              这里只留一个入口，别让「找资料」和「管资料」在同一个 190px 里抢位置。 */}
          <Link
            href={knowledgeLink(boundKb)}
            className="kb-manage"
            title="在独立页面里管理所有资料库"
          >
            管理
          </Link>
          {onCollapse && (
            <button
              onClick={onCollapse}
              title="收起资料库"
              aria-label="收起资料库"
              className="icon-btn"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d="m15 18-6-6 6-6" />
              </svg>
            </button>
          )}
        </div>
      </div>

      {/* 两种进料入口：我上传 / 它去搜 —— 主路径「直接问」在左侧对话区。
          ★ 原来是 grid-cols-2。R3 把字号抬到 14px 后，「网上的资料」在 80px 宽的
            格子里折成「网上的资 / 料」，最后一个字孤零零挂在第二行，加上图标
            还对不齐。侧栏只有 190px，两列永远是紧的；改成整行排，
            字号再大一档也不会散架。 */}
      <div className="mt-4 grid grid-cols-1 gap-2">
        <button
          onClick={() => setFeed(feed === "upload" ? null : "upload")}
          className={`feed-btn ${feed === "upload" ? "on" : ""}`}
          aria-expanded={feed === "upload"}
        >
          <span className="inline-flex items-center justify-center gap-1.5">
            <CornIcon name="upload" className="h-4 w-4" />
            上传文件
          </span>
        </button>
        <button
          onClick={() => setFeed(feed === "web" ? null : "web")}
          className={`feed-btn ${feed === "web" ? "on" : ""}`}
          aria-expanded={feed === "web"}
        >
          <span className="inline-flex items-center justify-center gap-1.5">
            <CornIcon name="link" className="h-4 w-4" />
            从网页导入
          </span>
        </button>
        {/* 第三个入料口：从对话里挑几句话。跟上面两个并列，因为用户在这一栏
            的心智就是「往库里加东西」，加在这里不用教他另找地方。
            它不是 toggle —— 点了直接开弹层，所以没有 on 态。
            图标沿用「+」而不是 notes：这里三个都是"加内容"的动作，
            换一个形近的图标反而像另一种东西。 */}
        <button
          onClick={() => onOpenSediment?.()}
          className="feed-btn"
          aria-haspopup="dialog"
        >
          <span className="inline-flex items-center justify-center gap-1.5">
            <CornIcon name="notes" className="h-4 w-4" />
            从对话添加
          </span>
        </button>
      </div>

      {/* 已有资料库名候选：导入框 input[list] 关联，避免手打名字和已有库差一点就新建同名库 */}
      <datalist id="kbNameList">
        {kbs.filter((k) => k.name).map((k) => (
          <option key={k.kb_id} value={k.name as string} />
        ))}
      </datalist>

      {/* 进料①：上传文档 */}
      {feed === "upload" && (
        <div className="fade-up mt-3 flex flex-col gap-2.5">
          {/* 上传文档 */}
          <div className="rounded-xl border border-line-strong bg-panel p-4">
            <h3 className="eyebrow">我的文件</h3>
            <div className="mt-2 flex flex-col gap-2">
              <input
                value={uploadKb}
                onChange={(e) => setUploadKb(e.target.value)}
                placeholder="资料库名称，如「高数上册」"
                aria-label="资料库名称"
                list="kbNameList"
                className="underline-input py-1.5 text-sm"
              />

              <ReadModePicker
                value={readMode}
                onPick={pickReadMode}
                advanced={advanced}
                onToggleAdvanced={() => setAdvanced((a) => !a)}
                size={activeParams.size}
                overlap={activeParams.overlap}
                onSizeChange={changeSize}
                onOverlapChange={changeOverlap}
              />

              <input
                ref={fileRef}
                type="file"
                multiple
                accept=".txt,.md,.pdf,.doc,.docx,.csv,.json,.jsonl,.xlsx,.pptx,image/*,.png,.jpg,.jpeg,.webp,.gif,.bmp"
                onChange={(e) => onFileChange(e.target.files)}
                className="hidden"
              />
              <button
                type="button"
                onClick={() => fileRef.current?.click()}
                disabled={busy}
                className="flex flex-col items-center justify-center gap-1.5 rounded-xl border border-dashed border-line-strong bg-bg py-5 text-center transition hover:bg-fill-2 disabled:opacity-50"
              >
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" className="h-7 w-7 text-muted">
                  <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
                  <polyline points="17 8 12 3 7 8" />
                  <line x1="12" y1="3" x2="12" y2="15" />
                </svg>
                <span className="text-sm font-medium text-ink">
                  {busy ? "正在上传并整理…" : "点击选择文件"}
                </span>
                <span className="text-fs-xs text-faint">
                  {busy
                    ? "正在解析文档、生成向量，这一步较慢，请勿重复点击或关闭页面"
                    : "支持 PDF / Word / Markdown / TXT / CSV / Excel / PPT / 图片，可多选"}
                </span>
              </button>

              {selectedFiles.length > 0 && (
                // 文件多了让列表自己滚：下面的「上传到…」按钮必须始终可见
                <div className="flex max-h-40 flex-col gap-1 overflow-y-auto overscroll-contain pr-1">
                  {selectedFiles.map((f, i) => (
                    <div key={i} className="flex items-center gap-1.5 rounded-lg border border-line bg-bg px-2 py-1.5 text-xs text-muted">
                      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" className="h-3 w-3 shrink-0 text-ink">
                        <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
                        <path d="M14 2v6h6" />
                      </svg>
                      <span className="truncate flex-1">{f.name}</span>
                      <span className="text-faint">{fmtSize(f.size)}</span>
                    </div>
                  ))}
                  {uploadError && (
                    <p className="rounded-lg border border-line-strong bg-red/5 px-2 py-1 text-fs-xs text-red-ink">
                      {uploadError}
                    </p>
                  )}
                  {!uploadKb.trim() && !uploadError && (
                    <p className="text-fs-xs text-muted">请先填写资料库名称后自动上传</p>
                  )}
                  {uploadKb.trim() && selectedFiles.length > 0 && !busy && (
                    <button
                      onClick={() => doUpload()}
                      className="btn-import mt-1 w-full py-1.5 text-xs"
                    >
                      上传到「{uploadKb}」
                    </button>
                  )}
                </div>
              )}
            </div>
          </div>
        </div>
      )}

        {/* 进料②：联网搜索导入（带逐条进度） */}
        {feed === "web" && (
          <div className="fade-up mt-3 flex flex-col gap-2.5">
            <div className="rounded-xl border border-line-strong bg-panel p-4">
              <h3 className="eyebrow">网上的资料</h3>
            <div className="mt-2 flex gap-2">
              <input
                value={keyword}
                onChange={(e) => setKeyword(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && doSearch()}
                placeholder="搜索关键词"
                aria-label="联网搜索关键词"
                className="underline-input min-w-0 flex-1 py-1.5 text-sm"
              />
              <button
                className="btn-import px-3 py-1 text-sm"
                onClick={doSearch}
                disabled={busy}
              >
                搜索
              </button>
            </div>

            <div className="mt-2 flex gap-2">
              <input
                value={importKb}
                onChange={(e) => setImportKb(e.target.value)}
                placeholder="导入到哪个资料库？"
                aria-label="导入到资料库名称"
                list="kbNameList"
                className="underline-input min-w-0 flex-1 py-1.5 text-sm"
              />
              <button
                className="btn-import px-3 py-1 text-sm"
                onClick={doImport}
                disabled={busy || selected.size === 0 || !importKb.trim()}
              >
                {importProgress ? `抓取中 ${importProgress.i}/${importProgress.total}` : `导入 ${selected.size} 条`}
              </button>
            </div>

            <ReadModePicker
              value={readMode}
              onPick={pickReadMode}
              advanced={advanced}
              onToggleAdvanced={() => setAdvanced((a) => !a)}
              size={effSize}
              overlap={effOverlap}
              onSizeChange={changeSize}
              onOverlapChange={changeOverlap}
            />

            {/* 逐条抓取进度：等待时间也是一次低成本的二次交互窗口 */}
            {importProgress && (
              <div className="mt-3 rounded-lg border border-line-strong bg-bg p-2.5">
                <div className="import-progress-bar">
                  <span style={{ width: `${(importProgress.i / importProgress.total) * 100}%` }} />
                </div>
                <p className="mt-1.5 text-fs-xs text-muted">
                  正在抓第 {importProgress.i}/{importProgress.total} 篇
                  {importProgress.title ? `：${importProgress.title}` : ""}
                </p>
              </div>
            )}

            {netError && (
              <p className="mt-2 rounded-lg border border-line-strong bg-red/5 px-2 py-1 text-fs-xs text-red-ink">
                {netError}
              </p>
            )}

            {results.length > 0 && (
              <ul className="mt-3 max-h-56 space-y-1 overflow-y-auto rounded-lg border border-line-strong bg-bg p-1.5 pr-1">
                {results.map((r) => (
                  <li
                    key={r.href}
                    className="flex items-start gap-1 rounded-lg px-1.5 py-1.5 text-sm last:border-b-0 hover:bg-fill-2"
                  >
                    <label className="flex min-w-0 flex-1 cursor-pointer items-start gap-2">
                      <input
                        type="checkbox"
                        checked={selected.has(r.href)}
                        onChange={() => toggle(r.href)}
                        className="mt-0.5 rounded accent-accent"
                      />
                      <div className="min-w-0">
                        <div className="truncate font-medium text-text">{r.title}</div>
                        <div className="line-clamp-2 text-xs text-muted">{r.body}</div>
                      </div>
                    </label>
                    <a
                      href={r.href}
                      target="_blank"
                      rel="noopener noreferrer"
                      title="跳转到官方网页"
                      className="icon-btn mt-0.5 h-7 w-7 shrink-0 justify-center rounded-lg border border-line"
                    >
                      <svg viewBox="0 0 24 24">
                        <path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6" />
                        <polyline points="15 3 21 3 21 9" />
                        <line x1="10" y1="14" x2="21" y2="3" />
                      </svg>
                    </a>
                    <a
                      href={`/api/kb/download?url=${encodeURIComponent(r.href)}`}
                      download
                      title="下载到本机"
                      className="icon-btn mt-0.5 h-7 w-7 shrink-0 justify-center rounded-lg border border-line"
                    >
                      <svg viewBox="0 0 24 24">
                        <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
                        <polyline points="7 10 12 15 17 10" />
                        <line x1="12" y1="15" x2="12" y2="3" />
                      </svg>
                    </a>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      )}

      {/* 建完库后的下一步：不少用户卡在「建好了，然后呢」 */}
      {justBuilt && (
        <div className="fade-up mt-3 flex items-start gap-2 rounded-xl border border-line bg-accent-soft px-3 py-2.5">
          <span className="mt-0.5 shrink-0 text-accent-ink">
            <CornIcon name="info" className="h-4 w-4" />
          </span>
          <p className="min-w-0 flex-1 text-fs-xs text-ink">
            「{justBuilt}」已就绪，并已设为当前资料库。回到对话框直接问里面的内容就行。
          </p>
          <button
            type="button"
            onClick={() => setJustBuilt(null)}
            aria-label="知道了"
            title="知道了"
            className="shrink-0 text-faint transition hover:text-ink"
          >
            <CornIcon name="close" className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      {/* 知识库列表 */}
      <div className="mt-3 flex-1 overflow-y-auto pr-1">
        {loading ? (
          <div className="flex flex-col gap-2 px-1 pt-1" aria-hidden="true">
            {[0, 1, 2].map((i) => (
              <div key={i} className="skel-block">
                <span className="skel-line" />
                <span className="skel-line short" />
              </div>
            ))}
          </div>
        ) : kbs.length === 0 ? (
          <div className="px-3 py-8 text-center">
            {/* 玉米线描插画：呼应「苞米地笔记本」的暖金氛围 */}
            <div className="kb-empty-illus" aria-hidden="true">
              <svg viewBox="0 0 80 80">
                {/* 玉米棒 */}
                <path d="M40 14 C29 18 25 30 27 45 C29 56 34 62 40 62 C46 62 51 56 53 45 C55 30 51 18 40 14Z" />
                {/* 颗粒：横向弧线 */}
                <path d="M31 25 C36 23 44 23 49 25" />
                <path d="M29 34 C35 32 45 32 51 34" />
                <path d="M29 43 C35 41 45 41 51 43" />
                <path d="M31 52 C36 50 44 50 49 52" />
                {/* 颗粒：纵向线 */}
                <path d="M40 15 V61" />
                <path d="M34 17 V59" />
                <path d="M46 17 V59" />
                {/* 顶须 */}
                <path d="M40 14 C39 9 36 6 33 5" />
                <path d="M40 14 C41 8 44 5 47 4" />
                <path d="M40 14 C43 10 46 8 50 8" />
                {/* 底部叶片 */}
                <path d="M38 61 C32 64 28 70 28 75 C34 73 38 68 38 61Z" />
                <path d="M42 61 C48 64 52 70 52 75 C46 73 42 68 42 61Z" />
              </svg>
            </div>
            <p className="font-serif text-sm font-medium text-ink">还没有资料库</p>
            <div className="mt-4 space-y-2 text-left">
              <div className="flex items-start gap-2.5">
                <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-[var(--accent-tint)] text-fs-badge font-bold text-[var(--text-1)]">1</span>
                <p className="text-xs text-muted">点上方「上传文件」或「从网页导入」开始建库</p>
              </div>
              <div className="flex items-start gap-2.5">
                <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-[var(--accent-tint)] text-fs-badge font-bold text-[var(--text-1)]">2</span>
                <p className="text-xs text-muted">勾选资料库左侧的勾选框绑定到当前对话</p>
              </div>
              <div className="flex items-start gap-2.5">
                <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-[var(--accent-tint)] text-fs-badge font-bold text-[var(--text-1)]">3</span>
                <p className="text-xs text-muted">回到左侧对话区开始提问</p>
              </div>
            </div>
          </div>
        ) : (
          <div className="flex flex-col">
            {home && kbs.length > 3 && <button type="button" className="kb-toggle-list" aria-expanded={showLibraries} onClick={() => setShowLibraries(v => !v)}>
              {showLibraries ? "收起列表" : "全部资料库"} · {kbs.length} <span aria-hidden="true">{showLibraries ? "⌃" : "⌄"}</span>
            </button>}
            {kbs.filter((k,i) => !home || showLibraries || i < 3 || k.kb_id === boundKb || k.kb_id === expandedKb).map((k) => {
              const bound = boundKb === k.kb_id;
              const files = k.files ?? [];
              const expanded = expandedKb === k.kb_id;
              // 这个库用的处理方式（「均衡」/「自定义 800/80」）
              const cp = chunkOf(k.kb_id);
              const cpLabel = describeParams(cp.size, cp.overlap);
              return (
                <div
                  key={k.kb_id}
                  className={`kb-row group ${bound ? "bound" : ""}`}
                >
                  <button
                    title={bound ? "取消绑定" : "绑定到当前对话"}
                    aria-label={bound ? `取消绑定资料库：${k.name || k.kb_id}` : `绑定资料库到当前对话：${k.name || k.kb_id}`}
                    aria-pressed={bound}
                    onClick={() => onBind(bound ? null : k.kb_id)}
                    className={`check ${bound ? "on" : ""}`}
                  >
                    <svg viewBox="0 0 24 24" aria-hidden="true">
                      <path d="M20 6L9 17l-5-5" />
                    </svg>
                  </button>
                  <div className="min-w-0 flex-1">
                    <button type="button" className="kb-name kb-select" onClick={() => setExpandedKb(expanded ? null : k.kb_id)} aria-expanded={expanded}>
                      <KbCover name={k.name || k.kb_id} className="rail-cover"/><span>{k.name || k.kb_id}</span>
                    </button>
                    <div className="kb-meta">
                      <span className="tag">{files.length} 文件</span>
                      <span className="tag">{k.chunks} 片段</span>
                      <span className="tag" title={`每段约 ${cp.size} 字，相邻重叠 ${cp.overlap} 字`}>
                        {cpLabel}
                      </span>
                      {k.public && <span className="tag pub">公开</span>}
                      {files.length > 0 && (
                        <button
                          type="button"
                          className="kb-manage"
                          aria-expanded={expanded}
                          onClick={() => setExpandedKb(expanded ? null : k.kb_id)}
                        >
                          {expanded ? "收起" : "管理文件"}
                        </button>
                      )}
                    </div>

                    {expanded && files.length > 0 && (
                      <ul className="kb-files">
                        {files.map((f) => {
                          const key = `${k.kb_id}::${f.name}`;
                          return (
                            <li key={f.name} className="kb-file">
                              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                                <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
                                <path d="M14 2v6h6" />
                              </svg>
                              <button
                                type="button"
                                className="kb-file-name"
                                title={`预览全文：${shortName(f.name)}`}
                                onClick={() =>
                                  setPreview({ kbId: k.kb_id, name: f.name, chunks: f.chunks })
                                }
                              >
                                {shortName(f.name)}
                              </button>
                              <span className="kb-file-meta">{f.chunks ?? "—"} 片段</span>
                              {f.origin === "web" && <span className="tag web">网上</span>}
                              {f.origin === "upload" && <span className="tag up">上传</span>}
                              {confirmFile === key ? (
                                <span
                                  className="kb-file-confirm"
                                  onKeyDown={(e) => {
                                    if (e.key === "Escape") setConfirmFile(null);
                                  }}
                                >
                                  <button
                                    title="确认删除这个文件"
                                    aria-label={`确认删除文件：${f.name}`}
                                    className="kb-del confirm"
                                    onClick={() => {
                                      onDeleteFile?.(k.kb_id, f.name);
                                      setConfirmFile(null);
                                    }}
                                  >
                                    <svg viewBox="0 0 24 24" aria-hidden="true">
                                      <path d="M20 6L9 17l-5-5" />
                                    </svg>
                                  </button>
                                  <button
                                    autoFocus
                                    title="取消"
                                    aria-label="取消删除"
                                    className="kb-del"
                                    onClick={() => setConfirmFile(null)}
                                  >
                                    <svg viewBox="0 0 24 24" aria-hidden="true">
                                      <path d="M6 6l12 12M18 6L6 18" />
                                    </svg>
                                  </button>
                                </span>
                              ) : (
                                <button
                                  title="从库里删除这个文件"
                                  aria-label={`删除文件：${f.name}`}
                                  className="kb-del"
                                  onClick={() => setConfirmFile(key)}
                                >
                                  <svg viewBox="0 0 24 24" aria-hidden="true">
                                    <path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6" />
                                  </svg>
                                </button>
                              )}
                            </li>
                          );
                        })}
                        {onRebuildKb && (
                          <li className="kb-file-foot">
                            {/* 2026-11-13：tooltip 里原来写「会用当前处理方式重新向量化」，
                                「向量化」是内部实现。用户按下这颗键要知道的是
                                "会重算一遍、之前的问题可能对不上"，不是灌向量库。 */}
                            <button
                              type="button"
                              className="kb-rebuild"
                              title={`按「${cpLabel}」把库里全部资料重新切一遍（会重新算一遍，之前问过的回答可能对不上新切法）`}
                              onClick={() => onRebuildKb(k.kb_id)}
                            >
                              按「{cpLabel}」重新整理
                            </button>
                          </li>
                        )}
                      </ul>
                    )}
                  </div>
                  {confirmDelId === k.kb_id ? (
                    <span
                      className="flex shrink-0 items-center gap-1"
                      onKeyDown={(e) => {
                        if (e.key === "Escape") setConfirmDelId(null);
                      }}
                    >
                      <button
                        title="确认删除"
                        aria-label={`确认删除资料库：${k.name || k.kb_id}`}
                        className="kb-del confirm"
                        onClick={() => {
                          onDeleteKb(k.kb_id);
                          setConfirmDelId(null);
                        }}
                      >
                        <svg viewBox="0 0 24 24" aria-hidden="true">
                          <path d="M20 6L9 17l-5-5" />
                        </svg>
                      </button>
                      <button
                        autoFocus
                        title="取消"
                        aria-label="取消删除"
                        className="kb-del"
                        onClick={() => setConfirmDelId(null)}
                      >
                        <svg viewBox="0 0 24 24" aria-hidden="true">
                          <path d="M6 6l12 12M18 6L6 18" />
                        </svg>
                      </button>
                    </span>
                  ) : (
                    <button
                      title="删除资料库"
                      aria-label={`删除资料库：${k.name || k.kb_id}`}
                      className="kb-del"
                      onClick={() => setConfirmDelId(k.kb_id)}
                    >
                      <svg viewBox="0 0 24 24" aria-hidden="true">
                        <path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6" />
                      </svg>
                    </button>
                  )}
                </div>
              );
            })}
          </div>
        )}

        {/* 我的收藏库：用户自己挑的公开库。
            放在全站公开库**之前**，因为这一组才是他日常要挂的；
            全站那一组默认折叠 —— 十几个课程库一铺开，自己的库就被挤到看不见。 */}
        {favKbs && favKbs.length > 0 && (
          <div className="mt-3">
            <p className="kb-pub-head">
              我的收藏库
              <span className="kb-pub-n">{favKbs.length}</span>
            </p>
            <div className="flex flex-col">
              {favKbs.map((k) => {
                const bound = boundKb === k.kb_id;
                return (
                  <div key={k.kb_id} className={`kb-row group ${bound ? "bound" : ""}`}>
                    <button
                      type="button"
                      title={bound ? "取消绑定" : "绑定到当前对话"}
                      aria-label={
                        bound
                          ? `取消绑定收藏库：${k.name}`
                          : `绑定收藏库到当前对话：${k.name}`
                      }
                      aria-pressed={bound}
                      onClick={() => onBind(bound ? null : k.kb_id)}
                      className={`check ${bound ? "on" : ""}`}
                    >
                      <svg viewBox="0 0 24 24" aria-hidden="true">
                        <path d="M20 6L9 17l-5-5" />
                      </svg>
                    </button>
                    <div className="min-w-0 flex-1">
                      <div className="kb-name">{k.name || k.kb_id}</div>
                      <div className="kb-meta">
                        {/* 来源与作者：官方库由后端拼成「官方课程库」，同学的是「某某 的库」 */}
                        <span className="kb-src">来源{k.source}</span>
                        <span className="tag">{k.chunks} 片段</span>
                        {k.at > 0 && <span className="tag">{fmtWhen(k.at)}</span>}
                      </div>
                    </div>
                    <button
                      type="button"
                      className="kb-fav on"
                      aria-pressed
                      title="取消收藏"
                      aria-label={`取消收藏：${k.name}`}
                      onClick={() => onToggleFavorite?.(k.kb_id, false)}
                    >
                      <CornIcon name="star" className="h-3.5 w-3.5" />
                      {(k.favs ?? 0) > 0 && <span className="lib-fav-n">{k.favs}</span>}
                    </button>
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {/* 全站公开库：别人的库，只读检索源。没有文件清单、没有删除，
            与上面的私有库分组并列而不是混在一起——归属不同，能做的事也不同。

            ★ 默认收起（2026-11-13 用户要求）：站里已经有 9 门官方课程 + 同学分享，
              全铺开会把右栏顶满，用户自己那几个库要滚半天才看得见。
              收起后只留一行「共 N 个」，想挑就去广场；挑中了才会进"我的收藏库"。 */}
        {publicKbs && publicKbs.length > 0 && (
          <div className="mt-3">
            <button
              type="button"
              className="kb-pub-head kb-pub-toggle"
              aria-expanded={pubOpen}
              onClick={() => setPubOpen((v) => !v)}
            >
              全站公开库
              <span className="kb-pub-n">{publicKbs.length}</span>
              <CornIcon name="arrow" className="kb-pub-chev" />
            </button>
            {pubOpen && (
              <>
                <div className="flex flex-col">
                  {publicKbs.map((k) => {
                    const bound = boundKb === k.kb_id;
                    return (
                      <div key={k.kb_id} className={`kb-row group ${bound ? "bound" : ""}`}>
                        <button
                          type="button"
                          title={bound ? "取消绑定" : "绑定到当前对话"}
                          aria-label={
                            bound
                              ? `取消绑定公开知识库：${k.name || k.kb_id}`
                              : `绑定公开知识库到当前对话：${k.name || k.kb_id}`
                          }
                          aria-pressed={bound}
                          onClick={() => onBind(bound ? null : k.kb_id)}
                          className={`check ${bound ? "on" : ""}`}
                        >
                          <svg viewBox="0 0 24 24" aria-hidden="true">
                            <path d="M20 6L9 17l-5-5" />
                          </svg>
                        </button>
                        <div className="min-w-0 flex-1">
                          <div className="kb-name">{k.name || k.kb_id}</div>
                          <div className="kb-meta">
                            <span className="tag">{k.chunks} 片段</span>
                            <span className="tag pub">公开</span>
                          </div>
                        </div>
                        <button
                          type="button"
                          className={"kb-fav" + (k.favorited ? " on" : "")}
                          aria-pressed={!!k.favorited}
                          title={k.favorited ? "取消收藏" : "收藏，之后在「我的收藏库」里找得到"}
                          aria-label={`${k.favorited ? "取消收藏" : "收藏"}：${k.name || k.kb_id}`}
                          onClick={() => onToggleFavorite?.(k.kb_id, !k.favorited)}
                        >
                          <CornIcon name="star" className="h-3.5 w-3.5" />
                          {(k.favs ?? 0) > 0 && <span className="lib-fav-n">{k.favs}</span>}
                        </button>
                      </div>
                    );
                  })}
                </div>
                <p className="mt-1.5 px-1 text-fs-xs text-faint">
                  别人的公开库：能挂进对话检索，但看不到文件清单，也不能修改。
                </p>
              </>
            )}
          </div>
        )}
      </div>

      {preview && (
        <FilePreviewModal
          kbId={preview.kbId}
          name={preview.name}
          chunks={preview.chunks}
          onClose={() => setPreview(null)}
        />
      )}
    </aside>
  );
}
