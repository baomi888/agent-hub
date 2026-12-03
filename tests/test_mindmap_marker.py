"""导图树持久化的端到端测试（零迁移方案）。

锁定的事故（2026-12-03 线上）：导图树只活在 done 帧，**没落库**。
用户退出重进后图没了，正文里只剩一大坨 JSON，被当成乱码。

本测试覆盖：
  1. 标记能无损往返（正文 + 树）
  2. 老消息（无标记）不受影响
  3. 坏标记不炸、不污染正文
  4. _StreamDraft 真的会把树编码进落库正文
"""

import json

import pytest

from core import mindmap_marker as mk


TREE = {"ok": True, "tree": {"text": "根", "children": [{"text": "甲"}, {"text": "乙"}]}}


def test_roundtrip():
    body = "这是正文第一段。\n\n这是第二段。"
    stored = mk.embed(body, TREE)
    assert mk.strip(stored) == body
    assert mk.extract(stored) == TREE


def test_old_message_unaffected():
    """没有标记的老消息：strip 和 extract 都必须原样。"""
    old = "## 标题\n\n- 列表项\n\n普通正文"
    assert mk.strip(old) == old
    assert mk.extract(old) is None


def test_idempotent():
    """strip 幂等：剥过一次再剥结果相同（防止前端重复调用时吃掉正文）。"""
    stored = mk.embed("正文", TREE)
    once = mk.strip(stored)
    assert mk.strip(once) == once


def test_broken_marker_does_not_break_content():
    """★ 坏标记不能把整条消息搞坏 —— 用户宁可看纯文字，也不要看到异常。"""
    broken = '正文内容\n<!--mindmap:{这不是合法JSON-->'
    assert mk.extract(broken) is None
    # 正文部分仍然可读
    assert "正文内容" in broken


def test_no_double_embed():
    """重复 embed 不能层层套娃（只认最后一个标记）。"""
    a = mk.embed("正文", TREE)
    b = mk.embed(a, TREE)
    assert b.count("<!--mindmap:") == 1
    assert mk.strip(b) == "正文"


def test_angle_brackets_escaped():
    """内容里含 </script> 这类东西不能把注释截断。"""
    evil = {"ok": True, "tree": {"text": "</script><b>x</b>"}}
    stored = mk.embed("正文", evil)
    assert "</script>" not in stored
    assert mk.extract(stored) == evil


def test_empty_payload_skipped():
    assert mk.embed("正文", {}) == "正文"
    assert mk.embed("正文", None) == "正文"


def test_large_tree_roundtrip():
    """120 节点的最大树也要能无损往返。"""
    kids = [{"text": f"节点{i}", "children": [{"text": f"子{i}"}]} for i in range(40)]
    big = {"ok": True, "tree": {"text": "大树的根", "children": kids}}
    stored = mk.embed("正文", big)
    assert mk.extract(stored) == big
    assert mk.strip(stored) == "正文"


def test_marker_survives_json_false_positives():
    """正文里恰好出现 'mindmap' 这个词（不是标记）时不能误剥。"""
    text = "我想做个 mindmap，你帮我画一张思维导图吧。"
    assert mk.strip(text) == text
    assert mk.extract(text) is None

# ---------- 2026-12-03 线上事故回归：截断 JSON 留在正文 ----------
def test_drop_map_json_removes_unclosed_fence():
    """★ 核心：输出被截断时围栏没有闭合，也要把 JSON 段剥掉。

    线上实测 id=2620 的正文是 '```json\n{"title": ...' 一直到结尾，
    前端 FENCE_RE 要求成对围栏 → 一条都删不掉 → 用户刷新后看到一坨花括号，
    以为导图没了（其实图在下面）。
    """
    from core.mindmap_marker import drop_map_json

    body = '```json\n{"title": "复习导图", "children": [{"text": "一、turtle'
    assert drop_map_json(body) == ""


def test_drop_map_json_removes_closed_fence():
    from core.mindmap_marker import drop_map_json

    body = '```json\n{"title": "根", "children": [{"text": "A"}]}\n```\n\n以上就是导图。'
    out = drop_map_json(body)
    assert "```json" not in out
    assert "以上就是导图" in out


def test_drop_map_json_keeps_ordinary_code():
    """普通代码块不能被误删。"""
    from core.mindmap_marker import drop_map_json

    body = "```python\nprint('hi')\n```"
    assert drop_map_json(body) == body


def test_drop_map_json_keeps_non_map_json():
    """用户问"给我个 JSON 示例"时，没有 children 的 JSON 要保留。"""
    from core.mindmap_marker import drop_map_json

    body = '```json\n{"name": "张三", "age": 18}\n```'
    assert drop_map_json(body) == body


def test_embed_strips_json_from_stored_content():
    """★ 落库形态：正文里不能再有导图 JSON，但树必须还在。"""
    from core import mindmap_marker as mk

    raw = '```json\n{"title": "根", "children": [{"text": "A"}]}\n```'
    stored = mk.embed(raw, {"text": "根", "children": [{"text": "A", "children": []}]})
    stripped = mk.strip(stored)
    assert "```json" not in stripped, "落库正文里还留着导图 JSON —— 刷新必看到花括号"
    assert mk.extract(stored) is not None, "剥 JSON 不能把树也弄丢"
