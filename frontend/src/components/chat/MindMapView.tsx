/**
 * 思维导图渲染（2026-12-03）
 *
 * 为什么不用 markmap / mind-elixir：
 *   本机与服务器都装不了新 npm 包（网络受限），而且 markmap 依赖 d3-zoom、
 *   mind-elixir 要额外 CSS 注入，在我们这个已经很大的包里都是新增负担。
 *   这里用**纯 SVG 自绘**：零依赖、矢量、任意分辨率下载都不糊。
 *
 * 为什么不直接让模型吐 Mermaid：
 *   流式下半截 Mermaid 必然渲染报错；而且它不受我们控制，语法一错整块白屏。
 *   后端只给结构化树（core/mindmap.py 已做深度/节点数/空节点校验），
 *   渲染层只是"画出来"，不承担容错判断。
 *
 * 下载（对齐豆包的使用习惯）：
 *   - PNG：把 SVG 序列化 → Image → canvas → toBlob。2 倍图，手机上看也清楚。
 *     注意 SVG 里**只能用内联样式和系统字体栈**，不能用外部 CSS 或 web font，
 *     否则 canvas 会因为跨域/字体未加载画成空白（踩过）。
 *   - SVG：直接序列化下载，适合再去 PPT/文档里二次编辑。
 */

"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  MAP_BG,
  MAP_LINE,
  ROOT_COLOR,
  colorOf,
  resolveOrientation,
} from "./mindmapTheme";

export interface MapNode {
  text: string;
  children?: MapNode[];
}

interface Props {
  /** 用户选的比例（C2 询问产生的），「9:16」走竖版；null=还没选 */
  aspect?: string | null;
  tree: MapNode;
  /** 下载文件名前缀，一般用会话标题 */
  fileName?: string;
}

// ---- 版式常量（单位 px，最终会乘 scale 输出）----
const ROW_H = 40;
const GAP_Y = 12;
const GAP_X = 56;
const PAD = 32;
const FONT = "'Microsoft YaHei','PingFang SC','Hiragino Sans GB',sans-serif";

/** 粗估节点宽度（仅作首帧占位；真正用 canvas 实测见 measureReal） */
function estimate(text: string): number {
  let w = 0;
  for (const ch of text) {
    w += /[\u4e00-\u9fa5\u3000-\u303f\uff00-\uffef]/.test(ch) ? 15 : 8.6;
  }
  return Math.max(96, Math.min(360, Math.ceil(w) + 28));
}

/**
 * 用 canvas 实测一串文字在指定字号下的真实宽度。
 *
 * 为什么必须实测：第一版按字数估算（中文 15px、英文 8.4px）来算画布总宽，
 * 结果 `r(A) = r(A|b) < n 无穷多解` 这种中英混排的实际渲染比估算宽，
 * 最右一列被容器裁掉一截（本地预览截图抓到的）。
 * 估算宽度不等于真实渲染宽度，画布尺寸必须以后者为准。
 */
let _mctx: CanvasRenderingContext2D | null | undefined;
function measureReal(text: string, fontSize: number, weight: number): number {
  if (_mctx === undefined) {
    // SSR / Node 里没有 document：直接退回估算，不能抛。
    // 服务端渲染出的首帧宽度可能略窄，客户端 hydrate 后会立刻按实测重排。
    if (typeof document === "undefined") {
      _mctx = null;
    } else {
      try {
        _mctx = document.createElement("canvas").getContext("2d");
      } catch {
        _mctx = null;
      }
    }
  }
  if (!_mctx) return estimate(text);
  _mctx.font = `${weight} ${fontSize}px ${FONT}`;
  const w = _mctx.measureText(text).width;
  // 左右各 14px 内边距 + 2px 余量
  return Math.max(96, Math.min(360, Math.ceil(w) + 30));
}

/** 节点字号/字重：SVG 渲染与宽度实测必须同源，否则宽度又对不上 */
function styleOf(depth: number) {
  return {
    fontSize: depth === 0 ? 15 : depth === 1 ? 13.5 : 13,
    weight: depth <= 1 ? 700 : 400,
  };
}

interface Placed {
  node: MapNode;
  depth: number;
  x: number;
  y: number;
  w: number;
  collapsed: boolean;
  /** 这一节点下所有可见叶子数，用来算纵向占位 */
  hidden: boolean;
  /** 所属一级分支序号（根=-1）：决定整条分支用哪一套颜色（2026-12-03） */
  branch: number;
}

function flatten(
  root: MapNode,
  collapsed: Set<string>,
  path = "",
): { placed: Placed[]; edges: [Placed, Placed][]; nextY: number } {
  const placed: Placed[] = [];
  const edges: [Placed, Placed][] = [];
  let y = PAD;

  const walk = (node: MapNode, depth: number, key: string, branch: number): Placed => {
    const isCollapsed = collapsed.has(key);
    const kids = isCollapsed ? [] : node.children ?? [];
    const st = styleOf(depth);
    const item: Placed = {
      node,
      depth,
      // x 先占位，整棵树布局完再按"每列最宽"重排（见下方 realign）
      x: depth * (260 + GAP_X),
      y: 0,
      // 宽度用 canvas 实测，不用字数估算：估算偏窄会把最右一列裁掉
      w: measureReal(node.text, st.fontSize, st.weight),
      collapsed: isCollapsed,
      hidden: false,
      branch,
    };
    placed.push(item);

    if (kids.length === 0) {
      item.y = y + ROW_H / 2;
      y += ROW_H + GAP_Y;
      return item;
    }
    // 分支色分配（2026-12-03 修：原来只给一级分支染色，实测整张图只出现 2 种颜色）
    //   一级只有 2 个 → 全图 2 色，二级的"三大特性/类与对象/属性分类"
    //   挤成同一个颜色，用户说的"分不清"就是这个。
    //   现在：一级按序号取色，二级再错开序号，更深层继承二级色 ——
    //   同一大块的子孙仍同色（有归属感），相邻子块又能区分开。
    const childItems = kids.map((c, i) =>
      walk(
        c,
        depth + 1,
        `${key}.${i}`,
        depth === 0 ? i : depth === 1 ? branch + i + 1 : branch,
      ),
    );
    item.y = (childItems[0].y + childItems[childItems.length - 1].y) / 2;
    for (const c of childItems) edges.push([item, c]);
    return item;
  };

  walk(root, 0, path, -1);

  // ---- 按"每列最宽节点"重排 x ----
  // 固定列宽(260)在节点被实测撑宽后会互相压住；这里让每列的起点
  // = 前面所有列的(最宽 + 间距)，保证任何节点都不会压到下一列。
  const colW: number[] = [];
  for (const p of placed) {
    colW[p.depth] = Math.max(colW[p.depth] ?? 0, p.w);
  }
  const colX: number[] = [];
  let acc = PAD;
  for (let d = 0; d < colW.length; d++) {
    colX[d] = acc;
    acc += (colW[d] ?? 0) + GAP_X;
  }
  for (const p of placed) p.x = colX[p.depth];

  return { placed, edges, nextY: y };
}

const COLORS = {
  bg: "#F7F2E7",
  rootFill: "#C8892A",
  rootText: "#FFFDF7",
  branchFill: "#FBF6EA",
  branchStroke: "#E2CFA8",
  branchText: "#875B10",
  leafFill: "#FFFFFF",
  leafStroke: "#EAE0CE",
  leafText: "#3A2E22",
  line: "#D6C7AE",
};

/**
 * 把整棵树画成 SVG 字符串 —— 渲染和下载共用同一份，避免两套代码画得不一样。
 *
 * 2026-12-03 改：
 *   · 按一级分支着色（同分支所有后代同色），节点左侧加 3px 色条
 *   · 支持竖版（上下展开），连线方向随之从 H-V-H 换成 V-H-V
 *   · 节点/连线带 CSS class，供渲染时播"浮现 + 生长"动画
 */
export function toSvg(
  tree: MapNode,
  collapsed: Set<string> = new Set(),
  opts: { orientation?: "h" | "v"; animate?: boolean } = {},
): string {
  const { placed, edges } = flatten(tree, collapsed);
  const vertical = opts.orientation === "v";

  // 竖版布局（2026-12-03，推翻重做两次后定稿）
  //
  // 走过的弯路，写下来免得以后又踩：
  //   ① 直接交换横版的 x/y → 叶子挤一行、文字截断；
  //   ② 先按层折行、再让父节点居中 → 父节点压到兄弟节点上，层级错乱；
  //   ③ 标准 tidy tree → 8 个叶子铺成 3000px 的一行，手机上没法看。
  //
  // 最终方案：**每个一级分支一条竖列**（列内缩进树，列间横向并排）。
  //   这既是导图竖版的真实形态，也天然避开了上面三个坑：
  //   宽度由"列数"决定而不是"叶子数"，层级靠缩进表达，永不重叠。
  if (vertical) {
    const kidsOf = new Map<Placed, Placed[]>();
    for (const [a, b] of edges) {
      const arr = kidsOf.get(a) ?? [];
      arr.push(b);
      kidsOf.set(a, arr);
    }
    const root = placed.find((p) => p.depth === 0);
    const branches = root ? (kidsOf.get(root) ?? []) : [];

    const INDENT = 22; // 列内每深一层缩进
    const COL_GAP = 34; // 列与列之间
    const NODE_GAP = 10; // 同列节点纵向间隙

    // 先测每一列需要多宽、多高
    const colMetrics = branches.map((b) => {
      const subtree: Placed[] = [];
      const collect = (p: Placed): void => {
        subtree.push(p);
        for (const k of kidsOf.get(p) ?? []) collect(k);
      };
      collect(b);
      // 列宽 = 最深层的缩进 + 最宽节点
      let maxW = 0;
      let maxDepth = 0;
      for (const p of subtree) {
        maxDepth = Math.max(maxDepth, p.depth);
        maxW = Math.max(maxW, (p.depth - 1) * INDENT + p.w);
      }
      return { branch: b, subtree, width: maxW, height: subtree.length };
    });

    // 根节点在最上方，各列并排在它下面
    const totalW =
      colMetrics.reduce((s2, c) => s2 + c.width, 0) +
      COL_GAP * Math.max(0, colMetrics.length - 1);
    const canvasW = Math.max(totalW, root ? root.w : 0) + PAD * 2;

    if (root) {
      root.x = (canvasW - root.w) / 2;
      root.y = PAD + ROW_H / 2;
    }
    const colTop = PAD + ROW_H + GAP_Y * 2;

    let cx = (canvasW - totalW) / 2;
    for (const col of colMetrics) {
      // 列内：自上而下，按深度缩进
      let cy = colTop;
      for (const p of col.subtree.sort((a, b) => a.depth - b.depth || a.x - b.x)) {
        p.x = cx + (p.depth - 1) * INDENT;
        p.y = cy + ROW_H / 2;
        cy += ROW_H + NODE_GAP;
      }
      cx += col.width + COL_GAP;
    }
  }

  const W = Math.max(...placed.map((p) => p.x + p.w)) + PAD;
  const H = Math.max(...placed.map((p) => p.y + ROW_H / 2)) + PAD;

  const path = edges
    .map(([a, b], i) => {
      const col = colorOf(a.branch);
      const stroke = a.depth === 0 ? MAP_LINE : col.line;
      let d: string;
      if (vertical) {
        // 竖版：父在下、子在上，走 V-H-V
        const y1 = a.y + ROW_H / 2;
        const y2 = b.y - ROW_H / 2;
        const my = (y1 + y2) / 2;
        const x1 = a.x + a.w / 2;
        const x2 = b.x + b.w / 2;
        d = `M${x1} ${y1} V${my} H${x2} V${y2}`;
      } else {
        const x1 = a.x + a.w;
        const y1 = a.y;
        const x2 = b.x;
        const y2 = b.y;
        const mx = (x1 + x2) / 2;
        d = `M${x1} ${y1} H${mx} V${y2} H${x2}`;
      }
      // 连线生长动画：用 dash 偏移从"全隐藏"到"画出来"
      const anim = opts.animate
        ? ` class="mm-edge" style="animation-delay:${Math.min(i * 18, 420)}ms"`
        : "";
      return (
        `<path d="${d}" fill="none" stroke="${stroke}" stroke-width="1.25"` +
        ` stroke-linecap="round"${anim}/>`
      );
    })
    .join("");

  const boxes = placed
    .map((p, i) => {
      const isRoot = p.depth === 0;
      const pal = colorOf(p.branch);
      const { fontSize: fs, weight: fw } = styleOf(p.depth);
      const text = escapeXml(p.node.text);
      const hasKids = (p.node.children?.length ?? 0) > 0;
      // 动画：按层级延后，让图"一层层长出来"（豆包那种感觉）
      const delay = Math.min(p.depth * 120 + i * 12, 700);
      const cls = opts.animate ? ' class="mm-node"' : "";
      const sty = opts.animate ? ` style="animation-delay:${delay}ms"` : "";

      // 根节点：实心金块，不要色条（它不属于任何分支）
      if (isRoot) {
        return (
          `<g${cls}${sty}>` +
          `<rect x="${p.x}" y="${p.y - ROW_H / 2}" width="${p.w}" height="${ROW_H}" rx="3" fill="${ROOT_COLOR.fill}"/>` +
          `<text x="${p.x + 16}" y="${p.y + 5}" font-size="${fs}" font-weight="${fw}" fill="${ROOT_COLOR.ink}" font-family="${FONT}">${text}</text>` +
          `</g>`
        );
      }

      // 分支/叶子：白底（分支稍暖）+ 左侧 3px 色条 + 细边框
      const fill = p.depth === 1 ? pal.fill : "#FFFFFF";
      const stroke = p.depth === 1 ? pal.line : "#EAE0CE";
      const ink = p.depth === 1 ? pal.ink : "#3A2E22";
      const bar = `<rect x="${p.x}" y="${p.y - ROW_H / 2}" width="3" height="${ROW_H}" fill="${pal.bar}"/>`;
      const caret =
        hasKids && p.collapsed
          ? `<text x="${p.x + p.w - 10}" y="${p.y + 4}" font-size="11" fill="${ink}" opacity="0.65" text-anchor="end" font-family="${FONT}">+</text>`
          : "";
      return (
        `<g${cls}${sty}>` +
        `<rect x="${p.x}" y="${p.y - ROW_H / 2}" width="${p.w}" height="${ROW_H}" rx="3" fill="${fill}" stroke="${stroke}" stroke-width="1"/>` +
        bar +
        `<text x="${p.x + 14}" y="${p.y + 5}" font-size="${fs}" font-weight="${fw}" fill="${ink}" font-family="${FONT}">${text}</text>` +
        caret +
        `</g>`
      );
    })
    .join("");

  // ★ 2026-12-03 三个必须记住的坑（都是截图/直接打开 SVG 发现的）：
//   ① 用 translateY+scale 做"浮现"→ 节点整组跑出视口，整张图**一片空白**。
//      SVG 里 transform-box:fill-box 与 translate 叠加会把元素移出画布。
//   ② CSS 注释写进 <style> 里且注释带尖括号 → 直接打开 SVG 报
//      "Unexpected closing tag"，**下载的 SVG 是坏的**。
//      结论：<style> 里只放纯 CSS，一个尖括号都不带。
//   ③ 用 fill-mode backwards/both → 动画没播完（截图、被节流、
//      reduced-motion）时元素停在 opacity:0，**用户看到的就是空白**。
//      这是最危险的一条：宁可没有动画，也不能让图消失。
//
//   最终策略：**默认可见，动画只做"从透明淡入"**。
//   @keyframes 的 to 是 opacity:1（即常态），且不设 fill-mode，
//   任何异常中断都只是"少一点淡入效果"，绝不会让节点消失。
  const style = opts.animate
    ? `<style>
        @keyframes mmNodeIn{0%{opacity:.001}100%{opacity:1}}
        @keyframes mmEdgeIn{0%{stroke-dasharray:2000;stroke-dashoffset:2000}100%{stroke-dasharray:2000;stroke-dashoffset:0}}
        .mm-node{animation:mmNodeIn .38s ease-out}
        .mm-edge{animation:mmEdgeIn .5s cubic-bezier(.4,0,.2,1)}
        @media (prefers-reduced-motion:reduce){.mm-node,.mm-edge{animation:none}}
      </style>`
    : "";

  return (
    `<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}">` +
    style +
    `<rect width="${W}" height="${H}" fill="${MAP_BG}"/>` +
    path +
    boxes +
    `</svg>`
  );
}

function escapeXml(t: string): string {
  return (t || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

function download(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  // 立刻 revoke 会让部分浏览器还没读完就失效，延后一拍
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

/** SVG 字符串 → PNG Blob（2 倍图） */
async function svgToPng(svg: string, scale = 2): Promise<Blob | null> {
  const m = /width="(\d+)" height="(\d+)"/.exec(svg);
  const w = m ? Number(m[1]) : 900;
  const h = m ? Number(m[2]) : 600;
  const img = new Image();
  // ★ 2026-12-03：必须显式给 img 定尺寸。
  //   踩过的坑：不给尺寸时浏览器按 SVG 自带的 width/height 载入，
  //   再 drawImage 缩放到 canvas 时，若两者比例有微小出入会**按比例拉伸**，
  //   左侧那一列（根节点）就被裁掉了 —— 用户下载的图缺主体框就是这个。
  //   显式赋值后 drawImage 按 1:1 原样贴图，不会偏。
  img.width = w * scale;
  img.height = h * scale;
  // data URL 而不是 blob URL：canvas 才不会被跨域标记污染，
  // 否则 toBlob 会抛 SecurityError（这也是 SVG 里不能用外部字体/CSS 的原因）
  const src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(svg);
  await new Promise<void>((resolve, reject) => {
    img.onload = () => resolve();
    img.onerror = () => reject(new Error("svg load failed"));
    img.src = src;
  });
  const canvas = document.createElement("canvas");
  canvas.width = w * scale;
  canvas.height = h * scale;
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;
  // 先铺底色（SVG 自己也有背景，这里只是防止边缘透明）
  ctx.fillStyle = MAP_BG;
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  // 明确按 canvas 尺寸画，且不加任何偏移 —— 之前 0,0,w,h 与 img 默认尺寸
  // 不完全一致时会拉伸。现在 img 已定死同尺寸，等价于 1:1 贴图。
  ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
  return await new Promise((resolve) => canvas.toBlob(resolve, "image/png"));
}

export default function MindMapView({
  tree,
  fileName = "思维导图",
  aspect,
}: Props) {
  // 版式：来自用户选的比例（C2 询问后定的），也可在卡片上临时切换。
  // 之所以还留切换按钮：用户看第一眼往往才发现"挤了"，再回对话里改太远。
  const [orient, setOrient] = useState<"h" | "v">(() =>
    resolveOrientation((tree.children ?? []).length, aspect === "9:16" ? "v" : "h"),
  );
  // 动画只播一次：滚动/重渲染不该反复重播（会显得卡）
  const [animate] = useState(true);
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState<"png" | "svg" | null>(null);
  const [isFull, setIsFull] = useState(false);
  // 容器可用宽度。0 表示还没测量（SSR 首帧 / 未挂载），此时不缩放。
  const [boxW, setBoxW] = useState(0);
  const holder = useRef<HTMLDivElement>(null);
  const wrapRef = useRef<HTMLDivElement>(null);

  const svg = useMemo(
    () => toSvg(tree, collapsed, { orientation: orient, animate }),
    [tree, collapsed, orient, animate],
  );

  const { drawW, drawH } = useMemo(() => {
    const m = /width="(\d+)" height="(\d+)"/.exec(svg);
    return { drawW: m ? Number(m[1]) : 900, drawH: m ? Number(m[2]) : 600 };
  }, [svg]);

  // ---- 自动缩放 ----
  // 规则：图比容器宽就整体等比缩小到刚好放下；比容器窄就保持原尺寸（不放大，
  // 放大只会让字糊）。手机上 774px 的图落到 330px 容器里，会缩到约 0.43。
  //
  // ★ 用 ResizeObserver 而不是一次性 getBoundingClientRect：
  //   侧栏展开/收起、窗口旋转、字体加载完都会改变可用宽度，
  //   只在 mount 时量一次会出现"图还是溢出"或"留一大片空白"。
  useEffect(() => {
    const el = holder.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const measure = () => {
      // scrollWidth 会包含 padding，用 clientWidth 拿内容区
      const w = el.clientWidth - 8; // 减 .mm-canvas 左右 padding
      setBoxW((prev) => (Math.abs(prev - w) > 2 ? w : prev));
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // ★ 全屏时不缩放：全屏的意义就是"看得更大更清楚"，
  //   再缩回去等于白点。全屏下由 .mm-canvas 双向滚动来承载大图。
  //   所以 scale 与 shownH 都必须在 isFull 时归位到 1/drawH，
  //   否则 JS 算的高度会和 CSS 里 transform:none 打架，出现大片空白或截断。
  const scale = isFull ? 1 : boxW > 0 ? Math.min(1, boxW / drawW) : 1;
  // 缩放后高度也跟着缩，否则容器会留一大块空白
  const shownH = Math.round(drawH * scale);

  // ---- 全屏 ----
  // ★★ 2026-12-04 用户实测（iPad / 手机 / 安卓）：点全屏后弹窗太大，
  //   退出按钮被顶出屏幕外看不到，要求「缩小弹窗 + 按屏幕大小适配」。
  //
  //   原来优先走原生 Fullscreen API —— 但**原生全屏会把元素强制铺满整屏**，
  //   CSS 里的 inset / width / max-height 全部被浏览器忽略，
  //   所以"留边距浮层 + 分设备档"在原生全屏下根本生效不了。
  //   想真正控制弹窗大小，就不能交给原生全屏。
  //
  //   现在一律走 CSS 浮层（.mm-full）：四周留边、按手机/平板/桌面分档，
  //   高度用 100dvh 跟随真实可视区。原生全屏本来是"铺满才好看"，
  //   但导图要的是"看得清 + 好退出"，留边反而更合适。
  const toggleFull = useCallback(async () => {
    if (!isFull) {
      setIsFull(true);
      return;
    }
    // 退出：清掉可能残留的原生全屏（老会话里点过原生全屏的）
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
    } catch {
      /* 忽略 */
    }
    setIsFull(false);
  }, [isFull]);

  // 用户按 Esc / 浏览器自己退出全屏时，把状态同步回来
  useEffect(() => {
    const onFsChange = () => {
      if (!document.fullscreenElement) setIsFull(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setIsFull(false);
    };
    document.addEventListener("fullscreenchange", onFsChange);
    window.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("fullscreenchange", onFsChange);
      window.removeEventListener("keydown", onKey);
    };
  }, []);

  const safeName = fileName.replace(/[\\/:*?"<>|]/g, "_").slice(0, 40) || "思维导图";

  // ★ 2026-12-03 关键修复：导出必须用**无动画**的 SVG。
  //   屏幕上的 svg 带 class="mm-node" + animation-delay，靠 CSS 动画淡入。
  //   canvas 画 SVG 时**不会播放 CSS 动画**，元素停在第 0 帧（opacity 还没到 1），
  //   于是导出的 PNG 里节点是缺的 —— 用户反馈"下载的图没有最上面主体那个框"
  //   就是这个原因（屏幕上正常，下载下来少一块）。
  const plainSvg = useMemo(
    () => toSvg(tree, collapsed, { orientation: orient, animate: false }),
    [tree, collapsed, orient],
  );

  const onPng = useCallback(async () => {
    setBusy("png");
    try {
      // 导出用 2 倍图；全屏与否不影响分辨率（画的始终是原尺寸矢量）
      const blob = await svgToPng(plainSvg);
      if (blob) download(blob, `${safeName}.png`);
    } finally {
      setBusy(null);
    }
  }, [plainSvg, safeName]);

  const onSvg = useCallback(() => {
    setBusy("svg");
    try {
      // SVG 也用无动画版：别人拿到文件多半是再编辑/打印，动画只会添乱
      download(
        new Blob([plainSvg], { type: "image/svg+xml;charset=utf-8" }),
        `${safeName}.svg`,
      );
    } finally {
      setBusy(null);
    }
  }, [plainSvg, safeName]);

  // 只做整图折叠/展开。
  // 节点级点击折叠需要把 SVG 元素和树节点对应起来（给每个 rect 嵌 data-path），
  // 这一版先不做——宁可不提供，也不要放一个点了没反应的假交互。
  const collapseAll = useCallback(() => {
    const keys = new Set<string>();
    const walk = (n: MapNode, key: string) => {
      n.children?.forEach((c, i) => {
        keys.add(key);
        walk(c, `${key}.${i}`);
      });
    };
    walk(tree, "0");
    keys.delete("0"); // 根不折
    setCollapsed((prev) => (prev.size ? new Set() : keys));
  }, [tree]);

  return (
    <div className={`mm-wrap${isFull ? " mm-full" : ""}`} ref={wrapRef}>
      {/* ★ 2026-12-04 退出全屏的兜底钮（仅全屏态显示，CSS 控制）。
          用户实测（平板）：点全屏后找不到退出按钮 —— 工具栏被撑出屏幕了。
          只修容器高度不够稳：原生 Fullscreen、iOS 地址栏、分屏都可能
          再把它挤走。这一枚固定贴视口右上，不参与任何布局与滚动。 */}
      {isFull && (
        <button
          type="button"
          className="mm-exit-full"
          onClick={toggleFull}
          aria-label="退出全屏"
          title="退出全屏"
        >
          ✕
        </button>
      )}
      <div className="mm-bar">
        <span className="mm-title">{tree.text}</span>
        <div className="mm-actions">
          <button
            type="button"
            className="mm-btn"
            onClick={() => setOrient((o) => (o === "h" ? "v" : "h"))}
            title="切换横版 / 竖版排版"
          >
            {orient === "h" ? "横版" : "竖版"}
          </button>
          <button type="button" className="mm-btn" onClick={collapseAll}>
            {collapsed.size ? "展开全部" : "折叠全部"}
          </button>
          <button
            type="button"
            className="mm-btn"
            onClick={toggleFull}
            aria-pressed={isFull}
            title={isFull ? "退出全屏（Esc）" : "全屏查看"}
          >
            {isFull ? "退出全屏" : "全屏"}
          </button>
          <button type="button" className="mm-btn" onClick={onSvg} disabled={busy !== null}>
            {busy === "svg" ? "导出中…" : "下载 SVG"}
          </button>
          <button type="button" className="mm-btn mm-btn-primary" onClick={onPng} disabled={busy !== null}>
            {busy === "png" ? "导出中…" : "下载图片"}
          </button>
        </div>
      </div>
      <div className="mm-canvas" ref={holder} style={{ height: shownH || undefined }}>
        {/* 缩放靠 transform 而不是改 SVG 的 width：
            transform 是合成层操作，不会重排内部的每个 <text>，
            手机上滚动时更稳；容器高度用 shownH 补上，避免塌成 0 */}
        <div
          className="mm-scaler"
          style={{
            transform: scale < 1 ? `scale(${scale})` : undefined,
            transformOrigin: "top left",
            width: drawW,
            height: drawH,
          }}
          // SVG 由我们自己生成（节点文本已转义），不接受任何用户 HTML
          dangerouslySetInnerHTML={{ __html: svg }}
        />
      </div>
    </div>
  );
}
