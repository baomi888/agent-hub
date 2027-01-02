"use client";

import { useEffect, useState } from "react";
import { useConsoleUser } from "@/components/console/ConsoleLayout";
import { MathText, PracticeFigures, StemBody } from "@/components/chat/PracticeCard";
import { request } from "@/lib/api";
import type { PracticeQuestion } from "@/lib/types";
import css from "./mistakes.module.css";

type Row = Pick<PracticeQuestion, "kind" | "prompt"> & {
  id: number;
  title: string;
  created_at: number;
};
type Page = { items: Row[]; next: number | null };
type Detail = Row & Pick<PracticeQuestion, "options" | "diagram" | "images"> & {
  answer: string;
  references: string[];
  feedback: string;
};
const labels = { single_choice: "单选题", short_answer: "简答题", fill_blank: "填空题" };

function Answer({ detail, value }: { detail: Detail; value: string }) {
  const option = detail.options.find(o => o.id === value.trim());
  return <div><MathText text={option ? option.id + ". " + option.text : value || "暂无参考答案"} /></div>;
}

function Review({ id }: { id: number }) {
  const [data, setData] = useState<Detail>();
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let active = true;
    request<Detail>("/api/practice/mistakes/" + id, { cache: "no-store" })
      .then(d => { if (active) setData(d); })
      .catch(() => { if (active) setFailed(true); });
    return () => { active = false; };
  }, [id]);
  if (failed) return <p role="alert">题目可能已更新或删除，请刷新列表后重试。</p>;
  if (!data) return <p role="status">正在读取作答…</p>;
  return <div className={css.review}>
    <PracticeFigures question={data} />
    {data.options.map(o => <div key={o.id}>{o.id}. <MathText text={o.text} /></div>)}
    <div className={css.compare}>
      <section><h3>我的答案</h3><Answer detail={data} value={data.answer} /></section>
      <section><h3>参考答案</h3>{data.references.map((v, i) =>
        <Answer key={i} detail={data} value={v} />)}</section>
    </div>
    <h3>解析与反馈</h3>
    <StemBody raw={data.feedback || "暂无解析"} />
  </div>;
}

function Book() {
  const [rows, setRows] = useState<Row[]>([]);
  const [next, setNext] = useState<number | null>(null);
  const [open, setOpen] = useState<number>();
  const [query, setQuery] = useState<{ before?: number }>({});
  const [status, setStatus] = useState<"busy" | "error" | "ready">("busy");

  function load(before?: number) {
    if (!before) {
      setOpen(undefined);
      setRows([]);
    }
    setStatus("busy");
    setQuery({ before });
  }
  useEffect(() => {
    const refresh = () => load();
    window.addEventListener("focus", refresh);
    window.addEventListener("pageshow", refresh);
    return () => {
      window.removeEventListener("focus", refresh);
      window.removeEventListener("pageshow", refresh);
    };
  }, []);
  useEffect(() => {
    let active = true;
    const suffix = query.before ? "?before=" + query.before : "";
    request<Page>("/api/practice/mistakes" + suffix, { cache: "no-store" })
      .then(page => {
        if (!active) return;
        setRows(prev => query.before ? [...prev, ...page.items] : page.items);
        setNext(page.next);
        setStatus("ready");
      }).catch(() => { if (active) setStatus("error"); });
    return () => { active = false; };
  }, [query]);

  return <div className={css.book}>
    <header className="pg-head">
      <div><h2>我的错题</h2><p>按作答时间倒序排列，展开题目对照答案。</p></div>
      <button className={css.action} onClick={() => load()}>刷新列表</button>
    </header>
    {rows.map(row => <article key={row.id}>
      <button className={css.row} aria-expanded={open === row.id}
        onClick={() => setOpen(open === row.id ? undefined : row.id)}>
        <span className={css.meta}>
          <b>{labels[row.kind]}</b><span>{row.title}</span>
          <time>{new Date(row.created_at * 1000).toLocaleString("zh-CN", {hour12: false})}</time>
          <strong>{open === row.id ? "收起" : "查看答案"}</strong>
        </span>
        <span className={css.stem}><StemBody raw={row.prompt} /></span>
      </button>
      {open === row.id && <Review id={row.id} />}
    </article>)}
    {status === "busy" && <p role="status">正在读取错题…</p>}
    {status === "error" && <p role="alert">错题加载失败。
      <button className={css.action} onClick={() => load(query.before)}>重试</button></p>}
    {status === "ready" && !rows.length && <article className={css.empty}>
      <h3>暂时还没有错题</h3><p>完成练习后，确认答错的题目会自动收录到这里。</p>
    </article>}
    {status === "ready" && next && <button className={css.action} onClick={() => load(next)}>加载更多</button>}
  </div>;
}

export default function Mistakes() {
  const me = useConsoleUser();
  return me ? <Book key={me.user.id} /> : null;
}
