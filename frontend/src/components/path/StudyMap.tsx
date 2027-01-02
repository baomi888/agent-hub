"use client";

// 学习地图（/path）的显示层：分支标签 → 课程站点卡 → 一门课的四步详解。
//
// 形态照 life-map 的「学习地图」搬过来（徽章 / 课程号 / 状态 / 课名 / 四步轨 +
// 顶部聚焦卡 + 层级树），内容换成 MIT Course 6-3 的 32 门课。这里只做显示：
// 哪些课有通关线、通关线现在几条达成，全部来自 /api/path/overview 现算的结果，
// 组件内不缓存、不推算进度。

import { useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import CornIcon from "@/components/CornIcon";
import "./study-map.css";

export type GateStatus = "done" | "current" | "locked";

export interface PathCheck {
  key: string;
  label: string;
  unit: string;
  value: number;
  target: number;
  passed: boolean;
}

export interface PathLevel {
  id: string;
  chapter: string;
  course: string;
  name: string;
  desc: string;
  action: string;
  action_label: string;
  status: GateStatus;
  detail: string;
  percent: number;
  checks: PathCheck[];
  done_at: number | null;
}

export interface PathCourse {
  code: string;
  title: string;
  units: number;
  note: string;
  catalog: string;
  /** 四步学习法：指定阅读 / 动手练习 / 对照订正 / 间隔复测 */
  steps: string[];
  /** 挂在它身上的关卡 id；null = 这门课在地图上，但没有绑定数据的通关线 */
  gate: string | null;
}

export interface PathBranch {
  id: string;
  name: string;
  desc: string;
  levels: PathLevel[];
  done: number;
  total: number;
  courses: PathCourse[];
}

export interface PathOverview {
  progress: { done: number; total: number; percent: number };
  chapters: PathBranch[];
  current: PathLevel | null;
  today: string;
  course_total: number;
  chart: string;
}

/**
 * 四个分支的徽章。
 *
 * 路径照 life-map 的 subjectBadge 搬过来（书 / 机器人 / 店面 / 对话），
 * 只把写死的十六进制换成分支色变量：--lane 主体与描边、--lane-soft 纸面、
 * --smap-warm 点缀（金）。这样同一套图形换分支就换色，
 * 不用为四个分支各画一份。
 */
const BADGE: Record<string, ReactNode> = {
  // GIR 先修：摊开的书 + 书签
  ch1: (
    <>
      <path fill="var(--lane)" d="M6 12Q16 9 24 15Q32 9 42 12V38Q32 35 24 40Q16 35 6 38Z" />
      <path fill="var(--lane-soft)" d="M9 8Q18 8 24 13Q30 8 39 8V32Q30 32 24 37Q18 32 9 32Z" />
      <path d="M24 13V37M13 16L19 18M13 21L19 23M29 18L34 16M29 23L34 21" />
      <path fill="var(--smap-warm)" d="M31 9V21L34 18L37 20V8Z" />
    </>
  ),
  // 6-3 核心：机器人（编程）
  ch2: (
    <>
      <path d="M24 14V8" />
      <circle fill="var(--smap-warm)" cx="24" cy="7" r="3" />
      <rect x="4" y="21" width="40" height="10" rx="4" fill="var(--lane)" />
      <rect x="8" y="13" width="32" height="25" rx="9" fill="var(--lane-soft)" />
      <rect x="12" y="18" width="24" height="13" rx="6" fill="var(--lane)" />
      <path stroke="var(--lane-soft)" strokeWidth="3" d="M19 23V26M29 23V26" />
      <path d="M22 34H26" />
    </>
  ),
  // 系统主干：一栈一层摞起来的系统
  ch3: (
    <>
      <path fill="var(--lane-soft)" d="M9 20H39V39H9Z" />
      <path fill="var(--lane)" d="M14 26H22V39H14ZM27 26H35V33H27Z" />
      <path fill="var(--smap-warm)" d="M11 10H37L43 19Q43 26 35 22Q29 26 24 22Q18 26 13 22Q5 26 5 19Z" />
      <path fill="var(--lane-soft)" stroke="none" d="M16 11H21L19 21Q17 23 14 21ZM27 11H32L35 21Q32 23 29 21Z" />
      <path d="M6 39H42" />
    </>
  ),
  // 高级选修收口：两个对话气泡 + 一颗心
  ch4: (
    <>
      <path fill="var(--lane)" d="M17 20Q17 15 24 15H38Q43 15 43 22V30Q43 35 37 35V41L29 35H22Q17 35 17 29Z" />
      <path fill="var(--lane-soft)" d="M5 14Q5 8 12 8H27Q34 8 34 14V22Q34 28 27 28H18L10 34V28Q5 28 5 22Z" />
      <path fill="var(--smap-warm)" d="M19 24Q8 16 15 14Q17 13 19 16Q23 11 26 16Q27 19 19 24Z" />
    </>
  ),
};

export function SubjectBadge({ lane }: { lane: string }) {
  return (
    <svg
      className="smap-badge"
      viewBox="0 0 48 48"
      aria-hidden="true"
      stroke="var(--lane)"
      strokeWidth={2.1}
      strokeLinejoin="round"
      strokeLinecap="round"
      fill="none"
    >
      {BADGE[lane] ?? BADGE.ch1}
    </svg>
  );
}

/** 状态词与配色档：passed / current / locked / plan（无数据关卡） */
function stateOf(gate: PathLevel | undefined): { key: string; text: string } {
  if (!gate) return { key: "plan", text: "未设关卡" };
  if (gate.status === "done") return { key: "passed", text: "已通过" };
  if (gate.status === "current") {
    return { key: "current", text: gate.percent > 0 ? `进行中 ${gate.percent}%` : "进行中" };
  }
  return { key: "locked", text: "未开始" };
}

/** 四步轨：四段里的亮几段 = 这一关走到百分之几（没有关卡就全暗） */
function railOn(gate: PathLevel | undefined): number {
  if (!gate) return 0;
  return Math.max(0, Math.min(4, Math.round(gate.percent / 25)));
}

function Station({
  course,
  lane,
  gate,
  isNext,
  onOpen,
}: {
  course: PathCourse;
  lane: string;
  gate: PathLevel | undefined;
  isNext: boolean;
  onOpen: (course: PathCourse) => void;
}) {
  const state = stateOf(gate);
  const on = railOn(gate);
  return (
    <button
      type="button"
      className="smap-station"
      data-lane={lane}
      data-state={isNext ? "current" : state.key}
      onClick={() => onOpen(course)}
      title={`${course.code} ${course.title}`}
    >
      <SubjectBadge lane={lane} />
      <span className="smap-top">
        <span className="smap-code">{course.code}</span>
        <span className="smap-state">{isNext && state.key !== "passed" ? "下一门" : state.text}</span>
      </span>
      <span className="smap-title">{course.title}</span>
      <span className="smap-note">
        {course.note} · {course.units} units
      </span>
      <span className="smap-rail" aria-hidden="true">
        {[0, 1, 2, 3].map((i) => (
          <i key={i} className={i < on ? "is-on" : ""} />
        ))}
      </span>
    </button>
  );
}

export default function StudyMap({ ov }: { ov: PathOverview }) {
  const gateById = useMemo(() => {
    const m = new Map<string, PathLevel>();
    for (const ch of ov.chapters) for (const lv of ch.levels) m.set(lv.id, lv);
    return m;
  }, [ov]);

  // 默认落在「现在这一关」所在的分支：用户一进来就看得到自己该走的那段地图
  const first = ov.current?.chapter ?? ov.chapters[0]?.id ?? "ch1";
  const [tab, setTab] = useState<string>(first);
  const [view, setView] = useState<"cards" | "tree">("cards");
  const [open, setOpen] = useState<PathCourse | null>(null);
  const [collapsed, setCollapsed] = useState<string[]>(
    ov.chapters.filter((ch) => ch.id !== first).map((ch) => ch.id),
  );
  const [stepsOf, setStepsOf] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  const gateOf = (course: PathCourse) => (course.gate ? gateById.get(course.gate) : undefined);
  const currentCourse = ov.current?.course ?? null;

  const toggleBranch = (id: string) =>
    setCollapsed((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));

  const groups = tab === "all" ? ov.chapters : ov.chapters.filter((ch) => ch.id === tab);

  const openCourse = (course: PathCourse) => setOpen(course);

  return (
    <div className="smap">
      <FocusPanel ov={ov} />

      <div className="smap-tools">
        <div className="smap-tabs" role="tablist" aria-label="培养方案分支">
          {ov.chapters.map((ch) => (
            <button
              key={ch.id}
              type="button"
              role="tab"
              className="smap-tab"
              data-lane={ch.id}
              aria-selected={tab === ch.id}
              onClick={() => setTab(ch.id)}
            >
              {ch.name}
              <small>
                {ch.courses.length} 门 · 关卡 {ch.done}/{ch.total}
              </small>
            </button>
          ))}
          <button
            type="button"
            role="tab"
            className="smap-tab"
            aria-selected={tab === "all"}
            onClick={() => setTab("all")}
          >
            全部
            <small>{ov.course_total} 门</small>
          </button>
        </div>
        <div className="smap-views" role="group" aria-label="视图">
          <button type="button" aria-pressed={view === "cards"} onClick={() => setView("cards")}>
            卡片
          </button>
          <button type="button" aria-pressed={view === "tree"} onClick={() => setView("tree")}>
            层级
          </button>
        </div>
      </div>

      {view === "cards" ? (
        groups.map((ch) => (
          <div key={ch.id} className="smap-group">
            {tab === "all" && (
              <div className="smap-group-head" data-lane={ch.id}>
                <h4>{ch.name}</h4>
                <small>
                  {ch.desc} · 关卡 {ch.done}/{ch.total}
                </small>
              </div>
            )}
            <div className="smap-grid">
              {ch.courses.map((course) => (
                <Station
                  key={course.code}
                  course={course}
                  lane={ch.id}
                  gate={gateOf(course)}
                  isNext={currentCourse === course.code}
                  onOpen={openCourse}
                />
              ))}
            </div>
          </div>
        ))
      ) : (
        <div className="smap-tree">
          {ov.chapters.map((ch) => {
            const collapsed_ = collapsed.includes(ch.id);
            return (
              <section key={ch.id} className="smap-branch" data-lane={ch.id}>
                <button
                  type="button"
                  className="smap-branch-head"
                  aria-expanded={!collapsed_}
                  onClick={() => toggleBranch(ch.id)}
                >
                  <SubjectBadge lane={ch.id} />
                  <span className="smap-branch-text">
                    <strong>{ch.name}</strong>
                    <small>{ch.desc}</small>
                  </span>
                  <span className="smap-branch-count">
                    关卡 {ch.done}/{ch.total} · {ch.courses.length} 门
                  </span>
                </button>
                {!collapsed_ && (
                  <ul className="smap-tree-list">
                    {ch.courses.map((course) => {
                      const gate = gateOf(course);
                      const state = stateOf(gate);
                      const opened = stepsOf === course.code;
                      return (
                        <li key={course.code} className="smap-tree-item">
                          <div className="smap-tree-row">
                            <button
                              type="button"
                              className="smap-tree-toggle"
                              aria-expanded={opened}
                              aria-label={`${opened ? "收起" : "展开"} ${course.code} 的四步`}
                              onClick={() => setStepsOf(opened ? null : course.code)}
                            >
                              {opened ? "−" : "+"}
                            </button>
                            <button
                              type="button"
                              className="smap-tree-open"
                              data-state={state.key}
                              onClick={() => openCourse(course)}
                            >
                              <span className="smap-code">{course.code}</span>
                              <span className="smap-title">{course.title}</span>
                              <small>{state.text}</small>
                            </button>
                          </div>
                          {opened && (
                            <ol className="smap-steps">
                              {course.steps.map((step, i) => (
                                <li key={i}>
                                  <b>0{i + 1}</b>
                                  <span>{step}</span>
                                </li>
                              ))}
                            </ol>
                          )}
                        </li>
                      );
                    })}
                  </ul>
                )}
              </section>
            );
          })}
        </div>
      )}

      <p className="smap-foot">
        32 门课按 MIT Course 6-3（2026–27）的学位课程图排，其中 12 门挂了通关线；「未设关卡」的课没有绑数据，只作地图内容。
      </p>

      {open && (
        <CourseSheet
          course={open}
          lane={ov.chapters.find((ch) => ch.courses.some((c) => c.code === open.code))?.id ?? "ch1"}
          gate={gateOf(open)}
          onClose={() => setOpen(null)}
        />
      )}
    </div>
  );
}

/** 顶部聚焦卡：现在该走的那一门（life-map 的 atlas-focus） */
function FocusPanel({ ov }: { ov: PathOverview }) {
  const cur = ov.current;
  const branch = ov.chapters.find((ch) => ch.id === cur?.chapter);
  return (
    <section className="smap-focus" aria-label="当前进度">
      <div className="smap-focus-main">
        <span className="smap-kicker">
          {branch ? `${branch.name} · 关卡 ${branch.done}/${branch.total}` : "培养方案"} · 已过{" "}
          {ov.progress.done}/{ov.progress.total} 关 · {ov.course_total} 门课
        </span>
        <h3>{cur ? cur.name : "12 关全部通过"}</h3>
        <p>
          {cur
            ? `${cur.detail} —— ${cur.desc}`
            : "地图上的课还在，节奏交给每日委托：它会按 6-3 的进度替你排明天的读与做。"}
        </p>
      </div>
      {cur ? (
        <a className="smap-cta" href={cur.action}>
          {cur.action_label}
        </a>
      ) : (
        <a className="smap-cta" href="/delegate">
          去建委托
        </a>
      )}
    </section>
  );
}

/** 一门课的详情：四步学习法 + （若有）这一关凭什么算过 */
function CourseSheet({
  course,
  lane,
  gate,
  onClose,
}: {
  course: PathCourse;
  lane: string;
  gate: PathLevel | undefined;
  onClose: () => void;
}) {
  const state = stateOf(gate);
  return (
    <div className="smap-veil" onClick={onClose}>
      <div
        className="smap-sheet"
        data-lane={lane}
        role="dialog"
        aria-modal="true"
        aria-label={`${course.code} ${course.title}`}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="smap-sheet-head">
          <SubjectBadge lane={lane} />
          <div>
            <span className="smap-kicker">
              {course.code} · {state.text} · {course.units} units
            </span>
            <h3>{course.title}</h3>
          </div>
          <button type="button" className="smap-close" onClick={onClose} aria-label="关闭">
            <CornIcon name="close" className="h-4 w-4" />
          </button>
        </div>

        <p className="smap-sheet-note">
          {course.note} ·{" "}
          <a href={course.catalog} target="_blank" rel="noopener noreferrer">
            MIT Catalog 课程页 ↗
          </a>
        </p>

        {gate ? (
          <div className="smap-block">
            <h4>这一关凭什么算过</h4>
            {gate.checks.map((c) => (
              <div key={c.key} className="smap-check">
                <div className="smap-check-line">
                  <span>{c.label}</span>
                  <span>
                    <em>
                      {c.value} / {c.target} {c.unit}
                    </em>
                  </span>
                </div>
                <div className="smap-check-bar">
                  <i
                    className={c.passed ? "is-pass" : ""}
                    style={{
                      width: `${c.target > 0 ? Math.min(100, Math.max(0, (c.value / c.target) * 100)) : 100}%`,
                    }}
                  />
                </div>
              </div>
            ))}
            <p className="smap-sheet-note">{gate.desc}</p>
          </div>
        ) : (
          <p className="smap-sheet-note">
            这门课还没有绑定数据的通关线：地图上是它的位置，四步照走，进度不用来这里打卡。
          </p>
        )}

        <div className="smap-block">
          <h4>四步学习法</h4>
          <ol className="smap-steps">
            {course.steps.map((step, i) => (
              <li key={i}>
                <b>0{i + 1}</b>
                <span>{step}</span>
              </li>
            ))}
          </ol>
        </div>

        <div className="smap-sheet-foot">
          {gate && (
            <a className="smap-cta" href={gate.action}>
              {gate.action_label}
            </a>
          )}
          <button type="button" className="smap-ghost" onClick={onClose}>
            关闭
          </button>
        </div>
      </div>
    </div>
  );
}
