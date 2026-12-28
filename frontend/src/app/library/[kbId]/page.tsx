"use client";

/**
 * 公开资料页（/library/{kb_id}）。
 *
 * 2026-11-13 起**同学分享的库也能进这一页**（由库主决定仅观看还是可下载），
 * 所以页面上不再写死"官方"：徽标、副标题、页脚按 `data.official` 分叉。
 *
 * 广场上点「查看资料」进到这里：一门课一页，列出这门课的全部官方资料，
 * 每份都能**在线看**或者**下载到本地**。
 *
 * 与 /library 的分工：
 *   - 广场负责"有哪些课"（卡片墙 + 同学分享的库）；
 *   - 这一页负责"这门课有什么"，所以它不需要搜索和排序，只需要清单清楚。
 *
 * 三条实现取舍：
 *   1. 不用弹层放整页内容 —— 资料多的课有十几份，弹层里再套一层滚动很难用；
 *      单开一页还能直接分享链接、手机返回键也符合预期。
 *   2. PDF 不抽文字：浏览器自带阅读器能翻页、缩放、选中文字，比后端抽出来的
 *      纯文本好得多，所以 PDF 走 `<iframe src=...&inline=1>`。
 *   3. Word/表格/文本才走后端抽正文（浏览器打不开 docx），抽不出文字时
 *      （扫描件）明确提示"只能下载"，而不是给一个空白预览。
 */
import NavIcon from "@/components/NavIcon";
import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import PublicFiles from "@/components/library/PublicFiles";
import CornIcon from "@/components/CornIcon";
import KbBoard from "@/components/library/KbBoard";
import KbCover from "@/components/knowledge/KbCover";
import { officialCourseTheme } from "@/components/library/courseThemes";
import AuthGate from "@/components/AuthGate";
import { AuthLoading } from "@/components/boot/BootSplash";
import { ToastHost } from "@/components/console/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/hooks/useAuth";
import { useToast } from "@/lib/hooks/useToast";
import type { OfficialKbDetail, OfficialKbFile } from "@/lib/types";

/** 卡片左侧方块里的字：取名字第一个字符 */

/** 文件名与所在文件夹拆开：清单按文件夹分组，行内只显示文件名 */
function splitName(name: string): { folder: string; base: string } {
  const parts = (name || "").split("/");
  const base = parts.pop() || name;
  return { folder: parts.join("/"), base };
}

/** 人类可读体积。0 表示原件没留存，显示成「—」而不是「0 B」 */
/** 能直接在浏览器里内嵌的类型（与后端 _INLINE_EXT 对齐） */
const INLINE_EXT = new Set(["pdf", "png", "jpg", "jpeg", "webp", "gif"]);

/**
 * 窄屏（≤1024，手机 + 平板）判定。
 *
 * 为什么必须按设备分两套：`<iframe src="x.pdf">` 在 iOS Safari / 微信内置浏览器里
 * 只会渲染第一页，手指上下滑不动、也没有全屏入口 —— 这是 WebKit 对 iframe 内 PDF
 * 的限制，改 CSS 改不出来（把 iframe 撑到 100dvh 也一样，滑的仍是外层而不是 PDF）。
 *
 * 所以窄屏改成把 PDF 直链交给系统阅读器（自带滚动、双指缩放、全屏、页码）；
 * 桌面保留 iframe，因为内嵌确实更顺手，没必要为了统一而退步。
 *
 * 用 matchMedia 而不是 CSS：这里要改的是「渲染什么元素」，不是「长什么样」。
 * 服务端没有 window，getServerSnapshot 先按桌面渲染，客户端 hydrate 后立刻纠正，
 * 不会出现两份 HTML 对不上的告警。
 */
const NARROW_QUERY = "(max-width: 1024px)";

function subscribeNarrow(onChange: () => void) {
  const mq = window.matchMedia(NARROW_QUERY);
  mq.addEventListener("change", onChange);
  return () => mq.removeEventListener("change", onChange);
}

function useIsNarrow(): boolean {
  return useSyncExternalStore(
    subscribeNarrow,
    () => window.matchMedia(NARROW_QUERY).matches,
    () => false,
  );
}

/** 这份资料有没有「原版文件」可交给浏览器打开（PDF 原件，或 Word 导出的同名 PDF） */
const hasNative = (f: OfficialKbFile) => INLINE_EXT.has(f.ext) || !!f.preview_file;

export default function CourseLibraryPage() {
  const auth = useAuth();
  const router = useRouter();
  const params = useParams<{ kbId: string }>();
  const kbId = typeof params?.kbId === "string" ? params.kbId : "";
  const { toasts, showToast } = useToast();

  const [data, setData] = useState<OfficialKbDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);
  const [opening, setOpening] = useState(false);
  /** 正在预览的那份资料；null = 没开预览 */
  const [viewing, setViewing] = useState<OfficialKbFile | null>(null);
  /** 资料名搜索。一个库里几十份资料时，靠滚着找太慢 */

  /** 收藏 / 复制这两件事都要等接口，各自一个忙态防连点 */
  const [favBusy, setFavBusy] = useState(false);
  const [forking, setForking] = useState(false);
  /** 手机/平板：原版 PDF 不走弹层，直接交给系统阅读器 */
  const narrow = useIsNarrow();

  const load = useCallback(async () => {
    if (!kbId) return;
    setLoading(true);
    setErr(null);
    try {
      setData(await api.getOfficialKb(kbId));
    } catch (e) {
      setErr(e instanceof Error ? e.message : "加载失败，请稍后重试");
    } finally {
      setLoading(false);
    }
  }, [kbId]);

  useEffect(() => {
    if (!auth.me) return;
    // 与 /library 同样放宏任务里：直接在 effect 体里 setLoading 会被
    // react-hooks/set-state-in-effect 判成级联渲染
    const t = window.setTimeout(() => void load(), 0);
    return () => window.clearTimeout(t);
  }, [auth.me, load]);

  const openInChat = async () => {
    if (!data || opening) return;
    setOpening(true);
    try {
      const conv = await api.createSession(`关于「${data.name}」的提问`, data.kb_id);
      // 带上库名，让新对话顶部给一条「已挂上 XX」的确认。
      // 对话页原本只有一个金色小图标标识绑库、库名藏在 title 里，用户从广场
      // 跳过来只看到图标、不知道挂的是哪个库 —— 这条一次性确认补上「办成了」的可见反馈。
      router.push(`/?sid=${encodeURIComponent(conv.id)}&kbname=${encodeURIComponent(data.name)}`);
    } catch (e) {
      showToast("error", e instanceof Error ? e.message : "打开对话失败，请稍后重试");
      setOpening(false);
    }
  };

  /** 收藏 / 取消收藏。先改本地状态：星标点下去要立刻亮，等一个来回会让人再点一次 */
  const toggleFav = async () => {
    if (!data || favBusy) return;
    const on = !data.favorited;
    setFavBusy(true);
    setData((d) =>
      d ? { ...d, favorited: on, favs: Math.max(0, (d.favs ?? 0) + (on ? 1 : -1)) } : d,
    );
    try {
      const r = on ? await api.addFavorite(data.kb_id) : await api.removeFavorite(data.kb_id);
      setData((d) => (d ? { ...d, favorited: r.favorited, favs: r.favs } : d));
      showToast(
        "success",
        on ? "已收藏，在资料库面板的「我的收藏库」里能找到它" : "已取消收藏",
      );
    } catch (e) {
      setData((d) =>
        d ? { ...d, favorited: !on, favs: data.favs } : d,
      );
      showToast("error", e instanceof Error ? e.message : "操作失败，请稍后重试");
    } finally {
      setFavBusy(false);
    }
  };

  /**
   * 复制成我的库。
   *
   * 复制要重新 embedding，几十份资料要跑一会儿，所以按钮置为"复制中…"并禁点 ——
   * 连点会产生两次复制请求，第二次虽然同名复用不会多出库，但会白跑一遍向量化。
   * 完成后不跳转：用户当前正在看清单，把他弹走会丢掉正在看的位置；
   * 给个成功提示 + 一个"去我的库"的入口就够了。
   */
  const forkIt = async () => {
    if (!data || forking) return;
    setForking(true);
    try {
      const r = await api.forkPublicKb(data.kb_id);
      showToast(
        "success",
        r.files < r.from_files
          ? `已复制 ${r.files} 份资料到「${r.name}」（源库 ${r.from_files} 份里有部分原件缺失）`
          : `已复制 ${r.files} 份资料到「${r.name}」，现在可以往里加自己的资料了`,
      );
    } catch (e) {
      showToast("error", e instanceof Error ? e.message : "复制失败，请稍后重试");
    } finally {
      setForking(false);
    }
  };

  /** 官方课程：封面配色 / 简称 / 纹样跟列表卡片同一本；同学分享的库交给 KbCover 按库名生成 */
  const heroTheme = data?.official ? officialCourseTheme(data.name) : null;

  if (auth.loading) {
    return <AuthLoading />;
  }
  if (!auth.me) {
    return <AuthGate allowSignup={auth.allowSignup} onLogin={auth.login} onRegister={auth.register} />;
  }

  return (
    <div className="lib-root pub-detail">
      <header className="pd-top"><Link href="/library"><CornIcon name="back" className="h-4 w-4"/>公开资料库</Link>
      {data?.mine&&<Link href={"/knowledge?kb="+encodeURIComponent(data.kb_id)}>管理资料库</Link>}</header>
      <main className="lib-main">
        {loading && (
          <>
            <div className="lib-course-hero lib-skel" />
            <div className="lib-files" aria-busy="true">
              {[0, 1, 2, 3, 4].map((i) => (
                <div key={i} className="lib-file lib-skel" />
              ))}
            </div>
          </>
        )}

        {!loading && err && (
          <div className="lib-empty">
            <NavIcon name="store" className="lib-empty-icon" />
            <p className="lib-empty-t">{err}</p>
            <p className="lib-empty-d">可能是这个库还没公开、被收回了，或者链接不对。</p>
            <div className="lib-empty-acts">
              <button type="button" className="lib-ghost" onClick={() => void load()}>
                重试
              </button>
              <Link href="/library" className="lib-share">
                回公开知识库
              </Link>
            </div>
          </div>
        )}

        {!loading && !err && data && (
          <>
            <div className="pd-grid"><section className="pd-info">
              <div className="pd-cover">
                {/* 封面与列表里那张是同一本：官方课用它的主题配色与简称，同学分享的库按库名生成 */}
                {heroTheme ? (
                  <KbCover
                    name={data.name}
                    className="lg lib-hero-cover"
                    palette={heroTheme.palette}
                    label={heroTheme.label}
                    art={heroTheme.art}
                  />
                ) : (
                  <KbCover name={data.name} className="lg lib-hero-cover" />
                )}
                <div className="pd-name">
                  <span className="lib-badge-off">
                    {data.official ? "官方资料" : `由 ${data.owner_name || "同学"} 分享`}
                  </span>
                  <h2>{data.name}</h2>
                  <p>{data.files.length} 份资料 · {data.views||0} 人看过 · {data.access==="download"?"可下载":"仅观看"}</p>
                </div>
              </div>
              {data.desc?.trim()&&<p className="pd-desc">{data.desc}</p>}
              <div className="pd-actions">
                  {!data.mine && (
                    <button
                      type="button"
                      className={"pd-fav" + (data.favorited ? " on" : "")}
                      aria-pressed={!!data.favorited}
                      aria-label={data.favorited ? "取消收藏" : "收藏这个库"}
                      title={data.favorited ? "取消收藏" : "收藏，之后在「我的收藏库」里找得到"}
                      disabled={favBusy}
                      onClick={() => void toggleFav()}
                    >
                      <CornIcon name="star" className="h-4 w-4" />
                      {data.favorited?"已收藏":"收藏"}
                    </button>
                  )}
                  <button
                    type="button"
                    className="pd-ask"
                    disabled={opening || data.chunks === 0}
                    onClick={() => void openInChat()}
                  >
                    {opening ? "打开中…" : "基于资料提问"}
                    {!opening && <CornIcon name="arrow" className="h-3.5 w-3.5" />}
                  </button>
              </div>
              {!data.mine && (
                <>
                  {data.files.length === 0 ? (
                    <p className="pd-copy-note">
                      这个库还没有资料，暂时不能复制。等分享者放入资料后就能复制一份到你名下，之后你加的东西只有你看得见，原库不受影响。
                    </p>
                  ) : (
                    <p className="pd-copy-note">
                      复制一份到你名下（{data.files.length} 份资料一起带过去），之后你往里加的东西只有你看得见，原库不受影响。
                    </p>
                  )}
                  <button
                    type="button"
                    className="pd-copy"
                    disabled={forking || data.files.length === 0}
                    onClick={() => void forkIt()}
                  >
                    {forking ? "复制中…" : "复制到我的资料库"}
                  </button>
                </>
              )}
            </section>
            <PublicFiles key={data.kb_id} files={data.files} open={setViewing} url={n=>api.officialKbFileUrl(data.kb_id,n)}/>
            </div>
            <p className="lib-foot">
              {data.official
                ? "这些资料由站点整理，供校内学习使用。转载或再发布请注明来源与许可（如 OpenStax 的 CC BY-NC-SA 4.0）。"
                : "这些资料由同学自愿分享，仅供校内学习使用。要转载请先征得分享者同意。"}
            </p>

            {/* 留言板放在资料清单之后：这一页的主角是资料，讨论是附在后面的
                —— 放在最上面会让人以为进的是论坛而不是课程资料页。 */}
            <KbBoard kbId={data.kb_id} />
          </>
        )}
      </main>

      {viewing && data && (
        <FileViewer
          // 按文件名重挂：换一份资料时预览状态（正文/错误/加载中）必须归零，
          // 否则会先闪一下上一份的正文
          key={viewing.name}
          kbId={data.kb_id}
          file={viewing}
          narrow={narrow}
          onClose={() => setViewing(null)}
        />
      )}

      <ToastHost toasts={toasts} />
    </div>
  );
}

/** 预览弹层：PDF/图片直接内嵌，其余走后端抽正文。
 *
 *  独立组件是为了让"打开-关闭"只重挂弹层，不牵动整页的列表与滚动位置。
 */
function FileViewer({
  kbId,
  file,
  narrow,
  onClose,
}: {
  kbId: string;
  file: OfficialKbFile;
  narrow: boolean;
  onClose: () => void;
}) {
  const isInline = INLINE_EXT.has(file.ext);
  /**
   * 预览模式：
   *   pdf  —— 浏览器阅读器，看的是"原版"（Word 用导入时导出的 PDF，PDF 原件直接读）
   *   text —— 后端抽出来的正文，能选中复制，但公式只剩〔公式〕占位
   * 有原版 PDF 时默认走 pdf，因为那才是学生要的"和原来一样"。
   */
  const previewFile = file.preview_file || "";
  const [mode, setMode] = useState<"pdf" | "text">(previewFile || isInline ? "pdf" : "text");
  const [text, setText] = useState<string | null>(null);
  const [truncated, setTruncated] = useState(false);
  const [msg, setMsg] = useState("");
  const showPdf = mode === "pdf" && (isInline || !!previewFile);

  /**
   * 焦点管理（2026-12-17）：预览是个 aria-modal dialog，但此前打开后焦点还留在
   * 背后的资料清单上，Tab 能走到背景、关闭也不归还 —— 键盘用户等于被扔在原地。
   * 照搬站内 UsagePanel 的成熟做法：打开时焦点进弹层容器，Tab 锁在弹层内，
   * 关闭时还给触发预览的那个按钮。
   */
  const viewerRef = useRef<HTMLDivElement>(null);
  const [opener] = useState<Element | null>(() =>
    typeof document === "undefined" ? null : document.activeElement
  );

  useEffect(() => {
    // 容器 tabIndex=-1，focus() 后才从弹层内第一个控件开始走 Tab
    viewerRef.current?.focus();
    return () => {
      // 归还焦点；触发按钮可能已被重新渲染，先确认还在 DOM 里
      if (opener instanceof HTMLElement && document.contains(opener)) opener.focus();
    };
  }, [opener]);

  // Esc 关闭：看资料时手一直在键盘上，找不到关闭按钮会很烦；Tab 锁在弹层内
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        onClose();
        return;
      }
      if (e.key !== "Tab" || !viewerRef.current) return;
      const nodes = viewerRef.current.querySelectorAll<HTMLElement>(
        'button, [href], input, textarea, [tabindex]:not([tabindex="-1"])'
      );
      if (nodes.length === 0) return;
      const first = nodes[0];
      const last = nodes[nodes.length - 1];
      const active = document.activeElement;
      if (e.shiftKey && (active === first || active === viewerRef.current)) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && active === last) {
        e.preventDefault();
        first.focus();
      }
    };
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [onClose]);

  /**
   * 预览打开期间锁住背景滚动（2026-12-17）：
   *
   * /library 是独立路由，不套工作台外壳，所以 html/body 是普通文档流、
   * **可滚**（见 styles/base.css 的 :has(.console-scroll) 分叉）。而预览遮罩
   * .lib-veil 只是 position:fixed 覆盖，背后文档照样能滚 —— 用滚轮或手指
   * 读长正文/PDF 时，背后的资料清单跟着跑，关闭后原来的位置就没了。
   *
   * 站内 PrivacyDialog / 帖子详情页都锁 document.body.style.overflow，但这里
   * 真正的滚动容器是 documentElement（独立路由），所以 html 和 body 两处都锁。
   * cleanup 恢复原值 —— 不能写死 ""，否则若外层曾设过 overflow 会被抹掉。
   *
   * iOS 补充：单纯 overflow:hidden 在 Safari 上仍可能透过 fixed 遮罩滚动，
   * 这里不碰 body 的 position/top（那会让页面跳一下、且和 sticky 顶栏打架），
   * 以 overscroll-behavior:contain 兜底；遮罩自身 .lib-veil 已能滚内容。
   */
  useEffect(() => {
    const html = document.documentElement;
    const prevHtmlOverflow = html.style.overflow;
    const prevBodyOverflow = document.body.style.overflow;
    html.style.overflow = "hidden";
    document.body.style.overflow = "hidden";
    return () => {
      html.style.overflow = prevHtmlOverflow;
      document.body.style.overflow = prevBodyOverflow;
    };
  }, []);

  useEffect(() => {
    if (showPdf) return;
    let alive = true;
    api
      .getOfficialKbText(kbId, file.name)
      .then((r) => {
        if (!alive) return;
        setText(r.content);
        setTruncated(r.truncated);
        setMsg("");
      })
      .catch((e: unknown) => {
        if (!alive) return;
        setText(null);
        setMsg(e instanceof Error ? e.message : "这份资料没法在线看");
      });
    return () => {
      alive = false;
    };
  }, [kbId, file.name, showPdf]);

  const src = api.officialKbFileUrl(kbId, previewFile || file.name, true);
  const { base } = splitName(file.name);
  /**
   * 文字版公式缺口（2026-12-17）：后端 rag_core 明确写明 Word 里的公式是
   * MathType/公式编辑器对象（OLE，本质是 WMF 图片），抽文字只能给「〔公式〕」
   * 占位，前端再怎么渲染也变不回公式。与其让学生白切一趟、以为复制丢了东西，
   * 不如切之前就在按钮上说清，切过来后再指一条明路 —— 看公式回原版/下载原件。
   */
  const hasFormulaGap = !showPdf && text !== null && text.includes("〔公式〕");

  return (
    <div className="lib-veil" onClick={onClose} role="presentation">
      <div
        ref={viewerRef}
        className="lib-viewer"
        role="dialog"
        aria-modal="true"
        aria-label={`预览 ${base}`}
        tabIndex={-1}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="lib-viewer-h">
          <b title={file.name}>{base}</b>
          <span className="lib-viewer-acts">
            {previewFile && (
              <button
                type="button"
                className="lib-ghost"
                onClick={() => setMode((m) => (m === "pdf" ? "text" : "pdf"))}
                title={
                  mode === "pdf"
                    ? "看抽出来的纯文字（可复制；图片公式请看原版）"
                    : "回到原版排版（公式、表格都在）"
                }
              >
                {mode === "pdf" ? "文字版" : "原版"}
              </button>
            )}
            <a className="lib-ghost" href={api.officialKbFileUrl(kbId, file.name)}>
              下载
            </a>
            <button type="button" className="lib-sheet-x" onClick={onClose} aria-label="关闭预览">
              <CornIcon name="close" className="h-4 w-4" />
            </button>
          </span>
        </div>

        <div className="lib-viewer-b">
          {/* 窄屏不给 iframe：iOS/微信里它只画第一页、滑不动、也没有全屏入口。
              这里只留一个明确的出口，把 PDF 交给系统阅读器（滚动/缩放/全屏都原生支持）。 */}
          {showPdf && narrow && (file.ext === "pdf" || previewFile) && (
            <div className="lib-viewer-tip">
              <p>手机上看原版 PDF 需要交给系统阅读器，才能上下滚动、双指缩放和全屏。</p>
              <a className="lib-share" href={src} target="_blank" rel="noopener noreferrer">
                全屏打开
              </a>
            </div>
          )}

          {showPdf && !narrow && (file.ext === "pdf" || previewFile) && (
            <iframe className="lib-viewer-frame" src={src} title={base} />
          )}

          {showPdf && file.ext !== "pdf" && !previewFile && (
            // eslint-disable-next-line @next/next/no-img-element -- 认证直链，不走 next/image
            <img className="lib-viewer-img" src={src} alt={base} />
          )}

          {!showPdf && !msg && text === null && <p className="lib-viewer-tip">正在读取…</p>}

          {!showPdf && msg && (
            <div className="lib-viewer-tip">
              <p>{msg}</p>
              <a className="lib-share" href={api.officialKbFileUrl(kbId, file.name)}>
                下载到本地看
              </a>
            </div>
          )}

          {!showPdf && text !== null && (
            <>
              {hasFormulaGap && (
                <p className="lib-viewer-tip lib-viewer-formula-note">
                  这份资料的公式是图片对象，文字版里显示为「〔公式〕」占位、表格排版也可能错位。
                  {previewFile ? "要看公式和表格，请点上方「原版」。" : "要看公式和表格，请下载原件。"}
                </p>
              )}
              <pre className="lib-viewer-text">{text}</pre>
              {truncated && (
                <p className="lib-viewer-tip">
                  内容较长，只显示了前面一部分。完整内容请下载原件。
                </p>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
