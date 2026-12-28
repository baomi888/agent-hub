"use client";

/**
 * 通用撤销提示条。
 *
 * 删除类操作采用「立即执行 + 5 秒内可撤销」，不用阻塞式 confirm；
 * 提示条挂 role="status"，读屏会播报，键盘用户可直接 Tab 到「撤销」。
 */

import { useEffect } from "react";

const DEFAULT_UNDO_MS = 5000;

interface UndoToastProps {
  message: string;
  onUndo: () => void;
  onDismiss: () => void;
  duration?: number;
}

export default function UndoToast({ message, onUndo, onDismiss, duration = DEFAULT_UNDO_MS }: UndoToastProps) {
  useEffect(() => {
    const timer = window.setTimeout(onDismiss, duration);
    return () => window.clearTimeout(timer);
  }, [message, duration, onDismiss]);

  return (
    <div className="campus-undo-toast" role="status" aria-live="polite">
      <span className="campus-undo-text">{message}</span>
      <button type="button" className="campus-undo-btn" onClick={onUndo}>
        撤销
      </button>
      <button type="button" className="campus-undo-close" aria-label="关闭提示" onClick={onDismiss}>
        ×
      </button>
    </div>
  );
}
