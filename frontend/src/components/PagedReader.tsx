"use client";
import { useEffect, useRef, useState } from "react";
import type { PDFDocumentProxy } from "pdfjs-dist";
import { copyText } from "@/lib/useCopy";
import { useAuth } from "@/lib/hooks/useAuth";
import { readOriginal } from "./readOriginal";
import "./paged-reader.css";

type Props={onText?:()=>void;url:string;title:string;reading:boolean;initialPage?:number|null;onAskPage?:(f:File,p:string)=>Promise<void>};
type Layout={ratio:number;scan:boolean;blocks:{text?:string;box?:number[]}[]};

function endpoint(url:string){
 const u=new URL(url,location.origin);
 const pub=u.pathname.startsWith("/api/kb/public/");
 const parts=u.pathname.split("/");
 const id=parts[parts.length-2];
 const params=new URLSearchParams({name:u.searchParams.get("name")||"",public:String(pub),printable:String(u.searchParams.get("view")==="print")});
 if(u.searchParams.has("version"))params.set("version",u.searchParams.get("version")!);
 return "/api/kb/"+id+"/reader-page?"+params;
}

function Sheet({base,n,doc,reading,width}:{base:string;n:number;doc?:PDFDocumentProxy;reading:boolean;width:number}){
 const [layout,setLayout]=useState<Layout>();
 const [src,setSrc]=useState("");
 const [fail,setFail]=useState(false);
 const [retry,again]=useState(0);
 const [ocr,setOcr]=useState("");
 const [copy,setCopy]=useState("复制文字");
 const [plain,toggle]=useState(false);
 const path=base+"&page="+n;
 const {me}=useAuth();
 const uid=me?.user.id;
 useEffect(()=>{
  if(!uid)return;
  const c=new AbortController();
  let object="",cancel=()=>{};
  const image=async()=>{
    if(doc&&!reading){
      try{
        const page=await doc.getPage(n);
        if(c.signal.aborted)return;
        const v=page.getViewport({scale:1});
        const viewport=page.getViewport({scale:Math.min(width/v.width,3200/v.height,Math.sqrt(4800000/v.width/v.height))});
        const canvas=document.createElement("canvas");
        canvas.width=viewport.width;canvas.height=viewport.height;
        const job=page.render({canvas,viewport});cancel=()=>job.cancel();
        await job.promise;
        const b=await new Promise<Blob|null>(r=>canvas.toBlob(r,"image/jpeg",.94));
        canvas.width=0;
        if(b)return b;
      }catch{ /* 逐页回退 */ }
    }
    return (await readOriginal(path+"&width="+width,c.signal)).blob();
  };
  async function load(){
    setFail(false);
    const blob=await image();
    if(!blob||c.signal.aborted)return;
    object=URL.createObjectURL(blob);setSrc(object);
    if(reading){
      try{const info=await (await readOriginal(path+"&mode=read",c.signal)).json();
       if(!c.signal.aborted)setLayout(info);
      }catch{ /* 保留原页 */ }
    }
  }
  load().catch(()=>{if(!c.signal.aborted)setFail(true)});
  return ()=>{c.abort();cancel();URL.revokeObjectURL(object)};
 },[uid,path,doc,reading,retry,width]);
 if(fail)return <button className="pg-retry" onClick={()=>again(retry+1)}>第 {n} 页加载失败，重试</button>;
 if(!src)return <div className="pg-loading">正在打开第 {n} 页…</div>;
 return <>
 {reading&&layout&&layout.blocks.length>0&&!plain&&!layout.scan?
 <article>{layout.blocks.map(({box,text},i)=>box?
 <div key={i} style={{overflow:"hidden",aspectRatio:String(layout.ratio*box[2]/box[3]),margin:"0.32em 0"}}>
 <img onError={()=>setFail(true)} alt={"第 "+n+" 页图文"} src={src} style={{width:100/box[2]+"%",transform:"translate(-"+box[0]*100+"%,-"+box[1]*100+"%)"}}/></div>:
 /^(第.{1,8}[章节]|[一二三四五六七八九十]+、)/.test(text||"")?<h3 key={i}>{text}</h3>:<p key={i}>{text}</p>)}</article>:
 <img src={src} onError={()=>setFail(true)} alt={"第 "+n+" 页"}/>}
 {reading&&layout&&!layout.scan&&layout.blocks.length>0&&<button onClick={()=>toggle(!plain)}>{plain?"返回阅读":"查看原页"}</button>}
 {reading&&layout?.blocks.some(b=>b.text)&&<button onClick={async()=>setCopy(await copyText(layout.blocks.map(b=>b.text).filter(Boolean).join("\n"))?"已复制本页文字":"请手动选择文字")}>{copy}</button>}
 {reading&&layout?.scan&&<><button onClick={async()=>{setOcr("识别中…");try{setOcr((await (await readOriginal(path+"&mode=ocr",new AbortController().signal)).json()).text||"未识别到文字")}catch{setOcr("暂时无法识别，请查看原页")}}}>识别本页文字</button><p>{ocr}</p></>}
 </>;
}

export default function PagedReader({onText,url,title,reading,initialPage,onAskPage}:Props){
 const uid=useAuth().me?.user.id;
 const [base,setBase]=useState("");
 const [doc,setDoc]=useState<PDFDocumentProxy>();
 const [count,total]=useState(0),[page,setPage]=useState(1),[zoom,setZoom]=useState(100);
 const [ratio,setRatio]=useState(.707),[error,setError]=useState(false),[retry,again]=useState(0);
 const [askError,notify]=useState(false);
 const [immersive,hide]=useState(false),[rail,show]=useState(false);
 const target=useRef(0);
 const area=useRef<HTMLDivElement>(null);
 const key="reader:"+uid+":"+url;
 const touch=useRef(0),start=useRef(100),timer=useRef<number>(0);
 function jump(n:number){
  n=Math.max(1,Math.min(count,Math.round(n)||1));setPage(n);
  target.current=n;
  const el=area.current?.children[n-1] as HTMLElement;
  if(el&&area.current)area.current.scrollTop=el.offsetTop;
 }
 useEffect(()=>{
  if(!uid)return;
  const ctrl=new AbortController();
  let destroy=()=>{};
  async function open(){
    const route=endpoint(url);setBase(route);setError(false);
    let pages=0;
    if(!reading&&/Android/i.test(navigator.userAgent)){
      try{
        const info=await (await readOriginal(route+"&mode=info",ctrl.signal)).json();
        if(ctrl.signal.aborted)return;
        pages=info.count;setRatio(info.ratio);
      }catch{ /* 若页面转换服务不可用，再尝试设备渲染 */ }
    }
    if(!reading&&!pages){
     try{
      const pdf=await import("pdfjs-dist");
      pdf.GlobalWorkerOptions.workerSrc=new URL("pdfjs-dist/build/pdf.worker.min.mjs",import.meta.url).toString();
      const data=await (await readOriginal(url,ctrl.signal)).arrayBuffer();
      if(ctrl.signal.aborted)return;
      const task=pdf.getDocument({data});destroy=()=>{void task.destroy()};
      const d=await task.promise;
      const v=(await d.getPage(1)).getViewport({scale:1});
      if(ctrl.signal.aborted)return;
      setDoc(d);pages=d.numPages;setRatio(v.width/v.height);
     }catch{destroy()}
    }
    if(!pages){
      const info=await (await readOriginal(route+"&mode=info",ctrl.signal)).json();
      if(ctrl.signal.aborted)return;
      pages=info.count;setRatio(info.ratio);
    }
    let saved=1;
    try{saved=Number(localStorage.getItem(key))||1}catch{}
    target.current=Math.max(1,Math.min(initialPage||saved,pages));setPage(target.current);total(pages);
  }
  open().catch(()=>{if(!ctrl.signal.aborted)setError(true)});
  return ()=>{ctrl.abort();destroy();clearTimeout(timer.current)};
 },[url,uid,key,initialPage,retry,reading]);
 useEffect(()=>{
  const scroller=area.current;
  if(!scroller||!count||typeof ResizeObserver==="undefined")return;
  const ro=new ResizeObserver(()=>{
    if(target.current===page){
      const node=scroller.children[page-1] as HTMLElement;
      if(node)scroller.scrollTop=node.offsetTop;
    }
  });
  Array.from(scroller.children).slice(Math.max(0,page-4),page).forEach(node=>ro.observe(node));
  return ()=>ro.disconnect();
 },[page,count]);
 useEffect(()=>{
  if(!area.current||!count)return;
  const a=area.current;
  const current=a.children[page-1] as HTMLElement;
  if(current&&(current.offsetTop>a.scrollTop+a.clientHeight*.35||current.offsetTop+current.offsetHeight<=a.scrollTop))a.scrollTop=current.offsetTop;
  try{localStorage.setItem(key,String(page))}catch{}
 },[page,count,key,zoom,rail]);
 if(error)return <div className="zr-message" role="alert">暂时无法打开文档，请检查网络或文件权限<button onClick={()=>again(retry+1)}>重新加载</button>{onText&&<button onClick={onText}>查看可用文字</button>}</div>;
 if(!count)return <div className="zr-message" role="status">正在打开文档…</div>;
 const width=zoom>125?2200:1440;
 return <div className={"pg-view"+(immersive?" pg-focus":"")} onKeyDown={e=>{
 if(e.target instanceof HTMLInputElement)return;
 if(e.key==="Escape"&&immersive){hide(false);return}
 if(e.key==="PageDown"||e.key==="PageUp"||e.key==="ArrowDown"||e.key==="ArrowUp")target.current=0;
 if(e.key==="ArrowRight")jump(page+1);if(e.key==="ArrowLeft")jump(page-1);
 }}>
 <div className="pg-main">
 {rail&&<aside>{Array.from({length:count},(_,i)=><button key={i} onClick={()=>jump(i+1)} aria-current={page===i+1}>
 {Math.abs(i+1-page)<=3&&<img alt="" src={base+"&width=240&page="+(i+1)}/>}第 {i+1} 页</button>)}</aside>}
 <div className="pg-scroll" ref={area} tabIndex={0} onPointerDown={()=>target.current=0} onWheel={()=>target.current=0} onScroll={e=>{
 const a=e.currentTarget;
 // Find the page geometrically, even when a floating control covers the viewport.
 let lo=0,hi=count-1;
 const probe=a.scrollTop+a.clientHeight*.35;
 while(lo<hi){
   const mid=Math.ceil((lo+hi)/2);
   if((a.children[mid] as HTMLElement).offsetTop<=probe)lo=mid;
   else hi=mid-1;
 }
 if(!target.current || Math.abs(a.scrollTop-(a.children[target.current-1] as HTMLElement).offsetTop)>a.clientHeight){
   target.current=0;
   setPage(a.scrollTop+a.clientHeight>=a.scrollHeight-2?count:lo+1);
 }
 }} onTouchStart={e=>{if(e.touches.length===2){const a=e.touches[0],b=e.touches[1];touch.current=Math.hypot(a.clientX-b.clientX,a.clientY-b.clientY);start.current=zoom}}}
 onTouchMove={e=>{if(e.touches.length===2&&touch.current){const a=e.touches[0],b=e.touches[1];setZoom(Math.min(300,Math.max(50,Math.round(start.current*Math.hypot(a.clientX-b.clientX,a.clientY-b.clientY)/touch.current))))}}}
 onClick={e=>{
 if((e.target as HTMLElement).closest("button")||window.getSelection()?.toString())return;
 clearTimeout(timer.current);
 if(e.detail===2)setZoom(zoom===100?175:100);
 else timer.current=window.setTimeout(()=>hide(v=>!v),300);
 }}>
 {Array.from({length:count},(_,i)=><section key={i} data-sheet={i+1} style={{width:zoom+"%",maxWidth:9*zoom+"px",aspectRatio:reading&&Math.abs(i+1-page)<=2?undefined:String(ratio),fontSize:17*zoom/100+"px"}}>
 {Math.abs(i+1-page)<=2&&<Sheet base={base} n={i+1} doc={doc} reading={reading} width={width}/>}
 </section>)}
 </div></div>
 {!immersive&&<><div className="zr-tools">
 <button className="pg-index" aria-pressed={rail} onClick={()=>show(!rail)}>缩略图</button>
 <button disabled={page===1} onClick={()=>jump(page-1)} aria-label="上一页">‹</button>
 <input key={page} aria-label="页码" inputMode="numeric" defaultValue={page} onBlur={e=>jump(+e.currentTarget.value)} onKeyDown={e=>{if(e.key==="Enter")e.currentTarget.blur()}}/> / {count}
 <button disabled={page===count} onClick={()=>jump(page+1)} aria-label="下一页">›</button>
 <button onClick={()=>setZoom(Math.max(50,zoom-25))}>−</button><button aria-label="重置缩放" onClick={()=>setZoom(100)}>{zoom}%</button><button onClick={()=>setZoom(Math.min(300,zoom+25))}>+</button>
 </div>
 {onAskPage&&<button className="zr-ask" onClick={async()=>{
 try{notify(false);const res=await readOriginal(base+"&page="+page,new AbortController().signal);
 await onAskPage(new File([await res.blob()],"第"+page+"页.jpg",{type:"image/jpeg"}),"请结合附图讲解《"+title+"》第 "+page+" 页的重点。")}catch{notify(true)}
 }}>{askError?"未能发送，点此重试":"基于第 "+page+" 页提问"}</button>}</>}
 </div>
}
