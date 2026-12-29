"""Research-only local evidence selection. No LLM calls or tool execution."""
import re
from collections.abc import Callable
from dataclasses import dataclass

from .pressure import wants_full


def features(text):
    words = re.findall(r"[\u4e00-\u9fff]+|[0-9]+|[a-zA-Z]+", text)
    return {w[i : i + 2] for w in words for i in range(len(w) - 1)}


def select(text, query, expand=False):
    """Extract in source order. Extra pass follows terms introduced by high-ranking passages."""
    lines = text.splitlines()
    keys = features(query)
    terms = list(map(features, lines))

    def best(keys, n):
        return sorted(
            (i for i, t in enumerate(terms) if t & keys), key=lambda i: (len(terms[i] & keys), i), reverse=True
        )[:n]

    hits = best(keys, 6)
    if not hits or re.search("全文|所有|逐条", query):
        return text
    if expand:
        extra = set().union(*(terms[i] for i in hits[:2])) - keys
        hits += best(extra, 6)
    indexes = {j for i in hits for j in range(max(0, i - 1), min(len(lines), i + 2))}
    excerpt = "\n".join(lines[i] for i in sorted(indexes))
    return excerpt if len(excerpt) < len(text) else text


# A compact excerpt cannot establish completeness for these document requests.
_COMBINE = re.compile(
    r"合计|共计|总计|总数|总额|一共|总共|加上|累计|汇总|分别|以及|同时|对比|差额|相差|"
    r"平均|比例|剩余|余额|净增|增幅|领取后|变化|比较|两者|各自|[、和]|"
    r"\b(?:combine|total|sum|difference|average|both|compare|and)\b", re.I
)
_LINK = re.compile(r"更正|另见|参见|下文|前文|修订|作废|变更|改为|以.{1,15}为准|见附[录表]|详见")
_GLOBAL = re.compile(r"逐项|列举|有哪些|完整|总结|概括|综述|每一|每个|所有|各条|归纳|复述")
_CONSTRAINT = re.compile(r"禁止|撤销|不得|作废|取消|失效|限制|只能|排除|不再|改为|换成")


@dataclass(frozen=True)
class Choice:
    text: str
    route: str


def choose(
    baseline: str,
    source: str,
    query: str,
    *,
    document: bool,
    count: Callable[[str], int] = len,
) -> Choice:
    """Pass one authorized page or one session only. Baseline must already fit.

    count may measure a serialized prompt locally. The default is a character
    heuristic. No fallback may silently cut a page or expand the existing budget.
    """
    original = Choice(baseline, "default")
    if not query.strip() or not source.strip() or not baseline.strip():
        return original
    if wants_full(query) or _GLOBAL.search(query):
        return original
    if document:
        # Require the actual bounded tool observation. Never recover hidden/truncated data.
        if source != baseline:
            return original
        if _COMBINE.search(query) or _LINK.search(source):
            return Choice(baseline, "whole-page")
    elif _COMBINE.search(query):
        return original

    # Reuse the archive search from the D arm. Preserve chronology and do not
    # replace a locally available constraint with an unrelated high-scoring hit.
    excerpt = select(source, query, expand=True)
    keys = features(query)
    if len(keys) < 2 or not excerpt.strip() or count(excerpt) >= count(baseline):
        return original
    lines = excerpt.splitlines()
    if max((len(features(line) & keys) for line in lines), default=0) < 2:
        return original
    selected = set(lines)
    for line in source.splitlines():
        if line not in selected and _CONSTRAINT.search(line) and features(line) & keys:
            return original
    return Choice(excerpt, "page-extract" if document else "archive-extract")
