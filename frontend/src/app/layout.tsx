import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";
import BootSplash from "@/components/boot/BootSplash";
import PwaRegister from "@/components/PwaRegister";
import OAuthDeepLinkBridge from "@/components/OAuthDeepLinkBridge";
import MaintenanceModal from "@/components/maintenance/MaintenanceModal";
// ★ 2026-12-12：会话域上提到根布局，forum/library 等非 console 路由切页时不再卸载。
//   ChatProvider 是 Client Component，但这里是 Server Component —— 直接作为 children
//   的包裹者是合法边界（和 MaintenanceModal 等一样）。ToastHost 随它挂到根，
//   侧栏/会话操作在任意路由都能报错。
import ChatProvider from "@/components/shell/ChatProvider";
// KaTeX 的字体与排版样式必须在 globals.css 之前：globals 里我们对
// .math-inline / .math-block 的微调要能盖住它的默认值。
import "katex/dist/katex.min.css";
import "./globals.css";

/*
 * 对外称呼统一用「资料库」：侧栏、页面标题、右栏面板、空状态都是这个词。
 * 「知识库」是后端命名（kb_*）和技术术语，不出现在界面里 —— 一个东西两个名字，
 * 用户会以为导航里那个是另一处。
 */
const TITLE = "知穗Agent · 资料库 · 场景智能体 · 校园工具集";

/* iOS 从主屏打开时的启动画面。
   不提供的话那一瞬是纯白 —— 页面本身是米黄纸色，切换时闪一下白，
   观感立刻从"App"掉回"网页"。图片由 tools 里的脚本生成（纸色底 + 居中图标）。
   media 三要素必须同时写全（宽 / 高 / 像素比），少一个就会串到别的机型上：
   只用宽度的话，同宽的 SE 与 12 mini 会互相抢，结果是其中一台被拉伸变形。 */
const SPLASH: { w: number; h: number; dpr: number; file: string }[] = [
  { w: 375, h: 667, dpr: 2, file: "750x1334.png" },
  { w: 375, h: 812, dpr: 3, file: "1125x2436.png" },
  { w: 414, h: 896, dpr: 2, file: "828x1792.png" },
  { w: 414, h: 896, dpr: 3, file: "1242x2688.png" },
  { w: 390, h: 844, dpr: 3, file: "1170x2532.png" },
  { w: 393, h: 852, dpr: 3, file: "1179x2556.png" },
  { w: 428, h: 926, dpr: 3, file: "1284x2778.png" },
  { w: 430, h: 932, dpr: 3, file: "1290x2796.png" },
  { w: 440, h: 956, dpr: 3, file: "1320x2868.png" },
];
// 定位对齐「备考 + 求职」两大主场景（10-14 晚场景撤出后，旧三场景名不再出现在主界面）
const DESC = "为大学生的 AI 素养平台：备考与求职智能体，资料库问答，附 GPA 分析、番茄钟等校园工具集";

export const metadata: Metadata = {
  title: TITLE,
  description: DESC,
  /* 标签页图标：直接用品牌吉祥物，三套并行备份
     - SVG：Chrome / Edge / Firefox 首选，任意尺寸都锐利
     - ICO：app/favicon.ico（多尺寸 16→256），Safari 与必应等搜索爬虫只认位图
     - PNG：Android / PWA 主屏，见 manifest.webmanifest
     圆角在此处烘进位图（22%，抖音/豆包那种 App 观感）：Windows 桌面快捷方式、
     必应搜索结果都不会替我们切圆角，直角会像一张方块贴纸。
     唯一例外是 apple 那张——iOS 会自己套圆角遮罩，给圆角图会变成圆角套圆角，
     所以它保持满铺，透明底也会被填黑，故本地渲染时铺了纸色 #EDE4C8。 */
  icons: {
    icon: [
      { url: "/icon.svg", type: "image/svg+xml" },
      { url: "/icon-192.png", sizes: "192x192", type: "image/png" },
      { url: "/icon-512.png", sizes: "512x512", type: "image/png" },
    ],
    apple: [{ url: "/apple-touch-icon.png", sizes: "180x180", type: "image/png" }],
  },
  manifest: "/manifest.webmanifest",
  /* 桌面/主屏图标下面的名字。不设的话各系统会去用 title 那串长标题，
     桌面快捷方式会被截成「知穗Agent · 大学…」。三处一起给才管用：
     manifest 的 name/short_name、这里的 appleWebApp.title。 */
  appleWebApp: {
    title: "知穗Agent",
    capable: true,
    /* ★ 2026-11-14（iOS 内测）：default → black-translucent。
       default 下 iOS 用浅色状态栏配黑字，而我们的深色模式背景是 #1A1610，
       深纸上写黑字 = 状态栏里什么都看不见。black-translucent 让内容铺到
       状态栏底下、状态栏文字转白，深色下才有对比。
       ★ 代价与前提：改成黑透之后 env(safe-area-inset-top) 从 0 变成 47px，
       所有顶层容器都必须自己让出这一条，否则页头被刘海压住。已经补过的五处：
         .console-scroll（console.css）、.tb-top（forum-tb.css）、
         main.workbench-main（base.css + fx.css 窄屏）、.tour（install-tour.css）、
         .auth-stage（auth.css）；资料库的 .lib-top 本来就有（library.css:1311）。
       新增全屏滚动容器时，必须同样处理 —— 这是这个模式唯一的硬约束。 */
    statusBarStyle: "black-translucent",
  },
  openGraph: {
    title: TITLE,
    description: DESC,
    type: "website",
    locale: "zh_CN",
  },
};

/* 地址栏配色跟随纸色：浅色是 step-0 的米黄，深色是深纸。
   不写的话移动端浏览器顶栏会是一块和系统默认色打架的灰 */
export const viewport: Viewport = {
  /* ★ 2026-11-14（iOS 内测）：viewportFit 是 env(safe-area-inset-*) 生效的**前提**。
     没有 `cover`，iOS 上这些环境变量恒为 0 —— 全站那几十处 safe-area 写法
     （console.css / library.css / announce.css）等于没写，刘海与 Home 指示条会压住内容。
     这一条此前从未在真机独立窗口里验过（与论坛线"未上真机"是同一笔欠账）。 */
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#EDE4C8" },
    { media: "(prefers-color-scheme: dark)", color: "#1A1610" },
  ],
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="zh-CN" className="h-full antialiased" suppressHydrationWarning>
      <head>
        {/* 首帧前必须落地的三件事：主题（避免白闪）、字号档、底栏形态，
            以及 ★ 2026-12-01 新增的 iPad 主屏 PWA 标记（data-safe-top="ipad"）。

            最后那一项是给 CSS 用的信号：iPad 没有刘海，WebKit 在那条线上
            env(safe-area-inset-top) 恒为 0，但 iPadOS 26 的 PWA 把状态栏做成
            一条**叠在 webview 之上**的玻璃，内容从 y=0 铺上去就被糊住顶端。
            tokens.css 看到这个标记就把 --app-safe-top 兜到 24px。

            为什么写在内联脚本里而不是 useEffect：补丁晚一帧，用户会看到
            页面先往上顶一次再落下来 —— 装到主屏的启动画面之后那一下最刺眼。

            ★ 2026-12-03 修 iPhone PWA 顶部毛玻璃：
            iPad 判据里的 `Macintosh + maxTouchPoints>1` 是给 iPadOS 13+ 的
            桌面 UA 用的，但 iPhone 冷启动（尤其 PWA 从后台恢复）时
            maxTouchPoints 偶尔读到 >1，于是 iPhone 也被打上 data-safe-top=ipad，
            凭空吃到 24px 玻璃条补偿 —— 顶部出现一条糊带；点一下别的页面、
            路由重挂后属性被纠正，糊带就消失（正是用户描述的现象）。
            现在先明确排除 iPhone/iPod，再做 Macintosh 兜底判定。 */}
        <script
          dangerouslySetInnerHTML={{
            __html: `(function(){try{var root=document.documentElement;var scene=localStorage.getItem('zs.series');root.dataset.motion=localStorage.getItem('zs.motion')==='off'?'off':'on';var s=localStorage.getItem('theme');var f=new URLSearchParams(location.search).get('theme');var ok=['light','mint','blue','rose','dark','nahida','elaina','miku','madoka','bocchi','lemon','seabed','wubaiwan'];var fOk=!!f&&ok.indexOf(f)>=0;var sp=localStorage.getItem('zs.special');var special=fOk?f==='wubaiwan':sp==='wubaiwan';if(special){root.setAttribute('data-special','wubaiwan');root.classList.remove('dark');root.removeAttribute('data-skin');root.removeAttribute('data-series');}else{var t=f||s||'';var k=ok.indexOf(t)>=0?t:(s==='dark'||(!s&&window.matchMedia('(prefers-color-scheme: dark)').matches)?'dark':'light');if(k==='dark'){root.classList.add('dark');root.dataset.series=scene==='real'||scene==='wash'?scene:'layer';}else if(['nahida','elaina','miku','madoka','bocchi','lemon','seabed'].indexOf(k)>=0){root.setAttribute('data-skin',k);document.documentElement.dataset.series='anime';}else{if(k!=='light'&&k!=='wubaiwan')root.setAttribute('data-skin',k);root.dataset.series=scene==='real'||scene==='wash'?scene:'layer';}root.removeAttribute('data-special');}if(window.__zhisuiApp)document.documentElement.classList.add('in-app');var p={};try{p=JSON.parse(localStorage.getItem('baomi.prefs')||'{}')}catch(e){}if(p.fontScale!=null){var fp=null;if(typeof p.fontScale==='number'){fp=p.fontScale}else if(p.fontScale==='l'){fp=112}else if(p.fontScale==='xl'){fp=125}else if(p.fontScale==='m'||p.fontScale==='s'){fp=100}if(fp!=null){fp=Math.round(Math.min(130,Math.max(90,fp)));document.documentElement.style.setProperty('--fs-scale',String(fp));document.documentElement.setAttribute('data-fs',fp>=124?'xl':fp>=106?'l':'m');}else{document.documentElement.setAttribute('data-fs','auto');}}var tb=localStorage.getItem('baomi.tabbar');document.documentElement.setAttribute('data-tabbar',tb==='fixed'?'fixed':'collapsed');var ua=navigator.userAgent||'';var isPhone=/iPhone|iPod/.test(ua);var ip=!isPhone&&(/iPad/.test(ua)||(/Macintosh/.test(ua)&&navigator.maxTouchPoints>1));if(ip){var de=document.documentElement;de.setAttribute('data-ipad','1');var st=navigator.standalone===true;try{st=st||matchMedia('(display-mode: standalone)').matches||matchMedia('(display-mode: fullscreen)').matches||matchMedia('(display-mode: minimal-ui)').matches}catch(e2){}if(st||window.__zhisuiApp)de.setAttribute('data-safe-top','ipad')}}catch(e){}})();`,
          }}
        />
        {/* Safari 15 及更早只认这个传统标签：缺了它，从主屏打开会退化成带地址栏的 Safari 窗口。
            Next 16 的 appleWebApp.capable 现在只输出新标准 mobile-web-app-capable，
            老 iOS 读不到（线上实测 head 里确实没有这一条），所以手工补一份。 */}
        <meta name="apple-mobile-web-app-capable" content="yes" />
        {/* 中文 Web 字体改为本地子集（frontend/public/fonts/），彻底去掉外链依赖：
            jsdelivr / 飞书字体在国内网络下时通时断，线上实测字体曾被重置两次，
            汇报演示时一旦外链挂掉设计感会直接塌成系统默认字体。
            重新生成见 tools/subset_fonts_project.py。 */}
        {/* 字体子集必须原样 <link>：Next 的样式导入会把 fonts.css 拉进构建管线，
            而子集是离线地雷（缺字逐字回退、构建全绿看不出问题），不碰。 */}
        {/* eslint-disable-next-line @next/next/no-css-tags -- 字体子集走 public 静态文件 */}
        <link rel="stylesheet" href="/fonts/fonts.css" />
        {/* iOS 主屏启动画面。必须是 9 个独立 link —— 这个 rel 不支持 srcset，
            每种机型靠 media 精确命中，命中不了就退回系统默认的白屏。 */}
        {SPLASH.map((s) => (
          <link
            key={s.file}
            rel="apple-touch-startup-image"
            media={`(device-width: ${s.w}px) and (device-height: ${s.h}px) and (-webkit-device-pixel-ratio: ${s.dpr})`}
            href={`/splash/${s.file}`}
          />
        ))}
      </head>
      <body className="min-h-full">
        {/* 会话域（messages / 会话列表 / 正在生成的流控制）挂根布局：
            forum / library / settings 等所有路由共用同一份，切页不卸载。 */}
        <ChatProvider>{children}</ChatProvider>
        {/* 维护窗挂根布局：论坛 / 资料库 / 登录页都不在 (console) 组里，
            挂 ConsoleLayout 会在切路由时一起卸载。 */}
        <MaintenanceModal />
        <BootSplash />
        <PwaRegister />
        {/* APK 深链回跳的全局接收端：冷启动时引导卡不在，靠它把授权结果领回来。 */}
        <OAuthDeepLinkBridge />
        {/* InstallBanner 不在这里：它必须挂在"已登录的首页"里面（app/page.tsx）。
            挂在根布局会先出现在登录门上 —— 详见组件头部注释。 */}
        <div className="grain" aria-hidden="true" />
      </body>
    </html>
  );
}
