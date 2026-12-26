"use client";

import AnnounceSlot from "@/components/announce/AnnounceSlot";
import AnimeMotion from "./AnimeMotion";
import Scene from "./Scene";
import NavIcon from "@/components/NavIcon";
import { useEffect, useRef, useState, type ReactNode } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/hooks/useAuth";
import { useChatStore } from "../shell/ChatProvider";
import MascotLogo from "./MascotLogo";
import PushNudge from "./PushNudge";
import ShareHome from "./ShareHome";

const paths = {
  menu:"M3 6h18M3 12h14M3 18h18", add:"M4 12h16M12 4v16",
  send:"M12 20V4m-7 7 7-7 7 7",
  file:"M5 2h10l4 4v16H5zM14 2v6h5M8 12h8m-8 4h6",
  right:"M9 6l6 6-6 6", arrow:"M3 12h17m-6-6 6 6-6 6",
};
function Icon({name}:{name:keyof typeof paths}) {
  return <svg viewBox="0 0 24 24" width="19" height="19" fill="none" stroke="currentColor"
    strokeWidth={1.7} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={paths[name]}/></svg>;
}

type Schedule = { at:number; title:string };
function Agenda(){
  const auth=useAuth();
  const authedId=auth.me?.user.id;
  const [state,setState]=useState<{owner:string; rows:Schedule[]; incomplete:boolean}>();
  useEffect(()=>{
    if(!authedId) return;
    let active=true;
    const refresh=async()=>{
      const tasks=await api.tasks.list("today").catch(()=>null);
      if(!active)return;
      const rows=(tasks?.items??[])
        .filter(t=>t.status==="open")
        .map(t=>({title:t.title,at:t.due_at??0}))
        .sort((a,b)=>(a.at||Infinity)-(b.at||Infinity));
      setState({owner:authedId,rows,incomplete:!tasks});
    };
    void refresh();
    window.addEventListener("focus",refresh);
    return ()=>{active=false;window.removeEventListener("focus",refresh)};
  },[authedId]);
  if(!state || state.owner!==authedId)return <p>正在读取今日安排…</p>;
  return <>
    {state.rows.slice(0,3).map((row,i)=><Link className="zs-task" key={i} href="/reminders">
      <i/>
      <time>{row.at?new Date(row.at*1000).toLocaleTimeString("zh-CN",{hour:"2-digit",minute:"2-digit"}):"今天"}</time>
      <span>{row.title}</span><small>待办</small><Icon name="right"/>
    </Link>)}
    {state.incomplete?<p>部分安排暂时无法读取，请进入待办查看。</p>:!state.rows.length&&<Link className="zs-agenda-empty" href="/reminders"><NavIcon name="task"/><strong>今天还没有安排</strong><span>安排一件今天想完成的事</span><em>添加待办 <Icon name="add"/></em></Link>}
    {!!state.rows.length&&<PushNudge enabled={!!authedId}/>}
  </>;
}
const PLACEHOLDER = ["新对话", "未命名会话", "untitled"];
const titled = (s:{ title?: string | null }) => s.title?.trim() && !PLACEHOLDER.includes(s.title.trim());
const actions=[
  ["outline","梳理重点","帮我梳理以下内容的重点，列出易错点："],
  ["quiz","生成测验","请给我出一组练习题，主题是："],
  ["map","思维导图","请整理成思维导图，主题是："],
  ["calendar","制定计划","帮我制定复习计划，我的目标是："],
] as const;
type Props={
  children:ReactNode; greeting:string; names:Record<string,string>; scope:string;
  voiceControl:ReactNode; voiceBar:ReactNode; capabilities:ReactNode; toolsChip?:ReactNode; ready:boolean; notice:string|null; pickLibrary?:()=>void; openMenu?:()=>void; onKb?:()=>void; kbOpen?:boolean;
  expanded:boolean; canCollapse:boolean; collapse:()=>void; unbind?:()=>void; send:()=>void; attach:()=>void; camera:()=>void;
  draft:(s:string)=>void; resume?:(id:string)=>void;
};
export default function StudyHome(p:Props){
  const plus = useRef<HTMLDivElement>(null);
  const [showMore, setShowMore] = useState(false);
  const [plusOpen, setPlusOpen] = useState(false);
  useEffect(() => {
    if (!plusOpen) return;
    const dismiss = (event: Event) => {
      if (!plus.current?.contains(event.target as Node)) setPlusOpen(false);
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      event.stopPropagation();
      setPlusOpen(false);
      plus.current?.querySelector("button")?.focus();
    };
    document.addEventListener("pointerdown", dismiss);
    document.addEventListener("focusin", dismiss);
    document.addEventListener("keydown", escape, true);
    return () => {
      document.removeEventListener("pointerdown", dismiss);
      document.removeEventListener("focusin", dismiss);
      document.removeEventListener("keydown", escape, true);
    };
  }, [plusOpen]);
  const {sessions,activeSid}=useChatStore();
  const user=useAuth().me?.user;
  // 只给尚未设置底栏偏好的用户临时展开。离开首页时尊重用户新做的选择。
  useEffect(()=>{
    const root=document.documentElement;
    const before=root.dataset.tabbar;
    try {
      if (localStorage.getItem("baomi.tabbar")) return;
      root.dataset.tabbar="fixed";
    } catch { return; }
    return ()=>{
      try {
        if (!localStorage.getItem("baomi.tabbar")) root.dataset.tabbar=before||"collapsed";
      } catch { root.dataset.tabbar=before||"collapsed"; }
    };
  },[]);
  // 有些已聊过的会话仍使用默认名。只检查最近三条候选的最后一轮。
  const authedId = user?.id;
  const [confirmed, setConfirmed] = useState<{owner:string; ids:string[]}>();
  const ordered = sessions.filter(s => s.id !== activeSid).sort((a,b) => b.updated_at-a.updated_at);
  useEffect(() => {
    if (!authedId) return;
    const candidates = sessions.filter(s => s.id !== activeSid).sort((a,b) => b.updated_at-a.updated_at)
      .slice(0,3).filter(s => !titled(s));
    if (!candidates.length) return;
    let alive = true;
    void Promise.all(candidates.map(async s => {
      const result = await api.getMessages(s.id, undefined, 1).catch(() => null);
      return result?.messages.some(m => m.role === "user") ? s.id : null;
    })).then(ids => {
      if (alive) setConfirmed({owner:authedId, ids:ids.filter((id): id is string => !!id)});
    });
    return () => { alive = false; };
  }, [sessions, activeSid, authedId]);
  const recent = ordered.filter(s => titled(s) || (confirmed?.owner === authedId && confirmed?.ids.includes(s.id))).slice(0,3);
  const date=new Date().toLocaleDateString("zh-CN",{month:"long",day:"numeric",weekday:"long"});
  const name=user?.nickname||user?.username;
  return <section className="zs-home">
    <div className="zs-scroll">
      <Scene />
      <header>
        {p.openMenu&&<button onClick={p.openMenu} aria-label="会话列表"><Icon name="menu"/></button>}
        <span className="zs-brand"><MascotLogo className="h-8 w-8"/>知穗</span>
        <strong>学习工作台</strong>
        <time>{date}</time>
        <AnnounceSlot />
        {p.onKb && <button className="zs-library" onClick={p.onKb} aria-expanded={!!p.kbOpen}
          aria-label={p.kbOpen ? "收起资料库" : "展开资料库"} title={p.kbOpen ? "收起资料库" : "展开资料库，选择本次提问使用的资料"}>
          <Icon name="right"/>
        </button>}
        {/* 分享主页入口：手机替换右上角原头像位，宽屏由样式排到资料库开关左侧 */}
        <AnimeMotion />
        <ShareHome greeting={p.greeting} name={name || ""} />
      </header>
      <div className="zs-center">
        <div className="zs-field"><span className="zs-greeting-label">知穗 · 你的学习伙伴</span><h1>{p.greeting}{name?"，"+name:""}</h1><p>今天想从哪里开始？</p><time>{date}</time></div>
        {p.expanded ? (
          <div className="zs-tools book-spine">
            <div className="zs-tools-head">
              <button onClick={p.onKb}><NavIcon name="book" size={20}/>{p.scope}</button>
              {p.unbind&&<button onClick={p.unbind}>解绑</button>}
              {p.canCollapse&&<button onClick={p.collapse}>收起工具</button>}
            </div>
            {p.children}
          </div>
        ) : (
        <>
        <div className="zs-shortcuts">
          <button onClick={p.camera}><NavIcon name="camera"/>拍照提问</button>
          {actions.map(([icon,label,text])=><button key={icon} onClick={()=>p.draft(text)}><NavIcon name={icon}/>{label}</button>)}
        </div>
        <div className="zs-ask">
          {p.children}
          {p.voiceBar}
          <div className="zs-controls">
            <div className="zs-plus" ref={plus}>
              <button className="zs-add" aria-haspopup="menu" aria-expanded={plusOpen}
                onClick={()=>setPlusOpen(v=>!v)} aria-label="添加资料或选择资料库" title="添加资料 / 选择资料库">
                <Icon name="add"/>
              </button>
              {plusOpen && <div className="zs-plus-pop" role="menu" aria-label="资料" onClick={()=>setPlusOpen(false)}>
                <button type="button" role="menuitem" onClick={p.attach}><Icon name="file"/><span><b>添加资料</b><small>课件、笔记、图片</small></span></button>
                <button type="button" role="menuitem" onClick={p.onKb}><NavIcon name="book" size={20}/><span><b>选择资料库</b><small>{p.scope === "选择资料库" ? "尚未选择资料库" : p.scope}</small></span></button>
              </div>}
            </div>
            {p.onKb && <button className="zs-scope" onClick={p.pickLibrary ?? p.onKb} title={p.scope} aria-haspopup="dialog">
              <NavIcon name="book" size={20}/><span>{p.scope}</span>
            </button>}
            {p.capabilities}
            {p.toolsChip}
            {p.voiceControl}
            <button className="zs-send" onClick={p.send} disabled={!p.ready} aria-label="发送"><Icon name="send"/></button>
          </div>
          {p.notice&&<div role="status">{p.notice}</div>}
        </div>
        </>
        )}
        <div className="zs-recent">
          <h2>{recent.length ? "继续学习" : "开始学习"}{recent.length > 2 && <button aria-expanded={showMore} onClick={()=>setShowMore(v=>!v)}>{showMore ? "收起" : "更多对话"} <Icon name="right"/></button>}{recent.length <= 2 && p.openMenu&&<button onClick={p.openMenu}>全部对话 <Icon name="right"/></button>}</h2>
          <div className="zs-courses">
            {recent.slice(0, showMore ? 3 : 2).map(s=>{
              const subject=s.kb_id?p.names[s.kb_id]:null;
              const art = /数学|代数|矩阵/.test(subject||"") ? 1 : /英语|外语|单词/.test(subject||"") ? 2 : /结构|算法|树/.test(subject||"") ? 0 : 2;
              return <button key={s.id} onClick={()=>p.resume?.(s.id)}>
                <b>{subject||"学习对话"}</b><span>{titled(s) ? s.title : "上次的对话"}</span>
                <time>{new Date(s.updated_at*1000).toLocaleDateString("zh-CN",{month:"short",day:"numeric"})}</time>
                <em>继续学习 <Icon name="arrow"/></em>
                <i style={{backgroundImage:"url(/study/course"+art+".svg)"}}/>
              </button>;
            })}
            {!recent.length&&<button onClick={p.attach}><b>从第一份课件开始</b><span>添加文件，或直接输入问题</span><em>添加课件 <Icon name="add"/></em></button>}
          </div>
          {!!recent.length && <button className="zs-new-material" onClick={p.attach}><Icon name="add"/>添加资料，开始新的学习<Icon name="right"/></button>}
        </div>
        <div className="zs-day"><h2>今日安排 <Link href="/reminders">全部待办 <Icon name="right"/></Link></h2>
          <Agenda/>
          </div>
        <nav className="zs-services" aria-label="学习服务">
          <Link href="/delegate"><NavIcon name="clock"/><span><b>每日委托</b><small>委托学习任务</small></span><Icon name="right"/></Link>
          <Link href="/report"><NavIcon name="summary"/><span><b>每日总结</b><small>回顾今天的学习内容</small></span><Icon name="right"/></Link>
          <Link href="/checkin"><NavIcon name="star"/><span><b>打卡记录</b><small>记录每一天的积累</small></span><Icon name="right"/></Link>
          <Link href="/library"><NavIcon name="store"/><span><b>公开资料库</b><small>发现更多学习资料</small></span><Icon name="right"/></Link>
        </nav>
      </div>
    </div>
  </section>
}
