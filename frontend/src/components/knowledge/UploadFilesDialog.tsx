"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import {api} from "@/lib/api";
import "./upload-flow.css";
import CornIcon from "@/components/CornIcon";
import type { KbInfo } from "@/lib/types";

type Props = {
  open: boolean;
  sourceId?: string | null;
  refresh?: (id:string)=>Promise<void>;
  simple?: boolean;
  failure?: string|null;
  libraries: KbInfo[];
  initialLibraryId: string | null;
  accept: string;
  busy: boolean;
  onClose: () => void;
  onUpload: (files: File[], libraryId: string) => void;
  onImportUrl: (libraryId: string) => void;
  onImportConversation: (libraryId: string) => void;
  organize: (libraryId: string) => ReactNode;
};

function fileSize(bytes: number) {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export default function UploadFilesDialog({ failure, sourceId, refresh, simple, open, libraries, initialLibraryId, accept, busy, onClose, onUpload, onImportUrl, onImportConversation, organize }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const picker = useRef<HTMLInputElement>(null);
  const [chosenId, setChosenId] = useState<string | null>(null);
  const [step,go]=useState<"upload"|"choose"|"create">("upload")
  const [query,search]=useState("")
  const [name,rename]=useState("")
  const [problem,warn]=useState("")
  const [saving,save]=useState(false)
  const [source,setSource]=useState("")
  const libraryId = chosenId ?? libraries.find(l=>l.kb_id===initialLibraryId)?.kb_id ?? ""
  const selected=libraries.find(l=>l.kb_id===libraryId)
  useEffect(()=>{
    let live=true
    setSource("")
    if(open&&sourceId&&!libraries.some(l=>l.kb_id===sourceId))api.getOfficialKb(sourceId).then(d=>{
      if(live&&!d.mine)setSource(d.name)
    }).catch(()=>{})
    return ()=>{live=false}
  },[open,sourceId,libraries])
  async function create(copy=false){
    save(true);warn("")
    try{
      const data=copy&&sourceId?await api.forkPublicKb(sourceId):await api.createKb(name.trim())
      await refresh?.(data.kb_id)
      setChosenId(data.kb_id);go("upload");rename("");search("")
    }catch(e){warn(e instanceof Error?e.message:"创建失败，请重试")}finally{save(false)}
  }
  busy=busy||saving
  const [files, setFiles] = useState<File[]>([]);
  const [dragging, setDragging] = useState(false);
  const previousFocus = useRef<HTMLElement | null>(null);

  useEffect(() => {
    const el = dialog.current;
    if (!el) return;
    if (open && !el.open) {
      previousFocus.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
      el.showModal();
      el.querySelector<HTMLElement>("button,select,input")?.focus();
    } else if (!open && el.open) {
      el.close();
    }
  }, [open]);

  const addFiles = (incoming: FileList | File[] | null) => {
    if (!incoming) return;
    const next = Array.from(incoming);
    if (!next.length) return;
    setFiles((current) => {
      const names = new Set(current.map((file) => `${file.name}:${file.size}:${file.lastModified}`));
      return [...current, ...next.filter((file) => !names.has(`${file.name}:${file.size}:${file.lastModified}`))];
    });
    if (picker.current) picker.current.value = "";
  };

  if (typeof document === "undefined") return null;
  return createPortal(
    <dialog
      ref={dialog}
      className="zs-upload-dialog"
      aria-labelledby="zs-upload-title"
      onCancel={(event) => { event.preventDefault(); if (!busy) onClose(); }}
      onClose={() => {
        if (open) onClose();
        setChosenId(null);go("upload");search("");rename("");warn("");
        setDragging(false);
        setFiles([]);
        previousFocus.current?.focus();
      }}
    >
      <header className="zs-upload-head">
        <h2 id="zs-upload-title">{step==="upload"?"上传文件":step==="create"?"新建资料库":"选择资料库"}</h2>
        <button type="button" className="zs-upload-close" disabled={busy} aria-label="关闭" onClick={onClose}>×</button>
      </header>
      {(problem||failure)&&<p role="alert">{problem||failure}</p>}
      {step!=="upload"&&<button className="uf-link" disabled={busy} onClick={()=>{go("upload");warn("")}}>← 返回上传</button>}
      {step==="create"&&<form className="uf-form" onSubmit={e=>{e.preventDefault();if(name.trim()&&!busy)void create()}}>
        <label>资料库名称<input autoFocus value={name} maxLength={60} placeholder="例如 应用统计学复习" onChange={e=>rename(e.target.value)}/></label>
        <button className="btn btn-primary" disabled={!name.trim()||busy}>{saving?"正在创建…":"创建并选中"}</button>
      </form>}
      {step==="choose"&&<>
        <input type="search" placeholder="搜索我的资料库" value={query} onChange={e=>search(e.target.value)}/>
        <button className="uf-link" onClick={()=>go("create")}>＋ 新建资料库</button>
        <div className="uf-list">{libraries.filter(l=>l.name.toLowerCase().includes(query.trim().toLowerCase())).map(l=><button key={l.kb_id} onClick={()=>{setChosenId(l.kb_id);go("upload");search("")}}>{l.name}{libraryId===l.kb_id?" ✓":""}</button>)}</div>
      </>}
      {step==="upload"&&<>
      {source&&!chosenId&&<button disabled={busy} className="uf-target" onClick={()=>void create(true)}>复制「{source}」并继续上传 <small>使用嵌入额度</small></button>}
      <div className="uf-line">保存到<button disabled={busy} className="uf-link" onClick={()=>go("create")}>＋ 新建资料库</button></div>
      <button disabled={busy} className="uf-target" onClick={()=>go(libraries.length?"choose":"create")}>{selected?.name||(libraries.length?"选择我的资料库":"创建第一个资料库")} <span>›</span></button>
      <input
        ref={picker}
        type="file"
        multiple
        accept={accept}
        className="zs-upload-native-input"
        aria-label="选择上传文件"
        onChange={(event) => addFiles(event.target.files)}
      />
      <button type="button" disabled={busy} onClick={() => picker.current?.click()}
        className={`zs-upload-drop${dragging ? " is-dragging" : ""}`}
        onDragOver={(event) => { event.preventDefault(); setDragging(true); }}
        onDragLeave={(event) => { if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setDragging(false); }}
        onDrop={(event) => { event.preventDefault(); setDragging(false); addFiles(event.dataTransfer.files); }}
      >
        <span className="zs-upload-symbol"><CornIcon name="upload" /></span>
        <span className="zs-upload-choose">点击上传或拖动文件至此</span>
      </button>
      {files.length > 0 && (
        <section className="zs-upload-filelist" aria-label="待上传文件">
          <div className="zs-upload-filelist-head"><strong>待上传</strong><span>{files.length} 个文件</span></div>
          <ul>
            {files.map((file, index) => (
              <li key={`${file.name}:${file.size}:${file.lastModified}`}>
                <span className="zs-upload-filemark"><CornIcon name="notes" /></span>
                <span className="zs-upload-filename" title={file.name}>{file.name}<small>{fileSize(file.size)}</small></span>
                <button type="button" aria-label={`移除 ${file.name}`} disabled={busy} onClick={() => setFiles((current) => current.filter((_, i) => i !== index))}>×</button>
              </li>
            ))}
          </ul>
        </section>
      )}
      <details><summary>高级设置</summary>{organize(libraryId)}</details>
      {!simple&&<nav className="zs-upload-imports" aria-label="其他导入方式">
        <button type="button" disabled={busy || !libraryId} onClick={() => onImportUrl(libraryId)}><CornIcon name="link" />导入网页</button>
        <button type="button" disabled={busy || !libraryId} onClick={() => onImportConversation(libraryId)}><CornIcon name="plus" />从对话添加</button>
      </nav>}
      <footer className="zs-upload-footer">
        <button type="button" className="btn btn-ghost" disabled={busy} onClick={onClose}>取消</button>
        <button type="button" className="btn btn-primary" disabled={busy || files.length === 0 || !libraryId} onClick={() => onUpload(files, libraryId)}>
          {busy ? "正在上传…" : files.length ? `上传 ${files.length} 个文件` : "开始上传"}
        </button>
      </footer></>}
    </dialog>,
    document.body,
  );
}
