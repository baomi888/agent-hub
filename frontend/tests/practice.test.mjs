import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import { createRequire } from 'node:module';
const require = createRequire(import.meta.url);
const ts = require('typescript');
const file = new URL('../src/lib/practice.ts', import.meta.url);
const exports = {};
if (fs.existsSync(file)) vm.runInNewContext(ts.transpileModule(fs.readFileSync(file, 'utf8'), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText, { exports });
const attempt = (version, extra = {}) => ({ attempt_id: 'a', question_id: 'q', revision: 1,
  answer: 'loads', correct: true, example_answer: '', review_status: 'idle', review_version: version,
  review: null, review_message_id: null, ...extra });
const part = (attempts = []) => ({ type: 'practice', part_id: 'p', artifact_id: 'art', revision: 1,
  title: '练习', introduction: '', questions: [{ question_id: 'q', kind: 'fill_blank',
    prompt: '函数', options: [], rule: { answers: ['loads'], case_sensitive: true }, attempts }] });

test('rule checking trims and respects case while short answers stay ungraded', () => {
  assert.equal(typeof exports.checkPracticeAnswer, 'function');
  const q = part().questions[0];
  assert.equal(exports.checkPracticeAnswer(q, ' loads '), true);
  assert.equal(exports.checkPracticeAnswer(q, 'LOADS'), false);
  assert.equal(exports.checkPracticeAnswer({ ...q, rule: { ...q.rule, case_sensitive: false } }, 'LOADS'), true);
  assert.equal(exports.checkPracticeAnswer({ ...q, kind: 'short_answer', rule: null }, 'x'), null);
  assert.equal(exports.checkPracticeAnswer({ ...q, kind: 'single_choice', rule: { answers: ['A'], case_sensitive: false } }, 'a'), false);
  assert.equal(exports.checkPracticeAnswer({ ...q, rule: { answers: ['straße'], case_sensitive: false } }, 'STRASSE'), true);
});
test('duplicate part frames preserve newer receipts and merge attempts by stable ID', () => {
  assert.equal(typeof exports.mergePracticeParts, 'function');
  const done = attempt(2, { review_status: 'done', review: { verdict: 'correct', feedback: '好', reference_answer: 'loads' } });
  const merged = exports.mergePracticeParts([part([done])], [part([attempt(1)])]);
  assert.equal(merged.length, 1);
  assert.equal(merged[0].questions[0].attempts.length, 1);
  assert.equal(merged[0].questions[0].attempts[0].review_status, 'done');
});
test('receipt updates target the matching artifact and never regress review_version', () => {
  assert.equal(typeof exports.applyPracticeAttempt, 'function');
  let parts = exports.applyPracticeAttempt([part()], 'art', attempt(3, { review_status: 'done' }));
  parts = exports.applyPracticeAttempt(parts, 'art', attempt(2, { review_status: 'running' }));
  assert.equal(parts[0].questions[0].attempts[0].review_status, 'done');
  assert.equal(exports.applyPracticeAttempt(parts, 'other', attempt(4))[0].questions[0].attempts[0].review_version, 3);
});
test('unchanged submission retries reuse attempt ID and edited answers get a new one', () => {
  assert.equal(typeof exports.practiceSubmission, 'function');
  const one = exports.practiceSubmission(undefined, 'q', 1, 'loads', () => 'a');
  const retry = exports.practiceSubmission(one, 'q', 1, 'loads', () => 'b');
  const edited = exports.practiceSubmission(one, 'q', 1, 'load', () => 'b');
  assert.equal(retry.attempt_id, 'a');
  assert.equal(edited.attempt_id, 'b');
});
test('message identity replay keeps one bubble with complete parts and receipts', () => {
  assert.equal(typeof exports.mergePracticeMessageIdentity, 'function');
  const messages = [{ id: 'saved', role: 'assistant', dbId: 7, content: '评阅', parts: [part([attempt(3)])] },
    { id: 'temp', role: 'assistant', content: '', streaming: true }];
  const result = exports.mergePracticeMessageIdentity(messages, 'temp', 7);
  assert.equal(result.length, 1);
  assert.equal(result[0].id, 'temp');
  assert.equal(result[0].content, '评阅');
  assert.equal(result[0].parts[0].questions[0].attempts[0].review_version, 3);
});

test('replaying both identities keeps their original place in conversation history', () => {
  let messages = [{ id: 'u', role: 'user', dbId: 6, content: '帮我检查答案' },
    { id: 'a', role: 'assistant', dbId: 7, content: '评阅' },
    { id: 'later', role: 'user', dbId: 8, content: '后续问题' },
    { id: 'ut', role: 'user', content: '帮我检查答案' },
    { id: 'at', role: 'assistant', content: '', streaming: true }];
  messages = exports.mergePracticeMessageIdentity(messages, 'ut', 6);
  messages = exports.mergePracticeMessageIdentity(messages, 'at', 7);
  assert.deepEqual(Array.from(messages, (m) => m.id), ['ut', 'at', 'later']);
  assert.equal(messages[1].content, '评阅');
});

test('students can reach their mistake book from desktop and mobile navigation', () => {
  const nav = {};
  const source = fs.readFileSync(new URL('../src/lib/nav.ts', import.meta.url), 'utf8');
  vm.runInNewContext(ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText, { exports: nav });
  for (const menu of [nav.railMore(false, false), nav.railMore(false, true), nav.mobileMoreNav(false)]) {
    const entries = menu.filter(item => item.href === '/mistakes');
    assert.equal(entries.length, 1);
    assert.equal(entries[0].label, '我的错题');
  }
});
