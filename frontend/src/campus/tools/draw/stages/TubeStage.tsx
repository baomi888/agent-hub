"use client";

/**
 * 签筒。
 *
 * 这是唯一「看得出概率」的玩法：筒里明明插着 9 根否、1 根是，
 * 抽出来哪根就是哪根。抽组长、抽免作业、抽谁去答辩，用它最像真的。
 */

import { useEffect, useState } from "react";
import { SETTLE_HOLD_MS, type StageProps } from "./types";

/** 露在筒口的装饰签条：高度与倾角写死，随机值会让每次渲染都抖一下 */
const STICK_HEIGHTS = [34, 48, 26, 42, 30, 52, 36, 44];
const STICK_TILTS = [-9, 6, -5, 10, -7, 4, -10, 7];

/** 筒摇多久之后才开始出签 */
const SHAKE_MS = 520;

/** 每根签之间的间隔 */
const SLIP_STEP = 340;

export default function TubeStage({ entries, picks, playing, onSettled }: StageProps) {
  const [outCount, setOutCount] = useState(0);

  useEffect(() => {
    if (!playing || picks.length === 0) return;

    const timers: ReturnType<typeof setTimeout>[] = [];
    let at = SHAKE_MS;

    for (let i = 0; i < picks.length; i += 1) {
      const count = i + 1;
      timers.push(setTimeout(() => setOutCount(count), at));
      at += SLIP_STEP;
    }

    timers.push(setTimeout(() => onSettled(), at + SETTLE_HOLD_MS));
    return () => {
      for (const timer of timers) clearTimeout(timer);
    };
  }, [playing, picks, onSettled]);

  return (
    <div className="campus-draw-tube-wrap">
      <div className="campus-draw-slips" aria-live="polite">
        {picks.length === 0 && (
          <span className="campus-draw-slips-idle">
            {entries.length === 0 ? "筒里还没装签条" : "抽出来的签会摆在这里"}
          </span>
        )}
        {picks.map((ticket, index) => (
          <div
            key={`${ticket.entryId}-${index}`}
            className={`campus-draw-slip${index < outCount ? " is-out" : ""}`}
          >
            {ticket.label}
          </div>
        ))}
      </div>

      <div className={`campus-draw-tube${playing ? " is-shaking" : ""}`}>
        <div className="campus-draw-tube-sticks" aria-hidden="true">
          {STICK_HEIGHTS.map((height, index) => (
            <i
              key={index}
              className="campus-draw-tube-stick"
              style={{ height, transform: `rotate(${STICK_TILTS[index]}deg)` }}
            />
          ))}
        </div>
        <div className="campus-draw-tube-body">
          <span className="campus-draw-tube-word">签</span>
        </div>
      </div>
    </div>
  );
}
