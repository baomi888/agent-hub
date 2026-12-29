"use client";

import { useEffect, useRef, useState } from "react";
import CornIcon from "@/components/CornIcon";
import { LESSONS, topics, type Topic } from "@/lib/teach/lessons";
import {
  due,
  fresh,
  readBook,
  type Book,
  type FollowUp,
  type Phase,
  type Session,
} from "@/lib/teach/session";
import { BuildExample, Diagnose, Explain, Learned, Probe } from "./LessonFlow";
import { Result, Solo } from "./Assessment";

const steps = ["找出误解", "设计反例", "讲给小穗", "独立作答"];
const position: Record<Phase, number> = {
  diagnose: 0,
  example: 1,
  explain: 2,
  probe: 2,
  learned: 2,
  solo: 3,
  result: 3,
  review: 3,
  finished: 3,
};

function Method() {
  return (
    <details className="teach-method">
      <summary>小穗是怎么学的？</summary>
      <p>
        小穗先猜一种算法。你提供一个反例后，本机只保留能算出你给的结果的规则，再挑一道让剩余规则答得最不一样的题。答完追问，小穗把最后留下的规则用到另一组数据上。
      </p>
      <p>
        每课只有几条预设规则。你的讲解供自己复盘，不会用来训练通用模型。文字不判分，反例与数值由课程公式核对。独立题和
        24 小时后开放的新题各保留第一次提交的结果。
      </p>
      <p>
        研究线索　
        <a href="https://aclanthology.org/2025.bea-1.19/" rel="noopener noreferrer" target="_blank">
          让学生诊断知识缺口
        </a>{" "}
        ·{" "}
        <a href="https://arxiv.org/abs/2309.14534" rel="noopener noreferrer" target="_blank">
          让学生回答追问
        </a>{" "}
        ·{" "}
        <a href="https://arxiv.org/abs/2310.05292" rel="noopener noreferrer" target="_blank">
          练习提出反例
        </a>
      </p>
    </details>
  );
}

function progress(s: Session | undefined, now: number) {
  if (!s) return "";
  if (s.later) return "已复习";
  if (s.first) return due(s) <= now ? "可复习" : "已首答";
  return s.phase === "diagnose" && !s.missed.length ? "" : "进行中";
}

export default function TeachRoom({ account, ask }: { account: string; ask?: FollowUp }) {
  const key = "zhisui:teach:" + encodeURIComponent(account);
  const [book, setBook] = useState<Book | null>(null);
  const last = useRef<Book | null>(null);
  const [unavailable, setUnavailable] = useState(false);
  const [now, setNow] = useState(0);
  const [resetting, setResetting] = useState(false);
  const region = useRef<HTMLElement>(null);
  const hasMoved = useRef(false);
  const active = book?.active ?? "mean";
  const lesson = LESSONS[active];
  const s = book?.lessons[active] ?? fresh(lesson);
  const phase = s.phase;

  useEffect(() => {
    let live = true;
    function load() {
      if (!live) return;
      let raw: string | null = null;
      try {
        raw = localStorage.getItem(key);
      } catch {
        setUnavailable(true);
      }
      last.current = readBook(raw);
      setBook(last.current);
      setNow(Date.now());
      setResetting(false);
    }
    // 首屏在服务端和客户端都不展示另一账号的课程。
    Promise.resolve().then(load);
    const sync = (e: StorageEvent) => {
      if (e.key === key || e.key === null) load();
    };
    const refresh = () => setNow(Date.now());
    const timer = window.setInterval(refresh, 30000);
    window.addEventListener("storage", sync);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      live = false;
      window.clearInterval(timer);
      window.removeEventListener("storage", sync);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [key]);

  useEffect(() => {
    if (!hasMoved.current) return;
    hasMoved.current = false;
    const box = region.current;
    box?.focus({ preventScroll: true });
    if (box && box.getBoundingClientRect().top < 0) box.scrollIntoView({ block: "start" });
  }, [active, phase]);

  if (!book)
    return (
      <div className="teach-loading" role="status">
        正在打开练习本…
      </div>
    );
  const current = book;
  function commit(next: Book, move = false) {
    // 异步追问期间可能换课、在别的标签页重新开始。旧回应不能覆盖新课本。
    if (current !== last.current) return;
    last.current = next;
    if (move) hasMoved.current = true;
    setBook(next);
    setResetting(false);
    try {
      localStorage.setItem(key, JSON.stringify(next));
      setUnavailable(false);
    } catch {
      setUnavailable(true);
    }
  }
  function update(patch: Partial<Session>) {
    commit(
      { ...current, lessons: { ...current.lessons, [active]: { ...s, ...patch } } },
      !!patch.phase && phase !== patch.phase,
    );
  }
  function open(topic: Topic) {
    if (topic !== active) commit({ ...current, active: topic }, true);
  }
  const next = [...topics.slice(topics.indexOf(active) + 1), ...topics.slice(0, topics.indexOf(active))].find(
    (id) => !current.lessons[id]?.first,
  );
  const props = { lesson, s, update, ask };
  const step = position[phase];
  const solo = phase === "solo" || phase === "review";
  return (
    <div className="teach-room">
      <nav className="teach-topics" aria-label="切换课程">
        {topics.map((id, i) => {
          const status = progress(current.lessons[id], now);
          return (
            <button
              key={id}
              type="button"
              onClick={() => open(id)}
              aria-current={id === active ? "page" : undefined}
            >
              <span className="teach-index">{String(i + 1).padStart(2, "0")}</span>
              <span>{LESSONS[id].name}</span>
              {status && <small className={status === "可复习" ? "is-due" : ""}>{status}</small>}
            </button>
          );
        })}
      </nav>
      {unavailable && (
        <p className="teach-error" role="alert">
          浏览器没有保存这次进度。请保持页面打开，完成后可以导出记录。
        </p>
      )}
      <section
        ref={region}
        className="teach-sheet"
        tabIndex={-1}
        aria-label={lesson.name + "，" + steps[step]}
      >
        <ol className="teach-steps">
          {steps.map((title, i) => (
            <li
              key={title}
              className={i < step || !!s.first ? "is-done" : ""}
              aria-current={i === step ? "step" : undefined}
            >
              <span>{i < step || !!s.first ? <CornIcon name="check" className="teach-icon" /> : i + 1}</span>
              {title}
            </li>
          ))}
        </ol>
        {phase === "diagnose" && <Diagnose key={active} {...props} />}
        {phase === "example" && <BuildExample key={active} {...props} />}
        {phase === "explain" && <Explain key={active} {...props} />}
        {phase === "probe" && <Probe key={active} {...props} />}
        {phase === "learned" && <Learned {...props} />}
        {solo && <Solo key={active + phase} {...props} />}
        {(phase === "result" || phase === "finished") && (
          <Result {...props} now={now} next={next ? () => open(next) : undefined} />
        )}
      </section>
      <div className="teach-foot">
        <span>本课记录只保存在此浏览器</span>
        {current.lessons[active] && (
          <button
            type="button"
            className="teach-quiet"
            onClick={() => setResetting(!resetting)}
            aria-expanded={resetting}
          >
            重开本课
          </button>
        )}
      </div>
      {resetting && (
        <div role="group" aria-label="确认重开本课" className="teach-reset">
          <p>
            会清除本课的讲解和作答记录，其他课不受影响。
            {s.first && !s.later ? "尚未完成的隔日题也会清除。" : ""}
          </p>
          <div className="teach-row">
            <button className="teach-quiet" type="button" onClick={() => setResetting(false)}>
              保留记录
            </button>
            <button
              className="teach-primary"
              type="button"
              onClick={() => update(fresh(lesson, (s.index + 2) % lesson.transfer.length))}
            >
              确认重开
            </button>
          </div>
        </div>
      )}
      {!solo && <Method />}
    </div>
  );
}
