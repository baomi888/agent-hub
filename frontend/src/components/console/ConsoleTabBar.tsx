"use client";

/**
 * 手机底部 tab（≤900 才出现，CSS 控制）。
 *
 * 挂载点有四处，全部共用这一份：
 *   · `(console)/layout.tsx` → ConsoleLayout（8 个控制台页面）
 *   · 首页 `/`（2026-11-16 恢复，用 variant="dock" 与输入区连成一块）
 *   · 论坛 `/forum`（2026-11-16 补上：它是一级 tab，原来却没有底栏）
 * 内容与排序全部来自 `lib/nav`：被 `mobileTab` 标记的进 tab，其余进「更多」面板。
 * 桌面侧栏用的是同一份清单，三处不会各自漂移。
 *
 * ★ 首页曾经撤掉过（2026-11-13「影响整体性」），2026-11-16 恢复。
 *   当时的形状是「满屏卡片 + 底部一条独立的 50px 导航」，两条边线挨着，
 *   卡片看着被切了两截。现在的做法是让导航**并进输入区**：
 *   高度由 main 让出、导航去掉自己的上边框与投影（variant="dock"），
 *   由输入区那条线当唯一分隔。撤与恢复的理由都写在 page.tsx 里。
 *   ★ 撤掉时连带要改 fx.css 里 `main.workbench-main` 的窄屏高度 ——
 *     不扣 --tabbar-h 会空出 50px 白边（tests/test_console_nav.py 钉住这一对）。
 *
 * 内容与排序全部来自 `lib/nav`：被 `mobileTab` 标记的进 tab，其余进「更多」面板。
 * 桌面侧栏用的是同一份清单，三处不会各自漂移。
 *
 * ★ 2026-11-14 iOS 内测改造：**不再是"前 4 项切片"**。
 *   旧写法 `items.slice(0, TAB_PRIMARY_COUNT)` 跟着桌面顺序走，导致「学习路径」
 *   （桌面排第 9）在手机上没有任何一级入口 —— 而它的定位是和「对话」平行的。
 *   现在改由 `mobileTab` 显式指定格位、`desktopOnly` 标记「桌面有、手机没有」，
 *   详见 lib/nav.ts 顶部注释。
 */
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import NavIcon from "../NavIcon";
import { haptic } from "@/lib/haptics";
import { isCurrentNav, mobileMoreNav, mobileTabNav } from "@/lib/nav";

type Props = {
  isAdmin?: boolean;
  /** 面板开合变化时通知外层（外壳用它锁住底层滚动） */
  onOpenChange?: (open: boolean) => void;
  /**
   * 外观变体。
   * `dock`：和页面底部的输入区连成一块 —— 去掉自己的上边框与投影，
   *   让输入区那条线当唯一的分隔。专给首页用：首页的输入区紧贴在导航上方，
   *   两条边线挨在一起会把「一张纸」看成「内容 + 工具栏」两截（2026-11-16）。
   * 不传 = 控制台那 8 个页面的独立条（自带边框与投影，压在纸面上）。
   */
  variant?: "dock";
};

export default function ConsoleTabBar({ isAdmin, onOpenChange, variant }: Props) {
  const pathname = usePathname();
  const here = pathname.replace(/\/+$/, "") || "/";
  const sheetRef = useRef<HTMLDivElement | null>(null);
  const [moreOpen, setMoreOpen] = useState(false);

  /* 折叠形态（2026-11-30）。默认折叠：底栏 + 安全区在手机上要吃掉 84px，
     用户的原话是「内容显示太少了」。收起来之后只留一个 44pt 圆钮。
     ★ 真源是 <html data-tabbar>，由 layout.tsx 的内联脚本在首帧前写好 ——
       放在 useState 里会先渲染再跳变，手机上看得见闪一下。这里的 state 只
       用于「弹层里那颗按钮该写固定还是收起」，跟着交互同步。 */
  const [collapsed, setCollapsed] = useState(true);
  /* 临时展开：折叠状态下点/上滑引导条，底栏先露出来；"固定"才写进偏好。
     放 state + <html data-tabbar-live>：布局要立刻跟着变，不能等 React。 */
  const [live, setLive] = useState(false);

  const primaryNav = mobileTabNav(isAdmin);
  const moreNav = mobileMoreNav(isAdmin);
  const moreActive = moreNav.some((it) => isCurrentNav(it.href, here));
  const current = [...primaryNav, ...moreNav].find((it) => isCurrentNav(it.href, here));
  /* 折叠只对首页那条（dock）成立；别的页维持原样 —— 用户 2026-11-30 明确要求。 */
  const dockCollapsed = variant === "dock" && collapsed && !live;

  const expand = () => {
    document.documentElement.setAttribute("data-tabbar-live", "1");
    setLive(true);
    haptic("select");
  };
  const collapse = () => {
    document.documentElement.removeAttribute("data-tabbar-live");
    setLive(false);
    haptic("select");
  };

  /* 引导条上的上滑手势：按下记起点，抬起时位移超过 18px 就展开。
     用 pointer 事件而不是 touch：桌面端鼠标拖也能用，且不额外引依赖。 */
  const dragStart = useRef<number | null>(null);

  // 换页就把面板收起来：从面板里点「设置」跳过去后，面板还盖在新页面上，
  // 用户会以为没跳成功。
  useEffect(() => {
    // 换页收起面板：已是 false 时 React 对同值 setState 直接 bail out，
    // 不会级联渲染；这是一次性防御动作，不是派生状态。
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setMoreOpen(false);
  }, [pathname]);

  useEffect(() => {
    onOpenChange?.(moreOpen);
  }, [moreOpen, onOpenChange]);

  // 面板打开时：焦点移进面板、Esc 关闭。焦点必须进来 ——
  // 否则键盘用户点开「更多」以后还停在原来那个 tab 上，
  // Tab 键会走进被遮罩盖住的页面里。
  useEffect(() => {
    if (!moreOpen) return;
    sheetRef.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setMoreOpen(false);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [moreOpen]);

  /* ---------- 接管系统返回键（评审 A3 / P2，2026-11-16）----------
   *
   * 症状：壳（mobile/App.tsx）的 hardwareBackPress 只会 `webRef.goBack()`，
   * 网页侧根本不知道面板开着 —— 安卓上按返回，整页退后一屏，面板还留在屏幕上。
   *
   * 做法：面板打开时往历史里压一条空条目，`popstate` 里关面板。
   * 这样「返回」先命中我们这条：页面不动、面板关掉；再按一次才真的离开。
   *
   * 两条关闭路径必须分开处理，否则一定会踩到其中一个：
   *   · 按返回关 → 浏览器已经退掉那条，**不能**再退一次（不然连上一步都没了）
   *   · 点关闭 / 点遮罩 / Esc 关 → 那条还留在历史里，得自己 `back()` 退掉，
   *     否则用户下次真按返回会「按了没反应」
   *
   * 「点面板里的链接跳走」是第三个坑：换页时面板由上面的 effect 自动关闭，
   * 此时 URL 已经变了 —— 绝不能在这里 `back()`，那会把刚跳过去的那一页退回来
   * （表现为"点设置又弹回首页"）。判据就是「URL 变没变」。
   * 代价是留下一层无名历史：从设置页按返回会先回到原页，而设置页返回原页本来
   * 就是用户想要的，所以这层残留不改变可感知的行为。
   */
  const sheetHistory = useRef<{ href: string; pushed: boolean }>({ href: "", pushed: false });
  useEffect(() => {
    if (!moreOpen) return;
    const at = window.location.href;
    // 带上面 Next 自己的状态字段：只加一个标记，别把它的 __NA 之类冲掉，
    // 冲掉了 Next 会认为"这不是我的历史条目"，回退时不知道该恢复哪棵树
    window.history.pushState({ ...window.history.state, __moreSheet: 1 }, "");
    sheetHistory.current = { href: at, pushed: true };

    const onPop = () => {
      sheetHistory.current = { href: "", pushed: false };
      setMoreOpen(false);
    };
    window.addEventListener("popstate", onPop);

    return () => {
      window.removeEventListener("popstate", onPop);
      const st = sheetHistory.current;
      sheetHistory.current = { href: "", pushed: false };
      if (!st.pushed) return;
      // 换页导致的关闭：那条历史已被新页面顶掉，退它等于退掉新页面
      if (window.location.href !== st.href) return;
      window.history.back();
    };
  }, [moreOpen]);

  /* 折叠 / 固定 的切换。写 <html data-tabbar> 而不是只改 state：
     布局要不要收，是 CSS 按这个属性算的（首帧也是），state 只负责按钮文案。
     偏好记在 localStorage，下次进来还按上次的来。 */
  const togglePin = () => {
    const isFixed = document.documentElement.getAttribute("data-tabbar") === "fixed";
    if (isFixed) {
      // 固定 → 收起：偏好改成 collapsed，同时把临时展开标记撤掉
      document.documentElement.setAttribute("data-tabbar", "collapsed");
      document.documentElement.removeAttribute("data-tabbar-live");
      setCollapsed(true);
      setLive(false);
      try {
        localStorage.setItem("baomi.tabbar", "collapsed");
      } catch {
        /* 隐私模式写不进去：只影响下次是否记住，本次照常切换 */
      }
    } else {
      // 收起 / 临时展开 → 固定下来
      document.documentElement.setAttribute("data-tabbar", "fixed");
      document.documentElement.removeAttribute("data-tabbar-live");
      setCollapsed(false);
      setLive(false);
      try {
        localStorage.setItem("baomi.tabbar", "fixed");
      } catch {
        /* 同上 */
      }
    }
    haptic("select");
    setMoreOpen(false);
  };

  return (
    <>
      <nav className={variant === "dock" ? "tabbar tabbar--dock" : "tabbar"} aria-label="主导航">
        {/* 临时展开时，条上多一道抓手：告诉用户这条是"弹上来的"，
            下拉/点它就能收回去。固定态不出现（固定态本来就该常驻）。 */}
        {variant === "dock" ? (
          <button
            type="button"
            className="tab-dock-grip"
            aria-label="收起底部导航"
            onClick={collapse}
          />
        ) : null}
        {primaryNav.map((it) => (
          <Link
            key={it.href}
            href={it.href}
            className="tabbar-item"
            aria-current={isCurrentNav(it.href, here) ? "page" : undefined}
            scroll={false}
            // 触觉：只在**真的换页**时给一次。点当前这一格不给 ——
            // 原生 App 里点已选中的 tab 也不给反馈，给了反而像"操作成功了"
            onClick={() => {
              if (!isCurrentNav(it.href, here)) haptic("select");
            }}
          >
            <NavIcon name={it.icon} className="h-[20px] w-[20px]" />
            <span>{it.label}</span>
          </Link>
        ))}
        <button
          type="button"
          className="tabbar-item"
          onClick={() => {
            haptic("select");
            setCollapsed(document.documentElement.getAttribute("data-tabbar") !== "fixed");
            setMoreOpen((v) => !v);
          }}
          aria-expanded={moreOpen}
          aria-haspopup="dialog"
          // 当前页在「更多」里时，「更多」自己要点亮 —— 否则整条 tab 一个亮的都没有，
          // 用户会以为自己不在任何页面里
          data-active={moreActive ? "1" : undefined}
        >
          <NavIcon name="more" className="h-[20px] w-[20px]" />
          <span>更多</span>
        </button>
      </nav>

      {/* 折叠态：在**原来 tab 的位置**留一条引导条（抓手 + 当前页 + 上箭头）。
          点一下或往上滑就展开完整底栏；展开后条上有一道抓手，下拉可再收起。
          ★ 不做右下角悬浮钮 —— 用户 2026-11-30 明确否掉了那个形态。 */}
      {variant === "dock" ? (
        <button
          type="button"
          className="tab-handle"
          aria-label={current ? `显示底部导航，当前在${current.label}` : "显示底部导航"}
          onPointerDown={(e) => {
            dragStart.current = e.clientY;
          }}
          onPointerUp={(e) => {
            const from = dragStart.current;
            dragStart.current = null;
            // 上滑超过 18px 也展开：手指已经在往上带了，不该要求必须点中
            if (from !== null && from - e.clientY > 18) expand();
            else expand();
          }}
          onPointerCancel={() => {
            dragStart.current = null;
          }}
        >
          <span className="tab-handle-grip" aria-hidden="true" />
          <span>{current ? current.label : "导航"}</span>
          <svg className="tab-handle-chev" viewBox="0 0 24 24" aria-hidden="true">
            <path d="M6 15l6-6 6 6" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </button>
      ) : null}

      {moreOpen ? (
        <>
          <div className="tab-sheet-scrim" onClick={() => setMoreOpen(false)} aria-hidden="true" />
          <div
            className="tab-sheet"
            role="dialog"
            aria-modal="true"
            aria-label="更多入口"
            tabIndex={-1}
            ref={sheetRef}
          >
            <div className="tab-sheet-grab" aria-hidden="true" />
            <div className="tab-sheet-head">
              <b>{dockCollapsed ? "导航" : "更多"}</b>
              <button type="button" className="icon-btn" onClick={() => setMoreOpen(false)}>
                关闭
              </button>
            </div>
            <div className="tab-sheet-grid">
              {/* 折叠态下这条弹层要承担**全部**入口：底栏已经不在屏幕上，
                  只列「更多」的话，对话/论坛/打卡三个一级入口就没地方去了。
                  顺序保持「一级 → 更多」，和底栏的阅读顺序一致。 */}
              {(dockCollapsed ? [...primaryNav, ...moreNav] : moreNav).map((it) => (
                <Link
                  key={it.href}
                  href={it.href}
                  className="tab-sheet-item"
                  aria-current={isCurrentNav(it.href, here) ? "page" : undefined}
                  scroll={false}
                  onClick={() => haptic("select")}
                >
                  <NavIcon name={it.icon} className="tab-sheet-ico" />
                  {/* 名称 + 一句用途。hint 是可选的：没写 hint 的项只显示名称，
                      靠 .tab-sheet-item 的 align-items 保持图标与文字仍然对齐。
                      不用 title 属性兜底 —— 手机上没有 hover，写了也看不到。 */}
                  <span className="tab-sheet-tx">
                    <b>{it.label}</b>
                    {it.hint ? <em>{it.hint}</em> : null}
                  </span>
                </Link>
              ))}
            </div>
            {/* 折叠 / 固定 的出口。没有它，用户一旦收起就再也回不到
                完整底栏，只能清缓存 —— 这类"单向门"是移动端最容易招骂的设计。
                只在首页给：别的页本来就没收起来，写了反而会让人以为能收。 */}
            {variant === "dock" ? (
              <button type="button" className="tab-sheet-pin" onClick={togglePin}>
                {/* 文案必须和 togglePin 的动作一致：它按 data-tabbar 判断，
                    折叠（含临时展开）时是「固定」，已固定时才是「收起」。
                    用 dockCollapsed 写会错 —— 临时展开时 dockCollapsed=false，
                    但那时点下去做的是「固定」。 */}
                {collapsed ? "固定显示底部导航" : "收起底部导航"}
              </button>
            ) : null}
          </div>
        </>
      ) : null}
    </>
  );
}
