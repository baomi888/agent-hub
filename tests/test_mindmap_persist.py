"""验证 _StreamDraft 真的把导图树编码进了落库正文。

这是"退出重进还能看到图"的最后一环，必须单独验：
前一步测了标记本身，这一步测**draft 会不会真的调用它**。
"""

import sys

sys.path.insert(0, ".")


def test_draft_embeds_tree_into_stored_content():
    from api.chat import _StreamDraft
    from core import mindmap_marker as mk

    # 构造一个不碰数据库的 draft：只测 _clean_text 的编码行为
    d = _StreamDraft("uid", "sid", 1)
    d.text = "这是正文。"
    tree = {"ok": True, "tree": {"text": "根", "children": [{"text": "甲"}]}}

    # 没有树时：正文原样
    plain = d._clean_text()
    assert "<!--mindmap:" not in plain
    assert plain == "这是正文。"

    # 挂上树后：正文末尾多出隐藏标记
    d.mindmap_tree = tree
    d._blocks_stripped = False  # 重算一次
    with_tree = d._clean_text()
    assert "<!--mindmap:" in with_tree
    # 关键：剥掉标记后正文一字不差
    assert mk.strip(with_tree) == "这是正文。"
    # 关键：能原样取回
    assert mk.extract(with_tree) == tree


def test_draft_without_tree_unchanged():
    """不挂树时，落库正文必须与改动前完全一致（零影响）。"""
    from api.chat import _StreamDraft

    d = _StreamDraft("uid", "sid", 1)
    d.text = "普通回答，没有导图。"
    before = d._clean_text()
    d._blocks_stripped = False
    after = d._clean_text()
    assert before == after == "普通回答，没有导图。"
    assert "<!--mindmap:" not in after

def test_clean_text_falls_back_to_parsing_body():
    """★ 2026-12-03 线上事故回归：hybrid/agent 分支不赋 mindmap_tree。

    实测线上库 0 条带标记，但正文里躺着完整 json —— 用户一刷新图就没了。
    这里锁死：即使 mindmap_tree 从未被赋值，_clean_text 也要自己解析正文并落标记。
    """
    from api.chat import _StreamDraft
    from core import mindmap_marker

    d = _StreamDraft("uid", "sid", 1)
    assert d.mindmap_tree is None, "前提：这个分支没人给它赋过树"
    d.text = (
        "这是正文。\n\n```json\n"
        '{"title": "根节点", "children": [{"text": "甲"}, {"text": "乙"}]}\n'
        "```"
    )
    out = d._clean_text()
    assert "<!--mindmap:" in out, "正文里有树却没落标记 —— 刷新必丢图"
    tree = mindmap_marker.extract(out)
    assert tree and tree.get("text") == "根节点"
    # 正文本身不能被吃掉
    assert "这是正文" in out


def test_clean_text_no_tree_no_marker():
    """普通回答不能凭空多出标记。"""
    from api.chat import _StreamDraft

    d = _StreamDraft("uid", "sid", 1)
    d.text = "这只是一段普通回答，没有导图。"
    out = d._clean_text()
    assert "<!--mindmap:" not in out
