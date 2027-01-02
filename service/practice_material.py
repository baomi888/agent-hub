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
from collections import defaultdict

from core.practice_evidence import (
    ChoiceEvidence,
    MaterialBlock,
    answer_sheet_title,
    choice_records,
    numbered_keys,
    sheet_target,
    source_title,
)

log = logging.getLogger(__name__)

# 纯追练短语：只有追练动词组合、没有任何主题词（"再来一组""再来一组同类""换一批"）。
_PURE_FOLLOWUP = re.compile(
    r"^\s*(再|换|下一|继续|来)([出一来]{0,2}[组批套章节道点些几]?)?(同类|题|练习|测验)?[吧呗呢。！!？?，,]*\s*$"
)
_EXPLICIT_KB = re.compile(r"(?:根据|按照|基于|从|参考|使用|用)[^。！？\n]{0,24}(?:资料库|知识库|题库)")


def requires_kb_material(question: str, intent=None) -> bool:
    if intent is not None and intent.source != "auto":
        return intent.source == "kb"
    return bool(_EXPLICIT_KB.search(question or ""))

# 指库出题的请求套话："帮我根据挂的资料库出5道原题"。"资料库/原题/几道"这些词
# 本身不是内容词，整句拿去检索只会命中噪声。剥干净后剩下的才是主题词；整句都是
# 套话时（用户挂了库直接说"出 5 道原题"），主题词回退成库名 —— 库名就是库的
# 主题，拿它检索命中的是库的代表性内容，"挂库 → 直接说出题"才真的从库里出。
_PRACTICE_NOISE = re.compile(
    r"(根据|按照|基于|围绕|结合|出自|来自|参考|针对)"
    r"|(帮我|麻烦|请大家?|给我|想要|我想|我要|随机)"
    r"|(我们|我|自己|咱们|你)的?"
    r"|(这个|那个|该|挂|绑定|公开|官方|上传|分享|刚才)(的)?(资料库|知识库|题库|库|文档|资料)"
    r"|(资料库|知识库|题库|库里|库)(里|里面|当中|中|中的|里的)?(的)?"
    r"|(里|里面|当中|中)(的)?(内容|资料|题目|原题|知识点|东西|全部|所有)"
    r"|(出|来|做|生成|考考|测测|考一考|测一测|考|测)(?=\s*(几|[0-9一二三四五六七八九十两]|第|[道个套组份卷题练习测验测试模拟考试]))"
    r"|(出|来|做|生成)\s*(几|[0-9一二三四五六七八九十两]+)?\s*(道|个|套|组|份|批)?\s*(练习|测验|测试|模拟|考试)?(题|题目|试题|试卷|卷|一下)"
    r"|(几|[0-9一二三四五六七八九十两]+)\s*(道|个|套|组|份|批)\s*(练习|测验|测试|模拟|考试)?(题|题目|试题|试卷|卷)?"
    r"|(原题|真题|练习题|题目|试题|试卷|练习|测验|测试|模拟题|题)"
    r"|(考考|测测|考一考|测一测)(我|下我)?"
    r"|(考|测)(我|下我)"
    r"|[。！!？?，,、\s]+"
)


def _topic_from_query(query: str) -> str:
    """剥掉出题请求套话，返回主题词；整句皆套话时返回空串。"""
    cleaned = _PRACTICE_NOISE.sub(" ", query or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" 　的。")
    # 单字主题（"点"这类剥离残渣）不配当检索词，宁可用库名兜底
    return cleaned if len(cleaned) >= 2 else ""

# 检索结果弱相关（low/medium）就不当材料：出题依据错了比没有依据更糟。
# 阈值与 build_sources / grounding_note 共用 RETRIEVE_* 配置，不另设一套。

# 答案邻近检索（2026-12-27）：主题检索可能把"题目"和"它的答案"切进不同块、
# 或答案段根本没进 top_k —— 模型见不到答案原文，只能自己解，出题照抄
# 材料标准答案的约束就落空。第二轮检索用主题词 + 答案关键词定向捞，只有
# 真含答案标记的块才收 —— 纯向量相似度不认内容，这个正则才是主闸门。
_ANSWER_MARK_RE = re.compile(
    r"(参考答案|正确答案|【答案】|标准答案|答案解析|答案\s*[:：是为]|解析\s*[:：])"
)


def _source_identity(metadata: dict) -> str:
    # 文件实际路径优先于展示名；同名文件不能共用答案。
    source = str(metadata.get("source_path") or metadata.get("source") or "")
    digest = metadata.get("original_digest")
    return f"{source}\0{digest}" if source and digest else source


def _document_key(doc) -> str:
    return _source_identity(doc.metadata)


def _exact_answer_sources(pipe, records, document_ids):
    """Bounded source lookup with version identity and exact exam-name indexing."""
    pending = [r for r in records if r.number and not r.answer]
    if not pending:
        return
    try:
        sources = pipe.list_sources()
        by_name = {s["name"]: s for s in sources}
        titles, sheets = defaultdict(list), defaultdict(list)
        for name in by_name:
            titles[source_title(name)].append(name)
            sheets[answer_sheet_title(name)].append(name)
        identities = {f"D{number}": key for key, number in document_ids.items()}
        pending_numbers: dict[tuple[str, str], set[str]] = defaultdict(set)
        for record in pending:
            pending_numbers[record.document, record.source].add(record.number)
        source_chunks = {}
        for (group, name), numbers in pending_numbers.items():
            if name not in by_name or by_name[name].get("chunks", 0) > 64:
                continue
            if name not in source_chunks:
                source_chunks[name] = pipe.get_source_chunks(name, include_identity=True)
            chunks = source_chunks[name]
            content = "\n\n".join(item["text"] for item in chunks
                                    if _source_identity({"source": name, **item}) == identities.get(group))
            if len(content) <= 16000 and numbers.intersection(numbered_keys(content)):
                yield name, content, group, group
        for title in dict.fromkeys(source_title(r.source) for r in pending):
            if not title or len(titles[title]) != 1 or len(sheets[title]) != 1:
                continue
            exam_name = titles[title][0]
            exam_chunks = source_chunks.get(exam_name)
            if not exam_chunks or len({_source_identity({"source": exam_name, **item}) for item in exam_chunks}) != 1:
                continue  # includes same display-name versions not in initial hits
            name = sheets[title][0]
            if by_name[name].get("chunks", 0) > 64:
                continue
            chunks = pipe.get_source_chunks(name, include_identity=True)
            if len({_source_identity({"source": name, **item}) for item in chunks}) != 1:
                continue  # multiple versions hidden behind one display name
            content = "\n".join(item["text"] for item in chunks)
            target = sheet_target(name, content, records)
            if target and len(content) <= 16000:
                yield name, content, target, None
    except Exception as exc:  # noqa: BLE001 - source lookup is auxiliary
        log.info("kb_material 精确答案表查找失败: %s", type(exc).__name__)


def is_pure_followup(question: str) -> bool:
    return bool(_PURE_FOLLOWUP.match(question or ""))


def kb_material(uid: str, kb_id: str, query: str, top_k: int = 12) -> str:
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
        hits = pipe.retrieve_with_score(query.strip(), top_k, uid)
        # Standalone answer keys supplement questions; their score cannot
        # authorize unrelated primary material.
        docs_scores = []
        for doc, score in hits:
            source = str(doc.metadata.get("source") or "")
            if answer_sheet_title(source) and not choice_records(
                MaterialBlock(_document_key(doc), source, doc.page_content)
            ):
                continue
            docs_scores.append((doc, score))
        if not docs_scores:
            return ""
        assessment = assess_grounding(docs_scores, query.strip())
        if assessment.get("weak"):
            log.info("kb_material 弱相关放弃 kb=%s q=%r strength=%s", kb_id, query[:40], assessment.get("strength"))
            return ""
        lines: list[str] = []
        document_ids: dict[str, int] = {}
        for i, (doc, score) in enumerate(docs_scores):
            key = _document_key(doc)
            src = str(doc.metadata.get("source") or "?")
            group = document_ids.setdefault(key, len(document_ids) + 1) if key else i + 1
            provenance = f" [文档D{group}]" if key else " [来源未知]"
            page = doc.metadata.get("page")
            loc = f" 第{page + 1}页" if page is not None else ""
            sim = _to_similarity(score)
            score_txt = f"（相关度 {sim:.2f}）" if sim is not None else ""
            # 不截片段：截断后出题模型只看到开头，出不了覆盖材料的题（kb_search 12-16 同教训）
            lines.append(f"【材料{i + 1}】{src}{loc}{score_txt}{provenance}\n{doc.page_content}")
        if not lines:
            return ""
        # 答案邻近检索：主题检索命中的块里若没有答案标记，捞答案段补进快照。
        # 失败/无命中静默跳过 —— 增益不是必需，绝不影响主材料。
        seen = {(_document_key(doc), doc.page_content) for doc, _ in docs_scores}
        records = ChoiceEvidence("\n\n".join(lines)).records
        added = 0
        for src, content, target, group in _exact_answer_sources(pipe, records, document_ids):
            if group is None:
                group = f"D{document_ids.setdefault(f'sheet:{src}', len(document_ids) + 1)}"
            added += 1
            lines.append(f"【答案解析{added}】{src} [文档{group}] [对应文档{target}]\n{content}")
            if added >= 3:
                break
        try:
            extra = pipe.retrieve_with_score(f"{query.strip()} 参考答案 解析 答案", 4, uid)
        except Exception as exc:  # noqa: BLE001
            log.info("kb_material 答案补充检索失败 kb=%s: %s", kb_id, type(exc).__name__)
            extra = []
        adjacent_limit = added + 3
        for doc, _score in extra:
            content = doc.page_content or ""
            key = _document_key(doc)
            if not content or not key or key not in document_ids or (key, content) in seen:
                continue
            if not _ANSWER_MARK_RE.search(content):
                continue
            src = doc.metadata.get("source", "?")
            seen.add((key, content))
            page = doc.metadata.get("page")
            loc = f" 第{page + 1}页" if page is not None else ""
            added += 1
            lines.append(f"【答案解析{added}】{src}{loc} [文档D{document_ids[key]}]\n{content}")
            if added >= adjacent_limit:
                break
        if added:
            log.info("kb_material 答案补充 +%d 块 kb=%s q=%r", added, kb_id, query[:40])
        material = "\n\n".join(lines)
        if "〔kbimg:" in material:
            from kb import kb_media, pipelines
            own = pipelines.owner_of(kb_id) == uid

            def available(match):
                library, filename = match.groups()
                if library != kb_id or (not own and not pipelines.media_shared(kb_id, filename)):
                    return ""
                return match[0] if kb_media.resolve_media(uid, kb_id, filename) else ""

            material = kb_media.MATERIAL_REF_RE.sub(available, material)
        return material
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
        if source != "kb" and is_pure_followup(question):
            return "", ""
        query = _contextual_query(question, history)
    # 剥套话（"根据挂的资料库出5道原题"→"）；剥完整句皆套话时主题词回退成
    # 库名，保证"挂库 → 直接说出题"确实先检索到库内容再出题。
    topic = _topic_from_query(query)
    if not topic:
        from kb import pipelines as _pipelines

        try:
            topic = (_pipelines.name_of(kb_id) or "").strip()
        except Exception:  # noqa: BLE001
            topic = ""
    if not topic:
        return "", ""
    return kb_material(uid, kb_id, topic), "资料库材料"
