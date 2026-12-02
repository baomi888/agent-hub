"use client";

import type { ReactNode } from "react";
import { useState } from "react";
import type { ArticleNode, ForumArticle } from "@/lib/forumArticle";
import { safeArticleHref } from "@/lib/forumArticle";
import { forumImgUrl } from "@/lib/api";

export default function ArticleContent({ article }: { article: ForumArticle }) {
  const [large, setLarge] = useState<string | null>(null);
  function render(node: ArticleNode, key: string): ReactNode {
    const children = node.content?.map((child, i) => render(child, `${key}-${i}`));
    if (node.type === "text") {
      let value: ReactNode = node.text ?? "";
      for (const [i, mark] of (node.marks ?? []).entries()) {
        const id = `${key}-m${i}`;
        if (mark.type === "bold") value = <strong key={id}>{value}</strong>;
        if (mark.type === "italic") value = <em key={id}>{value}</em>;
        if (mark.type === "strike") value = <s key={id}>{value}</s>;
        if (mark.type === "underline") value = <u key={id}>{value}</u>;
        if (mark.type === "code") value = <code key={id}>{value}</code>;
        if (mark.type === "link") {
          const href = safeArticleHref(mark.attrs?.href);
          if (href) value = <a key={id} href={href} target="_blank" rel="noopener noreferrer nofollow">{value}</a>;
        }
      }
      return <span key={key}>{value}</span>;
    }
    switch (node.type) {
      case "doc": return <div key={key}>{children}</div>;
      case "paragraph": return <p key={key}>{children ?? <br />}</p>;
      case "heading": return node.attrs?.level === 1 ? <h1 key={key}>{children}</h1> : node.attrs?.level === 3 ? <h3 key={key}>{children}</h3> : <h2 key={key}>{children}</h2>;
      case "bulletList": return <ul key={key}>{children}</ul>;
      case "orderedList": return <ol key={key} start={Number(node.attrs?.start) || 1}>{children}</ol>;
      case "listItem": return <li key={key}>{children}</li>;
      case "blockquote": return <blockquote key={key}>{children}</blockquote>;
      case "codeBlock": return <pre key={key}><code>{children}</code></pre>;
      case "hardBreak": return <br key={key} />;
      case "horizontalRule": return <hr key={key} />;
      case "table": return <div key={key} className="fw-table-scroll"><table><tbody>{children}</tbody></table></div>;
      case "tableRow": return <tr key={key}>{children}</tr>;
      case "tableHeader": return <th key={key} colSpan={Number(node.attrs?.colspan) || 1} rowSpan={Number(node.attrs?.rowspan) || 1}>{children}</th>;
      case "tableCell": return <td key={key} colSpan={Number(node.attrs?.colspan) || 1} rowSpan={Number(node.attrs?.rowspan) || 1}>{children}</td>;
      case "image": {
        const hash = String(node.attrs?.hash ?? "");
        if (!/^[a-f0-9]{16}$/.test(hash)) return <p key={key} className="fw-notice">图片尚未上传完成</p>;
        const caption = String(node.attrs?.caption ?? "");
        return <figure key={key}><button type="button" className="fw-article-image" onClick={() => setLarge(hash)} aria-label="放大图片">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={forumImgUrl(hash)} alt={caption} width={Number(node.attrs?.width) || undefined} height={Number(node.attrs?.height) || undefined} loading="lazy" />
        </button>{caption && <figcaption>{caption}</figcaption>}</figure>;
      }
      default: return null;
    }
  }
  return <><div className="fw-prose">{render(article.doc, "article")}</div>{large && <div className="fw-lightbox" role="dialog" aria-modal="true" aria-label="查看大图" onClick={() => setLarge(null)} onKeyDown={e => { if (e.key === "Escape") setLarge(null); }}>
    <button type="button" autoFocus onClick={() => setLarge(null)} aria-label="关闭大图">×</button>
    {/* eslint-disable-next-line @next/next/no-img-element */}
    <img src={forumImgUrl(large)} alt="放大后的文章图片" />
  </div>}</>;
}
