"use client";

import NavIcon from "@/components/NavIcon";
import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import KbCover from "./KbCover";
import type { KbInfo } from "@/lib/types";

export default function LibraryPicker({libraries,selected,onPick,onClose,hint,pins=[],savePins}:{pins?:string[];savePins?:(ids:string[])=>boolean;hint?:string;libraries:KbInfo[];selected:string|null;onPick:(id:string)=>void;onClose:()=>void}) {
  const ref=useRef<HTMLDialogElement>(null);
  const [query,setQuery]=useState("");
  const [page,setPage]=useState(0);
  const [pending,setPending]=useState<string|null>(null);
  const [notice,setNotice]=useState("");
  function update(ids:string[]) {
    if (!savePins?.(ids)) {setNotice("无法保存，请检查浏览器存储权限");return;}
    setPending(null);
    setNotice("");
  }
  function pin(id:string) {
    if (pins.includes(id)) update(pins.filter(v=>v!==id));
    else if (pins.length<3) update([...pins,id]);
    else setPending(id);
  }
  const matches = useMemo(() => {
    const term = query.trim().toLocaleLowerCase();
    return libraries.filter(k => k.name.toLocaleLowerCase().includes(term))
      .sort((a,b) => Number(b.kb_id === selected) - Number(a.kb_id === selected));
  }, [libraries,query,selected]);
  const pages=Math.max(1,Math.ceil(matches.length/20));
  const current=Math.min(page,pages-1);
  useEffect(()=>{if(ref.current&&!ref.current.open){ref.current.showModal();if (window.matchMedia("(pointer:fine)").matches) ref.current.querySelector("input")?.focus();}},[]);
  if(typeof document==="undefined")return null;
  return createPortal(<dialog ref={ref} className="zs-library-picker" aria-label="选择资料库" onClose={onClose}>
    <header>
      <div><h2><NavIcon name="book"/>选择资料库 <small aria-live="polite">{matches.length}</small></h2>
        <p>{savePins ? "首页置顶 "+pins.length+"/3 · 未满时自动补齐" : hint ?? "选择后查看库内文件"}</p>
      </div>
      <button type="button" onClick={()=>ref.current?.close()} aria-label="关闭资料库选择">×</button>
    </header>
    {notice && <p role="alert">{notice}</p>}
    {pending && savePins ? <div className="kb-replace">
      <b>将「{libraries.find(k=>k.kb_id===pending)?.name}」置顶，替换哪一个？</b>
      {pins.map((id,i)=><button type="button" key={id} onClick={()=>update(pins.map(v=>v===id?pending:v))}>
        {i+1}　{libraries.find(k=>k.kb_id===id)?.name}
      </button>)}
      <button type="button" onClick={()=>setPending(null)}>取消</button>
    </div> : <>
    <label className="zs-library-search">
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
        <circle cx="10" cy="10" r="7"/><path d="m15 15 6 6"/>
      </svg>
      <input type="search" aria-label="搜索资料库名称" placeholder="搜索资料库" value={query}
        onChange={e=>{setQuery(e.target.value);setPage(0);}}/>
    </label>
    <div className="zs-library-results" key={current}>
      {matches.slice(current*20,(current+1)*20).map(k => {
        const active = selected === k.kb_id;
        const pinned=pins.includes(k.kb_id);
        return <div className="kb-choice" key={k.kb_id}><button type="button" aria-current={active || undefined}
          onClick={()=>{onPick(k.kb_id);ref.current?.close();}}>
          <KbCover name={k.name} className="zs-library-cover"/>
          <span className="zs-library-info">
            <strong title={k.name}>{k.name}</strong>
            <small>{k.files.length ? k.files.length + " 份资料" : "暂无资料"}{k.public && " · 公开"}</small>
          </span>
          {active ? <em>✓ 已选</em> : <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" aria-hidden="true"><path d="m9 6 6 6-6 6"/></svg>}
        </button>
          {savePins && <button type="button" className="kb-pin-action" aria-pressed={pinned}
            aria-label={(pinned?"取消置顶":"置顶")+k.name} onClick={()=>pin(k.kb_id)}>
            {pinned?"取消置顶":"置顶"}
          </button>}
        </div>;
      })}
      {!matches.length && <p className="zs-library-empty">没有找到匹配的资料库，换个名称试试。</p>}
    </div>
    {pages > 1 && <footer>
      <button disabled={current===0} onClick={()=>setPage(current-1)}>上一页</button>
      <span>{current+1} / {pages}</span>
      <button disabled={current+1===pages} onClick={()=>setPage(current+1)}>下一页</button>
    </footer>}
  </>}</dialog>,document.body);
}
