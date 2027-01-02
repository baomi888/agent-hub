"use client";

// 分享我的主页 · 海报合成（纯前端 canvas，零新增依赖）
//
// 为什么不用 DOM 截图库：html2canvas / html-to-image 都要新增依赖，而且
// iOS Safari 上 foreignObject 方案经常空白。这里用 canvas 2D 把「当前主页」
// 的皮肤插画、问候语、继续学习、今日安排按真实状态重绘进手机卡，再和
// 900×1500 的竖版海报（同设计稿 poster.html）一起导出 PNG。
// 页面数据从 DOM 采集（问候、今日安排、继续学习卡）+ html[data-skin] 取皮肤。
import QRCode from "qrcode";
import { isAnimeSkin } from "./consolePrefs";

export const SHARE_URL = "https://myzhisui.cn/?from=share";
export const POSTER_W = 900;
export const POSTER_H = 1500;
/** 导出倍率：900×1500 的版式按 2× 出 1800×3000，微信缩到 390 宽仍能扫码 */
const EXPORT_SCALE = 2;

export type ShareTask = { time: string; title: string };

export type HomeSnapshot = {
  name: string;
  /** 已拼上用户名的主页问候，如「下午好，baomi」 */
  greeting: string;
  dateText: string;
  tasks: ShareTask[];
  recent: { title: string; caption: string } | null;
  skin:
    | "light"
    | "mint"
    | "blue"
    | "rose"
    | "nahida"
    | "elaina"
    | "miku"
    | "madoka"
    | "bocchi"
    | "lemon"
    | "seabed";
  series: "real" | "layer";
  dark: boolean;
  /** 特别主题（萌宠 · 五百万）：激活时根节点 data-special=wubaiwan，海报沿用它的主画与纸色 */
  special?: "wubaiwan" | null;
};

type Ctx = CanvasRenderingContext2D;

const PAPER = "#F7F1E2";
const INK = "#2E2416";
const GOLD = "#7A510D";
const ART_GOLD = "#C8892A";

const serif = (weight: number, size: number) =>
  `${weight} ${size}px "Zhisu Poster Serif", "Songti SC", "STSong", serif`;
const sans = (weight: number, size: number) => {
  const family = weight === 400 ? '"Noto Sans SC"' : '"Zhisu Poster Sans", "Noto Sans SC"';
  return `${weight} ${size}px ${family}, "PingFang SC", "Microsoft YaHei", sans-serif`;
};

/** 当前皮肤对应的插画（与 scenes.css 的 --scene-art 同一套映射） */
export function sceneArtUrl(s: Pick<HomeSnapshot, "skin" | "series" | "dark" | "special">): string {
  // 特别主题「五百万」：首页主画是蓝花被上的五百万（hero-mobile），不参与系列切换
  if (s.special === "wubaiwan") return "/themes/wubaiwan/hero-mobile.webp";
  // 二次元专区皮肤各自只有一张横构图场景图，不参与系列切换
  if (isAnimeSkin(s.skin)) return `/themes/${s.skin}/scene.webp`;
  const kind = s.series === "layer" ? "wash" : "real";
  if (s.dark) return `/scenes/${kind}-dark.webp`;
  if (s.skin === "light") return `/scenes/${kind}-light.webp`;
  return `/scenes/${kind}-${s.skin}.webp`;
}

/**
 * 从当前首页 DOM 采集海报需要的内容。打开分享面板的瞬间调用：
 * 皮肤/暗色取自 <html>，问候/日期/继续学习/今日安排取自正在显示的首页。
 */
export function collectHomeSnapshot(greeting: string, name: string): HomeSnapshot {
  const root = typeof document !== "undefined" ? document.documentElement : null;
  const skinAttr = root?.dataset.skin;
  const skin: HomeSnapshot["skin"] =
    skinAttr === "mint" ||
    skinAttr === "blue" ||
    skinAttr === "rose" ||
    skinAttr === "nahida" ||
    skinAttr === "elaina" ||
    skinAttr === "miku" ||
    skinAttr === "madoka" ||
    skinAttr === "bocchi" ||
    skinAttr === "lemon" ||
    skinAttr === "seabed"
      ? skinAttr
      : "light";
  const series: HomeSnapshot["series"] = root?.dataset.series === "layer" ? "layer" : "real";
  const dark = !!root?.classList.contains("dark");
  const special: HomeSnapshot["special"] =
    root?.getAttribute("data-special") === "wubaiwan" ? "wubaiwan" : null;

  const tasks: ShareTask[] = [];
  if (typeof document !== "undefined") {
    document.querySelectorAll<HTMLElement>(".zs-day .zs-task").forEach((el) => {
      if (tasks.length >= 3) return;
      const title = el.querySelector("span")?.textContent?.trim() || "";
      if (!title) return;
      tasks.push({ time: el.querySelector("time")?.textContent?.trim() || "", title });
    });
  }

  let recent: HomeSnapshot["recent"] = null;
  if (typeof document !== "undefined") {
    const first = document.querySelector<HTMLElement>(".zs-recent .zs-courses button");
    const title = first?.querySelector("b")?.textContent?.trim() || "";
    if (first && title) {
      recent = { title, caption: first.querySelector("span")?.textContent?.trim() || "上次的对话" };
    }
  }

  const cleanName = name.trim();
  const dateText =
    (typeof document !== "undefined" && document.querySelector(".zs-field time")?.textContent?.trim()) ||
    new Date().toLocaleDateString("zh-CN", { month: "long", day: "numeric", weekday: "long" });

  return {
    name: cleanName,
    greeting: greeting + (cleanName ? `，${cleanName}` : ""),
    dateText,
    tasks,
    recent,
    skin,
    series,
    dark,
    special,
  };
}

/* ───────────────────────── 基础绘制工具 ───────────────────────── */

function rr(ctx: Ctx, x: number, y: number, w: number, h: number, r: number) {
  const rad = Math.max(0, Math.min(r, w / 2, h / 2));
  ctx.beginPath();
  ctx.moveTo(x + rad, y);
  ctx.arcTo(x + w, y, x + w, y + h, rad);
  ctx.arcTo(x + w, y + h, x, y + h, rad);
  ctx.arcTo(x, y + h, x, y, rad);
  ctx.arcTo(x, y, x + w, y, rad);
  ctx.closePath();
}

function cover(
  ctx: Ctx,
  img: HTMLImageElement,
  x: number,
  y: number,
  w: number,
  h: number,
  px = 0.5,
  py = 0.5,
) {
  const iw = img.naturalWidth || img.width || 1;
  const ih = img.naturalHeight || img.height || 1;
  const ir = iw / ih;
  const tr = w / h;
  let sx = 0;
  let sy = 0;
  let sw = iw;
  let sh = ih;
  if (ir > tr) {
    sw = ih * tr;
    sx = (iw - sw) * px;
  } else {
    sh = iw / tr;
    sy = (ih - sh) * py;
  }
  ctx.drawImage(img, sx, sy, sw, sh, x, y, w, h);
}

/** 逐字排布（canvas 没有可靠的 letter-spacing），返回整段宽度 */
function spacedWidth(ctx: Ctx, text: string, spacing: number): number {
  let total = 0;
  for (const ch of Array.from(text)) total += ctx.measureText(ch).width + spacing;
  return Math.max(0, total - spacing);
}

function spaced(
  ctx: Ctx,
  text: string,
  x: number,
  y: number,
  spacing: number,
  align: "left" | "right" = "left",
): number {
  const total = spacedWidth(ctx, text, spacing);
  let cx = align === "right" ? x - total : x;
  ctx.textAlign = "left";
  for (const ch of Array.from(text)) {
    ctx.fillText(ch, cx, y);
    cx += ctx.measureText(ch).width + spacing;
  }
  return total;
}

/** 单行超宽截断（加省略号） */
function fit(ctx: Ctx, text: string, maxW: number): string {
  if (ctx.measureText(text).width <= maxW) return text;
  let s = text;
  while (s.length > 1 && ctx.measureText(`${s}…`).width > maxW) s = s.slice(0, -1);
  return `${s}…`;
}

function fade(hex: string, alpha: number): string {
  const n = parseInt(hex.replace("#", ""), 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${alpha})`;
}

const ICON = {
  upload:
    "M12 15.5V4M8 7.8 12 3.8l4 4M5 12.5V18a1.6 1.6 0 0 0 1.6 1.6h10.8A1.6 1.6 0 0 0 19 18v-5.5",
  chevronLeft: "M15 6l-6 6 6 6",
  plus: "M4 12h16M12 4v16",
  arrowUp: "M12 19V5M5 12l7-7 7 7",
  mic: "M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3ZM5 11a7 7 0 0 0 14 0M12 18v3",
};

function strokeIcon(ctx: Ctx, d: string, cx: number, cy: number, size: number, color: string, lw = 1.7) {
  const k = size / 24;
  ctx.save();
  ctx.translate(cx - 12 * k, cy - 12 * k);
  ctx.scale(k, k);
  ctx.strokeStyle = color;
  ctx.lineWidth = lw / k;
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  ctx.stroke(new Path2D(d));
  ctx.restore();
}

/* ───────────────────────── 资源加载 ───────────────────────── */

const imgCache = new Map<string, Promise<HTMLImageElement | null>>();

function loadImage(src: string): Promise<HTMLImageElement | null> {
  const hit = imgCache.get(src);
  if (hit) return hit;
  const p = new Promise<HTMLImageElement | null>((resolve) => {
    const img = new Image();
    img.decoding = "async";
    img.onload = () => resolve(img);
    img.onerror = () => {
      imgCache.delete(src);
      resolve(null);
    };
    img.src = src;
  });
  imgCache.set(src, p);
  return p;
}

const posterFonts = [
  { family: "Zhisu Poster Sans", file: "NotoSansSC-500", weight: "500" },
  { family: "Zhisu Poster Sans", file: "NotoSansSC-700", weight: "700" },
  { family: "Zhisu Poster Serif", file: "NotoSerifSC-700", weight: "700" },
  { family: "Zhisu Poster Serif", file: "NotoSerifSC-900", weight: "900" },
];
let posterFontsReady: Promise<void> | undefined;

function ensureFonts(): Promise<void> {
  if (!posterFontsReady) {
    const extras = posterFonts.map(async ({ family, file, weight }) => {
      const face = new FontFace(family, `url("/fonts/${file}.woff2")`, { weight });
      document.fonts.add(await face.load());
    });
    posterFontsReady = Promise.allSettled([
      document.fonts.load('400 16px "Noto Sans SC"', "知穗"),
      ...extras,
    ]).then(() => undefined);
  }
  return posterFontsReady;
}

function buildQr(text: string): HTMLCanvasElement {
  const qr = QRCode.create(text, { errorCorrectionLevel: "H" });
  const n = qr.modules.size;
  const cell = 8;
  const canvas = document.createElement("canvas");
  canvas.width = n * cell;
  canvas.height = n * cell;
  const g = canvas.getContext("2d");
  if (g) {
    g.fillStyle = "#FFFFFF";
    g.fillRect(0, 0, canvas.width, canvas.height);
    g.fillStyle = "#2E2416";
    for (let r = 0; r < n; r++) {
      for (let c = 0; c < n; c++) {
        if (qr.modules.get(r, c)) g.fillRect(c * cell, r * cell, cell, cell);
      }
    }
  }
  return canvas;
}

/* ───────────────────────── 海报里的「当前主页」快照 ───────────────────────── */

function drawBook(ctx: Ctx, x: number, y: number) {
  ctx.save();
  ctx.translate(x, y);
  ctx.rotate(-0.16);
  ctx.fillStyle = "#F1C14E";
  rr(ctx, -34, -40, 68, 80, 10);
  ctx.fill();
  ctx.strokeStyle = "#D8A235";
  ctx.lineWidth = 1.5;
  rr(ctx, -34, -40, 68, 80, 10);
  ctx.stroke();
  ctx.fillStyle = "#B4572E";
  ctx.beginPath();
  ctx.moveTo(17, -40);
  ctx.lineTo(27, -40);
  ctx.lineTo(27, -18);
  ctx.lineTo(22, -23);
  ctx.lineTo(17, -18);
  ctx.closePath();
  ctx.fill();
  ctx.fillStyle = "#FFFDF6";
  rr(ctx, -20, -22, 40, 40, 4);
  ctx.fill();
  ctx.strokeStyle = "#E3D6BB";
  ctx.lineWidth = 1;
  rr(ctx, -20, -22, 40, 40, 4);
  ctx.stroke();
  ctx.fillStyle = "#6C5D47";
  ctx.font = serif(700, 18);
  ctx.textAlign = "center";
  ctx.fillText("Aa", 0, 4);
  ctx.restore();
}

function drawShortcutGlyph(ctx: Ctx, kind: number, cx: number, cy: number) {
  ctx.save();
  ctx.translate(cx, cy);
  ctx.strokeStyle = "#FFFFFF";
  ctx.fillStyle = "#FFFFFF";
  ctx.lineWidth = 1.7;
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  if (kind === 0) {
    rr(ctx, -8, -5, 16, 11, 2.5);
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(0, 0.5, 2.6, 0, Math.PI * 2);
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(-3, -5);
    ctx.lineTo(-2, -7.5);
    ctx.lineTo(2, -7.5);
    ctx.lineTo(3, -5);
    ctx.stroke();
  } else if (kind === 1) {
    rr(ctx, -6.5, -8.5, 13, 17, 2);
    ctx.stroke();
    for (const yy of [-3.5, 0.5, 4.5]) {
      ctx.beginPath();
      ctx.moveTo(-3, yy);
      ctx.lineTo(3, yy);
      ctx.stroke();
    }
  } else if (kind === 2) {
    ctx.beginPath();
    ctx.moveTo(-6, 6.5);
    ctx.lineTo(4.5, -4);
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(-7, 7.5);
    ctx.lineTo(-6.5, 4.5);
    ctx.lineTo(-4, 7);
    ctx.closePath();
    ctx.fill();
    ctx.beginPath();
    ctx.moveTo(2, -7);
    ctx.lineTo(6.5, -2.5);
    ctx.stroke();
  } else {
    for (const [px, py] of [
      [0, -6],
      [-6, 4],
      [6, 4],
    ]) {
      ctx.beginPath();
      ctx.arc(px, py, 3, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.beginPath();
    ctx.moveTo(0, -3);
    ctx.lineTo(-4, 2);
    ctx.moveTo(2, -3);
    ctx.lineTo(5, 2);
    ctx.stroke();
  }
  ctx.restore();
}

/** 二次元专区七套皮肤的纸色 / 墨色 / 次级文字（与 tokens.css 同名皮肤一致；海报是 canvas 离屏重绘，读不到 CSS 变量） */
const ANIME_SKIN_TONES: Record<string, { bg: string; ink: string; sub: string }> = {
  nahida: { bg: "#EDF8F4", ink: "#143F36", sub: "#2E5F54" },
  elaina: { bg: "#F8F3EA", ink: "#43342A", sub: "#665547" },
  miku: { bg: "#EDF6FC", ink: "#123449", sub: "#2C5269" },
  madoka: { bg: "#F8F1F9", ink: "#2A1B33", sub: "#4E3A58" },
  bocchi: { bg: "#FCF1E7", ink: "#3D2A23", sub: "#66483C" },
  lemon: { bg: "#F5F6E3", ink: "#26331C", sub: "#44512E" },
  seabed: { bg: "#F1F3FB", ink: "#1F2547", sub: "#3C4468" },
};

function drawHomeSnapshot(ctx: Ctx, snap: HomeSnapshot, art: HTMLImageElement | null, mascot: HTMLImageElement | null) {
  const { dark } = snap;
  const wubaiwan = !dark && snap.special === "wubaiwan";
  // 二次元专区七套皮肤的纸色 / 墨色 / 次级文字（与 tokens.css 同名皮肤一致）
  const tone = !dark && !wubaiwan ? ANIME_SKIN_TONES[snap.skin] : undefined;
  const bg = dark
    ? "#2A241D"
    : wubaiwan
      ? "#FCF6EB"
      : snap.skin === "mint"
      ? "#EFF7F0"
      : snap.skin === "blue"
        ? "#EEF4FA"
        : snap.skin === "rose"
          ? "#FBF1F0"
          : (tone?.bg ?? "#F8F3E6");
  const ink = dark ? "#F3EAD7" : wubaiwan ? "#403329" : (tone?.ink ?? "#33291C");
  const sub = dark ? "#CFC2A8" : wubaiwan ? "#786653" : (tone?.sub ?? "#6C5D47");
  const card = dark ? "#3A3329" : "#FFFDF8";
  const cardLine = dark ? "rgba(255,248,231,0.16)" : "#E3D6BB";
  const gold = dark ? "#E0A03A" : "#875B10";
  const chrome = dark ? "#241F19" : "#FBF7EC";
  const placeholder = dark ? "#A99B82" : "#9A8A72";

  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, 390, 844);

  // 顶部当前皮肤插画（与首页 .zs-scene 等高、同位置渐隐）
  if (art) {
    ctx.save();
    cover(ctx, art, 0, 0, 390, 252, 0.5, 0.58);
    ctx.restore();
    const g = ctx.createLinearGradient(0, 148, 0, 252);
    g.addColorStop(0, fade(bg, 0));
    g.addColorStop(1, fade(bg, 1));
    ctx.fillStyle = g;
    ctx.fillRect(0, 148, 390, 104);
  }

  /* ── 顶栏 ── */
  ctx.strokeStyle = ink;
  ctx.lineWidth = 1.6;
  ctx.lineCap = "round";
  for (const yy of [27, 34, 41]) {
    ctx.beginPath();
    ctx.moveTo(18, yy);
    ctx.lineTo(36, yy);
    ctx.stroke();
  }
  if (mascot) ctx.drawImage(mascot, 46, 17, 28, 28);
  ctx.fillStyle = ink;
  ctx.font = serif(700, 19);
  ctx.textAlign = "left";
  ctx.fillText("知穗", 79, 40);

  // 资料库开关（收起态向左箭头）
  strokeIcon(ctx, ICON.chevronLeft, 306, 36, 18, sub, 1.7);

  // 分享按钮：替换原右上角头像位
  ctx.save();
  ctx.shadowColor = "rgba(73,50,25,0.08)";
  ctx.shadowBlur = 8;
  ctx.shadowOffsetY = 2;
  ctx.fillStyle = "#FFFDF6";
  ctx.beginPath();
  ctx.arc(363, 36, 18, 0, Math.PI * 2);
  ctx.fill();
  ctx.restore();
  ctx.strokeStyle = "#E3D4B8";
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.arc(363, 36, 18, 0, Math.PI * 2);
  ctx.stroke();
  strokeIcon(ctx, ICON.upload, 363, 36, 18, "#33291C", 1.6);

  /* ── 问候 ── */
  ctx.textAlign = "left";
  ctx.fillStyle = gold;
  ctx.font = sans(500, 12);
  ctx.fillText("知穗 · 你的学习伙伴", 20, 104);
  ctx.fillStyle = ink;
  ctx.font = serif(700, 27);
  ctx.fillText(fit(ctx, snap.greeting || "你好", 252), 20, 141);
  ctx.fillStyle = sub;
  ctx.font = sans(400, 12);
  ctx.fillText(snap.dateText, 20, 163);

  /* ── 继续学习卡 ── */
  const rx = 18;
  const ry = 244;
  const rw = 354;
  const rh = 138;
  ctx.save();
  ctx.shadowColor = dark ? "rgba(0,0,0,0.25)" : "rgba(102,77,27,0.06)";
  ctx.shadowBlur = 14;
  ctx.shadowOffsetY = 5;
  ctx.fillStyle = dark ? "#3B3226" : "#F6EAD0";
  rr(ctx, rx, ry, rw, rh, 16);
  ctx.fill();
  ctx.restore();
  ctx.strokeStyle = dark ? cardLine : "#EBD7AB";
  ctx.lineWidth = 1;
  rr(ctx, rx, ry, rw, rh, 16);
  ctx.stroke();

  ctx.fillStyle = ink;
  ctx.font = sans(700, 15);
  ctx.fillText(fit(ctx, snap.recent?.title || "学习对话", 190), rx + 16, ry + 34);
  ctx.fillStyle = sub;
  ctx.font = sans(400, 12.5);
  ctx.fillText(fit(ctx, snap.recent?.caption || "上次的对话", 220), rx + 16, ry + 57);

  ctx.fillStyle = ink;
  rr(ctx, rx + 16, ry + 82, 116, 34, 17);
  ctx.fill();
  ctx.fillStyle = dark ? "#2A241D" : "#FFF8E7";
  ctx.font = sans(500, 12);
  ctx.textAlign = "center";
  ctx.fillText("继续学习  →", rx + 74, ry + 104);
  ctx.textAlign = "left";

  drawBook(ctx, 316, 314);

  /* ── 四个快捷入口 ── */
  const shortcuts: [string, string][] = [
    ["拍照提问", "#E89A3A"],
    ["梳理重点", "#F2B840"],
    ["生成测验", "#3E9A6B"],
    ["思维导图", "#5B78D6"],
  ];
  shortcuts.forEach(([label, color], i) => {
    const px = 58 + i * 90;
    const py = 416;
    ctx.fillStyle = color;
    ctx.beginPath();
    ctx.arc(px, py, 19, 0, Math.PI * 2);
    ctx.fill();
    drawShortcutGlyph(ctx, i, px, py);
    ctx.fillStyle = sub;
    ctx.font = sans(400, 11);
    ctx.textAlign = "center";
    ctx.fillText(label, px, 455);
  });
  ctx.textAlign = "left";

  /* ── 今日安排 ── */
  const tasks = snap.tasks.slice(0, 3);
  const dx = 18;
  const dy = 486;
  const dw = 354;
  const dh = tasks.length ? 50 + tasks.length * 36 + 8 : 88;
  ctx.save();
  ctx.shadowColor = dark ? "rgba(0,0,0,0.25)" : "rgba(102,77,27,0.08)";
  ctx.shadowBlur = 16;
  ctx.shadowOffsetY = 6;
  ctx.fillStyle = card;
  rr(ctx, dx, dy, dw, dh, 16);
  ctx.fill();
  ctx.restore();
  ctx.strokeStyle = cardLine;
  ctx.lineWidth = 1;
  rr(ctx, dx, dy, dw, dh, 16);
  ctx.stroke();

  ctx.fillStyle = ink;
  ctx.font = sans(700, 16);
  ctx.fillText("今日安排", dx + 16, dy + 31);
  ctx.fillStyle = sub;
  ctx.font = sans(400, 11.5);
  ctx.textAlign = "right";
  ctx.fillText("全部待办 ›", dx + dw - 16, dy + 30);
  ctx.textAlign = "left";

  if (tasks.length) {
    tasks.forEach((t, i) => {
      const rowY = dy + 46 + i * 36;
      if (i > 0) {
        ctx.strokeStyle = cardLine;
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(dx + 16, rowY);
        ctx.lineTo(dx + dw - 16, rowY);
        ctx.stroke();
      }
      ctx.fillStyle = gold;
      ctx.font = sans(500, 12);
      ctx.fillText(t.time || "今天", dx + 16, rowY + 24);
      ctx.strokeStyle = dark ? "rgba(255,248,231,0.35)" : "#B8A98F";
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.arc(96, rowY + 18, 7, 0, Math.PI * 2);
      ctx.stroke();
      ctx.fillStyle = ink;
      ctx.font = sans(400, 13.5);
      ctx.fillText(fit(ctx, t.title, 198), 114, rowY + 23);
      ctx.fillStyle = gold;
      ctx.font = sans(500, 10.5);
      ctx.textAlign = "right";
      ctx.fillText("待办", dx + dw - 16, rowY + 23);
      ctx.textAlign = "left";
    });
  } else {
    const ey = dy + 36;
    ctx.strokeStyle = gold;
    ctx.lineWidth = 1.6;
    ctx.beginPath();
    ctx.arc(dx + 30, ey + 10, 9, 0, Math.PI * 2);
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(dx + 30, ey + 10);
    ctx.lineTo(dx + 30, ey + 5);
    ctx.moveTo(dx + 30, ey + 10);
    ctx.lineTo(dx + 34, ey + 12);
    ctx.stroke();
    ctx.fillStyle = ink;
    ctx.font = sans(700, 13.5);
    ctx.fillText("今天还没有安排", dx + 52, ey + 7);
    ctx.fillStyle = sub;
    ctx.font = sans(400, 11.5);
    ctx.fillText("安排一件今天想完成的事", dx + 52, ey + 25);
  }

  /* ── 底部输入框 ── */
  const iy = 668;
  ctx.save();
  ctx.shadowColor = dark ? "rgba(0,0,0,0.3)" : "rgba(102,77,27,0.08)";
  ctx.shadowBlur = 16;
  ctx.shadowOffsetY = 6;
  ctx.fillStyle = card;
  rr(ctx, 12, iy, 366, 104, 18);
  ctx.fill();
  ctx.restore();
  ctx.strokeStyle = dark ? "rgba(255,248,231,0.22)" : "#D9C79F";
  ctx.lineWidth = 1;
  rr(ctx, 12, iy, 366, 104, 18);
  ctx.stroke();

  ctx.fillStyle = placeholder;
  ctx.font = sans(400, 14);
  ctx.textAlign = "left";
  ctx.fillText("问问知穗…", 30, iy + 34);

  const rowY = iy + 74;
  ctx.strokeStyle = cardLine;
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.arc(42, rowY, 16, 0, Math.PI * 2);
  ctx.stroke();
  strokeIcon(ctx, ICON.plus, 42, rowY, 12, sub, 1.7);

  const chips: [string, number][] = [
    ["检索", 56],
    ["智能联网", 80],
    ["工具集", 64],
  ];
  let chipX = 68;
  chips.forEach(([label, w]) => {
    ctx.fillStyle = dark ? "rgba(255,248,231,0.06)" : "#FFFDF8";
    rr(ctx, chipX, rowY - 14, w, 28, 14);
    ctx.fill();
    ctx.strokeStyle = cardLine;
    ctx.lineWidth = 1;
    rr(ctx, chipX, rowY - 14, w, 28, 14);
    ctx.stroke();
    ctx.fillStyle = sub;
    ctx.font = sans(400, 11.5);
    ctx.textAlign = "center";
    ctx.fillText(label, chipX + w / 2, rowY + 4);
    chipX += w + 6;
  });
  ctx.textAlign = "left";

  ctx.strokeStyle = cardLine;
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.arc(314, rowY, 16, 0, Math.PI * 2);
  ctx.stroke();
  strokeIcon(ctx, ICON.mic, 314, rowY, 15, sub, 1.6);

  ctx.fillStyle = ink;
  ctx.beginPath();
  ctx.arc(354, rowY, 18, 0, Math.PI * 2);
  ctx.fill();
  strokeIcon(ctx, ICON.arrowUp, 354, rowY, 16, dark ? "#2A241D" : "#F8F3E6", 1.9);

  /* ── 底部导航栏 ── */
  const ty = 786;
  ctx.fillStyle = chrome;
  ctx.fillRect(0, ty, 390, 58);
  ctx.strokeStyle = cardLine;
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(0, ty + 0.5);
  ctx.lineTo(390, ty + 0.5);
  ctx.stroke();
  const tabs: [string, string][] = [
    ["对话", "#3F7BD9"],
    ["论坛", "#8A63D2"],
    ["打卡", "#F0A020"],
    ["更多", "#8B8F99"],
  ];
  tabs.forEach(([label, color], i) => {
    const px = 48.75 + i * 97.5;
    ctx.fillStyle = color;
    rr(ctx, px - 11, ty + 12, 22, 22, 7);
    ctx.fill();
    ctx.fillStyle = "#FFFFFF";
    if (i === 0) {
      rr(ctx, px - 6, ty + 19, 12, 9, 3);
      ctx.fill();
    } else if (i === 1) {
      rr(ctx, px - 6, ty + 18, 12, 2.6, 1.3);
      ctx.fill();
      rr(ctx, px - 6, ty + 23, 12, 2.6, 1.3);
      ctx.fill();
    } else if (i === 2) {
      ctx.beginPath();
      ctx.arc(px, ty + 23, 4.5, 0, Math.PI * 2);
      ctx.fill();
    } else {
      for (const ox of [-4, 4]) {
        for (const oy of [-4, 4]) {
          ctx.beginPath();
          ctx.arc(px + ox, ty + 23 + oy, 1.9, 0, Math.PI * 2);
          ctx.fill();
        }
      }
    }
    ctx.fillStyle = i === 0 ? color : sub;
    ctx.font = sans(i === 0 ? 700 : 400, 10.5);
    ctx.textAlign = "center";
    ctx.fillText(label, px, ty + 49);
  });
  ctx.textAlign = "left";
}

/* ───────────────────────── 海报主体 ───────────────────────── */

function drawPhone(
  ctx: Ctx,
  snap: HomeSnapshot,
  art: HTMLImageElement | null,
  mascot: HTMLImageElement | null,
  x: number,
  y: number,
  w: number,
  h: number,
) {
  // 背后垫的半透明纸卡（设计稿 .phone-sheet）
  ctx.save();
  ctx.fillStyle = "#FFFDF6";
  rr(ctx, x + 26, y + 22, 330, 727, 34);
  ctx.fill();
  ctx.strokeStyle = "#E3D5BA";
  ctx.lineWidth = 1;
  rr(ctx, x + 26, y + 22, 330, 727, 34);
  ctx.stroke();
  ctx.restore();

  // 手机本体：阴影 + 暖纸底
  ctx.save();
  ctx.shadowColor = "rgba(92,67,28,0.36)";
  ctx.shadowBlur = 64;
  ctx.shadowOffsetY = 34;
  ctx.fillStyle = "#FDFCF8";
  rr(ctx, x, y, w, h, 34);
  ctx.fill();
  ctx.restore();

  // 圆角裁切后画主页快照（按 390×844 的版式等比缩进 338×731）
  ctx.save();
  rr(ctx, x, y, w, h, 34);
  ctx.clip();
  ctx.translate(x, y);
  const k = w / 390;
  ctx.scale(k, k);
  drawHomeSnapshot(ctx, snap, art, mascot);
  ctx.restore();

  // 描边 + 内高光
  ctx.save();
  ctx.strokeStyle = "#D9C9A8";
  ctx.lineWidth = 1.5;
  rr(ctx, x + 0.75, y + 0.75, w - 1.5, h - 1.5, 33.5);
  ctx.stroke();
  ctx.strokeStyle = "rgba(255,253,246,0.7)";
  ctx.lineWidth = 1;
  rr(ctx, x + 2, y + 2, w - 4, h - 4, 32);
  ctx.stroke();
  ctx.restore();
}

/**
 * 合成「分享我的主页」竖版海报，返回 PNG Blob。
 * 900×1500 版式（同 .oil-ui/theme-share-1224/design/poster.html），2× 导出。
 */
export async function renderHomePoster(snap: HomeSnapshot): Promise<Blob> {
  if (typeof document === "undefined") throw new Error("只能在浏览器中生成海报");
  await ensureFonts();
  const [art, mascot, icon] = await Promise.all([
    loadImage(sceneArtUrl(snap)),
    loadImage("/mascot.svg"),
    loadImage("/icon-512.png"),
  ]);

  const canvas = document.createElement("canvas");
  canvas.width = POSTER_W * EXPORT_SCALE;
  canvas.height = POSTER_H * EXPORT_SCALE;
  const ctx = canvas.getContext("2d");
  if (!ctx) throw new Error("无法创建画布");
  ctx.scale(EXPORT_SCALE, EXPORT_SCALE);

  // 暖米纸底
  ctx.fillStyle = PAPER;
  ctx.fillRect(0, 0, POSTER_W, POSTER_H);

  // 顶部当前皮肤插画（cover, 焦点 62%）+ 渐隐进纸面（mask 42% → 96%）
  if (art) {
    cover(ctx, art, 0, 0, POSTER_W, 600, 0.5, 0.62);
  }
  {
    const g = ctx.createLinearGradient(0, 252, 0, 576);
    g.addColorStop(0, "rgba(247,241,226,0)");
    g.addColorStop(1, "rgba(247,241,226,1)");
    ctx.fillStyle = g;
    ctx.fillRect(0, 252, POSTER_W, 600 - 252);
  }
  {
    const g = ctx.createLinearGradient(0, 0, POSTER_W * 0.62, 0);
    g.addColorStop(0, "rgba(247,241,226,0.85)");
    g.addColorStop(0.34, "rgba(247,241,226,0.33)");
    g.addColorStop(1, "rgba(247,241,226,0)");
    ctx.fillStyle = g;
    ctx.fillRect(0, 0, POSTER_W * 0.62, 600);
  }

  /* ── 顶栏 ── */
  const markX = 64;
  const markY = 56;
  ctx.save();
  ctx.shadowColor = "rgba(107,77,31,0.30)";
  ctx.shadowBlur = 18;
  ctx.shadowOffsetY = 6;
  ctx.fillStyle = "#FFFDF6";
  rr(ctx, markX, markY, 54, 54, 16);
  ctx.fill();
  ctx.restore();
  ctx.strokeStyle = "#E8DCC2";
  ctx.lineWidth = 1;
  rr(ctx, markX, markY, 54, 54, 16);
  ctx.stroke();
  if (mascot) ctx.drawImage(mascot, markX + 8, markY + 8, 38, 38);

  ctx.fillStyle = INK;
  ctx.font = serif(900, 31);
  spaced(ctx, "知穗", 132, 82, 31 * 0.04);
  ctx.fillStyle = GOLD;
  ctx.font = sans(500, 12);
  spaced(ctx, "你的 AI 学习伙伴", 132, 104, 12 * 0.22);

  ctx.font = sans(400, 13);
  ctx.fillStyle = "#7C6C55";
  const topRight = "学习工作台 · 分享主页";
  const trW = spaced(ctx, topRight, 836, 82, 13 * 0.06, "right");
  ctx.fillStyle = ART_GOLD;
  ctx.beginPath();
  ctx.arc(836 - trW - 9, 77.5, 2.5, 0, Math.PI * 2);
  ctx.fill();

  /* ── 标题区 ── */
  ctx.textAlign = "left";
  ctx.fillStyle = GOLD;
  ctx.font = sans(500, 13);
  spaced(ctx, "MY ZHISUI · 我的知穗主页", 64, 181, 13 * 0.24);

  ctx.fillStyle = INK;
  ctx.font = serif(900, 46);
  ctx.fillText("把每天的学习，", 64, 246);
  let hx = 64;
  const headSegs: [string, string][] = [
    ["攒成看得见的", INK],
    ["进步", GOLD],
    ["。", INK],
  ];
  for (const [part, color] of headSegs) {
    ctx.fillStyle = color;
    ctx.fillText(part, hx, 310);
    hx += ctx.measureText(part).width;
  }

  ctx.fillStyle = "#6C5D47";
  ctx.font = sans(400, 18);
  ctx.fillText("问问知穗、列好今日安排、把资料读薄。", 64, 366);
  ctx.fillText("扫码打开我的主页，一起开始今天。", 64, 398);

  /* ── 左侧竖排要点 ── */
  ctx.fillStyle = ART_GOLD;
  ctx.fillRect(64, 452, 44, 2);
  const points: [string, string, string][] = [
    ["问", "问问知穗", " · 拍照提问、梳理重点"],
    ["排", "今日安排", " · 到点提醒，不再忘事"],
    ["存", "学习资料", " · 公开知识库随时查"],
  ];
  points.forEach(([tag, strong, rest], i) => {
    const top = 474 + i * 52;
    ctx.save();
    ctx.fillStyle = "#FFFDF6";
    rr(ctx, 64, top, 34, 34, 12);
    ctx.fill();
    ctx.restore();
    ctx.strokeStyle = "#E6D8BD";
    ctx.lineWidth = 1;
    rr(ctx, 64, top, 34, 34, 12);
    ctx.stroke();
    ctx.fillStyle = GOLD;
    ctx.font = sans(700, 12);
    ctx.textAlign = "center";
    ctx.fillText(tag, 81, top + 22);
    ctx.textAlign = "left";
    ctx.font = sans(700, 16);
    ctx.fillStyle = INK;
    ctx.fillText(strong, 110, top + 23);
    const sw = ctx.measureText(strong).width;
    ctx.font = sans(400, 16);
    ctx.fillStyle = "#4A3C2A";
    ctx.fillText(rest, 110 + sw, top + 23);
  });

  // 署名：首字圆标 + 「xx 的知穗主页 · 今天也在学习」
  const ntY = 642;
  ctx.fillStyle = "#3A2F20";
  ctx.beginPath();
  ctx.arc(64 + 11, ntY + 11, 11, 0, Math.PI * 2);
  ctx.fill();
  ctx.fillStyle = "#F7F1E2";
  ctx.font = sans(700, 11);
  ctx.textAlign = "center";
  ctx.fillText((snap.name || "我").slice(0, 1), 64 + 11, ntY + 15);
  ctx.textAlign = "left";
  ctx.fillStyle = "#7C6C55";
  ctx.font = sans(400, 13);
  ctx.fillText(`${snap.name || "我"} 的知穗主页 · 今天也在学习`, 64 + 30, ntY + 16);

  /* ── 右侧主页截图卡 ── */
  drawPhone(ctx, snap, art, mascot, 514, 256, 338, 731);

  /* ── 底部扫码卡 ──
     二维码比设计稿的 236 盒放大到 318（码 280）：900 宽海报缩到 390 宽
     （微信聊天里的常见显示宽度）时，33 个模块仍有 ~3.7px/格，cv2 可稳定解出；
     236 盒缩到 390 宽只剩 2.4px/格，会扫不出来。 */
  const cardX = 56;
  const cardY = 1060;
  const cardW = 788;
  const cardH = 378;
  ctx.save();
  ctx.shadowColor = "rgba(92,67,28,0.30)";
  ctx.shadowBlur = 50;
  ctx.shadowOffsetY = 24;
  ctx.fillStyle = "#FFFDF6";
  rr(ctx, cardX, cardY, cardW, cardH, 30);
  ctx.fill();
  ctx.restore();
  ctx.strokeStyle = "#E7D9BD";
  ctx.lineWidth = 1;
  rr(ctx, cardX, cardY, cardW, cardH, 30);
  ctx.stroke();

  const boxX = cardX + 34;
  const boxY = cardY + 30;
  const boxS = 318;
  ctx.fillStyle = "#FFFFFF";
  rr(ctx, boxX, boxY, boxS, boxS, 22);
  ctx.fill();
  ctx.strokeStyle = "#EEE3CD";
  ctx.lineWidth = 1;
  rr(ctx, boxX, boxY, boxS, boxS, 22);
  ctx.stroke();

  // 二维码：318 白盒里居中画 280（H 级纠错，四周留白 + 外圈卡片纸色作静区）
  const qrSize = 280;
  const qrX = boxX + (boxS - qrSize) / 2;
  const qrY = boxY + (boxS - qrSize) / 2;
  ctx.save();
  ctx.imageSmoothingEnabled = false;
  ctx.drawImage(buildQr(SHARE_URL), qrX, qrY, qrSize, qrSize);
  ctx.restore();

  // 二维码中心吉祥物 logo
  const lx = boxX + boxS / 2;
  const ly = boxY + boxS / 2;
  ctx.save();
  ctx.shadowColor = "rgba(73,50,25,0.12)";
  ctx.shadowBlur = 8;
  ctx.shadowOffsetY = 2;
  ctx.fillStyle = "#FFFFFF";
  rr(ctx, lx - 31, ly - 31, 62, 62, 14);
  ctx.fill();
  ctx.restore();
  ctx.strokeStyle = "#EFE4CF";
  ctx.lineWidth = 1;
  rr(ctx, lx - 31, ly - 31, 62, 62, 14);
  ctx.stroke();
  if (icon) {
    ctx.save();
    rr(ctx, lx - 25, ly - 25, 50, 50, 10);
    ctx.clip();
    ctx.drawImage(icon, lx - 25, ly - 25, 50, 50);
    ctx.restore();
  }

  const tx = boxX + boxS + 34;
  ctx.textAlign = "left";
  ctx.fillStyle = GOLD;
  ctx.font = sans(500, 12);
  spaced(ctx, "SCAN TO OPEN", tx, 1145, 12 * 0.22);
  ctx.fillStyle = INK;
  ctx.font = serif(700, 31);
  ctx.fillText("扫码，来我的", tx, 1186);
  ctx.fillText("知穗主页看看", tx, 1228);
  ctx.fillStyle = "#6C5D47";
  ctx.font = sans(400, 15);
  ctx.fillText("微信或相机扫一扫，直接打开主页。", tx, 1269);
  ctx.fillText("也可以把这张卡片保存下来发给同学。", tx, 1296);

  ctx.fillStyle = "#2F2518";
  rr(ctx, tx, 1329, 126, 36, 18);
  ctx.fill();
  ctx.fillStyle = "#E3B155";
  ctx.beginPath();
  ctx.arc(tx + 17, 1347, 3, 0, Math.PI * 2);
  ctx.fill();
  ctx.fillStyle = "#FFF8E7";
  ctx.font = sans(500, 13);
  spaced(ctx, "myzhisui.cn", tx + 27, 1352, 13 * 0.04);

  /* ── 页脚 ── */
  ctx.fillStyle = "#8A7A62";
  ctx.font = sans(400, 12);
  spaced(ctx, "知穗 · 每天进步一点点", 64, 1474, 12 * 0.08);
  spaced(ctx, "myzhisui.cn · 分享自带主页", 836, 1474, 12 * 0.08, "right");

  return await new Promise<Blob>((resolve, reject) => {
    canvas.toBlob((b) => (b ? resolve(b) : reject(new Error("海报生成失败"))), "image/png");
  });
}
