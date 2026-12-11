"use client";

import { useState, useSyncExternalStore } from "react";
import { useRouter } from "next/navigation";
import { isInstalled, promptInstall, subscribePwa } from "@/lib/pwa";
import { SettingRow, SYS } from "./SettingRow";

/* 设置页里的固定入口。
 *
 * 和 InstallBanner 的分工：Banner 只在手机首次进来时提一次，关了就不再烦；
 * 这里是「随时能找得到」的正式入口，桌面端也显示（桌面同样能装成独立窗口）。
 *
 * 三个状态都住在浏览器里，一律走 useSyncExternalStore 读 —— 既避免
 * 「服务端没有 window」的 hydration 打架，也避免在 effect 里 setState。
 *
 * 2026-12-11：从「卡片 + 右侧小按钮 + 底部教程链接」收成一行。
 * 原来那张卡里其实有两个动作（安装 / 看教程），现在合成一个：
 * 没装 → 点行开始装，装不了自动带去教程；装了 → 点行进教程。
 * 「想重装先删旧图标」那类话仍然不写，一年用不到一次。
 */
const getInstalled = (): boolean => isInstalled();
const getCanPrompt = (): boolean => !!window.__baomiInstallPrompt;

/** 应用内教程页。**不要**指向公开页 /install —— 那是独立页，左导航会消失，
 *  从设置点进去就像退出了应用（详见 (console)/settings/install/page.tsx 顶部注释） */
const TUTORIAL = "/settings/install";

export default function InstallAppRow() {
  const installed = useSyncExternalStore(subscribePwa, getInstalled, () => false);
  const canPrompt = useSyncExternalStore(subscribePwa, getCanPrompt, () => false);
  const router = useRouter();
  const [busy, setBusy] = useState(false);

  const onAction = async () => {
    if (!canPrompt) {
      router.push(TUTORIAL);
      return;
    }
    setBusy(true);
    await promptInstall();
    setBusy(false);
    // 不管用户点没点「安装」，都别继续下一步 —— 没装成功就把他送到分步教程
    if (!isInstalled()) router.push(TUTORIAL);
  };

  return (
    <SettingRow
      glyph="phone"
      color={SYS.gray}
      label="装成 App"
      sub={installed ? "想重装先看分步教程" : "全屏、无地址栏、断网不白屏"}
      value={busy ? "安装中…" : installed ? "已安装" : "未安装"}
      tone={installed ? "ok" : "warn"}
      onClick={() => {
        if (installed) {
          router.push(TUTORIAL);
          return;
        }
        void onAction();
      }}
    />
  );
}
