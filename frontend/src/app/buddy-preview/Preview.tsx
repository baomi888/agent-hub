"use client";
import dynamic from "next/dynamic";
import { useState } from "react";
const Buddy = dynamic(()=>import("@/components/chat/StudyBuddy"),{ssr:false});
export default function Preview(){
  const [reading,setReading]=useState(false);
  return <main style={{height:"100dvh",overflowY:"auto",background:"var(--step-1)",color:"var(--text-1)",textAlign:"center"}}>
    <div style={{width:"min(92%,680px)",margin:"6vh auto"}}>
      <small>知穗　/　学习伙伴预览</small>
      <h1 style={{fontSize:28,fontWeight:700,margin:"14px 0"}}>五百万</h1>
      <p>点猫切换动作，点「⋯」选择姿势或调节大小。</p>
      <div className="zs-conversation" style={{display:"block",height:"auto",overflow:"visible",marginTop:"max(320px,44vh)"}}>
        <div className="input-row" style={{position:"relative",overflow:"visible",padding:20,minHeight:90,background:"var(--tile-paper)",borderRadius:20}}>
          <span style={{opacity:.7}}>{reading?"正在查阅资料库…":"问问知穗…"}</span>
          <Buddy owner="local-preview" reading={reading}/>
        </div>
      </div>
      <div style={{display:"flex",justifyContent:"space-evenly",marginTop:22,color:"var(--accent-ink)"}}>
        <button onClick={()=>setReading(!reading)}>{reading?"结束陪读":"模拟查阅资料"}</button>
        <a href="/?buddy=cat">进入知穗对话</a>
      </div>
    </div>
  </main>
}
