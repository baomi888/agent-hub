"use client";

import { useState } from "react";

export default function StudyBuddy({reading, owner}:{reading:boolean; owner:string}) {
  const key = "zhisui.buddy.hidden." + owner;
  const [hidden, setHidden] = useState(() => {
    try { return localStorage.getItem(key) === "1"; } catch { return false; }
  });
  const [peek, setPeek] = useState(false);
  function change(next:boolean) {
    setHidden(next);
    try { localStorage.setItem(key,next ? "1" : "0"); } catch { /* 本次页面仍可切换 */ }
  }
  if (hidden) return <button type="button" className="zs-restore" onClick={()=>change(false)}>显示伙伴</button>;
  const pose = reading ? "read" : peek ? "peek" : "wave";
  const label = reading ? "正在查阅资料库" : peek ? "让小玉米招手" : "让小玉米探头";
  return <div className="zs-buddy" data-pose={pose}>
    <button type="button" aria-label={label} title={label} disabled={reading}
      style={{backgroundImage:"url(/study/buddy.svg#"+pose+")"}} onClick={()=>setPeek(!peek)}/>
    <button type="button" aria-label="隐藏学习伙伴" title="隐藏学习伙伴" onClick={()=>change(true)}>×</button>
  </div>;
}
