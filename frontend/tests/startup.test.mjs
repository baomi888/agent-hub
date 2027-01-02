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

test("full-screen startup keeps its original playback and exits without waiting on hydration", () => {
  let gone = false;
  let effect;
  let frame;
  let cancelled;
  let visibility = "visible";
  const current = {};
  const runtime = { jsx: (type, props) => ({ type, props }) };
  const boot = load("../src/components/boot/BootSplash.tsx", {
    require: name => name === "react" ? {
      useRef: () => ({ current }),
      useState: () => [gone, value => { gone = value; }],
      useEffect: fn => { effect = fn; },
    } : name === "react/jsx-runtime" ? runtime : {},
    getComputedStyle: () => ({ visibility }),
    window: {
      requestAnimationFrame: fn => { frame = fn; return 1; },
      cancelAnimationFrame: id => { cancelled = id; },
    },
  }).default;
  const splash = boot();
  assert.equal(splash.props.className, "zs-boot-splash");
  const cleanup = effect();
  frame();
  splash.props.onAnimationEnd({ target: {}, currentTarget: current, animationName: "zs-boot-exit" });
  assert.equal(gone, false);
  splash.props.onAnimationEnd({ target: current, currentTarget: current, animationName: "zs-boot-exit" });
  assert.equal(boot(), null);
  gone = false;
  visibility = "hidden";
  frame();
  assert.equal(boot(), null);
  cleanup();
  assert.equal(cancelled, 1);

  const css = read("../src/app/styles/boot.css");
  assert.match(css, /animation: zs-boot-exit 0\.32s ease 1\.7s forwards/);
  assert.match(css, /@keyframes zs-boot-exit\s*\{\s*0%, 43\.75%\s*\{[^}]*pointer-events:\s*none/);
  assert.doesNotMatch(css, /\.zs-boot-splash\.is-ready|scale\(0\.24\)/);
});

test("original brand faces use local unicode subsets while startup stays independent", () => {
  const layout = read("../src/app/layout.tsx");
  assert.match(layout, /href="\/fonts\/ui\.css\?v=[a-f0-9]{12}"/);
  assert.doesNotMatch(layout, /fonts\.css|\.woff2/);
  const css = read("../public/fonts/ui.css");
  for (const family of ["LXGW WenKai Screen", "Noto Sans SC", "Noto Serif SC"]) {
    assert.ok(css.includes(`font-family: "${family}"`));
  }
  const blocks = css.match(/@font-face\s*\{[^}]+\}/g);
  assert.ok(blocks.length > 9);
  for (const block of blocks) {
    assert.match(block, /unicode-range:\s*U\+/);
    assert.match(block, /url\("\/fonts\/ui\//);
  }
  assert.doesNotMatch(css, /https?:/);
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

test("only body and handwritten cores are preloaded within a small byte budget", () => {
  const assets = read("../src/lib/uiFontAssets.ts");
  const urls = assets.match(/\/fonts\/ui\/[^"\s]+\.woff2/g);
  assert.equal(urls.length, 2);
  assert.ok(urls.some(url => url.includes("NotoSansSC-400-core")));
  assert.ok(urls.some(url => url.includes("LXGWWenKaiScreen-400-core")));
  const bytes = urls.reduce((total, url) => total + readFileSync(new URL(`../public${url}`, import.meta.url)).length, 0);
  assert.ok(bytes < 300_000, `critical font preloads unexpectedly grew to ${bytes} bytes`);
  assert.match(read("../src/app/layout.tsx"), /uiFontPreloads\.map/);
});
