"use client";

import { useEffect, useState } from "react";

/**
 * 学习伙伴（知穗玉米小人）：三种姿态各自独立成文件，避免 iOS Safari 的
 * CSS 背景 SVG 不走 #fragment :target、永远只显示第一种姿态。
 *   一开始 → buddy-wave（打招呼）
 *   思考中 → buddy-read（读课件）
 *   平时   → buddy-peek（趴在输入框沿上探个头）
 */
export default function StudyBuddy({reading, owner}:{reading:boolean; owner:string}) {
  const key = "zhisui.buddy.hidden." + owner;
  const [hidden, setHidden] = useState(() => {
    try { return localStorage.getItem(key) === "1"; } catch { return false; }
  });
  const [greet, setGreet] = useState(true);
  useEffect(() => {
    if (!greet) return;
    const t = window.setTimeout(() => setGreet(false), 1800);
    return () => window.clearTimeout(t);
  }, [greet]);
  function change(next:boolean) {
    setHidden(next);
    try { localStorage.setItem(key,next ? "1" : "0"); } catch { /* 本次页面仍可切换 */ }
  }
  if (hidden) return <button type="button" className="zs-restore" onClick={()=>change(false)}>显示伙伴</button>;
  const pose = reading ? "read" : greet ? "wave" : "peek";
  const label = reading ? "正在查阅资料库" : greet ? "让小玉米趴回框上" : "和小玉米打个招呼";
  return <div className="zs-buddy" data-pose={pose}>
    <button type="button" aria-label={label} title={label} disabled={reading}
      style={{backgroundImage:`url(/study/buddy-${pose}.svg)`}} onClick={()=>setGreet(v=>!v)}/>
    <button type="button" aria-label="隐藏学习伙伴" title="隐藏学习伙伴" onClick={()=>change(true)}>×</button>
  </div>;
}
