"use client";

/**
 * 滚动（老虎机）。
 *
 * 人多的时候最快：抽 10 个也只是看着一串名字往下跑。
 * 每根签一条独立的带子，各自在不同的时间停下，最后停的是「压轴」。
 */

import { useEffect, useMemo, useState } from "react";
import { REEL_LINE_HEIGHT, SETTLE_HOLD_MS, type StageProps } from "./types";

/** 最多开这么多条带子，再多屏幕装不下，结果会在下面统一列出 */
export const ROLLER_LIMIT = 12;

/** 每条带子滚过多少个名字 —— 太少看着不「滚」，太多 DOM 太胖 */
const REEL_LINES = 30;

/** 单条带子的滚动时长 */
const SPIN_MS = 2200;

/** 相邻带子错开的启动时间 */
const STAGGER_MS = 180;

export default function RollerStage({ entries, picks, playing, onSettled }: StageProps) {
  const [settled, setSettled] = useState(false);

  // slice 每次渲染都会给出新数组，直接用它做依赖会让 effect 反复重跑，
  // 滚动带到一半就被重置成起点
  const slots = useMemo(() => picks.slice(0, ROLLER_LIMIT), [picks]);

  const reels = useMemo(() => {
    if (entries.length === 0) return [];
    const labels = entries.map((entry) => entry.label);
    return slots.map((ticket, slot) => {
      const lines: string[] = [];
      for (let i = 0; i < REEL_LINES; i += 1) {
        // 用不同的步长错开每条带子，避免 12 条带子同步得像个表格
        lines.push(labels[(i * 3 + slot * 5 + slot * slot) % labels.length]);
      }
      lines.push(ticket.label);
      return lines;
    });
  }, [entries, slots]);

  useEffect(() => {
    if (!playing || slots.length === 0) return;

    // 连等两帧：第一帧把「起点」真正画出来，第二帧再改目标值，
    // 否则浏览器会把两次样式合成一次，transition 根本不会触发
    let inner = 0;
    const outer = requestAnimationFrame(() => {
      inner = requestAnimationFrame(() => setSettled(true));
    });

    const total = SPIN_MS + (slots.length - 1) * STAGGER_MS + SETTLE_HOLD_MS;
    const timer = setTimeout(() => onSettled(), total);

    return () => {
      cancelAnimationFrame(outer);
      cancelAnimationFrame(inner);
      clearTimeout(timer);
    };
  }, [playing, slots, onSettled]);

  if (slots.length === 0) {
    return (
      <div className="campus-draw-roller-grid is-idle">
        {[0, 1, 2].map((index) => (
          <div key={index} className="campus-draw-reel-slot">
            <span className="campus-draw-reel-idle">?</span>
          </div>
        ))}
      </div>
    );
  }

  return (
    <div className={`campus-draw-roller-grid${slots.length === 1 ? " is-single" : ""}`}>
      {slots.map((ticket, index) => (
        <div key={`${ticket.entryId}-${index}`} className="campus-draw-reel-slot">
          <div
            className="campus-draw-reel"
            style={{
              transform: settled ? `translateY(-${REEL_LINES * REEL_LINE_HEIGHT}px)` : "translateY(0)",
              transitionDuration: `${SPIN_MS}ms`,
              transitionDelay: `${index * STAGGER_MS}ms`,
            }}
          >
            {reels[index].map((label, line) => (
              <span
                key={line}
                className="campus-draw-reel-item"
                style={{ height: REEL_LINE_HEIGHT }}
              >
                {label}
              </span>
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}
