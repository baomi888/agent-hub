"use client";

/**
 * 系统维护中弹窗（全屏强制，不依赖登录态）。
 *
 * 和 AnnounceModal 的区别：
 *  · 公告是"每期看完就走"，有触底解锁；维护是"这期间一律不准操作"，
 *    没有关闭按钮、Esc 无效、点空白无效 —— 部署窗口里点提交会写半截数据。
 *  · 公告挂 ConsoleLayout（只在 (console) 路由组），维护挂**根布局**：
 *    论坛、资料库、登录页都不在 (console) 里，切过去 ConsoleLayout 会卸载，
 *    挂在里面的弹窗会跟着消失。维护必须全站都在。
 *  · 公告读前端常量，维护读后端标记文件 —— 不发版就能开关。
 *
 * 状态来源：GET /api/maintenance（后端读 data/maintenance.flag）。
 * 轮询而不是只查一次： deployments 可能比一次页面停留还长，维护结束后
 * 弹窗要自己消失，不能逼用户刷新（刷新又会撞上新版本静态资源）。
 *
 * ★ 失败策略：请求失败时**保留上一次状态**。部署期间后端正在重启，
 *   这一步很容易 502；如果失败就当"没在维护"，会把已经弹着的窗关掉，
 *   用户正好可以在那几秒里误操作。
 *
 * 原生壳（APK/iOS）加载的是线上站点，所以这个 Web 组件在"系统包"里一样显示，
 * 不需要改原生工程；壳自己的启动层约 1.7s，其后才看得到本弹窗。
 */

import { useCallback, useEffect, useState, useSyncExternalStore } from "react";
import { createPortal } from "react-dom";
import CornIcon from "@/components/CornIcon";

/** 轮询间隔。15s：够快让用户不用等太久，又不至于给后端添可见流量 */
const POLL_MS = 15000;

/** 后端没给文案时的兜底。与 core/maintenance.py 的 DEFAULT_MESSAGE 一致 */
const DEFAULT_MESSAGE = "系统正在维护中，我们正在更新服务，请稍后再试。";

interface MaintenanceState {
  maintenance: boolean;
  message: string;
  since: string | null;
}

const subscribe = () => () => {};
const clientSnapshot = () => true;
const serverSnapshot = () => false;

export default function MaintenanceModal() {
  const mounted = useSyncExternalStore(subscribe, clientSnapshot, serverSnapshot);
  const [state, setState] = useState<MaintenanceState | null>(null);

  const check = useCallback(async () => {
    try {
      const res = await fetch("/api/maintenance", {
        credentials: "include",
        // 不让我自己的 Service Worker 把"维护中"缓存住 —— 那会导致部署完了还弹着
        cache: "no-store",
      });
      if (!res.ok) return; // 后端重启中：保留上次状态
      const data = (await res.json()) as Partial<MaintenanceState>;
      setState({
        maintenance: data.maintenance === true,
        message:
          typeof data.message === "string" && data.message.trim()
            ? data.message.trim().slice(0, 200)
            : DEFAULT_MESSAGE,
        since: typeof data.since === "string" ? data.since : null,
      });
    } catch {
      // 断网 / 后端重启：保留上次状态，首次失败时 state 仍为 null → 不弹
    }
  }, []);

  useEffect(() => {
    if (!mounted) return;
    void check();
    const timer = window.setInterval(() => void check(), POLL_MS);
    return () => window.clearInterval(timer);
  }, [mounted, check]);

  const open = mounted && state?.maintenance === true;

  /* 弹着的时候锁住背景滚动。整页是 fixed，不锁的话触屏滚动会穿透到后面的页面。 */
  useEffect(() => {
    if (!open) return;
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = prev;
    };
  }, [open]);

  if (!open || !state) return null;

  return createPortal(
    <div
      className="maint-page"
      role="alertdialog"
      aria-modal="true"
      aria-labelledby="maint-title"
      aria-describedby="maint-desc"
    >
      <div className="maint-body">
        <div className="maint-mark" aria-hidden="true">
          <CornIcon name="corn" className="maint-corn" />
        </div>
        <h1 id="maint-title" className="maint-title">
          系统维护中
        </h1>
        <p id="maint-desc" className="maint-desc">
          {state.message}
        </p>
        <div className="maint-progress" aria-hidden="true">
          <span className="maint-progress-bar" />
        </div>
        <p className="maint-foot">服务马上恢复，请稍后再试 · 无需刷新页面</p>
      </div>
    </div>,
    document.body,
  );
}
