"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import CornIcon from "@/components/CornIcon";
import type { KbInfo } from "@/lib/types";

type Props = {
  open: boolean;
  libraries: KbInfo[];
  initialLibraryId: string | null;
  accept: string;
  busy: boolean;
  onClose: () => void;
  onUpload: (files: File[], libraryId: string) => void;
  onImportUrl: (libraryId: string) => void;
  onImportConversation: (libraryId: string) => void;
  organize: (libraryId: string) => ReactNode;
};

function fileSize(bytes: number) {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export default function UploadFilesDialog({ open, libraries, initialLibraryId, accept, busy, onClose, onUpload, onImportUrl, onImportConversation, organize }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const picker = useRef<HTMLInputElement>(null);
  const [chosenId, setChosenId] = useState<string | null>(null);
  const libraryId = chosenId ?? initialLibraryId ?? "";
  const [files, setFiles] = useState<File[]>([]);
  const [dragging, setDragging] = useState(false);
  const previousFocus = useRef<HTMLElement | null>(null);

  useEffect(() => {
    const el = dialog.current;
    if (!el) return;
    if (open && !el.open) {
      previousFocus.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
      el.showModal();
      el.querySelector<HTMLElement>("button,select,input")?.focus();
    } else if (!open && el.open) {
      el.close();
    }
  }, [open]);

  const addFiles = (incoming: FileList | File[] | null) => {
    if (!incoming) return;
    const next = Array.from(incoming);
    if (!next.length) return;
    setFiles((current) => {
      const names = new Set(current.map((file) => `${file.name}:${file.size}:${file.lastModified}`));
      return [...current, ...next.filter((file) => !names.has(`${file.name}:${file.size}:${file.lastModified}`))];
    });
    if (picker.current) picker.current.value = "";
  };

  if (typeof document === "undefined") return null;
  return createPortal(
    <dialog
      ref={dialog}
      className="zs-upload-dialog"
      aria-labelledby="zs-upload-title"
      onCancel={(event) => { event.preventDefault(); if (!busy) onClose(); }}
      onClose={() => {
        if (open) onClose();
        setChosenId(null);
        setDragging(false);
        setFiles([]);
        previousFocus.current?.focus();
      }}
    >
      <header className="zs-upload-head">
        <h2 id="zs-upload-title">上传文件</h2>
        <button type="button" className="zs-upload-close" aria-label="关闭上传窗口" disabled={busy} onClick={onClose}>×</button>
      </header>
      <label className="zs-upload-target">
        <span>目标资料库</span>
        <select aria-label="选择目标资料库" value={libraryId} onChange={(event) => setChosenId(event.target.value)} disabled={busy}>
          {libraries.map((library) => <option key={library.kb_id} value={library.kb_id}>{library.name}</option>)}
        </select>
      </label>
      <input
        ref={picker}
        type="file"
        multiple
        accept={accept}
        className="zs-upload-native-input"
        aria-label="选择上传文件"
        onChange={(event) => addFiles(event.target.files)}
      />
      <button type="button" disabled={busy} onClick={() => picker.current?.click()}
        className={`zs-upload-drop${dragging ? " is-dragging" : ""}`}
        onDragOver={(event) => { event.preventDefault(); setDragging(true); }}
        onDragLeave={(event) => { if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setDragging(false); }}
        onDrop={(event) => { event.preventDefault(); setDragging(false); addFiles(event.dataTransfer.files); }}
      >
        <span className="zs-upload-symbol"><CornIcon name="upload" /></span>
        <span className="zs-upload-choose">点击上传或拖动文件至此</span>
      </button>
      {files.length > 0 && (
        <section className="zs-upload-filelist" aria-label="待上传文件">
          <div className="zs-upload-filelist-head"><strong>待上传</strong><span>{files.length} 个文件</span></div>
          <ul>
            {files.map((file, index) => (
              <li key={`${file.name}:${file.size}:${file.lastModified}`}>
                <span className="zs-upload-filemark"><CornIcon name="notes" /></span>
                <span className="zs-upload-filename" title={file.name}>{file.name}<small>{fileSize(file.size)}</small></span>
                <button type="button" aria-label={`移除 ${file.name}`} disabled={busy} onClick={() => setFiles((current) => current.filter((_, i) => i !== index))}>×</button>
              </li>
            ))}
          </ul>
        </section>
      )}
      {organize(libraryId)}
      <nav className="zs-upload-imports" aria-label="其他导入方式">
        <button type="button" disabled={busy || !libraryId} onClick={() => onImportUrl(libraryId)}><CornIcon name="link" />导入网页</button>
        <button type="button" disabled={busy || !libraryId} onClick={() => onImportConversation(libraryId)}><CornIcon name="plus" />从对话添加</button>
      </nav>
      <footer className="zs-upload-footer">
        <button type="button" className="btn btn-ghost" disabled={busy} onClick={onClose}>取消</button>
        <button type="button" className="btn btn-primary" disabled={busy || files.length === 0 || !libraryId} onClick={() => onUpload(files, libraryId)}>
          {busy ? "正在上传…" : files.length ? `上传 ${files.length} 个文件` : "开始上传"}
        </button>
      </footer>
    </dialog>,
    document.body,
  );
}
