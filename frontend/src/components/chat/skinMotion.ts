// The original WebP is sampled directly. All coordinates are in source-image
// space so the hand-authored motion regions survive responsive cropping.
const vertex = `
precision highp float;
uniform float time,forest;
attribute vec2 position;
varying vec2 sampleUV;
varying float sceneLight;
float region(vec2 p,vec2 c,vec2 r){
  float d=length((p-c)/r);
  return 1.-smoothstep(.28,1.,d);
}
// A brief, localized eyelid compression uses only the pixels of the source eye.
float blink(vec2 p,vec2 c,vec2 size,float amount){
  vec2 a=(p-c)/size;
  float m=(1.-smoothstep(.50,1.,abs(a.x)))*(1.-smoothstep(.28,1.,abs(a.y)));
  return (p.y-c.y)*m*amount*2.0;
}
vec2 bend(vec2 p,vec2 c,vec2 r,vec2 a,float rate,float phase){
  float m=region(p,c,r);
  return m*a*sin(time*rate+phase-p.y*7.);
}
void main(){
  gl_Position=vec4(position,0.,1.);
  vec2 p=vec2(position.x*.5+.5,.5-position.y*.5),q=p,d=vec2(0.);
  float t=time;
  if(forest>.5){
    // Crown leaves, fringe tips, left and right locks, tied white hair.
    d+=bend(p,vec2(.472,.154),vec2(.045,.082),vec2(.010,.004),1.12,1.5);
    d+=bend(p,vec2(.428,.292),vec2(.039,.095),vec2(.012,.003),1.37,.2);
    d+=bend(p,vec2(.563,.327),vec2(.045,.116),vec2(.013,.006),1.15,1.6);
    d+=bend(p,vec2(.508,.205),vec2(.057,.052),vec2(.006,.004),1.26,2.4);
    // Protect the facial features and hands. Sleeves, ribbons and skirt
    // have their own phase and taper toward the body.
    d+=bend(p,vec2(.432,.445),vec2(.077,.099),vec2(.009,.005),1.03,.3);
    d+=bend(p,vec2(.568,.484),vec2(.083,.094),vec2(.012,.006),1.17,2.9);
    d+=bend(p,vec2(.385,.651),vec2(.119,.126),vec2(.015,.007),1.08,1.2);
    d+=bend(p,vec2(.617,.659),vec2(.113,.137),vec2(.015,.008),1.24,2.3);
    d+=bend(p,vec2(.458,.675),vec2(.042,.115),vec2(.005,.008),1.31,1.6);
    // Broad leaf canopy is anchored near the stem; the outer tip flexes.
    d+=bend(p,vec2(.456,.058),vec2(.16,.14),vec2(.007,.015),.85,1.4);
    // Separate banks of foliage, foreground reeds and shallow water.
    d+=bend(p,vec2(.155,.411),vec2(.26,.30),vec2(.014,.008),.91,2.2);
    d+=bend(p,vec2(.843,.415),vec2(.25,.28),vec2(.015,.01),1.17,.1);
    d+=bend(p,vec2(.09,.725),vec2(.21,.36),vec2(.017,.009),1.3,1.1);
    d+=bend(p,vec2(.936,.757),vec2(.18,.34),vec2(.016,.009),.96,2.8);
    float water=smoothstep(.68,.80,p.y)*(1.-region(p,vec2(.5,.80),vec2(.12,.27)));
    d.x+=water*.006*sin(95.*p.y+2.8*t+10.*p.x);
    d.y+=water*.0025*sin(55.*p.y-2.1*t);
    d*=1.-region(p,vec2(.50,.293),vec2(.057,.083));
  }else{
    // The fringe, ahoge, long side locks and braid tips have different
    // attachment points, travel distances and delays.
    d+=bend(p,vec2(.445,.057),vec2(.102,.084),vec2(.011,.006),1.45,1.1);
    d+=bend(p,vec2(.475,.275),vec2(.12,.09),vec2(.005,.004),1.31,.4);
    d+=bend(p,vec2(.288,.477),vec2(.101,.27),vec2(.011,.006),1.12,.5);
    d+=bend(p,vec2(.699,.482),vec2(.11,.29),vec2(.013,.006),1.25,2.2);
    d+=bend(p,vec2(.265,.743),vec2(.13,.22),vec2(.017,.008),1.20,2.2);
    d+=bend(p,vec2(.708,.788),vec2(.16,.21),vec2(.018,.008),1.09,.3);
    d+=bend(p,vec2(.634,.86),vec2(.065,.15),vec2(.010,.005),1.66,2.3);
    d+=bend(p,vec2(.225,.895),vec2(.17,.14),vec2(.009,.008),1.17,1.7);
    d+=bend(p,vec2(.783,.901),vec2(.18,.15),vec2(.010,.008),1.06,.4);
    // Face and cup remain fixed. The printed artwork on the wall remains
    // geometrically fixed; only its light changes.
    d*=1.-region(p,vec2(.505,.43),vec2(.14,.15));
    d*=1.-region(p,vec2(.50,.82),vec2(.10,.16));
  }
  float edge=smoothstep(0.,.035,min(min(p.x,1.-p.x),min(p.y,1.-p.y)));
  q=clamp(p+d*edge,0.,1.);
  float cycle=mod(t+(forest>.5?1.7:3.1),5.8);
  float closing=1.-smoothstep(.025,.155,abs(cycle-2.75));
  if(forest>.5){
    q.y+=blink(p,vec2(.477,.292),vec2(.025,.029),closing);
    q.y+=blink(p,vec2(.523,.292),vec2(.025,.029),closing);
  }else{
    q.y+=blink(p,vec2(.443,.388),vec2(.055,.058),closing);
    q.y+=blink(p,vec2(.563,.388),vec2(.055,.058),closing);
  }

  // Moving caustic bands in the pond, or slow warm window illumination.
  float light=forest>.5 ?
    (.55+.45*sin(95.*p.y+5.*p.x-2.4*t))*smoothstep(.76,.94,p.y)*.056 :
    region(p,vec2(.88,.24),vec2(.42,.68))*(.5+.5*sin(t*.64+p.x*5.))*.055;
  sampleUV=q;sceneLight=light;
}
`;
const fragment = `
precision mediump float;
uniform sampler2D image;
varying vec2 sampleUV;
varying float sceneLight;
void main(){
  vec4 c=texture2D(image,sampleUV);
  c.rgb=mix(c.rgb,vec3(1.,.97,.76),sceneLight*c.a);
  gl_FragColor=c;
}
`;

function renderer(canvas: HTMLCanvasElement, source: HTMLImageElement, forest: boolean) {
  const gl = canvas.getContext("webgl", { alpha: true, premultipliedAlpha: false, antialias: false, powerPreference: "low-power" });
  if (!gl) return;
  const program = gl.createProgram();
  if (!program) return;
  const shaders: WebGLShader[] = [];
  for (const [type, code] of [[gl.VERTEX_SHADER,vertex],[gl.FRAGMENT_SHADER,fragment]] as const) {
    const s = gl.createShader(type);
    if (!s) return;
    gl.shaderSource(s, code);gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) return;
    gl.attachShader(program,s);shaders.push(s);
  }
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) return;
  gl.useProgram(program);
  const buffer = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER,buffer);
  // Interpolate the authored deformation on a dense mesh. This avoids
  // evaluating every motion region for every screen pixel.
  const nx=112,ny=84;
  const verts=new Float32Array((nx+1)*(ny+1)*2);
  const indices=new Uint16Array(nx*ny*6);
  let v=0,j=0;
  for(let y=0;y<=ny;y++)for(let x=0;x<=nx;x++){verts[v++]=2*x/nx-1;verts[v++]=1-2*y/ny}
  for(let y=0;y<ny;y++)for(let x=0;x<nx;x++){
    const a=y*(nx+1)+x,b=a+nx+1;
    indices[j++]=a;indices[j++]=b;indices[j++]=a+1;
    indices[j++]=a+1;indices[j++]=b;indices[j++]=b+1;
  }
  gl.bufferData(gl.ARRAY_BUFFER,verts,gl.STATIC_DRAW);
  const index=gl.createBuffer();
  gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,index);
  gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,indices,gl.STATIC_DRAW);
  const loc = gl.getAttribLocation(program,"position");
  gl.enableVertexAttribArray(loc);gl.vertexAttribPointer(loc,2,gl.FLOAT,false,0,0);
  const texture=gl.createTexture();
  gl.bindTexture(gl.TEXTURE_2D,texture);
  gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MAG_FILTER,gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_S,gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_T,gl.CLAMP_TO_EDGE);
  gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,source);
  const uniform=gl.getUniformLocation(program,"time");
  gl.uniform1f(gl.getUniformLocation(program,"forest"),forest?1:0);
  return {
    paint(t:number){gl.viewport(0,0,canvas.width,canvas.height);gl.uniform1f(uniform,t);gl.drawElements(gl.TRIANGLES,indices.length,gl.UNSIGNED_SHORT,0)},
    dispose(){gl.deleteTexture(texture);gl.deleteBuffer(buffer);gl.deleteBuffer(index);for(const s of shaders)gl.deleteShader(s);gl.deleteProgram(program)}
  };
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
      const art=document.createElement("div");
      art.className="zs-anime-motion";
      art.setAttribute("aria-hidden","true");
      const canvas=document.createElement("canvas");
      art.append(canvas);
      const render=renderer(canvas,img,forest);
      // On systems with WebGL disabled, keep independent local motion using
      // compositor masks of the exact same source (no whole-image translation).
      const picture=render?canvas:document.createElement("div");
      if(!render){
        canvas.remove();art.append(picture);
        picture.className="zs-anime-fallback";
        picture.style.backgroundImage=`url("${url}")`;
        const zones=forest?[
          [.47,.15,.055,.10,6,3,4.8],[.43,.29,.04,.09,7,2,4.2],[.56,.34,.05,.12,8,3,5.1],
          [.38,.65,.13,.13,9,4,5.6],[.62,.66,.12,.14,8,5,4.7],[.45,.06,.16,.15,3,9,6.2],
          [.16,.41,.26,.30,8,4,6.7],[.84,.41,.25,.28,9,4,5.3],[.09,.75,.20,.30,7,5,4.9]
        ]:[
          [.445,.057,.10,.09,7,3,4.5],[.29,.48,.10,.27,7,3,5.6],[.70,.48,.11,.29,8,3,5.0],
          [.265,.74,.13,.22,8,4,4.7],[.71,.79,.16,.21,9,4,5.5],[.63,.86,.07,.15,6,3,4.1],
          [.225,.895,.17,.14,6,4,5.8],[.783,.901,.18,.15,6,4,6.1]
        ];
        for(const [x,y,rx,ry,dx,dy,duration] of zones){
          const patch=document.createElement("div");
          patch.className="zs-anime-patch";
          const mask=`radial-gradient(ellipse ${rx*100}% ${ry*100}% at ${x*100}% ${y*100}%,black 22%,transparent 100%)`;
          patch.style.maskImage=mask;
          patch.style.setProperty("--dx",`${dx}px`);patch.style.setProperty("--dy",`${dy}px`);
          patch.style.animationDuration=`${duration}s`;patch.style.animationDelay=`-${x*4+y}s`;
          picture.append(patch);
        }
      }
      let quality=1;
      const fit=()=>{
        const width=host.clientWidth,height=host.clientHeight;
        const ratio=img.naturalWidth/img.naturalHeight;
        const w=mobile?width:forest?Math.max(width,height*ratio):height*.6*ratio;
        const h=w/ratio;
        picture.style.cssText+=`;width:${w}px;height:${h}px;left:${mobile||forest?0:width+10-w}px;top:${mobile||forest?0:12}px`;
        const resolution=quality*Math.min(devicePixelRatio,1.25,1280/w,820/h);
        if(render){canvas.width=Math.max(1,Math.round(w*resolution));canvas.height=Math.max(1,Math.round(h*resolution));}
      };
      host.append(art);fit();render?.paint(0);
      home.dataset.animeRig="";
      const resize=new ResizeObserver(fit);resize.observe(host);
      let frame=0;
      const start=performance.now();
      let count=0,slow=0,last=start;
      const animate=(now:number)=>{
        // Reduce fill cost on slower integrated GPUs. Timing is always
        // wall-clock based, and the source asset itself remains untouched.
        if(count<90){count++;if(now-last>24)slow++;if(count===45&&slow>13){quality=.76;fit();}}
        last=now;
        render?.paint((now-start)*.001);frame=requestAnimationFrame(animate);
      };
      if(render)frame=requestAnimationFrame(animate);
      const lost=()=>stop();
      canvas.addEventListener("webglcontextlost",lost);
      cleanup=()=>{cancelAnimationFrame(frame);resize.disconnect();canvas.removeEventListener("webglcontextlost",lost);render?.dispose();art.remove();delete home.dataset.animeRig};
    };
    img.src=url;
  };
  const observer=new MutationObserver(sync);
  observer.observe(root,{attributes:true,attributeFilter:["data-skin","data-motion"]});
  reduced.addEventListener("change",sync);small.addEventListener("change",sync);document.addEventListener("visibilitychange",sync);
  sync();
  return()=>{observer.disconnect();reduced.removeEventListener("change",sync);small.removeEventListener("change",sync);document.removeEventListener("visibilitychange",sync);stop()};
}
