"use client";

/**
 * 建库进度浮层（2026-12-03）。
 *
 * 用户原话：「上传库并生成向量的时候现在只是灰屏，等多久也不知道」。
 *
 * 三个设计决定：
 *   ① 不做全屏遮罩。建库是后台任务，用户完全可以一边等一边翻别的页；
 *      满屏灰把人锁在那儿，反而更像卡死。改成**右下角常驻小卡**，
 *      滚到哪儿都看得见，不打断手上的事。
 *   ② 一定要有"大概多久"。光有个转圈，用户还是不知道要不要等 ——
 *      所以给百分比 + 一句「通常 1–3 分钟」的预期。
 *   ③ 阶段名要具体：读文件 / 切段落 / 生成向量。写到"生成向量"这一步，
 *      用户就知道慢是慢在这儿，不是在转圈骗他。
 */

interface Props {
  /** 0–100 */
  percent: number;
  /** 当前阶段的人话描述 */
  stage: string;
  /** 已等待秒数 */
  elapsed: number;
  /** 不再等这次建库了。后端任务仍在跑，只是前端收起进度卡。 */
  onCancel?: () => void;
}

function fmtElapsed(sec: number): string {
  const s = Math.max(0, Math.round(sec));
  if (s < 60) return `${s} 秒`;
  return `${Math.floor(s / 60)} 分 ${s % 60} 秒`;
}

export default function BuildProgress({ percent, stage, elapsed, onCancel }: Props) {
  const pct = Math.min(100, Math.max(0, Math.round(percent)));
  return (
    <div className="kb-build" role="status" aria-live="polite">
      <div className="kb-build-head">
        <span className="kb-build-dot" aria-hidden="true" />
        <span className="kb-build-title">正在收进资料库</span>
        <span className="kb-build-pct">{pct}%</span>
        {onCancel && (
          <button
            type="button"
            className="kb-build-cancel"
            onClick={onCancel}
            title="不再等待，后台仍会继续处理"
          >
            取消
          </button>
        )}
      </div>

      <div
        className="kb-build-track"
        role="progressbar"
        aria-valuenow={pct}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-label="建库进度"
      >
        <div className="kb-build-fill" style={{ width: `${pct}%` }} />
      </div>

      <p className="kb-build-stage">{stage}</p>
      <p className="kb-build-eta">
        已等 {fmtElapsed(elapsed)} · 通常需要 1–3 分钟，可以先去看别的
      </p>
    </div>
  );
}