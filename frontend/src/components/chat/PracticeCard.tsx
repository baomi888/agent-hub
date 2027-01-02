"use client";

/**
 * AI 练习卡（v6 设计稿落地）—— 2026-12-02
 *
 * 设计稿：`.oil-ui/practice-ui-2026-12-02/v6.html`
 *
 * 三处与旧版不同的语法，都是设计稿里定下来的：
 *
 * ① **三种题型 = 三种「落笔位」**：填空是句子里那条金线、单选是选项列、
 *    简答是横格书写区。旧版三种题型共用一套「文本框 + 一排灰按钮」，
 *    手机上挤成一团。
 *
 * ② **两态**：未答只有题和落笔位，答完才出判定。旧版把空横线、判定、
 *    提示语同时摆出来，读的人得自己拼状态。
 *
 * ③ **金色只表达一件事**：正确 / 主操作。「你选的」用文字标签区分，
 *    不和「正确答案」共用同一层金色。
 *
 * 数据契约完全沿用旧版（`PracticePart` / `PracticeQuestion` /
 * `PracticeAttempt`，以及 `api.submitPractice / exportPractice /
 * getPracticeAttempt`），后端零改动。
 */

import { useCallback, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import {
  checkPracticeAnswer,
  mergePracticeParts,
  practiceSubmission,
  type PracticeSubmission,
} from "@/lib/practice";
import type {
  KbInfo,
  PracticeAttempt,
  PracticePart,
  PracticeQuestion,
} from "@/lib/types";
import { splitStem } from "@/lib/stemCode";
import { MathTex, splitMath } from "@/lib/math";
import { sanitizeDiagram } from "@/lib/svgSafe";

/**
 * 题干正文：文字照排，代码用等宽块。
 *
 * 拆成独立组件是为了让 `useMemo` 稳定 —— 题干字符串变了才重新切分，
 * 作答时每次 setState 不会重复解析。
 */
/**
 * 数学式渲染：$...$、$$...$$、\(...\) 交给 KaTeX（和聊天正文同一套
 * 切分与防误伤守卫，lib/math.tsx）。没有公式候选时原样返回，
 * 外观与 DOM 结构都和改前一致 —— 纯文字题干零变化。
 */
export function MathText({ text }: { text: string }) {
  const segs = useMemo(() => splitMath(text), [text]);
  if (segs.every((s) => s.type === "text")) return <>{text}</>;
  return (
    <>
      {segs.map((s, i) =>
        s.type === "text" ? (
          <span key={i}>{s.value}</span>
        ) : (
          <MathTex key={i} tex={s.value} display={s.type === "block"} />
        ),
      )}
    </>
  );
}

/**
 * kbimg 引用 → 图片 URL。src 固定为 kbimg:{kb_id}:{filename}（后端
 * kb/kb_media.py 的标记），经防编造闸门后才到这里。不合法返回 null。
 */
function kbMediaUrl(src: string): string | null {
  const m = /^kbimg:([A-Za-z0-9_-]{1,64}):([^\\/:*?"<>|\x00-\x1f]{1,120})$/.exec(src || "");
  return m && !/^\.{1,2}$/.test(m[2]) ? `/api/kb/media/${m[1]}/${encodeURIComponent(m[2])}` : null;
}

function PracticeImage({ url }: { url: string }) {
  const [attempt, retry] = useState(0);
  const [failed, setFailed] = useState(false);
  if (failed) return <button type="button" onClick={() => { retry(n => n + 1); setFailed(false); }}>配图加载失败，点此重试</button>;
  return <img src={attempt ? url + "?retry=" + attempt : url} alt="题目配图" onError={() => setFailed(true)} />;
}

export function PracticeFigures({ question }: { question: Pick<PracticeQuestion, "images" | "diagram"> }) {
  return (
    <>
      {/* 题目配图（带图第二档）：资料库原图，闸门过滤后才出现在这里 */}
      {(question.images?.length ?? 0) > 0 && (
        <div className="pqs-images">
          {question.images!.map((img) => {
            const url = kbMediaUrl(img.src);
            return url ? (
              <PracticeImage key={img.src} url={url} />
            ) : null;
          })}
        </div>
      )}

      {/* 模型画的 SVG 题图（带图第三档）：后端已消毒，这里再兜一遍防线。
          消毒失败（null）就不渲染 —— 图没了题还在。 */}
      {(() => {
        const safe = sanitizeDiagram(question.diagram || "");
        return safe ? (
          <div
            className="pqs-diagram"
            dangerouslySetInnerHTML={{ __html: safe }}
          />
        ) : null;
      })()}

    </>
  );
}

export function StemBody({ raw }: { raw: string }) {
  const segs = useMemo(() => splitStem(raw), [raw]);
  return (
    <>
      {segs.map((s, i) =>
        s.type === "code" ? (
          <pre className="pqs-code" key={i}>
            <code>{s.body}</code>
          </pre>
        ) : (
          <span key={i}>
            <MathText text={s.body} />
          </span>
        ),
      )}
    </>
  );
}

export interface PracticeCardProps {
  part: PracticePart;
  sessionId: string;
  kbs: KbInfo[];
  disabled?: boolean;
  onAttempt: (artifactId: string, attempt: PracticeAttempt) => void;
  onReview: (artifactId: string, attemptId: string) => Promise<void>;
  /** 「再来一组」：按上一组题材再出一组同类练习。
   *  ★ 2026-12-04：这个 props 从设计起就有（PracticeCard → Summary → 按钮），
   *  但**三跳里两跳是空的**：PracticeCardProps 没声明、ChatArea 没传、
   *  Summary 没往下传。所以按钮一直是死的。现在三处一次补齐。 */
  onAgain?: () => void;
}

const KIND_LABEL: Record<PracticeQuestion["kind"], string> = {
  fill_blank: "填空题",
  single_choice: "单选题",
  short_answer: "简答题",
};

const VERDICT_LABEL: Record<string, string> = {
  correct: "回答正确",
  partial: "部分正确",
  incorrect: "需要修正",
  uncertain: "暂无法确定",
};

/** 服务端既有记录 + 本地回执合流，按时间排序 */
function mergedAttempts(question: PracticeQuestion, receipts: PracticeAttempt[]): PracticeAttempt[] {
  const shell = {
    part_id: "",
    artifact_id: "",
    revision: 1,
    title: "",
    introduction: "",
  } as unknown as PracticePart;
  return mergePracticeParts(
    [{ ...shell, questions: [{ ...question, attempts: question.attempts }] }],
    [{ ...shell, questions: [{ ...question, attempts: receipts }] }]
  )[0].questions[0].attempts;
}

/** 把题干里的 ___ 切成前后两段，中间放落笔位 */
function splitPrompt(prompt: string): { before: string; after: string } | null {
  const i = prompt.indexOf("___");
  if (i < 0) return null;
  return { before: prompt.slice(0, i), after: prompt.slice(i + 3) };
}

function Question({
  part,
  question,
  index,
  total,
  sessionId,
  kbs,
  disabled,
  onAttempt,
  onReview,
}: PracticeCardProps & { question: PracticeQuestion; index: number; total: number }) {
  const [answer, setAnswer] = useState(() => question.attempts.at(-1)?.answer ?? "");
  const [receipts, setReceipts] = useState<PracticeAttempt[]>([]);
  const [kbId, setKbId] = useState("");
  const [busy, setBusy] = useState<"save" | "export" | "refresh" | null>(null);
  const [error, setError] = useState("");
  const [sheetOpen, setSheetOpen] = useState(false);
  /** 作答片的全屏开关：默认小窗，点了右上角才铺满 */
  const [expanded, setExpanded] = useState(false);
  const submission = useRef<PracticeSubmission | undefined>(undefined);
  const busyRef = useRef(false);

  const all = useMemo(() => mergedAttempts(question, receipts), [question, receipts]);
  const latest = all.at(-1);
  const saved = latest?.answer === answer;
  /** 未作答：界面上没有任何按钮，只有题和落笔位 */
  const answered = Boolean(latest && saved);

  const localJudge = answer.trim() ? checkPracticeAnswer(question, answer) : null;
  const currentKb = kbs.some((kb) => kb.kb_id === kbId) ? kbId : "";
  const pending = latest?.review_status === "running";

  const accept = useCallback(
    (attempt: PracticeAttempt) => {
      setReceipts((old) => {
        const shell = {
          part_id: "",
          artifact_id: "",
          revision: 1,
          title: "",
          introduction: "",
        } as unknown as PracticePart;
        return mergePracticeParts(
          [{ ...shell, questions: [{ ...question, attempts: old }] }],
          [{ ...shell, questions: [{ ...question, attempts: [attempt] }] }]
        )[0].questions[0].attempts;
      });
      onAttempt(part.artifact_id, attempt);
    },
    [onAttempt, part, question]
  );

  const act = useCallback(
    // ★ 2026-12-03 修（用户真机反馈「第一次点选项必报错，
    //   answer: String should have at least 1 character，点第二次才正常」）：
    //   根因是 act("save") 里用的是闭包捕获的 answer，而调用方刚 setAnswer()
    //   还没提交 —— React state 更新是异步的，于是第一次发出去的 answer 是空串。
    //   现在把答案作为**显式参数**传进来，不再依赖 state 时序。
    //   不传时（比如重试、刷新）才回落到当前 state。
    async (kind: "save" | "export" | "refresh", answerOverride?: string) => {
      if (busyRef.current) return;
      const effectiveAnswer = answerOverride ?? answer;
      // 服务端要求 answer 至少 1 个字符 —— 空答案直接不发请求，
      // 免得用户看到一串 schema 报错却不知道是自己还没选。
      if (kind === "save" && !effectiveAnswer.trim()) {
        setError("请先选择或写下答案");
        return;
      }
      busyRef.current = true;
      setBusy(kind);
      setError("");
      try {
        if (kind === "save") {
          /* 网络失败后要能原样重发：同一份 payload 保留，改内容才换新 id */
          const previous =
            submission.current ??
            (latest
              ? {
                  attempt_id: latest.attempt_id,
                  question_id: latest.question_id,
                  revision: latest.revision,
                  answer: latest.answer,
                }
              : undefined);
          submission.current = practiceSubmission(
            previous,
            question.question_id,
            part.revision,
            effectiveAnswer,
            () => crypto.randomUUID()
          );
          accept(await api.submitPractice(sessionId, part.artifact_id, submission.current));
          // ★★ 2026-12-04 修正：**每题保存后不评阅**（用户明确要求「全部做完再统一批改」）。
          //
          //    上一版在这里直接调 onReview，结果每选一个选项就往会话里发一条
          //    「正在批改这道题…」，而且必然报错——
          //    后端 core/practice_store.py claim_review 里有硬校验：
          //        if not attempt["exported_kb_id"]:
          //            raise PracticeConflict("save this answer to a knowledge base before review")
          //    评阅前必须已经 export 进资料库。我之前看到 stream_practice 不收
          //    kb_id 就断定"不需要资料库"，是误判 —— 它校验的是数据库里的
          //    exported_kb_id 字段，不是入参。
          //
          //    现在这里只存答案，评阅统一由「交卷」按钮触发（见 Summary）。
        } else if (latest && kind === "refresh") {
          accept(await api.getPracticeAttempt(sessionId, part.artifact_id, latest.attempt_id));
        } else if (latest && currentKb && saved && !pending && !disabled) {
          /* 模型评阅必须先把答案存进资料库 —— 这是后端的先后顺序 */
          await api.exportPractice(sessionId, part.artifact_id, latest.attempt_id, currentKb);
          try {
            await onReview(part.artifact_id, latest.attempt_id);
          } finally {
            /* SSE 掉了也可能已经落库，GET 兜底取回执（GET 不触发模型） */
            accept(await api.getPracticeAttempt(sessionId, part.artifact_id, latest.attempt_id));
          }
        }
      } catch (cause) {
        setError(cause instanceof Error ? cause.message : "操作失败，请重试；你的答案已保留");
      } finally {
        busyRef.current = false;
        setBusy(null);
      }
    },
    [accept, answer, currentKb, disabled, latest, onReview, part, pending, question, saved, sessionId]
  );

  const openSheet = () => {
    if (disabled || busy) return;
    setSheetOpen(true);
  };
  const closeSheet = () => {
    setSheetOpen(false);
    setExpanded(false);
  };

  const parts = question.kind === "fill_blank" ? splitPrompt(question.prompt) : null;

  return (
    <article className="pqs" data-practice-question={question.question_id}>
      <p className="pqs-kind">
        {KIND_LABEL[question.kind]}
        {total > 1 ? ` · 第 ${index + 1} 题` : ""}
      </p>

      {/* ---------- 题干 + 落笔位 ---------- */}
      {question.kind === "fill_blank" && parts ? (
        <p className="pqs-stem">
          <MathText text={parts.before} />
          <button
            type="button"
            className="pqs-blank"
            data-filled={answered ? "1" : "0"}
            onClick={openSheet}
            disabled={disabled}
            aria-label="填空"
          >
            {answered ? latest?.answer : ""}
          </button>
          <MathText text={parts.after} />
        </p>
      ) : (
        // ★ 2026-12-03：题干里的代码要单独用等宽块显示。
        //   用户实测的一道 tkinter 题，题干里的代码被拍成一行
        //   （`import tkinter as tk root = tk.Tk() btn = ...`），完全没法读。
        //   这里切成「文字段 / 代码段」，代码段重新断行 + 等宽字体。
        //   纯文字题干走同一条路径但只有一段，外观与改前一致。
        <div className="pqs-stem">
          <StemBody raw={question.prompt} />
        </div>
      )}

      <PracticeFigures question={question} />

      {question.kind === "single_choice" && (
        <div className="pqs-options" role="radiogroup" aria-label="选项">
          {question.options.map((opt) => {
            const pickedHere = latest?.answer === opt.id;
            const isRight = answered && localJudge === true && pickedHere;
            const isWrong = answered && localJudge === false && pickedHere;
            return (
              <button
                key={opt.id}
                type="button"
                className="pqs-opt"
                data-right={isRight ? "1" : "0"}
                data-wrong={isWrong ? "1" : "0"}
                disabled={disabled || !!busy || answered}
                onClick={() => {
                  setAnswer(opt.id);
                  void (async () => {
                    /* 单选不弹片：选了就存 */
                    const previous = submission.current;
                    submission.current = practiceSubmission(
                      previous,
                      question.question_id,
                      part.revision,
                      opt.id,
                      () => crypto.randomUUID()
                    );
                    await act("save", opt.id);
                  })();
                }}
              >
                <span className="pqs-opt-id">{opt.id}</span>
                <span className="pqs-opt-text">
                  <MathText text={opt.text} />
                </span>
                {isRight && <span className="pqs-opt-tag">你选对了</span>}
                {isWrong && <span className="pqs-opt-tag">你选的</span>}
              </button>
            );
          })}
        </div>
      )}

      {question.kind === "short_answer" && (
        <button
          type="button"
          className="pqs-lines"
          data-filled={answered ? "1" : "0"}
          onClick={openSheet}
          disabled={disabled || !!busy || answered}
        >
          {answered ? latest?.answer : ""}
        </button>
      )}

      {/* ---------- 判定：只在答完之后 ---------- */}
      {answered && latest && (
        <div
          className="pqs-verdict"
          data-ok={localJudge === true ? "1" : localJudge === false ? "0" : "2"}
        >
          {question.kind === "short_answer" ? (
            latest.review_status === "running" ? (
              <div className="pqs-reviewing">
                <span>AI 正在看你的答案</span>
                <span className="pqs-track" />
              </div>
            ) : latest.review_status === "done" && latest.review ? (
              <div className="pqs-reading">
                <div className="pqs-reading-bar" />
                <div className="pqs-reading-body">
                  <p className="pqs-reading-verdict">{VERDICT_LABEL[latest.review.verdict]}</p>
                  {/* ★ 2026-12-04 用户实测：「交给 AI 评审后回答排版是乱的」。
                      原因：这里原来是一个 <p>，把整段评阅塞进去。
                      而评阅内容现在是分条讲的（① 为什么 / ② 错在哪 / ③ 依据 / ④ 下一步），
                      里面带 \n 换行 —— 但 <p> 在 HTML 里**会把换行折叠成空格**，
                      所以四段讲解全挤成一大坨，看着像排版坏了。
                      改成按行拆开渲染：空行分段、编号行单独成条。 */}
                  <ReviewBody text={latest.review.feedback} />
                  {latest.review.reference_answer ? (
                    <div className="pqs-reading-ref">
                      <b>参考表达</b>
                      <ReviewBody text={latest.review.reference_answer} />
                    </div>
                  ) : null}
                </div>
              </div>
            ) : latest.review_status === "failed" ? (
              <div className="pqs-reading pqs-reading--failed">
                <div className="pqs-reading-bar" />
                <div className="pqs-reading-body">
                  <p className="pqs-reading-verdict">这次没看成功</p>
                  <p className="pqs-reading-fb">你的答案还在，可以直接再试一次。</p>
                </div>
              </div>
            ) : (
              // ★ 2026-12-04：交卷即自动评阅后，这句「已保存，选一个资料库交给 AI 评阅」
              //   已经过时 —— 不再需要选库、也不再需要手动点。
              //   这里只是评阅还没回来的过渡态，改说"正在批改"，别让用户再去找按钮。
              <p className="pqs-hint">已保存，正在批改…</p>
            )
          ) : localJudge === true ? (
            <div className="pqs-mark pqs-mark--ok">
              <span>✓</span>
              <p>
                <b><MathText text={latest.answer} /></b> 是对的。
                {latest.example_answer ? <> 示例：<MathText text={latest.example_answer} /></> : null}
              </p>
            </div>
          ) : localJudge === false ? (
            <div className="pqs-mark pqs-mark--no">
              <span>×</span>
              <p>
                再看看。你写的是 <b><MathText text={latest.answer} /></b>。
                {latest.example_answer ? <> 示例：<MathText text={latest.example_answer} /></> : null}
              </p>
            </div>
          ) : null}
        </div>
      )}

      {/* ---------- 答完后的动作：一律弱档，主按钮只留给落笔 ---------- */}
      {answered && (
        <div className="pqs-actions">
          {all.length > 1 && (
            <details className="pqs-history">
              <summary>之前 {all.length - 1} 次</summary>
              {all.slice(0, -1).map((a, n) => (
                <p key={a.attempt_id}>
                  {n + 1}. <MathText text={a.answer} />
                </p>
              ))}
            </details>
          )}
          {/* ★ 2026-12-04 用户要求：「题目做完了最后加上去就有完整的解析，
              不要再让用户特意选知识库然后让 AI 评审」。
              原来这里有「选一个资料库」下拉 + 「交给 AI 看」按钮，
              现在答案一交就自动评阅（见 act("save") 分支），这两件都删了。
              只保留简答题评阅失败时的「再试一次」——那是兜底，不是常规流程。 */}
          {question.kind === "short_answer" && latest?.review_status === "failed" && (
            <button type="button" className="pqs-btn" disabled={!!busy || !!disabled} onClick={() => void act("save")}>
              再试一次
            </button>
          )}
        </div>
      )}

      {error && (
        <p role="alert" className="pqs-error">
          {error}
        </p>
      )}

      {/* ---------- 作答片：居中浮卡，默认小窗，可全屏 ---------- */}
      {sheetOpen && (
        <>
          <div className="pqs-sheet-scrim" onClick={closeSheet} aria-hidden="true" />
          <div
            className="pqs-sheet"
            data-full={question.kind === "short_answer" ? "1" : "0"}
            data-fullscreen={expanded ? "1" : "0"}
            role="dialog"
            aria-modal="true"
            aria-label="作答"
          >
            {/* 全屏兜底的关闭钮：固定在视口右上，不参与滚动。
                上面那排 sticky 按钮在 iOS 上会被输入法候选条/缩放卷出可视区，
                只在 fullscreen 态显示（CSS 控制），普通小窗仍用顶栏那一枚。 */}
            <button
              type="button"
              className="pqs-sheet-close"
              aria-label="退出全屏"
              title="退出全屏"
              onClick={() => setExpanded(false)}
            >
              <svg viewBox="0 0 16 16" aria-hidden="true">
                <path d="M6 2v4H2M10 14v-4h4" />
              </svg>
            </button>
            <div className="pqs-sheet-top">
              <span>你的答案</span>
              <span className="pqs-sheet-acts">
                <button
                  type="button"
                  className="pqs-sheet-expand"
                  aria-label={expanded ? "退出全屏" : "全屏书写"}
                  title={expanded ? "退出全屏" : "全屏书写"}
                  onClick={() => setExpanded((v) => !v)}
                >
                  <svg viewBox="0 0 16 16" fill="none" aria-hidden="true">
                    {expanded ? (
                      <path
                        d="M6 2v4H2M10 14v-4h4"
                        stroke="currentColor"
                        strokeWidth="1.5"
                        strokeLinecap="round"
                        strokeLinejoin="round"
                      />
                    ) : (
                      <path
                        d="M2 6V2h4M14 10v4h-4"
                        stroke="currentColor"
                        strokeWidth="1.5"
                        strokeLinecap="round"
                        strokeLinejoin="round"
                      />
                    )}
                  </svg>
                </button>
                <button type="button" onClick={closeSheet}>
                  取消
                </button>
              </span>
            </div>
            <textarea
              className="pqs-sheet-input"
              value={answer}
              onChange={(e) => setAnswer(e.target.value)}
              placeholder={question.kind === "short_answer" ? "写你的理解" : "写你的答案"}
              rows={question.kind === "short_answer" ? 6 : 1}
              autoFocus
            />
            <div className="pqs-sheet-foot">
              <button
                type="button"
                className="pqs-btn pqs-btn--ink"
                disabled={!!busy || !answer.trim()}
                onClick={() => {
                  closeSheet();
                  void act("save");
                }}
              >
                {busy === "save" ? "正在保存…" : "确认"}
              </button>
            </div>
          </div>
        </>
      )}
    </article>
  );
}

/** 一组练习的收束：几道题、对了几道、逐条结果、下一步。
 *
 *  ★ 2026-12-03 补：设计稿 v6 里画过「汇总屏」，落地时漏了 —— 用户做完
 *  三道题之后没有任何「这一组结束了」的收束，也不会知道下一句该说什么。
 *  只在**每题都有定论**时才出现：有 pending（AI 还在评）就不收尾，
 *  否则会出现「四道题对了三道，还有一道在评」这种半截总结。
 */
function Summary({
  part,
  receipts,
  onAgain,
}: {
  part: PracticePart;
  receipts: Record<string, PracticeAttempt>;
  onAgain?: () => void;
}) {
  const rows = part.questions.map((q) => {
    const att = receipts[q.question_id] ?? q.attempts.at(-1);
    if (!att) return { q, mark: "pend" as const };
    const reviewed = q.kind === "short_answer" ? att.review?.verdict : null;
    if (reviewed === "correct") return { q, mark: "ok" as const };
    if (reviewed === "incorrect") return { q, mark: "no" as const };
    if (reviewed === "partial") return { q, mark: "ok" as const };
    if (q.kind === "short_answer" && !att.review) return { q, mark: "pend" as const };
    return { q, mark: att.correct ? ("ok" as const) : ("no" as const) };
  });
  const ok = rows.filter((r) => r.mark === "ok").length;
  const allDecided = rows.every((r) => r.mark !== "pend");
  if (!allDecided) return null;

  return (
    <div className="pqs-summary" data-practice-summary>
      <h3>
        {rows.length} 道题，对了 {ok} 道
      </h3>
      {part.introduction ? <p className="pqs-summary-note">{part.introduction}</p> : null}
      {rows.map((r, i) => (
        <div className="pqs-sum-row" key={r.q.question_id}>
          <span className="pqs-sum-no">{i + 1}</span>
          <span className="pqs-sum-q"><MathText text={r.q.prompt.replace(/___/g, "____")} /></span>
          <span className="pqs-sum-mk" data-mk={r.mark}>
            {r.mark === "ok" ? "✓" : r.mark === "no" ? "×" : "…"}
          </span>
        </div>
      ))}
      <div className="pqs-actions">
        <button type="button" className="pqs-btn" onClick={onAgain}>
          再来一组
        </button>
      </div>
    </div>
  );
}

export default function PracticeCard(props: PracticeCardProps) {
  /** 每题的最近一次回执，汇总屏要用它算「对了几道」。
   *  不直接用 part.questions[].attempts 是因为作答后服务端数据不会立刻回来，
   *  本地回执才是"刚做的这一下"。 */
  const [receipts, setReceipts] = useState<Record<string, PracticeAttempt>>({});

  // ★ 2026-12-04 整组批阅（方案 A1）的本地状态。
  //   用户要求：全部做完 → 点「交卷」→ 统一批改 → 出解析。
  //   所以这里只在按下交卷时才发请求，做题过程中一次模型都不碰。
  const [batchBusy, setBatchBusy] = useState(false);
  const [batchError, setBatchError] = useState("");
  const [batch, setBatch] = useState<{
    overview: string;
    items: { question_id: string; verdict: string; feedback: string; reference_answer?: string }[];
  } | null>(null);

  const handleAttempt = (artifactId: string, attempt: PracticeAttempt) => {
    const previous = receipts[attempt.question_id] ??
      props.part.questions.find((q) => q.question_id === attempt.question_id)?.attempts.at(-1);
    if (previous?.attempt_id !== attempt.attempt_id) {
      setBatch(null);
      setBatchError("");
    }
    setReceipts((old) => ({ ...old, [attempt.question_id]: attempt }));
    props.onAttempt(artifactId, attempt);
  };

  /** 交卷：一次评完整组。 */
  const submitBatch = async () => {
    if (batchBusy) return;
    setBatchBusy(true);
    setBatchError("");
    try {
      const result = await api.batchReviewPractice(props.sessionId, props.part.artifact_id);
      setBatch({ overview: result.overview, items: result.items });
    } catch (cause) {
      setBatchError(
        cause instanceof Error ? cause.message : "批改没成功，你的答案还在，可以直接再交一次",
      );
    } finally {
      setBatchBusy(false);
    }
  };

  return (
    <section className="pqs-card" data-practice-card={props.part.artifact_id}>
      {props.part.questions.map((question, index) => (
        <Question
          key={question.question_id}
          {...props}
          onAttempt={handleAttempt}
          disabled={props.disabled || batchBusy}
          question={question}
          index={index}
          total={props.part.questions.length}
        />
      ))}
      {/* 整组批阅面板：总评 + 逐题讲解 */}
      <BatchPanel
        part={props.part}
        receipts={receipts}
        busy={batchBusy}
        error={batchError}
        result={batch}
        onSubmit={() => void submitBatch()}
      />
      {/* ★ 2026-12-04 二次修：「再来一组」点了还是没反应。
          上一轮只补了外层 practice 对象的 onAgain，但中间这一层 <Summary>
          没把它传下去 —— 三跳（props → Summary → button）只通了两跳。
          现在补齐，这是真正的断点。 */}
      <Summary part={props.part} receipts={receipts} onAgain={props.onAgain} />
    </section>
  );
}
/**
 * 评阅正文渲染器。
 *
 * ★ 2026-12-04 用户实测：「交给 AI 评审后，回答的排版是乱的」。
 *   原来评阅内容整个塞进一个 <p>：HTML 会把 \n 折叠成空格，
 *   于是「①为什么 ②错在哪 ③判断依据 ④下一步」四段讲解挤成一大坨，
 *   读起来像排版坏了 —— 其实是换行被吃了，不是文案问题。
 *
 * 这里按行拆开：
 *   · 空行      → 分段（视觉留白，让四段讲解分得开）
 *   · 以 ①②③④ / 1. 2. / - · 开头的行 → 单独成条，左对齐缩进
 *   · 其余行    → 普通段落
 * 不引入 markdown 渲染器：评阅文案是受控输出，用最小规则就够，
 * 也避免用户答案里的符号被当成 markdown 语法。
 */
function ReviewBody({ text }: { text: string }) {
  const lines = String(text || "")
    .replace(/\r\n/g, "\n")
    .split("\n");
  // 把连续非空行合并成一段；遇到空行或"条目行"就断开
  const blocks: { kind: "p" | "item"; text: string }[] = [];
  const ITEM_RE = /^\s*(?:[①②③④⑤⑥⑦⑧⑨⑩]|[-·•]\s|\d+[.、)]\s*)/;
  // ★★ 2026-12-05 兜底：模型偶尔仍返回**一整段没有换行**的长文
  //    （用户实测：解析挤成一坨，不像书本）。后端提示词已强制它分行，
  //    但模型不一定每次都照做 —— 前端再兜一层：某段长到 120 字以上
  //    且内部有句号/分号，就按句末标点切开，至少读起来是分段的。
  //    这是源文本没结构时的最后一道防线，不替代后端约束。
  const splitLong = (line: string): string[] => {
    if (line.length <= 120) return [line];
    const parts = line
      .split(/(?<=[。；])/)
      .map((s) => s.trim())
      .filter(Boolean);
    if (parts.length <= 1) return [line];
    // 太短的碎片并回前一段，避免"是的。"这种单独成段
    const out: string[] = [];
    for (const p of parts) {
      if (out.length && (p.length < 12 || out[out.length - 1].length < 12)) {
        out[out.length - 1] += p;
      } else {
        out.push(p);
      }
    }
    return out;
  };

  let buf: string[] = [];
  const flush = () => {
    if (buf.length) {
      const merged = buf.join(" ").trim();
      for (const piece of splitLong(merged)) {
        blocks.push({ kind: "p", text: piece });
      }
      buf = [];
    }
  };
  for (const raw of lines) {
    const line = raw.trim();
    if (!line) {
      flush();
      continue;
    }
    if (ITEM_RE.test(line)) {
      flush();
      blocks.push({ kind: "item", text: line.replace(ITEM_RE, "").trim() });
      continue;
    }
    buf.push(line);
  }
  flush();
  if (!blocks.length) return null;
  return (
    <div className="pqs-review-body">
      {blocks.map((b, i) =>
        b.kind === "item" ? (
          <div className="pqs-review-item" key={i}>
            <span className="pqs-review-dot" aria-hidden="true" />
            <span>
              <RichText text={b.text} />
            </span>
          </div>
        ) : (
          <p className="pqs-review-p" key={i}>
            <RichText text={b.text} />
          </p>
        ),
      )}
    </div>
  );
}

/**
 * 整组批阅面板（2026-12-04，方案 A1）。
 *
 * 用户要求：「全部练习做完 → 系统统一批改 → 出解析」，
 * 并且**不要再让用户特意选知识库再点 AI 评审**。
 *
 * 所以这里只有一颗「交卷」按钮：
 *   · 一道都没答 → 按钮禁用（后端也会拦，省一次模型调用）
 *   · 没交过     → 显示「交卷」，点了才发请求
 *   · 批改中     → 转圈 + 「正在批改整组…」
 *   · 批改成功   → 一段总评 + 逐题讲解
 *   · 批改失败   → 红字提示 + 可以再点一次（答案不会丢）
 */
function BatchPanel({
  part,
  receipts,
  busy,
  error,
  result,
  onSubmit,
}: {
  part: PracticePart;
  receipts: Record<string, PracticeAttempt>;
  busy: boolean;
  error: string;
  result: { overview: string; items: { question_id: string; verdict: string; feedback: string; reference_answer?: string }[] } | null;
  onSubmit: () => void;
}) {
  const answeredCount = part.questions.filter(
    (q) => (receipts[q.question_id] ?? q.attempts.at(-1)) != null,
  ).length;
  const allAnswered = answeredCount === part.questions.length;

  // 已经批过：只展示结果，不再显示交卷按钮
  if (result) {
    return (
      <div className="pqs-batch" data-practice-batch>
        <div className="pqs-batch-head">
          <span className="pqs-batch-title">整组批改</span>
          <span className="pqs-batch-count">
            {part.questions.length} 道题
          </span>
        </div>
        <div className="pqs-batch-overview">
          <ReviewBody text={result.overview} />
        </div>
        <div className="pqs-batch-items">
          {result.items.map((item) => {
            const q = part.questions.find((x) => x.question_id === item.question_id);
            const idx = part.questions.findIndex((x) => x.question_id === item.question_id);
            return (
              <div className="pqs-batch-item" key={item.question_id}>
                <div className="pqs-batch-item-head">
                  <span className="pqs-batch-no">{idx + 1}</span>
                  <span className="pqs-batch-q"><MathText text={q?.prompt.replace(/___/g, "____") ?? item.question_id} /></span>
                  <span className="pqs-batch-mk" data-v={item.verdict}>
                    {item.verdict === "correct" ? "✓" : item.verdict === "incorrect" ? "×" : "…"}
                  </span>
                </div>
                <div className="pqs-batch-fb">
                  <ReviewBody text={item.feedback} />
                </div>
                {item.reference_answer ? (
                  <div className="pqs-batch-ref">
                    <b>参考答案</b> <MathText text={item.reference_answer} />
                  </div>
                ) : null}
              </div>
            );
          })}
        </div>
      </div>
    );
  }

  return (
    <div className="pqs-batch pqs-batch--pending" data-practice-batch>
      <div className="pqs-batch-head">
        <span className="pqs-batch-title">
          {busy ? "正在批改整组…" : allAnswered ? "全部答完了，可以交卷" : `已答 ${answeredCount}/${part.questions.length}`}
        </span>
      </div>
      {error ? (
        <p className="pqs-error" role="alert">
          {error}
        </p>
      ) : null}
      <div className="pqs-actions">
        <button
          type="button"
          className="pqs-btn pqs-btn--primary"
          disabled={busy || answeredCount === 0}
          onClick={onSubmit}
        >
          {busy ? "正在批改…" : result === null && error ? "再交一次" : "交卷，看解析"}
        </button>
        {!allAnswered && answeredCount > 0 && !busy ? (
          <span className="pqs-batch-hint">还有 {part.questions.length - answeredCount} 道没答，也可以先交</span>
        ) : null}
      </div>
    </div>
  );
}

/**
 * 行内排版：把批改文案里的 `**重点**` 和英文术语渲染成不同样式。
 *
 * ★ 2026-12-05 用户要求：「批改后的文字和字母排版可以优化一下，
 *   具体优化参考我们之前是怎么排版和标重点的」。
 *
 * 问题是：模型输出带 markdown 的 `**封装**`，之前被当纯文本原样显示，
 * 用户看到的是一堆星号；英文术语（technological / sustainability）
 * 也跟中文正文同一字体同一颜色，混在句子里很难扫读。
 *
 * 这里做两件事：
 *   ① `**xxx**` → 加粗重点（--accent-ink 深金，和项目其他重点标注一致）
 *   ② 英文单词/短语 → 等宽字体 + 淡底，和 .pqs-code 的处理同源，
 *      让术语在中文里"一眼能挑出来"
 * 只做这两种最小替换，不引 markdown 渲染器 —— 评阅文案是受控输出，
 * 规则越少越不容易把用户答案里的符号误当语法。
 */
function RichText({ text }: { text: string }) {
  // 先按 **…** 切段，段内再挑英文
  const parts: React.ReactNode[] = [];
  const boldRe = /\*\*([^*]+)\*\*/g;
  let last = 0;
  let m: RegExpExecArray | null;
  let key = 0;
  const pushPlain = (s: string) => {
    if (!s) return;
    // 先切公式段（$...$ 等，走 KaTeX）。公式里的 cos、ln、x² 不能被
    // 下面的英文术语规则吃掉 —— 数学期末题的解析满是这种内容。
    const segs = splitMath(s);
    if (!segs.every((seg) => seg.type === "text")) {
      segs.forEach((seg) => {
        if (seg.type !== "text") {
          parts.push(
            <MathTex
              key={key++}
              tex={seg.value}
              display={seg.type === "block"}
            />,
          );
        } else {
          pushEnglish(seg.value);
        }
      });
      return;
    }
    pushEnglish(s);
  };
  const pushEnglish = (s: string) => {
    if (!s) return;
    // 英文单词 / 连字符短语 / 括号内英文，整体当一个术语块
    const enRe = /[A-Za-z][A-Za-z0-9'’\-]*(?:\s+[A-Za-z][A-Za-z0-9'’\-]*)*/g;
    let p = 0;
    let e: RegExpExecArray | null;
    while ((e = enRe.exec(s)) !== null) {
      if (e.index > p) parts.push(<span key={key++}>{s.slice(p, e.index)}</span>);
      parts.push(
        <code className="pqs-term" key={key++}>
          {e[0]}
        </code>,
      );
      p = e.index + e[0].length;
    }
    if (p < s.length) parts.push(<span key={key++}>{s.slice(p)}</span>);
  };
  while ((m = boldRe.exec(text)) !== null) {
    if (m.index > last) pushPlain(text.slice(last, m.index));
    parts.push(
      <strong className="pqs-key" key={key++}>
        {m[1]}
      </strong>,
    );
    last = m.index + m[0].length;
  }
  if (last < text.length) pushPlain(text.slice(last));
  return <>{parts}</>;
}
