import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";
import ts from "typescript";

const file = new URL("../src/components/console/ViewportOcclusion.tsx", import.meta.url);
const { outputText } = ts.transpileModule(readFileSync(file, "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
});

function mount(installed, viewport = true) {
  const vars = new Map();
  const root = { dataset: {}, style: {
    setProperty: (key, value) => vars.set(key, value),
    removeProperty: key => vars.delete(key),
  }};
  const document = Object.assign(new EventTarget(), { documentElement: root });
  const vv = Object.assign(new EventTarget(), { height: 800, offsetTop: 0, scale: 1 });
  let frame, cleanup;
  const window = Object.assign(new EventTarget(), {
    innerHeight: 800, innerWidth: 390, visualViewport: viewport ? vv : null,
    requestAnimationFrame(fn) { frame = fn; return 1; },
    cancelAnimationFrame() { frame = undefined; },
  });
  const exports = {};
  runInNewContext(outputText, { navigator: { userAgent: "iPhone" }, window, document, exports,
    require: name => name === "react"
      ? { useEffect: fn => { cleanup = fn(); } }
      : { isInstalled: () => installed },
  });
  exports.default();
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
  return { window, document, vv, root, vars, focus, fire, cleanup };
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
    assert.equal(vars.get("--chat-bottom-gap"), "80px");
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
    const list = { scrollHeight: 1000, clientHeight: 500, scrollTop: position };
    focus(list);
    vv.height = 480;
    fire(vv, "resize");
    assert.equal(list.scrollTop, position === 500 ? 1000 : 100);
    cleanup();
  }
});
