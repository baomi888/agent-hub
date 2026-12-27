"""出题意图的语义判定（2026-12-27）。

背景：正则触发（service/practice.py detect_practice_intent）只能命中字面
带触发词的说法，「考考我 Kettle」「来一套第三章的」「换一章出」这类说法
全部漏掉 —— 用户实测：限定范围/章节/资料库时，agent 检索到了但永远不出
练习卡。

这里照 core/router.py 的模式做一次轻量 LLM 判定：宽闸门正则先滤掉明显
无关的消息（零成本），剩下的交给小模型判。任何失败（超时/网络/格式坏）
一律回落"不出题"，绝不因为分类器挂掉把普通聊天挡住。

与 router 的分工：router 判的是"这轮话怎么答"（workflow/agent），这里判
的是"这轮话要不要出题"—— 出题走独立旁路（api/practice_review.py），
路由器根本看不到它，所以必须单独判。
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass

from core import config

log = logging.getLogger(__name__)

# 宽闸门：宁可多放进去分类（误放只多一次 3 秒内的小调用），也不能漏。
# 只做字面粗筛，判定交给模型。注意它和 detect_practice_intent 的分工：
# 这里命中 ≠ 出题，只是"值得让模型看一眼"。
# ★ "出几道 Kettle 的"这类【范围说法】没有"题"字也必须进门 —— 用户实测
#   漏掉它等于换章节出题永远失败。裸"出 X 的"（"出结果了吗"）太常见，不进门。
_MIGHT_BE_PRACTICE = re.compile(
    r"题目|试题|出题|做题|刷题|练习|测验|测试|考卷|试卷|考考|测测|考一考|测一测|练一练"
    r"|来一套|出一套|来一组|出一组|下一组|下一批|换一批|换一章|换个章节|下一章"
    r"|变式|几道|一道题|考我|测我|出\s*\d+\s*道|[一二三四五六七八九十]+\s*道|quiz|exercise",
    re.I,
)

VALID_SOURCES = ("kb", "web", "conversation", "auto")
VALID_MODES = ("new", "variant", "follow_up")

INTENT_SYSTEM = """你是练习题意图分类器。结合对话历史判断用户最新这句话是不是在要求出题
（包括：出练习题/测验、根据资料库出题、联网搜资料再出题、对之前的内容出变式、
换个章节出题、随机出题）。
求解答、求讲解、问概念、闲聊都不算出题。
短指令（如"换一章""出 Kettle 的""再来一组"）如果发生在刚出过题的语境里，就算出题要求。

只输出一行 JSON，不要解释、不要代码块：
{"practice": true或false,
 "scope": "用户指定的章节/主题范围（含要排除的内容），没有就 null",
 "query": "适合拿去知识库检索的关键词或短句（从这句话和对话里总结当前学习主题），没有明确主题就 null",
 "source": "kb|web|conversation|auto", "mode": "new|variant|follow_up"}
- source：明确要联网搜索时 web；明确说根据对话/刚才讲的内容时 conversation；提到资料库/我的文档时 kb；其余 auto
- mode：要同类变式/类似题时 variant；延续上一组但换范围（换章节/换一批）时 follow_up；全新出题 new"""


@dataclass(frozen=True)
class PracticeIntent:
    """一次出题意图判定。

    practice : 是否出题（false 时其余字段无意义，调用方走普通聊天）
    scope    : 用户指定的范围（章节/主题/排除项），原样摘取
    query    : 检索用关键词（分类器从上下文总结，比原话更适合检索）
    source   : kb=资料库 / web=联网 / conversation=对话内容 / auto=自动
    mode     : new=全新 / variant=变式 / follow_up=延续上一组换范围
    """

    practice: bool
    scope: str | None = None
    query: str | None = None
    source: str = "auto"
    mode: str = "new"


def might_be_practice(question: str) -> bool:
    """宽闸门：字面沾到出题相关的词才值得花一次模型调用。"""
    return bool(question) and bool(_MIGHT_BE_PRACTICE.search(question))


def _clean(value) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value[:120] or None


def _parse(raw: str) -> PracticeIntent | None:
    """从模型输出里抠出约定 JSON。非约定格式一律 None 交给兜底。"""
    match = re.search(r"\{.*\}", raw or "", re.S)
    if not match:
        return None
    try:
        obj = json.loads(match.group(0))
    except (ValueError, TypeError):
        return None
    if not isinstance(obj, dict):
        return None
    source = str(obj.get("source", "auto")).strip().lower()
    mode = str(obj.get("mode", "new")).strip().lower()
    return PracticeIntent(
        practice=obj.get("practice") is True,
        scope=_clean(obj.get("scope")),
        query=_clean(obj.get("query")),
        source=source if source in VALID_SOURCES else "auto",
        mode=mode if mode in VALID_MODES else "new",
    )


def _history_text(history: list[dict], limit: int = 8, per_message: int = 160) -> str:
    lines: list[str] = []
    for message in history[-limit:]:
        role = message.get("role")
        content = message.get("content")
        if role not in ("user", "assistant") or not isinstance(content, str) or not content.strip():
            continue
        lines.append(f"{'用户' if role == 'user' else '助手'}：{content[:per_message]}")
    return "\n".join(lines) or "（无）"


async def classify(question: str, history: list[dict], llm=None) -> PracticeIntent:
    """语义判定。任何失败都回落"不出题"：分类器挂了不能挡普通聊天。

    为什么连"建客户端"都要在 try 里：get_llm() 缺 key、base_url 写错时
    会直接抛（与 core/router.py decide 同一条教训）。
    """
    if not config.PRACTICE_INTENT_ENABLED:
        return PracticeIntent(practice=False)
    try:
        if llm is None:
            from core.llm import get_llm

            llm = get_llm(temperature=0.0, max_tokens=config.PRACTICE_INTENT_MAX_TOKENS)
        from langchain_core.messages import HumanMessage, SystemMessage

        messages = [
            SystemMessage(content=INTENT_SYSTEM),
            HumanMessage(
                content=f"【对话历史】\n{_history_text(history)}\n\n【用户最新消息】\n{question}"
            ),
        ]
        response = await asyncio.wait_for(llm.ainvoke(messages), timeout=config.PRACTICE_INTENT_TIMEOUT)
        content = getattr(response, "content", "")
        if isinstance(content, list):
            # 兼容多模态 content list：只取文本段（与 router 同口径）
            content = "".join(
                p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text"
            )
        intent = _parse(str(content or ""))
    except Exception as e:  # noqa: BLE001 —— 超时/网络/鉴权/取消一律降级
        log.info("practice_intent=fallback reason=%s q=%r", type(e).__name__, question[:40])
        return PracticeIntent(practice=False)

    if intent is None:
        log.info("practice_intent=fallback reason=bad_format q=%r", question[:40])
        return PracticeIntent(practice=False)
    log.info(
        "practice_intent=%s source=%s mode=%s scope=%r query=%r",
        intent.practice,
        intent.source,
        intent.mode,
        intent.scope,
        intent.query,
    )
    return intent
