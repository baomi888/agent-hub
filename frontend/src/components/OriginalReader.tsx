"use client";

import { useEffect, useRef, useState } from "react";
import type { PDFDocumentProxy } from "pdfjs-dist";
import PagedReader from "./PagedReader";
import { normZh } from "@/lib/quoteMatch";

import { readOriginal } from "./readOriginal";
export { readOriginal };
/** 高亮矩形（相对画布左上角的 CSS 像素坐标） */
interface HlRect { l: number; t: number; w: number; h: number }

/** 在整页归一化文本里定位引用原文，返回 [start,end) 归一化下标。
 *  先试精确包含；不成再用 shingle 投票做模糊定位（OCR 空格/换行差异容忍）。
 *  定位失败返回 null——调用方降级为不标注。 */
function findMatchRange(pageNorm: string, needle: string): [number, number] | null {
  if (!needle || needle.length < 4 || needle.length > pageNorm.length) return null;
  const exact = pageNorm.indexOf(needle);
  if (exact >= 0) return [exact, exact + needle.length];
  if (needle.length < 12) return null;
  // shingle 投票：needle 每 4 字取一个 8 字 shingle，在页文本里找位置，
  // 每个命中位置给「候选起点 = pos - shingle在needle里的偏移」投一票。
  const SH = 8, STEP = 4;
  const votes = new Map<number, number>();
  let total = 0;
  for (let o = 0; o + SH <= needle.length; o += STEP) {
    const sh = needle.slice(o, o + SH);
    let pos = pageNorm.indexOf(sh);
    total++;
    while (pos >= 0) {
      const cand = pos - o;
      votes.set(cand, (votes.get(cand) ?? 0) + 1);
      pos = pageNorm.indexOf(sh, pos + 1);
    }
  }
  if (!total) return null;
  let bestStart = -1;
  let bestVotes = 0;
  for (const [cand, c] of votes) {
    if (c > bestVotes) { bestVotes = c; bestStart = cand; }
  }
  if (bestStart < 0 || bestVotes < Math.max(2, Math.ceil(total * 0.4))) return null;
  const end = bestStart + needle.length;
  if (bestStart < 0 || end > pageNorm.length) return null;
  // 复核：窗口与 needle 的重合率要过半才认（投票可能被重复片段骗）
  const win = pageNorm.slice(bestStart, end);
  let hit = 0;
  for (let i = 0; i + 2 <= win.length; i++) if (needle.includes(win.slice(i, i + 2))) hit++;
  if (hit / Math.max(1, win.length - 1) < 0.5) return null;
  return [bestStart, end];
}

/** 宽松版定位：整段 needle 对不上时，逐级试头部/尾部截断。
 *  为什么需要它：docx/pptx 的 500 字检索片段常横跨两页（P4 反查落地页用的
 *  就是片段头或尾锚点），整段 needle 在任何单页都连续不中 → 荧光全灭
 *  （2026-12-26 docx 场景 hlCount=0 实测踩过）。此时高亮「落地页上真实
 *  可见的那一端」比不标注好。头部截断优先（落地页更常是头部所在页）。
 *  短 needle（摘句成功时通常 <60 归一化字）不受影响：length>L 守卫拦住。 */
function findMatchRangeLoose(pageNorm: string, needle: string): [number, number] | null {
  const full = findMatchRange(pageNorm, needle);
  if (full) return full;
  for (const L of [200, 150, 100, 60]) {
    if (needle.length > L) {
      const head = findMatchRange(pageNorm, needle.slice(0, L));
      if (head) return head;
      const tail = findMatchRange(pageNorm, needle.slice(-L));
      if (tail) return tail;
    }
  }
  return null;
}

export default function OriginalReader({onText,reading,url, kind, title, onAskPage, initialPage, highlight}: {onText?:()=>void;reading?:boolean;url:string; kind:string; title:string; onAskPage?:(file:File,prompt:string)=>Promise<void>; initialPage?: number | null; highlight?: string | null}) {
  const [rendered,setRendered] = useState(0);
  const [pdf,setPdf] = useState<PDFDocumentProxy>();
  const [image,setImage] = useState("");
  const [html,setHtml] = useState("");
  const [page,setPage] = useState(1);
  const [zoom,setZoom] = useState(100);
  const [error,setError] = useState("");
  const [attempt,retry] = useState(0);
  const [size,setSize] = useState(0);
  const [rects,setRects] = useState<HlRect[]>([]);
  useEffect(()=>{
    const box = area.current;
    if (!box || typeof ResizeObserver==="undefined") return;
    const observer = new ResizeObserver(()=>setSize(v=>v+1));
    observer.observe(box);
    return ()=>observer.disconnect();
  },[attempt]);
  const canvas = useRef<HTMLCanvasElement>(null);
  const area = useRef<HTMLDivElement>(null);
  // 跳页与高亮只在首次打开时生效一次：后续翻页是用户自主行为，
  // 不能被 props 变化拖回去（FilePreviewModal 用 key 重挂载来换目标页）
  const initialPageRef = useRef(initialPage ?? null);
  const didInitPage = useRef(false);
  // ★ 跨页追高亮：引用片段常横跨两页（500 字切片的常态），P4 反查到的是
  //   片段头部所在页，摘句可能在相邻页。只在"首次跳页后的那一页"试一次
  //   相邻页，找到就自动翻过去——用户后续手动翻页绝不触发。
  const adjacentTried = useRef(false);
  // 渲染完那页后重算荧光：需要 viewport（设备像素）与 CSS 宽度做坐标换算
  const lastRender = useRef<{viewport: {width:number; convertToViewportPoint:(x:number,y:number)=>number[]}; cssWidth: number} | null>(null);

  useEffect(() => {
    const ctrl = new AbortController();
    const signal = ctrl.signal;
    let dispose = () => {};
    async function open() {
      const res = await readOriginal(url,signal);
      const blob = await res.blob();
      if(signal.aborted)return;
      if (kind === "image") {
        const src = URL.createObjectURL(blob);
        dispose = () => URL.revokeObjectURL(src);
        setImage(src);
      } else if (kind === "docx") {
        const {renderAsync} = await import("docx-preview");
        const host = document.createElement("div");
        await renderAsync(blob,host,undefined,{useBase64URL:true,renderAltChunks:false});
        if(signal.aborted)return;
        host.querySelectorAll("a").forEach(a=>a.removeAttribute("href"));
        setHtml(host.innerHTML);
      } else {
        const lib = await import("pdfjs-dist");
        lib.GlobalWorkerOptions.workerSrc = new URL("pdfjs-dist/build/pdf.worker.min.mjs", import.meta.url).toString();
        const data = await blob.arrayBuffer();
        if(signal.aborted)return;
        const task = lib.getDocument({data});
        dispose = () => { void task.destroy(); };
        const doc = await task.promise;
        if (!signal.aborted) {
          setPdf(doc);
          // ima 式跳页：引用角标带来 initialPage，夹到实际页数范围内
          if (!didInitPage.current && initialPageRef.current) {
            didInitPage.current = true;
            const target = Math.min(Math.max(1, Math.floor(initialPageRef.current)), doc.numPages);
            setPage(target);
          }
        }
      }
    }
    open().catch(e => {
      if (!signal.aborted) setError(e.name === "Error" && /[\u4e00-\u9fff]/.test(e.message) ? e.message : "无法预览，请下载原件查看");
    });
    return () => {ctrl.abort(); dispose();};
  },[url,kind,attempt]);

  useEffect(() => {
    if (!pdf || !canvas.current || !area.current) return;
    const el = canvas.current;
    const box = area.current;
    box.scrollTo(0,0);
    setRects([]);
    let stopped = false;
    let cancel = () => {};
    pdf.getPage(page).then(p => {
      if (stopped) return;
      const base = p.getViewport({scale:1});
      const fit = base.width > base.height ? (box.clientHeight - 26) * base.width / base.height : 960;
      const width = Math.min(box.clientWidth - 24, fit) * zoom / 100;
      const scale = Math.min(width * Math.min(devicePixelRatio,2) / base.width,
        Math.sqrt(8000000 / base.width / base.height));
      const viewport = p.getViewport({scale});
      el.width = viewport.width;
      el.height = viewport.height;
      el.style.width = width + "px";
      const render = p.render({canvas:el,viewport});
      cancel = () => render.cancel();
      return render.promise.then(async ()=>{
        if (stopped) return;
        setRendered(page);
        // ★ ima 式荧光标注（2026-12-26）：把这页的文字层抽出来，定位引用原文，
        //   在命中的文字上叠半透明色块。任何失败都静默降级为「只跳页不标注」
        //   ——扫描版 PDF 没有文字层、shingle 定位不中，都走这条降级路。
        lastRender.current = {viewport, cssWidth: width};
        setRects([]);
        if (!highlight || !highlight.trim()) return;
        try {
          const tc = await p.getTextContent();
          let norm = "";
          const spans: {start:number; item:{str:string; transform:number[]; width:number; height:number}}[] = [];
          for (const it of tc.items) {
            if (!("str" in (it as {str?:string}))) continue;
            const t = it as {str:string; transform:number[]; width:number; height:number};
            const s = normZh(t.str);
            if (!s) continue;
            spans.push({start: norm.length, item: t});
            norm += s;
          }
          const range = findMatchRangeLoose(norm, normZh(highlight));
          if (!range) return;
          const factor = width / viewport.width;
          const out: HlRect[] = [];
          for (const sp of spans) {
            if (sp.start + normZh(sp.item.str).length <= range[0] || sp.start >= range[1]) continue;
            const tf = sp.item.transform;
            const [x1,y1] = viewport.convertToViewportPoint(tf[4], tf[5]);
            const [x2,y2] = viewport.convertToViewportPoint(tf[4] + (sp.item.width || 0), tf[5] + (sp.item.height || 0));
            out.push({
              l: Math.min(x1,x2) * factor,
              t: Math.min(y1,y2) * factor,
              w: Math.abs(x2-x1) * factor,
              h: Math.abs(y2-y1) * factor,
            });
          }
          if (!stopped && out.length) setRects(out);
        } catch { /* 文字层抽不到就只跳页 */ }
      });
    }).catch(()=>{if (!stopped) setError("无法显示这一页，请下载原件");});
    return () => {stopped = true; cancel();};
  },[pdf,page,zoom,size,highlight]);

  // ★ 跨页追高亮（独立 effect，2026-12-26）：引用片段常横跨两页（500 字切片
  //   的常态），P4 反查到的是片段头部所在页，摘句可能在相邻页。落在着陆页且
  //   没画出任何高亮时，去相邻页找一次，命中就自动翻过去。
  // 为什么不放进上面的渲染 effect：弹层刚开时 ResizeObserver 会连发几轮
  //   size 变化，渲染 effect 被打断重启，闭包里 `if (!stopped) setPage` 会被
  //   竞态拦掉，而一次性守卫已被消耗——邻页搜索就永远不跑了（本地实测踩过）。
  // 独立 effect 只认最终状态（rendered===page 且 rects 为空），天然免疫该竞态。
  useEffect(() => {
    if (!pdf || !highlight?.trim() || !initialPageRef.current) return;
    if (rendered !== page || rendered === 0 || rects.length > 0) return;
    if (adjacentTried.current || page !== Math.min(Math.max(1, Math.floor(initialPageRef.current)), pdf.numPages)) return;
    let alive = true;
    (async () => {
      const needle = normZh(highlight);
      for (const cand of [page + 1, page - 1]) {
        if (cand < 1 || cand > pdf.numPages) continue;
        try {
          const p2 = await pdf.getPage(cand);
          const tc2 = await p2.getTextContent();
          let norm2 = "";
          for (const it2 of tc2.items) {
            if (!("str" in (it2 as {str?:string}))) continue;
            norm2 += normZh((it2 as {str:string}).str);
          }
          if (findMatchRangeLoose(norm2, needle)) {
            if (alive) {
              adjacentTried.current = true;
              setPage(cand);
            }
            return;
          }
        } catch { /* 相邻页抽不到就算了 */ }
      }
    })();
    return () => {alive = false;};
  },[pdf, rendered, page, rects, highlight]);
  // ↑ rects.length>0 时本 effect 直接 return，不会因 setRects 再循环

  if (error && (kind==="pdf"||kind==="print")) return <PagedReader onText={onText} url={url} title={title} reading initialPage={initialPage} onAskPage={onAskPage}/>;
  if (error) return <div className="zr-message" role="alert">{error}
    <button className="pv-btn" onClick={()=>{setError("");retry(v=>v+1);}}>重试</button>{onText&&<button onClick={onText}>查看可用文字</button>}</div>;
  const ready = pdf || image || html;
  return <>
    <div className="zr-area" ref={area}>
      {!ready && <div className="zr-message" role="status">{kind==="print"?"正在按页准备文档版式，首次打开需要一点时间…":"正在打开原件…"}</div>}
      {pdf && <div className="zr-canvas-box">
        <canvas ref={canvas} aria-label={`第 ${page} 页`}/>
        {rects.map((r,i)=><span key={i} className="zr-hl" style={{left:r.l+"px",top:r.t+"px",width:r.w+"px",height:r.h+"px"}} aria-hidden="true"/>)}
      </div>}
      {/* Private blob URL, never send it to the image optimizer. */}
      {/* eslint-disable-next-line @next/next/no-img-element */}
      {image && <img src={image} alt="资料原图" style={{width:zoom+"%"}} onError={()=>setError("图片无法显示，请下载原件")}/>}
      {html && <iframe title="Word 图文预览" sandbox="" srcDoc={`<!doctype html><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:"><style>body{margin:0;zoom:${zoom/100}}.docx-wrapper{background:transparent!important;padding:8px!important}section.docx{max-width:100%;box-sizing:border-box}section.docx div:has(>img),section.docx img{max-width:100%!important;height:auto!important}@media(max-width:650px){section.docx{padding:18px!important;min-height:auto!important}}${reading?"section.docx{width:100%!important;height:auto!important;padding:5%!important;min-height:0!important}section.docx p{line-height:1.8!important;margin:0 0 .8em!important;white-space:normal!important;overflow-wrap:anywhere}section.docx span{font-size:max(17px,1em)!important}table{display:block;overflow:auto;max-width:100%}section.docx img{display:inline-block;object-fit:contain}":""}</style>${html}`}/>}
    </div>
    {pdf && onAskPage && <button className="zr-ask" disabled={rendered!==page} onClick={async ()=>{
      const el = canvas.current;
      if (!el) return;
      const blob = await new Promise<Blob|null>(resolve=>el.toBlob(resolve,"image/jpeg",0.92));
      if (blob) await onAskPage(new File([blob],`第${page}页.jpg`,{type:blob.type}),`请结合附图讲解《${title}》第 ${page} 页的重点。`);
    }}>基于第 {page} 页提问</button>}
    {ready && <div className="zr-tools">
      {pdf && <><button disabled={page===1} aria-label="上一页" onClick={()=>{setRendered(0);setPage(page-1);}}>‹</button>
        <span>{page} / {pdf.numPages}</span>
        <button disabled={page===pdf.numPages} aria-label="下一页" onClick={()=>{setRendered(0);setPage(page+1);}}>›</button></>}
      <button aria-label="缩小" disabled={zoom<=50} onClick={()=>setZoom(zoom-25)}>−</button>
      <button aria-label="重置缩放" onClick={()=>setZoom(100)}>{zoom}%</button>
      <button aria-label="放大" disabled={zoom>=300} onClick={()=>setZoom(zoom+25)}>+</button>
    </div>}
  </>;
}
