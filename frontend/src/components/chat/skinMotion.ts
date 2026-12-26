import { gsap } from "gsap";

type Part = {
  name: string;
  box: [number, number, number, number]; // normalized source-image x/y/width/height
  origin: string; // anatomical attachment point in the mask
  mask?: string;
  clip?: string; // optional contour guard for face-adjacent locks
  x: number; y: number; rotation: number; seconds: number; phase: number;
};

// Coordinate masks are authored against the original, uncropped WebP.
// Keep face, fingers and the cup outside moving masks. All movement is rigid.
const forestParts: Part[] = [
  {name:"umbrella leaf",box:[.337,0,.33,.215],origin:"91% 60%",mask:"radial-gradient(ellipse 55% 77% at 50% 15%,black 0 65%,transparent 100%)",x:.55,y:-1.4,rotation:.57,seconds:5.8,phase:.08},
  {name:"head ornament",box:[.434,.105,.082,.105],origin:"62% 91%",x:3.1,y:-1.8,rotation:2.2,seconds:3.7,phase:.37},
  {name:"left fringe tip",box:[.398,.226,.066,.119],origin:"92% 9%",x:-2.6,y:1.25,rotation:-1.6,seconds:4.3,phase:.18},
  {name:"right ponytail",box:[.536,.212,.061,.206],origin:"27% 2%",x:2.9,y:1.25,rotation:1.4,seconds:4.8,phase:.62},
  {name:"upper fringe",box:[.451,.164,.093,.090],origin:"50% 5%",x:1.3,y:2.0,rotation:.7,seconds:3.9,phase:.31},
  {name:"center fringe tip",box:[.475,.220,.0384,.088],origin:"30% 4%",mask:"radial-gradient(ellipse 57% 54% at 55% 48%,black 0 52%,rgba(0,0,0,.86) 68%,transparent 100%)",clip:"polygon(0 0,88% 0,94% 43%,78% 62%,100% 95%,92% 100%,54% 89%,32% 69%,18% 49%,0 24%)",x:2.5,y:1.0,rotation:1.55,seconds:4.2,phase:.39},
  {name:"left sleeve",box:[.377,.391,.093,.112],origin:"84% 11%",x:-2.3,y:1.5,rotation:-.8,seconds:5.0,phase:.39},
  {name:"right sleeve",box:[.543,.400,.090,.129],origin:"16% 8%",x:2.2,y:1.3,rotation:1.1,seconds:5.3,phase:.55},
  {name:"left floating skirt",box:[.307,.495,.15,.236],origin:"86% 8%",x:-2.1,y:-1.0,rotation:-1.15,seconds:5.7,phase:.11},
  {name:"right floating skirt",box:[.548,.518,.142,.231],origin:"10% 6%",x:2.1,y:-1.0,rotation:1.15,seconds:5.4,phase:.68},
  {name:"center tassel",box:[.439,.545,.060,.159],origin:"50% 6%",x:2.5,y:.6,rotation:1.5,seconds:4.4,phase:.43},
  {name:"left forest canopy",box:[0,.212,.26,.31],origin:"12% 95%",x:1.4,y:-1.0,rotation:.75,seconds:6.6,phase:.28},
  {name:"right forest canopy",box:[.733,.226,.267,.34],origin:"96% 95%",x:-1.6,y:1.1,rotation:-.9,seconds:6.8,phase:.71},
  {name:"left foreground leaves",box:[0,.446,.227,.46],origin:"3% 97%",x:1.4,y:-.7,rotation:.72,seconds:4.9,phase:.19},
  {name:"right foreground leaves",box:[.816,.56,.184,.44],origin:"98% 99%",x:-1.4,y:-.7,rotation:-.72,seconds:5.2,phase:.63}
];
const witchParts: Part[] = [
  {name:"ahoge",box:[.374,0,.145,.103],origin:"72% 89%",x:2.2,y:-1.3,rotation:2.5,seconds:3.9,phase:.35},
  {name:"fringe tip",box:[.466,.193,.085,.149],origin:"42% 10%",x:1.9,y:1.0,rotation:.75,seconds:4.4,phase:.17},
  {name:"center fringe tip",box:[.455,.255,.093,.165],origin:"38% 3%",mask:"radial-gradient(ellipse 57% 53% at 53% 49%,black 0 52%,rgba(0,0,0,.86) 68%,transparent 100%)",clip:"polygon(3% 0,91% 0,95% 44%,80% 64%,95% 96%,85% 100%,53% 92%,31% 75%,10% 52%,0 25%)",x:2.45,y:1.0,rotation:1.4,seconds:4.3,phase:.37},
  {name:"left temple lock",box:[.284,.261,.104,.31],origin:"78% 8%",x:-2.1,y:.7,rotation:-1.05,seconds:4.8,phase:.21},
  {name:"right temple lock",box:[.645,.279,.102,.33],origin:"18% 6%",x:2.2,y:.7,rotation:1.1,seconds:4.6,phase:.61},
  {name:"left long lock",box:[.173,.503,.168,.356],origin:"84% 8%",x:-2.55,y:1.1,rotation:-1.25,seconds:5.6,phase:.45},
  {name:"right long lock",box:[.670,.511,.154,.335],origin:"12% 8%",x:2.75,y:1.1,rotation:1.25,seconds:5.3,phase:.82},
  {name:"left braid",box:[.352,.535,.089,.232],origin:"47% 5%",x:-2.5,y:.9,rotation:-1.0,seconds:4.7,phase:.38},
  {name:"right braid end",box:[.591,.686,.104,.289],origin:"45% 7%",x:3.5,y:1.1,rotation:1.3,seconds:4.8,phase:.75},
  {name:"left sleeve",box:[.181,.730,.172,.249],origin:"91% 8%",x:-1.7,y:1.2,rotation:-.8,seconds:5.8,phase:.24},
  {name:"right sleeve",box:[.706,.743,.142,.257],origin:"7% 10%",x:1.7,y:1.4,rotation:.8,seconds:6.1,phase:.59},
  {name:"upper left paper corner",box:[.026,.035,.131,.117],origin:"16% 8%",x:.4,y:.35,rotation:.25,seconds:8.1,phase:.21},
  {name:"right paper corner",box:[.821,.536,.149,.148],origin:"91% 10%",x:-.4,y:.35,rotation:-.28,seconds:8.7,phase:.55}
];

function createNode(className: string) {
  const node=document.createElement("div");
  node.className=className;
  return node;
}

// Eyelids are transient overlays traced to the source eye contours.
// They never change the image file or stretch the face.
let eyeSerial=0;
function makeBlink(picture:HTMLElement,forest:boolean){
  const ns="http://www.w3.org/2000/svg";
  const svg=document.createElementNS(ns,"svg");
  svg.setAttribute("class","zs-rig-eyelids");
  svg.setAttribute("viewBox",forest?"0 0 2400 1498":"0 0 1500 1125");
  svg.setAttribute("preserveAspectRatio","none");
  svg.style.cssText="position:absolute;inset:0;width:100%;height:100%;pointer-events:none;opacity:0";
  const group=document.createElementNS(ns,"g");
  group.setAttribute("transform",forest?"translate(1080 385) scale(.5)":"translate(555 360) scale(.5)");
  const defs=document.createElementNS(ns,"defs");
  svg.append(defs,group);
  const eyes=forest?[
    {outline:"M59 100 C76 70 104 53 133 55 C163 55 184 80 198 106 C181 121 156 138 130 139 C102 139 74 122 59 100 Z",top:"M59 100 C76 70 104 53 133 55 C163 55 184 80 198 106",left:[59,100],right:[198,106],open:[175,69,105,62],closed:[161,140,95,138],colors:["#bac6b6","#b9c5b7"],ink:"#4d695b"},
    {outline:"M271 100 C287 68 310 54 337 55 C366 54 389 80 401 103 C379 125 356 139 333 139 C306 140 286 122 271 100 Z",top:"M271 100 C287 68 310 54 337 55 C366 54 389 80 401 103",left:[271,100],right:[401,103],open:[379,65,307,65],closed:[370,141,305,139],colors:["#c3c6b2","#c2c7b0"],ink:"#4d6255"}
  ]:[
    {outline:"M54 151 C88 124 104 96 149 84 C205 72 262 86 287 119 L310 151 C275 185 269 215 239 222 L176 225 C115 222 74 192 54 151 Z",top:"M54 151 C88 124 104 96 149 84 C205 72 262 86 310 151",left:[54,151],right:[310,151],open:[266,82,134,84],closed:[250,218,116,211],colors:["#f8e8df","#fbe4de"],ink:"#4c2b2b"},
    {outline:"M500 139 C536 97 552 77 597 76 C651 78 703 112 739 151 C719 198 677 222 633 224 L548 224 C527 211 514 184 500 139 Z",top:"M500 139 C536 97 552 77 597 76 C651 78 703 112 739 151",left:[500,139],right:[739,151],open:[692,84,550,78],closed:[672,213,550,208],colors:["#f8e2da","#fbe6df"],ink:"#4c282b"}
  ];
  const layers=eyes.map((eye,i)=>{
    const id="zs-eye-"+(++eyeSerial)+"-"+i;
    const grad=document.createElementNS(ns,"linearGradient");
    grad.setAttribute("id",id);grad.setAttribute("x1","0");grad.setAttribute("y1","0");grad.setAttribute("x2","0");grad.setAttribute("y2","1");
    eye.colors.forEach((color,j)=>{const stop=document.createElementNS(ns,"stop");stop.setAttribute("offset",String(j));stop.setAttribute("stop-color",color);grad.append(stop)});
    const clip=document.createElementNS(ns,"clipPath");
    clip.setAttribute("id",id+"-clip");
    const bound=document.createElementNS(ns,"path");
    bound.setAttribute("d",eye.outline);clip.append(bound);defs.append(grad,clip);
    const lid=document.createElementNS(ns,"path");
    lid.setAttribute("fill","url(#"+id+")");lid.setAttribute("clip-path","url(#"+id+"-clip)");
    const lash=document.createElementNS(ns,"path");
    lash.setAttribute("fill","none");lash.setAttribute("stroke",eye.ink);
    lash.setAttribute("stroke-width",forest?"5.2":"9.2");lash.setAttribute("stroke-linecap","round");
    lash.setAttribute("clip-path","url(#"+id+"-clip)");
    group.append(lid,lash);return {eye,lid,lash};
  });
  picture.append(svg);
  const blink={amount:0};
  const paint=()=>{
    const p=blink.amount;
    svg.style.opacity=p<.015?"0":String(Math.min(1,p*9));
    for(const {eye,lid,lash} of layers){
      const c=eye.open.map((v,i)=>v+(eye.closed[i]-v)*p);
      const end=eye.right.join(" "),start=eye.left.join(" ");
      const overshoot=Math.max(0,(p-.67)/.33)*(forest?25:52);
      const cover=c.map((v,i)=>i%2?v+overshoot:v);
      const d=eye.top+" C "+cover.join(" ")+" "+start+" Z";
      lid.setAttribute("d",d);
      lash.setAttribute("d","M "+end+" C "+c.join(" ")+" "+start);
      lash.setAttribute("stroke-width",String((forest?5.2:9.2)*(1-.38*p)));
    }
  };
  const timeline=gsap.timeline({repeat:-1,paused:true});
  const close=()=>timeline.to(blink,{amount:1,duration:.115,ease:"power2.in",onUpdate:paint})
    .to(blink,{amount:1,duration:.042,onUpdate:paint})
    .to(blink,{amount:0,duration:.18,ease:"power2.out",onUpdate:paint});
  timeline.to(blink,{amount:0,duration:2.7});close();
  timeline.to(blink,{amount:0,duration:4.15});close();
  timeline.to(blink,{amount:0,duration:2.8});close();
  timeline.to(blink,{amount:0,duration:.24});close();
  timeline.to(blink,{amount:0,duration:4.9});
  paint();
  return timeline;
}

function buildScene(picture: HTMLElement, url: string, forest: boolean) {
  const tweens: gsap.core.Animation[]=[];
  // Each stationary soft aperture covers the original location; only the
  // matching texture inside is translated/rotated. No mesh or scale warping.
  const parts=(forest?forestParts:witchParts).map(part=>{
    const aperture=createNode("zs-rig-aperture");
    const moving=createNode("zs-rig-texture");
    aperture.dataset.part=part.name;
    if(part.mask)aperture.style.maskImage=part.mask;
    if(part.clip)aperture.style.clipPath=part.clip;
    aperture.append(moving);picture.append(aperture);
    moving.style.transformOrigin=part.origin;
    return {part,aperture,moving};
  });
  // All parts feel the same breeze. The roots move first; longer hair and
  // fabric lag behind and settle more slowly. Use a 60-second seamless
  // score with several non-synchronous waves instead of short identical loops.
  const clock={t:0};
  const breeze=(t:number)=>.55*Math.sin(t*Math.PI/3)+.32*Math.sin(t*Math.PI/5+.78)+.13*Math.sin(t*Math.PI/10-1.4);
  const paintWind=()=>{
    const t=clock.t;
    for(const {part,moving} of parts){
      const hair=/hair|fringe|lock|braid|ponytail|ahoge|ornament/.test(part.name);
      const cloth=/sleeve|skirt|tassel/.test(part.name);
      const leaf=/leaf|leaves|canopy/.test(part.name);
      const delay=hair?.12+part.phase*.52:cloth?.52+part.phase*.68:leaf?.1+part.phase*.45:.62+part.phase*.3;
      const wave=breeze(t-delay),follow=breeze(t-delay-.32);
      const nearFace=/upper fringe|^fringe tip$|center fringe tip/.test(part.name);
      const fringeEnd=part.name==="center fringe tip";
      const loose=/ponytail|long lock|braid|tassel|skirt|left fringe tip|center fringe tip/.test(part.name);
      // A little faster secondary motion occurs at loose ends during a gust.
      // The common wind still determines the direction; the face-adjacent
      // fringe stays restrained so the eyes and facial contour remain stable.
      const flutter=loose?.105*Math.sin((t-delay)*Math.PI+part.phase*6.28)*Math.abs(wave):0;
      const breath=cloth?Math.sin(t*Math.PI/2)*.22:0;
      const x=Math.abs(part.x)*(wave+flutter)*(hair?(nearFace?(fringeEnd?.56:.52):.64):cloth?.69:leaf?1.08:.85);
      const y=part.y*(follow*(nearFace?(fringeEnd?.48:.43):.51)+breath);
      const turn=nearFace?(fringeEnd?1.7:1.6):hair?(loose?1.88:1.65):cloth?1.65:leaf?(part.name==="umbrella leaf"?1.45:1.8):1.15;
      const rotation=(leaf?Math.abs(part.rotation):-Math.abs(part.rotation))*((follow+flutter)*turn);
      moving.style.transform=`translate3d(${x}%,${y}%,0) rotate(${rotation}deg)`;
    }
  };
  const gust=gsap.to(clock,{t:60,duration:60,ease:"none",repeat:-1,paused:true,onUpdate:paintWind});
  tweens.push(gust);
  const addLight=(x:number,y:number,w:number,h:number,delay:number,duration:number,kind:string)=>{
    const light=createNode("zs-rig-light "+kind);
    light.style.cssText=`left:${x*100}%;top:${y*100}%;width:${w*100}%;height:${h*100}%`;
    picture.append(light);
    const tl=gsap.timeline({repeat:-1,paused:true,delay});
    tl.fromTo(light,{xPercent:-18,yPercent:12,opacity:0},{xPercent:0,yPercent:0,opacity:1,duration:duration*.32,ease:"sine.inOut"})
      .to(light,{xPercent:24,yPercent:-16,opacity:0,duration:duration*.68,ease:"sine.inOut"});
    tweens.push(tl);
  };
  if(forest){
    // Water highlights move over the water on either side of the legs.
    addLight(.22,.782,.18,.029,0,4.9,"zs-rig-water");
    addLight(.235,.845,.20,.020,1.3,5.7,"zs-rig-water");
    addLight(.584,.752,.14,.024,.8,5.1,"zs-rig-water");
    addLight(.59,.852,.15,.021,2.1,6.4,"zs-rig-water");
    addLight(.66,.09,.30,.30,0,7.4,"zs-rig-glow");
  }else{
    addLight(.69,.04,.38,.52,0,8.3,"zs-rig-glow");
    addLight(.05,.18,.24,.46,2.4,9.1,"zs-rig-glow");
  }
  // A few small drifting particles in the scenery, away from the face.
  const motes=forest?[[.18,.26],[.30,.41],[.73,.26],[.84,.48],[.62,.17],[.27,.62]]:[[.14,.24],[.82,.21],[.87,.48],[.1,.61]];
  for(let i=0;i<motes.length;i++){
    const [x,y]=motes[i];
    const mote=createNode("zs-rig-mote");
    mote.style.left=x*100+"%";mote.style.top=y*100+"%";
    picture.append(mote);
    const tl=gsap.timeline({repeat:-1,paused:true});
    const d=4.4+i*.57;
    tl.fromTo(mote,{x:0,y:9,opacity:0},{x:13,y:-5,opacity:.68,duration:d*.42,ease:"sine.out"})
      .to(mote,{x:32,y:-29,opacity:0,duration:d*.58,ease:"sine.in"});
    tl.progress((i*.189+.13)%1);tweens.push(tl);
  }
  // Restore the exact, stationary original eye band over every moving
  // texture. Protect the whole lash contour, eye corners and the fringe
  // crossing between the eyes, not only the irises. The soft outer band
  // leaves the upper fringe free to move; blinking stays above this guard.
  const eyeGuard=createNode("zs-rig-eye-guard");
  eyeGuard.style.cssText="position:absolute;inset:0;background-image:inherit;background-size:100% 100%;background-repeat:no-repeat;pointer-events:none";
  eyeGuard.style.maskImage=forest
    ?"radial-gradient(ellipse 5.5% 4.4% at 49.8% 29%,black 0 86%,transparent 100%)"
    :"radial-gradient(ellipse 16% 7.4% at 50.2% 38.4%,black 0 86%,transparent 100%)";
  picture.append(eyeGuard);
  tweens.push(makeBlink(picture,forest));
  function fit(w:number,h:number){
    // Render a padded crop in each aperture, with enough extra source to
    // accommodate the rigid movement. The base and crop align at rest.
    for(const {part,aperture,moving} of parts){
      const [x,y,sw,sh]=part.box;
      const px=x*w,py=y*h,pw=sw*w,ph=sh*h,pad=Math.max(9,Math.min(26,w*.018));
      Object.assign(aperture.style,{left:px+"px",top:py+"px",width:pw+"px",height:ph+"px"});
      Object.assign(moving.style,{left:-pad+"px",top:-pad+"px",width:(pw+2*pad)+"px",height:(ph+2*pad)+"px",
        backgroundImage:`url("${url}")`,backgroundSize:`${w}px ${h}px`,backgroundPosition:`${pad-px}px ${pad-py}px`});
      const [ox,oy]=part.origin.split(" ").map(v=>parseFloat(v)/100);
      moving.style.transformOrigin=`${pad+pw*ox}px ${pad+ph*oy}px`;
    }
  }
  return {fit,play(){tweens.forEach(t=>t.play())},dispose(){tweens.forEach(t=>t.kill())}};
}

export function watchSkinMotion(scene: HTMLElement) {
  const home=scene.closest<HTMLElement>(".zs-home");
  if(!home)return;
  const root=document.documentElement;
  const reduced=matchMedia("(prefers-reduced-motion: reduce)");
  const small=matchMedia("(max-width:740px)");
  let cleanup=()=>{};
  let generation=0;
  const stop=()=>{generation++;cleanup();cleanup=()=>{}};
  const sync=()=>{
    stop();
    const {skin,motion}=root.dataset;
    if((skin!=="nahida"&&skin!=="elaina")||motion==="off"||reduced.matches||document.hidden)return;
    const ticket=generation;
    const forest=skin==="nahida",mobile=small.matches;
    const host=mobile?scene:home;
    const src=mobile?getComputedStyle(scene,"::before").backgroundImage:getComputedStyle(home).backgroundImage;
    const url=src.match(/url\(["']?(.*?)["']?\)/)?.[1];
    if(!url)return;
    const img=new Image();
    img.onload=()=>{
      if(ticket!==generation)return;
      const art=createNode("zs-anime-motion");
      art.setAttribute("aria-hidden","true");
      const picture=createNode("zs-rig-picture");
      picture.style.backgroundImage=`url("${url}")`;
      art.append(picture);
      const rig=buildScene(picture,url,forest);
      const fit=()=>{
        const width=host.clientWidth,height=host.clientHeight;
        const ratio=img.naturalWidth/img.naturalHeight;
        const w=mobile?width:forest?Math.max(width,height*ratio):height*.6*ratio;
        const h=w/ratio;
        Object.assign(picture.style,{width:w+"px",height:h+"px",left:(mobile||forest?0:width+10-w)+"px",top:(mobile||forest?0:12)+"px"});
        rig.fit(w,h);
      };
      host.append(art);fit();home.dataset.animeRig="";rig.play();
      const resize=new ResizeObserver(fit);resize.observe(host);
      cleanup=()=>{resize.disconnect();rig.dispose();art.remove();delete home.dataset.animeRig};
    };
    img.src=url;
  };
  const observer=new MutationObserver(sync);
  observer.observe(root,{attributes:true,attributeFilter:["data-skin","data-motion"]});
  reduced.addEventListener("change",sync);small.addEventListener("change",sync);document.addEventListener("visibilitychange",sync);
  sync();
  return()=>{observer.disconnect();reduced.removeEventListener("change",sync);small.removeEventListener("change",sync);document.removeEventListener("visibilitychange",sync);stop()};
}
