"""截断 JSON 的宽容解析（2026-12-03 线上事故回归）。

事故：`max_tokens=2048` 装不下一份 40 节点的导图 JSON，输出被掐在
    '{"text": "循环 4 次 forward + right(90) 画正方形", "children":'
后果两个：
  ① 解析不出树 → 落库没有标记 → 用户刷新后导图消失
  ② 输出没结束 → 前端等不到 done，只能手动中断

这里锁死"截断也要尽量出图"的行为，并守住反向约束：
完整 JSON 必须原样优先命中，不能被修复逻辑带偏。
"""

import sys

sys.path.insert(0, ".")

import pytest

from core.mindmap import count_nodes, parse_model_output, repair_truncated


def _root(raw):
    n = parse_model_output(raw)
    return n.to_dict() if n else None


# ---- 截断场景：必须能出树，且保住已完成部分 ----
TRUNCATED = {
    "围栏内截断": (
        '```json\n{"title": "根", "children": [{"text": "A", "children": ['
        '{"text": "a1"}, {"text": "a2"}'
    ),
    "停在半句（最真实）": (
        '```json\n{"title": "Python 复习导图", "children": ['
        '{"text": "一、turtle 绘图", "children": ['
        '{"text": "基本用法", "children": [{"text": "导入 from turtle import *"}, '
        '{"text": "color、pensize"}]}, '
        '{"text": "典型绘图题", "children": [{"text": "边长 side = 150"}, '
        '{"text": "循环 4 次 forward'
    ),
    "无围栏截断": '{"title": "根", "children": [{"text": "A"}, {"text": "B"}',
}


@pytest.mark.parametrize("name,raw", list(TRUNCATED.items()))
def test_truncated_still_yields_tree(name, raw):
    """★ 核心：截断的 JSON 也要出树，不能整份作废。"""
    d = _root(raw)
    assert d is not None, f"{name}: 截断后彻底没图了"
    assert d["text"], f"{name}: 连根标题都没了"


def test_truncated_keeps_completed_nodes():
    """停在半句时，已经写完的节点必须保住（不是只剩一个根）。"""
    raw = TRUNCATED["停在半句（最真实）"]
    n = parse_model_output(raw)
    assert n is not None
    assert count_nodes(n) >= 5, f"只保住 {count_nodes(n)} 个节点，太少了"


# ---- 反向：完整输入不能被修复逻辑带偏 ----
def test_complete_json_parsed_exactly():
    d = _root('```json\n{"title": "根", "children": [{"text": "A"}, {"text": "B"}]}\n```')
    assert d and d["text"] == "根"
    assert [c["text"] for c in d["children"]] == ["A", "B"]


def test_text_around_fence_still_works():
    """模型常加开场白/结尾语，不能因此解析失败。"""
    d = _root('好的：\n```json\n{"title": "根", "children": [{"text": "A"}]}\n```\n希望有帮助')
    assert d and d["text"] == "根"


# ---- repair_truncated 本身 ----
def test_repair_balances_brackets():
    out = repair_truncated('{"a": [{"b": 1}, {"c": 2}')
    assert out.endswith("]}")
    import json

    json.loads(out)  # 不抛即为合法


def test_repair_gives_up_on_garbage():
    """完全不成形的输入返回空串，而不是瞎补。"""
    assert repair_truncated("没有任何 json") == ""
    assert repair_truncated("") == ""


def test_no_tree_for_plain_answer():
    """普通文字回答不能凭空产生导图。"""
    assert parse_model_output("这是一段普通回答，没有 JSON。") is None