"use client";

/**
 * 翻卡。
 *
 * 抽 2–5 个时最清楚：几张卡并排，翻开一张报一个，旁边的人跟着念。
 * 超过 8 张就不翻了 —— 卡会小到看不清字，那时候该用滚动。
 */

import { useEffect, useState } from "react";
import { SETTLE_HOLD_MS, type StageProps } from "./types";

/** 最多翻这么多张，再多就换玩法 */
export const CARD_LIMIT = 8;

/** 第一张出现前的等待，让「点击」有个反馈的空拍 */
const LEAD_IN = 240;

/** 每张之间的间隔 */
const STEP = 380;

export default function CardStage({ picks, playing, onSettled }: StageProps) {
  const [openCount, setOpenCount] = useState(0);

  useEffect(() => {
    if (!playing || picks.length === 0) return;

    const timers: ReturnType<typeof setTimeout>[] = [];
    let at = LEAD_IN;

    for (let i = 0; i < picks.length; i += 1) {
      const count = i + 1;
      timers.push(setTimeout(() => setOpenCount(count), at));
      at += STEP;
    }

    timers.push(setTimeout(() => onSettled(), at + SETTLE_HOLD_MS));
    return () => {
      for (const timer of timers) clearTimeout(timer);
    };
  }, [playing, picks, onSettled]);

  if (picks.length === 0) {
    return (
      <div className="campus-draw-deck">
        {[0, 1, 2].map((index) => (
          <div key={index} className="campus-draw-card is-idle">
            <div className="campus-draw-card-inner">
              <div className="campus-draw-card-face campus-draw-card-back">?</div>
              <div className="campus-draw-card-face campus-draw-card-front" />
            </div>
          </div>
        ))}
      </div>
    );
  }

  return (
    <div className="campus-draw-deck">
      {picks.map((ticket, index) => (
        <div
          key={`${ticket.entryId}-${index}`}
          className={`campus-draw-card${index < openCount ? " is-open" : ""}`}
        >
          <div className="campus-draw-card-inner">
            <div className="campus-draw-card-face campus-draw-card-back">
              <span className="campus-draw-card-no">{index + 1}</span>
            </div>
            <div className="campus-draw-card-face campus-draw-card-front">
              <span className="campus-draw-card-rank">{index + 1}</span>
              <span className="campus-draw-card-name">{ticket.label}</span>
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}
