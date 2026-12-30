/**
 * 反例教学实验，运行 node scripts/teach-study.mjs。
 * 对比主动追问与在同一题池均匀抽题。遍历全部有限输入，不采集学生数据。
 */
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createRequire } from "node:module";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const dir = mkdtempSync(join(tmpdir(), "teach-study-"));
try {
  execFileSync(
    process.execPath,
    [
      require.resolve("typescript/bin/tsc"),
      "--outDir",
      dir,
      "--target",
      "es2022",
      "--module",
      "commonjs",
      "--skipLibCheck",
      "--strict",
      "src/lib/teach/session.ts",
    ],
    { cwd: fileURLToPath(new URL("..", import.meta.url)), stdio: "inherit" },
  );
  const { LESSONS } = require(join(dir, "lessons.js"));
  const { ambiguity, correct, teach, teachAgain, parseAnswer, round, learn } = require(
    join(dir, "learner.js"),
  );
  const { fresh, submit, transfer, DAY, passed, readBook, due } = require(join(dir, "session.js"));

  // 用逐项计数和求和核对课程公式。此处不能复用课内候选规则计算标签。
  const oracle = {
    mean: ([m, a, n, b]) => {
      const scores = [...Array(m).fill(a), ...Array(n).fill(b)];
      return scores.reduce((v, i) => v + i) / scores.length;
    },
    range: ([start, end, step]) => {
      let count = 0;
      for (let i = start; i < end; i += step) count++;
      return count;
    },
    path: ([direct, a, b, c, d]) => [direct, a + b, c + d].sort((x, y) => x - y)[0],
    probability: ([a, b, c, d]) => {
      const rows = [
        [a, true, true],
        [b, false, true],
        [c, true, false],
        [d, false, false],
      ];
      const passed = rows.filter((r) => r[2]).flatMap(([n, joined]) => Array(n).fill(joined));
      return (100 * passed.filter(Boolean).length) / passed.length;
    },
  };
  function* input(fields, values = []) {
    if (values.length === fields.length) {
      yield values;
      return;
    }
    const [, min, max, step] = fields[values.length];
    for (let i = min; i <= max; i += step) yield* input(fields, [...values, i]);
  }

  const stats = [];
  for (const lesson of Object.values(LESSONS)) {
    const { id, rules, fields, probes } = lesson;
    const solvedByProbe = probes.map(() => 0);
    const truth = oracle[id],
      target = rules.at(-1);
    const row = {
      topic: id,
      inputs: 0,
      coincidence: 0,
      ties: 0,
      examples: 0,
      activeSolved: 0,
      uniformSolved: 0,
      uniformPairs: 0,
    };
    assert.equal(lesson.lines.filter((line) => !line.retry).length, 1);
    assert.ok(ambiguity(lesson, lesson.initial));
    for (const values of input(fields)) {
      row.inputs++;
      const answer = String(round(truth(values)));
      assert.equal(correct(lesson, values), truth(values));
      const first = teach(lesson, { values, answer });
      if (round(rules[0].predict(values)) === Number(answer)) {
        row.coincidence++;
        assert.equal(first, null);
        continue;
      }
      if (id === "path" && values[1] + values[2] === values[3] + values[4]) {
        row.ties++;
        assert.equal(first, null);
        continue;
      }
      row.examples++;
      assert.ok(first);
      assert.equal(first.remaining.length, 2);
      assert.ok(first.remaining.includes(target));
      assert.ok(!first.remaining.includes(rules[0]));
      assert.notDeepEqual(values, first.probe.values);
      assert.equal(teach(lesson, { values, answer: String(Number(answer) + 1) }), null);
      const reply = String(round(truth(first.probe.values)));
      assert.equal(teachAgain(lesson, { values, answer }, reply), target);
      assert.equal(teachAgain(lesson, { values, answer }, String(Number(reply) + 1)), null);
      row.activeSolved++;
      for (const [index, probe] of probes.entries()) {
        const candidates = learn(first.remaining, probe, round(truth(probe)));
        assert.ok(candidates.includes(target));
        row.uniformPairs++;
        if (candidates.length === 1) {
          row.uniformSolved++;
          solvedByProbe[index]++;
        }
      }
    }
    assert.equal(row.inputs, row.coincidence + row.ties + row.examples);
    const f = fresh(lesson);
    // 首次独立解答与隔天任务使用不同情境，不允许重交覆盖首答。
    for (let index = 0; index < lesson.transfer.length; index++) {
      const blank = { ...f, index, phase: "solo" };
      const a = transfer(lesson, blank),
        b = transfer(lesson, blank, true);
      assert.notEqual(a.prompt, b.prompt);
      const first = submit(lesson, blank, { answer: "0", at: 100, confidence: "sure" });
      assert.equal(passed(lesson, first), false);
      assert.equal(due(first), 100 + DAY);
      const next = { answer: String(b.answer), at: 100 + DAY, confidence: "likely" };
      assert.equal(submit(lesson, first, next), first);
      const review = { ...first, phase: "review" };
      assert.equal(submit(lesson, review, { ...next, at: next.at - 1 }), review);
      const done = submit(lesson, review, next);
      assert.equal(passed(lesson, done, true), true);
      assert.equal(passed(lesson, done), false);
    }
    stats.push({ ...row, bestFixed: Math.max(...solvedByProbe) });
  }
  assert.equal(parseAnswer("２／３", "%"), 200 / 3);
  assert.equal(parseAnswer("５０％", "%"), 50);
  for (const value of ["-2", "1/0", "%", "Infinity", "0x10", "1.2.3", "1e2", "2+2", ""])
    assert.equal(parseAnswer(value, "%"), null);
  assert.deepEqual(readBook("{"), { active: "mean", lessons: {} });
  assert.deepEqual(readBook('{"active":"__proto__","lessons":{"mean":{"phase":"solo"}}}'), {
    active: "mean",
    lessons: {},
  });
  console.log(JSON.stringify(stats, null, 2));
} finally {
  rmSync(dir, { recursive: true, force: true });
}
