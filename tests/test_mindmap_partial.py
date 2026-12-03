"""流式导图预览（mindmap_partial）的测试。

锁定的需求：用户反馈"出图过程中很长一段时间什么都看不到，豆包是一块块长出来的"。
根因是导图只在 done 帧发。这里验证 poll_partial_map：
  · 半截 JSON 不能抛异常（流式里抛一次就整轮失败）
  · 攒得不够多不重试（避免每个 token 跑正则拖慢流式）
  · 完整后能真的解析出树
"""

import sys

sys.path.insert(0, ".")


def _draft():
    from api.chat import _StreamDraft

    return _StreamDraft("uid", "sid", 1)


def test_partial_on_incomplete_json_does_not_raise():
    """★ 最重要：半截 JSON 必须安静返回 None，绝不能抛。"""
    d = _draft()
    d.text = "```json\n{\"title\": \"根\", \"children\": [{\"text\": \"甲\""
    got = d.poll_partial_map()
    # 半截给不出来是正常的；给出来了也行，但**不许抛异常**
    assert got is None or got.get("ok") is True


def test_partial_skips_when_no_fence():
    """正文里没有 ``` 时不该白跑解析。"""
    d = _draft()
    d.text = "这是一段普通回答，没有代码块。" * 20
    assert d.poll_partial_map() is None


def test_partial_skips_until_enough_new_text():
    """增长不足 120 字就不重试（性能保护）。"""
    d = _draft()
    d.text = "```json\n" + "x" * 50
    first = d.poll_partial_map()  # 第一次会试
    second = d.poll_partial_map()  # 没长够，直接 None
    assert second is None, "增长不足时不应该重复解析"
    assert first is None  # 半截解析不出来


def test_partial_parses_complete_tree():
    """JSON 完整后必须能解析出树。"""
    d = _draft()
    d.text = (
        "```json\n"
        '{"title": "Python 导图", "children": [{"text": "一、面向对象"}, '
        '{"text": "二、tkinter"}]}\n'
        "```"
    )
    got = d.poll_partial_map()
    assert got is not None, "完整 JSON 应该能解析"
    assert got["ok"] is True
    assert got["tree"]["text"] == "Python 导图"
    assert len(got["tree"]["children"]) == 2


def test_partial_grows_monotonically():
    """随着正文变长，预览能从"没有"变成"有"。"""
    d = _draft()
    # 第一步：只有开头
    d.text = "```json\n{\"title\": \"根\""
    assert d.poll_partial_map() is None
    # 第二步：补全
    d.text += (
        ', "children": [{"text": "子1 子1 子1 子1 子1"}, '
        '{"text": "子2 子2 子2 子2 子2"}]}\n```'
    )
    got = d.poll_partial_map()
    assert got is not None and got["tree"]["text"] == "根"