"use client";

/**
 * 字号调节（2026-12-03 第二版）。
 *
 * 第一版被否：一条细长轨道 + 小三颗刻度文字，跨满整行，又空又丑；
 * 用户要的是「像调音量那样」，而不是「像填一张表」。
 *
 * 这一版的三条改法：
 *   ① 不再让轨道独霸一行。左边放一个**活字号样本**（「Aa」+ 一行示例字），
 *      拖动时样本当场变大变小 —— 调字号的人要先看见效果，再去读百分比。
 *   ② 轨道做成短而粗的胶囊，两端各自贴一个加减圆钮，
 *      整组东西收成一个紧凑的控件，不再横向拉到天边。
 *   ③ 去掉「标准/大/特大」三颗挤在轨道下的字。它们原来既看不清又抢位置；
 *      改成轨道下方一行小字**只显示当前档位名**，想一步到位就点那行字。
 *
 * 连续滑动：拖动走 onInput（每像素都触发），只写 CSS 变量；
 * 松手（pointerup / 触摸结束）才落 localStorage。
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { FS_DEFAULT, FS_MAX, FS_MIN, normalizePercent } from "@/lib/consolePrefs";

interface Props {
  /** 当前百分比；null = 跟随系统 */
  value: number | null;
  onPreview: (pct: number) => void;
  onCommit: (pct: number) => void;
  onAuto: () => void;
}

const STOPS = [
  { pct: 100, label: "标准" },
  { pct: 112, label: "大" },
  { pct: 125, label: "特大" },
];

/** 当前值落在哪一档（就近），用于下方那行小字 */
function nearestLabel(pct: number): string {
  let best = STOPS[0];
  let gap = Infinity;
  for (const s of STOPS) {
    const d = Math.abs(s.pct - pct);
    if (d < gap) { gap = d; best = s; }
  }
  return best.label;
}

export default function FontScaleSlider({ value, onPreview, onCommit, onAuto }: Props) {
  const auto = value == null;
  const pct = value ?? FS_DEFAULT;
  const [local, setLocal] = useState(pct);
  const dragging = useRef(false);

  useEffect(() => {
    if (!dragging.current) setLocal(pct);
  }, [pct]);

  /** 百分比 → 轨道填充宽度（0–100） */
  const fill = ((local - FS_MIN) / (FS_MAX - FS_MIN)) * 100;

  const step = useCallback(
    (delta: number) => {
      const next = normalizePercent(local + delta);
      setLocal(next);
      onCommit(next);
    },
    [local, onCommit],
  );

  const begin = () => { dragging.current = true; };
  const end = useCallback(
    (v: number) => {
      dragging.current = false;
      onCommit(normalizePercent(v));
    },
    [onCommit],
  );

  return (
    <div className={`fsx${auto ? " is-auto" : ""}`}>
      {/* 左：活样本。拖的时候它自己变大变小，比读数字直观 */}
      <div className="fsx-sample" aria-hidden="true">
        <span className="fsx-sample-a">A</span>
        <span className="fsx-sample-line">读书笔记</span>
      </div>

      {/* 右：加减 + 轨道 */}
      <div className="fsx-ctl">
        <div className="fsx-bar">
          <button
            type="button"
            className="fsx-btn"
            onClick={() => step(-4)}
            disabled={!auto && local <= FS_MIN}
            aria-label="字号调小"
          >
            <svg viewBox="0 0 20 20" aria-hidden="true"><path d="M5 10h10" /></svg>
          </button>

          <div className="fsx-track-wrap">
            <div className="fsx-track" aria-hidden="true">
              <div className="fsx-fill" style={{ width: `${fill}%` }} />
              <div className="fsx-knob" style={{ left: `${fill}%` }} />
            </div>
            <input
              type="range"
              className="fsx-range"
              min={FS_MIN}
              max={FS_MAX}
              step={1}
              value={local}
              disabled={auto}
              aria-label="字号大小"
              aria-valuetext={auto ? "跟随系统" : `${local}%`}
              onPointerDown={begin}
              onInput={(e) => {
                const next = normalizePercent((e.target as HTMLInputElement).value);
                setLocal(next);
                onPreview(next);
              }}
              onChange={(e) => {
                const next = normalizePercent((e.target as HTMLInputElement).value);
                setLocal(next);
                onPreview(next);
              }}
              onPointerUp={(e) => end(Number((e.target as HTMLInputElement).value))}
              onKeyUp={(e) => end(Number((e.target as HTMLInputElement).value))}
            />
          </div>

          <button
            type="button"
            className="fsx-btn"
            onClick={() => step(4)}
            disabled={!auto && local >= FS_MAX}
            aria-label="字号调大"
          >
            <svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 5v10M5 10h10" /></svg>
          </button>
        </div>

        {/* 一行小字：当前档位 + 百分比，点档位名可在三档间跳 */}
        <div className="fsx-meta">
          {auto ? (
            <span>跟随系统</span>
          ) : (
            <>
              <button
                type="button"
                className="fsx-stop"
                onClick={() => {
                  const i = STOPS.findIndex((s) => s.label === nearestLabel(local));
                  const next = STOPS[(i + 1) % STOPS.length].pct;
                  setLocal(next);
                  onCommit(next);
                }}
                title="点一下切到下一档"
              >
                {nearestLabel(local)}
              </button>
              <span className="fsx-pct">{local}%</span>
            </>
          )}
          <button type="button" className="fsx-auto" onClick={onAuto}>
            {auto ? "改成手动" : "跟随系统"}
          </button>
        </div>
      </div>
    </div>
  );
}