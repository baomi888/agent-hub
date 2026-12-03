// 数学公式渲染守卫：用线上真实回答的形态跑一遍 renderMarkdown。
//
// 覆盖两个曾经漏成原文的真实缺陷：
//   1. `$$` 紧跟正文行时被段落循环吞掉 → 块级公式分支永远走不到
//   2. `**...**` 里套 `$...$` 被 splitMath 从中间切断 → 两个 ** 漏成原文
// 另外守住「$5 到 $10」「$HOME 和 $PATH」不被误判成公式。
//
// 运行：node tools/verify_math_render.mjs   （退出码 0 = 全过）
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import ts from "../frontend/node_modules/typescript/lib/typescript.js";
import { createRequire } from "node:module";

const require = createRequire(new URL("../frontend/package.json", import.meta.url));
const root = path.resolve("frontend/src");
const cache = new Map();

function resolve(spec, from) {
  if (spec.startsWith("@/")) return path.join(root, spec.slice(2));
  if (spec.startsWith(".")) return path.resolve(path.dirname(from), spec);
  return null;
}

function load(file) {
  const base = [file, file + ".ts", file + ".tsx", path.join(file, "index.ts"), path.join(file, "index.tsx")]
    .find((p) => fs.existsSync(p) && fs.statSync(p).isFile());
  if (!base) throw new Error("找不到模块: " + file);
  if (cache.has(base)) return cache.get(base).exports;
  const mod = { exports: {} };
  cache.set(base, mod);
  const js = ts.transpileModule(fs.readFileSync(base, "utf8"), {
    compilerOptions: {
      module: ts.ModuleKind.CommonJS,
      target: ts.ScriptTarget.ES2020,
      jsx: ts.JsxEmit.ReactJSX,
      esModuleInterop: true,
    },
    fileName: base,
  }).outputText;
  vm.runInNewContext(js, {
    module: mod,
    exports: mod.exports,
    console,
    require: (spec) => {
      const p = resolve(spec, base);
      return p ? load(p) : require(spec);
    },
  }, { filename: base });
  return mod.exports;
}

const React = require("react");
const { renderToStaticMarkup } = require("react-dom/server");
const { renderMarkdown } = load(path.join(root, "components/chat/content.tsx"));
const { splitMath } = load(path.join(root, "lib/math.tsx"));
const render = (text) => renderToStaticMarkup(React.createElement("div", null, renderMarkdown(text, false)));
// MathML 的 <annotation> 保留 tex 源码给屏幕阅读器；那不算用户可见的原文
const visible = (html) => html.replace(/<annotation[^>]*>[\s\S]*?<\/annotation>/g, "");

const answer = `✅ **可以**。
根据**拉格朗日中值定理**：对任意 $ x_1 < x_2 \\in [a,b] $，存在 $ \\xi \\in (x_1, x_2) $，使得
$$
f(x_2) - f(x_1) = f'(\\xi)(x_2 - x_1)
$$
若 $ f'(\\xi) < 0 $ 且 $ x_2 - x_1 > 0 $，则 $ f(x_2) - f(x_1) < 0 $，故 $ f $ 严格单调递减。
→ 所以 **$ f'(x) < 0 $ 是 $ f $ 单调减的充分条件**。

考虑函数
$$
f(x) = -x^3 \\quad \\text{在} \\ [-1, 1]
$$
`;

const html = render(answer);
const text = visible(html);
const katexCount = (html.match(/class="katex/g) || []).length;
const checks = [
  ["块级公式已排版", html.includes("katex-display")],
  ["不残留 $$ 原文", !text.includes("$$")],
  ["不残留 \\xi / \\quad 原文", !text.includes("\\xi") && !text.includes("\\quad")],
  ["不残留孤立 **", !text.includes("**")],
  ["加粗内的公式仍在 <strong> 内", /<strong>[\s\S]*?class="katex[\s\S]*?<\/strong>/.test(html)],
  ["公式节点数量达标（>=8）", katexCount >= 8],
  ["价格不误判", !render("价格 $5 到 $10 都可以").includes("katex")],
  ["Shell 变量不误判", !render("$HOME 和 $PATH 都在这").includes("katex")],
  ["带空格行内公式可渲染", render("$ f'(x) < 0 $ 成立").includes("katex")],
  ["行内 \\[..\\] 不回归", render("前面 \\[(x^2)\\] 后面").includes("katex")],
  ["行内 \\(..\\) 不回归", render("前面 \\(x^2\\) 后面").includes("katex")],

  // ---- 2026-12-02：\\ 开头的行内公式全线漏文的事故 ----
  // 现场截图（江蓉版线代第三章）：`$\iff r(A)<n$` 原样漏成文本，用户看到 \iff r(A)<n。
  // 根因是 INLINE_MATH_TOKEN 写成 (?![\\$])：正则里 \\ 就是一个反斜杠，
  // 于是「$ 后面不许是反斜杠」，而 LaTeX 命令恰好都以 \ 开头 —— 全被挡掉。
  // 以前没测出来，是因为夹具里每条行内公式都是 $Ax$、$ f' $ 这种不以 \ 开头的。
  ["行内 \\iff 不残留", !visible(render("有非零解 $\\iff r(A)<n$")).includes("\\iff")],
  ["行内 \\neq 不残留", !visible(render("无解 $\\iff r(A)\\neq r(A|b)$")).includes("\\neq")],
  // ★ 断言必须查"是否真的渲染成了 katex"，不能只查"有没有残留反斜杠"：
  //   \\beta 漏文时 HTML 里是 `$\beta...`（$ 一律保留），只查反斜杠会漏判成 PASS。
  ["行内 \\beta/\\alpha 已排版", render("定义：$\\beta=k_1\\alpha_1+\\cdots+k_s\\alpha_s$").includes("katex")],
  ["行内 \\times/\\dots 已排版", render("一般形式：$A_{m\\times n}x=b,\\ x=(x_1,\\dots,x_n)^{T}$").includes("katex")],
  ["$ 开头的 \\ 公式已排版", render("$\\iff r(A)=r(A|b)$").includes("katex")],
  ["\\ 开头行内公式有 katex", render("有非零解 $\\iff r(A)<n$").includes("katex")],
  // 粘连：闭合 $ 之后紧跟「且」再接下一个 $...$，不能跨过闭合符把两句并成一个公式。
  // 断言看的是"两条公式各自成段"：两个 katex、且第二条的 tex 不含第一条的内容。
  // 注意不能拿 HTML 转义 &lt; 当残留判据 —— 那只是 < 的转义形态，不是漏文。
  ["相邻两条公式不粘连", (() => {
    const h = render("有解 $\\iff r(A)=r(A|b)$ 且 $r(A)<n$");
    const texs = [...h.matchAll(/<annotation[^>]*>([\s\S]*?)<\/annotation>/g)].map((m) => m[1]);
    const uniq = [...new Set(texs)];
    return uniq.length === 2
      && uniq[0].includes("\\iff")
      && !uniq[1].includes("\\iff")
      && !visible(h).includes("$");
  })()],
  // 数学函数文本重复：$Ax=0$ 曾经渲染成 Ax=0Ax=0（MathML + HTML 双份）
  ["公式文本不重复", (() => {
    const h = visible(render("$Ax=0$"));
    return (h.match(/Ax=0/g) || []).length <= 1;
  })()],

  // ---- splitMath 独立守卫（用户消息/引用预览走这条路，以前完全没测）----
  // 2026-12-02：INLINE_MATH_RE 的内容组误写成非捕获 (?:…)，splitMath 的
  // `m[1] ?? m[2]` 取到 undefined，looksLikeMath("") 恒假，$…$ 一条都切不出来。
  ["splitMath 切出 \\iff 行内公式", (() => {
    const segs = splitMath("有非零解 $\\iff r(A)<n$");
    return segs.some((s) => s.type === "inline" && s.value.includes("\\iff"));
  })()],
  ["splitMath 不残留 $", !splitMath("有非零解 $\\iff r(A)<n$").some((s) => s.type === "text" && s.value.includes("$"))],
  ["splitMath 两条公式切成两段", (() => {
    const segs = splitMath("有解 $\\iff r(A)=r(A|b)$ 且 $r(A)<n$");
    return segs.filter((s) => s.type === "inline").length === 2;
  })()],
  ["splitMath 价格仍不误判", !splitMath("价格 $5 到 $10").some((s) => s.type === "inline")],

  // ---- 列表层级（2026-12-02）：缩进必须在 DOM 上还原成嵌套 ----
  ["两层缩进生成嵌套 ul", /<ul[^>]*>[\s\S]*<li>[\s\S]*<ul[^>]*>[\s\S]*<\/ul>[\s\S]*<\/li>[\s\S]*<\/ul>/.test(
    render("- 第一章\n  - 1.1 矩阵\n  - 1.2 行列式\n- 第二章")
  )],
  ["三层缩进生成嵌套 ul", (() => {
    const h = render("- A\n  - B\n    - C\n- D");
    const depth = (h.match(/<ul/g) || []).length;
    return depth === 3; // 一层根 + 两层嵌套
  })()],
  ["缩进类型交错（ul 里嵌 ol）", /<ul[^>]*>[\s\S]*<ol[^>]*>[\s\S]*<\/ol>[\s\S]*<\/ul>/.test(
    render("- 步骤\n  1. 第一步\n  2. 第二步")
  )],
  // ★ 负向断言：没有缩进的平铺列表必须仍是平铺，不能凭空多出嵌套
  ["平铺列表不产生假嵌套", (() => {
    const h = render("- 甲\n- 乙\n- 丙");
    return (h.match(/<ul/g) || []).length === 1 && (h.match(/<li/g) || []).length === 3;
  })()],
  // ★ 负向断言：列表里的公式仍要渲染（新实现不能把 inlineOf 弄丢）
  ["嵌套列表里的公式仍渲染", render("- 定理\n  - 有非零解 $\\iff r(A)<n$").includes("katex")],
  // ★ 负向断言：缩进乱写（1 空格）不能丢文字
  ["乱缩进不丢文字", (() => {
    const h = render("- 甲\n - 乙\n  - 丙");
    return h.includes("甲") && h.includes("乙") && h.includes("丙");
  })()],
  // ★ 边界：超过 4 层的缩进被压回，不崩
  ["超深缩进不崩", (() => {
    const deep = "- a\n" + ["  - b", "    - c", "      - d", "        - e", "          - f"].join("\n");
    const h = render(deep);
    return h.includes("a") && h.includes("f");
  })()],
];

let failed = 0;
for (const [name, ok] of checks) {
  console.log(`${ok ? "PASS" : "FAIL"} ${name}`);
  if (!ok) failed++;
}
console.log(`katex 节点: ${katexCount}`);
if (failed) {
  console.error(`${failed} 项失败`);
  process.exit(1);
}
