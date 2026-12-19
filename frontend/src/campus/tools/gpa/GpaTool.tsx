"use client";

/**
 * GPA 分析工具（板块内第一个完成迁移的工具，作为其余工具的参考实现）。
 *
 * 迁移原则：**行为与旧版一致，结构比旧版干净**。
 *  - 计算口径逐条对齐 logic/gpa.ts 的注释（含空成绩不计学分这条）；
 *  - 存储走 campus/storage 统一封装，自动兼容旧键 baomi_tools_gpa_v1；
 *  - 首次打开铺示例数据，但明确标出「示例数据」，避免误当成自己的存档。
 *
 * 这是板块的样板件：后续工具照这个结构写（state → 恢复 → 写回 → 渲染），
 * 不要在组件里直接碰 localStorage。
 */

import { useEffect, useMemo, useState } from "react";
import UndoToast from "../../components/UndoToast";
import { computeGpa, parseLegacyGpa, SAMPLE_ROWS } from "../../logic/gpa";
import { CAMPUS_KEYS, LEGACY_KEYS } from "../../storage/keys";
import { readWithMigration, writeJson } from "../../storage";
import type { GpaAlgo, GpaRow } from "../../types";

/** 算法说明文案，与旧版 ALGO_DESC 保持一致（用户已经熟悉这套说法） */
const ALGO_OPTIONS: ReadonlyArray<{ value: GpaAlgo; label: string; desc: string }> = [
  {
    value: "std4",
    label: "标准 4.0",
    desc: "90=4.0、85=3.7、82=3.3、78=3.0、75=2.7、72=2.3、68=2.0、64=1.5、60=1.0，低于 60 记 0。",
  },
  {
    value: "pku",
    label: "北大 4.0",
    desc: "90=4.0、85=3.7、83=3.3、80=3.0、77=2.7、73=2.3、70=2.0、67=1.5、63 与 60 均记 1.0，低于 60 记 0。",
  },
  {
    value: "wavg",
    label: "加权均分",
    desc: "直接用原始成绩按学分加权，不折算绩点。",
  },
];

interface GpaSnapshot {
  algo: GpaAlgo;
  rows: GpaRow[];
  /** 是否仍是首次进入时的示例成绩；旧存档没有该字段时按「用户数据」处理 */
  sample?: boolean;
}

interface DeletedRow {
  row: GpaRow;
  index: number;
  wasSample: boolean;
}

export default function GpaTool() {
  const [rows, setRows] = useState<GpaRow[]>([]);
  const [algo, setAlgo] = useState<GpaAlgo>("std4");
  const [isSample, setIsSample] = useState(false);
  const [deleted, setDeleted] = useState<DeletedRow | null>(null);
  /** 恢复完成前不写回，避免用空数组把用户的存档覆盖掉 */
  const [ready, setReady] = useState(false);

  // 首屏恢复：新键 → 旧键 → 迁移；都没有就铺示例
  //
  // 为什么必须放在 effect 里而不是 useState 惰性初始化：
  // localStorage 在 SSR 阶段不存在，服务端只能渲染空态。若用惰性初始化，
  // 服务端与客户端首帧取值不同，必然触发 hydration 不一致警告（整页重渲染）。
  // 本条规则针对的是「用 effect 派生 state」，这里是「从外部存储同步一次快照」，
  // 属于 React 文档承认的合法例外，故局部关闭该规则。
  /* eslint-disable react-hooks/set-state-in-effect */
  useEffect(() => {
    const restored = readWithMigration<GpaSnapshot>(
      CAMPUS_KEYS.gpa,
      [LEGACY_KEYS.gpa],
      parseLegacyGpa,
    );

    if (restored && restored.rows.length > 0) {
      setRows(restored.rows);
      setAlgo(restored.algo);
      setIsSample(restored.sample === true);
    } else {
      setRows(SAMPLE_ROWS);
      setIsSample(true);
    }
    setReady(true);
  }, []);
  /* eslint-enable react-hooks/set-state-in-effect */

  // 变更即存。ready 为 false 时跳过，防止首帧空数组覆盖存档
  useEffect(() => {
    if (!ready) return;
    writeJson(CAMPUS_KEYS.gpa, { algo, rows, sample: isSample });
  }, [algo, rows, isSample, ready]);

  const summary = useMemo(() => computeGpa(rows, algo), [rows, algo]);
  const activeAlgo = ALGO_OPTIONS.find((item) => item.value === algo) ?? ALGO_OPTIONS[0];

  function updateRow(index: number, patch: Partial<GpaRow>) {
    setIsSample(false);
    setRows((prev) => prev.map((row, i) => (i === index ? { ...row, ...patch } : row)));
  }

  function addRow() {
    setIsSample(false);
    setDeleted(null);
    setRows((prev) => [...prev, { name: "", credit: 0, score: null }]);
  }

  function loadSample() {
    setIsSample(true);
    setDeleted(null);
    setRows(SAMPLE_ROWS);
  }

  function clearSample() {
    setIsSample(false);
    setDeleted(null);
    setRows([]);
  }

  function removeRow(index: number) {
    const target = rows[index];
    if (!target) return;
    setDeleted({ row: target, index, wasSample: isSample });
    setIsSample(false);
    setRows((prev) => prev.filter((_, i) => i !== index));
  }

  function undoDelete() {
    if (!deleted) return;
    setRows((prev) => {
      const next = [...prev];
      next.splice(Math.min(deleted.index, next.length), 0, deleted.row);
      return next;
    });
    setIsSample(deleted.wasSample);
    setDeleted(null);
  }

  /** 数字输入：空串一律落到 null / 0，避免把 NaN 写进存储 */
  function toNumber(text: string): number | null {
    if (text.trim() === "") return null;
    const value = Number.parseFloat(text);
    return Number.isFinite(value) ? value : null;
  }

  return (
    <div id="campus-panel-gpa" role="tabpanel" aria-labelledby="campus-tab-gpa">
      {/* 读数 */}
      <div className="campus-stats" style={{ marginBottom: 12 }}>
        <div className="campus-stat">
          <span className="campus-stat-label">
            {algo === "wavg" ? "加权均分" : "总 GPA"}
          </span>
          <span className="campus-stat-value is-accent">
            {summary.gpa === null ? "—" : summary.gpa.toFixed(2)}
          </span>
        </div>
        <div className="campus-stat">
          <span className="campus-stat-label">加权均分</span>
          <span className="campus-stat-value">
            {summary.weightedAvg === null ? "—" : summary.weightedAvg.toFixed(1)}
          </span>
        </div>
        <div className="campus-stat">
          <span className="campus-stat-label">总学分</span>
          <span className="campus-stat-value">{summary.totalCredits.toFixed(1)}</span>
        </div>
      </div>

      {/* 换算标准 */}
      <div className="campus-card">
        <div className="campus-card-head">
          <h2 className="campus-card-title">绩点换算标准</h2>
        </div>

        <div style={{ display: "flex", flexWrap: "wrap", gap: 10, alignItems: "center" }}>
          <label className="campus-field" style={{ minWidth: 160 }}>
            <span>换算方式</span>
            <select
              className="campus-select"
              value={algo}
              onChange={(event) => setAlgo(event.target.value as GpaAlgo)}
            >
              {ALGO_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </label>
          <p className="campus-card-note" style={{ flex: "1 1 260px", margin: 0 }}>
            {activeAlgo.desc}
          </p>
        </div>
      </div>

      {/* 成绩单 */}
      <div className="campus-card">
        <div className="campus-card-head campus-gpa-head">
          <div className="campus-title-with-badge">
            <h2 className="campus-card-title">我的成绩单</h2>
            {isSample && <span className="campus-data-badge">示例数据</span>}
          </div>
          <div className="campus-head-actions">
            {isSample ? (
              <button type="button" className="campus-btn" onClick={clearSample}>
                清空示例
              </button>
            ) : (
              <button type="button" className="campus-btn" onClick={loadSample}>
                载入示例
              </button>
            )}
            <button type="button" className="campus-btn is-primary" onClick={addRow}>
              添加课程
            </button>
          </div>
        </div>

        {rows.length === 0 ? (
          <p className="campus-empty">
            还没有课程。点「添加课程」手动录入，或「载入示例」先看看效果。
          </p>
        ) : (
          <table className="campus-table" aria-label="我的成绩单">
            <thead>
              <tr>
                <th scope="col">课程</th>
                <th scope="col" style={{ width: 88 }}>
                  学分
                </th>
                <th scope="col" style={{ width: 88 }}>
                  成绩
                </th>
                <th scope="col" style={{ width: 72, textAlign: "center" }}>
                  绩点
                </th>
                <th scope="col" style={{ width: 56 }}>
                  <span className="sr-only">操作</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row, index) => {
                const detail = summary.rows[index];
                return (
                  <tr key={index}>
                    <td data-label="课程">
                      <input
                        className="campus-input"
                        type="text"
                        value={row.name}
                        placeholder="如：高等数学"
                        aria-label={`第 ${index + 1} 门课程名称`}
                        onChange={(event) => updateRow(index, { name: event.target.value })}
                      />
                    </td>
                    <td data-label="学分">
                      <input
                        className="campus-input"
                        type="number"
                        min={0}
                        step={0.5}
                        value={row.credit === 0 ? "" : String(row.credit)}
                        placeholder="3"
                        aria-label={`第 ${index + 1} 门课程学分`}
                        onChange={(event) =>
                          updateRow(index, { credit: toNumber(event.target.value) ?? 0 })
                        }
                      />
                    </td>
                    <td data-label="成绩">
                      <input
                        className="campus-input"
                        type="number"
                        min={0}
                        max={100}
                        step={1}
                        value={row.score === null ? "" : String(row.score)}
                        placeholder="85"
                        aria-label={`第 ${index + 1} 门课程成绩`}
                        onChange={(event) => updateRow(index, { score: toNumber(event.target.value) })}
                      />
                    </td>
                    <td className="is-num" data-label="绩点">
                      {detail?.point == null ? "—" : detail.point.toFixed(1)}
                    </td>
                    <td data-label="操作">
                      <button
                        type="button"
                        className="campus-btn is-danger campus-gpa-del"
                        aria-label={`删除第 ${index + 1} 门课程`}
                        title="删除该行"
                        onClick={() => removeRow(index)}
                      >
                        删
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}

        <p className="campus-card-note" style={{ marginTop: 12 }}>
          {isSample
            ? "当前是示例成绩：改动任意一格，或点「清空示例」，即可开始录入你自己的成绩。"
            : "数据只存在这台设备的浏览器里，不上传、不需要登录。清理浏览器数据会一并清掉。"}
        </p>
      </div>

      {deleted && (
        <UndoToast
          message={`已删除「${deleted.row.name || "未命名课程"}」`}
          onUndo={undoDelete}
          onDismiss={() => setDeleted(null)}
        />
      )}
    </div>
  );
}
