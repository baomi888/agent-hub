/**
 * 抽签舞台的公共约定。
 *
 * 四种玩法共用一套「结果先算好、动画只是演一遍」的流程：
 * 主壳点按钮时就把 `picks` 定下来，舞台拿到的永远是一个已经确定的结果，
 * 动画只负责把它演出来。反过来（边转边抽）会出现「指针停在这里、
 * 结果却是另一个人」这种当场翻车的场面。
 */

import type { DrawEntry, Ticket } from "../../../types";

export interface StageProps {
  /** 全部签条（转盘要按份数算扇区，滚动要取名字带） */
  entries: DrawEntry[];
  /** 已经抽好的结果，顺序即抽中顺序 */
  picks: Ticket[];
  /** 是否正在播放；由主壳控制，用于重播 */
  playing: boolean;
  /** 动画播完时调用一次，主壳据此切换到「已出结果」 */
  onSettled: () => void;
}

/** 每根签的视觉高度（px），滚动玩法里列表与容器的行高必须对得上 */
export const REEL_LINE_HEIGHT = 76;
