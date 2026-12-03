"use client";

// 题干渲染：把里面的代码片段拎出来用等宽块显示。
//
// 为什么需要它（2026-12-03 用户实测）：
//   快速练习出了一道 tkinter 的题，题干是
//     import tkinter as tk root = tk.Tk() btn = tk.Button(root, text="点我", ...)
//   全部挤成一行，读起来像一段中文废话。
//
//   问题不只是"样式"，而是**代码没有换行**：模型把多行代码写成了空格分隔
//   的单行文本。所以这里做两件事：
//     ① 认出题干里的代码段（有 import / def / = / () 这类特征）
//     ② 按 Python 语句边界重新断行，再用等宽字体块显示
//
// 为什么放在前端而不是改提示词：
//   出题提示词走 prompt_evo，改它要重启训练链路、影响所有题型；
//   而这是纯展示问题，前端兜住最快、也能覆盖历史已存的旧题目。

type Seg = { type: "text" | "code"; body: string };

/** 代码特征：出现这些词之一就大概率是代码 */
const CODE_HINT =
  /(?:^|\s)(?:import|from|def|class|return|print|if|elif|else|for|while|try|except|finally|with|lambda|yield|raise|assert|global|nonlocal)\b|->|==|!=|\(\)|\w+\.\w+\(/;

/** 判定一段文字是不是代码 */
export function looksLikeCode(s: string): boolean {
  const t = s.trim();
  if (t.length < 8) return false;
  // 中文占比高的一般是叙述，不是代码
  const zh = (t.match(/[\u4e00-\u9fa5]/g) || []).length;
  if (zh / t.length > 0.35) return false;
  return CODE_HINT.test(t);
}

/**
 * 把"被空格拍平的一行代码"重新断开。
 *
 * 只在**没有换行**时才动手：原本就有换行的代码保持原样（尊重模型/用户的排版）。
 * 断行点选在语句起始关键字前，以及逗号后跟参数的地方不拆，
 * 免得把 tk.Button(root, text="点我") 拆散。
 */
export function reflowCode(s: string): string {
  const t = s.trim();
  if (t.includes("\n")) return t; // 已有换行，不动

  // ★ 只在**括号深度 0**的地方断行。
  //   踩过的坑：`btn = tk.Button(root, text="点我", command=click)` 里的
  //   `text=` `command=` 也是「标识符 = 」，一刀切会把一个函数调用拆成三行，
  //   比原来更难读。真正的语句边界都在括号外面。
  const toks: string[] = [];
  let depth = 0;
  let cur = "";
  for (const ch of t) {
    if (ch === "(" || ch === "[" || ch === "{") depth++;
    if (ch === ")" || ch === "]" || ch === "}") depth = Math.max(0, depth - 1);
    // 括号外遇到分号，是明确语句结束
    if (ch === ";" && depth === 0) {
      if (cur.trim()) toks.push(cur.trim());
      cur = "";
      continue;
    }
    cur += ch;
  }
  if (cur.trim()) toks.push(cur.trim());
  let out = toks.join("\n");

  // 在这些关键字前面断开。
  // ★ 不限定前导空格：`btn.pack() def click():` 这种前面是 `)`，
  //   要求 \s+ 就断不开（实测踩到）。
  const STARTERS =
    "import|from|def|class|return|print|if|elif|else|for|while|try|except|finally|with|raise|assert|global|nonlocal|pass|break|continue";
  out = splitOutsideParens(out, new RegExp(`(?<=[^\\s])(?=\\s*(?:${STARTERS})\\b)`, "g"));

  // 赋值语句起点：括号外的「标识符 = 非等号」。
  // ★ 逐行判断：上一行以 = 结尾时，这一行是赋值号的右边，不能断。
  //   直接在整串上跑正则做不到这点（实测 `root =` / `tk.Tk()` 被劈开）。
  const assignSplit: string[] = [];
  const rows = out.split("\n");
  for (let i = 0; i < rows.length; i++) {
    const row = rows[i];
    const prev = i > 0 ? rows[i - 1].trimEnd() : "";
    const prevEndsWithEq = /=$/.test(prev);
    if (!prevEndsWithEq) {
      // 只在括号外找「标识符 =」的起点
      const marks: number[] = [];
      let d = 0;
      for (let k = 0; k < row.length; k++) {
        const c = row[k];
        if (c === "(" || c === "[" || c === "{") d++;
        else if (c === ")" || c === "]" || c === "}") d = Math.max(0, d - 1);
        else if (d === 0 && c === " " && k > 0) {
          const rest = row.slice(k + 1);
          if (/^[A-Za-z_]\w*\s*=(?!=)/.test(rest)) marks.push(k + 1);
        }
      }
      if (marks.length) {
        let b = 0;
        for (const at of marks) {
          assignSplit.push(row.slice(b, at).trim());
          b = at;
        }
        assignSplit.push(row.slice(b).trim());
        continue;
      }
    }
    assignSplit.push(row.trim());
  }
  out = assignSplit.filter(Boolean).join("\n");

  // ★ 单独的方法调用也要断：`btn.pack()` `root.mainloop()` `f.close()`
  //   它们既不是关键字开头、也不是赋值，实测会被并进上一行。
  //   ⚠️ 但赋值号右边不能断：`root = tk.Tk()` 里的 `tk.Tk(` 也长得像方法调用，
  //      不加守卫会被劈成 `root =` / `tk.Tk()`（实测踩到）。
  const callSplit: string[] = [];
  const callRows = out.split("\n");
  for (let i = 0; i < callRows.length; i++) {
    const row = callRows[i];
    const prev = i > 0 ? callRows[i - 1].trimEnd() : "";
    if (/=$/.test(prev)) {
      callSplit.push(row); // 上一行以 = 结尾：整行都是赋值号的右边，不动
      continue;
    }
    const parts = splitOutsideParens(
      row,
      /(?<=[^\s=])(?=\s+[A-Za-z_]\w*\.[A-Za-z_]\w*\s*\()/g,
    );
    callSplit.push(parts);
  }
  out = callSplit.join("\n");

  // def xxx(...): 后面同一行还有语句时断一次
  out = out.replace(/(:\s*)(?=(?:return|print|pass|raise|assert)\b)/g, "$1\n");

  return out
    .split("\n")
    .map((l) => l.trim())
    .filter(Boolean)
    .join("\n");
}

/**
 * 只对括号外的位置应用切分。
 *
 * 思路：先按「是否在括号内」把整段标出来，只保留括号外的断点。
 */
function splitOutsideParens(text: string, re: RegExp): string {
  const inside: boolean[] = [];
  let d = 0;
  for (const ch of text) {
    inside.push(d > 0);
    if (ch === "(" || ch === "[" || ch === "{") d++;
    if (ch === ")" || ch === "]" || ch === "}") d = Math.max(0, d - 1);
  }
  const hits = new Set<number>();
  re.lastIndex = 0;
  let m: RegExpExecArray | null;
  while ((m = re.exec(text))) {
    // 匹配到空串时前移，避免死循环
    if (m[0] === "") {
      const at = m.index;
      if (!inside[at]) hits.add(at);
      re.lastIndex = at + 1;
      if (re.lastIndex > text.length) break;
    } else {
      const at = m.index + m[0].length;
      if (!inside[at]) hits.add(at);
    }
    if (hits.size > 200) break; // 兜底，别让异常输入拖住渲染
  }
  if (!hits.size) return text;
  let out = "";
  for (let i = 0; i < text.length; i++) {
    if (hits.has(i) && out.trim()) out += "\n";
    out += text[i];
  }
  return out;
}

/**
 * 把题干切成「文字段 / 代码段」。
 *
 * 优先认 markdown 围栏（```）：模型若给了围栏就直接用，最准。
 * 没围栏时退回到"按句号/问号切句，逐句判断像不像代码"。
 */
export function splitStem(raw: string): Seg[] {
  const text = (raw || "").replace(/\r\n/g, "\n");
  if (!text.trim()) return [];

  // ① 有围栏：按围栏切
  if (text.includes("```")) {
    const segs: Seg[] = [];
    const re = /```[a-zA-Z0-9+#-]*\n?([\s\S]*?)```/g;
    let last = 0;
    let m: RegExpExecArray | null;
    while ((m = re.exec(text))) {
      const before = text.slice(last, m.index).trim();
      if (before) segs.push({ type: "text", body: before });
      const code = (m[1] || "").replace(/\n+$/, "");
      if (code.trim()) segs.push({ type: "code", body: code });
      last = m.index + m[0].length;
    }
    const tail = text.slice(last).trim();
    if (tail) segs.push({ type: "text", body: tail });
    if (segs.length) return segs;
  }

  // ② 无围栏：按中文句子切，逐句判代码
  const segs: Seg[] = [];
  // 先剥掉句首的中文引导语（"下面这段代码……请指出并改正："）。
  // 不剥的话整句含中文，要么被误判成代码，要么把代码粘在中文后面，
  // 两种都会让等宽块里混进中文说明（实测踩到）。
  const lead = text.match(
    /^([\s\S]*?[：:])\s*((?:import|from|def|class|print|return|for|while|try|with|x|a|s|nums|d)\b[\s\S]*)$/,
  );
  const body = lead && looksLikeCode(lead[2]) ? lead[2] : text;
  if (lead && body !== text && looksLikeCode(body)) {
    const head = lead[1]
      .split(/(?<=[。？！?；;：])/)
      .filter((x) => x.trim())
      .map((x) => x.trim());
    if (head.length) segs.push({ type: "text", body: head.join("") });
  }

  // 用保留分隔符的分割，避免把标点吃掉
  const parts = body.split(/(?<=[。？！?；;])/);
  let buf = "";
  const flush = () => {
    if (buf.trim()) segs.push({ type: "text", body: buf.trim() });
    buf = "";
  };
  for (const p of parts) {
    const piece = p.trim();
    if (!piece) continue;
    if (looksLikeCode(piece)) {
      flush();
      segs.push({ type: "code", body: reflowCode(piece) });
    } else {
      buf += p;
    }
  }
  flush();
  return segs.length ? segs : [{ type: "text", body: text }];
}