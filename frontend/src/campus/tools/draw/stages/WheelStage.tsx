"use client";

/**
 * 转盘。
 *
 * 扇区按**条目**分，宽度按**份数**算 —— 这是这个盘唯一诚实的画法：
 * 「是 ×1 / 否 ×9」就该画成一个占九成的「否」扇区，让人一眼看出概率。
 * 若按签池逐个画十等份，十个扇区全写「否」又分不开，等于在骗人。
 *
 * 名字怎么排，不是拍脑袋定的，是**按几何算**出来的：
 * 扇区宽就横着写（切向），扇区窄就顺着半径竖着写（径向），
 * 两者都放不下才退到序号 + 盘下对照表。宁可换排法，也不肯让名字凭空消失。
 */

import { useEffect, useMemo, useRef, useState } from "react";
import { poolSize, secureRng } from "../../../logic/draw";
import type { DrawEntry } from "../../../types";
import type { StageProps } from "./types";

const SIZE = 340;
const CX = SIZE / 2;
const CY = SIZE / 2;
const R = 152;

/** 切向排字时文字所在的半径：太靠里扇区太窄，太靠外要顶盘沿 */
const TEXT_R = R * 0.7;

/**
 * 序号写在更靠外的这一圈。
 *
 * 不是因为好看：序号只有一两位数，字高小，外面这一圈更宽，
 * 能在 50 个扇区（每块 7.2°）这种密度下还放下两位数字。
 */
const INDEX_R = R * 0.82;

/** 径向排字时，文字外端离盘沿留这么多，不然会贴着描边 */
const RIM_PAD = 10;

/** 中心毂半径 + 描边 + 喘气，文字不许越过这里往里挤 */
const HUB_EDGE = 34;

/** 中文字宽约等于字号；拉丁字母与数字窄一些，统一按 0.96em 估 */
const CHAR_W = 0.96;

/** 切向：一行字只占弦长的这么多，剩下两成是与邻块之间的空隙 */
const FILL_RATE = 0.86;

/** 径向：字高相对所在半径处扇区宽度的安全倍率（含行高） */
const RADIAL_H = 1.15;

/**
 * 字号上限按**扇区数量**分档。
 *
 * 这是「根据数量调整大小」的第一级：扇区少的时候字可以当主角，
 * 扇区多了就得缩，否则相邻两块的字会首尾相接，读成一串。
 * 第二级再按每块扇区的真实几何压到放得下为止。
 */
const LABEL_BASE_FONT: [number, number][] = [
  [2, 31],
  [3, 28],
  [5, 25],
  [7, 22],
  [10, 19],
  [14, 16],
  [20, 14],
  [30, 12],
  [48, 11],
  [80, 10],
];

/** 比这更小的字就别写了 —— 写上去只是几个糊在一起的墨点 */
const LABEL_MIN_FONT = 10;

/** 序号能小一些：数字比汉字好认，且只有一两位 */
const INDEX_MIN_FONT = 8.5;

const PALETTE_SIZE = 6;

/** 数字的宽高比：比汉字窄，算序号字号时用 */
const DIGIT_W = 0.62;

/*
 * 转动时序。
 *
 * 抽第一个要多转四圈 —— 一圈看不出「转了好多下」，像直接跳过去的。
 * 后面几圈递减：抽 5 个人时每个都转两秒半，光等就十几秒，用户会以为卡住了。
 * 单独拎出来是因为这几个数最需要按手感调，散在闭包里改一处就要翻半天。
 */
const SPIN_MS_FIRST = 2500;
const SPIN_MS_NEXT = 1100;
/** 每多抽一个，比上一个少转这么多 */
const SPIN_MS_DECAY = 90;
/** 但不少于这个：再快就看不出「在转」了 */
const SPIN_MS_FLOOR = 700;

/** 两次转动之间的间隔，给扇区高亮留一拍 */
const SPIN_GAP_MS = 60;

/** 盘停稳后再交给主壳显示结果，不然结果比盘先到，像猜的 */
const STOP_HOLD_MS = 120;

interface Sector {
  entry: DrawEntry;
  /** 起始角（度），从 12 点顺时针量 */
  start: number;
  sweep: number;
}

type LabelMode = "tangent" | "radial" | "index";

interface SectorLabel {
  /** 画在扇区上的字：名字，或序号 */
  text: string;
  font: number;
  mode: LabelMode;
  /** 扇区的序号（从 1 起），index 模式下盘下照它列对照 */
  order: number;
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

/**
 * 半径 r 处、这块扇区有多宽。
 *
 * 超过半圆的扇区一律按半圆算。原因是 `sin(半角)` 在 180° 之后会掉头变小：
 * 一个占 354° 的扇区会被算成只有 11px 宽的一条线，
 * 但它实际上几乎占了整圈。文字是直的，最长也就到直径 2r，所以封顶在 2r。
 */
function chordAt(sweep: number, radius: number): number {
  const capped = Math.min(sweep, 180);
  return 2 * radius * Math.sin((capped * Math.PI) / 360);
}

function baseFont(sectorCount: number): number {
  for (const [max, size] of LABEL_BASE_FONT) {
    if (sectorCount <= max) return size;
  }
  return LABEL_BASE_FONT[LABEL_BASE_FONT.length - 1][1];
}

/**
 * 横排（切向）：字沿弧走，吃的是**弦长**。
 *
 * 别搞反方向：上一版拿弦长去卡「字长」是对的，
 * 但把「字高」忘了 —— 字高超过扇区宽度时，上沿会压到邻块。
 */
function tangentFont(label: string, sweep: number, base: number): number {
  const chord = chordAt(sweep, TEXT_R);
  return Math.min(base, (chord * FILL_RATE) / (label.length * CHAR_W), chord * 0.9);
}

/**
 * 竖排（径向）：字顺着半径从内往外走。
 *
 * 窄扇区上唯一的出路：切向只吃「弦长」（10° 的扇区才 18px），
 * 径向吃的是「从毂到盘沿」这 100 多像素，字长宽裕得多，
 * 只受弦长约束**字高**。
 *
 * 两式联立（r0 为字的最内端，那里扇区最窄）：
 *   字高：2·r0·sin(半角) ≥ font·RADIAL_H
 *   字长：len·font·CHAR_W ≤ (R − RIM_PAD) − r0
 *   ⇒ font ≤ (R − RIM_PAD) / (k + len·CHAR_W)，k = RADIAL_H / (2·sin(半角))
 */
function radialFont(label: string, sweep: number, base: number): number {
  const k = RADIAL_H / (2 * Math.sin((sweep * Math.PI) / 360));
  const span = R - RIM_PAD;
  return Math.min(
    base,
    // 字少的时候 r0 会小于中心毂，实际起点被顶到 HUB_EDGE，能用的长度就少了这一段。
    // 少了这条，十个字的长名字会从盘沿外面长出去。
    (span - HUB_EDGE) / (label.length * CHAR_W),
    span / (k + label.length * CHAR_W),
  );
}

/**
 * 整盘用哪种排法。
 *
 * 必须**整盘统一**：十二个扇区里两字的横排、四字的竖排，看着像没对齐的标签墙。
 * 判据取「最窄扇区 + 最长名字」这个最坏组合 —— 保守估计不会漏。
 *
 * 1.15 这个门槛的意思是「横排能读就别竖排」：竖排要歪着头看，
 * 只有横排真的挤到放不下（或者明显吃亏）时才换。
 */
function chooseMode(sectors: Sector[], base: number): "tangent" | "radial" {
  const narrow = Math.min(...sectors.map((sector) => sector.sweep));
  const longest = Math.max(...sectors.map((sector) => sector.entry.label.length));
  const probe = "字".repeat(longest);
  const radial = radialFont(probe, narrow, base);
  const tangent = tangentFont(probe, narrow, base);
  return radial > tangent * 1.15 ? "radial" : "tangent";
}

/** 一块扇区上写什么、多大、怎么排 */
function layoutSector(
  sector: Sector,
  order: number,
  base: number,
  preferred: "tangent" | "radial",
): SectorLabel | null {
  const label = sector.entry.label;
  const tangent = tangentFont(label, sector.sweep, base);
  const radial = radialFont(label, sector.sweep, base);

  const first = preferred === "radial" ? radial : tangent;
  const second = preferred === "radial" ? tangent : radial;
  const secondMode: LabelMode = preferred === "radial" ? "tangent" : "radial";

  if (first >= LABEL_MIN_FONT) {
    /*
     * 一般跟着整盘的排法走，但**悬殊时允许单块例外**。
     *
     * 「是 ×1 / 否 ×59」尤其典型：整盘被判成竖排是为了照顾那根细条，
     * 结果那个占 354° 的大扇区也只拿到 12px —— 它横排明明有 31px。
     * 倍数差到 1.6 倍才换，普通盘（差个一两成）仍然整盘一致。
     */
    if (second >= first * 1.6) return { text: label, font: second, mode: secondMode, order };
    return { text: label, font: first, mode: preferred, order };
  }

  // 整盘选的排法放不下，换另一种试试
  if (second >= LABEL_MIN_FONT) return { text: label, font: second, mode: secondMode, order };

  // 名字真的放不下 → 换成序号。这块至少要看得出「存在、占多少」
  const digits = String(order).length;
  const font = Math.min(base, (chordAt(sector.sweep, INDEX_R) * 0.82) / (digits * DIGIT_W));
  if (font < INDEX_MIN_FONT) return null;
  return { text: String(order), font, mode: "index", order };
}

export default function WheelStage({ entries, picks, playing, onSettled }: StageProps) {
  const [rotation, setRotation] = useState(0);
  const [spinMs, setSpinMs] = useState(0);
  const [stopped, setStopped] = useState(0);
  /** 上一次渲染时的名单指纹，用来判断「名单换了」 */
  const [seenKey, setSeenKey] = useState(entries.map((entry) => `${entry.id}:${entry.count}`).join("|"));

  const rotRef = useRef(0);
  const total = poolSize(entries);

  /**
   * 名单变了就把盘转回正位。
   *
   * 不清的话，上一轮停在 137° 的盘会原样留着：换了名单再看，
   * 扇区从半路开始编号、左半边的字看着像倒着的 —— 像页面坏了。
   * 停下来的那个角度只对**上一轮的赢家**有意义，名单一换就作废。
   *
   * 用「渲染期按 props 调整 state」而不是 useEffect：在 effect 里同步 setState
   * 会多渲染一轮（react-hooks 的 set-state-in-effect 直接报错），而这里本来就该
   * 在同一次渲染里定下来，不该先按旧角度画一帧再跳回来。
   */
  const entriesKey = entries.map((entry) => `${entry.id}:${entry.count}`).join("|");
  if (seenKey !== entriesKey) {
    setSeenKey(entriesKey);
    setRotation(0);
    setStopped(0);
  }

  // rotRef 只用来「记住上一圈停在哪」给下一次转动接力，不能在渲染期写，
  // 就跟着 rotation 同步一下（effect 里写 ref 是允许的）
  useEffect(() => {
    rotRef.current = rotation;
  }, [rotation]);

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

      const duration =
        index === 0 ? SPIN_MS_FIRST : Math.max(SPIN_MS_FLOOR, SPIN_MS_NEXT - index * SPIN_MS_DECAY);
      const target = rot;
      const settleAt = index + 1;

      timers.push(
        setTimeout(() => {
          setSpinMs(duration);
          setRotation(target);
          rotRef.current = target;
        }, elapsed),
      );

      elapsed += duration + SPIN_GAP_MS;
      timers.push(setTimeout(() => setStopped(settleAt), elapsed));
    });

    timers.push(setTimeout(() => onSettled(), elapsed + STOP_HOLD_MS));
    return () => {
      for (const timer of timers) clearTimeout(timer);
    };
  }, [playing, picks, sectors, onSettled]);

  const base = baseFont(sectors.length || 1);
  const mode = useMemo(
    () => (sectors.length > 0 ? chooseMode(sectors, base) : "tangent"),
    [sectors, base],
  );

  const labels = useMemo<SectorLabel[]>(
    () =>
      sectors
        .map((sector, index) => layoutSector(sector, index + 1, base, mode))
        .filter((item): item is SectorLabel => item !== null),
    [sectors, base, mode],
  );

  // 被降级成序号的扇区要在盘下给出「序号 → 名字」，否则盘上的数字等于没说
  const legend = labels.filter((label) => label.mode === "index");
  const byOrder = new Map(labels.map((label) => [label.order, label]));
  const blanks = sectors.length - labels.length;

  if (sectors.length === 0) {
    return <div className="campus-draw-stage-empty">先加至少一个签条，转盘才有得转。</div>;
  }

  const hitIds = new Set(picks.slice(0, stopped).map((ticket) => ticket.entryId));

  return (
    <div className="campus-draw-wheel-wrap">
      <svg
        className={`campus-draw-wheel${stopped > 0 ? " has-hit" : ""}`}
        viewBox={`0 0 ${SIZE} ${SIZE}`}
        role="img"
        aria-label={`转盘，共 ${total} 根签、${sectors.length} 个扇区`}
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
            const label = byOrder.get(index + 1);
            return (
              <g key={sector.entry.id} className={hitIds.has(sector.entry.id) ? "is-hit" : undefined}>
                <path
                  d={sectorPath(sector.start, sector.sweep)}
                  fill={`var(--draw-wheel-${(index % PALETTE_SIZE) + 1})`}
                  stroke="var(--draw-wheel-line)"
                  strokeWidth={1.5}
                />
                {label !== undefined && <SectorText label={label} mid={mid} />}
              </g>
            );
          })}
        </g>

        <circle cx={CX} cy={CY} r={26} className="campus-draw-wheel-hub" />
        {/*
         * 指针画在盘**外面**，只让尖端探进 2px。
         *
         * 压在盘沿上会盖住最外圈那 24px —— 「是 ×1 / 否 ×59」这种偏斜的盘，
         * 细条上的字正好落在那一圈，被戳掉一半。指针在盘外照样指得准，
         * 而且不跟任何扇区抢地方。
         *
         * 画在旋转组之后：它不跟着转。
         */}
        <path
          d={`M ${CX} ${CY - R + 2} L ${CX - 11} ${CY - R - 16} L ${CX + 11} ${CY - R - 16} Z`}
          className="campus-draw-wheel-pin"
        />
      </svg>

      {legend.length > 0 && (
        <ol className="campus-draw-wheel-legend">
          {legend.map((item) => (
            <li key={item.order}>
              <b>{item.order}</b>
              <span>{sectors[item.order - 1]?.entry.label}</span>
            </li>
          ))}
        </ol>
      )}

      <p className="campus-draw-stage-note">
        {`共 ${total} 根签，${sectors.length} 个扇区；指针停在哪个扇区，抽中的就是哪个签条。`}
        {legend.length > 0 && " 扇区太窄的用编号标出，名字见上表。"}
        {blanks > 0 && ` 另有 ${blanks} 块窄到写不下编号 —— 换「滚动」玩法能逐个看全。`}
      </p>
    </div>
  );
}

/**
 * 扇区上的那一行字。
 *
 * 三种排法共用同一个组件，是因为它们只在「怎么转、从哪端对齐」上不同，
 * 字号与内容都已经算好了；拆成三个组件反而要重复一遍定位逻辑。
 */
function SectorText({ label, mid }: { label: SectorLabel; mid: number }) {
  const common = {
    className: "campus-draw-wheel-text",
    style: { fontSize: `${label.font.toFixed(1)}px` },
    textAnchor: "middle" as const,
    dominantBaseline: "central" as const,
  };

  if (label.mode === "tangent") {
    const point = polar(mid, TEXT_R);
    // 左半边把字翻过来，否则要歪着头读
    const flip = mid > 90 && mid < 270;
    return (
      <text
        {...common}
        x={point.x}
        y={point.y}
        transform={`rotate(${flip ? mid + 180 : mid} ${point.x.toFixed(2)} ${point.y.toFixed(2)})`}
      >
        {label.text}
      </text>
    );
  }

  if (label.mode === "index") {
    const point = polar(mid, INDEX_R);
    const flip = mid > 90 && mid < 270;
    return (
      <text
        {...common}
        x={point.x}
        y={point.y}
        transform={`rotate(${flip ? mid + 180 : mid} ${point.x.toFixed(2)} ${point.y.toFixed(2)})`}
      >
        {label.text}
      </text>
    );
  }

  /*
   * 径向：文字沿半径躺下。
   *
   * 定位点必须落在**半径线上**，所以用 polar 直接算锚点坐标，再绕锚点旋转。
   * 换成 rotate(角) + translate(半径) 也能写，但那是相对旋转后的坐标系平移，
   * 左半边一旦角度差 180°，字会整块跑到对面的扇区去 —— 上一版就是这么错的。
   *
   * **按 180° 分界，不是按左右半圆分**：
   * 上半圈（0–180°）锚点在内端、朝外写（mid − 90）；下半圈（180–360°）锚点在外端、
   * 朝里写（mid + 90）。这样字头永远朝上的分量（sin 项）为正，不会出现要倒过来读的块。
   * 按「左半圆 90–270°」分界时，100°–180° 与 270°–350° 这两段会整个倒过来 ——
   * 上一版就是这样，十点、十一点方向的字是反的。
   */
  const textW = label.text.length * label.font * CHAR_W;
  const rEnd = R - RIM_PAD;
  const rStart = Math.max(HUB_EDGE, rEnd - textW);
  const outward = mid <= 180;
  const anchor = polar(mid, outward ? rStart : rEnd);

  return (
    <text
      {...common}
      x={anchor.x}
      y={anchor.y}
      transform={`rotate(${(outward ? mid - 90 : mid + 90).toFixed(2)} ${anchor.x.toFixed(2)} ${anchor.y.toFixed(2)})`}
      textAnchor="start"
    >
      {label.text}
    </text>
  );
}
