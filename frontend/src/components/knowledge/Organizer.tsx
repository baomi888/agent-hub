"use client"
import PublicFiles from "@/components/library/PublicFiles"
import {useEffect,useState,useRef} from 'react'
import {request} from '@/lib/api'
import {useAuth} from '@/lib/hooks/useAuth'
import './organizer.css'

type Folder=[string,string,string]
type State={folders:Record<string,Folder>,paths:Record<string,string>,labels:Record<string,string>,visible:string[],download:boolean,auto:boolean,revision:number}
type Props={meta:Record<string,string[]>,id:string,title:string,names:string[],results:string[],query:string,open:(n:string)=>void,remove:(n:string)=>void,upload:()=>void,refresh:()=>void}
function MoreIcon(){
 return <svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true" fill="currentColor">
  {[5,12,19].map(x=><circle key={x} cx={x} cy="12" r="2"/>)}
 </svg>
}

export default function Organizer({meta,id,title,names,results,query,open,remove,upload,refresh}:Props){
 const authedId=useAuth().me?.user.id
 const [lastPlan,rememberPlan]=useState<{key:string,plan:State}>()
 const url='/api/kb/'+encodeURIComponent(id)
 const [data,set]=useState<State>(),[dir,go]=useState(''),[sel,pick]=useState<string[]>([]),[mode,show]=useState(''),[name,edit]=useState(''),[target,focus]=useState(''),[err,error]=useState(''),[busy,wait]=useState(false),[undo,remember]=useState<State>(),[preview,propose]=useState<State>(),[draft,change]=useState<string[]>([]),[download,dl]=useState(false),[auto,au]=useState(false),[filter,filterBy]=useState(''),[rule,instruct]=useState(''),[skip,exclude]=useState<string[]>([])
 const [selecting,setSelecting]=useState(false)
 const [destination,chooseDestination]=useState('')
 function exitSelection(){setSelecting(false);pick([])}
 const dialog=useRef<HTMLDialogElement>(null)
 useEffect(()=>{setSelecting(false);pick([])},[query])
 const fingerprint=JSON.stringify([...names].sort())
 useEffect(()=>{if(!authedId)return;let live=true;request<State>(url+'/organization').then(x=>{if(live)set(x)}).catch(()=>{if(live)error('无法读取目录，请刷新')});return()=>{live=false}},[url,fingerprint,authedId])
 useEffect(()=>{if(mode)dialog.current?.showModal();else dialog.current?.close()},[mode])
 useEffect(()=>{function manage(){if(data){change(data.visible);dl(data.download);au(data.auto);show('分享管理')}}window.addEventListener('zs-manage-share',manage);return()=>window.removeEventListener('zs-manage-share',manage)},[data])
 if(!data)return <p>{err||'正在读取目录…'}</p>
 const s=data,F=s.folders,here=F[dir]?dir:'',keys=Object.keys(F)
 function path(p:string,f=F){let a:string[]=[];while(f[p]&&!a.includes(p)){a.unshift(p);p=f[p][1]}return a}
 const parent=(n:string)=>s.paths[n]||''
 const members=(k:string)=>names.filter(n=>path(parent(n)).includes(k))
 const scoped=results.filter(n=>query||parent(n)==here)
 const files=scoped.filter(n=>!filter||s.visible.includes(n)==(filter=='公开'))
 const folders=keys.filter(k=>!query&&F[k][1]==here)
 function enter(k:string){go(k);exitSelection();filterBy('')}
 function toggle(a:string[],n:string){return a.includes(n)?a.filter(i=>i!=n):[...a,n]}
 async function save(x:State,sharing=false,back=false){
  if(busy)return
  wait(true);error('')
  try{const result=await request<State>(url+(sharing?'/sharing':'/organization'),{method:'PUT',body:JSON.stringify(sharing?{visible:draft,download,auto}:{folders:x.folders,paths:x.paths,labels:x.labels,revision:s.revision})})
   set(result);if(!sharing)remember(back?undefined:s);else refresh()
   show('');exitSelection();filterBy('')
  }catch(e){error(e instanceof Error?e.message:'保存失败，请重试')}finally{wait(false)}
 }
 function start(m:string,k=''){chooseDestination(here);focus(k);edit(F[k]?.[0]||'');error('');show(m)}
 function folder(x:State,label:string,p:string,t='folder'){const k='f'+Date.now().toString(36)+Math.random().toString(36).slice(2);x.folders[k]=[label,p,t];return k}
 function move(p:string,list=sel){let x=structuredClone(s);if(target&&mode=='移动目录'){if(path(p).includes(target))return;x.folders[target][1]=p}else list.forEach(n=>x.paths[n]=p);void save(x)}
 function create(){let x=structuredClone(s),n=name.trim();if(!n)return error('请输入名称')
 if(mode=='版本标签')x.labels[target]=n
 else if(target)x.folders[target][0]=n
 else{if(folders.some(k=>F[k][0]==n))return error('同名目录已存在')
 let k=folder(x,n,here,mode=='创建分组'?'group':'folder');if(mode=='创建分组')sel.forEach(a=>x.paths[a]=k)}
 void save(x)}
 function unpack(){let x=structuredClone(s),p=F[target][1];keys.forEach(k=>{if(F[k][1]==target)x.folders[k][1]=p});Object.keys(x.paths).forEach(n=>{if(parent(n)==target)x.paths[n]=p});delete x.folders[target];void save(x)}
 // Only reuse the unmodified preview for this account, scope and library revision.
 const planKey=JSON.stringify([authedId,id,s.revision,fingerprint,sel.length?sel:scoped,rule.trim()])
 const cachedPlan=lastPlan?.key===planKey?lastPlan.plan:undefined
 async function organize(model=false){
 if(model&&cachedPlan){propose(cachedPlan);exclude([]);show('整理预览');return}
 let x=structuredClone(s),a=sel.length?sel:scoped
 const ensure=(n:string,p:string,t='folder')=>Object.keys(x.folders).find(k=>x.folders[k][0]==n&&x.folders[k][1]==p&&x.folders[k][2]==t)||folder(x,n,p,t)
 if(model){
 const input=a.filter(n=>F[parent(n)]?.[2]!='group')
 if(!input.length||input.length>80)return error("请选择 1 至 80 份未分组资料")
 wait(true);error("")
 try{
 const response=await request<{rows:[number,string,string,string][]}>(url+'/suggest-organization',{method:'POST',body:JSON.stringify({names:input,instruction:rule})},{timeoutMs:90000})
 for(const [i,cat,group,label] of response.rows){
 const n=input[i];let p=parent(n)
 if(cat.trim()&&F[p]?.[0]!==cat.trim())p=ensure(cat.trim(),p)
 if(group.trim())p=ensure(group.trim(),p,'group')
 if(label)x.labels[n]=label
 x.paths[n]=p
 }
 }catch(e){error(e instanceof Error?e.message:"暂时无法生成建议");return}finally{wait(false)}
 }else for(const n of a){
 if(rule.includes('保留笔记')&&n.includes('笔记')||F[parent(n)]?.[2]=='group')continue
 const label=/无答案|练习版/.test(n)?'练习版':/含答案|答案版/.test(n)?'答案版':/解析/.test(n)?'解析版':''
 const base=n.replace(/\.[^.]+$/,'').replace(/[_ （(]*(原题整理|无答案版?|含答案版?|答案版|解析版|练习版)[）)]?/g,'').trim()
 let p=parent(n),cat=/题|试卷/.test(n)?'习题与试卷':/课件|章|讲义/.test(n)?'课程课件':/实训|实验/.test(n)?'实训资料':/笔记/.test(n)?'学习笔记':''
 if(rule.includes('按题型'))cat=n.match(/单选题|填空题|多选题|判断题/)?.[0]||cat
 if(cat&&!rule.includes('不建文件夹'))p=ensure(cat,p)
 if(label&&base&&a.some(y=>y!=n&&parent(y)==parent(n)&&y.startsWith(base))){p=ensure(base,p,'group');x.labels[n]=label}
 x.paths[n]=p
 }
 if(JSON.stringify(x)===JSON.stringify(s))return error("当前资料已整理好")
 if(model)rememberPlan({key:planKey,plan:x})
 propose(x);exclude([]);show('整理预览')
 }
 function apply(){if(!preview)return;let x=structuredClone(preview)
 skip.forEach(n=>{x.paths[n]=parent(n);x.labels[n]=s.labels[n]||''})
 for(const k in x.folders)if(!F[k]&&!names.some(n=>path(x.paths[n],x.folders).includes(k)))delete x.folders[k]
 void save(x)}
 function share(a=names){change(a===names?s.visible:s.visible.filter(n=>!a.includes(n)).concat(a));dl(s.download);au(s.auto);start('分享管理')}
 const changed=preview?names.filter(n=>preview.paths[n]&&preview.paths[n]!=parent(n)):[]
 function tree(p:string,view:boolean):React.ReactNode{
 return <>{keys.filter(k=>F[k][1]==p&&members(k).some(n=>!view||draft.includes(n))).map(k=>{
 let a=members(k),num=a.filter(n=>draft.includes(n)).length
 return <details key={k} open><summary>{!view&&<input type="checkbox" checked={num==a.length} ref={el=>{if(el)el.indeterminate=num>0&&num<a.length}} onChange={()=>change(num==a.length?draft.filter(n=>!a.includes(n)):[...new Set([...draft,...a])])}/>}{F[k][0]} · {view?num:num+'/'+a.length}</summary>{tree(k,view)}</details>})}
 {names.filter(n=>parent(n)==p&&(!view||draft.includes(n))).map(n=><label key={n}>{!view&&<input type="checkbox" checked={draft.includes(n)} onChange={()=>change(toggle(draft,n))}/>}{n}</label>)}</>}
 return <div className="zorg">
 <div className="zo-bar"><button onClick={()=>start('新建与添加')}>＋ 新建</button><button onClick={()=>start('智能整理')}>✧ 智能整理</button><button onClick={()=>share()}>分享管理</button><small>公开 {s.visible.length} / {names.length}</small>{undo&&<button onClick={()=>save(undo,false,true)}>撤销上一步</button>}</div>
 {here&&<div className="zo-bar zo-path"><button onClick={()=>enter(F[here][1])}>← 上一级</button><button onClick={()=>enter('')}>全部文件</button>{path(here).map(k=><button key={k} onClick={()=>enter(k)}>› {F[k][0]}</button>)}</div>}
 <div className="zo-bar zo-bulk">{selecting ? <>
 <input aria-label="全选当前文件" type="checkbox" checked={!!files.length&&files.every(n=>sel.includes(n))} onChange={e=>pick(e.target.checked?files:[])}/>
 <b>已选 {sel.length}</b><button className="zo-cancel" onClick={exitSelection}>取消</button>
 {sel.length>0&&<div className="zo-actions">
 <button onClick={()=>start('移动文件')}>移动</button>
 <button disabled={sel.length<2} onClick={()=>start('创建分组')}>分组</button>
 <button onClick={()=>share(sel)}>公开所选</button>
 <button onClick={()=>{share();change(s.visible.filter(n=>!sel.includes(n)))}}>隐藏所选</button>
 </div>}</>:<>
 <b>{query?'搜索结果':'名称'}</b>
 <select aria-label="筛选可见范围" value={filter} onChange={e=>filterBy(e.target.value)}><option value="">全部权限</option><option>公开</option><option>仅自己</option></select>
 {!!files.length&&<button onClick={()=>setSelecting(true)}>多选</button>}</>}</div>
 {folders.map(k=><div className="zo-row" key={k} onDragOver={e=>e.preventDefault()} onDrop={e=>{e.preventDefault();const n=e.dataTransfer.getData('text/plain');if(names.includes(n))move(k,sel.includes(n)?sel:[n])}}><i className={F[k][2]}/><button onClick={()=>enter(k)}>{F[k][0]}<small>{members(k).length} {F[k][2]=='group'?'个版本':'份资料'}</small></button><button className="zo-more" aria-label={"目录管理："+F[k][0]} onClick={()=>start('目录管理',k)}><MoreIcon/></button></div>)}
 {files.map(n=><div className="zo-row" key={n} draggable onDragStart={e=>e.dataTransfer.setData('text/plain',n)}>{selecting&&<input type="checkbox" aria-label={'选择'+n} checked={sel.includes(n)} onChange={()=>pick(toggle(sel,n))}/>}<i data-type={n.split(".").pop()?.toLowerCase()}>{n.split('.').pop()?.slice(0,4).toUpperCase()}</i><button onClick={()=>selecting?pick(toggle(sel,n)):open(n)}>{n}<small>{[s.labels[n],...meta[n]].filter(Boolean).join(" · ")}</small></button><button data-public={s.visible.includes(n)} className="zo-status" onClick={()=>share()}>{s.visible.includes(n)?'公开':'仅自己'}</button><button className="zo-more" aria-label={'文件操作：'+n} onClick={()=>start('文件操作',n)}><MoreIcon/></button></div>)}
 {!folders.length&&!files.length&&<p>这里暂无匹配的文件</p>}
 {!mode&&err}
 <dialog ref={dialog} onCancel={e=>busy?e.preventDefault():show('')}><header><strong>{mode}</strong><button disabled={busy} onClick={()=>show('')}>关闭</button></header>
 <article>
 {mode=='新建与添加'&&<><button onClick={()=>start('新建文件夹')}>＋　新建文件夹</button><button disabled={sel.length<2} onClick={()=>start('创建分组')}>≡　创建资料分组{sel.length<2&&<small>至少选择 2 份资料</small>}</button><button onClick={()=>{show('');upload()}}>↑　上传到资料库</button></>}
 {mode=='目录管理'&&<><button onClick={()=>start('重命名',target)}>重命名</button><button onClick={()=>start('移动目录',target)}>移动目录</button><button onClick={unpack}>移除目录，内容移至上一级</button></>}
 {mode=='文件操作'&&<><button onClick={()=>{setSelecting(true);pick([target]);start('移动文件')}}>移动到</button><button onClick={()=>start('版本标签',target)}>编辑版本标签</button><button onClick={()=>start('确认删除',target)}>删除文件</button></>}
 {mode=='确认删除'&&<><p>{target}</p><button onClick={()=>{show('');remove(target)}}>确认删除</button></>}
 {mode.startsWith('移动')&&<><p>{mode==='移动文件'?'已选 '+sel.length+' 份资料':'移动目录'} · 选择目标位置</p>
 {['',...keys].filter(k=>!target||!path(k).includes(target)).map(k=><button key={k} aria-pressed={destination===k} onClick={()=>chooseDestination(k)}>{destination===k?'✓ ':''}{path(k).map(i=>F[i][0]).join(' / ')||'全部文件'}</button>)}
 <button className="btn btn-primary" disabled={busy||destination===target&&!!target} onClick={()=>move(destination)}>移动到这里</button></>}
 {['新建文件夹','创建分组','重命名','版本标签'].includes(mode)&&<><input placeholder="输入名称" maxLength={60} value={name} onChange={e=>edit(e.target.value)}/><button onClick={create}>保存</button></>}
 {mode=='智能整理'&&!(sel.length||scoped.length)&&<p>{query?'未找到匹配的资料。':folders.length?'打开文件夹后即可整理其中的资料。':'请先添加资料。'}</p>}
 {mode=='智能整理'&&!!(sel.length||scoped.length)&&<><p>{sel.length?'已选':'当前范围'} {sel.length||scoped.length} 份资料</p><input placeholder="整理要求（选填），如按题型分类" value={rule} onChange={e=>instruct(e.target.value)}/><button disabled={busy} onClick={()=>organize()}>本地整理<small>不消耗额度</small></button><button disabled={busy} onClick={()=>organize(true)}>{busy?"正在生成建议…":"AI 整理"}<small>{cachedPlan?"查看上次建议 · 不扣额度":"消耗 1 次问答额度"}</small></button></>}
 {mode=='整理预览'&&preview&&<>{!changed.length&&'没有可归类的资料'}{changed.map(n=><label key={n}><input type="checkbox" checked={!skip.includes(n)} onChange={()=>exclude(toggle(skip,n))}/><span>{n}<small>移至 {path(preview.paths[n],preview.folders).map(k=>preview.folders[k][0]).join(' / ')}</small></span></label>)}</>}
 {['分享管理','同学视角'].includes(mode)&&<><h3>{title}</h3><p>{draft.length} 份公开资料 · {download?'允许直接下载':'可复制'}</p>{mode=='分享管理'&&<><label><input type="checkbox" checked={auto} onChange={()=>au(!auto)}/>后续上传自动公开</label><label><input type="checkbox" checked={download} onChange={()=>dl(!download)}/>允许直接下载</label><p>公开资料可被复制到同学自己的库，隐藏资料不会复制。已复制的副本会保留。</p><button onClick={()=>change(draft.length===names.length?[]:names)}>{draft.length===names.length?'全部隐藏':'全部公开'}</button></>}{mode=='分享管理'?tree('',false):<PublicFiles files={names.filter(n=>draft.includes(n)).map(n=>({name:n,version:s.labels[n],trail:path(parent(n)).map(k=>({title:F[k][0],group:F[k][2]=='group'}))}))} open={f=>{show('');open(f.name)}}/>}</>}
 </article>
 {err&&<p role="alert">{err}</p>}
 <footer>{mode=='整理预览'&&<button disabled={busy||changed.length==skip.length} onClick={apply}>确认应用</button>}{mode=='分享管理'&&<><button onClick={()=>show('同学视角')}>同学视角预览</button><button disabled={busy} onClick={()=>save(s,true)}>保存设置</button></>}{mode=='同学视角'&&<button onClick={()=>show('分享管理')}>返回分享设置</button>}</footer>
 </dialog></div>
}
