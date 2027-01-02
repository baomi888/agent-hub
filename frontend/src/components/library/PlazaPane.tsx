"use client";

/**
 * 公开知识库广场（`/library` + 资料库页「公开资料库」tab 共用这一份）。
 *
 * 2026-11-13 起取代原来的「模板广场」（/templates 现在重定向到这里）。
 * 2026-12-24 起视觉与信息结构对齐「资料库」页：
 *   · 页头退成「图标 + 标题」+ 右侧操作（去金色大横幅与三行说明）；
 *   · 三个下划线标签：官方课程 / 同学分享 / 我分享的（计数来自真实接口）；
 *   · 官方课程：每门课一套主题色 + 专属线描插画（不再 3 种卡片循环）；
 *   · 手机端官方课程是一屏 10 行的白卡封皮列表，第 11、12 门往下滑。
 *
 * ★ 2026-11-23：从 `app/library/page.tsx` 抽出来，多了一个 `embedded` 模式。
 *   资料库页的「公开资料库」tab 嵌在 console 外壳里用 embedded=true；
 *   `/library` 独立路由用 embedded=false（带自己的页头）。
 *   两份业务代码必然漂移，所以只留这一份。
 *
 * 三条边界（后端也在守，前端只是不误导）：
 *   1. 别人的库只能读：可以挂进对话检索、可以点进去看清单和预览；
 *      **能不能直接下载由库主决定**（可复制 / 可下载），改内容永远只有库主能做；
 *   2. 自己的库主动公开才会出现在这里，随时可以收回；
 *   3. 简介是唯一由库主写的展示信息 —— 不写就不编，卡片上直说"还没写简介"。
 */
import type { CSSProperties } from "react";
import NavIcon from "@/components/NavIcon";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import CornIcon from "@/components/CornIcon";
import Practice from "@/components/library/PracticumPane";
import KbCover from "@/components/knowledge/KbCover";
import KbBoard from "@/components/library/KbBoard";
import { officialCourseTheme } from "@/components/library/courseThemes";
import AuthGate from "@/components/AuthGate";
import LibrarySkeleton from "@/components/library/LibrarySkeleton";
import { readLibrarySnapshot, writeLibrarySnapshot } from "@/lib/librarySnapshot";
import { ToastHost } from "@/components/console/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/hooks/useAuth";
import { getAuthSnapshot } from "@/lib/authStore";
import { useToast } from "@/lib/hooks/useToast";
import { fmtNum, fmtWhen } from "@/lib/time";
import type { AccessMode, FavoriteKbInfo, KbInfo, PublicKbInfo } from "@/lib/types";

/** 简介上限，与后端 VisibilityRequest.desc 的 max_length 保持一致 */
const DESC_MAX = 200;

/** 排序：最近分享 / 资料最多 / 最受欢迎（浏览 + 收藏） */
type Sort = "new" | "big" | "hot";

/** 三个平级分类：官方课程 / 同学分享 / 我分享的 */
type Tab = "official" | "shared" | "mine" | "practice";
type PlazaSnapshot = { pub: PublicKbInfo[]; mine: KbInfo[]; favs: FavoriteKbInfo[] };
const NO_PUBLIC: PublicKbInfo[] = [];
const NO_MINE: KbInfo[] = [];
const NO_FAVORITES: FavoriteKbInfo[] = [];

/**
 * 热度分：浏览 + 收藏 × 5。
 *
 * 为什么不是一个纯加法：点开看一眼（浏览）和特意收藏留下来，意图强度差一个量级。
 * 一个 100 人看过、0 人收藏的库，和一个 30 人看过、20 人收藏的库，
 * 后者才是"大家真的在用"；等权相加会把它排在后面。
 * 权重写死在注释里而不是配置项 —— 这是产品判断，不是可调参数。
 */
const heatOf = (k: PublicKbInfo) => (k.views ?? 0) + (k.favs ?? 0) * 5;

/** 右箭头（卡片行尾 / 查看资料） */
function Chevron({ className = "" }: { className?: string }) {
  return (
    <svg
      className={className}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.9"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="m9 5 7 7-7 7" />
    </svg>
  );
}

export default function PlazaPane({ embedded = false }: { embedded?: boolean }) {
  const auth = useAuth();
  const owner = auth.me?.user.id;
  const router = useRouter();
  const { toasts, showToast } = useToast();

  const [pubState, setPub] = useState<PublicKbInfo[]>([]);
  const [mineState, setMine] = useState<KbInfo[]>([]);
  const [favsState, setFavs] = useState<FavoriteKbInfo[]>([]);
  const [dataOwner, setDataOwner] = useState<string | null>(null);
  const cached = readLibrarySnapshot<PlazaSnapshot>("plaza", owner);
  const pub = dataOwner === owner ? pubState : cached?.pub || NO_PUBLIC;
  const mine = dataOwner === owner ? mineState : cached?.mine || NO_MINE;
  const favs = dataOwner === owner ? favsState : cached?.favs || NO_FAVORITES;
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>("official");
  useEffect(() => {
    const sync = () => {
      const category = new URLSearchParams(location.search).get("category");
      setTab(category === "practice" || category === "shared" || category === "mine" ? category : "official");
    };
    sync();
    window.addEventListener("popstate", sync);
    return () => window.removeEventListener("popstate", sync);
  }, []);
  const changeTab = (next: Tab) => {
    const url = new URL(location.href);
    url.searchParams.set("category", next);
    if (next !== "practice") for (const name of ["course", "case", "view"]) url.searchParams.delete(name);
    history.pushState(history.state, "", url);
    setTab(next);
  };
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState<Sort>("new");
  /** 正在为哪个库建会话（卡片按钮转圈用） */
  const [opening, setOpening] = useState<string | null>(null);
  /** 正在等收藏接口返回的库（防连点，也让星标立刻有反馈） */
  const [faving, setFaving] = useState<string | null>(null);
  /**
   * 刚刚收藏成功的是哪个库 —— 只用来放一次「弹一下」的动画。
   * 不能直接拿 `.on` 当动画触发器：首屏渲染时已收藏的卡片会一起弹，
   * 一进页面满屏星星在跳，比没有动画更糟。
   */
  const [popped, setPopped] = useState<string | null>(null);
  /**
   * 同名筛选取的库名。不同用户会传来同名的库（"考研数学"能有五六份），
   * 内容不同不能合并，所以给一个"只看这个名字"的开关，配合热度排序挑最值的那个。
   */
  const [sameName, setSameName] = useState<string | null>(null);

  const [shareOpen, setShareOpen] = useState(false);
  /** 正在看哪个库的留言板；null = 没开 */
  const [boardKb, setBoardKb] = useState<PublicKbInfo | null>(null);
  const loadGeneration = useRef(0);
  const invalidateLoad = useCallback(() => { loadGeneration.current++; }, []);
  const needsPlaza = tab !== "practice" || shareOpen;

  const load = useCallback(async () => {
    if (!owner) return;
    const generation = ++loadGeneration.current;
    const current = () => generation === loadGeneration.current && getAuthSnapshot().me?.user.id === owner;
    const previous = readLibrarySnapshot<PlazaSnapshot>("plaza", owner);
    setDataOwner(owner);
    setPub(previous?.pub || []);
    setMine(previous?.mine || []);
    setFavs(previous?.favs || []);
    setLoading(!previous);
    setErr(null);
    try {
      // 三个接口互不依赖，并行拉：广场列表 + 我的库（"我分享的"分组） + 我的收藏
      const [p, m, f] = await Promise.all([
        api.listPublicKbs(),
        api.listKbs(),
        api.listFavoriteKbs().catch(() => ({ kbs: [] as FavoriteKbInfo[] })),
      ]);
      if (!current()) return;
      setPub(p.kbs.filter((k) => !k.name.endsWith(" · 实训案例")));
      setMine(m.kbs);
      setFavs(f.kbs);
      writeLibrarySnapshot("plaza", owner, { pub: p.kbs.filter(k => !k.name.endsWith(" · 实训案例")), mine: m.kbs, favs: f.kbs });
    } catch (e) {
      if (current() && !previous) setErr(e instanceof Error ? e.message : "加载失败，请稍后重试");
    } finally {
      if (current()) setLoading(false);
    }
  }, [owner]);

  useEffect(() => {
    if (!owner || !needsPlaza) return;
    // 放宏任务里再跑：load 一进去就 setLoading，直接在 effect 体里调会被
    // react-hooks/set-state-in-effect 判成级联渲染（useAuth 里同样的处理）
    const t = window.setTimeout(() => void load(), 0);
    return () => {
      window.clearTimeout(t);
      invalidateLoad();
    };
  }, [owner, load, needsPlaza, invalidateLoad]);

  useEffect(() => {
    if (owner && dataOwner === owner && !loading && !err) {
      writeLibrarySnapshot("plaza", owner, { pub: pubState, mine: mineState, favs: favsState });
    }
  }, [owner, dataOwner, loading, err, pubState, mineState, favsState]);

  const minePublic = useMemo(() => mine.filter((k) => k.public), [mine]);

  /** 命中搜索词：库名 / 简介 / 作者 —— 用在同学分享里 */
  const hit = useCallback(
    (k: PublicKbInfo) => {
      const q = query.trim().toLowerCase();
      if (!q) return true;
      return (
        k.name.toLowerCase().includes(q) ||
        (k.desc || "").toLowerCase().includes(q) ||
        (k.owner_name || "").toLowerCase().includes(q)
      );
    },
    [query],
  );

  /** 官方课程库：站点自建、带 official 标记，单独一栏 */
  const official = useMemo(() => pub.filter((k) => k.official), [pub]);
  /** 同学分享的库：能看清单、能预览；能不能下载看库主的设置 */
  const shared = useMemo(() => pub.filter((k) => !k.official), [pub]);

  const filtered = useMemo(() => {
    // 同名筛选：只看这一个名字下的多个库，横向比较哪份更值
    const list = shared.filter((k) => hit(k) && (!sameName || k.name.trim() === sameName));
    // 排序都带第二关键字：刚分享的几个库如果段数一样，顺序不该每次刷新都变
    return [...list].sort((a, b) =>
      sort === "new"
        ? b.at - a.at || b.chunks - a.chunks
        : sort === "hot"
          ? // 浏览 + 收藏加权：收藏是"特意留下"，比路过式浏览重得多
            heatOf(b) - heatOf(a) || b.at - a.at
          : b.chunks - a.chunks || b.at - a.at,
    );
  }, [shared, hit, sort, sameName]);

  /**
   * 实际展示的栏：没有官方课程（极端数据）时别停在空白的官方栏。
   * 只在加载完成后兜底，避免首屏闪一下。
   */
  const shownTab: Tab = tab === "official" && !loading && !err && official.length === 0 ? "shared" : tab;

  /**
   * 收藏 / 取消收藏。
   *
   * 先改本地状态再发请求：星标点下去要立刻亮，等一个来回会让人以为没点上、
   * 再点一次又变成取消。失败时回到原状并 toast。
   */
  const toggleFav = async (k: PublicKbInfo) => {
    if (faving) return;
    const on = !k.favorited;
    setFaving(k.kb_id);
    setPub((list) =>
      list.map((x) =>
        x.kb_id === k.kb_id
          ? { ...x, favorited: on, favs: Math.max(0, (x.favs ?? 0) + (on ? 1 : -1)) }
          : x,
      ),
    );
    try {
      const r = on ? await api.addFavorite(k.kb_id) : await api.removeFavorite(k.kb_id);
      // 以后端的计数为准（别人的收藏会同时变，本地加减只是过渡态）
      setPub((list) =>
        list.map((x) => (x.kb_id === k.kb_id ? { ...x, favorited: r.favorited, favs: r.favs } : x)),
      );
      const f = await api.listFavoriteKbs();
      setFavs(f.kbs);
      // 只在"收藏"时弹一下。取消收藏是"归零"，再弹就像在庆祝取消了
      if (r.favorited) {
        setPopped(k.kb_id);
        window.setTimeout(() => setPopped((cur) => (cur === k.kb_id ? null : cur)), 420);
      }
      showToast("success", on ? `已收藏「${k.name}」，在资料库的「我的收藏库」里能找到` : `已取消收藏「${k.name}」`);
    } catch (e) {
      setPub((list) =>
        list.map((x) => (x.kb_id === k.kb_id ? { ...x, favorited: !on, favs: k.favs } : x)),
      );
      showToast("error", e instanceof Error ? e.message : "收藏失败，请稍后重试");
    } finally {
      setFaving(null);
    }
  };

  /** 从广场挂一个库：建好会话时就把 kb_id 绑上，进去直接能问 */
  const openInChat = async (k: { kb_id: string; name: string }) => {
    if (opening) return;
    setOpening(k.kb_id);
    try {
      router.push(`/?draftKb=${encodeURIComponent(k.kb_id)}&kbname=${encodeURIComponent(k.name)}`);
    } catch (e) {
      showToast("error", e instanceof Error ? e.message : "打开对话失败，请稍后重试");
      setOpening(null);
    }
  };

  /** 从「我的收藏库」里取消收藏。列表本身就少一条，所以这里直接把它抹掉 */
  const unfav = async (k: FavoriteKbInfo) => {
    try {
      await api.removeFavorite(k.kb_id);
      setFavs((list) => list.filter((x) => x.kb_id !== k.kb_id));
      setPub((list) => list.map((x) => (x.kb_id === k.kb_id ? { ...x, favorited: false } : x)));
      showToast("info", `已取消收藏「${k.name}」`);
    } catch (e) {
      showToast("error", e instanceof Error ? e.message : "取消失败，请稍后重试");
    }
  };

  // 登录门只在独立路由里自己出：嵌进资料库页时，外壳（ConsoleLayout）已经拦过了，
  // 再判一次会让 tab 里出现一张登录卡。
  if (!embedded) {
    if (!auth.loading && !auth.me) {
      return <AuthGate allowSignup={auth.allowSignup} onLogin={auth.login} onRegister={auth.register} />;
    }
  }

  const starBtn = (k: PublicKbInfo) => (
    <button
      type="button"
      className={
        "lib-fav-btn" +
        (k.favorited ? " on" : "") +
        (popped === k.kb_id ? " pop" : "")
      }
      aria-pressed={!!k.favorited}
      aria-label={`${k.favorited ? "取消收藏" : "收藏"}：${k.name}`}
      title={k.favorited ? "取消收藏" : "收藏，之后在「我的收藏库」里找得到"}
      disabled={faving === k.kb_id}
      onClick={() => void toggleFav(k)}
    >
      <CornIcon name="star" className="h-4 w-4" />
      {/* 收藏数：GitHub 那种「星 + 数字」。0 不显示数字 ——
          没人收过的时候，一个空心星自己就说完了 */}
      {(k.favs ?? 0) > 0 && <span className="lib-fav-n">{fmtNum(k.favs ?? 0)}</span>}
    </button>
  );

  return (
    <div className={embedded ? "lib-root lib-root--embedded" : "lib-root"}>
      {!embedded && (
        <header className="lib-top">
          <div className="lib-top-in">
            <div className="lib-brand">
              <NavIcon name="store" className="lib-brand-ico" size={26} />
              <h1>公开知识库</h1>
            </div>
            <div className="lib-top-acts">
              <button
                type="button"
                className="lib-top-share"
                onClick={() => setShareOpen(true)}
              >
                <CornIcon name="upload" className="h-4 w-4" />
                分享我的资料库
              </button>
              <button
                type="button"
                className="lib-top-round"
                aria-label="分享我的资料库"
                title="分享我的资料库"
                onClick={() => setShareOpen(true)}
              >
                <CornIcon name="upload" className="h-4 w-4" />
              </button>
              {/* 按钮文案跟导航对齐：左侧导航里这一项叫「对话」 */}
              <Link href="/" className="lib-back" aria-label="返回对话" title="返回对话">
                <CornIcon name="back" className="h-4 w-4" />
                <span>对话</span>
              </Link>
            </div>
          </div>
        </header>
      )}

      {/* 独立路由用 <main>；嵌进资料库页时外层已经是 <main>，再套一层是非法的 */}
      <div className="lib-main">
        <div className="lib-bar">
          <div className="lib-tabs lib-plaza-tabs" role="tablist" aria-label="公开知识库分类">
            <button
              type="button"
              role="tab"
              aria-selected={shownTab === "official"}
              className={"lib-category-tab" + (shownTab === "official" ? " is-on" : "")}
              onClick={() => changeTab("official")}
            >
              官方课程<span className="lib-tab-n">{official.length}</span>
            </button>
<button type="button" role="tab" aria-selected={shownTab === "practice"} className={"lib-category-tab" + (shownTab === "practice" ? " is-on" : "")} onClick={() => changeTab("practice")}>实训案例</button>
            <button
              type="button"
              role="tab"
              aria-selected={shownTab === "shared"}
              className={"lib-category-tab" + (shownTab === "shared" ? " is-on" : "")}
              onClick={() => changeTab("shared")}
            >
              同学分享<span className="lib-tab-n">{shared.length}</span>
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={shownTab === "mine"}
              className={"lib-category-tab" + (shownTab === "mine" ? " is-on" : "")}
              onClick={() => changeTab("mine")}
            >
              我分享的<span className="lib-tab-n">{minePublic.length}</span>
            </button>
          </div>
        </div>

        {shownTab === "practice" && <Practice embedded />}
        {shownTab !== "practice" && loading && <LibrarySkeleton variant={shownTab === "official" ? "official" : "shared"} />}

        {shownTab !== "practice" && !loading && err && (
          <div className="lib-empty">
            <p className="lib-empty-t">{err}</p>
            <button type="button" className="lib-share" onClick={() => void load()}>
              <CornIcon name="refresh" className="h-4 w-4" />
              重试
            </button>
          </div>
        )}

        {shownTab !== "practice" && !loading && !err && (
          <>
{/* ============ 官方课程 ============ */}
            {/* 类名保持 lib-sec lib-official 精确写法：命名一致性测试以这里的
                「官方知识库」眉题作为真名，和后端 source / 详情页副标题对齐。 */}
            {shownTab === "official" && (
            <section className="lib-sec lib-official">
              <h2 className="lib-sr"><span className="eyebrow">官方知识库</span></h2>
              {official.length === 0 ? (
                <div className="lib-empty">
                  <p className="lib-empty-t">还没有官方课程</p>
                  <p className="lib-empty-d">官方课程资料导入后会出现在这里。</p>
                </div>
              ) : (
                <ul className="lib-courses">
                  {official.map((k) => {
                    const theme = officialCourseTheme(k.name);
                    const themeVars = {
                      "--c-bg": theme.palette.bg,
                      "--c-acc": theme.palette.accent,
                    } as CSSProperties;
                    return (
                      <li key={k.kb_id} className="lib-course-wrap">
                        <div className="lib-course-card" style={themeVars}>
                          {/* 浅色书皮：桌面在卡片右侧，手机在行首，详情页头放大版 —— 同一本 */}
                          <KbCover
                            name={k.name}
                            className="lg lib-ccov"
                            palette={theme.palette}
                            label={theme.label}
                            art={theme.art}
                          />
                          <div className="lib-cc-body">
                            <div className="lib-cc-top">
                              <b className="lib-course-name" title={k.name}>{k.name}</b>
                              <span className="lib-course-tags">
                                {starBtn(k)}
                                <span className="lib-badge-off">官方</span>
                              </span>
                            </div>
                            <span className="lib-cc-meta">
                              {fmtNum(k.files)} 份资料 · {fmtNum(k.views ?? 0)} 人看过
                            </span>
                            <span className="lib-cc-foot">{k.at ? `${fmtWhen(k.at)} 更新` : "官方整理"}</span>
                          </div>
                          <Chevron className="lib-cc-chev" />
                          {/* 整卡可点，但**不能**把卡片内容包进 <a>：<a> 里放 <button>
                              是非法嵌套，手机上点收藏会连带跳详情页。改成一张透明的
                              覆盖层链接盖在卡片上，星标再用 z-index 抬到它上面。 */}
                          <Link
                            href={`/library/${encodeURIComponent(k.kb_id)}`}
                            className="lib-course-hit"
                            aria-label={`打开「${k.name}」的资料清单`}
                          />
                        </div>
                      </li>
                    );
                  })}
                </ul>
              )}
            </section>
            )}

            {/* ============ 同学分享 ============ */}
            {shownTab === "shared" && (
            <section className="lib-pane" aria-label="同学分享">
              <div className="lib-tools">
                <label className="lib-search">
                  <CornIcon name="search" className="h-4 w-4" />
                  <input
                    value={query}
                    onChange={(e) => setQuery(e.target.value)}
                    placeholder="搜库名、简介或作者"
                    aria-label="搜索公开知识库"
                  />
                  {query && (
                    <button type="button" onClick={() => setQuery("")} aria-label="清空搜索">
                      <CornIcon name="close" className="h-3.5 w-3.5" />
                    </button>
                  )}
                </label>
                <div className="lib-sort" role="group" aria-label="排序方式">
                  <button type="button" aria-pressed={sort === "new"} onClick={() => setSort("new")}>
                    最近分享
                  </button>
                  <button type="button" aria-pressed={sort === "big"} onClick={() => setSort("big")}>
                    资料最多
                  </button>
                  <button type="button" aria-pressed={sort === "hot"} onClick={() => setSort("hot")}>
                    最受欢迎
                  </button>
                </div>
                <span className="lib-count lib-tools-count">{filtered.length} 个库</span>
              </div>

              {/* 同名筛选生效时的清空条：不加这条，用户会以为"库怎么只剩两个了" */}
              {sameName && (
                <div className="lib-filter-bar">
                  <span>
                    只看叫「{sameName}」的库（{(pub.find((k) => k.name.trim() === sameName)?.same_name ?? 1)} 个），
                    按浏览和收藏排在前面
                  </span>
                  <button type="button" className="lib-ghost" onClick={() => setSameName(null)}>
                    看全部
                  </button>
                </div>
              )}

              {filtered.length === 0 ? (
                <div className="lib-empty">
                  <CornIcon name="store" className="lib-empty-icon" />
                  {query || sameName ? (
                    <>
                      <p className="lib-empty-t">
                        {query ? `没搜到「${query}」相关的库` : `「${sameName}」暂时没有其他库`}
                      </p>
                      <p className="lib-empty-d">换个词试试，或者清空筛选看看全部。</p>
                      <button
                        type="button"
                        className="lib-ghost"
                        onClick={() => {
                          setQuery("");
                          setSameName(null);
                        }}
                      >
                        清空筛选
                      </button>
                    </>
                  ) : (
                    <>
                      <p className="lib-empty-t">还没有人分享资料库</p>
                      <p className="lib-empty-d">
                        你可以做第一个：把整理好的资料公开出来，别人能查、改不了。
                      </p>
                      <button type="button" className="lib-share" onClick={() => setShareOpen(true)}>
                        <CornIcon name="upload" className="h-4 w-4" />
                        分享我的资料库
                      </button>
                    </>
                  )}
                </div>
              ) : (
                <ul className="lib-shares">
                  {filtered.map((k) => (
                    <li key={k.kb_id} className="lib-share-card">
                      <div className="lib-sc-head">
                        <KbCover name={k.name} className="sm" />
                        <div className="lib-sc-id">
                          <b title={k.name}>{k.name}</b>
                          <span>
                            {k.owner_name || "某位同学"} 分享{k.at ? ` · ${fmtWhen(k.at)}` : ""}
                          </span>
                        </div>
                      </div>
                      {/* 同名库：不同同学传来同名的库，内容不同不能替用户合并，
                          但要说清"这个名字下还有 N 个"，并给一个横向比较的入口。 */}
                      {(k.same_name ?? 1) > 1 && (
                        <button
                          type="button"
                          className="lib-same"
                          onClick={() => {
                            setSameName(k.name.trim());
                            // 挑同名库时默认按热度排：浏览和收藏多的排前面，用户要的就是这个
                            setSort("hot");
                          }}
                        >
                          <CornIcon name="notes" className="h-3 w-3" />
                          同名共 {k.same_name} 个，按热度比一比
                        </button>
                      )}
                      <p className={"lib-sc-desc" + (k.desc?.trim() ? "" : " is-none")}>
                        {k.desc?.trim() || "这个库还没写简介"}
                      </p>
                      <div className="lib-sc-foot">
                        <span className={"lib-pill " + (k.access === "preview" ? "view" : "dl")}>
                          {k.access === "preview" ? "可复制" : "可下载"}
                        </span>
                        {starBtn(k)}
                        <span className="lib-sc-go">
                          查看资料
                          <CornIcon name="arrow" className="h-3.5 w-3.5" />
                        </span>
                      </div>
                      <div className="lib-sc-acts">
                        {/* 留言入口：数字 > 0 才显示条数，0 条时只说「留言」 */}
                        <button
                          type="button"
                          className="lib-ghost lib-board-open"
                          onClick={() => setBoardKb(k)}
                        >
                          留言{k.posts ? ` ${k.posts}` : ""}
                        </button>
                        <button
                          type="button"
                          className="lib-open"
                          disabled={opening !== null}
                          onClick={() => minePublic.some(x=>x.kb_id===k.kb_id) ? location.assign("/knowledge?kb="+encodeURIComponent(k.kb_id)) : void openInChat(k)}
                        >
                          {minePublic.some(x=>x.kb_id===k.kb_id) ? "我的分享 · 管理" : opening === k.kb_id ? "打开中…" : "挂到我的对话"}
                          {opening !== k.kb_id && <CornIcon name="arrow" className="h-3.5 w-3.5" />}
                        </button>
                      </div>
                      {/* 同官方卡：覆盖层链接当整卡点击膜，按钮靠 z-index 浮在上面 */}
                      <Link
                        href={`/library/${encodeURIComponent(k.kb_id)}`}
                        className="lib-share-hit"
                        aria-label={`查看「${k.name}」的资料清单`}
                      />
                    </li>
                  ))}
                </ul>
              )}
            </section>
            )}

            {/* ============ 我分享的（含我的收藏库） ============ */}
            {shownTab === "mine" && (
            <section className="lib-pane" aria-label="我分享的">
              {minePublic.length > 0 && (
                <ul className="lib-mine-list">
                  {minePublic.map((k) => (
                    <li key={k.kb_id} className="lib-mrow">
                      <KbCover name={k.name} className="sm" />
                      <div className="lib-mrow-id">
                        <b title={k.name}>{k.name}</b>
                        <span>
                          {fmtNum(k.files.length)} 份资料 · {fmtNum(k.chunks)} 段
                        </span>
                      </div>
                      <span className="lib-pill pub">公开中</span>
                      <Link href="/knowledge" className="lib-ghost lib-mrow-manage">
                        管理
                      </Link>
                      <Chevron className="lib-mrow-chev" />
                    </li>
                  ))}
                </ul>
              )}

              {minePublic.length === 0 && favs.length === 0 && (
                <div className="lib-empty">
                  <CornIcon name="store" className="lib-empty-icon" />
                  <p className="lib-empty-t">你还没有公开分享资料库</p>
                  <p className="lib-empty-d">把整理好的资料公开出来，别人能查、改不了。</p>
                  <button type="button" className="lib-share" onClick={() => setShareOpen(true)}>
                    <CornIcon name="upload" className="h-4 w-4" />
                    分享我的资料库
                  </button>
                </div>
              )}

              {/* 我的收藏库：用户自己挑的那几个。
                  用户原话是"收藏后可以在主界面的资料库看到一个新的地方就是我的收藏库"，
                  广场这里也放一份 —— 他刚在下面点了星标，就该在这里立刻看到结果。 */}
              {favs.length > 0 && (
                <section className="lib-sec lib-fav-sec">
                  <div className="lib-sec-head">
                    <span className="eyebrow">我的收藏库</span>
                    <span className="rule" />
                    <span className="lib-count">{favs.length} 个</span>
                  </div>
                  <p className="lib-sec-lead">
                    可在工作台选择收藏的资料库提问。
                    每条都标了来源和上传日期 —— 官方的、同学分享的，一眼分得清。
                  </p>
                  <ul className="lib-favs">
                    {favs.map((k) => (
                      <li key={k.kb_id} className="lib-fav-row">
                        <KbCover name={k.name} className="sm" />
                        <div className="lib-fav-main">
                          <b title={k.name}>{k.name}</b>
                          <span className="lib-fav-src">
                            {/* 后端拼好来源串（官方 →「官方课程库」/ 个人 →「某某 的库」），
                                这里只加「来源」二字，不加工 —— 两个名字在前后端各写一份
                                就一定会分叉（第 19 批就是靠这条注释发现后端还是旧词的） */}
                            <span className={"lib-src-tag" + (k.official ? " off" : "")}>
                              来源{k.source}
                            </span>
                            {k.at > 0 && <span>{fmtWhen(k.at)}上传</span>}
                            <span>{fmtNum(k.views)} 人看过</span>
                            <span>{fmtNum(k.files)} 份资料</span>
                            {k.access === "preview" && <span className="lib-access">可复制</span>}
                          </span>
                        </div>
                        <span className="lib-card-acts">
                          <Link
                            href={`/library/${encodeURIComponent(k.kb_id)}`}
                            className="lib-ghost lib-view-link"
                          >
                            查看资料
                          </Link>
                          <button
                            type="button"
                            className="lib-open"
                            disabled={opening !== null}
                            onClick={() => void openInChat(k)}
                          >
                            {opening === k.kb_id ? "打开中…" : "挂到我的对话"}
                          </button>
                          <button
                            type="button"
                            className="lib-fav-btn on"
                            aria-pressed
                            aria-label={`取消收藏：${k.name}`}
                            title="取消收藏"
                            onClick={() => void unfav(k)}
                          >
                            <CornIcon name="star" className="h-4 w-4" />
                            {(k.favs ?? 0) > 0 && (
                              <span className="lib-fav-n">{fmtNum(k.favs ?? 0)}</span>
                            )}
                          </button>
                        </span>
                      </li>
                    ))}
                  </ul>
                </section>
              )}
            </section>
            )}
          </>
        )}
      </div>

      {shareOpen && (
        <ShareSheet
          kbs={mine}
          onClose={() => setShareOpen(false)}
          onDone={async (name) => {
            setShareOpen(false);
            await load();
            showToast("success", `「${name}」已出现在广场上`);
          }}
        />
      )}

      {boardKb && (
        <div className="lib-veil" onClick={() => setBoardKb(null)} role="presentation">
          <div
            className="lib-sheet lib-board-sheet"
            role="dialog"
            aria-modal="true"
            aria-label={`${boardKb.name} 的留言板`}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="lib-sheet-h">
              <h2 title={boardKb.name}>{boardKb.name}</h2>
              <button
                type="button"
                className="lib-sheet-x"
                onClick={() => setBoardKb(null)}
                aria-label="关闭留言板"
              >
                <CornIcon name="close" className="h-4 w-4" />
              </button>
            </div>
            {/* 同学分享的库没有详情页（文件清单不给看），留言就挂在这个弹层里。
                官方库的留言板在 /library/{kbId} 页脚，用的是同一个组件。 */}
            <KbBoard
              kbId={boardKb.kb_id}
              compact
              onCount={(n) =>
                setPub((list) =>
                  list.map((x) => (x.kb_id === boardKb.kb_id ? { ...x, posts: n } : x))
                )
              }
            />
          </div>
        </div>
      )}

      <ToastHost toasts={toasts} />
    </div>
  );
}

/** 分享弹层：选一个库 → 写一句简介 → 公开。
 *
 *  为什么做成弹层而不是跳去 /knowledge：分享是"在广场上顺手做的一件事"，
 *  跳走再回来会丢掉用户刚才在看的列表和搜索词。 */
function ShareSheet({
  kbs,
  onClose,
  onDone,
}: {
  kbs: KbInfo[];
  onClose: () => void;
  onDone: (name: string) => Promise<void> | void;
}) {
  const usable = useMemo(() => kbs.filter((k) => k.chunks > 0), [kbs]);
  const [picked, setPicked] = useState<string | null>(usable[0]?.kb_id ?? null);
  const [desc, setDesc] = useState(usable[0]?.public_desc ?? "");
  /** 访问权限。默认"可复制"：新增能力要用户自己点开，不该替他放开下载 */
  const [access, setAccess] = useState<AccessMode>("preview");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const firstRef = useRef<HTMLButtonElement | null>(null);

  // 打开就把焦点放进来：键盘用户不该还停在背后那张卡片上
  useEffect(() => {
    firstRef.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  const pick = (k: KbInfo) => {
    setPicked(k.kb_id);
    // 之前公开过、写过简介的，接着用；没写过的从空白开始
    setDesc(k.public_desc ?? "");
    setErr(null);
  };

  const submit = async () => {
    const k = usable.find((x) => x.kb_id === picked);
    if (!k || busy) return;
    setBusy(true);
    setErr(null);
    try {
      await api.setKbPublic(k.kb_id, true, desc.trim(), access);
      await onDone(k.name);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "分享失败，请稍后重试");
      setBusy(false);
    }
  };

  return (
    <div className="lib-veil" onClick={onClose} role="presentation">
      <div
        className="lib-sheet"
        role="dialog"
        aria-modal="true"
        aria-labelledby="lib-share-title"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="lib-sheet-h">
          <h2 id="lib-share-title">分享我的资料库</h2>
          <button type="button" className="lib-sheet-x" onClick={onClose} aria-label="关闭">
            <CornIcon name="close" className="h-4 w-4" />
          </button>
        </div>

        {usable.length === 0 ? (
          <div className="lib-sheet-empty">
            <p className="lib-empty-t">
              {kbs.length === 0 ? "你还没有资料库" : "你的资料库里还没有资料"}
            </p>
            <p className="lib-empty-d">
              {kbs.length === 0
                ? "创建资料库并上传资料后即可分享。"
                : "上传资料后即可分享。"}
            </p>
            <Link href="/knowledge" className="lib-share">
              <NavIcon name="book" size={18} />
              去资料库
            </Link>
          </div>
        ) : (
          <>
            <div className="lib-sheet-label">选择资料库</div>
            <ul className="lib-pick">
              {usable.map((k, i) => (
                <li key={k.kb_id}>
                  <button
                    type="button"
                    ref={i === 0 ? firstRef : undefined}
                    className={"lib-pick-item" + (picked === k.kb_id ? " on" : "")}
                    aria-pressed={picked === k.kb_id}
                    onClick={() => pick(k)}
                  >
                    <KbCover name={k.name} className="sm" />
                    <span className="lib-pick-main">
                      <b>{k.name}</b>
                      <span>
                        {fmtNum(k.files.length)} 份资料 · {fmtNum(k.chunks)} 段
                        {k.public ? " · 已公开" : ""}
                      </span>
                    </span>
                    {picked === k.kb_id && <CornIcon name="check" className="h-4 w-4" />}
                  </button>
                </li>
              ))}
            </ul>

            <label className="lib-sheet-label" htmlFor="lib-desc">
              一句话简介
              <span className="lib-sheet-count">
                {desc.length}/{DESC_MAX}
              </span>
            </label>
            <textarea
              id="lib-desc"
              className="lib-desc"
              value={desc}
              maxLength={DESC_MAX}
              rows={3}
              placeholder="例：考研数学一，近十年真题按章节整理，含错题标注"
              onChange={(e) => setDesc(e.target.value)}
            />

            <div className="lib-sheet-label">访问权限</div>
            <p>同学可复制公开文件的原件，隐藏文件不会复制。已复制的副本会保留。</p>
            <div className="lib-access-pick" role="radiogroup" aria-label="访问方式">
              <button
                type="button"
                role="radio"
                aria-checked={access === "preview"}
                className={"lib-access-opt" + (access === "preview" ? " on" : "")}
                onClick={() => setAccess("preview")}
              >
                <b>可复制</b>
                <span>在线预览和复制</span>
              </button>
              <button
                type="button"
                role="radio"
                aria-checked={access === "download"}
                className={"lib-access-opt" + (access === "download" ? " on" : "")}
                onClick={() => setAccess("download")}
              >
                <b>可以下载</b>
                <span>另可直接下载原件</span>
              </button>
            </div>

            {err && <p className="lib-sheet-err">{err}</p>}

            <div className="lib-sheet-f">
              <button type="button" className="lib-ghost" onClick={onClose} disabled={busy}>
                先不分享
              </button>
              <button
                type="button"
                className="lib-share"
                disabled={busy || !picked}
                onClick={() => void submit()}
              >
                {busy ? "分享中…" : "确认分享"}
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
