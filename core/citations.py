"""正文里「指不到来源」的引用编号清理。

模型会跟着上下文里的历史回答继续写 `[1]` / `依据：[1][2]`，哪怕这一轮根本没
检索、没联网。用户看到一排点了没反应的小方块，末尾那句「依据」更是无中生有。

这里做的是**确定性**兜底：本轮有多少来源是服务端知道的，模型不知道，所以由
服务端在落库前把指不到的编号删掉。前端 lib/citations.ts 有一份等价实现负责
显示层（历史消息也走那一份），两边规则必须保持一致，改一处要改另一处。

只删指不到的，不碰真引用；`[文案](url)` 这类 markdown 链接也不碰。
"""

from __future__ import annotations

import re
import unicodedata

# 联网编号：[W1] / [w3]
_WEB_TOKEN = re.compile(r"\s?\[W(\d{1,3})\]", re.IGNORECASE)
# 资料库编号：[1]；排除 [1](url) 这种 markdown 链接文案
_REF_TOKEN = re.compile(r"\s?\[(\d{1,3})\](?!\()")
# 编号删光之后只剩光杆前缀的行：依据：/ 参考资料：/ Sources:
_BARE_TAIL = re.compile(
    r"^\s*(?:\*\*)?\s*(?:依据|参考资料|参考来源|引用来源|来源|sources?)\s*[:：]\s*(?:\*\*)?\s*[\[\]\d\s,，、;；&]*$",
    re.IGNORECASE,
)


def strip_phantom_citations(
    text: str,
    *,
    has_kb: bool,
    web_ids: set[int] | None = None,
    kb_ids: set[int] | None = None,
) -> str:
    """删掉正文里指不到来源的引用编号与空「依据」行。

    Args:
        text: 助手回答原文。
        has_kb: 本轮是否真的有资料库来源。False 时所有 `[n]` 都视为凭空写的。
        web_ids: 本轮联网来源的编号集合。None / 空集时所有 `[Wn]` 都删。

    Returns:
        清理后的正文。没有任何可删内容时原样返回（不做 trim，避免动用户排版）。
    """
    if not text:
        return text
    ids = web_ids or set()
    # 暂存 Markdown 代码，避免引用清理将列表下标当作无效编号。
    code = []
    marker = "\0"
    while marker in text:
        marker += "\0"

    def protect(match):
        code.append(match.group())
        return f"{marker}{len(code)}{marker}"

    out = re.sub(r"```[\s\S]*?(?:```|\Z)|`[^`\n]*`", protect, text)
    original = out

    if ids:
        out = _WEB_TOKEN.sub(
            lambda m: m.group(0) if int(m.group(1)) in ids else "", out
        )
    else:
        out = _WEB_TOKEN.sub("", out)

    # 新回答有真实编号集合；旧记录只有 has_kb 时保留兼容行为。
    if not has_kb:
        out = _REF_TOKEN.sub("", out)
    elif kb_ids is not None:
        out = _REF_TOKEN.sub(lambda m: m.group(0) if int(m.group(1)) in kb_ids else "", out)

    if out == original:
        return text

    kept: list[str] = []
    for line in out.split("\n"):
        if _BARE_TAIL.match(line):
            continue
        kept.append(line.rstrip())
    out = "\n".join(kept)
    out = re.sub(r"\n{3,}", "\n\n", out)
    if code:
        out = re.sub(re.escape(marker) + r"(\d+)" + re.escape(marker),
                     lambda m: code[int(m[1]) - 1], out)
    return out.rstrip()


_VALUE = re.compile(
    r"(?<![\d.])(?:20\d{2}年\d{1,2}月\d{1,2}[日号]|\d{1,2}月\d{1,2}[日号]"
    r"|\d+(?:\.\d+)?\s*(?:%|元|个月|天|日|小时|分钟|册|本|次|分|年|人))"
)


def _values(text):
    normalized = unicodedata.normalize("NFKC", text)
    values = {re.sub(r"\s+", "", m.group()) for m in _VALUE.finditer(normalized)}
    # A day quoted without the year is still literally present in a full date.
    values.update(re.sub(r"^20\d{2}年", "", value) for value in list(values) if "月" in value)
    return values


def citation_warning(answer: str, passages: list[str], *, check_values: bool = True) -> str:
    """Conservative literal audit, not semantic entailment; never rewrites a claim."""
    if not answer or not passages:
        return ""
    text = re.sub(r"```[\s\S]*?```|`[^`\n]*`", "", answer)
    cited = {int(m[1]) for m in _REF_TOKEN.finditer(text)}
    invalid = cited - set(range(1, len(passages) + 1))
    missing_value = False
    if check_values:
        by_ref = [_values(p) for p in passages]
        for clause in re.split(r"[。！？；;，,\n]", text):
            # Web-backed or derived results cannot be checked against KB text alone.
            if _WEB_TOKEN.search(clause) or re.search(r"合计|相差|计算|换算|推算|平均|增加了|减少了", clause):
                continue
            refs = {int(m[1]) for m in _REF_TOKEN.finditer(clause)}
            if not refs or not all(1 <= i <= len(passages) for i in refs):
                continue
            values = _values(_REF_TOKEN.sub("", clause))
            if values - set().union(*(by_ref[i - 1] for i in refs)):
                missing_value = True
                break
    if invalid or missing_value:
        return "\n\n> 引用核对提示：部分引用编号或数值尚未在所引资料中核实，请对照原文。"
    return ""
