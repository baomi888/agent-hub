"""Compare deterministic reading policies before scoring, including repeated request overhead."""

from __future__ import annotations

import json
import re
from unittest.mock import patch

from . import challenge, documents
from .context import Archive, Message, Scope, terms
from .pressure import ModelProfile, preview, recover, route, wants_full

# Additional stress fixtures. Keep separate from the eight examples used to design the fallback.
PROBES = [
    ("机房值班电话", "机房值班电话是七三一。", "研讨室照常开放。", ("七三一",)),
    ("毕业证领取地点", "毕业证领取地点在南楼。", "最新通知改在东馆。", ("东馆",)),
    ("选修课退选时间", "选修课退选时间请咨询教务处。", "本学期网上操作限周二上午。", ("周二上午",)),
    ("暑期课程的费用和申请渠道", "暑期课程费用为六百元。", "申请渠道为教务网站。", ("六百元", "教务网站")),
    ("归还钥匙找谁", "寄存柜仅限当日使用。", "归还钥匙找陈老师。", ("陈老师",)),
    ("列出所有班车停靠点", "始发站为西区。", "终点是图书馆。", ()),
]

_DEPENDENCY = re.compile(r"更正|作废|见后文|下文|修订|改为|改在|延期|调整|最新|另见|变更|以.{1,12}为准")


def conservative(archive, scope, record, query, profile, overhead):
    """Return the whole observation for corrections, cross references or compound questions."""
    if _DEPENDENCY.search(record.text) or re.search(r"和|以及|分别|同时|、|\band\b", query, re.I):
        if profile.count(record.text) > profile.window - profile.reserved - overhead:
            raise ValueError("whole observation exceeds the study budget")
        archive.save(scope, (record,))
        return record
    return route(archive, scope, record, query, profile, overhead)


def observations(mode, source, query):
    """No access to the expected answer, offset, fixture ID or task category."""
    archive = Archive()
    scope = Scope("lab", "reader")
    msg = Message("m1", "tool", source, "call-1")
    # The same page fits in all groups. Character caps govern selection, token counts come afterwards.
    profile = ModelProfile(12000, 0, len)
    if len(source) > profile.window:
        raise ValueError("only single-page inputs supported")
    if mode == "full":
        return [msg.text]
    if mode in ("single", "conservative"):
        fn = route if mode == "single" else conservative
        return [fn(archive, scope, msg, query, profile, 0).text]
    if mode != "preview":
        raise ValueError(mode)
    first = preview(archive, scope, msg, profile, 0)
    full = wants_full(query)
    matched = max((len(terms(query) & terms(line)) for line in first.text.splitlines()), default=0)
    if not full and matched >= 2:
        return [first.text]
    extra = recover(archive, scope, first, "" if full else query, profile.window if full else 600)
    return [first.text, extra.text]


def request_template():
    """Capture the project KB-enabled configuration at graph construction, with no network calls."""
    from langchain_core.utils.function_calling import convert_to_openai_tool

    from agent import builder

    with (
        patch.dict(builder._AGENT_CACHE, clear=True),
        patch.object(builder, "get_llm"),
        patch.object(builder, "create_agent", side_effect=lambda **kw: kw),
    ):
        config = builder.build_agent(has_kb=True, use_web=False)
    # Normalize the per-process random watermark only in the local measurement copy.
    prompt = config["system_prompt"].replace(builder.prompt_security.canary(), "study-watermark-00000000")
    schemas = [convert_to_openai_tool(t) for t in config["tools"]]
    return prompt, schemas


def _serialize(messages, schemas):
    return json.dumps({"messages": messages, "tools": schemas}, ensure_ascii=False, separators=(",", ":"))


def request_inputs(count, template, query, parts, mode):
    system, schemas = template
    if mode == "preview":
        schemas = [
            *schemas,
            {
                "type": "function",
                "function": {
                    "name": "read_archive",
                    "description": "Read the full observation or find a relevant passage.",
                    "parameters": {
                        "type": "object",
                        "properties": {"ref": {"type": "string"}, "query": {"type": "string"}},
                        "required": ["ref", "query"],
                    },
                },
            },
        ]
    messages = [{"role": "system", "content": system}, {"role": "user", "content": query}]
    totals = [count(_serialize(messages, schemas))]
    for i, part in enumerate(parts):
        name = "read_archive" if i else "kb_read_file"
        args = {"ref": "archive-1", "query": "" if wants_full(query) else query} if i else {"source": "course.txt"}
        call = {
            "id": f"call-{i + 1}",
            "type": "function",
            "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)},
        }
        messages.append({"role": "assistant", "content": "", "tool_calls": [call]})
        messages.append({"role": "tool", "tool_call_id": call["id"], "content": part})
        totals.append(count(_serialize(messages, schemas)))
    return totals


def measure(count):
    template = request_template()
    result = {}
    for group, fixtures in (("original", documents.CASES), ("challenge", challenge.CASES), ("extra", PROBES)):
        rows = []
        for i, fixture in enumerate(fixtures):
            if group == "original":
                source, query, needle = documents.fixture(*fixture)
                required = (needle,)
            else:
                query, early, late, required = fixture
                source = challenge.source_text(early, late)
            row = {"id": fixture[0] if group == "original" else str(i + 1)}
            for mode in ("full", "preview", "single", "conservative"):
                parts = observations(mode, source, query)
                inputs = request_inputs(count, template, query, parts, mode)
                row[mode] = {
                    "inputs": inputs,
                    "visible": all(any(s in part for part in parts) for s in (required or (source,))),
                }
            rows.append(row)
        result[group] = rows
    return result
