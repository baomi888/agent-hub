"""出题旁路的资料检索（2026-12-27）。

此前出题只看会话历史快照（service/practice.py freeze_source_snapshot），
知识库完全不在场 —— 用户指定「出 Kettle 的题」时模型手里没有 Kettle 材料，
只能拿上一章的历史出"变式"。这里把普通聊天的检索能力接进出题旁路。

三条规矩：
· 全部降级安全：检索失败返回空串，出题退回历史快照，绝不因为检索把出题打挂；
· 质量闸门复用 assess_grounding（和 build_sources 同一阈值）：弱相关的片段
  不配当出题依据 —— 拿噪声材料出题比不出材料更危险；
· 纯追练短语（"再来一组"）没有主题词，拿它检索只会命中垃圾，直接不检索。
"""

from __future__ import annotations

import logging
import re

log = logging.getLogger(__name__)

# 纯追练短语：只有追练动词组合、没有任何主题词（"再来一组""再来一组同类""换一批"）。
_PURE_FOLLOWUP = re.compile(
    r"^\s*(再|换|下一|继续|来)([出一来]{0,2}[组批套章节道点些几]?)?(同类|题|练习|测验)?[吧呗呢。！!？?，,]*\s*$"
)

# 检索结果弱相关（low/medium）就不当材料：出题依据错了比没有依据更糟。
# 阈值与 build_sources / grounding_note 共用 RETRIEVE_* 配置，不另设一套。


def is_pure_followup(question: str) -> bool:
    return bool(_PURE_FOLLOWUP.match(question or ""))


def kb_material(uid: str, kb_id: str, query: str, top_k: int = 6) -> str:
    """从指定知识库检索出题材料；来源格式与 agent 工具 kb_search 同口径。

    弱相关（assess_grounding 判 weak）时返回空串 —— 让出题退回历史快照，
    也不要拿沾边的片段冒充"资料库里的题"。
    """
    if not uid or not kb_id or not (query or "").strip():
        return ""
    try:
        from kb import pipelines
        from kb.rag_core import _to_similarity, assess_grounding

        # allow_public：绑定的可能是别人公开的库，只读检索放行（与 kb_search 同边界）
        pipe = pipelines.get_or_create(uid, kb_id, allow_public=True)
        if pipe.peek() == 0:
            return ""
        docs_scores = pipe.retrieve_with_score(query.strip(), top_k, uid)
        if not docs_scores:
            return ""
        assessment = assess_grounding(docs_scores)
        sims = [_to_similarity(score) for _, score in docs_scores]
        if any(sim is not None for sim in sims) and assessment.get("weak"):
            log.info("kb_material 弱相关放弃 kb=%s q=%r strength=%s", kb_id, query[:40], assessment.get("strength"))
            return ""
        lines: list[str] = []
        for i, (doc, score) in enumerate(docs_scores):
            src = doc.metadata.get("source", "?")
            page = doc.metadata.get("page")
            loc = f" 第{page + 1}页" if page is not None else ""
            sim = _to_similarity(score)
            score_txt = f"（相关度 {sim:.2f}）" if sim is not None else ""
            # 不截片段：截断后出题模型只看到开头，出不了覆盖材料的题（kb_search 12-16 同教训）
            lines.append(f"【材料{i + 1}】{src}{loc}{score_txt}\n{doc.page_content}")
        return "\n\n".join(lines)
    except Exception as exc:  # noqa: BLE001
        log.warning("kb_material 异常 kb=%s: %s: %s", kb_id, type(exc).__name__, exc)
        return ""


def web_material(query: str, max_results: int = 6) -> str:
    """联网搜索出题材料；复用 agent 工具的 Serper 通道（_search_organic）。"""
    if not (query or "").strip():
        return ""
    try:
        from agent.tools import _search_organic

        err, data, _usable = _search_organic(query.strip(), max_results)
        organic = (data or {}).get("organic") or []
        if err or not organic:
            return ""
        lines: list[str] = []
        for i, item in enumerate(organic[:max_results]):
            title = str(item.get("title") or "").strip()
            snippet = str(item.get("snippet") or "").strip()
            link = str(item.get("link") or "").strip()
            if not (title or snippet):
                continue
            lines.append(f"【网页{i + 1}】{title}\n{snippet}\n来源：{link}")
        return "\n\n".join(lines)
    except Exception as exc:  # noqa: BLE001
        log.warning("web_material 异常: %s: %s", type(exc).__name__, exc)
        return ""


def _contextual_query(question: str, history: list[dict]) -> str:
    """短追问（"随机出5道题"）依赖上下文时改写成可检索的主题句。

    复用 RAG 链路的 rewrite_query：needs_rewrite 自己会判"有没有历史、
    值不值得改写"，失败原样返回 —— 改写是增益不是必需。
    """
    from kb.rag_core import needs_rewrite, rewrite_query

    if not needs_rewrite(question, history):
        return question
    return rewrite_query(question, history)


def build_practice_material(
    uid: str,
    kb_id: str | None,
    question: str,
    history: list[dict],
    intent=None,
) -> tuple[str, str]:
    """决定这一轮出题用什么材料。返回 (材料文本, 材料来源标签)；空串 = 不检索。

    intent 是 service.practice_intent.PracticeIntent（语义路径才有）；
    按钮/正则路径 intent=None，查询从原话 + 对话改写推导。
    """
    question = (question or "").strip()
    source = intent.source if intent is not None else "auto"
    if source == "conversation":
        return "", ""
    if source == "web":
        scope = intent.scope if intent is not None and intent.scope else ""
        return web_material(scope or question), "联网搜索资料"

    if not kb_id:
        return "", ""
    query = ""
    if intent is not None:
        query = intent.query or intent.scope or ""
    if not query:
        # 纯追练短语（"再来一组"）没有主题词，检索只会命中垃圾 —— 退回历史快照。
        if is_pure_followup(question):
            return "", ""
        query = _contextual_query(question, history)
    if not (query or "").strip():
        return "", ""
    return kb_material(uid, kb_id, query), "资料库材料"
