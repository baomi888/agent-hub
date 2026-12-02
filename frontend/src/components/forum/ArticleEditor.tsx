"use client";

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { EditorContent, useEditor, type Editor } from "@tiptap/react";
import { FloatingMenu } from "@tiptap/react/menus";
import StarterKit from "@tiptap/starter-kit";
import Placeholder from "@tiptap/extension-placeholder";
import { TableKit } from "@tiptap/extension-table";
import DragHandle from "@tiptap/extension-drag-handle-react";
import { NodeSelection, type SelectionBookmark } from "@tiptap/pm/state";
import { api } from "@/lib/api";
import { compressImage } from "@/lib/compressImage";
import { ARTICLE_IMAGES_MAX, imageNodes, safeArticleHref, type EditorMode, type ForumArticle } from "@/lib/forumArticle";
import { ArticleImage } from "./ArticleImage";

interface Props { initial: ForumArticle; mode: EditorMode; onChange: (article: ForumArticle) => void; disabled?: boolean }
type Menu = { from: number; to: number; query: string; active: number };
const INSERTS = [
  { name: "正文", key: "text" }, { name: "小标题", key: "heading" },
  { name: "无序列表", key: "bullet" }, { name: "有序列表", key: "ordered" },
  { name: "引用", key: "quote" }, { name: "代码块", key: "code" },
  { name: "图片", key: "image" }, { name: "表格", key: "table" },
  { name: "分隔线", key: "rule" },
];
const floatingOptions = { placement: "bottom-start" as const, offset: 8 };

export default function ArticleEditor({ initial, mode, onChange, disabled = false }: Props) {
  const fileRef = useRef<HTMLInputElement>(null);
  const retryRef = useRef<string | null>(null);
  const bookmark = useRef<SelectionBookmark | null>(null);
  const queue = useRef(Promise.resolve());
  const uploadResults = useRef(new Map<string, Record<string, unknown>>());
  const reconcileRef = useRef<() => void>(() => undefined);
  const onChangeRef = useRef(onChange);
  const modeRef = useRef(mode);
  useLayoutEffect(() => { onChangeRef.current = onChange; modeRef.current = mode; }, [onChange, mode]);
  const [tip, setTip] = useState("");
  const [menu, setMenu] = useState<Menu | null>(null);
  const menuRef = useRef<Menu | null>(null);
  const floatingShouldShow = useCallback(() => !!menuRef.current, []);
  const chooseRef = useRef<(key: string) => void>(() => undefined);
  const pickRef = useRef<(files: File[], pos?: number) => void>(() => undefined);
  const showMenu = (next: Menu | null) => { menuRef.current = next; setMenu(next); };
  const filtered = (query: string) => INSERTS.filter(item => `${item.name}${item.key}`.toLowerCase().includes(query.toLowerCase()));

  const editor = useEditor({
    immediatelyRender: false,
    shouldRerenderOnTransaction: true,
    editable: !disabled,
    extensions: [
      StarterKit.configure({ heading: { levels: [1, 2, 3] }, link: { openOnClick: false, isAllowedUri: url => !!safeArticleHref(url) } }),
      Placeholder.configure({ placeholder: "开始写正文…" }),
      TableKit.configure({ table: { resizable: false } }),
      // eslint-disable-next-line react-hooks/refs -- Tiptap stores this callback; it runs only on a retry click.
      ArticleImage.configure({ onRetry: id => { retryRef.current = id; if (fileRef.current) { fileRef.current.multiple = false; fileRef.current.click(); } } }),
    ],
    content: initial.doc,
    editorProps: {
      attributes: { class: "fw-prose fw-editable", role: "textbox", "aria-label": "文章正文", "aria-multiline": "true", spellcheck: "false" },
      handlePaste(_view, event) {
        const files = Array.from(event.clipboardData?.files ?? []).filter(file => file.type.startsWith("image/"));
        if (!files.length) return false;
        event.preventDefault(); pickRef.current(files); return true;
      },
      handleDrop(view, event, _slice, moved) {
        if (moved) return false;
        const files = Array.from(event.dataTransfer?.files ?? []).filter(file => file.type.startsWith("image/"));
        if (!files.length) return false;
        event.preventDefault(); pickRef.current(files, view.posAtCoords({ left: event.clientX, top: event.clientY })?.pos); return true;
      },
      handleKeyDown(_view, event) {
        const current = menuRef.current;
        if (!current) return false;
        const entries = filtered(current.query);
        if (event.key === "Escape") { showMenu(null); return true; }
        if (["ArrowUp", "ArrowDown"].includes(event.key) && entries.length) {
          event.preventDefault(); showMenu({ ...current, active: (current.active + (event.key === "ArrowDown" ? 1 : entries.length - 1)) % entries.length }); return true;
        }
        if (event.key === "Enter" && entries.length) { event.preventDefault(); chooseRef.current(entries[current.active % entries.length].key); return true; }
        return false;
      },
    },
    onTransaction({ transaction }) { if (bookmark.current) bookmark.current = bookmark.current.map(transaction.mapping); },
    onUpdate({ editor: current }) {
      onChangeRef.current({ version: 1, doc: current.getJSON() });
      // History can restore an upload placeholder after its request completed.
      queueMicrotask(() => reconcileRef.current());
    },
    onSelectionUpdate({ editor: current }) { detectSlash(current); },
    onCreate({ editor: current }) { current.on("update", () => detectSlash(current)); },
  });

  function detectSlash(current: Editor) {
    if (modeRef.current !== "blocks") { if (menuRef.current) showMenu(null); return; }
    const { $from, empty } = current.state.selection;
    const before = $from.parent.textBetween(0, $from.parentOffset, "");
    if (empty && $from.parent.type.name === "paragraph" && /^\/[^\s/]*$/.test(before)) showMenu({ from: $from.start(), to: $from.pos, query: before.slice(1), active: 0 });
    else if (menuRef.current?.to !== menuRef.current?.from) showMenu(null);
  }

  const updateImage = (id: string, attrs: Record<string, unknown>) => {
    if (!editor || editor.isDestroyed) return;
    let position: number | null = null;
    editor.state.doc.descendants((node, pos) => { if (node.type.name === "image" && node.attrs.id === id) position = pos; });
    if (position === null) return;
    const node = editor.state.doc.nodeAt(position);
    editor.view.dispatch(editor.state.tr.setNodeMarkup(position, undefined, { ...node?.attrs, ...attrs }).setMeta("addToHistory", false));
  };

  const upload = (id: string, file: File) => {
    queue.current = queue.current.then(async () => {
      if (!editor || editor.isDestroyed) return;
      try {
        const compressed = await compressImage(file);
        const result = await api.uploadForumImage(compressed.file);
        const attrs = { hash: result.hash, width: result.w, height: result.h, status: "ready", error: "" };
        uploadResults.current.set(id, attrs);
        updateImage(id, attrs);
      } catch (error) {
        const attrs = { status: "failed", error: error instanceof Error ? error.message : "上传失败，请重新选择图片" };
        uploadResults.current.set(id, attrs);
        updateImage(id, attrs);
      }
    });
  };

  const pick = (files: File[], dropPos?: number) => {
    if (!editor || disabled) return;
    setTip("");
    const retry = retryRef.current;
    retryRef.current = null;
    if (retry) {
      if (files[0]) { uploadResults.current.delete(retry); updateImage(retry, { status: "uploading", error: "" }); upload(retry, files[0]); }
      return;
    }
    const room = ARTICLE_IMAGES_MAX - imageNodes({ version: 1, doc: editor.getJSON() }).length;
    if (files.length > room) setTip(`一篇文章最多 ${ARTICLE_IMAGES_MAX} 张图片，本次可插入 ${Math.max(0, room)} 张。`);
    const selected = files.slice(0, Math.max(0, room));
    if (!selected.length) return;
    const ids = selected.map(() => crypto.randomUUID());
    const position = dropPos ?? (bookmark.current ? bookmark.current.resolve(editor.state.doc).from : editor.state.selection.from);
    bookmark.current = null;
    editor.chain().focus().insertContentAt(position, [...ids.map(id => ({ type: "image", attrs: { id, status: "uploading", hash: "", caption: "" } })), { type: "paragraph" }]).run();
    selected.forEach((file, i) => upload(ids[i], file));
  };

  const openFiles = () => {
    if (!editor) return;
    bookmark.current = editor.state.selection.getBookmark();
    retryRef.current = null;
    if (fileRef.current) { fileRef.current.multiple = true; fileRef.current.click(); }
  };

  const choose = (key: string) => {
    if (!editor) return;
    const current = menuRef.current;
    showMenu(null);
    const chain = editor.chain().focus();
    if (current && current.to > current.from) chain.deleteRange({ from: current.from, to: current.to });
    chain.run();
    const next = editor.chain().focus();
    if (key === "text") next.setParagraph().run();
    if (key === "heading") next.setHeading({ level: 2 }).run();
    if (key === "bullet") next.toggleBulletList().run();
    if (key === "ordered") next.toggleOrderedList().run();
    if (key === "quote") next.toggleBlockquote().run();
    if (key === "code") next.toggleCodeBlock().run();
    if (key === "rule") next.setHorizontalRule().run();
    if (key === "table") next.insertTable({ rows: 3, cols: 3, withHeaderRow: true }).run();
    if (key === "image") openFiles();
  };
  useEffect(() => {
    pickRef.current = pick; chooseRef.current = choose;
    reconcileRef.current = () => {
      if (!editor || editor.isDestroyed) return;
      const updates: { id: string; attrs: Record<string, unknown> }[] = [];
      editor.state.doc.descendants(node => {
        if (node.type.name !== "image" || node.attrs.status !== "uploading") return;
        const cached = uploadResults.current.get(node.attrs.id);
        if (cached) updates.push({ id: node.attrs.id, attrs: cached });
      });
      for (const update of updates) updateImage(update.id, update.attrs);
    };
  });
  useEffect(() => { editor?.setEditable(!disabled, false); }, [editor, disabled]);
  useEffect(() => {
    if (!editor || mode !== "blocks") return;
    const timer = window.setTimeout(() => {
      if (!editor.isDestroyed) editor.view.dispatch(editor.state.tr.setMeta("forum-block-menu", menu ? "show" : "hide"));
    }, 0);
    return () => window.clearTimeout(timer);
  }, [editor, menu, mode]);
  useEffect(() => {
    const input = fileRef.current;
    const cancel = () => { retryRef.current = null; bookmark.current = null; };
    input?.addEventListener("cancel", cancel);
    return () => input?.removeEventListener("cancel", cancel);
  }, [editor]);

  const moveBlock = (direction: -1 | 1 | 0) => {
    if (!editor) return;
    const { state } = editor;
    const index = state.selection.$from.index(0);
    const nodes = Array.from({ length: state.doc.childCount }, (_, i) => state.doc.child(i));
    const node = nodes[index];
    if (!node) return;
    const from = nodes.slice(0, index).reduce((sum, n) => sum + n.nodeSize, 0);
    if (direction === 0) { editor.chain().focus().deleteRange({ from, to: from + node.nodeSize }).run(); return; }
    const other = index + direction;
    if (other < 0 || other >= nodes.length) return;
    const start = direction < 0 ? from - nodes[other].nodeSize : from;
    const replacement = direction < 0 ? [node, nodes[other]] : [nodes[other], node];
    const tr = state.tr.replaceWith(start, start + node.nodeSize + nodes[other].nodeSize, replacement);
    const movedTo = direction < 0 ? start : start + nodes[other].nodeSize;
    tr.setSelection(NodeSelection.create(tr.doc, movedTo));
    editor.view.dispatch(tr); editor.view.focus();
  };

  const link = () => {
    if (!editor) return;
    const value = window.prompt("输入链接地址（https://…）", editor.getAttributes("link").href || "https://");
    if (value === null) return;
    if (!value.trim()) { editor.chain().focus().unsetLink().run(); return; }
    const href = safeArticleHref(value.trim());
    if (!href) { setTip("请输入 http、https 或 mailto 链接。"); return; }
    editor.chain().focus().extendMarkRange("link").setLink({ href }).run();
  };

  if (!editor) return <div className="fw-editor-loading">正在准备编辑器…</div>;
  const tool = (label: string, action: () => void, active = false, title = label) => <button type="button" key={label} title={title} aria-label={title} aria-pressed={active} onMouseDown={e => e.preventDefault()} onClick={action}>{label}</button>;
  return <div className={`fw-editor fw-editor-${mode}`}>
    <div className="fw-toolbar" role="toolbar" aria-label="文章排版">
      {tool("↶", () => { editor.chain().focus().undo().run(); }, false, "撤销")}
      {tool("↷", () => { editor.chain().focus().redo().run(); }, false, "重做")}
      <i />
      {tool("正文", () => { editor.chain().focus().setParagraph().run(); }, editor.isActive("paragraph"))}
      {tool("H2", () => { editor.chain().focus().toggleHeading({ level: 2 }).run(); }, editor.isActive("heading", { level: 2 }), "小标题")}
      {tool("B", () => { editor.chain().focus().toggleBold().run(); }, editor.isActive("bold"), "加粗")}
      {tool("I", () => { editor.chain().focus().toggleItalic().run(); }, editor.isActive("italic"), "斜体")}
      {tool("U", () => { editor.chain().focus().toggleUnderline().run(); }, editor.isActive("underline"), "下划线")}
      <i />
      {tool("• 列表", () => { editor.chain().focus().toggleBulletList().run(); }, editor.isActive("bulletList"), "无序列表")}
      {tool("1. 列表", () => { editor.chain().focus().toggleOrderedList().run(); }, editor.isActive("orderedList"), "有序列表")}
      {tool("引用", () => { editor.chain().focus().toggleBlockquote().run(); }, editor.isActive("blockquote"))}
      {tool("代码", () => { editor.chain().focus().toggleCodeBlock().run(); }, editor.isActive("codeBlock"), "代码块")}
      {tool("链接", link, editor.isActive("link"))}
      {tool("表格", () => { editor.chain().focus().insertTable({ rows: 3, cols: 3, withHeaderRow: true }).run(); })}
      <button type="button" aria-label="插入图片" onMouseDown={event => event.preventDefault()} onClick={openFiles}>＋ 图片</button>
    </div>
    {mode === "blocks" && <div className="fw-block-bar" aria-label="块操作">
      <span>块编辑</span><button type="button" onMouseDown={e => e.preventDefault()} onClick={() => { const pos = editor.state.selection.from; showMenu({ from: pos, to: pos, query: "", active: 0 }); }}>＋ 插入块</button>
      <button type="button" onMouseDown={e => e.preventDefault()} onClick={() => moveBlock(-1)}>上移</button>
      <button type="button" onMouseDown={e => e.preventDefault()} onClick={() => moveBlock(1)}>下移</button>
      <button type="button" onMouseDown={e => e.preventDefault()} onClick={() => moveBlock(0)}>删除块</button>
    </div>}
    {mode === "blocks" && <DragHandle editor={editor} className="fw-drag-handle"><span title="拖动此块" aria-label="拖动此块">⋮⋮</span></DragHandle>}
    {tip && <p className="fw-notice" role="status">{tip}</p>}
    <EditorContent editor={editor} />
    {mode === "blocks" && <FloatingMenu editor={editor} pluginKey="forum-block-menu" shouldShow={floatingShouldShow} options={floatingOptions} className="fw-block-menu" role="menu" aria-label="插入内容块">
      <div>插入内容 <button type="button" aria-label="关闭插入菜单" onClick={() => showMenu(null)}>×</button></div>
      {menu && filtered(menu.query).map((item, i) => <button type="button" role="menuitem" className={i === menu.active ? "active" : ""} key={item.key} onMouseDown={e => e.preventDefault()} onClick={() => chooseRef.current(item.key)}><strong>{item.name}</strong></button>)}
      {menu && !filtered(menu.query).length && <p>没有匹配的内容块</p>}
    </FloatingMenu>}
    <input ref={fileRef} type="file" hidden accept="image/*" multiple onChange={event => { pickRef.current(Array.from(event.target.files ?? [])); event.target.value = ""; }} />
  </div>;
}
