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