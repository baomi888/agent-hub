"use client";

/**
 * 群抽签。
 *
 * 三件事决定了这版和旧版不一样：
 *
 * 1. **签条而不是文档**。旧版一个 8 行 textarea，空白占半屏、改一个人得在文本里找。
 *    现在一格一个，点角标就能改份数。
 * 2. **份数**。「抽组长」是 10 个人里 1 个「是」9 个「否」，写一次 `否 ×9` 就够。
 * 3. **词是中性**的。抽奖、抽组长、小组分活、宿舍值日都用它，
 *    所以「开奖 / 中签」换成「抽取 / 抽中」，抽完也没有"你被否了"这种话。
 *
 * 名单默认记住（`否 ×9` 重配一次成本太高），但给了开关和一键清空 ——
 * 想留就留，想清就清。
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  DRAW_STAGES,
  MAX_DRAW_NEED,
  drawTickets,
  emptyDrawState,
  normalizeDrawState,
  poolSize,
  tally,
} from "../../logic/draw";
import { readJson, removeJson, writeJson } from "../../storage";
import { CAMPUS_KEYS } from "../../storage/keys";
import type { DrawState, DrawStage, Ticket } from "../../types";
import EntryBoard from "./EntryBoard";
import ResultBoard from "./ResultBoard";
import StageView from "./StageView";
import type { Phase } from "./StageView";

/** 清空的二次确认多久后自动撤回 */
const CONFIRM_MS = 4000;

export default function DrawTool() {
  const [state, setState] = useState<DrawState>(emptyDrawState);
  const [ready, setReady] = useState(false);
  const [picks, setPicks] = useState<Ticket[] | null>(null);
  const [phase, setPhase] = useState<Phase>("idle");
  const [run, setRun] = useState(0);
  const [confirming, setConfirming] = useState(false);

  // 存档只在挂载后读：首屏若直接用 localStorage 渲染，服务端和客户端会不一致。
  // 这条规则在年历表那边同样豁免过 —— 读本地存档本来就必须是「先渲染空、再补上」。
  /* eslint-disable react-hooks/set-state-in-effect */
  useEffect(() => {
    setState(normalizeDrawState(readJson(CAMPUS_KEYS.draw)));
    setReady(true);
  }, []);
  /* eslint-enable react-hooks/set-state-in-effect */

  useEffect(() => {
    if (!ready) return;
    if (state.remember) writeJson(CAMPUS_KEYS.draw, state);
    else removeJson(CAMPUS_KEYS.draw);
  }, [state, ready]);

  const total = poolSize(state.entries);
  const wanted = Math.min(state.need, total);

  useEffect(() => {
    if (!confirming) return;
    const timer = setTimeout(() => setConfirming(false), CONFIRM_MS);
    return () => clearTimeout(timer);
  }, [confirming]);

  /**
   * 改设置。
   *
   * 名单 / 数量 / 玩法一变，上一轮结果就不成立了，在这里一并撤掉 ——
   * 另起一个 effect 去监听要慢一拍，用户会看到"名单都改了、结果还挂在那儿"。
   */
  const patch = useCallback((next: Partial<DrawState>) => {
    setState((prev) => ({ ...prev, ...next }));
    if ("entries" in next || "need" in next || "stage" in next) {
      setPicks(null);
      setPhase("idle");
    }
  }, []);

  const startDraw = useCallback(() => {
    if (total === 0) return;
    setPicks(drawTickets(state.entries, wanted));
    setPhase("playing");
    setRun((value) => value + 1);
  }, [state.entries, wanted, total]);

  const handleSettled = useCallback(() => setPhase("done"), []);

  const lines = useMemo(() => (picks === null ? [] : tally(picks)), [picks]);

  function clearAll() {
    if (!confirming) {
      setConfirming(true);
      return;
    }
    setState({ ...emptyDrawState(), stage: state.stage });
    setPicks(null);
    setPhase("idle");
    setConfirming(false);
  }

  function stepNeed(delta: number) {
    const next = Math.min(MAX_DRAW_NEED, Math.max(1, state.need + delta));
    patch({ need: next });
  }

  return (
    <div id="campus-panel-draw" role="tabpanel" aria-labelledby="campus-tab-draw">
      <div className="campus-card">
        <div className="campus-draw-setup">
          <label className="campus-field campus-draw-title">
            <span>这次抽什么</span>
            <input
              className="campus-input"
              type="text"
              value={state.title}
              placeholder="写一句用途，可以留空"
              onChange={(event) => patch({ title: event.target.value })}
            />
          </label>

          <div className="campus-draw-need">
            <span className="campus-draw-need-label">抽几个</span>
            <div className="campus-draw-stepper">
              <button
                type="button"
                aria-label="少抽一个"
                onClick={() => stepNeed(-1)}
                disabled={state.need <= 1}
              >
                −
              </button>
              <b>{state.need}</b>
              <button
                type="button"
                aria-label="多抽一个"
                onClick={() => stepNeed(1)}
                disabled={state.need >= MAX_DRAW_NEED}
              >
                +
              </button>
            </div>
          </div>
        </div>

        <div className="campus-draw-stages" role="group" aria-label="抽签玩法">
          {DRAW_STAGES.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`campus-draw-stage-btn${state.stage === item.id ? " is-on" : ""}`}
              aria-pressed={state.stage === item.id}
              title={item.hint}
              onClick={() => patch({ stage: item.id as DrawStage })}
            >
              {item.label}
            </button>
          ))}
        </div>
      </div>

      <div className="campus-card">
        <div className="campus-card-head">
          <h2 className="campus-card-title">签条</h2>
          <span className="campus-card-note">
            {state.entries.length} 项 · 共 {total} 根签
            {total > 0 && wanted < state.need ? `（池里只有 ${total} 根，只能抽这么多）` : ""}
          </span>
        </div>

        <EntryBoard entries={state.entries} onChange={(entries) => patch({ entries })} />

        <div className="campus-draw-foot">
          <label className="campus-draw-remember">
            <input
              type="checkbox"
              checked={state.remember}
              onChange={(event) => patch({ remember: event.target.checked })}
            />
            记住这份名单
            <span>存在这台设备上，下次打开还在</span>
          </label>
          <button
            type="button"
            className={`campus-btn campus-draw-clear${confirming ? " is-danger" : ""}`}
            onClick={clearAll}
            disabled={state.entries.length === 0 && state.title === ""}
          >
            {confirming ? "确定清空？" : "清空"}
          </button>
        </div>
      </div>

      <div className="campus-card">
        <div className="campus-card-head">
          <h2 className="campus-card-title">{state.title.trim() === "" ? "抽签" : state.title.trim()}</h2>
          <span className="campus-card-note">
            共 {total} 根签 · 抽 {wanted} 个
          </span>
        </div>

        <StageView
          key={run}
          stage={state.stage}
          entries={state.entries}
          picks={picks ?? []}
          need={state.need}
          phase={phase}
          onSettled={handleSettled}
        />

        <div className="campus-draw-actions">
          <button
            type="button"
            className="campus-btn is-primary campus-draw-go"
            onClick={startDraw}
            disabled={total === 0 || phase === "playing"}
          >
            {phase === "playing" ? "抽取中…" : picks === null ? "开始抽取" : "再抽一次"}
          </button>
          {phase === "done" && (
            <p className="campus-draw-tip">
              结果是本机现场算的，用的是浏览器的加密随机源，没有预设、没有权重。
            </p>
          )}
        </div>
      </div>

      {phase === "done" && picks !== null && (
        <ResultBoard lines={lines} entries={state.entries} total={total} />
      )}
    </div>
  );
}
