/**
 * ima 式句级摘句匹配（2026-12-26）。
 *
 * 目标：用户点回答里的引用角标时，预览页不光跳到那一页，还要把
 * 「和这句话直接相关的那一句原文」用荧光标出来——ima 的核心体验。
 *
 * 为什么做在前端、为什么不用模型生成摘句：
 *   ① 零成本：不需要任何新的 LLM 调用，也不改 prompt（改 prompt 要过
 *      data_boundary 三类来源的边界声明，还得防编造）；
 *   ② 零编造：高亮的文字是**在检索片段原文里真实匹配到**的子串——
 *      匹配不上就降级成整段高亮，绝不标出原文里不存在的句子。
 *
 * 算法：回答里 [n] 所在的句子 → 在该引用条目的片段全文里找归一化后
 * 最相似的一句（char-bigram Dice 系数）；片段无标点时按句长滑窗取窗口。
 * 阈值以下的匹配返回 null，调用方降级。
 */

/** 归一化：去空白与标点、转小写，只留字母数字和 CJK。
 *  PDF 抽出来的文本常有奇怪的空白/软连字符，回答里的措辞也可能差一两个标点。 */
export function normZh(s: string): string {
  return (s || "")
    .toLowerCase()
    .replace(/[^\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Hangul}a-z0-9]+/gu, "");
}

/** 句子切分：按中英句末标点和换行切，保留原文（不做归一化）。 */
export function splitSentences(s: string): string[] {
  return (s || "")
    .split(/(?<=[。！？；!?;\n])|\n+/)
    .map((t) => t.trim())
    .filter((t) => normZh(t).length >= 4);
}

/** char-bigram Dice 相似度：2|A∩B|/(|A|+|B|)。空串返回 0。
 *  归一化后一方完全包含另一方时判满分——整句引用是确定性信号。
 *  ★ 但较短方必须 ≥16 个归一化字符才走这条捷径：答案句往往把片段里的
 *    选项行（"C）.properties" 归一化 11 字）原样嵌进枚举，短碎片会以
 *    1.0 分盖过真正相关的整句（2026-12-26 docx 实测连踩两次：4 字的
 *    "A） .ktr" 和 11 字的 "C） .properties"）。低于 16 字的逐字命中
 *    走正常 Dice 就够。 */
export function dice(a: string, b: string): number {
  const na = normZh(a);
  const nb = normZh(b);
  if (na.length < 2 || nb.length < 2) return 0;
  if ((na.includes(nb) || nb.includes(na)) && Math.min(na.length, nb.length) >= 16) return 1;
  const grams = new Map<string, number>();
  for (let i = 0; i + 2 <= na.length; i++) {
    const g = na.slice(i, i + 2);
    grams.set(g, (grams.get(g) ?? 0) + 1);
  }
  let hit = 0;
  for (let i = 0; i + 2 <= nb.length; i++) {
    const g = nb.slice(i, i + 2);
    const c = grams.get(g);
    if (c) {
      hit++;
      grams.set(g, c - 1);
    }
  }
  return (2 * hit) / (na.length - 1 + nb.length - 1);
}

/** 从回答里取引用标记 [n] 所在的句子（去掉 [n] 本身）。
 *  找不到标记或句子太短返回 null——摘句是锦上添花，不硬凑。 */
export function sentenceAround(answer: string, n: number): string | null {
  const re = new RegExp(`\\[${n}\\](?!\\()`);
  const m = re.exec(answer || "");
  if (!m) return null;
  // 句界：标记前后最近的句末标点/换行
  const before = answer.slice(0, m.index);
  const after = answer.slice(m.index + m[0].length);
  const startRe = /[^。！？；!?;\n]*$/;
  const endRe = /^[^。！？；!?;\n]*/;
  const sentence = (startRe.exec(before)?.[0] ?? "") + (endRe.exec(after)?.[0] ?? "");
  const cleaned = sentence.replace(/\s*\[\d{1,2}\]\s*/g, " ").trim();
  return normZh(cleaned).length >= 4 ? cleaned : null;
}

/** 在片段全文里找与 answerSentence 最相似的一句原文，返回**原文子串**。
 *  ① 先按句子切，逐句算 Dice 取最高；
 *  ② 片段里有大段无标点的长文（表格/公式行）时，再按句长滑窗补一轮；
 *  ③ 最高分低于 MIN_DICE 就返回 null（调用方降级为整段高亮）。 */
export function pickQuote(answerSentence: string, chunkText: string): string | null {
  if (!answerSentence || !chunkText) return null;
  const target = answerSentence;
  // 用对象承载最优解：TS 对闭包内直接赋值的变量收窄不可靠（会推成 never）
  const best: { text: string; score: number } = { text: "", score: -1 };
  const consider = (text: string) => {
    const score = dice(target, text);
    if (score > best.score) {
      best.score = score;
      best.text = text;
    }
  };
  for (const s of splitSentences(chunkText)) consider(s);
  // 滑窗：处理「整段没有句末标点」或「相关句被切分器切开」的情况
  const tLen = normZh(target).length;
  let step = 0;
  if (tLen >= 8) {
    step = Math.max(10, Math.floor(tLen / 4));
    const win = Math.min(chunkText.length, Math.max(tLen + 10, tLen * 2));
    for (let i = 0; i + win <= chunkText.length; i += step) {
      consider(chunkText.slice(i, i + win));
    }
  }
  if (best.score < MIN_DICE) return null;
  // 细化对齐：粗滑窗的窗口起点按 step 跳，往往盖多/盖少几个字。围绕粗窗口
  // 逐字符平移 + 变长搜索一遍，把高亮窗口收紧到真正的相关句上。
  const idx = best.text ? chunkText.indexOf(best.text) : -1;
  if (idx >= 0) {
    const lo = Math.max(6, Math.floor(target.length * 0.5));
    const hi = Math.ceil(target.length * 1.8);
    for (let len = lo; len <= hi; len++) {
      for (let d = -step; d <= step; d++) {
        const s = idx + d;
        if (s < 0 || s + len > chunkText.length) continue;
        consider(chunkText.slice(s, s + len));
      }
    }
  }
  if (best.score < MIN_DICE) return null;
  return best.text.trim() || null;
}

/** 阈值：中文文献句子的 Dice 经验值。语义改写（同义换词、语序调整、"界面"
 *  说成"器"这类）通常落 0.30~0.55，完全沾不上边的句子 <0.2。取 0.30 偏召回：
 *  误标的代价低（高亮的仍是片段里真实存在的句子，只是可能欠精准），漏标的
 *  代价高（退回整段高亮，ima 观感没了）。与后端 RETRIEVE_LOW_SIM 的 0.45
 *  口径无关，别混用。 */
export const MIN_DICE = 0.3;

/** 一步到位：给定回答、引用编号与该条引用的片段全文，返回要高亮的摘句（或 null）。
 *  这是 Bubble/ChatArea 调用的唯一入口。回答正文里没有 [n] 内联标记时
 *  （老消息只有末尾来源行）返回 null，调用方降级为整段高亮。 */
export function quoteForRef(answer: string, refId: number, chunkText: string): string | null {
  const sentence = sentenceAround(answer || "", refId);
  if (!sentence) return null;
  return pickQuote(sentence, chunkText);
}
