"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";

export default function InputToolsMenu({children,label="更多输入工具"}:{children:ReactNode;label?:string}) {
  const ref = useRef<HTMLDivElement>(null);
  const [open,setOpen] = useState(false);
  useEffect(() => {
    if (!open) return;
    const dismiss = (e:Event) => { if (!ref.current?.contains(e.target as Node)) setOpen(false); };
    const escape = (e:KeyboardEvent) => {
      if(e.key !== "Escape") return;
      e.stopPropagation();setOpen(false);ref.current?.querySelector("button")?.focus();
    };
    document.addEventListener("pointerdown",dismiss);
    document.addEventListener("focusin",dismiss);
    document.addEventListener("keydown",escape,true);
    return () => {document.removeEventListener("pointerdown",dismiss);document.removeEventListener("focusin",dismiss);document.removeEventListener("keydown",escape,true);};
  },[open]);
  return <div className="zs-more" ref={ref}>
    <button type="button" aria-label={label} title={label} aria-expanded={open} onClick={() => setOpen(v=>!v)}>
      <svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><circle cx="5" cy="12" r="1.6"/><circle cx="12" cy="12" r="1.6"/><circle cx="19" cy="12" r="1.6"/></svg>
    </button>
    {open && <div className="zs-pop" role="group" aria-label={label} onClick={()=>setOpen(false)}>{children}</div>}
  </div>;
}
