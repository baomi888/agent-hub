import { useState, type FormEvent, type ReactNode } from "react";
import CornIcon from "@/components/CornIcon";
import {
  ambiguity,
  correct,
  label,
  matches,
  parseAnswer,
  round,
  teach,
  teachAgain,
} from "@/lib/teach/learner";
import type { Lesson, Values } from "@/lib/teach/lessons";
import { MAX_NOTE, validPrompt, type FollowUp, type Session } from "@/lib/teach/session";
import { Board } from "./Diagram";

export interface Props {
  lesson: Lesson;
  s: Session;
  update: (patch: Partial<Session>) => void;
  ask?: FollowUp;
}

export function AnswerField({
  value,
  unit,
  change,
  caption = "你的答案",
}: {
  value: string;
  unit: string;
  change: (value: string) => void;
  caption?: string;
}) {
  const percent = unit === "%";
  return (
    <label className="teach-answer">
      <span>{caption}</span>
      <span className="teach-input">
        <input
          name="answer"
          inputMode="decimal"
          autoComplete="off"
          value={value}
          aria-label={caption}
          maxLength={24}
          placeholder={percent ? "如 25 或 1/4" : "输入数值"}
          onChange={(e) => change(e.target.value)}
        />
        <b>{unit}</b>
      </span>
      {percent && <small>25 表示 25%。可填分数，或将百分数保留两位小数。</small>}
    </label>
  );
}

export function Notice({ children }: { children: ReactNode }) {
  return children ? (
    <p role="alert" className="teach-error">
      <CornIcon name="bulb" className="teach-icon" />
      {children}
    </p>
  ) : null;
}

function PersonalNote({
  title,
  placeholder,
  value,
  onChange,
  disabled = false,
}: {
  title: string;
  placeholder: string;
  value: string;
  onChange: (value: string) => void;
  disabled?: boolean;
}) {
  return (
    <label className="teach-note">
      <span>{title}</span>
      <textarea
        rows={3}
        placeholder={placeholder}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        maxLength={MAX_NOTE}
        disabled={disabled}
        required
      />
      <small>
        {value.length} / {MAX_NOTE}
      </small>
    </label>
  );
}

export function Diagnose({ lesson, s, update }: Props) {
  const [last, setLast] = useState<number | undefined>(s.missed.at(-1));
  return (
    <div className="teach-spread">
      <Board lesson={lesson} caption="小穗的草稿" />
      <div className="teach-panel">
        <h3>我从哪一步开始想错了？</h3>
        <p>选出最早出现问题的那一步。</p>
        <div className="teach-choices">
          {lesson.lines.map((line, index) => (
            <button
              key={index}
              type="button"
              className={last === index ? "is-tried" : ""}
              onClick={() => {
                if (!line.retry) {
                  update({ phase: "example" });
                  return;
                }
                setLast(index);
                if (!s.missed.includes(index)) update({ missed: [...s.missed, index] });
              }}
            >
              <span>{index + 1}</span>
              {line.text}
            </button>
          ))}
        </div>
        {last !== undefined && <Notice>{lesson.lines[last].retry}</Notice>}
      </div>
    </div>
  );
}

function numberHelp(lesson: Lesson) {
  return lesson.unit === "分" || lesson.unit === "%"
    ? "结果不能整除时，可填分数或保留两位小数。"
    : "请填实际的整数，不用写单位。";
}

export function BuildExample({ lesson, s, update }: Props) {
  const [message, setMessage] = useState("");
  const original = lesson.rules[0].predict(s.values);
  function edit(values: Values) {
    setMessage("");
    update({ values, answer: "" });
  }
  function check(e: FormEvent) {
    e.preventDefault();
    const issue = ambiguity(lesson, s.values);
    if (issue) {
      setMessage(issue);
      return;
    }
    const n = parseAnswer(s.answer, lesson.unit);
    if (n === null) {
      setMessage("请写出你算出的结果。" + numberHelp(lesson));
      return;
    }
    if (teach(lesson, s)) {
      update({ phase: "explain" });
      return;
    }
    update({ errors: s.errors + 1 });
    setMessage((matches(n, original) ? "这和我的旧算法一样。" : "结果还对不上。") + lesson.hint);
  }
  return (
    <div className="teach-spread">
      <Board caption="你的出题板" lesson={lesson} values={s.values} onChange={edit} />
      <form className="teach-panel" onSubmit={check}>
        <h3>给我一个反例</h3>
        <p>{lesson.challenge}</p>
        <div className="teach-prediction" aria-live="polite">
          <span>小穗按原来的方法猜</span>
          <strong>{label(original, lesson.unit)}</strong>
        </div>
        <AnswerField
          value={s.answer}
          unit={lesson.unit}
          change={(answer) => {
            setMessage("");
            update({ answer });
          }}
        />
        {lesson.id === "mean" && <small>{numberHelp(lesson)}</small>}
        <Notice>{message}</Notice>
        {!message && s.hint && <p className="teach-tip">{lesson.hint}</p>}
        <div className="teach-row">
          <button className="teach-primary" type="submit">
            用这组数据教我
            <CornIcon name="arrow" className="teach-icon" />
          </button>
          <button
            type="button"
            className="teach-quiet"
            onClick={() => {
              setMessage("");
              update({ hint: true });
            }}
          >
            给点提示
          </button>
        </div>
      </form>
    </div>
  );
}

function Change({ lesson, values }: { lesson: Lesson; values: Values }) {
  return (
    <div className="teach-change">
      <div>
        <small>小穗原来算的</small>
        <s>{label(lesson.rules[0].predict(values), lesson.unit)}</s>
      </div>
      <CornIcon name="arrow" className="teach-icon" />
      <div>
        <small>你教我的结果</small>
        <strong>{label(correct(lesson, values), lesson.unit)}</strong>
      </div>
    </div>
  );
}

export function Explain({ lesson, s, update, ask }: Props) {
  const [message, setMessage] = useState("");
  const [waiting, setWaiting] = useState(false);
  async function go(personal: boolean) {
    const text = s.explanation.trim();
    if (text.length < 2) {
      setMessage("请用自己的话解释一次，哪怕只有一句。");
      return;
    }
    if (!personal || !ask) {
      update({ phase: "probe", prompt: null });
      return;
    }
    if (waiting) return;
    setWaiting(true);
    setMessage("");
    try {
      const prompt = await ask(lesson.id, text);
      if (!validPrompt(prompt, text)) throw Error();
      update({ phase: "probe", prompt });
    } catch (error) {
      const status = (error as { status?: number })?.status;
      setMessage(
        (status === 429 ? "请求太多或今日额度已用完。" : "暂时无法按讲解追问。") +
          "讲解已保留，可以使用本机追问。",
      );
    } finally {
      setWaiting(false);
    }
  }
  return (
    <div className="teach-spread">
      <div className="teach-stack">
        <Board caption="你的反例成立了" lesson={lesson} values={s.values} thinking={waiting} />
        <Change lesson={lesson} values={s.values} />
      </div>
      <div className="teach-panel">
        <h3>能给我讲讲原因吗？</h3>
        <p>我放弃了“{lesson.rules[0].name}”，还有两种算法符合你给的结果。</p>
        <PersonalNote
          title={lesson.explain}
          placeholder="结合刚才的数字，写下你的讲法…"
          value={s.explanation}
          disabled={waiting}
          onChange={(explanation) => {
            update({ explanation });
            setMessage("");
          }}
        />
        {ask && (
          <small>选“按讲解追问”会把本课主题和这段话发给模型，发起后计 1 次问答。不含后面的独立作答。</small>
        )}
        <Notice>{message}</Notice>
        <div className="teach-row">
          {ask && (
            <button type="button" className="teach-primary" disabled={waiting} onClick={() => go(true)}>
              {waiting ? "小穗在听…" : "按讲解追问"}
            </button>
          )}
          <button
            type="button"
            className={ask ? "teach-quiet" : "teach-primary"}
            disabled={waiting}
            onClick={() => go(false)}
          >
            {ask ? "本机追问" : "让小穗继续问"}
            <CornIcon name="arrow" className="teach-icon" />
          </button>
        </div>
      </div>
    </div>
  );
}

export function Probe({ lesson, s, update }: Props) {
  const [message, setMessage] = useState("");
  const first = teach(lesson, s)!;
  const focus = s.prompt?.focus ?? "contrast";
  const v = first.probe.values;
  function check(e: FormEvent) {
    e.preventDefault();
    if (s.probeNote.trim().length < 2) {
      setMessage("请补充一句你的理由。");
      return;
    }
    const number = parseAnswer(s.reply, lesson.unit);
    if (number === null) {
      setMessage(numberHelp(lesson));
      return;
    }
    if (!teachAgain(lesson, s, s.reply)) {
      update({ probeErrors: s.probeErrors + 1 });
      setMessage("这个结果还不对。" + lesson.hint);
      return;
    }
    update({ phase: "learned" });
  }
  return (
    <div className="teach-spread">
      <Board caption="小穗换了一组数据" lesson={lesson} values={v} />
      <form className="teach-panel" onSubmit={check}>
        {s.prompt && <p>你刚才提到“{s.prompt.quote}”。</p>}
        <h3>{lesson.questions[focus]}</h3>
        <PersonalNote
          title="再讲一句"
          placeholder="说说你的理由…"
          value={s.probeNote}
          onChange={(probeNote) => update({ probeNote })}
        />
        <AnswerField
          value={s.reply}
          unit={lesson.unit}
          caption="换成这组数据，结果是多少？"
          change={(reply) => {
            setMessage("");
            update({ reply });
          }}
        />
        {lesson.id === "mean" && <small>{numberHelp(lesson)}</small>}
        <Notice>{message}</Notice>
        <button className="teach-primary" type="submit">
          教我选出正确的算法
          <CornIcon name="arrow" className="teach-icon" />
        </button>
      </form>
    </div>
  );
}

export function Learned({ lesson, s, update }: Props) {
  const { remaining, probe } = teach(lesson, s)!;
  const selected = teachAgain(lesson, s, s.reply)!;
  const other = remaining.find((r) => r !== selected)!;
  const sample = lesson.probes.find(
    (v) =>
      v !== probe.values &&
      round(lesson.rules[0].predict(v)) !== round(selected.predict(v)) &&
      v.some((x, i) => x !== s.values[i]),
  );
  return (
    <div className="teach-spread">
      <div className="teach-stack">
        {sample && (
          <>
            <Board lesson={lesson} caption="小穗用另一组数据试算" values={sample} />
            <p className="teach-worked">
              {lesson.worked(sample)}。
              <strong>结果为 {label(selected.predict(sample), lesson.unit)}。</strong>
            </p>
          </>
        )}
      </div>
      <div className="teach-panel">
        <h3>这次我会这样算</h3>
        <p className="teach-rule">{lesson.correction}</p>
        <p>
          在追问那组数据里，“{other.name}”会得到 {label(other.predict(probe.values), lesson.unit)}。你给出的{" "}
          {label(selected.predict(probe.values), lesson.unit)} 让我排除了它。
        </p>
        <details>
          <summary>对照我的两次讲解</summary>
          <p>{s.explanation}</p>
          <p>{s.probeNote}</p>
        </details>
        <small>接下来收起草稿和提示。新题只记录第一次提交的答案。</small>
        <button type="button" className="teach-primary" onClick={() => update({ phase: "solo" })}>
          换我独立作答
          <CornIcon name="arrow" className="teach-icon" />
        </button>
      </div>
    </div>
  );
}
