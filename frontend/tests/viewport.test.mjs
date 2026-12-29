import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";
import ts from "typescript";

const file = new URL("../src/components/console/ViewportOcclusion.tsx", import.meta.url);
const { outputText } = ts.transpileModule(readFileSync(file, "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
});

function mount(installed, viewport = true, isChat = true, android = false, shell = false, mode = installed ? "standalone" : "browser") {
  let writes = 0;
  const vars = new Map();
  const root = { dataset: {}, style: {
    setProperty: (key, value) => { writes++; vars.set(key, value); },
    removeProperty: key => vars.delete(key),
  }};
  const meta = { content: "width=device-width, initial-scale=1, viewport-fit=cover" };
  const document = Object.assign(new EventTarget(), {
    documentElement: root, querySelector: () => meta,
    createElement: () => ({ style: {}, remove() {} }), body: { appendChild() {} },
  });
  const vv = Object.assign(new EventTarget(), { height: 800, offsetTop: 0, scale: 1 });
  let frame, cleanup;
  const window = Object.assign(new EventTarget(), {
    matchMedia: query => ({ matches: query === `(display-mode: ${mode})` }), __zhisuiApp: shell,
    innerHeight: 800, innerWidth: 390, visualViewport: viewport ? vv : null,
    requestAnimationFrame(fn) { frame = fn; return 1; },
    cancelAnimationFrame() { frame = undefined; },
  });
  const exports = {};
  runInNewContext(outputText, { navigator: { userAgent: android ? "Android" : "iPhone" }, getComputedStyle: () => ({ paddingBottom: "0px" }), window, document, exports,
    require: name => name === "react"
      ? { useEffect: fn => { cleanup = fn(); } }
      : { isInstalled: () => installed },
  });
  exports.default({ isChat });
  function fire(target, event) {
    target.dispatchEvent(new Event(event));
    assert.ok(frame);
    const run = frame;
    frame = undefined;
    run();
  }
  function focus(list = null) {
    document.activeElement = { closest: () => ({ querySelector: () => list }), matches: s => s === "textarea.composer-input" };
    fire(document, "focusin");
  }
  return { meta, window, document, vv, root, vars, focus, fire, cleanup, writes: () => writes };
}

for (const installed of [false, true]) {
  test(`chat keyboard, pan and dismissal (installed=${installed})`, () => {
    const { vv, root, vars, focus, fire, cleanup } = mount(installed);
    vv.height = 750;
    fire(vv, "resize");
    assert.equal(vars.get("--vv-occlusion"), installed ? "0px" : "50px");
    focus();
    assert.equal(root.dataset.chatKeyboard, undefined);
    vv.height = 460;
    fire(vv, "resize");
    assert.equal(root.dataset.chatKeyboard, "open");
    assert.equal(vars.get("--chat-visible-height"), "460px");
    vv.offsetTop = 260;
    fire(vv, "scroll");
    assert.equal(vars.get("--chat-visible-top"), "260px");
    assert.equal(vars.get("--chat-visible-height"), "460px");
    assert.equal(vars.get("--vv-occlusion"), "0px");
    vv.height = 800;
    vv.offsetTop = 0;
    fire(vv, "resize");
    assert.equal(root.dataset.chatKeyboard, undefined);
    assert.equal(vars.has("--chat-visible-height"), false);
    cleanup();
    assert.equal(vars.size, 0);
  });
}

test("resizing WebView without visualViewport uses current height once", () => {
  const { window, document, vars, focus, fire, cleanup } = mount(true, false);
  focus();
  window.innerHeight = 480;
  fire(window, "resize");
  assert.equal(vars.get("--chat-visible-height"), "480px");
  document.activeElement = null;
  fire(document, "focusout");
  assert.equal(vars.get("--chat-visible-height"), "480px");
  window.innerHeight = 800;
  fire(window, "resize");
  assert.equal(vars.has("--chat-visible-height"), false);
  cleanup();
});

test("ignore unrelated focus and pinch zoom", () => {
  const { vv, root, focus, fire, cleanup } = mount(false);
  vv.height = 400;
  fire(vv, "resize");
  assert.equal(root.dataset.chatKeyboard, undefined);
  vv.scale = 2;
  focus();
  assert.equal(root.dataset.chatKeyboard, undefined);
  cleanup();
});

test("only follow messages when already at the bottom", () => {
  for (const position of [100, 500]) {
    const { vv, focus, fire, cleanup } = mount(false);
    const list = { scrollHeight: 1000, clientHeight: 500, scrollTop: position, querySelector: () => null };
    focus(list);
    vv.height = 480;
    fire(vv, "resize");
    assert.equal(list.scrollTop, position === 500 ? 1000 : 100);
    cleanup();
  }
});

test("blur before visual viewport recovers does not jump the composer", () => {
  const { document, vv, root, vars, focus, fire, cleanup } = mount(false);
  focus();
  vv.height = 450;
  fire(vv, "resize");
  document.activeElement = null;
  fire(document, "focusout");
  assert.equal(root.dataset.chatKeyboard, "open");
  assert.equal(vars.get("--chat-visible-height"), "450px");
  vv.height = 800;
  fire(vv, "resize");
  assert.equal(root.dataset.chatKeyboard, undefined);
  assert.equal(vars.has("--chat-visible-top"), false);
  cleanup();
});

test("unchanged viewport events do not rewrite CSS variables", () => {
  const { vv, focus, fire, writes, cleanup } = mount(false);
  focus();
  vv.height = 450;
  fire(vv, "resize");
  const count = writes();
  fire(vv, "scroll");
  assert.equal(writes(), count);
  vv.offsetTop = 10;
  fire(vv, "scroll");
  assert.equal(writes(), count + 1);
  cleanup();
});

test("other routes never activate chat keyboard layout", () => {
  const { vv, root, focus, fire, cleanup } = mount(false, true, false);
  focus();
  vv.height = 400;
  fire(vv, "resize");
  assert.equal(root.dataset.chatKeyboard, undefined);
  cleanup();
});

test("rotation resets the layout baseline", () => {
  const { window, vv, root, focus, fire, cleanup } = mount(true);
  focus();
  window.innerWidth = 800;
  window.innerHeight = vv.height = 390;
  fire(window, "orientationchange");
  assert.equal(root.dataset.chatKeyboard, undefined);
  vv.height = 190;
  fire(vv, "resize");
  assert.equal(root.dataset.chatKeyboard, "open");
  cleanup();
});

test("keyboard resize does not override streaming answer scroll anchoring", () => {
  const { vv, focus, fire, cleanup } = mount(false);
  const list = { scrollHeight: 1000, clientHeight: 500, scrollTop: 500, querySelector: () => ({}) };
  focus(list);
  vv.height = 480;
  fire(vv, "resize");
  assert.equal(list.scrollTop, 500);
  cleanup();
});

test("Android PWA keeps the smaller viewport during staggered IME events", () => {
  const { meta, window, vv, vars, root, focus, fire, cleanup } = mount(true, true, true, true);
  assert.match(meta.content, /viewport-fit=cover, interactive-widget=resizes-content$/);
  focus();
  window.innerHeight = 460;
  fire(window, "resize");
  assert.equal(vars.get("--chat-visible-height"), "460px");
  vv.height = 440;
  fire(vv, "resize");
  assert.equal(vars.get("--chat-visible-height"), "440px");
  window.innerHeight = 800;
  fire(window, "resize");
  assert.equal(root.dataset.chatKeyboard, "open");
  vv.height = 800;
  fire(vv, "resize");
  assert.equal(root.dataset.chatKeyboard, undefined);
  cleanup();
  assert.equal(meta.content, "width=device-width, initial-scale=1, viewport-fit=cover");
});

test("Android browser, native shell and non-chat routes keep their viewport policy", () => {
  for (const args of [[false,true,true,true], [true,true,true,true,true], [true,true,false,true]]) {
    const { meta, cleanup } = mount(...args);
    assert.doesNotMatch(meta.content, /interactive-widget/);
    cleanup();
  }
});

test("Android minimal-ui launch uses the same keyboard policy as standalone", () => {
  const { meta, window, vars, focus, fire, cleanup } = mount(false, true, true, true, false, "minimal-ui");
  assert.match(meta.content, /interactive-widget=resizes-content/);
  focus();
  window.innerHeight = 460;
  fire(window, "resize");
  assert.equal(vars.get("--chat-visible-height"), "460px");
  cleanup();
  assert.doesNotMatch(meta.content, /interactive-widget/);
});
