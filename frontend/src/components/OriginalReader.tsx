"use client";

import { useEffect, useRef, useState } from "react";
import type { PDFDocumentProxy } from "pdfjs-dist";

export async function readOriginal(url: string, signal: AbortSignal) {
  const res = await fetch(url, { credentials: "include", signal });
  if (res.status === 401) window.dispatchEvent(new Event("baomi:unauthorized"));
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    throw new Error(body?.detail || "读取失败，请重试或下载原件");
  }
  return res;
}

export default function OriginalReader({url, kind, title, onAskPage}: {url:string; kind:string; title:string; onAskPage?:(file:File,prompt:string)=>Promise<void>}) {
  const [rendered,setRendered] = useState(0);
  const [pdf,setPdf] = useState<PDFDocumentProxy>();
  const [image,setImage] = useState("");
  const [html,setHtml] = useState("");
  const [page,setPage] = useState(1);
  const [zoom,setZoom] = useState(100);
  const [error,setError] = useState("");
  const [attempt,retry] = useState(0);
  const [size,setSize] = useState(0);
  useEffect(()=>{
    const box = area.current;
    if (!box) return;
    const observer = new ResizeObserver(()=>setSize(v=>v+1));
    observer.observe(box);
    return ()=>observer.disconnect();
  },[attempt]);
  const canvas = useRef<HTMLCanvasElement>(null);
  const area = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const ctrl = new AbortController();
    const signal = ctrl.signal;
    let dispose = () => {};
    async function open() {
      const res = await readOriginal(url,signal);
      const blob = await res.blob();
      signal.throwIfAborted();
      if (kind === "image") {
        const src = URL.createObjectURL(blob);
        dispose = () => URL.revokeObjectURL(src);
        setImage(src);
      } else if (kind === "docx") {
        const {renderAsync} = await import("docx-preview");
        const host = document.createElement("div");
        await renderAsync(blob,host,undefined,{useBase64URL:true,renderAltChunks:false});
        signal.throwIfAborted();
        host.querySelectorAll("a").forEach(a=>a.removeAttribute("href"));
        setHtml(host.innerHTML);
      } else {
        const lib = await import("pdfjs-dist");
        lib.GlobalWorkerOptions.workerSrc = new URL("pdfjs-dist/build/pdf.worker.min.mjs", import.meta.url).toString();
        const data = await blob.arrayBuffer();
        signal.throwIfAborted();
        const task = lib.getDocument({data});
        dispose = () => { void task.destroy(); };
        const doc = await task.promise;
        if (!signal.aborted) setPdf(doc);
      }
    }
    open().catch(e => {
      if (!signal.aborted) setError(e.name === "Error" && /[\u4e00-\u9fff]/.test(e.message) ? e.message : "无法预览，请下载原件查看");
    });
    return () => {ctrl.abort(); dispose();};
  },[url,kind,attempt]);

  useEffect(() => {
    if (!pdf || !canvas.current || !area.current) return;
    const el = canvas.current;
    const box = area.current;
    box.scrollTo(0,0);
    let stopped = false;
    let cancel = () => {};
    pdf.getPage(page).then(p => {
      if (stopped) return;
      const base = p.getViewport({scale:1});
      const fit = base.width > base.height ? (box.clientHeight - 26) * base.width / base.height : 960;
      const width = Math.min(box.clientWidth - 24, fit) * zoom / 100;
      const scale = Math.min(width * Math.min(devicePixelRatio,2) / base.width,
        Math.sqrt(8000000 / base.width / base.height));
      const viewport = p.getViewport({scale});
      el.width = viewport.width;
      el.height = viewport.height;
      el.style.width = width + "px";
      const render = p.render({canvas:el,viewport});
      cancel = () => render.cancel();
      return render.promise.then(()=>{if (!stopped) setRendered(page);});
    }).catch(()=>{if (!stopped) setError("无法显示这一页，请下载原件");});
    return () => {stopped = true; cancel();};
  },[pdf,page,zoom,size]);

  if (error) return <div className="zr-message" role="alert">{error}
    <button className="pv-btn" onClick={()=>{setError("");retry(v=>v+1);}}>重试</button></div>;
  const ready = pdf || image || html;
  return <>
    <div className="zr-area" ref={area}>
      {!ready && <div className="zr-message" role="status">{kind==="print"?"正在准备打印版，首次打开需要一点时间…":"正在打开原件…"}</div>}
      {pdf && <canvas ref={canvas} aria-label={`第 ${page} 页`}/>}
      {/* Private blob URL, never send it to the image optimizer. */}
      {/* eslint-disable-next-line @next/next/no-img-element */}
      {image && <img src={image} alt="资料原图" style={{width:zoom+"%"}} onError={()=>setError("图片无法显示，请下载原件")}/>}
      {html && <iframe title="Word 图文预览" sandbox="" srcDoc={`<!doctype html><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:"><style>body{margin:0;zoom:${zoom/100}}.docx-wrapper{background:transparent!important;padding:8px!important}section.docx{max-width:100%;box-sizing:border-box}section.docx div:has(>img),section.docx img{max-width:100%!important;height:auto!important}@media(max-width:650px){section.docx{padding:18px!important;min-height:auto!important}}</style>${html}`}/>}
    </div>
    {pdf && onAskPage && <button className="zr-ask" disabled={rendered!==page} onClick={async ()=>{
      const el = canvas.current;
      if (!el) return;
      const blob = await new Promise<Blob|null>(resolve=>el.toBlob(resolve,"image/jpeg",0.92));
      if (blob) await onAskPage(new File([blob],`第${page}页.jpg`,{type:blob.type}),`请结合附图讲解《${title}》第 ${page} 页的重点。`);
    }}>基于第 {page} 页提问</button>}
    {ready && <div className="zr-tools">
      {pdf && <><button disabled={page===1} aria-label="上一页" onClick={()=>{setRendered(0);setPage(page-1);}}>‹</button>
        <span>{page} / {pdf.numPages}</span>
        <button disabled={page===pdf.numPages} aria-label="下一页" onClick={()=>{setRendered(0);setPage(page+1);}}>›</button></>}
      <button aria-label="缩小" disabled={zoom<=50} onClick={()=>setZoom(zoom-25)}>−</button>
      <button aria-label="重置缩放" onClick={()=>setZoom(100)}>{zoom}%</button>
      <button aria-label="放大" disabled={zoom>=300} onClick={()=>setZoom(zoom+25)}>+</button>
    </div>}
  </>;
}
