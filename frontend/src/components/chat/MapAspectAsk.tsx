/** 导图比例询问卡（C2，2026-12-03）
 *
 * 用户明确要求：出导图前**问一句**要什么格式。
 * 这里做成一张可点的卡片，而不是让模型用文字反问 ——
 * 文字反问后用户还得打字，点按钮只要一下，转化更高。
 *
 * 卡片只在"这一轮判定要出导图、且用户还没选比例"时出现。
 * 选完把比例记到消息上，MindMapView 立刻按该比例重排。
 */

"use client";

import { useState } from "react";
import { ASPECT_OPTIONS } from "./mindmapTheme";

interface Props {
  /** 用户点了某个比例 */
  onPick: (key: string) => void;
}

export default function MapAspectAsk({ onPick }: Props) {
  const [picked, setPicked] = useState<string | null>(null);

  return (
    <div className="mm-ask">
      <div className="mm-ask-title">思维导图要什么尺寸？</div>
      <div className="mm-ask-opts">
        {ASPECT_OPTIONS.map((o) => (
          <button
            key={o.key}
            type="button"
            className={`mm-ask-btn${picked === o.key ? " is-picked" : ""}`}
            onClick={() => {
              setPicked(o.key);
              onPick(o.key);
            }}
          >
            <span className="mm-ask-k">{o.label}</span>
            <span className="mm-ask-d">{o.desc}</span>
          </button>
        ))}
      </div>
      <div className="mm-ask-hint">不选也行，默认按横屏 16:9 出图</div>
    </div>
  );
}