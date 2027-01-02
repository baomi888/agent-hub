"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/hooks/useAuth";
import type { ForumCat, PublicKbInfo } from "@/lib/types";
import { ARTICLE_MAX, articleText, emptyArticle, imageNodes, publishArticle, restoreArticle, unresolvedImages, type ForumArticle } from "@/lib/forumArticle";
import { browserDraftIdentity, createDraft, readDraft, removeDraft, saveDraft, type ForumDraft } from "@/lib/forumDraft";
import ArticleEditor from "./ArticleEditor";
import ArticleContent from "./ArticleContent";
import ForumSelect from "./ForumSelect";

function initialDraft(identity: string): { draft: ForumDraft; warning: string } {
  const params = new URLSearchParams(window.location.search);
  const requested = params.get("draft");
  const blank = createDraft(identity, "", emptyArticle());
  blank.id = "manual";
  blank.cat = params.get("cat") || "";
  try {
    const saved = readDraft(sessionStorage, identity, requested || "manual");
    if (saved) return { draft: { ...saved, article: restoreArticle(saved.article) }, warning: "" };
    if (requested) {
      // An expired or foreign import must not overwrite the separate manual draft.
      return { draft: createDraft(identity, "", emptyArticle()), warning: "这份分享草稿已失效或属于其他账号，请回到原对话重新分享。" };
    }
    return { draft: blank, warning: "" };
  } catch { return { draft: blank, warning: "浏览器无法保存草稿，刷新前请保留文章内容。" }; }
}

export default function ForumWriter() {
  const auth = useAuth();
  if (auth.loading) return <main className="fw-root"><p className="fw-loading">正在准备写作空间…</p></main>;
  let identity: string;
  try { identity = browserDraftIdentity(auth.me?.user.id ?? null); }
  catch { identity = auth.me ? `user:${auth.me.user.id}` : "anon:unavailable"; }
  return <Writer key={identity} identity={identity} name={auth.me?.user.nickname || auth.me?.user.username || "玉米同学"} />;
}

function Writer({ identity, name }: { identity: string; name: string }) {
  const router = useRouter();
  const [initial] = useState(() => initialDraft(identity));
  const [draft, setDraft] = useState(initial.draft);
  const latest = useRef(draft);
  const published = useRef(false);
  const sendingRef = useRef(false);
  const [warning, setWarning] = useState(initial.warning);
  const [tip, setTip] = useState("");
  const [saved, setSaved] = useState(false);
  const [preview, setPreview] = useState(false);
  const [sending, setSending] = useState(false);
  const [cats, setCats] = useState<ForumCat[]>([]);
  const [kbs, setKbs] = useState<PublicKbInfo[]>([]);
  const [catsError, setCatsError] = useState("");
  const count = Array.from(articleText(draft.article)).length;
  const pending = unresolvedImages(draft.article).length;
  const headerRef = useRef<HTMLElement>(null);

  // 工具栏的 sticky 偏移必须等于顶栏**实际**高度。
  // 原来写死 calc(70px + --app-safe-top)，手机档 99px，但实测顶栏是 72.44 / 102.59 —— 差 2.44 / 3.59px，
  // 滚动时工具栏向上钻到顶栏底下，`border-top` 那条 1px 线被吃掉，看着像少了一条分隔。
  // 顶栏高度还会随内容变（切「可拖动编辑」多一行 .fw-mode-hint、手机档 flex-wrap 换行），
  // 所以不能用分档常量，只能实测后写进变量，CSS 只负责引用。
  useEffect(() => {
    const el = headerRef.current;
    if (!el) return;
    const root = document.documentElement;
    const apply = () => root.style.setProperty("--fw-header-h", `${el.getBoundingClientRect().height}px`);
    apply();
    const observer = new ResizeObserver(apply);
    observer.observe(el);
    return () => {
      observer.disconnect();
      root.style.removeProperty("--fw-header-h");
    };
  }, []);

  const persist = (next: ForumDraft) => {
    try { saveDraft(sessionStorage, next); setSaved(true); }
    catch { setSaved(false); setWarning("草稿暂时无法保存，刷新前请保留文章内容。"); }
  };
  const change = (patch: Partial<ForumDraft>) => {
    const next = { ...latest.current, ...patch };
    latest.current = next;
    setDraft(next);
    persist(next);
    if (tip) setTip("");
  };
  const loadSettings = async () => {
    setCatsError("");
    try { setCats((await api.getForumCats()).cats.filter(cat => cat.postable)); }
    catch (error) { setCatsError(error instanceof Error ? error.message : "板块加载失败"); }
  };
  useEffect(() => {
    let active = true;
    void api.getForumCats().then(result => { if (active) setCats(result.cats.filter(cat => cat.postable)); }).catch(() => { if (active) setCatsError("板块加载失败，请重试"); });
    void api.listPublicKbs().then(result => { if (active) setKbs(result.kbs); }).catch(() => undefined);
    const keep = () => { if (!published.current) { try { saveDraft(sessionStorage, latest.current); } catch { /* editor remains in memory */ } } };
    window.addEventListener("pagehide", keep);
    return () => { active = false; window.removeEventListener("pagehide", keep); keep(); };
  }, []);

  const submit = async () => {
    if (sendingRef.current) return;
    const current = latest.current;
    if (!current.title.trim()) { setTip("请先填写文章标题"); document.getElementById("fw-title")?.focus(); return; }
    if (!cats.some(cat => cat.key === current.cat)) { setTip("请选择一个发布板块"); document.getElementById("fw-category")?.focus(); return; }
    if (Array.from(articleText(current.article)).length > ARTICLE_MAX) { setTip(`正文最多 ${ARTICLE_MAX} 字，请精简后发布`); return; }
    let article: ForumArticle;
    try { article = publishArticle(current.article); }
    catch (error) { setTip(error instanceof Error ? error.message : "请检查图片状态"); setPreview(false); document.querySelector<HTMLElement>(".fw-image-placeholder")?.scrollIntoView({ block: "center" }); return; }
    sendingRef.current = true; setSending(true); setTip("");
    try {
      const tags = (current.tags || "").split(/[，,\s]+/).map(tag => tag.trim()).filter(Boolean).slice(0, 5);
      const result = await api.createForumTopic({ title: current.title.trim(), body: articleText(article), article, cat: current.cat, tags, ...(current.kb ? { kb_id: current.kb } : {}) });
      if (!result.topic) throw new Error("未收到发布结果，请保留草稿后重试");
      published.current = true;
      try { removeDraft(sessionStorage, identity, current.id); } catch { /* published content is already saved on server */ }
      router.push(`/forum/${result.topic.id}`);
    } catch (error) { setTip(error instanceof Error ? error.message : "发布失败，请稍后重试"); }
    finally { sendingRef.current = false; setSending(false); }
  };

  return <main className="fw-root">
    <header className="fw-header" ref={headerRef}><div className="fw-header-inner">
      <Link href="/forum" className="fw-back">← <span>知穗论坛</span></Link>
      <div className="fw-mode" role="group" aria-label="选择编辑器">
        {/* ★ 2026-12-02：这两个名字原来叫「富文本 / Notion 块编辑」。
            线上反馈普通用户看不懂 —— 那是行业术语，用户不知道"块"是什么，
            更不知道两者差别。现在改成直说能干什么：
              「普通编辑」= 顶部一排按钮调格式，跟 Word 一样；
              「可拖动编辑」= 唯一的真差异：每段左边有小圆点，能按住上下搬。
            两者其余能力（加粗/标题/列表/图片/表格）其实完全一样，
            所以名字里只体现那一个差异，避免暗示"这个不能那个能"。 */}
        <button type="button" aria-pressed={draft.mode === "rich"} onClick={() => change({ mode: "rich" })}>普通编辑</button>
        <button type="button" aria-pressed={draft.mode === "blocks"} onClick={() => change({ mode: "blocks" })}>可拖动编辑</button>
      </div>
      {/* 选了「可拖动编辑」才出现的一句操作提示。
          名字只能表达"能拖"，但用户第一次进来未必知道拖哪儿 ——
          手柄是 hover 才显示的，手机上根本没有 hover。
          所以这里点名"每段左边"，说完就够，不要写成一段说明。 */}
      {draft.mode === "blocks" && (
        <p className="fw-mode-hint">每段左边的小圆点，按住可以上下移动</p>
      )}
      <div className="fw-header-actions"><span className="fw-save-state">{saved ? "草稿已保存" : ""}</span><button type="button" className="fw-preview" aria-pressed={preview} onClick={() => setPreview(!preview)}>{preview ? "继续编辑" : "预览"}</button><button type="button" className="fw-publish" disabled={sending} onClick={() => void submit()}>{sending ? "发布中…" : "发布文章"}</button></div>
    </div></header>
    <div className="fw-workspace">
      {draft.imported && <p className="fw-notice">对话草稿 · 发布后公开</p>}
      {draft.notices.map((notice, i) => <p className="fw-notice" key={i}>{notice}</p>)}
      {warning && <p className="fw-notice warn" role="status">{warning}</p>}
      {tip && <p className="fw-notice warn" role="alert">{tip}</p>}
      <section className="fw-paper" aria-label="文章写作">
        <div className="fw-title-wrap"><label className="sr-only" htmlFor="fw-title">文章标题</label><input id="fw-title" className="fw-title" placeholder="文章标题" maxLength={60} value={draft.title} disabled={sending} onChange={e => change({ title: e.target.value })} /><span>{Array.from(draft.title).length}/60</span></div>
        <div hidden={preview} inert={sending}><ArticleEditor initial={initial.draft.article} mode={draft.mode} disabled={sending} onChange={article => change({ article })} /></div>
        {preview && <div className="fw-preview-body"><ArticleContent article={draft.article} /></div>}
        <footer className="fw-paper-footer"><span className={count > ARTICLE_MAX ? "warn" : ""}>{count.toLocaleString()} / {ARTICLE_MAX.toLocaleString()} 字</span><span>{imageNodes(draft.article).length} / 9 张图片{pending ? ` · ${pending} 张待处理` : ""}</span></footer>
      </section>
      <section className="fw-settings" aria-label="发布设置"><div><h2>发布设置</h2></div><div className="fw-settings-fields">
        <label htmlFor="fw-category">发布板块 <span>必选</span><ForumSelect id="fw-category" value={draft.cat} disabled={sending} onChange={cat => change({ cat })} options={[{ value: "", label: "选择板块" }, ...cats.map(cat => ({ value: cat.key, label: cat.label }))]} ariaLabel="发布板块" align="left" variant="fill" /></label>
        <label htmlFor="fw-tags">标签 <span>选填</span><input id="fw-tags" value={draft.tags || ""} maxLength={120} disabled={sending} onChange={e => change({ tags: e.target.value })} /></label>
        {kbs.length > 0 && <label htmlFor="fw-kb">关联资料库 <span>选填</span><ForumSelect id="fw-kb" value={draft.kb} disabled={sending} onChange={kb => change({ kb })} options={[{ value: "", label: "不关联" }, ...kbs.map(kb => ({ value: kb.kb_id, label: kb.name }))]} ariaLabel="关联资料库" align="left" variant="fill" /></label>}
        {catsError && <p className="warn" role="status">{catsError} <button type="button" onClick={() => void loadSettings()}>重试</button></p>}
      </div></section>
      <p className="fw-signature">作者：{name}</p>
    </div>
  </main>;
}
