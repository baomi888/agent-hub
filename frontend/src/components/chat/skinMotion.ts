import { gsap } from "gsap";

type Part = {
  name: string;
  box: [number, number, number, number]; // normalized source-image x/y/width/height
  origin: string; // anatomical attachment point in the mask
  mask?: string;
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

function buildScene(picture: HTMLElement, url: string, forest: boolean) {
  const tweens: gsap.core.Animation[]=[];
  // Each stationary soft aperture covers the original location; only the
  // matching texture inside is translated/rotated. No mesh or scale warping.
  const parts=(forest?forestParts:witchParts).map(part=>{
    const aperture=createNode("zs-rig-aperture");
    const moving=createNode("zs-rig-texture");
    aperture.dataset.part=part.name;
    if(part.mask)aperture.style.maskImage=part.mask;
    aperture.append(moving);picture.append(aperture);
    gsap.set(moving,{transformOrigin:part.origin});
    const tween=gsap.timeline({repeat:-1,paused:true,defaults:{ease:"sine.inOut",force3D:true}});
    // A small wind impulse, delayed recovery and softer reverse swing.
    tween.to(moving,{xPercent:part.x,yPercent:part.y,rotation:part.rotation,duration:part.seconds*.36})
      .to(moving,{xPercent:-part.x*.36,yPercent:-part.y*.28,rotation:-part.rotation*.36,duration:part.seconds*.44})
      .to(moving,{xPercent:0,yPercent:0,rotation:0,duration:part.seconds*.20});
    tween.progress(part.phase);
    tweens.push(tween);
    return {part,aperture,moving};
  });
  const addLight=(x:number,y:number,w:number,h:number,delay:number,duration:number,kind:string)=>{
    const light=createNode("zs-rig-light "+kind);
    light.style.cssText=`left:${x*100}%;top:${y*100}%;width:${w*100}%;height:${h*100}%`;
    picture.append(light);
    const tl=gsap.timeline({repeat:-1,paused:true,delay});
    tl.fromTo(light,{xPercent:-13,yPercent:11,opacity:0},{xPercent:0,yPercent:0,opacity:1,duration:duration*.32,ease:"sine.inOut"})
      .to(light,{xPercent:17,yPercent:-15,opacity:0,duration:duration*.68,ease:"sine.inOut"});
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
    tl.fromTo(mote,{x:0,y:9,opacity:0},{x:8,y:-5,opacity:.58,duration:d*.42,ease:"sine.out"})
      .to(mote,{x:18,y:-27,opacity:0,duration:d*.58,ease:"sine.in"});
    tl.progress((i*.189+.13)%1);tweens.push(tl);
  }
  function fit(w:number,h:number){
    // Render a padded crop in each aperture, with enough extra source to
    // accommodate the rigid movement. The base and crop align at rest.
    for(const {part,aperture,moving} of parts){
      const [x,y,sw,sh]=part.box;
      const px=x*w,py=y*h,pw=sw*w,ph=sh*h,pad=Math.max(9,Math.min(26,w*.018));
      Object.assign(aperture.style,{left:px+"px",top:py+"px",width:pw+"px",height:ph+"px"});
      Object.assign(moving.style,{left:-pad+"px",top:-pad+"px",width:(pw+2*pad)+"px",height:(ph+2*pad)+"px",
        backgroundImage:`url("${url}")`,backgroundSize:`${w}px ${h}px`,backgroundPosition:`${pad-px}px ${pad-py}px`});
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
