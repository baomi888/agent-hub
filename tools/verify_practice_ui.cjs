/* Real PracticeCard + API/SSE wrappers, local HTTP fixtures; no model/vector service.
 * Optional deps: npm install --prefix .scratch/practice-ui-deps --no-save esbuild playwright
 * node tools/verify_practice_ui.cjs
 * PRACTICE_UI_DEPS may point to a separate node_modules directory.
 */
const fs = require("node:fs");
const path = require("node:path");
const http = require("node:http");
const assert = require("node:assert/strict");
const { createRequire } = require("node:module");
const root = path.resolve(__dirname, "..");
const frontend = path.join(root, "frontend");
const deps = createRequire(path.join(process.env.PRACTICE_UI_DEPS || path.join(root, ".scratch/practice-ui-deps/node_modules"), "package.json"));
const esbuild = deps("esbuild");
const { chromium } = deps("playwright");
const frontendRequire = createRequire(path.join(frontend, "package.json"));
const fixture = () => ({ type: "practice", part_id: "part-1", artifact_id: "art-1", revision: 1,
  title: "JSON 自测", introduction: "回顾刚才的对话，写下你的答案。", questions: [
    { question_id: "q1", kind: "fill_blank", prompt: "json.___ 解析字符串", options: [], rule: { answers: ["loads"], case_sensitive: true }, attempts: [] },
    { question_id: "q2", kind: "single_choice", prompt: "哪一个函数接收字符串？", options: [{ id: "A", text: "loads" }, { id: "B", text: "load" }], rule: { answers: ["A"], case_sensitive: false }, attempts: [] },
    { question_id: "q3", kind: "short_answer", prompt: "说明区别。<img src=x onerror=alert(1)>", options: [], rule: null, attempts: [] },
  ] });

async function main() {
  const entry = `import React,{useState} from 'react';
    import {createRoot} from 'react-dom/client';
    import PracticeCard from './src/components/chat/PracticeCard';
    import {applyPracticeAttempt} from './src/lib/practice';
    import {streamChat} from './src/lib/sse';
    async function boot(){ const fixture=await fetch('/fixture').then(r=>r.json());
      function App(){const [part,setPart]=useState(fixture.part);const [disabled,setDisabled]=useState(false);
        const accept=(artifact,attempt)=>setPart(p=>applyPracticeAttempt([p],artifact,attempt)[0]);
        return <main style={{maxWidth:760,margin:'auto',padding:16}}><PracticeCard sessionId="session-1" part={part} kbs={fixture.kbs}
          disabled={disabled} onAttempt={accept} onReview={async(artifact,attempt)=>{setDisabled(true);try{
            for await(const event of streamChat({sid:'session-1',question:'帮我检查答案',practice_review:{artifact_id:artifact,attempt_id:attempt}})){
              if(event.event==='practice_reviewed')accept(event.data.artifact_id,event.data.attempt);
            }
          }catch{}finally{setDisabled(false)}}}/></main>};createRoot(document.getElementById('root')).render(<App/>)}boot();`;
  const bundle = await esbuild.build({ stdin: { contents: entry, resolveDir: frontend, sourcefile: "practice-ui.tsx", loader: "tsx" },
    bundle: true, write: false, platform: "browser", jsx: "automatic", define: { "process.env.NODE_ENV": '"development"' },
    alias: { "@": path.join(frontend, "src") }, plugins: [{ name: "next-link-fixture", setup(build) {
      build.onResolve({ filter: /^next\/link$/ }, () => ({ path: "link", namespace: "fixture" }));
      build.onLoad({ filter: /.*/, namespace: "fixture" }, () => ({ contents: "import React from 'react';export default function Link(p){return React.createElement('a',p,p.children)}", resolveDir: frontend }));
    } }], logLevel: "silent" });
  const css = await frontendRequire("postcss")([frontendRequire("@tailwindcss/postcss")({ base: frontend })]).process(
    `@import "tailwindcss";@import "./src/app/styles/tokens.css";@source "./src/components/chat/PracticeCard.tsx";body{margin:0;background:var(--paper);color:var(--ink);font-family:Arial,sans-serif}*{box-sizing:border-box}`,
    { from: path.join(frontend, "practice-ui.css") });
  let part = fixture();
  const calls = { saves: [], exports: [], reviews: [], receipts: 0 };
  let failSave = true, failExport = true, stale = false, noKbs = false;
  const attemptOf = (id) => part.questions.flatMap(q => q.attempts).find(a => a.attempt_id === id);
  const finish = (attempt) => Object.assign(attempt, { review_status: "done", review_version: 3,
    review: { verdict: "partial", feedback: "已说明字符串，还要补充文件对象。", reference_answer: "loads 解析字符串，load 读取文件对象。" }, review_message_id: 22 });
  const json = (res, value, status = 200) => { res.writeHead(status, { "Content-Type": "application/json" }); res.end(JSON.stringify(value)); };
  const server = http.createServer(async (req, res) => {
    try {
      const url = new URL(req.url, "http://localhost");
      let raw = ""; for await (const chunk of req) raw += chunk;
      const body = raw ? JSON.parse(raw) : {};
      if (url.pathname === "/bundle.js") { res.setHeader("Content-Type", "text/javascript"); return res.end(bundle.outputFiles[0].text); }
      if (url.pathname === "/style.css") { res.setHeader("Content-Type", "text/css"); return res.end(css.css); }
      if (url.pathname === "/fixture") return json(res, { part, kbs: noKbs ? [] : [{ kb_id: "mine", name: "我的学习库", chunks: 0, files: [] }] });
      if (url.pathname === "/test/complete") { part.questions.flatMap(q => q.attempts).filter(a => a.review_status === "running").forEach(finish); return json(res, {}); }
      if (url.pathname === "/test/stale") { stale = true; return json(res, {}); }
      if (url.pathname === "/test/no-kbs") { noKbs = true; return json(res, {}); }
      if (url.pathname.endsWith("/attempts") && req.method === "POST") {
        calls.saves.push(body);
        if (failSave) { failSave = false; return json(res, { detail: "保存暂时失败，请重试" }, 503); }
        const question = part.questions.find(q => q.question_id === body.question_id);
        let attempt = attemptOf(body.attempt_id);
        if (!attempt) {
          attempt = { ...body, correct: question.kind === "short_answer" ? null : question.rule.answers.includes(body.answer.trim()),
            example_answer: "json.loads 接收字符串。", review_status: "idle", review_version: 0, review: null, review_message_id: null };
          question.attempts.push(attempt);
        }
        return json(res, attempt);
      }
      if (url.pathname.endsWith("/export")) {
        calls.exports.push(body);
        if (failExport) { failExport = false; return json(res, { detail: "存库失败，尚未询问 AI" }, 500); }
        return json(res, { artifact_id: "art-1", attempt_id: body.attempt_id, kb_id: body.kb_id });
      }
      if (url.pathname === "/api/chat/stream") {
        calls.reviews.push(body);
        const attempt = attemptOf(body.practice_review.attempt_id);
        res.writeHead(200, { "Content-Type": "text/event-stream" });
        res.write(`event: message_start\ndata: {"message_id":22,"user_message_id":21}\n\n`);
        if (attempt.question_id === "q1") {
          finish(attempt);
          // The server committed a review, but the response is lost before its receipt frame.
          return setTimeout(() => res.destroy(), 20);
        }
        Object.assign(attempt, { review_status: "running", review_version: 1 });
        res.end(`event: practice_reviewed\ndata: ${JSON.stringify({ artifact_id: "art-1", attempt, message_id: 10 })}\n\n`);
        return;
      }
      if (url.pathname.includes("/attempts/") && req.method === "GET") {
        calls.receipts++;
        const attempt = attemptOf(decodeURIComponent(url.pathname.split("/").at(-1)));
        return json(res, stale ? { ...attempt, review_status: "running", review_version: 1, review: null } : attempt);
      }
      res.setHeader("Content-Type", "text/html");
      res.end('<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><link rel="stylesheet" href="/style.css"></head><body><div id="root"></div><script src="/bundle.js"></script></body></html>');
    } catch (error) { json(res, { detail: error.message }, 500); }
  });
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  const origin = `http://127.0.0.1:${server.address().port}`;
  let browser;
  try {
    browser = await chromium.launch({ headless: true, ...(process.env.PRACTICE_BROWSER_EXECUTABLE ? { executablePath: process.env.PRACTICE_BROWSER_EXECUTABLE } : {}) });
    const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
    const errors = []; page.on("pageerror", e => errors.push(e.message));
    await page.goto(origin); await page.waitForLoadState("networkidle");
    await page.getByRole("heading", { name: "JSON 自测" }).waitFor();
    const question = (n) => page.getByRole("region", { name: `第 ${n} 题`, exact: true });
    const q1 = question(1), q2 = question(2), q3 = question(3);
    await q1.getByRole("textbox").fill("loads");
    assert.match(await q1.innerText(), /本地检查：正确 · 尚未保存/);
    await q1.getByRole("button", { name: "确认并保存答案" }).click();
    await q1.getByRole("alert").waitFor();
    await q1.getByRole("button", { name: "确认并保存答案" }).click();
    await q1.getByText("已保存", { exact: true }).waitFor();
    assert.equal(calls.saves[0].attempt_id, calls.saves[1].attempt_id);
    await q1.getByRole("textbox").fill("load");
    await q1.getByRole("button", { name: "确认并保存答案" }).click();
    await q1.getByText(/已保存作答 2 次/).waitFor();
    assert.notEqual(calls.saves[1].attempt_id, calls.saves[2].attempt_id);
    await q2.getByRole("radio", { name: "A. loads", exact: true }).check();
    await q2.getByRole("button", { name: "确认并保存答案" }).click();
    await q2.getByText("已保存", { exact: true }).waitFor();
    await q3.getByRole("textbox").fill("loads 用字符串，load 用文件。");
    await q3.getByRole("button", { name: "确认答案并查看示例" }).click();
    await q3.getByText(/尚未作规则评分/).waitFor();
    assert.equal(calls.reviews.length, 0);
    assert.equal(await q3.locator("img").count(), 0);
    await q3.getByRole("combobox").selectOption("mine");
    await q3.getByRole("button", { name: "存入知识库并询问", exact: true }).click();
    await q3.getByRole("alert").waitFor();
    assert.equal(calls.reviews.length, 0);
    await q3.getByRole("button", { name: "存入知识库并询问", exact: true }).click();
    await q3.getByText("AI 正在评阅，可刷新结果。").waitFor();
    assert.equal(await q3.getByRole("button", { name: "存入知识库并询问", exact: true }).isDisabled(), true);
    assert.equal(calls.exports.at(-1).kb_id, "mine");
    await page.request.get(origin + "/test/complete");
    await q3.getByRole("button", { name: "刷新评阅结果" }).click();
    await q3.getByText("部分正确", { exact: true }).waitFor();
    const reviewCount = calls.reviews.length;
    await q1.getByRole("combobox").selectOption("mine");
    await q1.getByRole("button", { name: "存入知识库并询问", exact: true }).click();
    await q1.getByText("部分正确", { exact: true }).waitFor();
    assert.equal(calls.reviews.length, reviewCount + 1);
    await page.request.get(origin + "/test/stale");
    await q1.getByRole("button", { name: "刷新评阅结果" }).click();
    await page.waitForLoadState("networkidle");
    assert.equal(await q1.getByText("部分正确", { exact: true }).count(), 1);
    const modelCount = calls.reviews.length;
    await page.reload(); await page.waitForLoadState("networkidle");
    assert.equal(await q1.getByRole("textbox").inputValue(), "load");
    await q3.getByText("部分正确", { exact: true }).waitFor();
    assert.equal(calls.reviews.length, modelCount);
    const output = process.env.PRACTICE_UI_OUTPUT || path.join(root, ".scratch/practice-ui");
    fs.mkdirSync(output, { recursive: true });
    await page.screenshot({ path: path.join(output, "desktop.png"), fullPage: true });
    await page.setViewportSize({ width: 390, height: 844 });
    await page.screenshot({ path: path.join(output, "mobile.png"), fullPage: true });
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false, "mobile horizontal overflow");
    await page.request.get(origin + "/test/no-kbs");
    await page.reload(); await page.waitForLoadState("networkidle");
    await q3.getByRole("link", { name: "先去创建知识库" }).waitFor();
    assert.equal(await q3.getByRole("combobox").count(), 0);
    assert.deepEqual(errors, []);
    console.log(JSON.stringify({ result: "passed", scope: "real PracticeCard/API/SSE with local HTTP fixtures", saves: calls.saves.length,
      exports: calls.exports.length, reviews: calls.reviews.length, receiptReads: calls.receipts, pageErrors: errors.length,
      viewports: [1280, 390], screenshots: output }));
  } finally {
    if (browser) await browser.close();
    await new Promise(resolve => server.close(resolve));
  }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
