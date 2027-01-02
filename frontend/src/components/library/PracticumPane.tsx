"use client";
import {useEffect,useState,useRef} from "react";
import Link from "next/link";
import {useAuth} from "@/lib/hooks/useAuth";
import KbBoard from "@/components/library/KbBoard";
import PublicFiles from "@/components/library/PublicFiles";
import {useRouter} from "next/navigation";
import CornIcon from "@/components/CornIcon";
import KbCover from "@/components/knowledge/KbCover";
import {officialCourseTheme} from "@/components/library/courseThemes";
import "@/components/library/public-files.css";
import "@/app/library/practice/practice.css";
type Course={id:string;title:string;intro:string;requirements?:string;requirementSource?:string;kb_id?:string;indexed?:boolean;uploaded_at:string;favorited:boolean;favorites:number;posts:number};
type Case={id:string;course:string;title:string;intro:string;author:string;major:string;pages:number;video:boolean;sources:{id:string;name:string}[];note:string;videoNote:string};
export default function Practice({embedded=false}:{embedded?:boolean}){
 const {me,loading}=useAuth();const [data,setData]=useState<{courses:Course[];cases:Case[]}|null>(null),[course,setCourse]=useState(""),[item,setItem]=useState(""),[view,setView]=useState(""),[page,setPage]=useState(0),[code,setCode]=useState(""),[source,setSource]=useState("0"),[err,setErr]=useState("");
 const router=useRouter();
 const positions=useRef<Record<string,number>>({});
 const uid=me?.user?.id;
 function navigate(nextCourse:string,nextItem="",nextView=""){
  positions.current[course+":"+item]=window.scrollY;
  const u=new URL(location.href);u.searchParams.set("category","practice");
  for(const [k,v] of Object.entries({course:nextCourse,case:nextItem,view:nextView})){if(v)u.searchParams.set(k,v);else u.searchParams.delete(k)}
  if(u.href!==location.href)history.pushState(history.state,"",u);
  setCourse(nextCourse);setItem(nextItem);setView(nextView);setPage(0);
  requestAnimationFrame(()=>window.scrollTo(0,positions.current[nextCourse+":"+nextItem]||0));
 }
 useEffect(()=>{const restore=()=>{const q=new URLSearchParams(location.search);const id=q.get("course")||"";setCourse(id);setItem(q.get("case")||"");setView(q.get("view")||"");setBoard(id);if(id)void request("/courses/"+id+"/comments").then(r=>setPosts(r.items)).catch(()=>{});requestAnimationFrame(()=>window.scrollTo(0,positions.current[id+":"+(q.get("case")||"")]||0))};restore();window.addEventListener("popstate",restore);return()=>window.removeEventListener("popstate",restore)},[]);

 const [board,setBoard]=useState(""),[posts,setPosts]=useState<{id:string;text:string;author:string;created:string;mine:boolean}[]>([]),[draft,setDraft]=useState(""),[busy,setBusy]=useState(""),[feedback,setFeedback]=useState("");
 async function request(path:string,method="GET",body?:unknown){const r=await fetch("/api/practicum"+path,{method,credentials:"include",headers:body?{"Content-Type":"application/json"}:undefined,body:body?JSON.stringify(body):undefined});if(r.status===401)window.dispatchEvent(new Event("baomi:unauthorized"));if(!r.ok)throw Error("操作未完成，请重试");return r.json()}
 async function toggleFavorite(x:Course){setBusy(x.id);setFeedback("");try{const r=await request("/courses/"+x.id+"/favorite","PUT",{favorited:!x.favorited});setData(d=>d?{...d,courses:d.courses.map(c=>c.id===x.id?{...c,...r}:c)}:d)}catch(e){setFeedback((e as Error).message)}finally{setBusy("")}}
 async function showBoard(id:string,focus=true){navigate(id);setBoard(id);setDraft("");setPosts([]);setFeedback("");try{const r=await request("/courses/"+id+"/comments");setPosts(r.items);if(focus)requestAnimationFrame(()=>document.getElementById("practicum-comments")?.scrollIntoView({behavior:"smooth",block:"start"}))}catch(e){setFeedback((e as Error).message)}}
 async function submitComment(){if(!draft.trim())return;setBusy("post");setFeedback("");try{await request("/courses/"+board+"/comments","POST",{text:draft});const r=await request("/courses/"+board+"/comments");setPosts(r.items);setDraft("");setData(d=>d?{...d,courses:d.courses.map(c=>c.id===board?{...c,posts:c.posts+1}:c)}:d)}catch(e){setFeedback((e as Error).message)}finally{setBusy("")}}
 async function deleteComment(id:string){setBusy(id);try{await request("/courses/"+board+"/comments/"+id,"DELETE");setPosts(p=>p.filter(x=>x.id!==id));setData(d=>d?{...d,courses:d.courses.map(c=>c.id===board?{...c,posts:Math.max(0,c.posts-1)}:c)}:d)}catch(e){setFeedback((e as Error).message)}finally{setBusy("")}}

 useEffect(()=>{if(!uid)return;let active=true;fetch("/api/practicum",{credentials:"include"}).then(async r=>{if(r.status===401)window.dispatchEvent(new Event("baomi:unauthorized"));if(!r.ok)throw Error("暂时无法读取实训资料");return r.json()}).then(d=>{if(active)setData(d)}).catch(e=>{if(active)setErr(e.message)});return()=>{active=false}},[uid]);
 useEffect(()=>{if(!uid||!item||view!=="code")return;let active=true;setCode("");fetch("/api/practicum/"+item+"/resource/code"+source,{credentials:"include"}).then(async r=>{if(r.status===401)window.dispatchEvent(new Event("baomi:unauthorized"));if(!r.ok)throw Error("源码读取失败");return r.json()}).then(d=>{if(active)setCode(d.text)}).catch(e=>{if(active)setCode(e.message)});return()=>{active=false}},[uid,item,view,source]);
 const c=data?.courses.find(x=>x.id===course),a=data?.cases.find(x=>x.id===item);
 const works=data?.cases.filter(x=>x.course===course)||[];
 const count=(x:Case)=>(x.pages?1:0)+x.sources.length+(x.video?1:0);
 function open(id:string,v=""){navigate(course,id,v);setSource("0");setPage(0)}
 if(loading)return <p>正在确认登录状态…</p>;
 if(!me)return <p><Link href="/login">登录后查看实训案例</Link></p>;
 return <div className={embedded?"practicum-embedded pub-detail":"lib-root pub-detail practicum-root"}>{!embedded&&<header className="pd-top"><Link href="/library">‹ 公开知识库</Link></header>}<main className={embedded?"practicum-content":"lib-main practicum-content"}>
 {err?<p role="alert">{err}</p>:!data?<p>正在读取课程…</p>:<>
 {course&&<nav className="practicum-crumb"><button onClick={()=>{navigate("");setBoard("")}}>‹ 返回实训案例</button><span> / </span><button onClick={()=>{open("");void showBoard(course,false)}}>{c?.title}</button>{a&&<span> / {a.title}</span>}</nav>}
 {!course?<section className="lib-pane"><ul className="lib-shares">{data.courses.map(x=>{const theme=officialCourseTheme(x.title);const cases=data.cases.filter(a=>a.course===x.id);return <li key={x.id} className="lib-share-card practicum-library-card">
 <div className="lib-sc-head"><KbCover name={x.title} className="sm" palette={theme.palette} label={theme.label} art={theme.art}/><div className="lib-sc-id"><b>{x.title}</b><span>{new Date(x.uploaded_at).toLocaleString("zh-CN",{month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",hour12:false})} 入库</span></div></div>
 <p className="lib-sc-desc">{x.intro}</p>
 <p className="practicum-card-count">{cases.length} 个案例 · {cases.reduce((n,a)=>n+count(a),0)} 份资料</p>
 <div className="practicum-card-actions"><button className={"lib-fav-btn"+(x.favorited?" on":"")} title={x.favorited?"取消收藏":"收藏"} disabled={busy===x.id} aria-pressed={x.favorited} aria-label={(x.favorited?"取消收藏":"收藏")+x.title} onClick={()=>void toggleFavorite(x)}><CornIcon name="star" className="h-4 w-4"/>{x.favorites>0&&<span className="lib-fav-n">{x.favorites}</span>}</button><button className="lib-ghost" onClick={()=>void showBoard(x.id)}>留言</button><button className="lib-ghost practicum-view" onClick={()=>void showBoard(x.id,false)}>查看资料 →</button></div>
 </li>})}</ul>
 {feedback&&<p role="alert">{feedback}</p>}
 </section>:<>
 <div className="pd-grid"><section className="pd-info"><div className="pd-cover"><KbCover name={c!.title} className="lg lib-hero-cover"/><div className="pd-name"><span className="lib-badge-off">官方实训案例</span><h2>{a?.title||c?.title}</h2><p>{a?a.author+" · "+a.major:works.length+" 个案例 · "+works.reduce((n,a)=>n+count(a),0)+" 份资料"} · 在线阅读</p></div></div><p className="pd-desc">{a?.intro||c?.intro}</p><div className="pd-actions"><button className="pd-ask" disabled={!c?.indexed} onClick={()=>router.push("/?draftKb="+encodeURIComponent(c!.kb_id!)+"&kbname="+encodeURIComponent(c!.title))}>基于资料提问</button></div><details className="practicum-requirements"><summary>实训要求与提交清单</summary><p>{c?.requirements}</p></details></section>
 <PublicFiles key={course+item} files={(a?[a]:works).flatMap(w=>[
 ...(w.video?[{name:w.title+"/作品演示与讲解.mp4",trail:[{title:w.title,group:false}],caseId:w.id,kind:"video",source:"",added_at:new Date(c!.uploaded_at).getTime(),preview:true,download:false}]:[]),
 ...(w.pages?[{name:w.title+"/课程设计报告.pdf",trail:[{title:w.title,group:false}],caseId:w.id,kind:"report",source:"",added_at:new Date(c!.uploaded_at).getTime(),preview:true,download:false}]:[]),
 ...w.sources.map(t=>({name:w.title+"/核心源码 "+(Number(t.id)+1)+".txt",trail:[{title:w.title,group:false}],caseId:w.id,kind:"code",source:t.id,added_at:new Date(c!.uploaded_at).getTime(),preview:true,download:false}))
 ])} open={f=>{open(f.caseId,f.kind);setSource(f.source||"0")}}/></div>
 {a&&<section className="practicum-reader">{!view&&<><h2>{a.title}</h2><p>{a.intro}</p>{a.video?<video controls playsInline preload="metadata" src={"/api/practicum/"+a.id+"/resource/video"}/>:<p>演示视频待补充</p>}</>}
 {view==="video"&&<><h2>作品演示与讲解</h2><video controls playsInline autoPlay src={"/api/practicum/"+a.id+"/resource/video"}/></>}
 {view==="report"&&<><div className="practicum-pagination"><button disabled={!page} onClick={()=>setPage(page-1)}>上一页</button><span>正文 {page+1} / {a.pages}</span><button disabled={page+1===a.pages} onClick={()=>setPage(page+1)}>下一页</button></div><img alt={"报告正文第"+(page+1)+"页"} src={"/api/practicum/"+a.id+"/resource/page"+page}/></>}
 {view==="code"&&<><h2>核心源码 · {Number(source)+1}</h2><pre><code>{code||"正在读取…"}</code></pre></>}</section>}
 </>}
 </>}{course&&c?.kb_id&&<section id="practicum-comments"><KbBoard key={c.kb_id} kbId={c.kb_id}/></section>}{feedback&&course&&<p role="alert">{feedback}</p>}</main></div>
}
