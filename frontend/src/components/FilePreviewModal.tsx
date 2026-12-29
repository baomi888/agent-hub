"use client";

// 库内文件正文预览弹层。
// 用 portal 挂到 body：≤1279px 时右栏是带 transform 的抽屉，
// transform 会成为 fixed 定位的包含块，弹层不 portal 就会被裁进 300px 的抽屉里。
import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { createPortal } from "react-dom";
import OriginalReader, { readOriginal } from "./OriginalReader";
import "./original-reader.css";
import { api } from "@/lib/api";
import PagedReader from "./PagedReader";
import { useAuth } from "@/lib/hooks/useAuth";
import type { FilePreview } from "@/lib/types";
import { copyText } from "@/lib/useCopy";

interface Props {
  portalHost?: HTMLElement;
  onAskPage?: (file:File, prompt:string)=>Promise<void>;
  fromChat?: boolean;
  initialData?: FilePreview;
  kbId: string;
  version?: string;
  /** 后端记录里的原始文件名（老库可能是完整临时路径，展示时只取文件名） */
  name: string;
  /** 该文件在库里的片段数，展示用 */
  chunks?: number | null;
  /** ima 式引用跳页：打开后直接落到这一页（页数超出范围时夹取） */
  initialPage?: number | null;
  /** 荧光标注原文：引用条目的原文片段（或其摘句），画布上会高亮命中文字 */
  highlightText?: string | null;
  onClose: () => void;
}

/** 老库入库时把临时绝对路径写进了 source，展示只取最后一段 */
export function shortName(name: string): string {
  const s = (name || "").replace(/\\/g, "/");
  const seg = s.split("/").filter(Boolean).pop();
  return seg || name;
}

type PreviewState =
  | { key: string; status: "loading" }
  | { key: string; status: "ok"; data: FilePreview }
  | { key: string; status: "err"; error: string };

// 只在客户端 portal：SSR 阶段 document 不存在，用 getServerSnapshot 给出 false 避免水合不一致
const subscribe = () => () => {};
const mountedSnapshot = () => true;
const serverSnapshot = () => false;

export default function FilePreviewModal(props: Props) {
  const id = useAuth().me?.user.id;
  return id ? <Reader key={JSON.stringify([id,props.kbId,props.name,props.version])} {...props}/> : null;
}

function Reader({ portalHost, onAskPage, kbId, name, version, chunks, onClose, fromChat = false, initialData, initialPage, highlightText }: Props) {
  const authedId = useAuth().me?.user.id;
  const [expanded, setExpanded] = useState(false);
  const reqKey = `${authedId ?? ""}::${kbId}::${name}::${version ?? ""}`;
  // 请求结果跟「请求哪个文件」绑在一起存：换文件时在 render 阶段直接重置，
  // 不用在 effect 里同步 setState（会触发 react-hooks/set-state-in-effect）
  const [state, setState] = useState<PreviewState>(initialData ? { key: reqKey, status: "ok", data: initialData } : { key: reqKey, status: "loading" });
  if (state.key !== reqKey) setState(initialData ? { key: reqKey, status: "ok", data: initialData } : { key: reqKey, status: "loading" });

  const ext = name.split(".").pop()?.toLowerCase() ?? "";
  const native = ["doc","ppt","pptx"].includes(ext) ? "print" :
    ["png","jpg","jpeg","webp","gif","bmp"].includes(ext) ? "image" :
    ["pdf","docx"].includes(ext) ? ext : "text";
  const base = `/api/kb/${encodeURIComponent(kbId)}/original?name=${encodeURIComponent(name)}` +
    (version ? `&version=${encodeURIComponent(version)}` : "") + "&view=";
  const [available,setAvailable] = useState<boolean>();
  // ima 式引用带页码进来时，docx 直接落到「按页提问」tab——Word 连续视图
  // 没有分页概念，落页/荧光标注只在转换 PDF 的分页视图里有意义
  const [mode,setMode] = useState(initialPage && native==="docx" ? "print" : native);
  const rich=available && ["pdf","docx","print"].includes(native);
  const textMode = mode==="plain" || (mode === "text" && !rich) || available === false;
  const reading=mode==="text";
  const view=reading?native:mode;
  const src=base+(view==="docx"?"download":view==="print"?"print":"inline");
  useEffect(()=>{
    if (!authedId) return;
    const ctrl = new AbortController();
    readOriginal(base+"info",ctrl.signal).then(()=>setAvailable(true))
      .catch(()=>{if(!ctrl.signal.aborted) setAvailable(false);});
    return ()=>ctrl.abort();
  },[base,authedId]);

  const [copied, setCopied] = useState(false);
  // 复制失败单独存，不覆盖正文：正文还在就照常显示
  const [copyError, setCopyError] = useState<string | null>(null);
  const mounted = useSyncExternalStore(subscribe, mountedSnapshot, serverSnapshot);
  const cardRef = useRef<HTMLDivElement>(null);
  // 用惰性初始值在首次 render 阶段抓触发元素：autoFocus 会在 commit 阶段抢走焦点，
  // 等到 effect 里再读 activeElement，拿到的已经是弹层自己的关闭按钮了
  const [opener] = useState<Element | null>(() =>
    typeof document === "undefined" ? null : document.activeElement
  );

  // 关闭时把焦点还回去，否则键盘用户会掉回页面开头
  useEffect(
    () => () => {
      if (opener instanceof HTMLElement) opener.focus?.();
    },
    [opener]
  );

  useEffect(() => {
    if (!authedId || initialData || !textMode) return;
    let alive = true;
    api.getFileContent(kbId, name, version).then(
      (data) => alive && setState({ key: reqKey, status: "ok", data }),
      (e) =>
        alive &&
        setState({
          key: reqKey,
          status: "err",
          error: e instanceof Error ? e.message : "读取失败",
        })
    );
    return () => {
      alive = false;
    };
  }, [kbId, name, version, reqKey, authedId, initialData, textMode]);

  // Esc 关闭 + Tab 锁在弹层内
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        onClose();
        return;
      }
      if (e.key !== "Tab" || !cardRef.current) return;
      const nodes = cardRef.current.querySelectorAll<HTMLElement>(
        'button, [href], input, textarea, [tabindex]:not([tabindex="-1"])'
      );
      if (nodes.length === 0) return;
      const first = nodes[0];
      const last = nodes[nodes.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    };
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [onClose]);

  const doCopy = useCallback(async () => {
    if (state.status !== "ok") return;
    // 走 useCopy 里那份共用实现：公网 http 下 navigator.clipboard 不存在，
    // 内部会自动降级到 execCommand（安全上下文下才用现代 API）
    const ok = await copyText(state.data.content.replace(/〔(?:图|公式|kbimg:[^〕]+)〕/g,""));
    if (!ok) {
      setCopyError("复制失败：当前环境不允许写入剪贴板，请手动选中文本复制");
      return;
    }
    setCopyError(null);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1600);
  }, [state]);

  if (!mounted) return null;

  const title = shortName(name);
  const isPdf = /\.pdf$/i.test(title);
  const data = state.status === "ok" ? state.data : null;
  const error = state.status === "err" ? state.error : null;

  return createPortal(
    <div
      className="pv-mask zs-document-mask"
      role="presentation"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        ref={cardRef}
        className={"pv-card zs-document-modal zr-reader" + (expanded ? " is-expanded" : "")}
        role="dialog"
        aria-modal="true"
        aria-label={`预览文件：${title}`}
      >
        <div className="zs-sheet-handle" aria-hidden="true"/>
        <header className="pv-head zs-document-head">
          <div className="min-w-0">
            <h2 className="pv-title" title={name}>{title}</h2>
            <p className="zr-meta">{fromChat ? "课件原文" : "我的资料库"}{chunks != null && ` · ${chunks} 个片段`}</p>
          </div>
          <button className="pv-close" aria-label={expanded ? "还原预览大小" : "展开预览"} aria-pressed={expanded} onClick={() => setExpanded(v => !v)}>
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d={expanded ? "M8 3v5H3m13-5v5h5M8 21v-5H3m13 5v-5h5" : "M3 8V3h5m8 0h5v5M3 16v5h5m8 0h5v-5"}/></svg>
          </button>
          <button
            autoFocus
            onClick={onClose}
            title="关闭预览（Esc）"
            aria-label="关闭预览"
            className="pv-close"
          >
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <path d="M6 6l12 12M18 6L6 18" />
            </svg>
          </button>
        </header>

        <div className="zr-tabs">
          {native !== "text" && available !== false && <>
            <button aria-pressed={mode===native} onClick={()=>setMode(native)}>原文预览</button>
            {native==="docx" && <button aria-pressed={mode==="print"} onClick={()=>setMode("print")}>按页提问</button>}
          </>}
          <button aria-pressed={reading||textMode} onClick={()=>setMode("text")}>阅读模式</button>
          {available && <a href={base+"download"} download={title}>下载原件</a>}
        </div>
        {!textMode ? (available ? (["pdf","print"].includes(view)&&(!highlightText||reading)?
          <PagedReader onText={()=>setMode("plain")} key={src+mode} url={src} title={title} reading={reading} onAskPage={onAskPage} initialPage={reading?null:initialPage}/>:
          <OriginalReader onText={()=>setMode("plain")} key={src+String(initialPage)+highlightText} title={title} onAskPage={onAskPage} kind={view} reading={reading} url={src} initialPage={initialPage} highlight={highlightText}/>) :
          <div className="zr-message">正在检查原件…</div>) : <>
        {error ? (
          <div className="pv-body">
            <p className="pv-error">{error}</p>
          </div>
        ) : !data ? (
          <div className="pv-body" aria-busy="true">
            <p role="status">正在读取文件正文…</p>
            <span className="skel-line" />
            <span className="skel-line" />
            <span className="skel-line short" />
          </div>
        ) : (
          <div className="pv-body">
            {copyError && <p className="pv-error">{copyError}</p>}
            {data.content.trim() ? (
              <>
                {data.origin === "chunks" && (
                  <p className="pv-note">
                    这个文件入库较早，原始文件没有留档，以下是它在库里的片段按顺序拼回的内容
                    {isPdf ? "（PDF 文字层）" : ""}。
                  </p>
                )}
                {data.origin === "archive" && isPdf && (
                  <p className="pv-note">PDF 预览显示的是文字层内容，不含版式与图片。</p>
                )}
                {data.origin === "archive" && !isPdf && <p className="pv-note">这里展示提取的正文，不包含原文件的版式与图片。</p>}
                <article className="zs-document-paper"><div className="zs-paper-title">{title}</div><div className="pv-text">{data.content.replace(/〔(?:图|公式|kbimg:[^〕]+)〕/g,"").split(/\n+/).map((line,i)=>line.trim()?<p key={i}>{line}</p>:null)}</div></article>
                {data.truncated && (
                  <p className="pv-note">
                    内容较长，预览只截取前 {data.content.length.toLocaleString()} 字。
                  </p>
                )}
              </>
            ) : (
              <p className="pv-empty">没能读到这个文件的正文（可能是扫描版 PDF 或空文件）。</p>
            )}
          </div>
        )}

        <footer className="pv-foot zs-document-foot">
          <button
            onClick={doCopy}
            disabled={!data || !data.content}
            className="pv-btn"
            title="复制预览到的正文"
          >
            {copied ? "已复制" : "复制正文"}
          </button>
          <button onClick={onClose} className="pv-btn primary">
            {fromChat ? "返回回答" : "关闭预览"}
          </button>
        </footer></>}
      </div>
    </div>,
    portalHost ?? document.body
  );
}
