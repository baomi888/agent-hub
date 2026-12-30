"""Research-only history index. No access to future requests, labels or API credentials."""

import math
import re
from collections import Counter
from dataclasses import dataclass

from .context import Scope
from .evidence_budget import features

PROTECT = re.compile("禁止|不得|撤销|不再允许|作废|取消授权")
STATE = re.compile("更正|改成|修订|更新|变更|替换")
IMPORTANT = re.compile("编号|预算|截止|上限|余额|待办|计划|登记|改为|发出|归还|入库|发放")


@dataclass(frozen=True)
class Fact:
    turn: int
    text: str
    salience: float


def extract(history):
    from core.context_compress import classify_text, compute_salience, outlier_score, singleton_ratio

    # These synthetic conversations contain short user records and long narrative lines.
    records = [
        (i, line.strip())
        for i, (user, _) in enumerate(history, 1)
        for line in user.splitlines()
        if 0 < len(line.strip()) <= 85 and (re.search(r"\d", line) or PROTECT.search(line))
    ]
    lines = [s for _, s in records]
    if len({i for i, _ in records}) != len(records):
        raise ValueError("fixture expects one short record per turn")
    facts = []
    for i, line in records:
        kind, emotion = classify_text(line)
        score = compute_salience(
            kind, emotion, singleton_ratio(line, "\n".join(lines)), outlier_score(line, [s for s in lines if s != line])
        )
        facts.append(Fact(i, line, score))
    return facts


def predict_messages(facts):
    return [
        dict(
            role="system",
            content="你负责为历史记录编索引。根据当前工作目标，预测用户以后最可能追问的五条记录，按优先级降序。每行仅写一个记录序号、竖线、一个自然的未来问题。不要写答案，不要编造事实。",
        ),
        dict(role="user", content="\n".join(f"{f.turn}|{f.text}" for f in facts)),
    ]


def parse(facts, response):
    known = {f.turn for f in facts}
    guesses = {}
    if response["stop"] == "stop":
        for line in response["answer"].splitlines():
            m = re.fullmatch(r"(\d{1,4})\s*[|｜]\s*(.{2,100})", line.strip())
            if m and (n := int(m[1])) in known:
                guesses.setdefault(n, m[2])
            if len(guesses) == 5:
                break
    return guesses


def rules(f):
    return (bool(STATE.search(f.text)), bool(IMPORTANT.search(f.text)), f.salience, f.turn)


def scorer(facts, query):
    """Local sparse bigram TF-IDF cosine, no encoder or external service."""
    counts = Counter(t for f in facts for t in features(f.text))

    def vector(text):
        return {t: 1 + math.log((1 + len(facts)) / (1 + counts[t])) for t in features(text)}

    def norm(v):
        return math.sqrt(sum(x * x for x in v.values())) or 1

    q = vector(query)

    def score(text):
        v = vector(text)
        return sum(q.get(t, 0) * v[t] for t in sorted(v)) / (norm(q) * norm(v))

    return score


@dataclass(frozen=True)
class Index:
    scope: Scope
    facts: tuple[Fact, ...]
    pinned: tuple[int, ...]
    hot: tuple[int, ...]
    aliases: dict[int, str]

    def select(self, scope, question, *, recover):
        if scope != self.scope:
            raise ValueError("different session or owner")
        hot = [f for f in self.facts if f.turn in self.hot]
        pinned = [f for f in self.facts if f.turn in self.pinned]
        similarity = scorer(hot + pinned, question)

        def rank(f):
            return (max(similarity(f.text), similarity(self.aliases.get(f.turn, ""))), f.turn)

        selected = pinned + sorted(hot, key=rank, reverse=True)[:3]
        support = max((similarity(f.text) for f in selected), default=0)
        # Rule thresholds are hypotheses fixed before inspecting outcomes.
        needs_more = support < 0.30 or bool(re.search("还剩|结存|余下|可用数量|盘点", question))
        lookup = recover and needs_more
        if lookup:
            match = scorer(self.facts, question)
            rest = [f for f in self.facts if f not in selected and match(f.text) > 0]
            selected.extend(sorted(rest, key=lambda f: (match(f.text), f.turn), reverse=True)[:3])
        return sorted(selected, key=lambda f: f.turn), lookup


def build(scope, facts, policy, aliases=None):
    pinned = tuple(f.turn for f in facts if PROTECT.search(f.text))
    ordinary = [f for f in facts if f.turn not in pinned]
    aliases = aliases or {}
    if policy == "recent":
        ordered = sorted(ordinary, key=lambda f: f.turn, reverse=True)
    elif policy in ("rules", "forecast"):
        priority = list(aliases) if policy == "forecast" else []
        ordered = sorted(
            ordinary, key=lambda f: (-priority.index(f.turn) if f.turn in priority else -100, rules(f)), reverse=True
        )
    else:
        raise ValueError("unknown policy")
    hot = tuple(f.turn for f in ordered[:5])
    return Index(
        scope, tuple(facts), pinned, hot, {n: aliases[n] for n in hot if n in aliases and policy == "forecast"}
    )
