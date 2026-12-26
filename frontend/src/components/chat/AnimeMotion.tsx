"use client";

import {useEffect, useState} from "react";
import {isAnimeSkin} from "@/lib/consolePrefs";
import {mountWind, type Quality} from "./animeWind";

function preferences(){
  let quality:Quality="auto", strength=100;
  try {
    const q=localStorage.getItem("zs.wind.quality");
    if(q==="high"||q==="balanced"||q==="eco") quality=q;
    const v=Number(localStorage.getItem("zs.wind.strength"));
    if(v>=40&&v<=130) strength=v;
  } catch {}
  return {quality,strength};
}

export function WindSettings({enabled,toggle}:{enabled:boolean;toggle:(value:boolean)=>void}){
  const [prefs,setPrefs]=useState(preferences);
  function save(next:ReturnType<typeof preferences>){
    setPrefs(next);
    try {
      localStorage.setItem("zs.wind.quality",next.quality);
      localStorage.setItem("zs.wind.strength",String(next.strength));
    } catch {}
    window.dispatchEvent(new Event("zs-wind"));
  }
  return <div className="zs-wind-settings">
    <label>动态渲染<input type="checkbox" role="switch" checked={enabled} onChange={e=>toggle(e.target.checked)}/></label>
    <small>与首页动效同步，关闭后仅显示静态原画。</small>
    <small className="zs-wind-reduced">系统已开启减少动态效果，当前显示静态原画。</small>
    <label>渲染质量<select disabled={!enabled} value={prefs.quality} onChange={e=>save({...prefs,quality:e.target.value as Quality})}>
      <option value="auto">自动</option><option value="high">高画质</option>
      <option value="balanced">均衡</option><option value="eco">节能</option>
    </select></label>
    <label>微风强度<input type="range" min={40} max={130} step={5} value={prefs.strength} disabled={!enabled}
      onChange={e=>save({...prefs,strength:Number(e.target.value)})}/><output>{prefs.strength}%</output></label>
  </div>;
}

export default function AnimeMotion(){
  const [status,setStatus]=useState("hidden");
  useEffect(()=>{
    const root=document.documentElement;
    const reduce=matchMedia("(prefers-reduced-motion: reduce)");
    const mobile=matchMedia("(max-width:740px)");
    let release=()=>{};
    function sync(){
      release();
      const {series,skin,motion}=root.dataset;
      if(series!=="anime"||!skin||!isAnimeSkin(skin)){setStatus("hidden");return;}
      const state=reduce.matches?"reduced":motion==="off"?"off":"on";
      setStatus(state);
      const host=document.querySelector<HTMLElement>(".zs-home .zs-scene");
      if(state!=="on"||document.hidden||!host) return;
      const prefs=preferences();
      release=mountWind(host,skin,prefs.quality,prefs.strength/100);
    }
    const observer=new MutationObserver(sync);
    observer.observe(root,{attributes:true,attributeFilter:["data-skin","data-series","data-motion"]});
    const timer=window.setTimeout(sync,0);
    mobile.addEventListener("change",sync);
    reduce.addEventListener("change",sync);
    document.addEventListener("visibilitychange",sync);
    window.addEventListener("zs-wind",sync);
    return ()=>{
      clearTimeout(timer);observer.disconnect();release();
      mobile.removeEventListener("change",sync);
      reduce.removeEventListener("change",sync);
      document.removeEventListener("visibilitychange",sync);
      window.removeEventListener("zs-wind",sync);
    };
  },[]);
  if(status==="hidden") return null;
  const on=status==="on";
  const label=status==="reduced"?"系统已开启减少动态效果":on?"关闭动态渲染":"开启动态渲染";
  return <button type="button" className="zs-wind-toggle" disabled={status==="reduced"}
    aria-label={label} title={label} onClick={()=>{
      const value=on?"off":"on";
      document.documentElement.dataset.motion=value;
      try{localStorage.setItem("zs.motion",value);}catch{}
    }}>
    <svg viewBox="0 0 24 24" width="18" height="18" fill="currentColor" aria-hidden="true">
      <path d={on?"M6 4h4v16H6zM14 4h4v16h-4z":"M7 4l13 8-13 8z"}/>
    </svg>
  </button>;
}
