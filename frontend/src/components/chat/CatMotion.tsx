"use client";
import { useEffect, useRef } from "react";

export const poses = ["探头", "趴睡", "伸懒腰", "坐好", "飞机耳", "陪读"];
// Original sheet coordinates. Keep the drawing at a fixed aspect ratio in every pose.
const frames = [
  [15, 7, 447, 454], [484, 120, 948, 454], [958, 5, 1498, 456],
  [82, 462, 410, 991], [470, 597, 929, 949], [985, 534, 1524, 994],
];
const eyes: number[][][] = [
  [[209,294,36,33,-.35],[321,255,36,33,-.35]], [], [],
  [[225,630,25,22,-.24],[300,613,25,22,-.24]], [],
  [[1146,789,23,19,.35],[1211,775,23,20,-.43]],
];

let artwork: Promise<HTMLCanvasElement[]> | undefined;
function sprites() {
  if (artwork) return artwork;
  const sheet = new Image();
  sheet.src = "/study/wubaiwan-v2.webp";
  artwork = sheet.decode().then(() => frames.map(([x,y,r,b], pose) => {
    const el = document.createElement("canvas");
    const w = el.width = r-x, h = el.height = b-y;
    const g = el.getContext("2d")!;
    g.drawImage(sheet,x,y,w,h,0,0,w,h);
    // Only key out paper connected to the outer edge. Preserve the eyes and pages.
    const pixels = g.getImageData(0,0,w,h), d = pixels.data;
    const queue = new Int32Array(w*h);
    let head=0, end=0;
    function visit(i:number) {
      const k=i*4;
      if (!d[k+3] || d[k]<227 || d[k+1]<204 || d[k+2]<175 || (d[k]>247 && d[k+1]>244 && d[k+2]>232)) return;
      d[k+3]=0;
      queue[end++]=i;
    }
    for(let i=0;i<w;i++){visit(i);visit(w*(h-1)+i)}
    for(let j=0;j<h;j++){visit(j*w);visit(j*w+w-1)}
    if(pose===2){visit((365-y)*w+1360-x);visit((95-y)*w+1390-x)}
    while(head<end){
      const i=queue[head++];
      if(i%w)visit(i-1);
      if(i%w<w-1)visit(i+1);
      visit(i-w);visit(i+w);
    }
    g.putImageData(pixels,0,0);
    return el;
  }));
  return artwork;
}

function paint(g:CanvasRenderingContext2D, art:HTMLCanvasElement, pose:number, t:number, drop:number){
  const [x,y]=frames[pose];
  const {sin,cos,PI}=Math;
  const scale=Math.min(316/art.width,252/art.height);
  g.clearRect(0,0,320,256);
  g.save();
  g.translate(160-art.width*scale/2,256-art.height*scale*(1-drop));
  g.scale(scale,scale);
  g.translate(-x,-y);
  g.drawImage(art,x,y);
  // Pivot a rigid ear or tail tip around its attachment. Never scale the face or body.
  function pivot(path:string, ax:number,ay:number,angle:number){
    const shape=new Path2D(path);
    g.save();
    // Leave a small overlap inside the fur at the base of each joint.
    if(pose===4) g.translate(ax<700?-12:12,0);
    else g.translate(0,-9);
    g.clip(shape);g.clearRect(x,y,art.width,art.height);g.restore();
    g.save();g.translate(ax,ay);g.rotate(angle);g.translate(-ax,-ay);
    g.clip(shape);g.drawImage(art,x,y);g.restore();
  }
  const twitch = sin(17*t)*Math.pow(Math.max(0,cos(2.1*t)),8);
  if(pose===1) pivot("M665 274 Q664 137 765 236 L755 255 Q711 241 665 274",703,239,.072*twitch);
  if(pose===2) pivot("M1305 97 L1306 8 H1487 V102 L1466 129 Q1446 115 1424 118 L1420 96Z",1452,112,.084*sin(2.5*t));
  if(pose===4){
    pivot("M608 638 L472 630 V742 H585 Q587 690 608 638",587,676,.09*sin(t*2.8)+.04*twitch);
    pivot("M791 635 L927 626 V731 H813 Q812 679 791 635",812,673,-.09*sin(t*2.8-.35));
  }
  if(pose===0 || pose===3){
    const ear=pose===0;
    pivot(ear?"M42 232 L20 95 L181 105 L168 178 Q99 187 42 232":"M122 580 L98 484 L209 483 L208 549 Q151 546 122 580",ear?108:166,ear?190:551,.047*twitch);
  }
  // Eyelids sweep over an unmoving iris. Use curved lids with a short closed hold.
  const phase=(t+.8)%4.6;
  const close=Math.max(0,Math.min(1,(phase-3.2)/.105,(3.56-phase)/.19));
  if(close>0)for(const [cx,cy,w,h,rot] of eyes[pose]){
    g.save();g.translate(cx,cy);g.rotate(rot);
    g.beginPath();g.ellipse(0,0,w,h,0,0,PI*2);g.clip();
    const gradient=g.createLinearGradient(0,-h,0,h);
    gradient.addColorStop(0,"#987352");gradient.addColorStop(.65,"#c69e77");gradient.addColorStop(1,"#e4c095");
    g.fillStyle=gradient;g.lineWidth=w*.14;g.strokeStyle="#4c3024";
    for(const dir of [-1,1]){
      const edge=dir*h*1.25*(1-close);
      g.beginPath();g.moveTo(-w,edge);
      g.quadraticCurveTo(0,edge+h*.38,w,edge);
      g.stroke();g.lineTo(w,dir*2*h);g.lineTo(-w,dir*2*h);g.fill();
    }
    g.restore();
  }
  if(pose===5){
    const f=(t%5.6-2.6)/1.25;
    if(f>0&&f<1){
      const a=f*PI, px=1172+143*cos(a),py=893-76*sin(a);
      g.fillStyle="#fff1d4";g.strokeStyle="#ac8056";g.lineWidth=2;
      g.beginPath();g.moveTo(1172,908);g.quadraticCurveTo((1172+px)/2,py-19,px,py);
      g.lineTo(px,py+12);g.quadraticCurveTo((1172+px)/2,py,1172,915);g.closePath();g.fill();g.stroke();
    }
  }
  g.restore();
}

export default function CatMotion({pose}:{pose:number}){
  const canvas=useRef<HTMLCanvasElement>(null);
  const target=useRef(pose);
  useEffect(()=>{target.current=pose},[pose]);
  useEffect(()=>{
    const g=canvas.current!.getContext("2d")!;
    const reduced=matchMedia("(prefers-reduced-motion: reduce)");
    let disposed=false, id=0;
    sprites().then(images=>{
      if(disposed)return;
      let current=target.current, depth=0, elapsed=0, last=0;
      function tick(now:number){
        if(disposed)return;
        id=requestAnimationFrame(tick);
        if(now-last<25)return;
        const dt=Math.min(50,now-last)/1000;last=now;
        if(reduced.matches && current===target.current && elapsed===-1)return;
        if(reduced.matches){current=target.current;depth=0;elapsed=-1}
        else if(current!==target.current){
          depth=Math.min(1,depth+dt/.21);
          if(depth===1){current=target.current;elapsed=0}
        }else{depth=Math.max(0,depth-dt/.32);elapsed+=dt}
        paint(g,images[current],current,Math.max(0,elapsed),depth*depth*(3-2*depth));
      }
      tick(performance.now());
    }).catch(()=>{artwork=undefined});
    return ()=>{disposed=true;cancelAnimationFrame(id)};
  },[]);
  return <canvas aria-hidden="true" ref={canvas} width={320} height={256} style={{width:"100%",height:"100%",display:"block",pointerEvents:"none"}}/>;
}
