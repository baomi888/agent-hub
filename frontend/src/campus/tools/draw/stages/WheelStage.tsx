"use client";

/**
 * 转盘。
 *
 * 扇区按**条目**分，宽度按**份数**算 —— 这是这个盘唯一诚实的画法：
 * 「是 ×1 / 否 ×9」就该画成一个占九成的「否」扇区，让人一眼看出概率。
 * 若按签池逐个画十等份，十个扇区全写「否」又分不开，等于在骗人。
 */

import { useEffect, useMemo, useRef, useState } from "react";
import { poolSize, secureRng } from "../../../logic/draw";
import type { DrawEntry } from "../../../types";
import type { StageProps } from "./types";

const SIZE = 340;
const CX = SIZE / 2;
const CY = SIZE / 2;
const R = 152;

/** 扇区太窄就不写字了，写了也是一团黑 */
const LABEL_MIN_SWEEP = 13;

/** 扇区多到这个数，文字一律省略 */
const LABEL_MAX_SECTORS = 18;

const PALETTE_SIZE = 6;

interface Sector {
  entry: DrawEntry;
  /** 起始角（度），从 12 点顺时针量 */
  start: number;
  sweep: number;
}

function polar(angleDeg: number, radius: number): { x: number; y: number } {
  const rad = (angleDeg * Math.PI) / 180;
  return { x: CX + radius * Math.sin(rad), y: CY - radius * Math.cos(rad) };
}

function sectorPath(start: number, sweep: number): string {
  const from = polar(start, R);
  const to = polar(start + sweep, R);
  // 超过半圈时弧线要走「大弧」，否则会画出反方向的缺口
  const large = sweep > 180 ? 1 : 0;
  return `M ${CX} ${CY} L ${from.x.toFixed(2)} ${from.y.toFixed(2)} A ${R} ${R} 0 ${large} 1 ${to.x.toFixed(2)} ${to.y.toFixed(2)} Z`;
}

export default function WheelStage({ entries, picks, playing, onSettled }: StageProps) {
  const [rotation, setRotation] = useState(0);
  const [spinMs, setSpinMs] = useState(0);
  const [stopped, setStopped] = useState(0);

  const rotRef = useRef(0);
  const total = poolSize(entries);

  const sectors = useMemo<Sector[]>(() => {
    if (total <= 0) return [];
    let cursor = 0;
    return entries.map((entry) => {
      const sweep = (Math.max(1, entry.count) / total) * 360;
      const sector: Sector = { entry, start: cursor, sweep };
      cursor += sweep;
      return sector;
    });
  }, [entries, total]);

  useEffect(() => {
    if (!playing || picks.length === 0 || sectors.length === 0) return;

    const timers: ReturnType<typeof setTimeout>[] = [];
    let elapsed = 0;
    let rot = rotRef.current;

    picks.forEach((ticket, index) => {
      const sector = sectors.find((item) => item.entry.id === ticket.entryId);
      if (sector === undefined) return;

      // 在扇区里偏一点停，而不是每次正中 —— 否则宽扇区每次停同一处，
      // 看着像「就那一个位置」，反倒显得可疑
      const ratio = 0.18 + (secureRng.next(1000) / 1000) * 0.64;
      const offset = sector.start + sector.sweep * ratio;

      // 第一圈转足，后面几圈转少一点，避免抽 5 个要等半分钟
      const turns = index === 0 ? 4 : 1;
      const base = Math.ceil((rot + 20) / 360) * 360;
      rot = base + turns * 360 - offset;

      const duration = index === 0 ? 2500 : Math.max(700, 1100 - index * 90);
      const target = rot;
      const settleAt = index + 1;

      timers.push(
        setTimeout(() => {
          setSpinMs(duration);
          setRotation(target);
          rotRef.current = target;
        }, elapsed),
      );

      elapsed += duration + 60;
      timers.push(setTimeout(() => setStopped(settleAt), elapsed));
    });

    timers.push(setTimeout(() => onSettled(), elapsed + 120));
    return () => {
      for (const timer of timers) clearTimeout(timer);
    };
  }, [playing, picks, sectors, onSettled]);

  if (sectors.length === 0) {
    return <div className="campus-draw-stage-empty">先加至少一个签条，转盘才有得转。</div>;
  }

  const hitIds = new Set(picks.slice(0, stopped).map((ticket) => ticket.entryId));
  const showLabels = sectors.length <= LABEL_MAX_SECTORS;

  return (
    <div className="campus-draw-wheel-wrap">
      <svg
        className={`campus-draw-wheel${stopped > 0 ? " has-hit" : ""}`}
        viewBox={`0 0 ${SIZE} ${SIZE}`}
        role="img"
        aria-label={`转盘，共 ${total} 根签`}
      >
        <g
          style={{
            transform: `rotate(${rotation}deg)`,
            transformOrigin: "50% 50%",
            transformBox: "view-box",
            transition: spinMs > 0 ? `transform ${spinMs}ms cubic-bezier(0.16, 0.86, 0.1, 1)` : "none",
          }}
        >
          {sectors.map((sector, index) => {
            const mid = sector.start + sector.sweep / 2;
            const point = polar(mid, R * 0.64);
            const flip = mid > 90 && mid < 270;
            const showThis =
              showLabels &&
              sector.sweep >= LABEL_MIN_SWEEP &&
              sector.entry.label.length <= Math.max(2, Math.floor(sector.sweep / 9));
            return (
              <g key={sector.entry.id} className={hitIds.has(sector.entry.id) ? "is-hit" : undefined}>
                <path
                  d={sectorPath(sector.start, sector.sweep)}
                  fill={`var(--draw-wheel-${(index % PALETTE_SIZE) + 1})`}
                  stroke="var(--draw-wheel-line)"
                  strokeWidth={1.5}
                />
                {showThis && (
                  <text
                    x={point.x}
                    y={point.y}
                    textAnchor="middle"
                    dominantBaseline="central"
                    className="campus-draw-wheel-text"
                    transform={`rotate(${flip ? mid + 180 : mid} ${point.x.toFixed(2)} ${point.y.toFixed(2)})`}
                  >
                    {sector.entry.label}
                  </text>
                )}
              </g>
            );
          })}
        </g>

        <circle cx={CX} cy={CY} r={26} className="campus-draw-wheel-hub" />
        {/* 指针压在盘沿上、尖朝下（指向圆心），所以画在旋转组之后 —— 它不跟着转 */}
        <path
          d={`M ${CX} ${CY - R + 24} L ${CX - 11} ${CY - R - 4} L ${CX + 11} ${CY - R - 4} Z`}
          className="campus-draw-wheel-pin"
        />
      </svg>

      <p className="campus-draw-stage-note">
        共 {total} 根签，扇区按份数占比；指针停在哪个扇区，抽中的就是哪个签条。
      </p>
    </div>
  );
}
