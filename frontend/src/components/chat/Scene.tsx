import { useEffect, useRef, useState } from "react";
import { isAnimeSkin, readSkin } from "@/lib/consolePrefs";

/** 特别主题（五百万）的窗边光影：只在有动效且未开启减弱动效时挂载这一层 */
function ambientOn(): boolean {
  if (typeof document === "undefined") return false;
  const r = document.documentElement;
  return (
    r.getAttribute("data-special") === "wubaiwan" &&
    r.dataset.motion !== "off" &&
    !matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

export default function Scene() {
 const ref=useRef<HTMLCanvasElement>(null);
 const [animeFx, setAnimeFx] = useState(false);
 const [ambient, setAmbient] = useState(false);
 useEffect(()=>{
   const root = document.documentElement;
   const reduced = matchMedia("(prefers-reduced-motion: reduce)");
   const sync = () => {
     setAmbient(ambientOn());
     const {skin, motion, series} = root.dataset;
     setAnimeFx(series === "anime" && motion !== "off" && !reduced.matches &&
       ["miku", "madoka", "bocchi", "lemon", "seabed"].includes(skin ?? ""));
   };
   const observer = new MutationObserver(sync);
   observer.observe(root, { attributes: true, attributeFilter: ["data-special", "data-motion", "data-series", "data-skin"] });
   reduced.addEventListener("change", sync);
   // 首帧后再同步一次（同设置页做法：避免在 effect 里同步 setState）
   const timer = window.setTimeout(sync, 0);
   return () => { window.clearTimeout(timer); observer.disconnect(); reduced.removeEventListener("change", sync); };
 }, []);
 useEffect(()=>{
  const ctx=ref.current?.getContext("2d");
  if(!ctx) return;
  const g=ctx;
  g.setTransform(2,0,0,2,0,0);
  const root=document.documentElement;
  const reduced=matchMedia("(prefers-reduced-motion: reduce)");
  let frame=0, last=0, t=0, k=0;
  function paint(){g.clearRect(0,0,1050,350)
for(let i=1;i<=58;i++){
const p=(i*.618)%1,h=(i*i*.3241)%1,w=(Math.sin(t*1.8+i*42)+1)*.5,x=370+p*680
g.save()
if(k===4){if(i<34){g.translate(40+p*970+16*Math.sin(t*.52+i),223+h*90-25*Math.sin(t*.61+i));g.globalAlpha=.65*w;g.fillStyle=i%3?'#fffdf2':'#d59e42';g.rotate(i+t*.55);g.beginPath();g.ellipse(0,0,1.3,2.7,0,0,7);g.fill()}}else if(k===0||k===2){
if(i<13){const u=(h+t*(.044+.039*p))%1
g.translate(245+p*950-u*185+20*Math.sin(i+t*1.6),u*355)
g.rotate(t+i+Math.cos(t+i));g.scale(.3+w,1);g.globalAlpha= .42*Math.sin(u*Math.PI);g.fillStyle=k?'#ffb1bc':i%2?'#a3c345':'#538952';g.beginPath();g.moveTo(-8,0);g.quadraticCurveTo(1,-7,7,0);g.quadraticCurveTo(0,7,-8,0);g.fill()}
if(!k){g.fillStyle='white';g.globalAlpha=w*.86;g.beginPath();g.arc(x,240+h*80+8*Math.sin(t+i),1.9*w,0,7);g.fill()}
}else if(k===1){g.fillStyle='white';g.globalAlpha=w*w*.89;g.fillRect(330+p*690+6*Math.sin(t+i),190+h*140,w*11,1.6)
if(i<3){g.translate(360+68*i+45*Math.sin(t*.32),77+Math.sin(i)*28+8*Math.cos(t*.8+i));g.strokeStyle='#6584a5aa';g.lineWidth=1.6;const b=6*Math.cos(t*2+i);g.beginPath();g.moveTo(-10,b);g.quadraticCurveTo(-3,-3,0,2);g.quadraticCurveTo(4,-3,10,b);g.stroke()}
}else{g.translate(x,h*157);g.fillStyle='#fff4c5';g.globalAlpha=w*w*.65;g.shadowColor='#ffc46a';g.shadowBlur=8;g.beginPath();g.arc(0,0,1.6*w,0,7);g.fill();if(i%9===0){g.fillRect(-4,0,8,.9);g.fillRect(0,-4,.9,8)}}
g.restore()}
if(k===3){const u=t%12;if(u<1.7){g.save();g.globalAlpha=Math.sin(Math.PI*u/1.7);g.translate(875-u*150,12+u*62);const l=g.createLinearGradient(0,0,104,-42);l.addColorStop(0,'white');l.addColorStop(1,'transparent');g.strokeStyle=l;g.lineWidth=1.5;g.beginPath();g.moveTo(0,0);g.lineTo(104,-42);g.stroke();g.restore()}}}

  function tick(ms:number){
    if(ms-last>=33){
      t+=Math.min(ms-last,65)/1000;
      last=ms;
      paint();
    }
    frame=requestAnimationFrame(tick);
  }
  function update(){
    cancelAnimationFrame(frame);
    g.clearRect(0,0,1050,350);
    // 特别主题「五百万」：原画已是完整场景，停掉水彩麦穗/花瓣/星光动画；
    // 轻微窗边光影由独立的 .zs-ambient 层负责（见下方 ambient 状态 + scenes.css）
    if(root.getAttribute("data-special")==="wubaiwan") return;
    const skinNow = readSkin();
    // 二次元专区（小草神 / 伊蕾娜 / 初音未来 / 魔法少女小圆 / 孤独摇滚 / 柠檬树下 / 海底午后）：
    // 这套麦穗、花瓣、星光属于水彩系列，落在人物插画上只会变成噪点；
    // 它们本身已是满幅场景插画，画布保持空白即可。
    if (isAnimeSkin(skinNow)) return;
    k=["mint","blue","rose","dark","light"].indexOf(skinNow);
    if(!reduced.matches && root.dataset.motion!=="off") frame=requestAnimationFrame(tick);
  }
  const observer=new MutationObserver(update);
  observer.observe(root,{attributes:true,attributeFilter:["class","data-skin","data-series","data-special","data-motion"]});
  reduced.addEventListener("change",update);
  update();
  return ()=>{observer.disconnect();cancelAnimationFrame(frame);reduced.removeEventListener("change",update)};
 },[]);
 return (
  <>
   <div aria-hidden="true" className="zs-scene">
    <canvas ref={ref} width={2100} height={700}/>
    {ambient && <div className="zs-ambient" aria-hidden="true" />}
   </div>
   {/* 二次元专区新 5 款的轻量环境动效层（初音未来 / 魔法少女小圆 / 孤独摇滚 / 柠檬树下 / 海底午后）：
       纯 CSS 粒子（光点 / 羽毛 / 微尘 / 气泡），只在对应皮肤显示，动效关闭或减弱动效时整层隐藏 */}
   {animeFx && <div aria-hidden="true" className="zs-anime-fx">
    {Array.from({ length: 8 }, (_, i) => <i key={i} />)}
   </div>}
  </>
 );
}
