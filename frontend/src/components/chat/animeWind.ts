// Ellipses in original image percentages. Each entry specifies centre, radii,
// signed travel as a percentage of source size, and response delay in seconds.
// Omit the eyes, hands, structural edges and anything held by a character.
type Zone = [number, number, number, number, number, number, number];
const zones: Record<string, Zone[]> = {
  nahida: [
    [42,6,8,6,.12,-.48,.55], [46,15,2,2.6,.22,-.16,.15],
    [43,28,2.9,4.2,.34,-.27,.31], [49,22,3.6,3,.16,.04,.21],
    [56,34,2.3,6,.31,.09,.43], [39,65,7,9,.44,-.35,.51],
    [61,65,7,9,.48,.25,.79], [46,72,3,5,.25,.06,.71],
    [12,43,12,11,.53,-.34,.1], [87,43,13,13,.58,.24,.75],
    [12,70,11,15,.72,-.32,.38], [81,69,8,12,.62,.28,.87],
    [32,85,11,6,.25,.16,.65], [65,84,9,7,.23,-.14,.91]
  ],
  elaina: [
    [44,6,6,5,.28,-.23,.15], [50,24,6,7,.21,.05,.25],
    [34,43,4,13,.34,.08,.33], [68,46,5,12,.35,.09,.52],
    [21,70,8,15,.52,.15,.72], [75,73,7,15,.5,.12,.84],
    [62,84,5,13,.35,.04,.64], [27,87,7,11,.15,-.24,.91],
    [78,88,6,10,.18,-.23,.95]
  ],
  miku: [
    [31,28,8,12,.49,-.41,.45], [66,15,9,12,.67,-.45,.57],
    [61,36,5,9,.41,.22,.31], [44,48,5,7,.25,.18,.21],
    [11,60,10,11,.22,-.44,.7], [84,47,9,10,.22,.37,.85],
    [67,79,11,12,.51,-.93,.61], [89,64,10,10,.53,-.74,.92]
  ],
  madoka: [
    [29,12,18,10,.65,-.42,.42], [15,38,13,16,.34,-.64,.33],
    [32,65,13,12,.49,.41,.72], [82,75,8,21,.59,.11,.83],
    [91,59,7,13,.45,-.42,.67], [82,23,5,9,.27,-.26,.34],
    [48,87,12,10,.39,.32,.81]
  ],
  bocchi: [
    [35,56,4,21,.29,.08,.58], [36,27,3,6,.16,-.12,.27],
    [50,48,2,8,.16,.11,.45], [67,39,2.7,8,.17,-.09,.37],
    [73,14,4,6,.18,-.19,.33], [96,21,3.6,11,.15,-.17,.44],
    [37,91,11,8,.1,.19,.81], [56,56,5,6,.07,.15,.62]
  ],
  lemon: [
    [11,11,9,10,.39,-.48,.12], [30,25,7,15,.22,.26,.47],
    [47,24,5,11,.49,-.52,.23], [63,24,7,12,.49,.34,.45],
    [23,71,14,12,.68,-.44,.31], [90,77,10,13,.74,-.65,.82],
    [54,76,4,15,.36,.06,.61], [76,82,6,15,.47,.28,.75],
    [85,36,3,14,.2,.17,.64], [12,87,9,12,.21,-.26,.57]
  ],
  seabed: [
    [23,22,16,14,.31,-.72,.18], [43,25,9,12,.4,.48,.55],
    [77,30,6,12,.34,.37,.79], [13,70,9,12,.22,-.51,.61],
    [34,80,5,8,.26,-.41,.47], [61,82,5,7,.23,.36,.81],
    [84,80,8,12,.44,-.39,.54], [57,66,4,4,.04,-.14,.74]
  ]
};

export type Quality = "auto" | "high" | "balanced" | "eco";
export function mountWind(scene: HTMLElement, skin: string, quality: Quality, strength: number) {
  const home = scene.closest<HTMLElement>(".zs-home");
  if (!home || !Object.prototype.hasOwnProperty.call(zones,skin)) return () => {};
  const classic = skin === "nahida" || skin === "elaina";
  const desktop = classic && matchMedia("(min-width:741px)").matches;
  const host = desktop ? home : scene;
  const bg = getComputedStyle(host,desktop ? null : "::before").backgroundImage;
  const src = bg.match(/url\(["']?(.*?)["']?\)/)?.[1];
  if (!src) return () => {};
  const image = new Image();
  const layer = document.createElement("div");
  layer.className = "zs-wind";
  layer.setAttribute("aria-hidden","true");
  const canvas = document.createElement("canvas");
  layer.append(canvas);
  let stopped=false, frame=0, observer:ResizeObserver | undefined;
  let gl: WebGLRenderingContext | null = null;
  function dispose(){
    if(stopped) return;
    stopped=true;
    image.onload=null;
    cancelAnimationFrame(frame);
    observer?.disconnect();
    layer.remove();
    host.removeAttribute("data-wind-ready");
    gl?.getExtension("WEBGL_lose_context")?.loseContext();
    gl=null;
  }
  canvas.addEventListener("webglcontextlost",dispose);
  image.onload=()=>{
    if(stopped) return;
    const g=canvas.getContext("webgl",{alpha:true,antialias:false,depth:false,stencil:false,powerPreference:"low-power"});
    if(!g) return;
    gl=g;
    const program=g.createProgram();
    if(!program) return dispose();
    const compile=(type:number,source:string)=>{
      const shader=g.createShader(type);
      if(!shader) return false;
      g.shaderSource(shader,source);
      g.compileShader(shader);
      g.attachShader(program,shader);
      g.deleteShader(shader);
      return true;
    };
    // Bind each vertex once to its strongest local wind response. Interpolate
    // UVs continuously across triangles, with no duplicate image at the edges.
    compile(g.VERTEX_SHADER,`
      attribute vec2 uv;
      attribute vec3 bend;
      uniform vec4 crop;
      uniform float time, power;
      varying vec2 sampleUV;
      void main(){
        float t=time-bend.z;
        float wind=.53*sin(t*1.18)+.28*sin(t*.67+.85)+.19*sin(t*1.94-.8);
        float tail=.16*sin(2.65*t+.32)*abs(wind);
        vec2 pos=uv+bend.xy*vec2(wind+tail,wind+.18*sin(t*1.4))*power;
        gl_Position=vec4((pos*crop.xy+crop.zw)*vec2(2.,-2.)+vec2(-1.,1.),0.,1.);
        sampleUV=uv;
      }`);
    compile(g.FRAGMENT_SHADER,`
      precision mediump float;
      uniform sampler2D art;
      varying vec2 sampleUV;
      void main(){gl_FragColor=texture2D(art,sampleUV);}
    `);
    g.linkProgram(program);
    if(!g.getProgramParameter(program,g.LINK_STATUS)) return dispose();
    g.useProgram(program);
    const n=140, m=100, points:number[]=[], indices:number[]=[];
    for(let j=0;j<=m;j++) for(let i=0;i<=n;i++){
      const x=i/n,y=j/m;
      let best=0,dx=0,dy=0,lag=0;
      for(const [cx,cy,rx,ry,tx,ty,delay] of zones[skin]){
        const r=((x*100-cx)/rx)**2+((y*100-cy)/ry)**2;
        if(r>=1) continue;
        const w=(1-r)**2*(1+2*r);
        if(w<=best) continue;
        best=w;
        const edge=Math.min(1,x*40,(1-x)*40,y*40,(1-y)*40);
        dx=tx*w*edge/100; dy=ty*w*edge/100; lag=delay+y*.35;
      }
      points.push(x,y,dx,dy,lag);
      if(i<n && j<m){
        const a=j*(n+1)+i,b=a+n+1;
        indices.push(a,a+1,b,b,a+1,b+1);
      }
    }
    g.bindBuffer(g.ARRAY_BUFFER,g.createBuffer());
    g.bufferData(g.ARRAY_BUFFER,new Float32Array(points),g.STATIC_DRAW);
    for(const [name,count,offset] of [["uv",2,0],["bend",3,8]] as const){
      const loc=g.getAttribLocation(program,name);
      g.vertexAttribPointer(loc,count,g.FLOAT,false,20,offset);
      g.enableVertexAttribArray(loc);
    }
    g.bindBuffer(g.ELEMENT_ARRAY_BUFFER,g.createBuffer());
    g.bufferData(g.ELEMENT_ARRAY_BUFFER,new Uint16Array(indices),g.STATIC_DRAW);
    g.bindTexture(g.TEXTURE_2D,g.createTexture());
    for(const key of [g.TEXTURE_WRAP_S,g.TEXTURE_WRAP_T]) g.texParameteri(g.TEXTURE_2D,key,g.CLAMP_TO_EDGE);
    for(const key of [g.TEXTURE_MIN_FILTER,g.TEXTURE_MAG_FILTER]) g.texParameteri(g.TEXTURE_2D,key,g.LINEAR);
    g.pixelStorei(g.UNPACK_PREMULTIPLY_ALPHA_WEBGL,1);
    // Pre-filter on small screens so downsampled hair lines do not shimmer.
    const limit=Math.min(g.getParameter(g.MAX_TEXTURE_SIZE),Math.max(960,host.clientWidth*Math.min(devicePixelRatio,2)*1.25));
    let source:HTMLImageElement|HTMLCanvasElement=image;
    if(image.naturalWidth>limit){
      const smaller=document.createElement("canvas");
      smaller.width=Math.round(limit);
      smaller.height=Math.round(limit*image.naturalHeight/image.naturalWidth);
      const ctx=smaller.getContext("2d");
      if(ctx){
        ctx.imageSmoothingQuality="high";
        ctx.drawImage(image,0,0,smaller.width,smaller.height);
        source=smaller;
      }
    }
    g.texImage2D(g.TEXTURE_2D,0,g.RGBA,g.RGBA,g.UNSIGNED_BYTE,source);
    if(g.getError()!==g.NO_ERROR) return dispose();
    const crop=g.getUniformLocation(program,"crop"),time=g.getUniformLocation(program,"time");
    g.uniform1f(g.getUniformLocation(program,"power"),strength);
    const narrow=matchMedia("(max-width:740px)").matches;
    let fps=quality==="eco"?24:quality==="balanced"||quality==="auto"&&narrow?30:60;
    function fit(){
      const style=getComputedStyle(host,"::before");
      const w=desktop?host.clientWidth:parseFloat(style.width)||host.clientWidth;
      const h=desktop?host.clientHeight:parseFloat(style.height)||host.clientHeight;
      if(!w||!h) return;
      if(!desktop) Object.assign(layer.style,{width:w+"px",height:h+"px",top:style.top,right:style.right,maskImage:style.maskImage,maskComposite:style.maskComposite});
      const ratio=image.naturalWidth/image.naturalHeight;
      const iw=desktop&&skin==="elaina"?h*.6*ratio:classic&&!desktop?w:Math.max(w,h*ratio);
      const ih=iw/ratio;
      const pos=(v:string)=>v.endsWith("%")?parseFloat(v)/100:0;
      const left=desktop?(skin==="elaina"?w+10-iw:0):(w-iw)*pos(style.backgroundPositionX);
      const top=desktop?(skin==="elaina"?12:0):(h-ih)*pos(style.backgroundPositionY);
      const scale=Math.min(devicePixelRatio,Math.sqrt((quality==="eco"?650000:quality==="high"?3600000:2000000)/(w*h)));
      canvas.width=Math.round(w*scale);canvas.height=Math.round(h*scale);
      g!.viewport(0,0,canvas.width,canvas.height);
      g!.uniform4f(crop,iw/w,ih/h,left/w,top/h);
    }
    let last=0,clock=0,slow=0;
    function draw(now:number){
      if(stopped) return;
      frame=requestAnimationFrame(draw);
      const elapsed=now-last;
      if(last && elapsed<1000/fps-.6) return;
      if(quality==="auto" && fps===60 && last){
        slow=elapsed>26?slow+1:Math.max(0,slow-1);
        if(slow>18) fps=30;
      }
      clock+=Math.min(elapsed,70)/1000;
      last=now;
      g!.uniform1f(time,clock);
      g!.clear(g!.COLOR_BUFFER_BIT);
      g!.drawElements(g!.TRIANGLES,indices.length,g!.UNSIGNED_SHORT,0);
    }
    fit();
    if(classic && quality!=="eco"){
      const light=document.createElement("div");
      light.className="zs-wind-light";
      layer.append(light);
    }
    host.append(layer);
    host.dataset.windReady=skin;
    observer=new ResizeObserver(fit);observer.observe(host);
    draw(performance.now());
  };
  image.src=src;
  return dispose;
}
