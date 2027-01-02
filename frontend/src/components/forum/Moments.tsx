"use client";
import { useEffect, useRef, useState } from "react";
import { compressImage } from "@/lib/compressImage";
import { api, forumImgUrl } from "@/lib/api";
import type { ForumCat, PublicKbInfo } from "@/lib/types";
import ForumSelect from "./ForumSelect";
import "./moments.css";

export function Gallery({images,small=false}:{images:string[];small?:boolean}){
 const [index,select]=useState(0);
 const [zoom,scale]=useState(1);
 const [opened,setOpened]=useState(false);
 const dialog=useRef<HTMLDialogElement>(null);
 const touch=useRef({x:0,y:0,d:0,z:1});
 useEffect(()=>{if(opened)dialog.current?.showModal()},[opened]);
 if(!images.length)return null;
 function move(step:number){select(i=>(i+step+images.length)%images.length);scale(1)}
 return <div className={"moment-gallery"+(small?" moment-small":"")} data-count={images.length} onClick={e=>e.stopPropagation()}>
 {images.map((h,i)=><button type="button" key={h} aria-label={"查看第 "+(i+1)+" 张图"} onClick={()=>{select(i);scale(1);setOpened(true)}}>
 <img loading="lazy" src={forumImgUrl(h)} alt={"配图 "+(i+1)}/></button>)}
 {opened&&<dialog onClose={()=>setOpened(false)} ref={dialog} className="moment-light" aria-label="查看配图" onKeyDown={e=>{e.stopPropagation();if(e.key==="ArrowLeft")move(-1);if(e.key==="ArrowRight")move(1)}}>
 <header><span>{index+1} / {images.length}</span><button type="button" onClick={()=>dialog.current?.close()} aria-label="关闭大图">×</button></header>
 <div key={index} style={zoom>1?{touchAction:"pan-x pan-y"}:undefined} onDoubleClick={()=>scale(zoom>1?1:2)}
 onTouchStart={e=>{const a=e.touches[0],b=e.touches[1];touch.current={x:a.clientX,y:a.clientY,d:b?Math.hypot(a.clientX-b.clientX,a.clientY-b.clientY):0,z:zoom}}}
 onTouchMove={e=>{const a=e.touches[0],b=e.touches[1],s=touch.current;if(b&&s.d)scale(Math.max(1,Math.min(4,s.z*Math.hypot(a.clientX-b.clientX,a.clientY-b.clientY)/s.d)))}}
 onTouchEnd={e=>{const a=e.changedTouches[0],s=touch.current,dx=a.clientX-s.x;if(!s.d&&zoom===1&&Math.abs(dx)>50&&Math.abs(dx)>Math.abs(a.clientY-s.y))move(dx<0?1:-1)}}>
 <img src={forumImgUrl(images[index])} style={{width:zoom*100+"%",height:zoom*100+"%"}} alt="大图"/></div>
 <footer><button type="button" disabled={images.length<2} onClick={()=>move(-1)}>上一张</button><button type="button" onClick={()=>scale(zoom>1?1:2)}>{zoom>1?"还原":"放大"}</button><button type="button" disabled={images.length<2} onClick={()=>move(1)}>下一张</button></footer>
 </dialog>}</div>
}

export function Picker({images,change,max,busy,setBusy}:{images:string[];change:(v:string[])=>void;max:number;busy:boolean;setBusy:(v:boolean)=>void}){
 const [failed,fail]=useState<File[]>([]);
 const [message,msg]=useState("");
 const input=useRef<HTMLInputElement>(null);
 const drag=useRef(-1);
 const hold=useRef(0);
 const [moving,mark]=useState(-1);
 function reorder(from:number,to:number){
   if(from<0||to<0||busy)return;
   const next=[...images];next.splice(to,0,...next.splice(from,1));change(next);mark(-1);drag.current=-1;
 }
 async function upload(files:File[]){
  if(busy||!files.length)return;
  if(files.length+images.length>max){msg("最多 "+max+" 张，还可以选择 "+(max-images.length)+" 张");return}
  setBusy(true);msg("");const bad:File[]=[];const next=[...images];
  for(const file of files){
   try{const {hash}=await api.uploadForumImage((await compressImage(file)).file);
    if(!next.includes(hash)){next.push(hash);change([...next])}else msg("已跳过重复图片");
   }catch(e){bad.push(file);msg(e instanceof Error?e.message:"上传失败")}
  }
  fail(bad);setBusy(false);
 }
 useEffect(()=>{
  const paste=(e:ClipboardEvent)=>{if(e.clipboardData?.files.length){e.preventDefault();void upload(Array.from(e.clipboardData.files))}};
  document.addEventListener("paste",paste);return()=>document.removeEventListener("paste",paste);
 });
 return <div className={"moment-picker"+(max===3?" moment-reply":"")} onDragOver={e=>e.preventDefault()} onDrop={e=>{e.preventDefault();void upload(Array.from(e.dataTransfer.files))}}>
 <div>{images.map((h,i)=><div key={h} data-fm={i} className={moving===i?"moving":""} draggable={!busy}
 onDragStart={e=>{drag.current=i;e.dataTransfer.setData("text/plain",String(i))}} onDragEnd={()=>drag.current=-1}
 onDrop={e=>{if(drag.current>=0){e.stopPropagation();e.preventDefault();reorder(drag.current,i)}}}
 onTouchStart={()=>{hold.current=window.setTimeout(()=>mark(i),380)}} onTouchMove={()=>clearTimeout(hold.current)}
 onTouchCancel={()=>{clearTimeout(hold.current);mark(-1)}} onTouchEnd={e=>{clearTimeout(hold.current);const a=e.changedTouches[0];const item=document.elementFromPoint(a.clientX,a.clientY)?.closest<HTMLElement>("[data-fm]");if(item&&moving>=0)reorder(moving,Number(item.dataset.fm));mark(-1)}}>
 <img src={forumImgUrl(h)} draggable={false} alt={"已选图片 "+(i+1)}/>
 <button disabled={busy} type="button" aria-label={"移除图片 "+(i+1)} onClick={()=>change(images.filter(x=>x!==h))}>×</button>
 </div>)}
 {images.length<max&&<button type="button" disabled={busy} className="moment-add" onClick={()=>input.current?.click()} aria-label="添加图片">
 <svg viewBox="0 0 24 24" width="22" fill="none" stroke="currentColor" strokeWidth="1.6"><rect x="3" y="4" width="18" height="16" rx="3"/><circle cx="9" cy="9" r="1.5"/><path d="m4 17 5-4 3 2 4-4 5 5"/></svg>{max===3?"图片":images.length?images.length+" / 9":"添加图片"}</button>}</div>
 <input type="file" hidden accept="image/*" multiple ref={input} onChange={e=>{void upload(Array.from(e.target.files||[]));e.target.value=""}}/>
 {busy&&<small role="status">正在上传…</small>}
 {message&&<small role="alert">{message}</small>}
 {!!failed.length&&!busy&&<button type="button" onClick={()=>upload(failed)}>重试 {failed.length} 张</button>}
 </div>
}

export function Moment({cats,initial,uid,close,article,done}:{cats:ForumCat[];initial:string;uid:string;close:()=>void;article:()=>void;done:()=>void}){
 const key="forum-moment:"+uid;
 const allowed=cats.filter(c=>c.postable);
 const [draft,save]=useState(()=>{
   const blank={body:"",images:[] as string[],cat:allowed.find(c=>c.key===initial)?.key||allowed.find(c=>c.key==="other")?.key||allowed[0]?.key||"",tags:"",kb:""};
   try{return {...blank,...JSON.parse(localStorage.getItem(key)||"{}")} as typeof blank}catch{return blank}
 });
 const [libs,setLibs]=useState<PublicKbInfo[]>([]);
 const [busy,setBusy]=useState(false),[sending,send]=useState(false),[error,msg]=useState("");
 const modal=useRef<HTMLDialogElement>(null);
 useEffect(()=>{const d=modal.current!;d.showModal();return()=>d.close()},[]);
 useEffect(()=>{if(uid==="guest")return;let live=true;api.listPublicKbs().then(r=>{if(live)setLibs(r.kbs)}).catch(()=>{});return()=>{live=false}},[uid]);
 useEffect(()=>{
   // 板块列表是异步拉回来的：晚到时补默认板块；本地草稿里的旧板块已不可发时也回退，
   // 否则下拉框看着有选项、实际 state 是空串，发布按钮一直灰着。
   const ok=cats.filter(c=>c.postable);if(!ok.length)return;
   if(!ok.some(c=>c.key===draft.cat)){
     save(d=>({...d,cat:ok.find(c=>c.key===initial)?.key||ok.find(c=>c.key==="other")?.key||ok[0].key}));
   }
 },[cats,draft.cat,initial]);
 useEffect(()=>{try{localStorage.setItem(key,JSON.stringify(draft))}catch{}},[draft,key]);
 async function publish(){
  if(sending||busy)return;
  send(true);msg("");
  try{
   await api.createForumTopic({title:"",moment:true,body:draft.body.trim(),images:draft.images,cat:draft.cat,tags:draft.tags.split(/[\s#，,]+/).filter(Boolean),kb_id:draft.kb});
   try{localStorage.removeItem(key)}catch{}
   done()
  }catch(e){msg(e instanceof Error?e.message:"发布失败，请重试");send(false)}
 }
 return <dialog className="moment-dialog" ref={modal} aria-label="发动态" onCancel={e=>{e.preventDefault();if(!sending&&!busy)close()}}>
 <header><button disabled={sending||busy} onClick={close}>取消</button><strong>发动态</strong><button className="moment-publish" disabled={busy||sending||!draft.cat||(!draft.body.trim()&&!draft.images.length)} onClick={publish}>{sending?"发布中":"发布"}</button></header>
 <fieldset disabled={sending}>
 <textarea aria-label="动态内容" placeholder="分享此刻，或者聊聊今天学到了什么…" value={draft.body} maxLength={2000} onChange={e=>save({...draft,body:e.target.value})}/>
 <Picker images={draft.images} change={images=>save(d=>({...d,images}))} max={9} busy={busy} setBusy={setBusy}/>
 <label>发布板块<ForumSelect value={draft.cat} onChange={cat=>save({...draft,cat})} options={allowed.map(c=>({value:c.key,label:c.label}))} ariaLabel="发布板块" align="right" variant="bare"/></label>
 <label>话题<input placeholder="选填，空格分隔" value={draft.tags} onChange={e=>save({...draft,tags:e.target.value})}/></label>
 {!!libs.length&&<label>关联资料库<ForumSelect value={draft.kb} onChange={kb=>save({...draft,kb})} options={[{value:"",label:"不关联"},...libs.map(k=>({value:k.kb_id,label:k.name}))]} ariaLabel="关联资料库" align="right" variant="bare"/></label>}
 {error&&<p role="alert">{error}</p>}
 <button className="moment-write" disabled={busy} onClick={article}>写长文章 →</button>
 </fieldset></dialog>
}
