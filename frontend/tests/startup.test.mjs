import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";
import ts from "typescript";

const read = path => readFileSync(new URL(path, import.meta.url), "utf8");

function load(path, globals, appended = "") {
  const { outputText } = ts.transpileModule(read(path) + appended, {
    compilerOptions: {
      module: ts.ModuleKind.CommonJS,
      jsx: ts.JsxEmit.ReactJSX,
      target: ts.ScriptTarget.ES2022,
    },
  });
  const exports = {};
  runInNewContext(outputText, { exports, ...globals });
  return exports;
}

test("startup releases pointer events after hydration and keeps its full animation", () => {
  const state = [false, false, false];
  let hook = 0;
  let effect;
  let frame;
  const timers = new Map();
  const cleared = [];
  let cancelled;
  const runtime = { jsx: (type, props) => ({ type, props }) };
  const boot = load("../src/components/boot/BootSplash.tsx", {
    require: name => name === "react" ? {
      useState: () => {
        const i = hook++;
        return [state[i], value => { state[i] = value; }];
      },
      useEffect: fn => { effect = fn; },
    } : name === "react/jsx-runtime" ? runtime : {},
    window: {
      requestAnimationFrame: fn => { frame = fn; return 1; },
      cancelAnimationFrame: id => { cancelled = id; },
      setTimeout: (fn, delay) => { timers.set(delay, fn); return delay; },
      clearTimeout: id => { cleared.push(id); },
    },
  }).default;
  const render = () => { hook = 0; return boot(); };
  const scene = render().props.children.type;
  assert.equal(render().props.className, "zs-boot-splash");
  const cleanup = effect();
  frame();
  const playing = render();
  assert.equal(playing.props.className, "zs-boot-splash is-ready");
  assert.equal(playing.props.children.type, scene);
  const css = read("../src/app/styles/boot.css");
  assert.match(css, /\.zs-boot-splash\.is-ready\s*\{[^}]*pointer-events:\s*none[^}]*scale\(/);
  assert.match(css, /\.zs-boot-splash\s*\{[^}]*transition:[^}]*opacity/);
  timers.get(1700)();
  assert.equal(render().props.className, "zs-boot-splash is-ready is-leaving");
  timers.get(2080)();
  assert.equal(render(), null);
  cleanup();
  assert.equal(cancelled, 1);
  assert.deepEqual(cleared, [1700, 2080]);
});

test("only the regular body font is registered in the root layout", () => {
  const layout = read("../src/app/layout.tsx");
  assert.match(layout, /href="\/fonts\/ui\.css"/);
  assert.doesNotMatch(layout, /fonts\.css|\.woff2/);
  const css = read("../public/fonts/ui.css");
  assert.deepEqual(css.match(/\w+-\d+\.woff2/g), ["NotoSansSC-400.woff2"]);
  assert.match(css, /font-display:\s*swap/);
});

test("poster fonts load once on demand and failed faces do not block export", async () => {
  const downloads = [];
  const added = [];
  let bodyLoads = 0;
  const { ensureFonts } = load("../src/lib/sharePoster.ts", {
    require: () => ({}),
    FontFace: class {
      constructor(family, file) {
        this.family = family;
        this.file = file;
      }
      async load() {
        downloads.push(this.file);
        if (this.file.includes("-900")) throw new Error("offline");
        return this;
      }
    },
    document: { fonts: {
      add: face => { added.push(face.family); },
      load: async () => { bodyLoads++; },
    } },
  }, "\nexport { ensureFonts };");
  assert.deepEqual(downloads, []);
  const first = ensureFonts();
  assert.equal(ensureFonts(), first);
  await first;
  assert.equal(bodyLoads, 1);
  assert.equal(downloads.length, 4);
  assert.ok(!downloads.some(file => file.includes("-400")));
  assert.equal(added.length, 3);
  assert.ok(added.every(family => family.startsWith("Zhisu Poster ")));
});
