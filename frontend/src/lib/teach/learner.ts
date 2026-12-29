import type { Lesson, Values } from "./lessons";

export type Probe = { index: number; values: Values; distinct: number; gap: number };

export function correct(lesson: Lesson, values: Values) {
  return lesson.rules[lesson.rules.length - 1].predict(values);
}

export function round(value: number) {
  return Math.round(value * 100) / 100;
}

export function label(value: number, unit: string) {
  return `${round(value)}${unit === "%" ? "" : " "}${unit}`;
}

// 支持全角输入和分数。百分数题 25、25%、1/4 同义，避免手机键盘输不出斜杠。
export function parseAnswer(raw: string, unit: string): number | null {
  const text = raw.normalize("NFKC").trim();
  if (!text || text.length > 24) return null;
  const fraction = /^(\d{1,7})\s*[/÷]\s*(\d{1,7})$/.exec(text);
  if (fraction) {
    const d = Number(fraction[2]);
    return d > 0 ? (Number(fraction[1]) * (unit === "%" ? 100 : 1)) / d : null;
  }
  const decimal = unit === "%" ? text.replace(/\s*%$/, "") : text;
  if (!/^\d{1,7}(\.\d{1,10})?$/.test(decimal)) return null;
  return Number(decimal);
}

export function matches(entered: number, target: number) {
  return Number.isInteger(target) ? entered === target : round(entered) === round(target);
}

export function validValues(lesson: Lesson, values: unknown): values is Values {
  return (
    Array.isArray(values) &&
    values.length === lesson.fields.length &&
    lesson.fields.every(
      ([, min, max, step], i) =>
        Number.isInteger(values[i]) && values[i] >= min && values[i] <= max && (values[i] - min) % step === 0,
    )
  );
}

// 有限假设集上的消除学习。学习器只接收学生提供的输入和标签，不能查询判题函数。
export type Rule = Lesson["rules"][number];
export function learn(rules: readonly Rule[], values: Values, taught: number): Rule[] {
  return rules.filter((rule) => matches(taught, rule.predict(values)));
}

// 优先选择把假设分成最多种预测的输入。并列时让最接近的两种答案也尽量好区分。
export function chooseProbe(rules: readonly Rule[], probes: readonly Values[]): Probe | null {
  let best: Probe | null = null;
  probes.forEach((values, index) => {
    const outcomes = [...new Set(rules.map((r) => round(r.predict(values))))].sort((a, b) => a - b);
    const distinct = outcomes.length;
    if (distinct < 2) return;
    const gap = round(Math.min(...outcomes.slice(1).map((y, i) => y - outcomes[i])));
    if (!best || distinct > best.distinct || (distinct === best.distinct && gap > best.gap)) {
      best = { index, values, distinct, gap };
    }
  });
  return best;
}

export type Evidence = { values: Values; answer: string };
export function ambiguity(lesson: Lesson, values: Values): string | null {
  if (round(lesson.rules[0].predict(values)) === round(correct(lesson, values))) return lesson.collision;
  if (lesson.id === "path" && values[1] + values[2] === values[3] + values[4]) {
    return "两条绕行路线并列最快。再调整一段，给我一个只有一条最快路线的例子。";
  }
  return null;
}

export function teach(lesson: Lesson, example: Evidence) {
  if (!validValues(lesson, example.values) || ambiguity(lesson, example.values)) return null;
  const answer = parseAnswer(example.answer, lesson.unit);
  if (answer === null || !matches(answer, correct(lesson, example.values))) return null;
  const remaining = learn(lesson.rules, example.values, answer);
  const probe = chooseProbe(remaining, lesson.probes);
  if (!probe) return null;
  return { remaining, probe };
}

export function teachAgain(lesson: Lesson, example: Evidence, reply: string) {
  const first = teach(lesson, example);
  const answer = parseAnswer(reply, lesson.unit);
  if (!first || answer === null || !matches(answer, correct(lesson, first.probe.values))) return null;
  const remaining = learn(first.remaining, first.probe.values, answer);
  return remaining.length === 1 ? remaining[0] : null;
}
