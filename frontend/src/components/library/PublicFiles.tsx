import {useState} from "react"
import CornIcon from "@/components/CornIcon"
import "./public-files.css"

type Part={title:string;group:boolean}
type Item={name:string;trail?:Part[];version?:string;size?:number;added_at?:number|null;preview?:boolean;download?:boolean}
export default function PublicFiles<T extends Item>({files,open,url}:{files:T[];open:(f:T)=>void;url?:(name:string)=>string}){
 const [path,setPath]=useState<Part[]>([]),[q,search]=useState(""),[order,sort]=useState("")
 const query=q.trim().toLowerCase()
 const list=files.map(f=>{
   const parts=f.name.split("/")
   const base=parts.pop()||f.name
   const title=base.replace(/_\d{15}(?=\.[^.]+$)/,"")
   return {f,base,title,trail:f.trail?.length?f.trail:parts.map(title=>({title,group:false}))}
 })
 const dirs=new Map<string,{part:Part;count:number}>()
 const rows=list.filter(({trail,f})=>{
   if(query)return [f.name,f.version,...trail.map(t=>t.title)].join(" ").toLowerCase().includes(query)
   if(!path.every((p,i)=>trail[i]?.title===p.title&&trail[i]?.group===p.group))return false
   const part=trail[path.length]
   if(!part)return true
   const key=JSON.stringify(part)
   const d=dirs.get(key)||{part,count:0}
   d.count++
   dirs.set(key,d)
   return false
 })
 for(const x of list){
   const last=x.trail.at(-1)
   if(!query&&last?.group&&x.trail.length===path.length+1&&path.every((p,i)=>p.title===x.trail[i].title&&p.group===x.trail[i].group)&&dirs.get(JSON.stringify(last))?.count===1)rows.push(x)
 }
 if(order==="name")rows.sort((a,b)=>a.title.localeCompare(b.title,"zh-CN"))
 if(order==="time")rows.sort((a,b)=>(b.f.added_at||0)-(a.f.added_at||0))
 return <div className="pub-files">
 <div className="pf-tools"><label><CornIcon name="search"/><input type="search" aria-label="搜索库内资料" placeholder="搜索库内资料" value={q} onChange={e=>search(e.target.value)}/></label>
 <select aria-label="排序" value={order} onChange={e=>sort(e.target.value)}><option value="">默认排序</option><option value="name">文件名称</option><option value="time">最近添加</option></select></div>
 <nav>{query?<button onClick={()=>search("")}>← 返回目录 · 找到 {rows.length} 份</button>:path.length?<><button onClick={()=>setPath(path.slice(0,-1))}>← 上一级</button><button onClick={()=>setPath([])}>全部资料</button>{path.map((p,i)=><button key={i} onClick={()=>setPath(path.slice(0,i+1))}>› {p.title}</button>)}</>:<strong>全部资料</strong>}</nav>
 {[...dirs].filter(([,d])=>!d.part.group||d.count>1).map(([key,{part,count}])=><button className="pf-row" key={key} onClick={()=>setPath([...path,part])}><i className={part.group?"versions":"folder"}>{part.group?"≡":""}</i><span>{part.title}<small>{count} {part.group?"个版本":"份资料"}</small></span><b>›</b></button>)}
 {rows.map(({f,base,title,trail})=>{
 const ext=base.split(".").pop()?.toUpperCase()||""
 const size=f.size?f.size<1048576?Math.ceil(f.size/1024)+" KB":(f.size/1048576).toFixed(1)+" MB":""
 return <div className="pf-item" key={f.name}><button className="pf-row" title={f.name} disabled={f.preview===false} onClick={()=>open(f)}>
 <i data-ext={ext}>{ext.slice(0,4)}</i><span>{list.some(a=>a.f!==f&&a.title===title&&a.base!==base)?base:title}
 <small>{[f.version,size,query&&trail.map(t=>t.title).join(" / "),f.preview===false?"暂不支持预览":""].filter(Boolean).join(" · ")}</small></span>{f.preview!==false&&<b>›</b>}</button>
 {f.download&&url&&<a href={url(f.name)} aria-label={"下载 "+base}>下载</a>}</div>
 })}
 {!rows.length&&!dirs.size&&<p>{query?"没有找到相关资料":"暂无公开资料"}</p>}</div>
}
