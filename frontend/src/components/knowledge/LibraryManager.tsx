"use client";
import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import type { KbInfo } from "@/lib/types";
import { knowledgeLink } from "@/lib/libraryPins";
import FilePreviewModal from "../FilePreviewModal";
import Organizer from "./Organizer";
import { fmtWhen } from "@/lib/time";
import KbCover from "./KbCover";
import "./library-manager.css";

type Props = {
  library: KbInfo;
  close: () => void;
  refresh: () => void;
  upload: () => void;
  remove: (name:string) => void;
  rebuild?: () => void;
  askPage?: (file:File,prompt:string)=>Promise<void>;
};
export default function LibraryManager({library, close, refresh, upload, remove, rebuild, askPage}:Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [query, search] = useState("");
  const [order, sort] = useState("recent");
  const [preview, open] = useState("");
  const {kb_id:id, name, files=[]} = library;
  const shown = files.filter(f=>f.name.toLowerCase().includes(query.trim().toLowerCase()));
  shown.sort((a,b)=>order==="name"?a.name.localeCompare(b.name,"zh-CN",{numeric:true}):Number(b.added_at)-Number(a.added_at));
  useEffect(()=>{
    const el=dialog.current!;
    el.showModal();
    const old=document.body.style.overflow;
    document.body.style.overflow="hidden";
    return ()=>{el.close();document.body.style.overflow=old};
  },[]);
  return createPortal(<dialog ref={dialog} className="rail-manager" aria-labelledby="rail-title"
    onCancel={e=>{e.preventDefault();if(preview)open("");else close()}}
    onClick={e=>{if(e.target===dialog.current)close()}}>
    <div className="rm-card" inert={!!preview}>
      <div className="rm-head">
        <KbCover name={name} className="rail-cover"/>
        <div><h2 id="rail-title">{name}</h2><small>{files.length} 份资料　·　{library.public?"公开资料库":"私有资料库"}</small></div>
        <button type="button" aria-label="关闭文件管理" onClick={close}>×</button>
      </div>
      <div className="rm-search">
        <label><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><circle cx="10" cy="10" r="7"/><path d="m15 15 6 6"/></svg>
        <input type="search" placeholder="搜索库内文件" aria-label="搜索库内文件" value={query} onChange={e=>search(e.target.value)}/></label>
        <select aria-label="文件排序" value={order} onChange={e=>sort(e.target.value)}><option value="recent">最近添加</option><option value="name">文件名称</option></select>
        <button className="rm-upload" onClick={upload}>上传文件</button>
      </div>
      <div className="rm-scroll">
        <Organizer id={id} title={name} names={files.map(f=>f.name)} results={shown.map(f=>f.name)}
          meta={Object.fromEntries(files.map(f=>[f.name,[f.chunks===0?"未识别正文":"已收录",f.added_at?fmtWhen(f.added_at):""]]))}
          query={query.trim()} open={open} remove={remove} upload={upload} refresh={refresh}/>
      </div>
      <div className="rm-foot"><a target="_blank" rel="noopener" href={knowledgeLink(id)}>完整资料库 ↗</a>
      {rebuild&&files.length>0&&<button onClick={()=>{if(window.confirm("重新处理全库资料可能消耗额度，并影响已有引用。确定继续？"))rebuild()}}>重新处理资料</button>}
      <button className="rm-done" onClick={close}>完成</button></div>
    </div>
    {preview&&dialog.current&&<FilePreviewModal portalHost={dialog.current} kbId={id} name={preview}
      chunks={files.find(f=>f.name===preview)?.chunks??null} onAskPage={askPage} onClose={()=>open("")}/>}
  </dialog>,document.body);
}
