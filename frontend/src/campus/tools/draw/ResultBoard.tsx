"use client";

/**
 * 结果卡。
 *
 * 两条规矩：
 *  1. 抽中的人放大字，一个不落地列出来 —— 这是全场唯一要看的东西。
 *  2. 没抽中的**默认收起**。10 个人抽 1 个，把另外 9 个也铺出来只会淹掉答案；
 *     但也不能删掉，总有人想问「那我呢」，所以折叠着，点开就有。
 */

import type { DrawEntry, TallyLine } from "../../types";

interface Props {
  lines: TallyLine[];
  entries: DrawEntry[];
  total: number;
}

export default function ResultBoard({ lines, entries, total }: Props) {
  const hitIds = new Set(lines.map((line) => line.entryId));
  const missed = entries.filter((entry) => !hitIds.has(entry.id));
  const picked = lines.reduce((sum, line) => sum + line.count, 0);

  return (
    <div className="campus-card campus-draw-result" aria-live="polite">
      <div className="campus-card-head">
        <h2 className="campus-card-title">抽中</h2>
        <span className="campus-card-note">
          {picked} 份 · 共 {total} 根签
        </span>
      </div>

      <div className="campus-draw-winners">
        {lines.map((line) => (
          <span key={line.entryId} className="campus-draw-winner">
            {line.label}
            {line.count > 1 && <b>×{line.count}</b>}
          </span>
        ))}
      </div>

      {missed.length > 0 && (
        <details className="campus-draw-missed">
          <summary>
            其余 {missed.length} 项没抽到
            {/* 「展开 / 收起」由 CSS 按 [open] 切换，省掉一个受控状态 */}
            <span className="campus-draw-missed-fold" />
          </summary>
          <div className="campus-draw-missed-list">
            {missed.map((entry) => (
              <span key={entry.id}>
                {entry.label}
                {entry.count > 1 && ` ×${entry.count}`}
              </span>
            ))}
          </div>
        </details>
      )}
    </div>
  );
}
