"use client";

import { Node, mergeAttributes } from "@tiptap/core";
import { NodeViewWrapper, ReactNodeViewRenderer, type NodeViewProps } from "@tiptap/react";
import { forumImgUrl } from "@/lib/api";

function ImageView({ node, updateAttributes, deleteNode, extension, selected }: NodeViewProps) {
  const { hash, caption, status, error, id } = node.attrs;
  return <NodeViewWrapper className={`fw-image-node${selected ? " selected" : ""}`} data-image-id={id}>
    <figure contentEditable={false}>
      {hash ? <>
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={forumImgUrl(hash)} alt={caption || "文章配图"} width={node.attrs.width || undefined} height={node.attrs.height || undefined} data-drag-handle />
      </> : <div className="fw-image-placeholder" role="status"><span>{status === "failed" ? "图片上传失败" : "正在处理图片…"}</span>{error && <small>{error}</small>}</div>}
      <div className="fw-image-actions">
        {status === "failed" && <button type="button" onClick={() => extension.options.onRetry(String(id))}>重新选择图片</button>}
        <button type="button" onClick={deleteNode} aria-label="删除图片">删除图片</button>
      </div>
      <input aria-label="图片说明" className="fw-image-caption" placeholder="图片说明" value={caption || ""} maxLength={500} onChange={e => updateAttributes({ caption: e.target.value })} />
    </figure>
  </NodeViewWrapper>;
}

export const ArticleImage = Node.create<{ onRetry: (id: string) => void }>({
  name: "image", group: "block", atom: true, draggable: true,
  addOptions() { return { onRetry: () => undefined }; },
  addAttributes() {
    return Object.fromEntries(Object.entries({ id: "", hash: "", width: null, height: null, caption: "", status: "ready", error: "" }).map(([name, value]) => [name, { default: value }]));
  },
  parseHTML() { return [{ tag: "figure[data-forum-image]", getAttrs: element => ({ hash: (element as HTMLElement).dataset.forumImage }) }]; },
  renderHTML({ HTMLAttributes }) { return ["figure", mergeAttributes({ "data-forum-image": HTMLAttributes.hash }), ["img", { src: HTMLAttributes.hash ? forumImgUrl(HTMLAttributes.hash) : "", alt: HTMLAttributes.caption || "" }]]; },
  addNodeView() { return ReactNodeViewRenderer(ImageView); },
});
