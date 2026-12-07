import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createRequire } from 'node:module';
import fs from 'node:fs';
import vm from 'node:vm';
import path from 'node:path';

const require = createRequire(import.meta.url);
const ts = require('typescript');
async function standalone(filename) {
  const code = ts.transpileModule(fs.readFileSync(new URL(filename, import.meta.url), 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  return import('data:text/javascript;base64,' + Buffer.from(code).toString('base64'));
}
const { trackUploads, uploadStageText } = await standalone('../src/lib/uploadProgress.ts');
const { uploadRequest } = await standalone('../src/lib/uploadTransport.ts');
function loadApi(globals) {
  const cache = new Map();
  function load(filename) {
    if (cache.has(filename)) return cache.get(filename).exports;
    const module = { exports: {} };
    cache.set(filename, module);
    const code = ts.transpileModule(fs.readFileSync(filename, 'utf8'), {
      compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
    }).outputText;
    vm.runInNewContext(`(function(require,module,exports){${code}\n})`, {
      ...globals, Response, FormData, AbortController, AbortSignal, DOMException, Event, console,
    })((id) => load(path.resolve(path.dirname(filename), id + '.ts')), module, module.exports);
    return module.exports;
  }
  return load(path.resolve('src/lib/api.ts')).api;
}

const files = [new File(['a'], 'a.txt'), new File(['b'], 'b.txt')];
test('stopping the wait aborts the status GET and keeps the accepted task', async () => {
  const controller = new AbortController();
  let markStarted;
  const started = new Promise(resolve => { markStarted = resolve; });
  const api = loadApi({ setTimeout, clearTimeout, fetch: (_path, { signal }) => {
    markStarted();
    return new Promise((_resolve, reject) => {
      signal.addEventListener('abort', () => reject(signal.reason), { once: true });
    });
  } });
  const result = trackUploads({
    async startUpload() { return { job_id: 'accepted' }; },
    pollUploadJob: api.pollUploadJob,
  }, 'kb', [files[0]], 500, 50, () => {}, controller.signal);
  await started;
  controller.abort();
  const { files: [file], pending } = await result;
  assert.equal(file.jobId, 'accepted');
  assert.equal(file.stage, 'unknown');
  assert.equal(pending, 1);
});
test('each file has actual transfer progress and its own backend result', async () => {
  const events = [];
  const client = {
    async startUpload(_id, list, _size, _overlap, progress) {
      assert.equal(list.length, 1);
      progress(35); progress(100);
      return { job_id: list[0].name };
    },
    async pollUploadJob(id, progress) {
      progress({ status: 'processing', stage: 'parsing', attempts: 1 });
      return { chunks: id === 'a.txt' ? 3 : 0, error: id === 'b.txt' ? '解析失败' : null };
    },
  };
  const result = await trackUploads(client, 'kb', files, 500, 50, rows => events.push(rows));
  assert.deepEqual(result.files.map(r => r.stage), ['done', 'error']);
  assert.equal(result.chunks, 3);
  assert.ok(events.some(rows => rows[0].stage === 'uploading' && rows[0].percent === 35));
  assert.ok(events.some(rows => rows[0].stage === 'receiving'));
  assert.ok(events.some(rows => rows[0].stage === 'parsing'));
  assert.ok(events.every(rows => rows[0].id !== rows[1].id));
});
test('polling interruption is uncertain and preserves accepted job identity', async () => {
  const result = await trackUploads({
    async startUpload() { return { job_id: 'accepted' }; },
    async pollUploadJob(_id, update) {
      update({ status: 'processing', stage: 'retrying', attempts: 2 });
      throw new Error('断网');
    },
  }, 'kb', [files[0]], 500, 50, () => {});
  assert.equal(result.files[0].stage, 'unknown');
  assert.equal(result.files[0].jobId, 'accepted');
  assert.equal(result.pending, 1);
  assert.match(uploadStageText(result.files[0]), /状态待确认/);
});
test('same name submissions wait for earlier job before overwriting its source', async () => {
  const log = [];
  let finish;
  const run = trackUploads({
    async startUpload() { log.push('start'); return { job_id: String(log.length) }; },
    async pollUploadJob() {
      if (log.length === 1) await new Promise(resolve => { finish = resolve; });
      log.push('done'); return { chunks: 1, error: null };
    },
  }, 'kb', [files[0], files[0]], 500, 50, () => {});
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(log, ['start']);
  finish(); await run;
  assert.deepEqual(log, ['start', 'done', 'start', 'done']);
});
test('an uncertain submission blocks later files targeting the same normalized source', async () => {
  for (const names of [
    ['notes..txt', 'notes_txt.txt'],
    ['.notes..txt', '.notes_txt.txt'],
    ['same.txt', 'same.txt'],
    ['a'.repeat(80) + 'one.txt', 'a'.repeat(80) + 'two.txt'],
  ]) {
    let calls = 0;
    const result = await trackUploads({
      async startUpload() { calls++; throw new Error('response lost after acceptance'); },
      async pollUploadJob() { throw new Error('not reached'); },
    }, 'kb', names.map(name => new File(['test'], name)), 500, 50, () => {});
    assert.equal(calls, 1, names.join(' / '));
    assert.deepEqual(result.files.map(row => row.stage), ['unknown', 'error']);
  }
});
test('explicit rate limits retry after the server delay without treating daily quota as retryable', async () => {
  const originalTimeout = globalThis.setTimeout;
  const delays = [];
  let requests = 0;
  globalThis.setTimeout = (fn, ms) => { delays.push(ms); return originalTimeout(fn, 0); };
  try {
    const result = await trackUploads({
      async startUpload() {
        requests++;
        if (requests === 1) throw Object.assign(new Error('稍后重试'), { status: 429, retryAfter: 2 });
        return { job_id: 'accepted' };
      },
      async pollUploadJob() { return { chunks: 3, error: null }; },
    }, 'kb', [files[0]], 500, 50, () => {});
    assert.equal(requests, 2);
    assert.deepEqual(delays, [2000]);
    assert.equal(result.succeeded, 1);
    requests = 0;
    const quota = await trackUploads({
      async startUpload() { requests++; throw Object.assign(new Error('今日额度已用完'), { status: 429 }); },
      async pollUploadJob() { throw new Error('not accepted'); },
    }, 'kb', [files[0]], 500, 50, () => {});
    assert.equal(requests, 1);
    assert.equal(quota.failed, 1);
  } finally { globalThis.setTimeout = originalTimeout; }
});
test('upload transport uses credentials, real progress, and awaits server acceptance', async () => {
  const previous = globalThis.XMLHttpRequest;
  let xhr;
  class FakeXHR {
    upload = {};
    status = 202;
    responseText = '{"job_id":"accepted"}';
    open(method, url) { assert.equal(method, 'POST'); this.url = url; }
    send(body) { assert.ok(body instanceof FormData); xhr = this; }
  }
  globalThis.XMLHttpRequest = FakeXHR;
  try {
    const progress = [];
    let resolved = false;
    const promise = uploadRequest('/upload', files, p => progress.push(p)).then(r => { resolved = true; return r; });
    assert.equal(xhr.withCredentials, true);
    xhr.upload.onprogress({ lengthComputable: true, loaded: 4, total: 10 });
    xhr.upload.onload();
    await Promise.resolve();
    assert.equal(resolved, false);
    assert.deepEqual(progress, [40, 100]);
    xhr.onload();
    assert.deepEqual(await promise, { job_id: 'accepted' });
  } finally { globalThis.XMLHttpRequest = previous; }
});
test('poll immediately publishes retry and successful terminal states', async () => {
  let requests = 0;
  const updates = [];
  const timers = [];
  const api = loadApi({
    Date, clearTimeout() {},
    setTimeout(fn, ms) { if (ms === 1500) timers.push(fn); return 1; },
    async fetch() {
      requests++;
      return new Response(JSON.stringify({ status: requests === 1 ? 'processing' : 'done', stage: requests === 1 ? 'retrying' : 'done', chunks: 8, attempts: 2 }));
    },
  });
  const done = api.pollUploadJob('job', job => updates.push(job.stage));
  assert.equal(requests, 1, 'first GET must not wait 1.5 seconds');
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(updates, ['retrying']);
  assert.equal(timers.length, 1);
  await timers.shift()();
  assert.equal((await done).chunks, 8);
  assert.deepEqual(updates, ['retrying', 'done']);
});
test('server rejection retains Chinese detail and broadcasts expired authentication', async () => {
  const previous = globalThis.XMLHttpRequest;
  let xhr;
  class FakeXHR {
    upload = {};
    status = 401;
    responseText = '{"detail":"not authenticated"}';
    open() {}
    send() { xhr = this; }
  }
  globalThis.XMLHttpRequest = FakeXHR;
  try {
    const events = [];
    const api = loadApi({ XMLHttpRequest: FakeXHR, window: { dispatchEvent(event) { events.push(event.type); } } });
    const request = api.startUpload('kb', files);
    const rejected = assert.rejects(request, error => error.status === 401 && error.message.includes('未登录'));
    await xhr.onload();
    await rejected;
    assert.deepEqual(events, ['baomi:unauthorized']);
    const limited = api.startUpload('kb', files);
    xhr.status = 429;
    xhr.responseText = '{"detail":"请求过于频繁","retry_after":3}';
    const limitError = assert.rejects(limited, error => error.status === 429 && error.retryAfter === 3);
    await xhr.onload();
    await limitError;
  } finally { globalThis.XMLHttpRequest = previous; }
});
