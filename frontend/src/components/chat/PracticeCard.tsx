"use client";

import { useRef, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import { checkPracticeAnswer, mergePracticeParts, practiceSubmission, type PracticeSubmission } from "@/lib/practice";
import type { KbInfo, PracticeAttempt, PracticePart, PracticeQuestion } from "@/lib/types";

export interface PracticeCardProps {
  part: PracticePart;
  sessionId: string;
  kbs: KbInfo[];
  disabled?: boolean;
  onAttempt: (artifactId: string, attempt: PracticeAttempt) => void;
  onReview: (artifactId: string, attemptId: string) => Promise<void>;
}

const buttonClass = "rounded-lg border border-line px-3 py-2 text-xs transition hover:bg-fill-2 disabled:cursor-not-allowed disabled:opacity-50";
const verdicts = { correct: "回答正确", partial: "部分正确", incorrect: "需要修正", uncertain: "暂无法可靠判断" };

function Question({ question, index, ...props }: Omit<PracticeCardProps, "part"> & {
  part: PracticePart; question: PracticeQuestion; index: number;
}) {
  const { part, sessionId, kbs, disabled, onAttempt, onReview } = props;
  const [answer, setAnswer] = useState(() => question.attempts.at(-1)?.answer ?? "");
  const [receipts, setReceipts] = useState<PracticeAttempt[]>([]);
  const [kbId, setKbId] = useState("");
  const [busy, setBusy] = useState<"save" | "export" | "refresh" | null>(null);
  const [error, setError] = useState("");
  const [exported, setExported] = useState<string | null>(null);
  const submission = useRef<PracticeSubmission | undefined>(undefined);
  const busyRef = useRef(false);
  const merged = mergePracticeParts([{ ...part, questions: [question] }], [
    { ...part, questions: [{ ...question, attempts: receipts }] },
  ])[0].questions[0].attempts;
  const latest = merged.at(-1);
  const saved = latest?.answer === answer;
  const local = answer.trim() ? checkPracticeAnswer(question, answer) : null;
  const currentKb = kbs.some((kb) => kb.kb_id === kbId) ? kbId : "";
  const pending = latest?.review_status === "running";

  function accept(attempt: PracticeAttempt) {
    setReceipts((old) => mergePracticeParts([{ ...part, questions: [{ ...question, attempts: old }] }], [
      { ...part, questions: [{ ...question, attempts: [attempt] }] },
    ])[0].questions[0].attempts);
    onAttempt(part.artifact_id, attempt);
  }

  async function act(kind: "save" | "export" | "refresh") {
    if (busyRef.current) return;
    busyRef.current = true;
    setBusy(kind);
    setError("");
    try {
      if (kind === "save") {
        // Keep the identical payload after network failure; edits require a new ID.
        const previous = submission.current ?? (latest ? {
          attempt_id: latest.attempt_id, question_id: latest.question_id,
          revision: latest.revision, answer: latest.answer,
        } : undefined);
        submission.current = practiceSubmission(previous, question.question_id, part.revision, answer, () => crypto.randomUUID());
        accept(await api.submitPractice(sessionId, part.artifact_id, submission.current));
      } else if (latest && kind === "refresh") {
        accept(await api.getPracticeAttempt(sessionId, part.artifact_id, latest.attempt_id));
      } else if (latest && currentKb && saved && !pending && !disabled) {
        await api.exportPractice(sessionId, part.artifact_id, latest.attempt_id, currentKb);
        setExported(latest.attempt_id);
        // Only a successful export unlocks the model request.
        try {
          await onReview(part.artifact_id, latest.attempt_id);
        } finally {
          // A dropped SSE response can still have committed a result. GET never starts a model.
          accept(await api.getPracticeAttempt(sessionId, part.artifact_id, latest.attempt_id));
        }
      }
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "操作失败，请重试；你的答案已保留");
    } finally {
      busyRef.current = false;
      setBusy(null);
    }
  }

  const inputId = `practice-${part.part_id}-${question.question_id}`;
  return <section className="min-w-0 space-y-3 border-t border-line pt-4" aria-label={`第 ${index + 1} 题`}>
    <p className="whitespace-pre-wrap break-words text-sm font-medium">{index + 1}. {question.prompt}</p>
    {question.kind === "single_choice" ? <fieldset className="space-y-2" disabled={!!busy}>
      <legend className="sr-only">选择答案</legend>
      {question.options.map((option) => <label key={option.id} className="flex min-w-0 cursor-pointer items-start gap-2 rounded-lg border border-line p-3 text-sm">
        <input type="radio" name={inputId} value={option.id} checked={answer === option.id} onChange={() => setAnswer(option.id)} className="mt-1 shrink-0" />
        <span className="whitespace-pre-wrap break-words">{option.id}. {option.text}</span>
      </label>)}
    </fieldset> : <div>
      <label htmlFor={inputId} className="sr-only">第 {index + 1} 题答案</label>
      <textarea id={inputId} value={answer} onChange={(e) => setAnswer(e.target.value)} maxLength={4000}
        disabled={!!busy} rows={question.kind === "short_answer" ? 3 : 1} placeholder="写下你的答案"
        className="w-full min-w-0 resize-y rounded-lg border border-line bg-transparent p-3 text-sm focus:border-accent focus:outline-none" />
    </div>}
    <div className="flex flex-wrap items-center gap-2">
      <button type="button" className={buttonClass} disabled={!!busy || !answer.trim() || saved} onClick={() => void act("save")}>
        {busy === "save" ? "正在保存…" : question.kind === "short_answer" ? "确认答案并查看示例" : "确认并保存答案"}
      </button>
      <span className="text-xs text-muted" aria-live="polite">{saved ? "已保存" : answer.trim() ? local === null
        ? "尚未保存 · 简答确认后查看示例" : `本地检查：${local ? "正确" : "需要再想想"} · 尚未保存` : "填写后确认保存"}</span>
    </div>
    {latest && <div className="space-y-3 rounded-lg bg-fill-2 p-3 text-sm" aria-live="polite">
      <p className="text-xs text-muted">已保存作答 {merged.length} 次 · {latest.correct === null ? "尚未作规则评分" : latest.correct ? "规则检查正确" : "规则检查未通过"}</p>
      {!saved && <p className="whitespace-pre-wrap break-words text-xs">上次保存：{latest.answer}</p>}
      {latest.example_answer && <p className="whitespace-pre-wrap break-words"><span className="font-medium">示例：</span>{latest.example_answer}</p>}
      {latest.review_status === "running" && <p>AI 正在评阅，可刷新结果。</p>}
      {latest.review_status === "failed" && <p>上次评阅未完成，答案已保留，可再次询问。</p>}
      {latest.review_status === "done" && latest.review && <div className="space-y-2">
        <p className="font-medium">{verdicts[latest.review.verdict]}</p>
        <p className="whitespace-pre-wrap break-words">{latest.review.feedback}</p>
        <p className="whitespace-pre-wrap break-words"><span className="font-medium">参考表达：</span>{latest.review.reference_answer}</p>
      </div>}
      {kbs.length ? <div className="flex flex-wrap items-center gap-2">
        <label htmlFor={`${inputId}-kb`} className="text-xs">存入我的知识库</label>
        <select id={`${inputId}-kb`} className="max-w-full min-w-0 rounded-lg border border-line bg-paper p-2 text-xs" value={currentKb} onChange={(e) => setKbId(e.target.value)} disabled={!!busy || pending}>
          <option value="">请选择知识库</option>
          {kbs.map((kb) => <option key={kb.kb_id} value={kb.kb_id}>{kb.name}</option>)}
        </select>
        <button type="button" className={buttonClass} disabled={!!busy || !!disabled || pending || !saved || !currentKb} onClick={() => void act("export")}>
          {busy === "export" ? "正在存库并询问…" : "存入知识库并询问"}
        </button>
      </div> : <p className="text-xs text-muted">还没有自己的知识库，<Link href="/knowledge" className="underline">先去创建知识库</Link>，再存入作答并询问。</p>}
      {exported === latest.attempt_id && <p className="text-xs text-muted">已存入知识库 · 帮我检查答案</p>}
      <button type="button" className={buttonClass} disabled={!!busy} onClick={() => void act("refresh")}>刷新评阅结果</button>
      {merged.length > 1 && <details className="text-xs"><summary className="cursor-pointer">查看先前作答</summary>
        {merged.slice(0, -1).map((attempt, n) => <p key={attempt.attempt_id} className="mt-2 whitespace-pre-wrap break-words">{n + 1}. {attempt.answer}</p>)}
      </details>}
    </div>}
    {error && <p role="alert" className="whitespace-pre-wrap break-words text-xs text-red-ink">{error}</p>}
  </section>;
}

export default function PracticeCard(props: PracticeCardProps) {
  return <div className="my-4 min-w-0 space-y-4 rounded-2xl border border-line bg-paper p-4 sm:p-5" data-practice-card={props.part.artifact_id}>
    <header><h3 className="text-base font-semibold">{props.part.title}</h3>
      <p className="mt-1 whitespace-pre-wrap break-words text-xs text-muted">{props.part.introduction}</p></header>
    {props.part.questions.map((question, index) => <Question key={question.question_id} {...props} question={question} index={index} />)}
  </div>;
}
