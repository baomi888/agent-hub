import type { Focus, Lesson, Topic, Values } from "./lessons";
import { LESSONS, topics } from "./lessons";
import { matches, parseAnswer, teach, teachAgain, validValues } from "./learner";

export const DAY = 24 * 60 * 60 * 1000;
export const MAX_NOTE = 360;
export type Confidence = "guess" | "likely" | "sure";
export const confidenceLabels: Record<Confidence, string> = {
  guess: "猜的",
  likely: "大概会",
  sure: "很确定",
};
export type Attempt = { answer: string; confidence: Confidence; at: number };
export type Prompt = { focus: Focus; quote: string };
export type FollowUp = (topic: Topic, explanation: string) => Promise<Prompt>;
export type Phase =
  | "diagnose"
  | "example"
  | "explain"
  | "probe"
  | "learned"
  | "solo"
  | "result"
  | "review"
  | "finished";
export type Session = {
  phase: Phase;
  index: number;
  missed: number[];
  values: Values;
  answer: string;
  hint: boolean;
  explanation: string;
  prompt: Prompt | null;
  reply: string;
  probeNote: string;
  errors: number;
  probeErrors: number;
  first: Attempt | null;
  later: Attempt | null;
};
export type Book = { active: Topic; lessons: Partial<Record<Topic, Session>> };

export function fresh(lesson: Lesson, index = 0): Session {
  return {
    phase: "diagnose",
    index,
    missed: [],
    values: lesson.initial,
    answer: "",
    hint: false,
    explanation: "",
    prompt: null,
    reply: "",
    probeNote: "",
    errors: 0,
    probeErrors: 0,
    first: null,
    later: null,
  };
}

export function due(s: Session) {
  return s.first ? s.first.at + DAY : Infinity;
}
export function transfer(lesson: Lesson, s: Session, later = false) {
  return lesson.transfer[(s.index + (later ? 1 : 0)) % lesson.transfer.length];
}
export function passed(lesson: Lesson, s: Session, later = false) {
  const attempt = later ? s.later : s.first;
  if (!attempt) return false;
  const problem = transfer(lesson, s, later);
  const entered = parseAnswer(attempt.answer, problem.unit);
  return entered !== null && matches(entered, problem.answer);
}

// 首答一旦提交即锁定。浏览器时间只用来安排本人复习，不能当成考试计时或成绩凭证。
export function submit(lesson: Lesson, s: Session, attempt: Attempt): Session {
  if (s.phase !== "solo" && s.phase !== "review") return s;
  const later = s.phase === "review";
  if (later ? !s.first || !!s.later || attempt.at < due(s) : !!s.first) return s;
  if (!validAttempt(attempt, transfer(lesson, s, later).unit)) return s;
  return later ? { ...s, later: attempt, phase: "finished" } : { ...s, first: attempt, phase: "result" };
}

export function validPrompt(p: Prompt, explanation: string) {
  return (
    p &&
    ["boundary", "why", "contrast"].includes(p.focus) &&
    typeof p.quote === "string" &&
    p.quote.trim().length >= 2 &&
    p.quote.length <= 64 &&
    explanation.includes(p.quote)
  );
}
function validAttempt(a: Attempt, unit: string) {
  return (
    a &&
    typeof a.answer === "string" &&
    parseAnswer(a.answer, unit) !== null &&
    Object.hasOwn(confidenceLabels, a.confidence) &&
    Number.isSafeInteger(a.at) &&
    a.at > 0 &&
    a.at < 8.64e15 - DAY
  );
}
const phases: Phase[] = [
  "diagnose",
  "example",
  "explain",
  "probe",
  "learned",
  "solo",
  "result",
  "review",
  "finished",
];

// 本地存档也可能缺字段或来自旧课文，重新用当下的课程核对每份证据，不信任存储中的判分。
function validSession(lesson: Lesson, s: Session) {
  if (!s || typeof s !== "object" || !phases.includes(s.phase)) return false;
  if (
    !Number.isInteger(s.index) ||
    s.index < 0 ||
    s.index >= lesson.transfer.length ||
    typeof s.hint !== "boolean"
  )
    return false;
  if (
    !Array.isArray(s.missed) ||
    s.missed.length > lesson.lines.length ||
    !s.missed.every((i) => Number.isInteger(i) && lesson.lines[i]?.retry)
  )
    return false;
  if (![s.errors, s.probeErrors].every((n) => Number.isSafeInteger(n) && n >= 0)) return false;
  if (![s.answer, s.reply].every((v) => typeof v === "string" && v.length <= 24)) return false;
  if (![s.explanation, s.probeNote].every((v) => typeof v === "string" && v.length <= MAX_NOTE)) return false;
  if (s.prompt !== null && !validPrompt(s.prompt, s.explanation)) return false;
  if (!validValues(lesson, s.values)) return false;
  const phase = phases.indexOf(s.phase);
  if (phase >= 2 && !teach(lesson, s)) return false;
  if (phase >= 3 && !s.explanation.trim()) return false;
  if (phase >= 4 && !teachAgain(lesson, s, s.reply)) return false;
  if (phase >= 6 ? !validAttempt(s.first!, transfer(lesson, s).unit) : s.first !== null) return false;
  if (
    phase === 8
      ? !validAttempt(s.later!, transfer(lesson, s, true).unit) || s.later!.at < due(s)
      : s.later !== null
  )
    return false;
  return true;
}

export function readBook(raw: string | null): Book {
  const result: Book = { active: "mean", lessons: {} };
  if (!raw || raw.length > 100000) return result;
  try {
    const stored = JSON.parse(raw);
    if (topics.includes(stored?.active)) result.active = stored.active;
    for (const id of topics) {
      const lesson = stored?.lessons?.[id];
      if (validSession(LESSONS[id], lesson)) result.lessons[id] = lesson;
    }
  } catch {
    // 仅丢弃不能解析的本机副本，课程仍可使用。
  }
  return result;
}
