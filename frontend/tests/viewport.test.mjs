import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";
import ts from "typescript";

const file = new URL("../src/components/console/ViewportOcclusion.tsx", import.meta.url);
const { outputText } = ts.transpileModule(readFileSync(file, "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
});

function loadModule(path, globals = {}) {
  const { outputText } = ts.transpileModule(readFileSync(new URL(path, import.meta.url), "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  });
  const exports = {};
  runInNewContext(outputText, { exports, ...globals });
  return exports;
}
const { calculateViewport } = loadModule("../src/lib/viewport.ts");

function mount(installed, viewport = true, isChat = true, android = false, shell = false, mode = "standalone") {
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
    matchMedia: query => ({ matches: installed && query === `(display-mode: ${mode})` }), __zhisuiApp: shell,
    innerHeight: 800, innerWidth: 390, visualViewport: viewport ? vv : null,
    requestAnimationFrame(fn) { frame = fn; return 1; },
    cancelAnimationFrame() { frame = undefined; },
  });
  const navigator = { userAgent: android ? "Android" : "iPhone" };
  const pwa = loadModule("../src/lib/pwa.ts", { navigator, window, document });
  const exports = {};
  runInNewContext(outputText, { navigator, window, document, exports,
    require: name => name === "react"
      ? { useEffect: fn => { cleanup = fn(); } }
      : name === "@/lib/pwa" ? pwa
      : name === "@/lib/viewport" ? { calculateViewport, readSafeInsets: () => ({ bottom: 0 }) }
      : {},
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

test("minimal-ui and fullscreen PWA receive Android policy; native shells do not", () => {
  for (const mode of ["minimal-ui", "fullscreen"]) {
    const { meta, window, vars, focus, fire, cleanup } = mount(true, true, true, true, false, mode);
    assert.match(meta.content, /interactive-widget=resizes-content/);
    focus();
    window.innerHeight = 450;
    fire(window, "resize");
    assert.equal(vars.get("--chat-visible-height"), "450px");
    cleanup();
    assert.doesNotMatch(meta.content, /interactive-widget/);
  }
});

test("browser fullscreen API does not mean an installed PWA", () => {
  const { getRuntimeMode, isInstalled } = loadModule("../src/lib/pwa.ts", {
    navigator: {}, document: { fullscreenElement: {} },
    window: { matchMedia: query => ({ matches: query.includes("fullscreen") }) },
  });
  assert.equal(getRuntimeMode(), "browser");
  assert.equal(isInstalled(), false);
});

test("native shell takes precedence over installed display modes", () => {
  const { getRuntimeMode } = loadModule("../src/lib/pwa.ts", {
    navigator: { standalone: true }, document: {},
    window: { __zhisuiApp: true, matchMedia: () => ({ matches: true }) },
  });
  assert.equal(getRuntimeMode(), "native");
});

test("staggered layout and visual viewport changes work in regular browsers", () => {
  const { window, vv, vars, root, focus, fire, cleanup } = mount(false);
  focus();
  window.innerHeight = 480;
  fire(window, "resize");
  assert.equal(vars.get("--chat-visible-height"), "480px");
  vv.height = 450;
  fire(vv, "resize");
  assert.equal(vars.get("--chat-visible-height"), "450px");
  window.innerHeight = vv.height = 800;
  fire(window, "pageshow");
  assert.equal(root.dataset.chatKeyboard, undefined);
  cleanup();
  assert.equal(root.dataset.consoleLayout, undefined);
});

test("landscape recognizes smaller keyboard but not a small toolbar movement", () => {
  const base = { innerHeight: 360, restingHeight: 360, editing: true, wasKeyboardOpen: false, allowToolbar: true };
  assert.equal(calculateViewport({ ...base, visibleHeight: 310 }).keyboard, false);
  assert.equal(calculateViewport({ ...base, visibleHeight: 240 }).keyboard, true);
});

test("independent document scrolling no longer depends on :has support", () => {
  const css = readFileSync(new URL("../src/app/styles/base.css", import.meta.url), "utf8");
  assert.match(css, /html, body\s*\{[^}]*overflow:\s*visible/);
  assert.match(css, /html\[data-console-layout\][^{]*\{[^}]*overflow:\s*hidden/);
});
