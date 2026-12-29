import { useState, type FormEvent } from "react";
import CornIcon from "@/components/CornIcon";
import { correct, label, parseAnswer, teach } from "@/lib/teach/learner";
import { confidenceLabels, due, passed, submit, transfer, type Confidence } from "@/lib/teach/session";
import { AnswerField, Notice, type Props } from "./LessonFlow";

export function when(ms: number) {
  return new Date(ms).toLocaleString("zh-CN", {
    month: "long",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

export function Solo({ lesson, s, update }: Props) {
  const [answer, setAnswer] = useState("");
  const [confidence, setConfidence] = useState<Confidence>();
  const [error, setError] = useState("");
  const later = s.phase === "review";
  const problem = transfer(lesson, s, later);
  function check(event: FormEvent) {
    event.preventDefault();
    if (parseAnswer(answer, problem.unit) === null) {
      setError("请填数值，单位已经写在右侧。");
      return;
    }
    if (!confidence) {
      setError("请先选一下你对这次答案的把握。");
      return;
    }
    const next = submit(lesson, s, { answer, confidence, at: Date.now() });
    if (next === s) {
      setError("复习时间还没到，请核对设备时间。");
      return;
    }
    update(next);
  }
  return (
    <form className="teach-alone teach-panel" onSubmit={check}>
      <span className="teach-kicker">
        {later ? "隔日新题" : "独立新题"} · {lesson.subject}
      </span>
      <h3>{problem.prompt}</h3>
      <AnswerField
        value={answer}
        unit={problem.unit}
        change={(v) => {
          setAnswer(v);
          setError("");
        }}
      />
      <fieldset className="teach-confidence">
        <legend>有多大把握？</legend>
        {(Object.keys(confidenceLabels) as Confidence[]).map((key) => (
          <label key={key}>
            <input
              type="radio"
              name="confidence"
              value={key}
              checked={confidence === key}
              onChange={() => {
                setConfidence(key);
                setError("");
              }}
            />
            {confidenceLabels[key]}
          </label>
        ))}
      </fieldset>
      <Notice>{error}</Notice>
      <div className="teach-row">
        <button type="submit" className="teach-primary">
          交卷并看思路
        </button>
        <small>提交后保留首答，不能改分。</small>
      </div>
    </form>
  );
}

function AttemptCard({ lesson, s, later = false }: Pick<Props, "lesson" | "s"> & { later?: boolean }) {
  const attempt = later ? s.later : s.first;
  if (!attempt) return null;
  const task = transfer(lesson, s, later);
  const pass = passed(lesson, s, later);
  return (
    <section className="teach-attempt">
      <div className="teach-row">
        <strong className={pass ? "teach-pass" : "teach-miss"}>
          {later ? "隔日新题" : "独立新题"} · {pass ? "答对了" : "再想想"}
        </strong>
        <small>
          {when(attempt.at)} · {confidenceLabels[attempt.confidence]}
        </small>
      </div>
      <p>{task.prompt}</p>
      <dl className="teach-result-pair">
        <div>
          <dt>我的答案</dt>
          <dd>{label(parseAnswer(attempt.answer, task.unit)!, task.unit)}</dd>
        </div>
        <div>
          <dt>正确结果</dt>
          <dd>{label(task.answer, task.unit)}</dd>
        </div>
      </dl>
      <p>{task.reason}</p>
      {!pass && attempt.confidence === "sure" && (
        <p className="teach-tip">你当时很确定。回看自己的讲解，哪一个条件在新题里变了？</p>
      )}
    </section>
  );
}

// 导出纯文本，学生的讲解不会被当成 HTML 或可执行的 Markdown 处理。
function download({ lesson, s }: Pick<Props, "lesson" | "s">) {
  const { probe } = teach(lesson, s)!;
  const data = (v: readonly number[]) => lesson.fields.map(([key], i) => key + " " + v[i]).join("，");
  const lines = [
    "知穗 · 教小穗　" + lesson.name,
    lesson.title,
    "",
    "原来的误解",
    lesson.lines.find((line) => !line.retry)!.text,
    "",
    "我的反例",
    data(s.values),
    "小穗原来的预测　" + label(lesson.rules[0].predict(s.values), lesson.unit),
    "我给的结果　" + label(correct(lesson, s.values), lesson.unit),
    "我的讲解　" + s.explanation,
    "",
    "小穗的追问（" + (s.prompt ? "模型选题" : "本机选题") + "）",
    lesson.questions[s.prompt?.focus ?? "contrast"],
    data(probe.values),
    "我的回答　" + s.probeNote,
    "结果　" + label(correct(lesson, probe.values), lesson.unit),
    "小穗最后采用的规则　" + lesson.correction,
    "",
    "讲解以原文保留，未自动判分。只有数值和反例经过规则核对。",
  ];
  for (const later of [false, true]) {
    const attempt = later ? s.later : s.first;
    if (!attempt) continue;
    const item = transfer(lesson, s, later);
    lines.push(
      "",
      (later ? "隔日新题" : "独立新题") + "　" + new Date(attempt.at).toLocaleString("zh-CN"),
      item.prompt,
      "我的答案　" +
        label(parseAnswer(attempt.answer, item.unit)!, item.unit) +
        "　" +
        confidenceLabels[attempt.confidence],
      passed(lesson, s, later) ? "答对" : "答错",
      item.reason,
    );
  }
  if (!s.later) lines.push("", "下次复习　" + new Date(due(s)).toLocaleString("zh-CN"));
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob(["\uFEFF", lines.join("\n")], { type: "text/plain;charset=utf-8" }));
  a.download = `知穗-教小穗-${lesson.name}.txt`;
  a.click();
  window.setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

export function Result({ lesson, s, update, now, next }: Props & { now: number; next?: () => void }) {
  const ready = now >= due(s);
  const firstCorrect = passed(lesson, s);
  if (ready && !s.later)
    return (
      <section className="teach-alone teach-panel">
        <span className="teach-kicker">上次作答于 {when(s.first!.at)}</span>
        <h3>隔了一天，还能用上那条规律吗？</h3>
        <p>先收起旧题和讲解。完成这道新题后，可以一起查看两次答案。</p>
        <button type="button" className="teach-primary" onClick={() => update({ phase: "review" })}>
          开始隔日题
        </button>
        <button type="button" className="teach-quiet" onClick={() => download({ lesson, s })}>
          单独导出上次记录
        </button>
      </section>
    );
  return (
    <div className="teach-spread teach-results">
      <div className="teach-panel">
        <h3>
          {s.later ? "两次独立作答" : firstCorrect ? "换个情境，你也算对了" : "小穗改对了，这题还需要想想"}
        </h3>
        <AttemptCard lesson={lesson} s={s} later />
        <AttemptCard lesson={lesson} s={s} />
      </div>
      <div className="teach-panel">
        {!s.later && (
          <div className="teach-due">
            <div className="teach-row">
              <CornIcon name="clock" className="teach-icon" />
              <strong>隔一天，再独立答一次</strong>
            </div>
            <p>{when(due(s))} 起，回到本课就能答一道新题。</p>
          </div>
        )}
        <h3>我的讲解记录</h3>
        <p>{s.explanation}</p>
        <p>{s.probeNote}</p>
        <details>
          <summary>核对反例与规则</summary>
          <p>
            {lesson.worked(s.values)}。结果为 {label(correct(lesson, s.values), lesson.unit)}。
          </p>
          <p>{lesson.correction}</p>
          <p>
            反例改答 {s.errors} 次，追问改答 {s.probeErrors} 次。{s.hint ? "主动查看过提示。" : ""}
          </p>
        </details>
        <small>讲解保留原文，不作自动评分。小穗改对规则和你独立答对分别记录。</small>
        <div className="teach-row">
          {next && (
            <button className="teach-primary" type="button" onClick={next}>
              下一课
              <CornIcon name="arrow" className="teach-icon" />
            </button>
          )}
          <button type="button" className="teach-quiet" onClick={() => download({ lesson, s })}>
            <CornIcon name="download" className="teach-icon" />
            导出记录
          </button>
        </div>
      </div>
    </div>
  );
}
