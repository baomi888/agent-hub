"""出题材料检索与快照分节的测试（2026-12-27）。

用户实测的病灶：出题旁路只看会话历史快照，知识库完全不在场 ——
指定「出 Kettle 的题」时模型手里没有 Kettle 材料，只能拿上一章的
历史出"变式"。这组测试钉死三件事：
1. 检索材料的格式与质量闸门（弱相关不当依据）；
2. 材料选择逻辑（来源分流 / 纯追练短语不检索）；
3. 快照分节（材料在前、历史降级为避重参考）。
"""

import sys

sys.path.insert(0, ".")

import pytest

from service import practice_material
from service.practice import freeze_source_snapshot
from service.practice_intent import PracticeIntent

# ==================== 纯追练短语 ====================


@pytest.mark.parametrize("q", ["再来一组", "换一批。", "下一组吧", "继续出题", "再来一组同类"])
def test_pure_followup_detected(q):
    assert practice_material.is_pure_followup(q) is True, q


@pytest.mark.parametrize("q", ["出几道 Kettle 的", "随机出5道题", "出第三章的题", ""])
def test_topicful_not_followup(q):
    assert practice_material.is_pure_followup(q) is False, repr(q)


# ==================== kb_material ====================


class _FakeDoc:
    def __init__(self, source, page, content):
        self.metadata = {"source": source}
        if page is not None:
            self.metadata["page"] = page
        self.page_content = content


class _FakePipe:
    def __init__(self, docs_scores, empty=False):
        self.docs_scores = docs_scores
        self._empty = empty

    def peek(self):
        return 0 if self._empty else 1

    def retrieve_with_score(self, query, top_k, owner):
        return self.docs_scores


def _patch_pipe(monkeypatch, pipe, similarity=0.8):
    monkeypatch.setattr("kb.pipelines.get_or_create", lambda *a, **k: pipe)
    monkeypatch.setattr("kb.rag_core._to_similarity", lambda score: similarity)
    # 质量闸门阈值与实现解耦：固定 high/low 两档的边界，测试不随配置漂移
    monkeypatch.setattr("core.config.RETRIEVE_LOW_SIM", 0.6)
    monkeypatch.setattr("core.config.RETRIEVE_MIN_SIM", 0.5)


def test_kb_material_formats_sources(monkeypatch):
    pipe = _FakePipe([(_FakeDoc("Kettle教程.pdf", 2, "Kettle 是 ETL 工具。"), 0.42)])
    _patch_pipe(monkeypatch, pipe, similarity=0.8)
    text = practice_material.kb_material("u1", "kb1", "Kettle")
    assert "【材料1】Kettle教程.pdf 第3页" in text
    assert "Kettle 是 ETL 工具。" in text


def test_kb_material_rejects_weak_grounding(monkeypatch):
    """弱相关片段不配当出题依据：拿噪声材料出题比没有材料更糟。"""
    pipe = _FakePipe([(_FakeDoc("无关文档.md", None, "讲了点别的"), 0.9)])
    _patch_pipe(monkeypatch, pipe, similarity=0.2)
    assert practice_material.kb_material("u1", "kb1", "Kettle") == ""


@pytest.mark.parametrize("hits", [
    [("考题.pdf", "甲乙大学2026年入学考试", 0.05)],
    [("考题.pdf", "甲乙大学2027年入学考试", None)],
    [("考题答案.pdf", "参考答案：1.A 2.B", 0.05), ("考题.pdf", "甲乙大学2027年入学考试", 1.9)],
])
def test_only_eligible_question_material_can_pass_grounding(monkeypatch, hits):
    pipe = _FakePipe([(_FakeDoc(name, 0, body), score) for name, body, score in hits])
    monkeypatch.setattr("kb.pipelines.get_or_create", lambda *a, **k: pipe)
    assert practice_material.kb_material("u1", "kb1", "甲乙大学2027年入学考试") == ""


def test_kb_material_empty_kb_or_exception(monkeypatch):
    _patch_pipe(monkeypatch, _FakePipe([], empty=True))
    assert practice_material.kb_material("u1", "kb1", "Kettle") == ""

    def boom(*a, **k):
        raise RuntimeError("chroma down")

    monkeypatch.setattr("kb.pipelines.get_or_create", boom)
    assert practice_material.kb_material("u1", "kb1", "Kettle") == ""


def test_kb_material_guards_inputs():
    assert practice_material.kb_material("", "kb1", "q") == ""
    assert practice_material.kb_material("u1", "", "q") == ""
    assert practice_material.kb_material("u1", "kb1", "  ") == ""


# ==================== 答案邻近检索（2026-12-27） ====================
# 主题检索可能把"题目"和"答案"切进不同块、或答案段没进 top_k —— 模型见不到
# 答案原文，只能自己解，"材料标准答案照抄"的约束落空。第二轮定向检索补答案段。


class _TwoStagePipe(_FakePipe):
    """主检索返回 main，补充检索（query 带答案关键词）返回 supplement。"""

    def __init__(self, main, supplement):
        super().__init__(main)
        self.supplement = supplement

    def retrieve_with_score(self, query, top_k, owner):
        if "参考答案" in query:
            return self.supplement
        return self.docs_scores


def test_kb_material_supplements_answer_chunk(monkeypatch):
    pipe = _TwoStagePipe(
        main=[(_FakeDoc("题库.pdf", 0, "1. 下列哪项是 ETL 工具？"), 0.42)],
        supplement=[(_FakeDoc("题库.pdf", 0, "1. 题目原文……\n答案：B"), 0.35)],
    )
    _patch_pipe(monkeypatch, pipe, similarity=0.8)
    text = practice_material.kb_material("u1", "kb1", "Kettle")
    assert "【材料1】题库.pdf" in text
    assert "【答案解析1】题库.pdf" in text
    assert "答案：B" in text


def test_kb_material_supplement_filters_non_answer_chunks(monkeypatch):
    """相似度只是初筛：不含答案标记的块不收 —— 防止把噪声当成答案塞进快照。"""
    pipe = _TwoStagePipe(
        main=[(_FakeDoc("教程.pdf", 0, "Kettle 是 ETL 工具。"), 0.42)],
        supplement=[
            (_FakeDoc("教程.pdf", 1, "Kettle 的安装步骤详解，讲了很多但没有答案"), 0.33),
            (_FakeDoc("教程.pdf", 2, "综上所述，本章正确答案为 C"), 0.32),
        ],
    )
    _patch_pipe(monkeypatch, pipe, similarity=0.8)
    text = practice_material.kb_material("u1", "kb1", "Kettle")
    assert "答案解析1】教程.pdf 第3页" in text and "正确答案为 C" in text
    assert "安装步骤详解" not in text  # 无标记的块被过滤


def test_kb_material_supplement_dedupes_and_caps(monkeypatch):
    """与主材料重复的块不重复收；最多补 3 块，快照别被答案段撑爆。"""
    answer_chunk = "2. 题目原文……\n参考答案：A"
    pipe = _TwoStagePipe(
        main=[
            (_FakeDoc("题库.pdf", 0, answer_chunk), 0.42),
            (_FakeDoc("题库.pdf", 1, "1. 第一题"), 0.41),
        ],
        supplement=[(_FakeDoc("题库.pdf", 0, answer_chunk), 0.35)]
        + [(_FakeDoc("题库.pdf", 2, f"答案：{c}"), 0.34) for c in "BCDE"],
    )
    _patch_pipe(monkeypatch, pipe, similarity=0.8)
    text = practice_material.kb_material("u1", "kb1", "Kettle")
    assert text.count("【答案解析") == 3
    assert "答案：B" in text and "答案：D" in text and "答案：E" not in text


def test_kb_material_supplement_failure_degrades_silently(monkeypatch):
    """补充检索挂了不影响主材料 —— 增益不是必需。"""
    pipe = _FakePipe([(_FakeDoc("教程.pdf", 0, "Kettle 是 ETL 工具。"), 0.42)])

    def boom(query, top_k, owner):
        if "参考答案" in query:
            raise RuntimeError("chroma down")
        return pipe.docs_scores

    pipe.retrieve_with_score = boom
    _patch_pipe(monkeypatch, pipe, similarity=0.8)
    text = practice_material.kb_material("u1", "kb1", "Kettle")
    assert "Kettle 是 ETL 工具。" in text
    assert "【答案解析" not in text


@pytest.mark.parametrize(
    "text,matched",
    [
        ("答案：B", True),
        ("答案为 C", True),
        ("【答案】D", True),
        ("参考答案：A", True),
        ("正确答案为 B", True),
        ("答案解析：略", True),
        ("解析：先看题干", True),
        ("无答案的普通段落", False),
        ("答辩记录整理", False),
    ],
)
def test_answer_mark_regex(text, matched):
    assert bool(practice_material._ANSWER_MARK_RE.search(text)) is matched, repr(text)


# ==================== web_material ====================


def test_web_material_formats_results(monkeypatch):
    def fake_search(query, max_results):
        assert query == "Kettle"
        return (
            None,
            {"organic": [{"title": "Kettle 入门", "snippet": "Spoon 设计转换", "link": "https://a"}]},
            True,
        )

    monkeypatch.setattr("agent.tools._search_organic", fake_search)
    text = practice_material.web_material("Kettle")
    assert "【网页1】Kettle 入门" in text and "https://a" in text


def test_web_material_search_error_or_empty(monkeypatch):
    monkeypatch.setattr("agent.tools._search_organic", lambda q, m: ("err", None, False))
    assert practice_material.web_material("Kettle") == ""
    monkeypatch.setattr("agent.tools._search_organic", lambda q, m: (None, {"organic": []}, True))
    assert practice_material.web_material("Kettle") == ""

    def boom(*a, **k):
        raise RuntimeError("net down")

    monkeypatch.setattr("agent.tools._search_organic", boom)
    assert practice_material.web_material("Kettle") == ""


# ==================== build_practice_material ====================


def test_build_conversation_source_never_retrieves(monkeypatch):
    def forbidden(*a, **k):
        raise AssertionError("conversation 来源不应检索")

    monkeypatch.setattr(practice_material, "kb_material", forbidden)
    monkeypatch.setattr(practice_material, "web_material", forbidden)
    intent = PracticeIntent(practice=True, source="conversation")
    assert practice_material.build_practice_material("u1", "kb1", "再来一组", [], intent) == ("", "")


def test_build_web_uses_scope_first(monkeypatch):
    seen = {}

    def fake_web(query, max_results=6):
        seen["query"] = query
        return "网页正文"

    monkeypatch.setattr(practice_material, "web_material", fake_web)
    intent = PracticeIntent(practice=True, scope="Kettle 入门", source="web")
    material, label = practice_material.build_practice_material("u1", None, "联网出几道题", [], intent)
    assert material == "网页正文" and label == "联网搜索资料"
    assert seen["query"] == "Kettle 入门"


def test_build_kb_uses_intent_query(monkeypatch):
    seen = {}

    def fake_kb(uid, kb_id, query, top_k=6):
        seen.update(uid=uid, kb_id=kb_id, query=query)
        return "库内正文"

    monkeypatch.setattr(practice_material, "kb_material", fake_kb)
    intent = PracticeIntent(practice=True, query="Kettle 数据清洗", source="kb")
    material, label = practice_material.build_practice_material("u1", "kb9", "出几道题", [], intent)
    assert material == "库内正文" and label == "资料库材料"
    assert seen == {"uid": "u1", "kb_id": "kb9", "query": "Kettle 数据清洗"}


def test_build_no_intent_pure_followup_skips_retrieval(monkeypatch):
    """按钮/正则路径（intent=None）：纯追练短语没有主题词，不检索。"""
    monkeypatch.setattr(
        practice_material, "kb_material", lambda *a, **k: (_ for _ in ()).throw(AssertionError("不该检索"))
    )
    assert practice_material.build_practice_material("u1", "kb1", "再来一组", [], None) == ("", "")


def test_build_no_intent_uses_question_as_query(monkeypatch):
    seen = {}

    def fake_kb(uid, kb_id, query, top_k=6):
        seen["query"] = query
        return "库内正文"

    monkeypatch.setattr(practice_material, "kb_material", fake_kb)
    practice_material.build_practice_material("u1", "kb1", "出几道 Kettle 的", [], None)
    # 空历史不触发改写；套话（出几道…的）剥掉后主题词 "Kettle" 才是查询
    assert seen["query"] == "Kettle"


def test_build_boilerplate_question_falls_back_to_kb_name(monkeypatch):
    """整句都是请求套话（挂库后直接说"出5道原题"）：主题词回退成库名 ——
    名字就是库的主题，检索命中的才是库的代表性内容。"""
    seen = {}

    def fake_kb(uid, kb_id, query, top_k=6):
        seen["query"] = query
        return "库内正文"

    monkeypatch.setattr(practice_material, "kb_material", fake_kb)
    monkeypatch.setattr("kb.pipelines.name_of", lambda kb: "Kettle 入门" if kb == "kb1" else None)
    material, label = practice_material.build_practice_material(
        "u1", "kb1", "帮我根据挂的资料库出5道原题", [], None
    )
    assert material == "库内正文" and label == "资料库材料"
    assert seen["query"] == "Kettle 入门"


def test_build_boilerplate_without_kb_name_returns_empty(monkeypatch):
    """套话剥干净且库里没有名字：不检索，退回历史快照（不能拿空词查）。"""
    monkeypatch.setattr(
        practice_material, "kb_material", lambda *a, **k: (_ for _ in ()).throw(AssertionError("不该检索"))
    )
    monkeypatch.setattr("kb.pipelines.name_of", lambda kb: None)
    assert practice_material.build_practice_material("u1", "kb1", "随机出5道题", [], None) == ("", "")


# ==================== 指库套话剥离（2026-12-27 布尔 bug 同批） ====================


@pytest.mark.parametrize(
    "query,topic",
    [
        ("帮我根据挂的资料库出5道原题", ""),
        ("根据公开资料库里面的内容出题", ""),
        ("随机出5道题目", ""),
        ("随机出5道题", ""),
        ("根据这个库出题", ""),
        ("出几道 Kettle 的", "Kettle"),
        ("考考我 Kettle 这一章", "Kettle 这一章"),
        ("出第三章的题", "第三章"),
        ("Kettle 数据清洗", "Kettle 数据清洗"),
        ("帮我根据资料库出几道 Kettle 的题", "Kettle"),
        ("数据结构的考点", "数据结构的考点"),
        ("Kettle 的转换步骤", "Kettle 的转换步骤"),
        ("再来一组", ""),
    ],
)
def test_topic_from_query(query, topic):
    assert practice_material._topic_from_query(query) == topic, repr(query)


def test_build_no_kb_bound_returns_empty():
    intent = PracticeIntent(practice=True, scope="Kettle", source="kb")
    assert practice_material.build_practice_material("u1", None, "出几道题", [], intent) == ("", "")


# ==================== 快照分节 ====================


def test_snapshot_without_material_is_unchanged():
    history = [{"role": "user", "content": "上一轮的问题"}, {"role": "assistant", "content": "上一轮的回答"}]
    assert freeze_source_snapshot(history) == "user: 上一轮的问题\n\nassistant: 上一轮的回答"


def test_snapshot_with_empty_material_is_unchanged():
    history = [{"role": "user", "content": "hi"}]
    assert freeze_source_snapshot(history, material="   ") == "user: hi"


def test_snapshot_material_first_history_demoted():
    history = [{"role": "user", "content": "出过一道哈杜的题"}]
    snapshot = freeze_source_snapshot(
        history,
        material="【材料1】Kettle.pdf\nKettle 是 ETL 工具。",
        material_label="资料库材料",
    )
    assert snapshot.startswith("【资料库材料（出题依据")
    assert snapshot.index("Kettle 是 ETL 工具。") < snapshot.index("【对话上下文")
    assert "仅供避重、变式与衔接" in snapshot
    assert snapshot.index("【对话上下文") < snapshot.index("哈杜的题")


def test_snapshot_material_default_label():
    snapshot = freeze_source_snapshot([], material="材料正文")
    assert snapshot.startswith("【检索材料（出题依据")
    # 空历史时上下文段落明确标注"无"，不留空白歧义
    assert snapshot.endswith("（无）")


# ==================== 快照总预算（2026-12-27 线上事故回归） ====================
# 答案邻近检索上线后：材料块不截断 + 历史段把快照顶过 16000，freeze 硬校验
# 抛 ValueError → "出题失败"。材料预算 12000 + 历史收缩，总量必须 ≤ limit。


def _big_material(total, answer_every=None):
    blocks = []
    for i in range(total):
        mark = (
            f"\n\n【答案解析{i}】题库.pdf\n答案：{chr(65 + i % 26)}"
            if answer_every and i % answer_every == 0 else ""
        )
        blocks.append(f"【材料{i + 1}】题库.pdf\n第 {i + 1} 段材料正文。" + "x" * 300 + mark)
    return "\n\n".join(blocks)


def test_snapshot_budget_material_plus_history_within_limit():
    history = [{"role": "user", "content": "出题历史" * 200}]
    snap = freeze_source_snapshot(history, material=_big_material(50, answer_every=5), material_label="资料库材料")
    assert len(snap) <= 16000
    assert "【资料库材料（出题依据" in snap
    assert "【答案解析" in snap  # 答案块无条件保留


def test_snapshot_budget_prefers_answer_blocks():
    material = _big_material(8, answer_every=4)  # 8 块 + 2 答案块，必超预算
    snap = freeze_source_snapshot([], material=material, material_label="资料库材料")
    assert len(snap) <= 16000
    assert "【答案解析0】" in snap and "【答案解析4】" in snap


def test_snapshot_no_material_path_unchanged():
    history = [{"role": "user", "content": "hi"}]
    assert freeze_source_snapshot(history) == "user: hi"


def test_supplement_never_borrows_other_document_answers(monkeypatch):
    original = _FakeDoc("题库.pdf", 0, "1. 第一题")
    other = _FakeDoc("题库.pdf", 1, "答案：C")
    original.metadata["source_path"] = "bank/version1.pdf"
    other.metadata["source_path"] = "bank/version2.pdf"
    matched = _FakeDoc("题库.pdf", 2, "答案：A")
    matched.metadata["source_path"] = original.metadata["source_path"]
    unrelated = _FakeDoc("其他题库.pdf", 0, "答案：B")
    _patch_pipe(monkeypatch, _TwoStagePipe([(original, .4)], [(other, .1), (unrelated, .1), (matched, .3)]))
    material = practice_material.kb_material("u1", "kb1", "题库")
    assert "答案：A" in material
    assert "答案：B" not in material and "答案：C" not in material
    assert material.count("[文档D1]") == 2


def test_snapshot_keeps_document_provenance_when_trimming():
    from service.practice import _fit_material

    material = (
        "【材料1】甲.pdf [文档D1]\\n题干\\n\\nA. 甲"
        "\\n\\n【材料2】乙.pdf [文档D2]\\n" + "x" * 1000
        + "\\n\\n【答案解析1】乙.pdf [文档D2]\\n答案：B"
        + "\\n\\n【答案解析2】甲.pdf [文档D1]\\n答案：A"
    ).replace("\\n", "\n")
    trimmed = _fit_material(material, 90)
    assert "题干\n\nA. 甲" in trimmed
    assert "答案：A" in trimmed and "答案：B" not in trimmed
