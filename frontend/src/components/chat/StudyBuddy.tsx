"use client";

import { useEffect, useRef, useState } from "react";
import { readBuddy, writeBuddy, BUDDY_EVENT, type BuddyPet } from "@/lib/buddy";

import CatMotion, { poses } from "./CatMotion";

const CORN_SRC: Record<string, string> = {
  wave: "/study/buddy-wave.svg",
  read: "/study/buddy-read.svg",
  peek: "/study/buddy-peek.svg",
};

const CORN_LABEL = { reading: "正在查阅资料库", greet: "让小玉米趴回框上", peek: "和小玉米打个招呼" };
export default function StudyBuddy({ reading, owner }: { reading: boolean; owner: string }) {
  const key = "zhisui.buddy.hidden." + owner;
  const rootRef = useRef<HTMLDivElement | null>(null);
  const [hidden, setHidden] = useState(() => {
    try { return localStorage.getItem(key) === "1"; } catch { return false; }
  });
  const [pet, setPet] = useState<BuddyPet>(() => readBuddy());
  const [greet, setGreet] = useState(true);
  const [chosen, setChosen] = useState(0);
  const sizeKey = "zhisui.buddy.size." + owner;
  const [size,setSize] = useState(()=>{
    try {
      const saved = Number(localStorage.getItem(sizeKey));
      if (saved >= 70 && saved <= 150) return saved;
    } catch { /* 仅当前页面 */ }
    return 100;
  });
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

  const pose = reading ? "read" : greet ? "wave" : "peek";
  const catPose = reading ? 5 : greet ? 3 : chosen;
  const label = pet === "cat" ? "五百万 · " + poses[catPose] + "，点击切换动作"
    : reading ? CORN_LABEL.reading : greet ? CORN_LABEL.greet : CORN_LABEL.peek;
  function selectPose(i: number) {
    setGreet(false);
    setChosen(i);
    setMenu(false);
  }
  const other: BuddyPet = pet === "cat" ? "corn" : "cat";

  return (
    <div ref={rootRef} className={`zs-buddy${menu ? " menu-open" : ""}`} data-pet={pet} data-pose={pet === "cat" ? poses[catPose] : pose}
      style={pet === "cat" ? {width: `clamp(${size*.70}px, ${size*.085}vw, ${size*.98}px)`,height:"auto",aspectRatio:"5 / 4"} : undefined}>
      {pet === "cat" ? (
        <button type="button" className="buddy-main" aria-label={label} title={label} disabled={reading} onClick={()=>selectPose((catPose+1)%poses.length)}>
          <CatMotion pose={catPose}/>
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
          {pet === "cat" && <>
            <label className="cat-size">形象大小　{size}%
              <input type="range" aria-label="五百万形象大小" min="70" max="150" step="5" value={size}
                onChange={e=>{
                  setSize(Number(e.target.value));
                  try { localStorage.setItem(sizeKey,e.target.value); } catch { /* 仅当前页面 */ }
                }}/>
            </label>
            <div className="cat-poses">{poses.map((name,i)=>
              <button type="button" key={name} role="menuitemradio" disabled={reading}
                aria-checked={catPose===i} onClick={()=>selectPose(i)}>{name}</button>)}</div>
          </>}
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
