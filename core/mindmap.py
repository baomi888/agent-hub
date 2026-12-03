"""思维导图的结构化产物（2026-12-03）。

## 为什么不是"让模型直接画图"

模型输出位图一定乱码、不可控；输出 Mermaid 语法在流式下半截必然渲染报错。
所以这里只让模型输出**一棵 JSON 树**，格式正确性靠代码校验，不靠 prompt 祈祷：

    模型 → JSON 树 → validate_tree() 校验/裁剪 → done 帧 → 前端 SVG 渲染 → 下载 PNG/SVG

这样"格式正确"是一个**可判定的函数**（深度/节点数/空文本/环），而不是每轮看运气。

## 硬约束（每一条都有对应测试）

* 深度 ≤ 4：再深在一屏里没法读，且模型常把段落硬拆成子节点；
* 节点 ≤ 120：再多前端布局会挤成一坨，也吃掉 token；
* 单节点 ≤ 40 字：超过就该是子节点了，不是标题；
* 空文本节点直接丢弃（模型偶尔吐出 `{"text": ""}`）；
* **永不抛异常**：导图是"加菜"，生成失败必须降级回普通 Markdown 回答，
  不能让整轮对话失败——这与 kb_images / doc_extract 的既有口径一致。
"""

from __future__ import annotations

import json
import logging
import re

log = logging.getLogger(__name__)

MAX_DEPTH = 4
MAX_NODES = 120
MAX_TEXT = 40

# 提示词：要求输出唯一一个 JSON 代码块。刻意不给 Mermaid —— 理由见模块 docstring。
MINDMAP_SYSTEM_PROMPT = (
    "\n\n【思维导图输出格式】\n"
    "本轮请输出一份思维导图。**只输出一个 ```json 代码块**，不要任何解释文字。\n"
    "结构如下：{\"title\": \"中心主题\", \"children\": [{\"text\": \"子主题\", \"children\": []}]}\n"
    "要求：\n"
    "1. 共 3~4 层，总节点不超过 120 个；\n"
    f"2. 每个节点的 text 不超过 {MAX_TEXT} 个汉字，超过就拆成子节点；\n"
    "3. 不要输出空节点、不要输出表格或公式排版，公式写成可读的纯文本（如 r(A)<n）；\n"
    "4. 内容必须来自本轮给定的材料或图片，不要编造材料里没有的小节。\n"
    # ★ 2026-12-03：用户反馈"图都出来了，却要再等很久才结束"。
    #   原因是模型写完 JSON 还会继续输出总结/寒暄，白等一长串 token。
    #   这两句把"写完就停"说死，减少空转时间，也降低被 max_tokens 截断的概率。
    "5. **写完 JSON 的结束 } 就立刻停止，不要再输出任何总结、说明、寒暄或结语**；\n"
    "6. 宁可少写几个末级节点，也要保证 JSON 完整闭合 —— 输出被截断会导致整份导图作废。"
)

_JSON_BLOCK_RE = re.compile(r"```(?:json)?\s*(\{[\s\S]*?\})\s*```", re.IGNORECASE)


class MapNode:
    """导图节点。用轻量类而不是 dict，方便校验时统一处理缺字段。"""

    __slots__ = ("text", "children")

    def __init__(self, text: str, children: list[MapNode] | None = None) -> None:
        self.text = text
        self.children = children or []

    def to_dict(self) -> dict:
        return {
            "text": self.text,
            "children": [c.to_dict() for c in self.children],
        }


def _clean_text(raw) -> str:
    """收口成单行短文本：去换行、压空白、剥外层 markdown 标记、截断超长。

    ★ 剥离只作用于**外围**，且剥完为空就退回原串。
      第一版用 `s.strip("*`#>- ")`：纯符号标题（`**加粗**` 去掉内容后剩空、
      或者本来就只有符号）会被一路剥成空串，节点随即被丢弃 ——
      用户看到的是"标题凭空消失"。这里改成"剥一层外围，空就还原"。
    """
    s = re.sub(r"\s+", " ", str(raw or "")).strip()
    if not s:
        return ""
    # 只剥外围：**粗体**、__粗体__、# 标题、> 引用、- 列表
    stripped = s
    for pat in (r"^\*\*(.+?)\*\*$", r"^__(.+?)__$", r"^#{1,6}\s+(.+)$", r"^>\s*(.+)$", r"^[-*•]\s+(.+)$"):
        m = re.match(pat, stripped)
        if m and m.group(1).strip():
            stripped = m.group(1).strip()
            break
    if stripped:
        s = stripped
    if len(s) > MAX_TEXT:
        s = s[: MAX_TEXT - 1] + "…"
    return s


def _parse_node(obj, depth: int, budget: list[int]) -> MapNode | None:
    """递归解析一个节点。budget[0] 是剩余节点数，用列表是为了跨调用递减。

    ★ 深度判定必须在**进入子节点之前**：过深的子节点直接不递归，
      否则模型给一条 10 层的链，我们会一路解析到底再看 depth>MAX 才返回，
      结果是把整条链都吃进预算（上一版就是这样，超深用例 nodes=4 没被裁）。
    """
    if depth > MAX_DEPTH or budget[0] <= 0:
        return None
    if not isinstance(obj, dict):
        return None

    # 兼容模型可能用的几种键名；根节点没有 text 时允许用 title
    text = _clean_text(
        obj.get("text") or obj.get("title") or obj.get("name") or ""
    )
    if not text:
        return None  # 空节点直接丢，不占预算

    budget[0] -= 1
    node = MapNode(text)
    kids = obj.get("children")
    # 到达最大深度就不再往下递归。
    # 注意：只靠函数开头的 `depth > MAX_DEPTH` 也能拦住深度，但那样会
    # 先把子节点解析出来再丢掉，白白消耗 budget；这里提前判断，
    # 等于把这一层直接当叶子。
    if isinstance(kids, list) and depth < MAX_DEPTH:
        for k in kids:
            if budget[0] <= 0:
                break
            child = _parse_node(k, depth + 1, budget)
            if child is not None:
                node.children.append(child)
    return node


def repair_truncated(raw: str) -> str:
    """把被截断的 JSON 尽量补全（2026-12-03 加）。

    为什么要这个：实测事故里模型输出到
        {"text": "循环 4 次 forward + right(90) 画正方形", "children":
    就被 max_tokens 掐断了。半截 JSON 解析必然失败，用户看到的是
    "导图刷新后就没了"。提高 max_tokens 是第一道防线，这是第二道：
    截断时**丢掉最后那个写了一半的节点**，再补齐括号，让前面所有
    完整节点都能画出来 —— 不完整总比空白强。

    做法（保守、可预测）：
      1. 从右往左找最后一个能作为"节点结束"的位置（} 或 ]）
      2. 把它之后的残渣切掉
      3. 数一数左括号还剩几个没配平，补上对应右括号
    纯字符串处理，不做任何猜测性内容补全。
    """
    if not raw:
        return ""
    # 从后往前找最后一个 } 或 ]，截到此为止；若补完括号仍不是合法 JSON，
    # 就再往前退一个 }, 继续试 —— 截断点常常停在 ", {"text": "半句 这种位置，
    # 一次退让往往不够（实测真实样本要退 2~3 次）。
    cut = len(raw) - 1
    while cut >= 0:
        if raw[cut] in "}]":
            break
        cut -= 1
    if cut < 0:
        return ""
    # 先试最靠后的点；不合法就回退到前一个 } 或 ]，最多退 40 次
    for _ in range(40):
        head = raw[: cut + 1]
        fixed = _close_brackets(head)
        if fixed and _looks_like_json(fixed):
            return fixed
        # 回退到上一个 } 或 ]
        nxt = -1
        for i in range(cut - 1, -1, -1):
            if raw[i] in "}]":
                nxt = i
                break
        if nxt < 0:
            break
        cut = nxt
    return ""


def _looks_like_json(text: str) -> bool:
    """补完括号后能不能被 json 解析（不做任何内容猜测）。"""
    import json as _json

    try:
        _json.loads(text)
        return True
    except Exception:  # noqa: BLE001
        return False


def _close_brackets(head: str) -> str:
    """按栈逆序补齐未闭合的括号；括号不匹配则返回空串。"""

    # 用栈记录**未关闭括号的顺序**，逆序补上对应闭合符。
    # 第一版只数了左右数量，补成 ]]}} —— 顺序错了，应该是 }]}}，
    # json.loads 直接失败。改成栈之后顺序自然正确。
    stack: list[str] = []
    in_str = False
    esc = False
    for ch in head:
        if esc:
            esc = False
            continue
        if ch == "\\":
            esc = True
            continue
        if ch == '"':
            in_str = not in_str
            continue
        if in_str:
            continue
        if ch == "{":
            stack.append("}")
        elif ch == "[":
            stack.append("]")
        elif ch in "}]":
            if stack and stack[-1] == ch:
                stack.pop()
            else:
                # 括号不匹配，说明这个候选本身是坏的，放弃修复
                return ""
    if not stack:
        return head
    return head + "".join(reversed(stack))


def parse_model_output(raw: str) -> MapNode | None:
    """从模型回答里抽出导图树。

    模型不一定听话：可能带解释文字、可能没有 ```json 围栏、可能给数组。
    这里逐级兜底，全都失败返回 None（调用方据此降级为 Markdown）。
    """
    if not raw:
        return None

    candidates: list[str] = []
    m = _JSON_BLOCK_RE.search(raw)
    if m:
        candidates.append(m.group(1))

    # ★ 截断兜底：对每个候选再试一次"修复后"的版本。
    #   放在后面（先试原始），保证完整 JSON 永远优先命中。
    for c in list(candidates):
        fixed = repair_truncated(c)
        if fixed and fixed != c:
            candidates.append(fixed)
    # 没有围栏：退而求其次，找第一个 { 到最后一个 }
    if not candidates:
        start = raw.find("{")
        end = raw.rfind("}")
        if start != -1 and end > start:
            candidates.append(raw[start : end + 1])
        # ★ 2026-12-03 截断场景的救命分支：
        #   输出被 max_tokens 掐断时**没有闭合的 ``` 围栏**，
        #   上面 _JSON_BLOCK_RE 匹配不到 → candidates 为空 →
        #   走 rfind("}") 又会把尾部半截节点留下（补不出合法 JSON）。
        #   这里直接把「第一个 { 到全文结尾」交给 repair_truncated，
        #   它会从后往前退让到某个能闭合的位置，把已完成的节点全保住。
        if start != -1:
            fixed_tail = repair_truncated(raw[start:])
            if fixed_tail:
                candidates.append(fixed_tail)
        # ★ 模型吐根数组 `[{...},{...}]` 时，上面那段只会截到内部对象，
        #   外层 [] 被切掉，解析出来是个孤立节点（或直接失败）。
        #   但要小心：**对象里也有 `children: [...]`**，无脑取 [..] 会把子数组
        #   当成整棵树（实测 `{"title":"**粗**","children":[{"text":"二级"}]}`
        #   被截成 `[{"text":"二级"}]`，根标题凭空变成"思维导图"）。
        #   所以只有整段**以 [ 开头**时才算根数组。
        s2 = raw.find("[")
        e2 = raw.rfind("]")
        if s2 != -1 and e2 > s2 and raw[:s2].strip() == "":
            candidates.insert(0, raw[s2 : e2 + 1])

    for text in candidates:
        try:
            obj = json.loads(text)
        except Exception:  # noqa: BLE001 —— 模型给的残缺 JSON，换下一个候选
            continue
        # 模型偶尔直接吐根数组 `[{...},{...}]`：包成有中心主题的树，
        # 而不是丢掉——这些节点内容本身是对的。
        if isinstance(obj, list):
            obj = {"text": "思维导图", "children": obj}
        if not isinstance(obj, dict):
            continue
        # 模型常把中心主题省掉、直接给 children 数组。没标题时用
        # "思维导图" 兜底，而不是整份作废——有内容的大纲比"生成失败"有用。
        if not (obj.get("text") or obj.get("title") or obj.get("name")):
            kids = obj.get("children")
            if isinstance(kids, list) and kids:
                obj = {"text": "思维导图", "children": kids}
            else:
                continue
        budget = [MAX_NODES]
        root = _parse_node(obj, 1, budget)
        if root is not None:
            return root
    return None


def count_nodes(node: MapNode | None) -> int:
    if node is None:
        return 0
    return 1 + sum(count_nodes(c) for c in node.children)


def to_markdown(node: MapNode | None, level: int = 1) -> str:
    """降级用：树 → 缩进 Markdown 大纲。

    校验失败时给用户一个仍然可读的层级大纲，而不是"生成失败"四个字。
    缩进用两个空格，正好命中前端 content.tsx 的嵌套列表渲染。
    """
    if node is None:
        return ""
    lines = ["  " * (level - 1) + f"- {node.text}"]
    for c in node.children:
        lines.append(to_markdown(c, level + 1))
    return "\n".join(lines)


def build(raw: str) -> dict:
    """模型回答 → done 帧里要带的 mindmap 字段。

    返回三种形态之一：
      {"ok": True,  "tree": {...}, "degraded": False}          正常
      {"ok": False, "markdown": "...", "degraded": True}       解析失败，给大纲
      {"ok": False, "degraded": False, "reason": "..."}        连大纲都没有
    """
    try:
        root = parse_model_output(raw)
        if root is None:
            # 抽不出 JSON：把模型原文当 Markdown 大纲兜底（至少用户还有内容）
            fb = (raw or "").strip()
            return {
                "ok": False,
                "degraded": bool(fb),
                "markdown": fb[:4000] if fb else "",
                "reason": "未解析到导图结构，已按大纲呈现",
            }
        n = count_nodes(root)
        return {
            "ok": True,
            "degraded": False,
            "tree": root.to_dict(),
            "nodes": n,
        }
    except Exception:  # noqa: BLE001 导图失败不能拖垮整轮回答
        log.warning("思维导图构建失败，降级", exc_info=True)
        return {"ok": False, "degraded": False, "reason": "导图生成失败"}

# ==================== 意图识别（2026-12-03） ====================
#
# 为什么不要开关：第一版在工具栏加了「思维导图」按钮，被否掉——
# 多一个常驻按钮挤位置，用户还得先找到它。
# 正确做法是**从提问里认出意图**：说"画个导图/整理成思维导图/出图"就直接出，
# 用不上时它不占任何界面。
#
# 判定必须保守：宁可少触发（用户没图会再问一次），不要误触发——
# 把正常问答强行变成导图，等于答非所问。

# 强信号：出现这些就当明确要导图
_INTENT_STRONG = (
    "思维导图", "脑图", "知识树", "知识图谱", "mindmap", "mind map",
)

# 弱信号：单独出现不够，但要和"画/生成/整理"这类动作连用
_INTENT_WEAK = ("导图", "大纲", "结构图", "树状图", "框架图")
_INTENT_VERB = ("画", "生成", "做", "整理", "梳理", "输出", "给我", "来个", "出")

# 明确否定的场合：用户是在问"什么是导图"而不是"给我画导图"
_INTENT_NEGATIVE = ("什么是思维导图", "什么是导图", "导图怎么用", "怎么画思维导图")


def wants_mindmap(question: str) -> bool:
    """这一轮用户是不是要一张思维导图。

    保守判定，宁可漏也不误伤：把一次普通问答变成导图 = 答非所问。
    """
    # ★ 永不抛异常：它跑在请求处理路径上，抛一下就是整轮对话失败。
    #   非字符串输入（None / dict / list）一律当作"不要导图"。
    if not isinstance(question, str):
        return False
    q = question.strip().lower()
    if not q:
        return False
    # 先排除"在问导图是什么"的教学式提问
    if any(neg in q for neg in _INTENT_NEGATIVE):
        return False
    if any(k in q for k in _INTENT_STRONG):
        return True
    # 弱信号必须同时出现动作词
    if any(w in q for w in _INTENT_WEAK) and any(v in q for v in _INTENT_VERB):
        return True
    return False
