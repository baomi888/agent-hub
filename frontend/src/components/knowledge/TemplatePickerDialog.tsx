"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import CornIcon from "@/components/CornIcon";
import KbCover from "./KbCover";
import { KB_COURSE_TEMPLATES, KB_TEMPLATE_CATEGORIES, type KbTemplateCategory } from "@/lib/kbCover";

type Props = {
  open: boolean;
  busy: boolean;
  existingNames: string[];
  onClose: () => void;
  /** 建库成功返回 true（弹层随之收起） */
  onCreate: (name: string) => Promise<boolean>;
};

/**
 * 「新建资料库」弹层：68 个大学课程模板可直接选，也能自定义库名。
 * 无论走模板还是自定义命名，封面都由 KbCover(按名字生成) 统一产出。
 */
export default function TemplatePickerDialog({ open, busy, existingNames, onClose, onCreate }: Props) {
  const [category, setCategory] = useState<KbTemplateCategory>("全部");
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState("数据结构");
  const [custom, setCustom] = useState("");
  const [hint, setHint] = useState("");
  const searchRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!open) return;
    setCategory("全部");
    setQuery("");
    setHint("");
    const t = window.setTimeout(() => searchRef.current?.focus(), 30);
    return () => window.clearTimeout(t);
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  const matches = useMemo(() => {
    const q = query.trim().toLocaleLowerCase();
    return KB_COURSE_TEMPLATES.filter(
      (t) => (category === "全部" || t.category === category) && (!q || t.name.toLocaleLowerCase().includes(q)),
    );
  }, [category, query]);

  const called = (name: string) => existingNames.includes(name);
  const customName = custom.trim();

  if (!open || typeof document === "undefined") return null;

  const submit = async (raw: string) => {
    const name = raw.trim();
    if (!name) return;
    if (called(name)) {
      setHint(`已经有「${name}」这个资料库了，换个名字或直接选它`);
      return;
    }
    setHint("");
    const ok = await onCreate(name);
    if (ok) onClose();
  };

  return createPortal(
    <div className="zs-tpl-mask" role="presentation" onClick={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <section className="zs-tpl-sheet" role="dialog" aria-modal="true" aria-label="从课程模板新建资料库">
        <span className="zs-tpl-grip" aria-hidden="true" />
        <header className="zs-tpl-head">
          <div>
            <span className="zs-tpl-eyebrow">课程模板 · 按课名生成课本封面</span>
            <h2>从课程模板新建资料库</h2>
            <p>选一门课直接建库；自定义命名也行，封面都会按库名生成不同的课本样式。</p>
          </div>
          <button type="button" className="zs-tpl-close" onClick={onClose} aria-label="关闭新建资料库">
            ×
          </button>
        </header>

        <div className="zs-tpl-tools">
          <label className="zs-tpl-search">
            <CornIcon name="search" />
            <input
              ref={searchRef}
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="搜索课程名，如：数据结构、六级"
              aria-label="搜索课程模板"
            />
          </label>
          <span className="zs-tpl-count">共 {KB_COURSE_TEMPLATES.length} 个课程模板</span>
        </div>

        <div className="zs-tpl-cats" role="tablist" aria-label="课程分类">
          {KB_TEMPLATE_CATEGORIES.map((cat) => (
            <button
              key={cat}
              type="button"
              role="tab"
              aria-selected={category === cat}
              className={category === cat ? "is-on" : ""}
              onClick={() => setCategory(cat)}
            >
              {cat}
            </button>
          ))}
        </div>

        <div className="zs-tpl-grid" role="listbox" aria-label="课程模板">
          {matches.map((t) => (
            <button
              key={t.name}
              type="button"
              role="option"
              aria-selected={selected === t.name}
              className={`zs-tpl-card${selected === t.name ? " is-on" : ""}`}
              onClick={() => { setSelected(t.name); setHint(""); }}
            >
              <KbCover name={t.name} className="zs-tpl-cover" />
              <b title={t.name}>{t.name}</b>
              <small>{t.category}</small>
            </button>
          ))}
          {!matches.length && <p className="zs-tpl-empty">没有找到“{query}”，换个关键词，或直接在下面自定义库名。</p>}
        </div>

        <footer className="zs-tpl-foot">
          <div className="zs-tpl-custom">
            <input
              type="text"
              value={custom}
              maxLength={40}
              onChange={(e) => { setCustom(e.target.value); setHint(""); }}
              onKeyDown={(e) => { if (e.key === "Enter") void submit(custom); }}
              placeholder="自定义库名（如：高数复习笔记）"
              aria-label="自定义资料库名称"
            />
            <button type="button" className="btn btn-ghost btn-sm" disabled={!customName || busy} onClick={() => void submit(custom)}>
              按这个名字建库
            </button>
          </div>
          {hint && <p className="zs-tpl-hint" role="status">{hint}</p>}
          <div className="zs-tpl-actions">
            <span title={selected}>已选：<b>{selected}</b></span>
            <button type="button" className="btn btn-primary zs-tpl-create" disabled={busy || called(selected)} onClick={() => void submit(selected)}>
              {busy ? "正在建库…" : selected.length > 10 ? "用所选模板建库" : `用「${selected}」模板建库`}
            </button>
          </div>
        </footer>
      </section>
    </div>,
    document.body,
  );
}
