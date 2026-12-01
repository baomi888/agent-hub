import type { PracticeAttempt, PracticePart, PracticeQuestion } from "./types";

export interface PracticeSubmission {
  attempt_id: string;
  question_id: string;
  revision: number;
  answer: string;
}

export function checkPracticeAnswer(question: PracticeQuestion, answer: string): boolean | null {
  if (question.kind === "short_answer" || !question.rule) return null;
  // Choice identities are always exact, regardless of the fill-blank setting.
  const exact = question.kind === "single_choice" || question.rule.case_sensitive;
  const normalize = (value: string) => exact ? value.trim()
    : value.trim().toLowerCase().replace(/ß/g, "ss").replace(/ς/g, "σ");
  return question.rule.answers.some((expected) => normalize(expected) === normalize(answer));
}

export function practiceSubmission(previous: PracticeSubmission | undefined,
  questionId: string, revision: number, answer: string, makeId: () => string): PracticeSubmission {
  if (previous?.question_id === questionId && previous.revision === revision && previous.answer === answer) return previous;
  return { attempt_id: makeId(), question_id: questionId, revision, answer };
}

function mergeAttempts(existing: PracticeAttempt[], incoming: PracticeAttempt[]): PracticeAttempt[] {
  const result = existing.slice();
  for (const attempt of incoming) {
    const index = result.findIndex((old) => old.attempt_id === attempt.attempt_id);
    if (index < 0) result.push(attempt);
    else if (attempt.review_version >= result[index].review_version) result[index] = attempt;
  }
  return result;
}

export function mergePracticeParts(existing: PracticePart[] = [], incoming: PracticePart[] = []): PracticePart[] {
  const result = existing.slice();
  for (const part of incoming) {
    const index = result.findIndex((old) => old.part_id === part.part_id);
    if (index < 0) result.push(part);
    else {
      const old = result[index];
      result[index] = { ...part, questions: part.questions.map((question) => ({ ...question,
        attempts: mergeAttempts(old.questions.find((q) => q.question_id === question.question_id)?.attempts ?? [], question.attempts),
      })) };
    }
  }
  return result;
}

export function applyPracticeAttempt(parts: PracticePart[] = [], artifactId: string, attempt: PracticeAttempt): PracticePart[] {
  return parts.map((part) => part.artifact_id !== artifactId ? part : { ...part,
    questions: part.questions.map((question) => question.question_id !== attempt.question_id ? question : {
      ...question, attempts: mergeAttempts(question.attempts, [attempt]),
    }),
  });
}

/** Keep the live temporary ID so typewriter callbacks still address the same bubble. */
export function mergePracticeMessageIdentity<T extends { id: string; dbId?: number; content: string; parts?: PracticePart[] }>(
  messages: T[], temporaryId: string, dbId: number,
): T[] {
  const temporary = messages.find((message) => message.id === temporaryId);
  const saved = messages.find((message) => message.dbId === dbId && message.id !== temporaryId);
  if (!temporary) return messages;
  const merged = { ...saved, ...temporary, dbId,
    content: temporary.content || saved?.content || "",
    parts: mergePracticeParts(saved?.parts, temporary.parts),
  };
  // Replays replace the saved row in place, preserving chronology and live callbacks.
  return messages.filter((message) => !saved || message !== temporary)
    .map((message) => message === (saved ?? temporary) ? merged : message);
}
