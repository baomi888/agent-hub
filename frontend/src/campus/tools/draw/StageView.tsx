"use client";

/**
 * 舞台分发。
 *
 * 四种玩法共用一个外壳：同一份 `picks`、同一个 `playing` 开关。
 *
 * 换玩法时主壳会把上一轮结果撤掉 —— 不是懒，是**不能说谎**：
 * 新舞台没有播过动画，却直接摆出三个人，旁人会以为是"换个样子重抽了一次"，
 * 而实际结果并没有变。宁可让用户重新点一次「开始抽取」。
 */

import type { DrawEntry, DrawStage, Ticket } from "../../types";
import CardStage, { CARD_LIMIT } from "./stages/CardStage";
import RollerStage, { ROLLER_LIMIT } from "./stages/RollerStage";
import TubeStage from "./stages/TubeStage";
import WheelStage from "./stages/WheelStage";

export type Phase = "idle" | "playing" | "done";

interface Props {
  stage: DrawStage;
  entries: DrawEntry[];
  picks: Ticket[];
  /** 本次要抽几个，只用来给「这个玩法适合几个人」的提示 */
  need: number;
  phase: Phase;
  onSettled: () => void;
}

/** 转盘抽超过这个数会连转好几轮，太慢 */
const WHEEL_COMFORT = 5;

function tipsFor(stage: DrawStage, need: number): string {
  if (stage === "wheel" && need > WHEEL_COMFORT) {
    return `转盘一次转一个，抽 ${need} 个要连转 ${need} 轮；人多用「滚动」快得多。`;
  }
  if (stage === "card" && need > CARD_LIMIT) {
    return `翻卡最多翻 ${CARD_LIMIT} 张，这次只翻前 ${CARD_LIMIT} 个；想看全部用「滚动」。`;
  }
  if (stage === "roller" && need > ROLLER_LIMIT) {
    return `滚动一次开 ${ROLLER_LIMIT} 条带子，其余的会在下面结果里一起列出来。`;
  }
  if (stage === "tube" && need > 6) {
    return "签筒一次抽出多根时会并排显示，抽太多会挤；人多用「滚动」。";
  }
  return "";
}

export default function StageView({ stage, entries, picks, need, phase, onSettled }: Props) {
  const playing = phase === "playing";
  const tip = tipsFor(stage, need);

  return (
    <div className="campus-draw-stage">
      {stage === "wheel" && (
        <WheelStage entries={entries} picks={picks} playing={playing} onSettled={onSettled} />
      )}
      {stage === "card" && (
        <CardStage entries={entries} picks={picks} playing={playing} onSettled={onSettled} />
      )}
      {stage === "roller" && (
        <RollerStage entries={entries} picks={picks} playing={playing} onSettled={onSettled} />
      )}
      {stage === "tube" && (
        <TubeStage entries={entries} picks={picks} playing={playing} onSettled={onSettled} />
      )}

      {tip !== "" && phase === "idle" && <p className="campus-draw-tip">{tip}</p>}
    </div>
  );
}
