"use client";

import NavIcon from "@/components/NavIcon";
import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import KbCover from "./KbCover";
import type { KbInfo } from "@/lib/types";

export default function LibraryPicker({libraries,selected,onPick,onClose,hint}:{hint?:string;libraries:KbInfo[];selected:string|null;onPick:(id:string)=>void;onClose:()=>void}) {
  const ref=useRef<HTMLDialogElement>(null);
  const [query,setQuery]=useState("");
  const [page,setPage]=useState(0);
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
        <p>{hint ?? "选择后查看库内文件"}</p>
      </div>
      <button type="button" onClick={()=>ref.current?.close()} aria-label="关闭资料库选择">×</button>
    </header>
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
        return <button type="button" key={k.kb_id} aria-current={active || undefined}
          onClick={()=>{onPick(k.kb_id);ref.current?.close();}}>
          <KbCover name={k.name} className="zs-library-cover"/>
          <span className="zs-library-info">
            <strong title={k.name}>{k.name}</strong>
            <small>{k.files.length ? k.files.length + " 份资料" : "暂无资料"}{k.public && " · 公开"}</small>
          </span>
          {active ? <em>✓ 已选</em> : <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" aria-hidden="true"><path d="m9 6 6 6-6 6"/></svg>}
        </button>;
      })}
      {!matches.length && <p className="zs-library-empty">没有找到匹配的资料库，换个名称试试。</p>}
    </div>
    {pages > 1 && <footer>
      <button disabled={current===0} onClick={()=>setPage(current-1)}>上一页</button>
      <span>{current+1} / {pages}</span>
      <button disabled={current+1===pages} onClick={()=>setPage(current+1)}>下一页</button>
    </footer>}
  </dialog>,document.body);
}
