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


# ==================== 语义意图分类（2026-12-27）====================
# 正则只能命中字面带触发词的说法；"出几道 Kettle 的""来一套第三章的"
# 这类范围说法全部漏掉（用户实测：换章节出题永远失败）。语义路径的
# 宽闸门 + LLM 分类是正则的补集，不是替代。

import asyncio  # noqa: E402

from core import config  # noqa: E402
from service import practice_intent  # noqa: E402
from service.practice_intent import might_be_practice  # noqa: E402


class _FakeLLM:
    def __init__(self, content="", delay=0.0, error=None):
        self.content = content
        self.delay = delay
        self.error = error
        self.calls = 0

    async def ainvoke(self, messages):
        self.calls += 1
        if self.error is not None:
            raise self.error
        if self.delay:
            await asyncio.sleep(self.delay)
        return type("Resp", (), {"content": self.content})()


# ---- 闸门：正则漏掉但必须进分类的范围说法 ----
GATE_MUST_PASS = [
    "出几道 Kettle 的",
    "出5道 Kettle 的",
    "来一套 Kettle 章节的",
    "换一章出",
    "随机出5道题目",
    "练习",
    "再来一组",
    "考考我 Kettle 这一章",
]
GATE_MUST_SKIP = [
    "帮我总结第三章",
    "今天天气怎么样",
    "RAG 技术的核心思想是什么？",
    "",
]


@pytest.mark.parametrize("q", GATE_MUST_PASS)
def test_gate_passes_scope_phrases(q):
    assert might_be_practice(q) is True, f"范围说法漏进分类了：{q}"


@pytest.mark.parametrize("q", GATE_MUST_SKIP)
def test_gate_skips_unrelated(q):
    assert might_be_practice(q) is False, f"无关消息误进分类（白花一次调用）：{q}"


def test_gate_and_regex_are_a_partition_for_practice_button():
    """闸门是正则的补集：正则漏掉的范围说法必须被闸门接住，否则没人触发。"""
    for q in ("出几道 Kettle 的", "来一套 Kettle 章节的", "换一章出"):
        assert not detect_practice_intent(q) and might_be_practice(q), q


def test_classify_accepts_practice_with_params():
    llm = _FakeLLM(
        '{"practice": true, "scope": "Kettle 章节，不要哈杜", "query": "Kettle 数据清洗",'
        ' "source": "kb", "mode": "follow_up"}'
    )
    intent = asyncio.run(practice_intent.classify("出几道 Kettle 的", [], llm=llm))
    assert intent.practice is True
    assert intent.scope == "Kettle 章节，不要哈杜"
    assert intent.query == "Kettle 数据清洗"
    assert intent.source == "kb"
    assert intent.mode == "follow_up"


def test_classify_rejects_explanation():
    llm = _FakeLLM('{"practice": false, "scope": null, "query": null, "source": "auto", "mode": "new"}')
    intent = asyncio.run(practice_intent.classify("出题思路是什么", [], llm=llm))
    assert intent.practice is False


def test_class_failures_fall_back_to_no_practice():
    """超时/网络坏/格式坏/开关关：一律回落"不出题"，不能挡普通聊天。"""
    q = "出几道 Kettle 的"

    # 超时：delay 超过 PRACTICE_INTENT_TIMEOUT
    monkey_timeout = config.PRACTICE_INTENT_TIMEOUT
    config.PRACTICE_INTENT_TIMEOUT = 0.01
    try:
        slow = asyncio.run(practice_intent.classify(q, [], llm=_FakeLLM(delay=0.5)))
        assert slow.practice is False
    finally:
        config.PRACTICE_INTENT_TIMEOUT = monkey_timeout

    # 异常
    assert asyncio.run(practice_intent.classify(q, [], llm=_FakeLLM(error=RuntimeError("boom")))).practice is False
    # 格式坏
    assert asyncio.run(practice_intent.classify(q, [], llm=_FakeLLM("我觉得是出题"))).practice is False
    # 开关关：模型压根不该被调用
    enabled = config.PRACTICE_INTENT_ENABLED
    config.PRACTICE_INTENT_ENABLED = False
    try:
        llm = _FakeLLM()
        assert asyncio.run(practice_intent.classify(q, [], llm=llm)).practice is False
        assert llm.calls == 0
    finally:
        config.PRACTICE_INTENT_ENABLED = enabled


def test_classify_invalid_source_and_mode_fall_back_to_defaults():
    llm = _FakeLLM('{"practice": true, "source": "hack", "mode": "weird"}')
    intent = asyncio.run(practice_intent.classify("再来一组", [], llm=llm))
    assert intent.practice is True
    assert intent.source == "auto"
    assert intent.mode == "new"


def test_history_text_truncates_and_keeps_roles():
    history = [
        {"role": "user", "content": "x" * 400},
        {"role": "system", "content": "不该出现"},
        {"role": "assistant", "content": "回答"},
    ]
    text = practice_intent._history_text(history, limit=3, per_message=10)
    assert "不该出现" not in text
    assert "用户：" in text and "助手：回答" in text
    assert "x" * 11 not in text