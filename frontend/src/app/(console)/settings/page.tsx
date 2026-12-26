"use client";

import {WindSettings} from "@/components/chat/AnimeMotion";

// P7 · 设置
//
// 页面任务：把「我是谁、我这台怎么响、我还剩多少、我的数据在哪」一次讲清楚。
//
// ★ 2026-12-11 结构重做：从「16 个分区各挂一张卡」改成「5 组 18 行」。
//   旧版手机整页 5351px，用户要滑四五屏才看得到底部的隐私入口；每块一张卡
//   还让页面读起来像 16 份互不相干的东西。新版是 iOS 设置 / 微信「我-设置」
//   那种结构：组标题 + 一张卡里的若干行，一行一个控件，需要时行下方就地展开。
//   功能一个都没删，只是从「每块一张卡」变成「每组一张卡」。
//
// 三端（断点见 lib/breakpoints，全站唯一真相源；双列那条按栏宽定，见 CSS）：
//   <720   单列 + 底部 Tabbar（外壳给的）
//   ≥720   双列（CSS 多列，break-inside 保住卡片不被劈开），容器按档放宽
//
// ★ 2026-12-11 撤掉桌面左锚点：全局侧栏已经在最左边，再加一列目录就成了
//   「两条并排的竖导航」，用户第一眼读成两个导航在抢同一个位置。
//   撤掉之后桌面与 iPad 同一套双列，只是容器更宽 —— 少了 220px 目录位，
//   内容反而更宽，也不再出现"居中一小条、两边空一片"。
//
// 数据来源分三档，页面上必须能分出来：
//   ① 真实可用 —— 账号（/api/auth/me）、用量（/api/usage/summary）、资料库（/api/kb/）
//   ② 本地偏好 —— 字号、深色、检索条数（真实生效，只存浏览器）
//   ③ 接口待上线 —— 工具表、调度进程（队友分支的端点，当前后端 404）
// 第 ③ 档绝不假装可用：明说 + 挂演示数据标记。
import NavIcon from "@/components/NavIcon";
import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import PageShell from "@/components/console/PageShell";
import { useConsoleAccount } from "@/components/console/ConsoleLayout";
import CornIcon from "@/components/CornIcon";
import AvatarPicker from "@/components/settings/AvatarPicker";
import InstallAppRow from "@/components/settings/InstallAppRow";
import PasswordDialog from "@/components/settings/PasswordDialog";
import ReminderQuick from "@/components/settings/ReminderQuick";
import SecurityEmailSettings from "@/components/settings/SecurityEmailSettings";
import WeChatSettings from "@/components/settings/WeChatSettings";
import AlipaySettings from "@/components/settings/AlipaySettings";
import UsernameDialog from "@/components/settings/UsernameDialog";
import UserAvatar from "@/components/settings/UserAvatar";
import { SettingGroup, SettingRow, SYS } from "@/components/settings/SettingRow";
import TagPicker from "@/components/profile/TagPicker";
import { Callout, NotReady, Seg, SkeletonLines, Switch } from "@/components/console/ui";
import PrivacyDialog from "@/components/legal/PrivacyDialog";
import { api } from "@/lib/api";
import { logout as storeLogout } from "@/lib/authStore";
import { openGuide } from "@/lib/guide";
import { useAuth } from "@/lib/hooks/useAuth";
import {
  ANIME_SKINS,
  DEFAULT_TOP_K,
  FONT_SCALE_OPTIONS,
  SPECIAL_THEMES,
  applyFontScale,
  applySpecialTheme,
  FS_DEFAULT,
  isAnimeSkin,
  normalizePercent,
  percentToPreset,
  presetToPercent,
  normalizeFontScale,
  patchPrefs,
  readPrefs,
  readSkin,
  readSpecial,
  restoreStoredTheme,
  writeSkin,
  SKINS,
  type Skin,
  type SpecialTheme,
  type FontScale,
} from "@/lib/consolePrefs";
import FontScaleSlider from "@/components/console/FontScaleSlider";
import { BUDDY_NAMES, readBuddy, writeBuddy, type BuddyPet } from "@/lib/buddy";
import { DEMO_HEALTH, DEMO_JOBS, DEMO_TOOLS } from "@/lib/consoleDemo";
import { errProbe, toProbe, type ProbeState } from "@/lib/probe";
import { fmtNum } from "@/lib/time";
import type {
  AgentTool,
  KbInfo,
  ProfileSnapshot,
  ScheduleHealth,
  ScheduleJob,
  UsageSummary,
} from "@/lib/types";

/** 配额维度的中文名。顺序即展示顺序 */
const QUOTA_META: { key: string; label: string; unit: string }[] = [
  { key: "ask", label: "问答", unit: "次" },
  // 2026-11-13：「向量化」改成「资料建库」。用户做过的那件事是"把资料丢进来建库"
  // （界面上其它地方就写「开始建库」），不是"把文本切块灌进向量库"。
  { key: "embed", label: "资料建库", unit: "次" },
  { key: "auto", label: "自动（定时）", unit: "次" },
];

const TOP_K_OPTIONS = [
  { value: "3", label: "3 段 · 更快", hint: "问题很具体时够用，回答也更快" },
  { value: "5", label: "5 段 · 推荐", hint: "多数情况下的平衡点" },
  { value: "8", label: "8 段 · 更全", hint: "问题很宽、需要综合多处资料时用" },
];

/** 三个常驻系列按钮。「二次元」专区不占第四个按钮，收进右侧「更多」菜单 */
const SERIES_NAMES: Record<string, string> = {
  layer: "层次水彩",
  wash: "淡雅水彩",
  real: "写实风景",
};
/** 「更多」菜单里的全部系列（与三个常驻按钮同一份文案 + 二次元专区 + 萌宠特别主题） */
const SERIES_MENU: { key: string; name: string; sub: string; thumb: string }[] = [
  { key: "layer", name: "层次水彩", sub: "层叠的山水水彩", thumb: "/scenes/wash-mint-sm.webp" },
  { key: "wash", name: "淡雅水彩", sub: "清淡柔和的晕染", thumb: "/scenes/wash-light-sm.webp" },
  { key: "real", name: "写实风景", sub: "真实风景照片", thumb: "/scenes/real-mint-sm.webp" },
];
const PLAIN_SERIES = new Set(["layer", "wash", "real"]);

/** 行下方就地展开的面板。同一时间只开一个 —— 两个都开着会把这一组撑成一屏半 */
type Panel = "font" | "skin" | "buddy" | "tags" | "topk" | "dev" | null;

/** 学习伙伴两只贴纸的卡片文案（选择值见 lib/buddy.ts，默认 corn） */
const BUDDY_OPTIONS: { value: BuddyPet; label: string; hint: string }[] = [
  { value: "corn", label: "小玉米", hint: "现役 · 趴在输入框沿上的玉米小人" },
  { value: "cat", label: "五百万", hint: "棕灰狸花小猫 · 手绘勾线水彩平涂" },
];

export default function SettingsPage() {
  const router = useRouter();
  const auth = useAuth();
  const authedId = auth.me?.user.id ?? null;
  // 工具表与调度进程是**开发者的调试面**，不是用户功能：普通用户看到
  // 「知穗能调用哪些工具」只会冒出"我该不该管这个"的疑问，而调度进程里的
  // job_key、下次运行时间对他没有任何可操作性。与 /flow、/dashboard 同一性质，
  // 因此同样按 is_admin 收起来（真权限在后端，这里只是不给入口）。
  const isAdmin = !!auth.me?.is_admin;

  const [usage, setUsage] = useState<ProbeState<UsageSummary>>({ state: "loading" });
  const [kbs, setKbs] = useState<KbInfo[]>([]);
  const [kbsLoading, setKbsLoading] = useState(true);
  /* 隐私政策弹窗：设置页里那一行打开它。
     不放 <Link href="/privacy">：从控制台跳去一张静态页再回来，侧栏状态、
     滚动位置、正在填的表单全丢，读政策这么轻的一件事不该付这个代价。 */
  const [privacyOpen, setPrivacyOpen] = useState(false);
  const [pwdOpen, setPwdOpen] = useState(false);
  const [nameOpen, setNameOpen] = useState(false);
  const [tools, setTools] = useState<ProbeState<AgentTool[]>>({ state: "loading" });
  const [health, setHealth] = useState<ProbeState<ScheduleHealth>>({ state: "loading" });
  const [jobs, setJobs] = useState<ProbeState<ScheduleJob[]>>({ state: "loading" });

  // 本地偏好：挂载后读，避免 SSR/CSR 首帧不一致
  const [series, setSeries] = useState("layer");
  /** 当前特别主题（萌宠 · 五百万）；null = 普通纸张/二次元皮肤 */
  const [special, setSpecial] = useState<SpecialTheme | null>(null);
  const [motion, setMotion] = useState(true);
  /** 学习伙伴：corn=小玉米（默认）| cat=五百万（lib/buddy.ts 存 zs.buddy） */
  const [buddy, setBuddy] = useState<BuddyPet>("corn");
  const [buddyNote, setBuddyNote] = useState<string | null>(null);
  /** 「更多」系列菜单开合（收着二次元专区与萌宠专区） */
  const [moreOpen, setMoreOpen] = useState(false);
  function saveScene(next: string, animate: boolean) {
    setSeries(next);
    setMotion(animate);
    const root = document.documentElement;
    // 二次元专区（anime）与萌宠特别主题（pet / data-special）不吃 zs.series：
    // 勾「首页动效」时不能把 anime 写进存储，也不能给特别主题叠上普通系列规则
    if (PLAIN_SERIES.has(next) && !root.hasAttribute("data-special")) {
      root.setAttribute("data-series", next);
      try {
        localStorage.setItem("zs.series", next);
      } catch { /* 仅本次生效 */ }
    }
    root.setAttribute("data-motion", animate ? "on" : "off");
    try {
      localStorage.setItem("zs.motion", animate ? "on" : "off");
    } catch { /* 仅本次生效 */ }
  }
  const [skin, setSkin] = useState<Skin>("light");
  const [fontScale, setFontScale] = useState<FontScale>("m");
  /** 连续字号百分比；null = 跟随系统 */
  const [fontPercent, setFontPercent] = useState<number | null>(FS_DEFAULT);
  const [topK, setTopK] = useState(String(DEFAULT_TOP_K));
  // 兴趣标签：画像快照 + 是否展开选择器
  const [profile, setProfile] = useState<ProfileSnapshot | null>(null);
  const [tagEdit, setTagEdit] = useState(false);
  // 自动沉淀（板块 D）：服务端开关，不是 localStorage —— 这件事发生在 worker 里，
  // 没有浏览器参与。null = 还没读到，此时开关置灰（别让用户以为现在就是开的）
  const [autoSediment, setAutoSediment] = useState<boolean | null>(null);
  const [sedimentBusy, setSedimentBusy] = useState(false);
  const [sedimentNote, setSedimentNote] = useState<string | null>(null);

  // 行下方展开的面板
  const [panel, setPanel] = useState<Panel>(null);

  const togglePanel = useCallback((next: Exclude<Panel, null>) => {
    setPanel((cur) => (cur === next ? null : next));
  }, []);

  useEffect(() => {
    // 本地偏好在挂载后读，避免 SSR/CSR 首帧不一致。
    // 延到下一个宏任务再 setState：直接在 effect 里同步 setState 会被判成级联渲染
    // （eslint react-hooks/set-state-in-effect），这是本仓库既有的做法
    const t = window.setTimeout(() => {
      const spNow = readSpecial();
      const skinNow = readSkin();
      setSpecial(spNow);
      setSkin(skinNow);
      setSeries(
        spNow ? "pet" : isAnimeSkin(skinNow) ? "anime" : document.documentElement.dataset.series || "layer",
      );
      setMotion(document.documentElement.dataset.motion !== "off");
      // 学习伙伴（zs.buddy / ?buddy= 预览）：与会话里的贴纸共用同一个读取函数
      setBuddy(readBuddy());
      const saved = readPrefs();
      // 存的是两种格式：老用户的档位字符串（"m"/"l"/"xl"/"auto"，还有更早的 "s"）
      // 和新用户的百分比数字。**先统一折成百分比，再由百分比反推档位名** ——
      // 反过来做会把数字直接判成 "m"，112% 就显示成「标准 · 112%」。
      if (saved.fontScale != null) {
        const pct =
          typeof saved.fontScale === "number"
            ? normalizePercent(saved.fontScale)
            : presetToPercent(normalizeFontScale(saved.fontScale));
        setFontPercent(pct);
        setFontScale(percentToPreset(pct));
      }
      const tk = saved.topK;
      if (typeof tk === "number") setTopK(String(tk));
    }, 0);
    return () => window.clearTimeout(t);
  }, []);

  useEffect(() => {
    // 未登录不发请求：登录前发的请求必然是 401（卡片会全部钉在错误态），
    // 登录成功会经 AUTHORIZED_EVENT 同步进 auth.me（见 useAuth / api.ts）→ 依赖变化补加载
    if (!authedId) return;
    api.usageSummary().then((d) => setUsage(toProbe(d))).catch((e) => setUsage(errProbe(e)));
    api
      .listKbs()
      .then((r) => setKbs(r.kbs))
      .catch(() => {
        /* 资料库拉不到不影响其他行 */
      })
      .finally(() => setKbsLoading(false));
    // 兴趣标签：拉不到就整行不显示值（画像只是辅助，不该在设置页报错刷存在感）
    api
      .myProfile()
      .then(setProfile)
      .catch(() => setProfile(null));
    // 自动沉淀开关：后端 404（旧版本）时保持 null = 开关置灰，
    // 而不是默认显示"已开启"——那是替用户撒谎
    api
      .getPrefs()
      .then((p) => setAutoSediment(p.auto_sediment))
      .catch(() => setAutoSediment(null));
  }, [authedId]);

  // 工具表 + 调度进程只给管理员拉：普通用户看不到这一列，
  // 就不该替他多打三个请求（其中一个还是他必然拿不到的）。
  // 单独一个 effect 而不是并进上面那个 —— 并进去会让 isAdmin 变化时
  // 用量、资料库、画像全部重拉一遍。
  useEffect(() => {
    if (!authedId || !isAdmin) return;
    api.agent.tools().then((d) => setTools(toProbe(d))).catch((e) => setTools(errProbe(e)));
    api.schedule.health().then((d) => setHealth(toProbe(d))).catch((e) => setHealth(errProbe(e)));
    api.schedule.jobs().then((d) => setJobs(toProbe(d))).catch((e) => setJobs(errProbe(e)));
  }, [authedId, isAdmin]);

  // 带 #quota 这类锚点跳过来时要滚到眼前。
  //
  // ★ 不能指望浏览器自己滚：本站 html/body 是 overflow:hidden，真正滚动的是
  //   .console-scroll 这个内部容器，而浏览器的锚点默认只滚 document 滚动容器。
  //   表现就是"跳过来了但停在页面顶部，看不到要看的东西"。
  // ★ 晚一帧再滚：目标区块里常有要等接口才渲染的子组件，立刻滚会停在
  //   "内容还没出现"时的高度，位置偏上一截。
  useEffect(() => {
    const id = window.location.hash.replace("#", "");
    if (!id) return;
    const timer = setTimeout(() => {
      document.getElementById(id)?.scrollIntoView({ block: "start", behavior: "smooth" });
    }, 320);
    return () => clearTimeout(timer);
  }, []);

  const onBuddyChange = useCallback((next: BuddyPet) => {
    writeBuddy(next);
    setBuddy(next);
    setBuddyNote(next === "cat" ? "已换成五百万 · 回到对话页看看它" : "已换回小玉米");
  }, []);

  const onSkinChange = useCallback((next: Skin) => {
    writeSkin(next); // applySkin 会一并退出特别主题（摘 data-special 与 zs.special）
    setSpecial(null);
    setSkin(next);
    setSeries(isAnimeSkin(next) ? "anime" : document.documentElement.dataset.series || "layer");
  }, []);

  /** 选中「萌宠 · 五百万」：只写 zs.special 与根节点，不动已保存的普通组合 */
  const onSpecialChange = useCallback((next: SpecialTheme) => {
    applySpecialTheme(next);
    setSpecial(next);
    setSeries("pet");
    setMoreOpen(false);
  }, []);

  /** 恢复进入特别主题前的普通组合（theme / zs.series 在特别态期间原样保留） */
  const onRestoreTheme = useCallback(() => {
    const r = restoreStoredTheme();
    setSpecial(null);
    setSkin(r.skin);
    setSeries(r.series);
  }, []);

  /** 点三个常驻系列或「更多」里的普通系列：退出特别主题 / 二次元专区，应用该系列 */
  function pickSeries(key: string) {
    if (special) {
      const r = restoreStoredTheme();
      setSpecial(null);
      if (isAnimeSkin(r.skin)) onSkinChange("light");
      else setSkin(r.skin);
    } else if (isAnimeSkin(skin)) {
      onSkinChange("light");
    }
    saveScene(key, motion);
    setMoreOpen(false);
  }

  /** 「更多」里的二次元专区入口：进入时若不是二次元皮肤就切到第一款小草神 */
  function pickAnimeZone() {
    setMoreOpen(false);
    if (special) {
      onSkinChange("nahida");
      return;
    }
    if (!isAnimeSkin(skin)) onSkinChange("nahida");
    else setSeries("anime");
  }

  /**
   * 字号（2026-12-03 改连续可调）。
   * preview 只写 CSS 变量、不落盘 —— 拖动过程中每次 input 都会调它；
   * commit 才 patchPrefs。分开是为了拖一下不写几十次 localStorage。
   */
  const onFontPreview = useCallback((pct: number) => {
    document.documentElement.style.setProperty("--fs-scale", String(pct));
  }, []);
  const onFontCommit = useCallback((pct: number) => {
    applyFontScale(pct);
    setFontScale(percentToPreset(pct));
    setFontPercent(pct);
  }, []);
  const onFontAuto = useCallback(() => {
    applyFontScale("auto");
    setFontScale("auto");
    setFontPercent(null);
  }, []);

  const onTopK = useCallback((v: string) => {
    patchPrefs({ topK: Number(v) });
    setTopK(v);
  }, []);

  /**
   * 自动沉淀开关：先乐观更新，失败再翻回来并说清原因。
   *
   * 为什么要乐观：这是一个"开关"，用户点完期待立刻看到状态变化。
   * 等一个来回（PUT + 重渲染）再动，会有半秒的"我点了吗"。
   * 但失败必须翻回来 —— 否则用户以为关了，后台还在建库，这是最糟的一种谎。
   */
  const onToggleSediment = useCallback(async (next: boolean) => {
    setAutoSediment(next);
    setSedimentBusy(true);
    setSedimentNote(null);
    try {
      const saved = await api.setPrefs({ auto_sediment: next });
      setAutoSediment(saved.auto_sediment);
    } catch (e) {
      setAutoSediment(!next);
      setSedimentNote(
        (e as Error)?.message ? `没改成：${(e as Error).message}` : "没改成，稍后再试"
      );
    } finally {
      setSedimentBusy(false);
    }
  }, []);

  const logout = useCallback(async () => {
    // 走 authStore 的 logout，不直接 api.logout：
    // 单例里那份 me 必须一起清掉，否则跳到 "/" 的那一瞬工作台会先按"已登录"
    // 渲染出来（缓存里的旧身份），等下一个接口 401 才收回 —— 正好是这次要消灭的闪。
    await storeLogout();
    // 用路由跳转而不是 window.location：整页刷新会丢掉 Back 历史。
    // 回工作台后 useAuth 读到的是 null → 直接给落地页。
    router.push("/");
    router.refresh();
  }, [router]);

  // ---- 行右侧要显示的值 ----
  const fontLabel =
    fontPercent == null
      ? "跟随系统"
      : `${FONT_SCALE_OPTIONS.find((o) => o.value === fontScale)?.label ?? "标准"} · ${fontPercent}%`;
  const topKLabel = TOP_K_OPTIONS.find((o) => o.value === topK)?.label ?? `${topK} 段`;
  const skinLabel = [...SKINS, ...ANIME_SKINS].find((o) => o.value === skin)?.label ?? "暖米";
  const seriesLabel: Record<string, string> = { ...SERIES_NAMES, anime: "二次元", pet: "萌宠" };
  const specialTheme = special ? SPECIAL_THEMES.find((o) => o.value === special) ?? null : null;
  const kbValue = kbsLoading
    ? "读取中…"
    : `${kbs.length} 个 · ${fmtNum(kbs.reduce((s, k) => s + (k.chunks || 0), 0))} 片段`;
  const toolCount =
    tools.state === "ready"
      ? `${tools.data.length} 项`
      : tools.state === "loading"
        ? "读取中…"
        : "—";
  const hasPassword = auth.me?.user.has_password !== false;

  return (
    <PageShell title="设置">
      <div className="settings-v2">
        <div className="sv2-body">
          {/* 身份抬头横跨两栏：它讲的是"这是谁的账号"，是整页的前提，
              不该只出现在左栏顶端、让右栏一上来就是「我的数据」。 */}
          <AccountCard />

          <div className="sv2-main">
            <SettingGroup title="账号与安全" id="account">
              <SecurityEmailSettings key={authedId ?? "none"} />
              <WeChatSettings key={`wechat-${authedId ?? "none"}`} />
              <AlipaySettings key={`alipay-${authedId ?? "none"}`} />
              <SettingRow
                glyph="user"
                color={SYS.blue}
                label="登录名"
                sub={
                  hasPassword
                    ? "改登录名要先验证一次密码"
                    : "先绑定安全邮箱并设置密码，才能改登录名"
                }
                value={auth.me?.user.username ?? "—"}
                onClick={() => setNameOpen(true)}
                disabled={!hasPassword}
              />
              <SettingRow
                glyph="lock"
                color={SYS.dark}
                label={hasPassword ? "修改密码" : "设置密码"}
                sub={hasPassword ? undefined : "设好密码才能用登录名登录"}
                onClick={() => setPwdOpen(true)}
              />
            </SettingGroup>

            <SettingGroup title="使用偏好" id="pref">
              <SettingRow
                glyph="type"
                color={SYS.orange}
                label="字号"
                value={fontLabel}
                onClick={() => togglePanel("font")}
              />
              {panel === "font" && (
                <div className="sic-panel">
                  <FontScaleSlider
                    value={fontPercent}
                    onPreview={onFontPreview}
                    onCommit={onFontCommit}
                    onAuto={onFontAuto}
                  />
                </div>
              )}

              <SettingRow
                glyph="moon"
                color={SYS.dark}
                label="主题皮肤"
                sub="首页插画与全站配色"
                value={specialTheme ? `萌宠 · ${specialTheme.label}` : seriesLabel[series] + " · " + skinLabel}
                onClick={() => togglePanel("skin")}
              />
              {panel === "skin" && (
                <div className="sic-panel skin-picker">
                  <div className="zs-more-wrap">
                    <div className="scene-tabs" role="group" aria-label="插画系列">
                      {Object.entries(SERIES_NAMES).map(([key, name]) => (
                        <button key={key} type="button" aria-pressed={series === key}
                          onClick={() => pickSeries(key)}>{name}</button>
                      ))}
                      <button
                        type="button"
                        className={`more${series === "anime" || series === "pet" ? " has-hidden" : ""}`}
                        aria-expanded={moreOpen}
                        aria-haspopup="menu"
                        aria-label="更多主题系列"
                        onClick={() => setMoreOpen((v) => !v)}
                      >
                        <span>更多</span>
                        <span className="dot" aria-hidden="true" />
                        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4"
                          strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6" /></svg>
                      </button>
                    </div>
                    {moreOpen && (
                      <div className="zs-more-menu" role="menu" aria-label="全部主题系列">
                        <div className="cap">全部主题系列</div>
                        {SERIES_MENU.map((it) => (
                          <button
                            key={it.key}
                            type="button"
                            role="menuitemradio"
                            aria-checked={series === it.key}
                            className={`it${series === it.key ? " on" : ""}`}
                            onClick={() => pickSeries(it.key)}
                          >
                            {/* eslint-disable-next-line @next/next/no-img-element */}
                            <img src={it.thumb} alt="" />
                            <span className="t">
                              <b>{it.name}</b>
                              <small>{it.sub}</small>
                            </span>
                            <span className="chk" aria-hidden="true">{series === it.key ? "✓" : ""}</span>
                          </button>
                        ))}
                        <button
                          type="button"
                          role="menuitemradio"
                          aria-checked={series === "anime"}
                          className={`it${series === "anime" ? " on" : ""}`}
                          onClick={pickAnimeZone}
                        >
                          {/* eslint-disable-next-line @next/next/no-img-element */}
                          <img src={ANIME_SKINS[0].thumb} alt="" />
                          <span className="t">
                            <b>二次元</b>
                            <small>二次元插画主题专区</small>
                          </span>
                          <span className="badge">专区</span>
                          <span className="chk" aria-hidden="true">{series === "anime" ? "✓" : ""}</span>
                        </button>
                        <button
                          type="button"
                          role="menuitemradio"
                          aria-checked={series === "pet"}
                          className={`it${series === "pet" ? " on" : ""}`}
                          onClick={() => onSpecialChange("wubaiwan")}
                        >
                          {/* eslint-disable-next-line @next/next/no-img-element */}
                          <img src={SPECIAL_THEMES[0].thumb} alt="" />
                          <span className="t">
                            <b>萌宠</b>
                            <small>特别主题 · 窗边有只猫</small>
                          </span>
                          <span className="badge">特别</span>
                          <span className="chk" aria-hidden="true">{series === "pet" ? "✓" : ""}</span>
                        </button>
                      </div>
                    )}
                  </div>
                  {series === "anime" ? (
                    <div className="zs-anime">
                      <div className="zs-anime-head"><span>二次元专区</span><b>{ANIME_SKINS.length} 款主题</b></div>
                      <WindSettings enabled={motion} toggle={value=>saveScene(series,value)} />
                      {ANIME_SKINS.map((o) => (
                        <button
                          key={o.value}
                          type="button"
                          className={`skin-option${skin === o.value ? " is-active" : ""}`}
                          aria-pressed={skin === o.value}
                          title={o.artist ? `${o.hint} · 画师 ${o.artist}` : o.hint}
                          onClick={() => onSkinChange(o.value)}
                        >
                          <span
                            className="scene-thumb"
                            data-anime-skin={o.value}
                            style={{ backgroundImage: `url(${o.thumb})` }}
                            aria-hidden="true"
                          />
                          <span className="skin-option-text">
                            <span className="skin-option-label">{o.label}</span>
                            <span className="skin-option-meta">
                              <span className="skin-option-hint">{o.hint}</span>
                              {o.artist && (
                                <span className="skin-option-artist">画师 · {o.artist}</span>
                              )}
                            </span>
                          </span>
                          {skin === o.value && <CornIcon name="check" className="skin-option-check" />}
                        </button>
                      ))}
                      <p className="zs-anime-credit">
                        主题插画版权归原作者所有，仅供学习交流；画师署名见各主题。
                      </p>
                    </div>
                  ) : series === "pet" ? (
                    <div className="zs-anime zs-pet">
                      <div className="zs-anime-head"><span>萌宠专区</span><b>{SPECIAL_THEMES.length} 款主题</b></div>
                      {SPECIAL_THEMES.map((o) => (
                        <button
                          key={o.value}
                          type="button"
                          className={`skin-option${special === o.value ? " is-active" : ""}`}
                          aria-pressed={special === o.value}
                          title={o.hint}
                          onClick={() => onSpecialChange(o.value)}
                        >
                          <span
                            className="scene-thumb"
                            data-special-thumb={o.value}
                            style={{ backgroundImage: `url(${o.thumb})` }}
                            aria-hidden="true"
                          />
                          <span className="skin-option-text">
                            <span className="skin-option-label">{o.label}</span>
                            <span className="skin-option-hint">{o.hint}</span>
                          </span>
                          {special === o.value && <CornIcon name="check" className="skin-option-check" />}
                        </button>
                      ))}
                      {special && (
                        <div className="zs-special-restore">
                          <span>特别主题不会改写你原来的纸张、系列与深色设置。</span>
                          <button type="button" onClick={onRestoreTheme}>恢复上次主题组合</button>
                        </div>
                      )}
                    </div>
                  ) : (
                    SKINS.map((o) => (
                      <button
                        key={o.value}
                        type="button"
                        className={`skin-option${skin === o.value ? " is-active" : ""}`}
                        aria-pressed={skin === o.value}
                        title={o.hint}
                        onClick={() => onSkinChange(o.value)}
                      >
                        <span
                          className="scene-thumb"
                          data-series={series}
                          style={{backgroundImage: `url(/scenes/${series === "real" ? "real" : "wash"}-${o.value}-sm.webp)`}}
                          data-skin-preview={o.value}
                          aria-hidden="true"
                        />
                        <span className="skin-option-text">
                          <span className="skin-option-label">{o.label}</span>
                          <span className="skin-option-hint">{o.hint}</span>
                        </span>
                        {skin === o.value && <CornIcon name="check" className="skin-option-check" />}
                      </button>
                    ))
                  )}
                  {series !== "anime" && <label className="scene-motion">
                    <input type="checkbox" checked={motion} onChange={e => saveScene(series, e.target.checked)} />
                    首页动效
                  </label>}
                </div>
              )}

              {/* 学习伙伴（2026-12-26）：对话页输入框沿上那只贴纸，小玉米 / 五百万 二选一。
                  只写 zs.buddy，不改主题（主题 zs.special 管整页画风，两个维度互不影响）。 */}
              <SettingRow
                glyph="spark"
                color={SYS.green}
                label="学习伙伴"
                sub="对话页输入框沿上的那只贴纸"
                value={BUDDY_NAMES[buddy]}
                onClick={() => {
                  setBuddyNote(null);
                  togglePanel("buddy");
                }}
              />
              {panel === "buddy" && (
                <div className="sic-panel skin-picker buddy-picker">
                  <div className="zs-anime">
                    <div className="zs-anime-head"><span>学习伙伴</span><b>2 只贴纸</b></div>
                    {BUDDY_OPTIONS.map((o) => (
                      <button
                        key={o.value}
                        type="button"
                        className={`skin-option${buddy === o.value ? " is-active" : ""}`}
                        aria-pressed={buddy === o.value}
                        onClick={() => onBuddyChange(o.value)}
                      >
                        <span className="buddy-thumb" data-buddy-thumb={o.value} aria-hidden="true" />
                        <span className="skin-option-text">
                          <span className="skin-option-label">{o.label}</span>
                          <span className="skin-option-hint">{o.hint}</span>
                        </span>
                        {buddy === o.value && <CornIcon name="check" className="skin-option-check" />}
                      </button>
                    ))}
                  </div>
                  <p className="buddy-note">换伙伴只换贴纸与动效，主题不变；五百万可以点它切换六个动作，在「⋯」里调形象大小；隐藏后在对话页点「显示伙伴」恢复。</p>
                  {buddyNote && <p className="buddy-status" role="status">{buddyNote}</p>}
                </div>
              )}

              {/* 兴趣方向：30 条定稿词表（core/tag_taxonomy.py）。
                  标签名一律由后端下发，这里不硬编码任何一个词。 */}
              <SettingRow
                id="tags"
                glyph="tag"
                color={SYS.purple}
                label="兴趣方向"
                sub="每日委托默认用对应方向，省掉每次自我介绍"
                value={
                  profile
                    ? profile.picks.length
                      ? `${profile.picks.length} 个已选`
                      : "还没选"
                    : "读取中…"
                }
                onClick={() => {
                  setTagEdit(false);
                  togglePanel("tags");
                }}
              />
              {panel === "tags" && (
                <div className="sic-panel">
                  {!profile ? (
                    <SkeletonLines widths={["70%", "48%"]} />
                  ) : tagEdit ? (
                    <TagPicker
                      initialPicks={profile.picks}
                      onSaved={(snap) => {
                        setProfile(snap);
                        setTagEdit(false);
                      }}
                      onCancel={() => setTagEdit(false)}
                    />
                  ) : profile.picks.length === 0 ? (
                    <>
                      <p className="hint" style={{ marginTop: 0 }}>
                        还没选过。选 1~3 个方向后，每日委托会默认用对应方向。
                      </p>
                      <button
                        type="button"
                        className="btn btn-primary btn-sm"
                        style={{ marginTop: 10 }}
                        onClick={() => setTagEdit(true)}
                      >
                        <CornIcon name="target" />
                        选方向
                      </button>
                    </>
                  ) : (
                    <>
                      <div className="sv2-tags">
                        {profile.picks.map((name) => {
                          const meta = profile.tags.find((t) => t.tag === name);
                          return (
                            <span
                              key={name}
                              className="ctag gold"
                              title={meta?.desc ?? undefined}
                              style={{ fontSize: "var(--fs-sm)", padding: "3px 10px" }}
                            >
                              {name}
                            </span>
                          );
                        })}
                      </div>
                      {profile.categories.length > 0 && (
                        /* 原来这里还写着「（权重 70）（权重 22）…」—— 那是把一个内部
                           打分模型念给用户听：他既改不了它，也用不上它。留下的只有
                           "重心是哪几个"，顺序本身已经表达了优先级（11-16 说明文下沉）。 */
                        <p className="hint" style={{ marginTop: 8 }}>
                          当前重心：
                          {profile.categories
                            .slice(0, 3)
                            .map((c) => c.category)
                            .join("、")}
                          。
                        </p>
                      )}
                      <button
                        type="button"
                        className="btn btn-ghost btn-sm"
                        style={{ marginTop: 10 }}
                        onClick={() => setTagEdit(true)}
                      >
                        <CornIcon name="pencil" />
                        修改方向
                      </button>
                    </>
                  )}
                </div>
              )}

              {/* 提醒：**这台设备响不响**（2026-11-18 用户要求给开关，
                  只留一行灰字指路他看不懂）。设备清单 / 邮件兜底 / 课程日历 /
                  每日回顾 / 免打扰仍在「待办 → 设置」，走下面那条 foot 链接。 */}
              <ReminderQuick />
            </SettingGroup>

            {/* 额度（2026-11-18）：从对话顶栏搬到这里。
                用户的判断是「今天还能问你多少次」不该飘在聊天界面上，
                而额度是「我这个账号还能用多少」的事 —— 它本来就属于设置。
                对话区那个胶囊拆了，这里改说「还剩 N 次」，口径不变。
                2026-12-11：不再单开一组，作为「我的数据」里的一条横带 ——
                额度、资料库、检索、沉淀本来就是同一件事的四个面（我有什么、
                用了多少、怎么用），拆成两组反而要多读一个标题。 */}
            <SettingGroup title="我的数据" note="今天" id="data">
              <SettingRow
                glyph="library"
                color={SYS.teal}
                label="资料库"
                value={kbValue}
                href="/knowledge"
              />
              <div className="sv2-quota" id="quota">
                {usage.state === "loading" && <SkeletonLines widths={["100%", "72%", "52%"]} />}
                {usage.state === "error" && (
                  <Callout icon="warn">用量读不到：{usage.message}。其他设置不受影响。</Callout>
                )}
                {usage.state === "ready" && <QuotaBars summary={usage.data} />}
                {usage.state === "absent" && (
                  <NotReady what="用量接口（/api/usage/summary）" />
                )}
              </div>
              {/* 原来下面还有一段讲「按库各自记、教材和访谈该用不同切法」。
                  它解释的是**为什么**这样设计，而用户这一屏只需要知道**在哪儿改**。 */}
              <SettingRow
                glyph="search"
                color={SYS.blue}
                label="每次回答参考几段资料"
                value={topKLabel}
                onClick={() => togglePanel("topk")}
              />
              {panel === "topk" && (
                <div className="sic-panel">
                  <Seg
                    ariaLabel="每次回答参考几段资料"
                    options={TOP_K_OPTIONS}
                    value={topK}
                    onChange={onTopK}
                    stretch
                  />
                  {/* 切片档位是按库记的，得在库详情里设定 */}
                  <Link className="btn btn-ghost btn-sm" href="/knowledge" style={{ marginTop: 12 }}>
                    <NavIcon name="book" size={18} />
                    按库设定切片方式
                  </Link>
                </div>
              )}
              <SettingRow
                glyph="archive"
                color={SYS.green}
                label="自动沉淀"
                sub="长对话压成知识句，存进「对话沉淀」"
                control={
                  <Switch
                    checked={autoSediment ?? false}
                    disabled={autoSediment === null || sedimentBusy}
                    onChange={onToggleSediment}
                    label="自动沉淀"
                  />
                }
              />
              {autoSediment === null && (
                <p className="sic-alert">这一项现在读不到（后端版本较旧时会这样），先保持原状。</p>
              )}
              {sedimentNote && <p className="sic-alert">{sedimentNote}</p>}
            </SettingGroup>

            <SettingGroup title="关于与支持" id="about">
              <InstallAppRow />
              {/* 反馈：设置页**只留入口**，不再内嵌提交框（2026-11-20 用户定）。
                  提交在主页弹窗，看对话去 /my-feedback，这里只负责"让你找得到"。 */}
              <SettingRow
                glyph="msg"
                color={SYS.blue}
                label="我的反馈"
                sub="提过的问题、我们的回复、处理到哪一步"
                href="/my-feedback"
              />
              {/* 首次进平台那张上手说明只弹一次，这里给一条重看的出路 */}
              <SettingRow
                glyph="spark"
                color={SYS.teal}
                label="上手说明"
                value="再看一次"
                onClick={openGuide}
              />
              {/* 隐私政策入口：注销目前只能走邮件人工处理（没有自助入口），
                  用户找不到政策页就找不到注销办法。入口必须在设置里，
                  只在落地页页脚是不够的 —— 登录之后没人再回头看落地页。 */}
              <SettingRow
                glyph="shield"
                color={SYS.indigo}
                label="隐私政策"
                sub="收集哪些数据、交给谁、怎么申请注销"
                onClick={() => setPrivacyOpen(true)}
              />
              {/* 设备与显示（2026-11-30）：主屏幕 PWA 里**没有地址栏**，
                  用户没法自己打开 /diag —— 而这个页恰恰只有 PWA 里打开才测得准。 */}
              <SettingRow
                glyph="monitor"
                color={SYS.gray}
                label="设备与显示"
                sub="检查界面显示是否正常"
                href="/diag"
              />
            </SettingGroup>

            {/* 开发者：只给管理员。原来这是右列两张卡常驻，现在收进一行 ——
                它是工具不是功能，不该和「账号」「偏好」抢同一屏的注意力。 */}
            {isAdmin && (
              <SettingGroup title="开发者" id="dev">
                <SettingRow
                  glyph="code"
                  color={SYS.dark}
                  label="开发者工具"
                  sub="工具调用与调度进程"
                  value={toolCount}
                  onClick={() => togglePanel("dev")}
                />
                {panel === "dev" && (
                  <div className="sic-panel">
                    <div className="sv2-dev">
                      {tools.state === "loading" && (
                        <div className="card card-pad">
                          <SkeletonLines widths={["90%", "90%", "70%"]} />
                        </div>
                      )}
                      {tools.state === "error" && (
                        <div className="card card-pad">
                          <Callout icon="warn">工具元数据读不到：{tools.message}</Callout>
                        </div>
                      )}
                      {tools.state === "absent" && (
                        <div className="stack-12">
                          <NotReady what="工具元数据接口（/api/agent/tools）" />
                          <ToolTable tools={DEMO_TOOLS} demo />
                        </div>
                      )}
                      {tools.state === "ready" && <ToolTable tools={tools.data} />}

                      {health.state === "loading" && (
                        <div className="card card-pad">
                          <SkeletonLines widths={["70%", "50%"]} />
                        </div>
                      )}
                      {health.state === "error" && (
                        <div className="card card-pad">
                          <Callout icon="warn">调度状态读不到：{health.message}</Callout>
                        </div>
                      )}
                      {health.state === "absent" && (
                        <div className="stack-12">
                          <NotReady what="调度接口（/api/schedule/health、/jobs）" />
                          <ScheduleCard health={DEMO_HEALTH} jobs={DEMO_JOBS} demo />
                        </div>
                      )}
                      {health.state === "ready" && (
                        <ScheduleCard
                          health={health.data}
                          jobs={jobs.state === "ready" ? jobs.data : []}
                        />
                      )}
                    </div>
                  </div>
                )}
              </SettingGroup>
            )}

            {/* 退出登录：纯文字朱砂居中（企业软件的做法 —— 它不是一个"设置项"，
                而是一个动作，不该和上面那些行长得一样）。
                账号 ID 原先跟在这行下面，2026-12-11 移到身份卡里了 ——
                那串 32 位十六进制贴在页尾会被读成页脚/构建号，而不是"我的身份"。 */}
            <div className="sv2-tail">
              <div className="sgrp-list">
                <SettingRow label="退出登录" danger onClick={() => void logout()} />
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* 三个弹窗挂在 PageShell 内部：它们用 createPortal 渲染到 body，
          放在这里只是为了跟着本页生命周期一起卸载 */}
      <PrivacyDialog open={privacyOpen} onClose={() => setPrivacyOpen(false)} />
      <PasswordDialog open={pwdOpen} onClose={() => setPwdOpen(false)} />
      <UsernameDialog
        open={nameOpen}
        onClose={() => setNameOpen(false)}
        currentUsername={auth.me?.user.username ?? ""}
        remaining={auth.me?.user.name_changes_left}
        onSaved={auth.refresh}
      />
    </PageShell>
  );
}

/* ---------------- 身份抬头 ---------------- */

/**
 * 头像 + 昵称 + 登录名。四个弹窗（头像、改昵称）还在这张卡里，
 * 改密码 / 改登录名 / 退出登录已经各自成行 —— 混在一张卡里会让它看起来
 * 有四个并列动作，而用户真正会在这张卡上做的只有"改个名字/换个头像"。
 *
 * `useConsoleAccount()` 读的是 ConsoleLayout 提供的 Context —— 页面作为
 * layout 的 children 渲染在 Provider **内部**，所以能读到值；这条约束对
 * 子组件成立，对页面组件本身不成立（见 ConsoleLayout 里的说明）。
 */
function AccountCard() {
  // 用 useConsoleAccount 而不是 useConsoleUser：改完资料要 refresh，
  // 只更新本组件自己的 state 的话，侧栏还显示旧名字（两个消费者各持一份 me）
  const { me, refresh } = useConsoleAccount();

  const [pickerOpen, setPickerOpen] = useState(false);
  /** 正在保存的头像值（null = 没在保存）。传给选择器用于置灰对应项 */
  const [savingAvatar, setSavingAvatar] = useState<string | null>(null);
  /** 昵称行内编辑 */
  const [editingNick, setEditingNick] = useState(false);
  const [nickDraft, setNickDraft] = useState("");
  const [savingNick, setSavingNick] = useState(false);
  /** 一次性反馈。不用 toast 是因为它要贴着被改的那一行出现 */
  const [note, setNote] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
  /** 账号 ID 刚复制过（1.6s 后自己收回） */
  const [copied, setCopied] = useState(false);
  const copyTimer = useRef<number | null>(null);

  // 昵称为空 = 没设过 → 回落登录名。这个判断只在**这一处**做，
  // 后端返回的 nickname 空串就是"没设过"，两边语义必须一致
  const displayName = me?.user.nickname || me?.user.username || "";

  // 复制完立刻切页时，1.6s 后那次 setCopied 会打在已卸载的组件上
  useEffect(
    () => () => {
      if (copyTimer.current) window.clearTimeout(copyTimer.current);
    },
    [],
  );

  /**
   * 复制账号 ID。走 Clipboard API —— 它只在安全上下文（https / localhost）可用；
   * 拿不到就把这串选中，用户自己按一次复制。报障场景下"选中了"也算够用，
   * 总比点了没反应强。
   */
  const copyId = useCallback(async () => {
    const id = me?.user.id;
    if (!id) return;
    try {
      await navigator.clipboard.writeText(id);
      setCopied(true);
      if (copyTimer.current) window.clearTimeout(copyTimer.current);
      copyTimer.current = window.setTimeout(() => setCopied(false), 1600);
    } catch {
      const el = document.querySelector(".acct-id");
      if (!el) return;
      const range = document.createRange();
      range.selectNodeContents(el);
      const sel = window.getSelection();
      sel?.removeAllRanges();
      sel?.addRange(range);
    }
  }, [me?.user.id]);

  const pickAvatar = useCallback(
    async (value: string) => {
      setSavingAvatar(value);
      try {
        await api.updateProfile({ avatar: value });
        // 刷新登录态 → 侧栏与这张卡同时变。这正是方案 §2.5 那个坑的修法
        await refresh();
        setPickerOpen(false);
        setNote({ kind: "ok", text: value ? "头像换好了" : "已改回用名字首字母" });
        return true;
      } catch (e) {
        setNote({ kind: "err", text: (e as Error).message || "头像没能换，稍后再试" });
        return false;
      } finally {
        setSavingAvatar(null);
      }
    },
    [refresh],
  );

  /**
   * 上传头像。返回 null = 成功；返回字符串 = 弹窗里要显示的错误。
   *
   * 失败时**保持弹窗打开**并原地显示原因 —— 用户刚选完图，把他弹回设置页
   * 再让他重新点一次头像、重新找那张图，是最没必要的摩擦。
   */
  const uploadAvatar = useCallback(
    async (blob: Blob) => {
      setSavingAvatar("img:upload");
      try {
        await api.uploadAvatar(blob);
        await refresh();
        setPickerOpen(false);
        setNote({ kind: "ok", text: "头像换好了" });
        return null;
      } catch (e) {
        return (e as Error).message || "上传没成功，稍后再试";
      } finally {
        setSavingAvatar(null);
      }
    },
    [refresh],
  );

  const startNickEdit = useCallback(() => {
    setNickDraft(me?.user.nickname || "");
    setNote(null);
    setEditingNick(true);
  }, [me?.user.nickname]);

  const saveNick = useCallback(
    async (e?: React.FormEvent) => {
      e?.preventDefault();
      const v = nickDraft.trim();
      if (v.length > 20) {
        setNote({ kind: "err", text: "昵称最多 20 个字符" });
        return;
      }
      setSavingNick(true);
      try {
        await api.updateProfile({ nickname: v });
        await refresh();
        setEditingNick(false);
        setNote({ kind: "ok", text: v ? "昵称改好了" : "已改回用登录名显示" });
      } catch (e2) {
        setNote({ kind: "err", text: (e2 as Error).message || "昵称没能改，稍后再试" });
      } finally {
        setSavingNick(false);
      }
    },
    [nickDraft, refresh],
  );

  return (
    <div className="card card-pad acct-card sv2-acct">
      {/* 头像本身就是"换头像"的按钮：单独再放一个「换头像」按钮会显得这张卡
          有四个动作，而实际上点脸就是最直觉的那个 */}
      <button
        type="button"
        className="acct-avatar-btn"
        onClick={() => setPickerOpen(true)}
        title="换头像"
        aria-label="换头像"
      >
        <UserAvatar avatar={me?.user.avatar} name={displayName} className="h-10 w-10" />
        <span className="acct-avatar-mark" aria-hidden="true">
          换
        </span>
      </button>

      <div className="acct-main">
        {editingNick ? (
          <form className="acct-nick-form" onSubmit={saveNick}>
            <input
              className="acct-nick-input"
              value={nickDraft}
              onChange={(e) => setNickDraft(e.target.value)}
              maxLength={20}
              placeholder={me?.user.username ?? ""}
              aria-label="昵称"
              autoFocus
              onKeyDown={(e) => {
                if (e.key === "Escape") {
                  e.preventDefault();
                  setEditingNick(false);
                }
              }}
            />
            <button type="submit" className="btn btn-primary btn-sm" disabled={savingNick}>
              {savingNick ? "存…" : "保存"}
            </button>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={() => setEditingNick(false)}
              disabled={savingNick}
            >
              取消
            </button>
          </form>
        ) : (
          <div className="acct-name-row">
            <span className="card-title acct-name" title={displayName}>
              {displayName}
            </span>
            {me?.is_admin && <span className="ctag gold sv2-chip">管理员</span>}
            <button
              type="button"
              className="acct-mini"
              onClick={startNickEdit}
              title="改昵称"
              aria-label="改昵称"
            >
              <CornIcon name="pencil" className="h-3.5 w-3.5" />
            </button>
          </div>
        )}

        {/* 登录名**常驻显示**，不折叠：这是"改完忘了自己叫什么"的唯一兜底。
            改登录名的入口在下面「账号与安全」那一组里（要验证密码，是一个正式动作）。 */}
        <div className="meta acct-sub">
          <span>
            登录名 <b className="acct-username">{me?.user.username ?? "—"}</b>
          </span>
        </div>

        {/* 账号 ID 从页尾搬到这里（2026-12-11）。原来它贴在「退出登录」下面，
            视觉上就是一行页脚 —— 一串 32 位十六进制挂在页面最底，读起来像
            构建号或日志残留，没人知道那是自己的身份。它和头像、昵称、登录名
            是同一类东西（"我是谁"），就该待在同一张卡里。
            另有一个实际好处：报障时用户截一张设置页顶部就能带上 ID，
            不用先滑到最底下。 */}
        <div className="acct-id-row">
          <span className="acct-id-k">账号 ID</span>
          <code className="acct-id" title={me?.user.id ?? ""}>
            {me?.user.id ?? "—"}
          </code>
          {/* 32 位十六进制手抄必错，给一个一键复制。复制是"顺手"不是"主要动作"，
              所以它是行内小按钮，不占一行 */}
          <button
            type="button"
            className="acct-id-copy"
            onClick={() => void copyId()}
            disabled={!me?.user.id}
            aria-label="复制账号 ID"
          >
            {copied ? "已复制" : "复制"}
          </button>
        </div>

        {note && (
          <p className={note.kind === "ok" ? "acct-note is-ok" : "acct-note is-err"} role="status">
            {note.text}
          </p>
        )}
      </div>

      <AvatarPicker
        open={pickerOpen}
        onClose={() => setPickerOpen(false)}
        current={me?.user.avatar || ""}
        name={displayName}
        onPick={pickAvatar}
        onUpload={uploadAvatar}
        saving={savingAvatar}
      />
    </div>
  );
}

/* ---------------- 用量条 ---------------- */

function QuotaBars({ summary }: { summary: UsageSummary }) {
  const rows = QUOTA_META.filter((m) => summary.quota[m.key]);
  if (rows.length === 0) {
    return <p className="hint" style={{ marginTop: 0 }}>这个账号暂时没有配额限制。</p>;
  }
  return (
    <>
      <div className="grid3">
        {rows.map((m) => {
          const q = summary.quota[m.key];
          // limit=0 或不限：**不画空进度条** —— 一条永远不动的 0% 只会让人以为卡住了
          const unlimited = q.unlimited || q.limit === 0;
          const pct = unlimited ? 0 : Math.min(100, Math.round((q.used / q.limit) * 100));
          const left = Math.max(0, q.limit - q.used);
          return (
            <div key={m.key}>
              {/* 竖排而不是"标签 … 值"横排：三列横排时，右对齐的值会和下一列的
                  标签连成一句（"无限额 资料建库 无限额"），读起来像串行了。 */}
              <div className="sv2-q-l">{m.label}</div>
              {/* 说「还剩几次」而不是「已用 3 / 60」：后者要心算，
                  而用户来这一页问的就是「我还能问几次」。 */}
              <div className="sv2-q-n">
                {unlimited ? "无限额" : left > 0 ? `还剩 ${left} ${m.unit}` : "今天的用完了"}
              </div>
              {!unlimited && (
                <div className="bar">
                  <i className={pct >= 90 ? "hot" : undefined} style={{ width: `${pct}%` }} />
                </div>
              )}
            </div>
          );
        })}
      </div>
      {/* 重置时刻是这里唯一必须写的说明：额度按自然日算，不问的人第二天
          会以为额度用完了就一直不能用。多一个字都不用。 */}
      <p className="hint" style={{ marginTop: 10 }}>
        额度每天 0 点重置。
      </p>
    </>
  );
}

/* ---------------- 工具表 ---------------- */

function ToolTable({ tools, demo }: { tools: AgentTool[]; demo?: boolean }) {
  return (
    <div className="card card-pad">
      {demo && (
        <p className="sec-label" style={{ marginBottom: 8 }}>
          演示数据
        </p>
      )}
      <div className="tr tool th">
        <span>工具</span>
        <span>类别</span>
        <span>可重试</span>
        <span>需确认</span>
        <span style={{ whiteSpace: "nowrap" }}>上限·成本</span>
      </div>
      {tools.map((t) => (
        <div className="tr tool" key={t.name}>
          <span className="mono" title={t.name}>
            {t.name}
          </span>
          <span>
            <span className={`ctag ${t.category === "write" ? "warn" : "info"}`}>
              {t.category === "write" ? "写" : "读"}
            </span>
          </span>
          {/* 后三列包一层 .tr-facts：桌面 display:contents 摊回 grid 的第 3/4/5 列，
              手机折到第二行并带上字段名 —— 否则 5 列数据在 2 列网格里会流成
              「kb_search / 读 / 否 / 否 / 4,000·normal」四行，没人看得懂哪个「否」是什么。 */}
          <span className="tr-facts">
            <span data-l="可重试">{t.retryable ? "是" : "否"}</span>
            <span data-l="需确认">{t.needs_approval ? "是" : "否"}</span>
            <span className="meta" data-l="上限">
              {fmtNum(t.max_output_chars)} · {t.cost_hint}
            </span>
          </span>
        </div>
      ))}
      <p className="hint">
        这些工具目前每轮都会全部交给模型判断，暂时没做按需分发 ——
        等打卡、导图、定时投递这类工具多起来再优化。
      </p>
    </div>
  );
}

/* ---------------- 调度卡片 ---------------- */

function HealthTag({ status }: { status: ScheduleHealth["status"] }) {
  const map = { up: ["ok", "运行中"], stalled: ["warn", "卡住"], down: ["bad", "已停止"] } as const;
  const [cls, label] = map[status] ?? ["warn", "未知"];
  return <span className={`ctag ${cls}`}>{label}</span>;
}

function ScheduleCard({
  health,
  jobs,
  demo,
}: {
  health: ScheduleHealth;
  jobs: ScheduleJob[];
  demo?: boolean;
}) {
  return (
    <div className="card card-pad">
      {demo && (
        <p className="sec-label" style={{ marginBottom: 8 }}>
          演示数据
        </p>
      )}
      <div className="row" style={{ justifyContent: "space-between", alignItems: "center" }}>
        <div>
          <div style={{ fontSize: "var(--fs-md)" }}>worker 心跳</div>
          <div className="meta">
            {health.age_seconds != null ? `最后心跳 ${health.age_seconds} 秒前` : "心跳时间未知"}
            {health.pid ? ` · pid ${health.pid}` : ""}
          </div>
        </div>
        <HealthTag status={health.status} />
      </div>
      <div className="divide" />
      <div className="tr job th">
        <span>任务</span>
        <span>周期</span>
        <span>启用</span>
        <span>上次</span>
      </div>
      {jobs.map((j) => (
        <div className="tr job" key={j.job_key}>
          <span className="mono" title={j.job_key}>
            {j.job_key}
          </span>
          <span className="tr-facts">
            <span className="mono" title={j.cron ?? undefined} data-l="周期">
              {j.cron ?? "—"}
            </span>
            <span data-l="启用">{j.enabled ? "开" : "关"}</span>
            <span className="meta" data-l="上次">
              {j.last_status ?? "—"}
            </span>
          </span>
        </div>
      ))}
      <p className="hint">
        后台任务每分钟报一次心跳：超过 5 分钟没报标<b>卡住</b>，10 分钟没报标<b>已停止</b>。
        进程还在但被卡死同样会被抓出来。
      </p>
      <div className="callout" style={{ marginTop: 12 }}>
        <CornIcon name="warn" />
        <div>
          手动执行和重新排队<b>仅管理员可用</b>，普通用户这里只看状态。
        </div>
      </div>
    </div>
  );
}
