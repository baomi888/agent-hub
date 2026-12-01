"use client";

/* 隐私政策弹窗。
 *
 * 为什么要弹窗而不是新开一页：注册页和设置页都需要"当场能读、读完不用回来"。
 * 跳走再回来会丢掉已经填了一半的注册表单 —— 这是最容易被骂的一种交互。
 *
 * 复用全站既有的 .pv-* 弹层骨架（kb.css）：遮罩、圆角、关闭按钮的视觉已经统一，
 * 这里只补"内容很长要滚"这一层。
 *
 * 可访问性三条，缺一条键盘用户就用不了：
 *   ① role=dialog + aria-modal + aria-labelledby，读屏会念标题；
 *   ② Esc 关闭，Tab 锁在弹层内（焦点跑到背后的页面上等于弹窗没开）；
 *   ③ 关闭后焦点回到触发按钮，否则焦点掉回文档开头。
 */

import { useEffect, useRef } from "react";
import { createPortal } from "react-dom";
import PrivacyPolicyBody, { PRIVACY } from "./PrivacyPolicyBody";

export default function PrivacyDialog({
  open,
  onClose,
}: {
  open: boolean;
  /** 关掉。调用方负责把 open 置 false —— 组件自己不持有状态，避免两份真相。 */
  onClose: () => void;
}) {
  const cardRef = useRef<HTMLDivElement | null>(null);
  const openerRef = useRef<HTMLElement | null>(null);

  /* 打开时记下触发按钮（也就是当前焦点），关闭时还给它 */
  useEffect(() => {
    if (!open) return;
    openerRef.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    return () => {
      openerRef.current?.focus?.();
    };
  }, [open]);

  /* 弹层打开期间锁住背景滚动：否则滚轮会透过遮罩滚后面的页面，
     关掉之后用户发现自己刚才在读的表单已经跑到几屏之外 */
  useEffect(() => {
    if (!open) return;
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = prev;
    };
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        onClose();
        return;
      }
      if (e.key !== "Tab" || !cardRef.current) return;
      const nodes = cardRef.current.querySelectorAll<HTMLElement>(
        'button, [href], input, textarea, select, [tabindex]:not([tabindex="-1"])'
      );
      if (nodes.length === 0) return;
      const first = nodes[0];
      const last = nodes[nodes.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    };
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [open, onClose]);

  /* 打开后把焦点送进弹层（关闭按钮），读屏才会从标题开始念 */
  useEffect(() => {
    if (!open) return;
    const t = window.setTimeout(() => {
      cardRef.current?.querySelector<HTMLElement>("button, [href]")?.focus();
    }, 30);
    return () => window.clearTimeout(t);
  }, [open]);

  if (!open || typeof document === "undefined") return null;

  return createPortal(
    <div
      className="pv-mask lg-mask"
      role="presentation"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        ref={cardRef}
        className="pv-card lg-card"
        role="dialog"
        aria-modal="true"
        aria-labelledby="lg-title"
      >
        <header className="pv-head">
          <div className="min-w-0">
            <h2 id="lg-title" className="pv-title">
              隐私政策
            </h2>
            <p className="pv-meta">
              <span>更新于 {PRIVACY.updated} · 版本 {PRIVACY.version}</span>
            </p>
          </div>
          <button type="button" className="pv-close" aria-label="关闭" onClick={onClose}>
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <path d="M6 6l12 12M18 6L6 18" strokeLinecap="round" />
            </svg>
          </button>
        </header>

        <div className="pv-body lg-body">
          <PrivacyPolicyBody heading={false} />
        </div>

        <footer className="lg-dialog-foot">
          <a href="/privacy" target="_blank" rel="noopener noreferrer">
            在单独页面打开
          </a>
          <button type="button" className="btn btn-primary btn-sm" onClick={onClose}>
            我知道了
          </button>
        </footer>
      </div>
    </div>,
    document.body
  );
}
