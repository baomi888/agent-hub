"use client";

import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { shortName } from "../FilePreviewModal";

type Props = {
  id: string; source: string; page?: number | null; text: string;
  onClose: () => void; onFull?: () => void;
};

export default function SourcePreview(p: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [expanded, setExpanded] = useState(false);
  useEffect(() => {
    const el = dialog.current;
    if (el && !el.open) el.showModal();
  }, []);
  if (typeof document === "undefined") return null;
  return createPortal(<dialog id={p.id} ref={dialog} className={"zs-source-dialog" + (expanded ? " is-expanded" : "")}
    aria-label="课件引用原文" onClose={p.onClose}
    onClick={e => { if (e.target === e.currentTarget) {
      const r = e.currentTarget.getBoundingClientRect();
      if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) e.currentTarget.close();
    } }}>
    <div className="zs-sheet-handle" aria-hidden="true" />
    <header className="zs-document-head">
      <h2>课件原文</h2>
      <button aria-label={expanded ? "还原预览大小" : "展开预览"} aria-pressed={expanded} onClick={() => setExpanded(v => !v)}>
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d={expanded ? "M8 3v5H3m13-5v5h5M8 21v-5H3m13 5v-5h5" : "M3 8V3h5m8 0h5v5M3 16v5h5m8 0h5v-5"}/></svg>
      </button>
      <button aria-label="关闭原文" onClick={() => dialog.current?.close()}><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18"/></svg></button>
    </header>
    <div className="zs-document-info"><span className="zs-document-kind">{/\.pdf$/i.test(p.source) ? "PDF" : "文"}</span><div><strong>{shortName(p.source)}</strong><p>引用片段{p.page != null && p.page > 0 ? ` · 第 ${p.page} 页` : ""}</p></div></div>
    <div className="zs-document-scroll" tabIndex={0} aria-label="引用正文">
      <article className="zs-document-paper"><div className="zs-paper-title">{shortName(p.source)}</div><div className="zs-source-text">{p.text}</div></article>
    </div>
    <footer className="zs-document-foot">{p.onFull && <button onClick={() => {dialog.current?.close();p.onFull?.();}}>查看全文</button>}<button className="primary" onClick={() => dialog.current?.close()}>返回回答</button></footer>
  </dialog>, document.body);
}
