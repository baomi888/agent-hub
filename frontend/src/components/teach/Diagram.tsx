import type { Lesson, Topic, Values } from "@/lib/teach/lessons";
import MascotLogo from "@/components/chat/MascotLogo";

const draft: Record<Topic, Values> = {
  mean: [2, 60, 6, 80],
  range: [2, 10, 2],
  path: [9, 3, 2, 4, 3],
  probability: [6, 4, 2, 3],
};

function Groups({ values: [m, a, n, b] }: { values: Values }) {
  return (
    <div className="teach-groups">
      {[
        [m, a],
        [n, b],
      ].map(([size, score], index) => (
        <div key={index}>
          <p>
            {index ? "乙班" : "甲班"} · {size} 人
          </p>
          <div className="teach-people" aria-hidden>
            {Array.from({ length: size }, (_, i) => (
              <svg viewBox="0 0 22 28" key={i}>
                <circle cx="11" cy="7.5" r="5.5" />
                <path d="M2 25v-3.5a9 8 0 0 1 18 0V25Z" />
              </svg>
            ))}
          </div>
          <span>
            均分 <strong>{score}</strong>
          </span>
        </div>
      ))}
    </div>
  );
}

function NumberLine({ values: [start, end, step] }: { values: Values }) {
  const dx = 278 / (end - start);
  const count = Math.floor((end - start) / step);
  return (
    <div className="teach-numbers">
      <code>
        range({start}, {end}, {step})
      </code>
      <svg
        viewBox="0 0 320 101"
        role="img"
        aria-label={`起点 ${start}，终点 ${end}，步长 ${step}。虚线标记终点。`}
      >
        <path d="M10 68 H310" stroke="currentColor" opacity=".65" />
        <path d="M299 15 V84" stroke="var(--red-ink)" strokeWidth="1.8" strokeDasharray="3 3" />
        {Array.from({ length: end - start + 1 }, (_, i) => (
          <g key={i} transform={`translate(${21 + i * dx} 68)`}>
            <path d="M0 0v5" stroke="currentColor" />
            <text y="22" textAnchor="middle" fill={start + i === end ? "var(--red-ink)" : "currentColor"}>
              {start + i}
            </text>
          </g>
        ))}
        {Array.from({ length: count }, (_, i) => (
          <path
            key={i}
            d={`M${21 + i * step * dx} 66 q${(step * dx) / 2} -63 ${step * dx} 0`}
            fill="none"
            stroke="var(--info-ink)"
            strokeWidth="2"
          />
        ))}
        <circle cx="21" cy="68" r="4" fill="var(--info-ink)" />
        <text x="299" y="13" fill="var(--red-ink)" textAnchor="end">
          终点
        </text>
      </svg>
      <span>步长 {step}，虚线标记终点</span>
    </div>
  );
}

function MapDiagram({ values: [d, a, b, c, e] }: { values: Values }) {
  const nodes: [string, number, number][] = [
    ["起点", 30, 99],
    ["食堂", 163, 31],
    ["操场", 163, 167],
    ["图书馆", 296, 99],
  ];
  return (
    <svg
      className="teach-map"
      viewBox="0 0 326 198"
      role="img"
      aria-label={`直达 ${d} 分钟，经食堂 ${a} 和 ${b} 分钟，经操场 ${c} 和 ${e} 分钟。`}
    >
      <g fill="none" strokeWidth="2.4" strokeLinecap="round">
        <path d="M30 99 163 31 296 99" stroke="var(--success-ink)" />
        <path d="M30 99 H296" stroke="var(--accent-ink)" />
        <path d="M30 99 163 167 296 99" stroke="var(--info-ink)" />
      </g>
      {nodes.map(([name, x, y]) => (
        <g key={name} transform={`translate(${x} ${y})`}>
          <circle r="25" fill="var(--card-bg)" stroke="currentColor" strokeWidth="1.5" />
          <text y="5" textAnchor="middle" fill="currentColor">
            {name}
          </text>
        </g>
      ))}
      {[
        [d, 163, 99],
        [a, 96, 65],
        [b, 230, 65],
        [c, 96, 133],
        [e, 230, 133],
      ].map(([v, x, y], i) => (
        <g key={i} transform={`translate(${x} ${y})`}>
          <rect
            width="32"
            height="22"
            x="-16"
            y="-11"
            rx="6"
            fill="var(--card-bg)"
            stroke="var(--line-strong)"
          />
          <text y="5" textAnchor="middle" fill="currentColor">
            {v}
          </text>
        </g>
      ))}
    </svg>
  );
}

function Cohort({ values: [a, b, c, d] }: { values: Values }) {
  return (
    <table className="teach-table">
      <caption>答疑与考试情况（人）</caption>
      <thead>
        <tr>
          <th>分组</th>
          <th scope="col">参加答疑</th>
          <th scope="col">未参加</th>
        </tr>
      </thead>
      <tbody>
        <tr>
          <th scope="row">通过</th>
          <td>{a}</td>
          <td>{b}</td>
        </tr>
        <tr>
          <th scope="row">未通过</th>
          <td>{c}</td>
          <td>{d}</td>
        </tr>
      </tbody>
    </table>
  );
}

const diagrams = { mean: Groups, range: NumberLine, path: MapDiagram, probability: Cohort };

export function Board({
  lesson,
  values,
  caption,
  onChange,
  thinking = false,
}: {
  lesson: Lesson;
  values?: Values;
  caption: string;
  onChange?: (v: Values) => void;
  thinking?: boolean;
}) {
  const Diagram = diagrams[lesson.id];
  const v = values ?? draft[lesson.id];
  return (
    <section className="teach-board" aria-label={caption}>
      <div className="teach-says">
        <MascotLogo className="teach-mascot" title="小穗" mood={thinking ? "thinking" : "idle"} />
        <div>
          <span className="teach-kicker">{caption}</span>
          <h3>{lesson.title}</h3>
        </div>
      </div>
      <Diagram values={v} />
      {onChange ? (
        <div className="teach-fields">
          {lesson.fields.map(([name, min, max, step], i) => (
            <label key={name}>
              <span>{name}</span>
              <select
                value={v[i]}
                onChange={(e) => onChange(v.map((old, j) => (i === j ? Number(e.target.value) : old)))}
              >
                {Array.from({ length: (max - min) / step + 1 }, (_, j) => (
                  <option key={j} value={min + j * step}>
                    {min + j * step}
                  </option>
                ))}
              </select>
            </label>
          ))}
        </div>
      ) : !values ? (
        <p className={lesson.id === "range" ? "teach-code" : ""}>{lesson.sketch}</p>
      ) : null}
      {values && lesson.id === "path" && <small>路段标注均为分钟</small>}
    </section>
  );
}
