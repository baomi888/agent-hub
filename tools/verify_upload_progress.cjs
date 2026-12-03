// Run against a local Next server. Only synthetic fixtures and intercepted API requests are used.
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const base = process.env.UPLOAD_TEST_URL || 'http://127.0.0.1:3108';
const output = process.env.UPLOAD_TEST_OUTPUT || '.scratch/upload-browser-output';
fs.mkdirSync(output, { recursive: true });
const files = ['success.txt', 'failure.txt'].map(name => ({ name, mimeType: 'text/plain', buffer: Buffer.from('合成测试文件，不含真实资料。') }));
const errors = [];

async function fixtures(page) {
  const jobs = new Map();
  const requests = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/api/**', async route => {
    const request = route.request();
    const path = new URL(request.url()).pathname.replace(/\/$/, '');
    const json = data => route.fulfill({ json: data });
    if (path === '/api/auth/config') return json({ allow_signup: true });
    if (path === '/api/auth/me') return json({ user: { id: 'upload-test', username: 'tester', nickname: '测试同学', avatar: '' }, quota: {}, is_admin: false });
    if (path === '/api/config/defaults') return json({ chunk_size: 500, chunk_overlap: 50, supported_extensions: ['.txt'], default_agent: 'chat', models: [], tools: [], scenarios: [], skills: [], agents: [], capabilities: {} });
    if (path === '/api/kb') {
      if (request.method() === 'POST') return json({ kb_id: 'upload-fixture', name: '上传测试' });
      return json({ kbs: [{ kb_id: 'upload-fixture', name: '上传测试', chunks: 0, files: [] }] });
    }
    if (path.endsWith('/upload-async')) {
      const body = request.postDataBuffer().toString();
      assert.equal((body.match(/filename="/g) || []).length, 1);
      const name = body.includes('failure.txt') ? 'failure.txt' : 'success.txt';
      requests.push(name);
      jobs.set(name, 0);
      await new Promise(resolve => setTimeout(resolve, 700));
      return json({ job_id: name, run_id: name, kb_id: 'upload-fixture', status: 'queued' });
    }
    if (path.includes('/upload-jobs/')) {
      const name = decodeURIComponent(path.split('/').pop());
      const count = jobs.get(name) || 0;
      jobs.set(name, count + 1);
      const stages = ['queued', 'waiting_lock', 'parsing', 'indexing', 'registering', 'done'];
      const stage = stages[Math.min(count, stages.length - 1)];
      const failed = name === 'failure.txt' && count >= 3;
      return json({ job_id: name, kb_id: 'upload-fixture', status: failed ? 'error' : stage === 'done' ? 'done' : 'processing', stage: failed ? 'error' : stage, chunks: stage === 'done' ? 3 : 0, attempts: 1, topics_status: 'pending', error: failed ? '合成文件解析失败' : null });
    }
    if (path === '/api/sessions') return json({ sessions: [] });
    if (path.includes('/kb/')) return json({ kbs: [], files: [], chunks: 0, proposal: null });
    if (path.includes('unread')) return json({ unread: 0, count: 0 });
    return json({ items: [], notifications: [], posts: [], total: 0 });
  });
  return requests;
}

(async () => {
  const browser = await chromium.launch({ headless: true, ...(process.env.PLAYWRIGHT_CHANNEL ? { channel: process.env.PLAYWRIGHT_CHANNEL } : {}) });
  try {
    for (const entry of ['knowledge', 'workbench']) {
      const context = await browser.newContext({ viewport: { width: 1600, height: 1050 } });
      const page = await context.newPage();
      page.setDefaultTimeout(25000);
      const requests = await fixtures(page);
      await page.goto(base + (entry === 'knowledge' ? '/knowledge' : '/?kb=1'), { waitUntil: 'networkidle' });
      await page.locator('.zs-boot-splash').waitFor({ state: 'hidden' });
      await page.getByRole('button', { name: '跳过', exact: true }).click();
      if (entry === 'workbench') {
        const panel = page.getByRole('complementary', { name: '资料库', exact: true });
        await panel.getByRole('button', { name: '我的文件', exact: true }).click();
        await page.screenshot({ path: `${output}/workbench-open.png`, fullPage: true });
        await panel.getByLabel('资料库名称', { exact: true }).fill('上传测试');
        await panel.locator('input[type=file]').setInputFiles(files);
      } else {
        await page.locator('input[type=file]').first().setInputFiles(files);
      }
      const list = page.getByRole('list', { name: '文件上传进度' });
      await list.waitFor();
      assert.equal(await list.getByRole('progressbar').count(), 2);
      await list.getByText('解析文档并分段', { exact: true }).first().waitFor();
      assert.equal(await list.getByRole('progressbar').first().getAttribute('value'), null, 'processing must be indeterminate');
      await page.screenshot({ path: `${output}/${entry}-processing.png`, fullPage: true });
      await list.getByText('合成文件解析失败', { exact: true }).waitFor();
      await list.getByText(/已入库 · 3 个片段/).waitFor();
      assert.equal(await list.getByRole('progressbar').first().getAttribute('value'), '100');
      assert.deepEqual(requests, ['success.txt', 'failure.txt']);
      await page.screenshot({ path: `${output}/${entry}-results.png`, fullPage: true });
      await page.setViewportSize({ width: 390, height: 844 });
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth > innerWidth + 1);
      assert.equal(overflow, false, entry + ' mobile overflow');
      await context.close();
      console.log(entry + ': per-file progress, processing phases, partial failure and mobile layout passed');
    }
    assert.deepEqual(errors, []);
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
