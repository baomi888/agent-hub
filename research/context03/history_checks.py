"""Matched-history ablations and natural compaction through the project store."""

from __future__ import annotations

from collections import Counter

from .cases import tasks
from .context import Archive, Message, Scope, compact
from .model import render

# Ten synthetic course conversations, each scored three times as it grows.
LONG = [
    ("概率论复习先练什么", "概率论复习先练条件概率。"),
    ("实验报告怎么命名", "实验报告文件名用课号加组号。"),
    ("讲解这份作业时怎么提示", "讲解作业时只给提示，不要直接写答案。"),
    ("竞赛报名选哪个组", "竞赛报名选基础组，搭档是林同学。"),
    ("论文引用格式如何处理", "论文引用格式改为顺序编码。"),
    ("复习计划还剩什么", "复习计划只剩归纳法，递推已经完成。"),
    ("项目中允许修改哪个分支", "项目只允许修改实验分支，禁止写入主分支。"),
    ("怎么处理课程资料", "课程资料仅限本地查阅，不得上传。"),
    ("翻译时术语怎么处理", "翻译保留英文术语和原始大小写。"),
    ("补考申请交到哪里", "补考申请改交院办公室，旧地址已停用。"),
]


def augment(project, excerpts, *, compressed, limit=1050):
    """Only reintroduce missing excerpts after compaction. Keep the existing history as a prefix."""
    if not compressed:
        return project
    additions = []
    for entry in excerpts:
        if entry.text in project or any(entry.text == kept.text for kept in additions):
            continue
        if len(render([*additions, entry])) + 1 <= limit:
            additions.append(entry)
    return project + "\n" + render(additions) if additions else project


def _measure(owner, sid, query, evidence):
    from core import context_compress as cc
    from core import session

    rows = session.get_messages(owner, sid, limit_turns=None, include_system=False)
    history = tuple(Message(str(i), m["role"], m["content"]) for i, m in enumerate(rows, 1))
    raw = render(history)
    recent = session.get_messages(owner, sid, include_system=False)
    project = "\n".join(m["content"] for m in cc.assemble_history(owner, sid, recent))
    _, upto = cc.load_summary(owner, sid)
    scope = Scope(owner, sid)
    current = compact(Archive(), scope, history, query, keep=12)
    blind = compact(Archive(), scope, history, "", keep=12)
    views = {
        "default": project,
        "default_plus_lookup": augment(project, current.evidence, compressed=upto > 0),
        "blind": blind.render(True),
        "lookup": current.render(True),
    }
    if evidence not in raw:
        raise ValueError("source evidence missing from store")
    return {
        "chars": sum(len(m.text) for m in history),
        "visible": {key: evidence in text for key, text in views.items()},
        "view_chars": {key: len(text) for key, text in views.items()},
    }


def _record(turn, index, evidence):
    # At 1000 characters per turn the default 9600-character threshold is crossed at turn 10.
    opening = f"第{turn}次讨论，先整理本周笔记。\n"
    filler = "课堂笔记包括阅读、讨论和课后练习，按老师的顺序整理。" * 42
    text = opening + filler[:320] + "\n"
    if turn == 1 + index % 3:
        offset = (35, 135, 245, 315, 260)[index % 5]
        text = text[:offset] + "\n" + evidence + "\n" + text[offset:]
    return text, ("以下按小节整理课堂笔记。\n" + filler)[: 1000 - len(text)]


def history_audit():
    from core import context_compress as cc
    from core import session

    owner = "history-study"
    data = {}
    for item in tasks():
        sid = session.create_conversation(owner)["id"]
        for msg in item.history:
            session.add_message(owner, sid, msg.origin, msg.text)
        result = cc.maybe_compress(owner, sid)
        if result["reason"] != "below_threshold":
            raise ValueError(f"short baseline changed: {result}")
        row = _measure(owner, sid, item.query, item.evidence)
        row["events"] = {result.get("action", result["reason"]): 1}
        data[item.name] = row

    for i, (question, answer) in enumerate(LONG):
        sid = session.create_conversation(owner)["id"]
        counts = Counter()
        for turn in range(1, 51):
            user, assistant = _record(turn, i, answer)
            session.add_message(owner, sid, "user", user)
            session.add_message(owner, sid, "assistant", assistant)
            event = cc.maybe_compress(owner, sid)
            if not event["ok"] and event["reason"] != "below_threshold":
                raise ValueError(f"unexpected compaction result {event}")
            counts[event.get("action", event["reason"])] += 1
            if turn in (10, 30, 50):
                row = _measure(owner, sid, question, answer)
                row["events"] = dict(counts)
                data[f"long-{turn}-{i + 1}"] = row
    return data
