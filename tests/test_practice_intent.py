"""练习意图识别的测试（2026-12-03 修）。

事故：`_REQUEST` 正则要求"给我|出"后面**直接接数量词**，于是
"给我出几道练习题"（给我 + 出 + 几道）匹配不上 —— 练习卡永远不触发。
用户原话正是这个说法，所以线上感觉"练习功能是坏的"。

这里把"用户会怎么说"钉死，防止以后改正则又漏。
同时守住反向：问知识点、否定句、问"怎么出题"都不能误触发。
"""

import sys

sys.path.insert(0, ".")

import pytest

from service.practice import detect_practice_intent


# ---- 必须触发（用户真实会这么说）----
SHOULD_HIT = [
    "给我出几道练习题",
    "帮我出几道练习题",
    "出几道练习题",
    "给我几道练习题",
    "来几道练习题",
    "出几道题",
    "给我出5道题",
    "帮我出3道单选题",
    "来点填空题",
    "我想做题",
    "出题",
    "考考我",
    "生成练习",
    "给我5道题",
    "帮我出5道判断题",
    "再来一组",
]


# ---- 绝不能触发（问知识 / 否定 / 元问题 / 解题）----
SHOULD_MISS = [
    "第三章讲了什么",
    "Python 面向对象是什么",
    "不要给我出题",
    "先不用出题了",
    "如何出题",
    "出题思路",
    "这道题怎么做",
    "题目解析一下",
    "什么是封装",
    # ★ 2026-12-16 线上实测：这两句被误判成出题，错出了两张练习卡
    "帮我解答判断题，要详细解释，根据课本内容",
    "给我全部的题目和解析",
    "把答案替换之后给我全部的解析",
    "我要的是复习资料里的判断题及其答案解析",
    "帮我讲解一下这几道判断题",
    "我需要这些题的答案",
]


@pytest.mark.parametrize("q", SHOULD_HIT)
def test_hits(q):
    assert detect_practice_intent(q) is True, f"该触发却漏了：{q}"


@pytest.mark.parametrize("q", SHOULD_MISS)
def test_misses(q):
    assert detect_practice_intent(q) is False, f"不该触发却命中了：{q}"


def test_non_string_is_safe():
    """流式里 question 可能是 None（不是 str），不能抛。"""
    assert detect_practice_intent(None) is False  # type: ignore[arg-type]
    assert detect_practice_intent("") is False


def test_quoted_command_ignored():
    """引号里提到"出题"不算指令（避免把讨论当成命令）。"""
    assert detect_practice_intent("“出几道练习题”这句话是什么意思") is False