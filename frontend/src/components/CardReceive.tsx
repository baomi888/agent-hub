"use client";

/**
 * 收卡动画 · S1 看芒种计划
 *
 * 这是**原版开机动画**，按 docs/design/cards-rank-2026-12-01/receive.html
 * 的时间轴 1:1 搬过来，不是此前那个「点一下翻个面」的假动画。
 *
 * 完整编排（2.75s，和设计稿逐帧对齐）：
 *   0.00s  veil     压暗 + 毛玻璃铺满全屏
 *   0.12s  heroIn   主角卡从下方升起、放大、转正
 *   0.60s  sweep    一道金光横扫过卡面
 *   0.78s  flip     卡牌翻转一圈（0→180 停→360）
 *   1.36s  spark    八向火花迸射
 *   1.38s  gotIn    中央文字「获得 金穗」淡入
 *   1.50s  heroPulse 轻微鼓动
 *   1.82s  gotOut   文字淡出
 *   1.90s  heroFly  卡片缩成一点飞向左下（飞进卡包）
 *   2.12s  slotRing 卡包空格位的闪光环
 *   2.16s  slotFill 卡面落位
 *   2.75s  整体淡出、卸载
 *
 * 为什么不直接用 CSS 一条 animation 串起来：不同段的 easing 各不相同，
 * 而且中间要「停一下再继续」。用多个 animation 按 delay 并联才是设计稿的做法，
 * 这里照抄它的写法。
 */

import { useEffect, useRef, useState } from "react";

import BadgeCard from "./BadgeCard";

/** 全程时长，和设计稿的 2.75s 一致 */
export const RECEIVE_DURATION = 2750;

interface Props {
  /** 卡牌 code（gold / silver / green / zhi / admin） */
  code: string;
  /** 卡牌名，比如「金穗」 */
  name: string;
  /** 播完回调 */
  onDone?: () => void;
}

export default function CardReceive({ code, name, onDone }: Props) {
  const [gone, setGone] = useState(false);
  /** 是否进入「已佩戴」收尾段（主体 2.75s 之后） */
  const [done, setDone] = useState(false);

  // ★ onDone 是父组件传进来的内联箭头函数，每次渲染都是新引用。
  //   直接放进 useEffect 依赖里，会让计时器被反复重置，
  //   收尾段永远到不了 —— 之前「已佩戴」一直不出现就是这个原因。
  //   用 ref 存住最新回调，effect 只依赖一个稳定的空数组。
  const onDoneRef = useRef(onDone);
  onDoneRef.current = onDone;

  useEffect(() => {
    // 尊重系统「减少动态效果」：直接跳过，不要让人难受
    const reduce = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    if (reduce) {
      onDoneRef.current?.();
      setGone(true);
      return;
    }
    // 主体动画跑完 → 切到「已佩戴」收尾
    const t1 = window.setTimeout(() => setDone(true), RECEIVE_DURATION);
    // 收尾再停 1.1s 才卸载，让人看清"戴上了"
    const t2 = window.setTimeout(() => {
      setGone(true);
      onDoneRef.current?.();
    }, RECEIVE_DURATION + 1100);
    return () => {
      window.clearTimeout(t1);
      window.clearTimeout(t2);
    };
  }, []);

  if (gone) return null;

  return (
    <div className="cr-stage" role="dialog" aria-label={`已佩戴${name}`}>
      <div className="cr-veil" />

      {/* 收尾段：卡片飞走之后，屏幕上方浮出一条「已佩戴」。
             独立动画，不进卡面区域，不遮挡刚戴上的身份牌。 */}
      {done && (
        <div className="cr-worn">
          <div className="cr-worn-pill">
            <span className="cr-worn-seal">
              <svg
                width="15" height="15" viewBox="0 0 24 24" fill="none"
                stroke="currentColor" strokeWidth="3"
                strokeLinecap="round" strokeLinejoin="round"
                aria-hidden="true"
              >
                <path d="M20 6 9 17l-5-5" />
              </svg>
            </span>
            <span className="cr-worn-t">已佩戴</span>
          </div>
          <div className="cr-worn-s">{name}</div>
        </div>
      )}

      {/* 主体：升卡 → 翻牌 → 扫光 → 火花 → 飞走 */}
      {!done && (
        <>
          <div className="cr-hero">
            <div className="cr-flip">
          {/* 正面 */}
          <div className="cr-face cr-front">
            <BadgeCard code={code} width={250} />
            <div className="cr-sheen" />
          </div>
          {/* 背面：翻到 180° 时看到的真卡背（金纹格 + 圆环 + 竖排知穗） */}
          <div className="cr-face cr-back">
            <div className="cr-back-inner">
              <div className="cr-back-logo">
                <div className="cr-back-ring">
                  <svg
                    width="26" height="26" viewBox="0 0 24 24" fill="none"
                    stroke="currentColor" strokeWidth="1.6"
                    strokeLinecap="round" strokeLinejoin="round"
                    aria-hidden="true"
                  >
                    <path d="M2 22L16 8" />
                    <path d="M20 2h2v2a4 4 0 0 1-4 4h-2V6a4 4 0 0 1 4-4" />
                  </svg>
                </div>
                <span>知穗</span>
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* 光晕 + 火花 */}
      <div className="cr-halo" />
      <div className="cr-spark">
        <i /><i /><i /><i /><i /><i /><i /><i />
      </div>

      {/* 中央文字 */}
          <div className="cr-got">
            <div className="cr-got-t">
              获得 <b>{name}</b>
            </div>
            <div className="cr-got-s">永久身份牌 · 不回收</div>
          </div>
        </>
      )}
    </div>
  );
}