"use client";

import { useEffect, useRef, useState } from "react";
import { readBuddy, writeBuddy, BUDDY_EVENT, type BuddyPet } from "@/lib/buddy";

/**
 * 学习伙伴（对话输入框右上沿的贴纸）：两只可选，三态状态机共用。
 *
 *   小玉米 corn（默认，现役）：/study/buddy-{wave,read,peek}.svg —— 背景图，CSS 尺寸沿用旧值。
 *   五百万 cat（第二只，2026-12-26）：/study/wubaiwan-{greet,read,peek,peek-blink}.webp，
 *     槽位 78×78（≤740 手机 58×56）、right 44/12、底边压过输入框上沿 6/4（实测见
 *     docs/design/五百万吉祥物设计_2026-12-25/）。探个头叠一张闭眼帧做慢眨眼；
 *     深色模式在 workspace.css 里用一条滤镜提亮（不描边、不重画）。
 *
 * 状态（与小玉米原逻辑一致）：
 *   挂载 / 点击伙伴「打个招呼」→ 打招呼 1.8s 后自动落回「探个头」
 *   reading（发送中且流式尚无正文）→ 读课件（循环，出字/停止/失败即复位）
 *   平时 → 探个头
 *
 * 选项菜单（伙伴右上角「⋯」）：换成另一只 / 打个招呼 / 先隐藏伙伴；
 * 「×」仍然是隐藏。选择存 zs.buddy（见 lib/buddy.ts），隐藏仍按账号存
 * zhisui.buddy.hidden.<owner>（不改旧键语义）。
 */

const CORN_SRC: Record<string, string> = {
  wave: "/study/buddy-wave.svg",
  read: "/study/buddy-read.svg",
  peek: "/study/buddy-peek.svg",
};

const CAT_SRC: Record<"greet" | "read" | "peek", string> = {
  greet: "/study/wubaiwan-greet.webp",
  read: "/study/wubaiwan-read.webp",
  peek: "/study/wubaiwan-peek.webp",
};
const CAT_BLINK = "/study/wubaiwan-peek-blink.webp";

const CORN_LABEL = { reading: "正在查阅资料库", greet: "让小玉米趴回框上", peek: "和小玉米打个招呼" };
const CAT_LABEL = { reading: "五百万正在查阅资料库", greet: "五百万在打招呼", peek: "和五百万打个招呼" };

export default function StudyBuddy({ reading, owner }: { reading: boolean; owner: string }) {
  const key = "zhisui.buddy.hidden." + owner;
  const rootRef = useRef<HTMLDivElement | null>(null);
  const [hidden, setHidden] = useState(() => {
    try { return localStorage.getItem(key) === "1"; } catch { return false; }
  });
  const [pet, setPet] = useState<BuddyPet>(() => readBuddy());
  const [greet, setGreet] = useState(true);
  // 每次重新打招呼 +1：既是计时器依赖，也给猫的 <img> 换 key 让入场动画能重播
  const [nonce, setNonce] = useState(0);
  const [menu, setMenu] = useState(false);

  useEffect(() => {
    if (!greet) return;
    const t = window.setTimeout(() => setGreet(false), 1800);
    return () => window.clearTimeout(t);
  }, [greet, nonce, pet]);

  // 设置页 / 另一个标签页换了伙伴：本页立刻跟上
  useEffect(() => {
    const onBuddy = (e: Event) => setPet((e as CustomEvent<string>).detail === "cat" ? "cat" : "corn");
    window.addEventListener(BUDDY_EVENT, onBuddy);
    return () => window.removeEventListener(BUDDY_EVENT, onBuddy);
  }, []);

  // 菜单：点外面或按 Esc 收起（与全站浮层一致）
  useEffect(() => {
    if (!menu) return;
    const onDown = (e: PointerEvent) => {
      const el = rootRef.current;
      if (el && !el.contains(e.target as Node)) setMenu(false);
    };
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setMenu(false); };
    window.addEventListener("pointerdown", onDown);
    // 捕获阶段：页面里有别处会在 document 捕获层吞掉 Esc（不再冒泡到 window），
    // 挂在 window 捕获最早拿到，实测「按 Esc 菜单不关」就是这么来的。
    window.addEventListener("keydown", onKey, true);
    return () => {
      window.removeEventListener("pointerdown", onDown);
      window.removeEventListener("keydown", onKey, true);
    };
  }, [menu]);

  function change(next: boolean) {
    setHidden(next);
    try { localStorage.setItem(key, next ? "1" : "0"); } catch { /* 本次页面仍可切换 */ }
  }
  function restore() {
    change(false);
    setGreet(true);
    setNonce((n) => n + 1);
  }
  function greetNow() {
    setMenu(false);
    setGreet(true);
    setNonce((n) => n + 1);
  }
  function pickPet(next: BuddyPet) {
    setMenu(false);
    if (next === pet) return;
    writeBuddy(next);
    setPet(next);
    setGreet(true);
    setNonce((n) => n + 1);
  }
  if (hidden) return <button type="button" className="zs-restore" onClick={restore}>显示伙伴</button>;

  const pose = reading ? "read" : greet ? (pet === "cat" ? "greet" : "wave") : "peek";
  const label = reading
    ? (pet === "cat" ? CAT_LABEL.reading : CORN_LABEL.reading)
    : greet
      ? (pet === "cat" ? CAT_LABEL.greet : CORN_LABEL.greet)
      : (pet === "cat" ? CAT_LABEL.peek : CORN_LABEL.peek);
  const other: BuddyPet = pet === "cat" ? "corn" : "cat";

  return (
    <div ref={rootRef} className={`zs-buddy${menu ? " menu-open" : ""}`} data-pet={pet} data-pose={pose}>
      {pet === "cat" ? (
        <button type="button" className="buddy-main" aria-label={label} title={label} disabled={reading} onClick={greetNow}>
          <img key={`main-${pose}-${nonce}`} className="cat-main" src={CAT_SRC[pose as "greet" | "read" | "peek"]} alt="" draggable={false} />
          {pose === "peek" && <img key={`blink-${nonce}`} className="cat-blink" src={CAT_BLINK} alt="" draggable={false} />}
        </button>
      ) : (
        <button type="button" className="buddy-main" aria-label={label} title={label} disabled={reading}
          style={{ backgroundImage: `url(${CORN_SRC[pose]})` }} onClick={greetNow} />
      )}
      <div className="buddy-tools">
        <button type="button" className="buddy-more" aria-label="学习伙伴选项" title="学习伙伴选项"
          aria-haspopup="menu" aria-expanded={menu} onClick={() => setMenu((v) => !v)}>⋯</button>
        <button type="button" className="buddy-hide" aria-label="隐藏学习伙伴" title="隐藏学习伙伴" onClick={() => change(true)}>×</button>
      </div>
      {menu && (
        <div className="buddy-menu" role="menu" aria-label="学习伙伴选项">
          <button type="button" role="menuitem" onClick={() => pickPet(other)}>
            {other === "cat" ? "换成五百万" : "换回小玉米"}
          </button>
          <button type="button" role="menuitem" onClick={greetNow}>打个招呼</button>
          <button type="button" role="menuitem" onClick={() => { setMenu(false); change(true); }}>先隐藏伙伴</button>
        </div>
      )}
    </div>
  );
}
