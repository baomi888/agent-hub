"""Offline fixtures for the joint budget. Never read real KB contents or use a provider."""

from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from .context import Archive, Message, Scope
from .kb_evidence import Retrieval
from .pressure import ModelProfile
from .request_plan import Envelope, history_option, plan_request

QUESTION = "陶艺课在哪栋楼集合？"
SCOPE = Scope("lab", "conversation")
HISTORY = (
    Message("a", "user", "陶艺课集合地点是南楼"),
    Message("b", "assistant", "一份无关的课堂笔记。" * 20),
    Message("c", "user", "禁止改动原安排"),
    Message("d", "assistant", "收到"),
)


def hit(**changes):
    metadata = dict(source="a", page=0, char_start=0, char_end=2, original_digest="file", text_digest="text")
    return SimpleNamespace(page_content="南楼", metadata={**metadata, **changes}), 0.1


def assess(hits, question):
    return dict(strength="high", weak=False, best=0.95, count=len(hits), evidence_status="unchecked_entailment")


def cards(hits):
    return [
        {**doc.metadata, "id": i, "page": doc.metadata["page"] + 1, "text": doc.page_content}
        for i, (doc, _) in enumerate(hits, 1)
    ]


def params():
    archive = Archive()
    reader = Mock()
    reader.retrieve_with_score.return_value = [hit(), hit(), hit(page=1)]
    return dict(
        scope=SCOPE,
        store=archive,
        history_ref=archive.save(SCOPE, HISTORY),
        question=QUESTION,
        search_query="改写的查询",
        kb_id="lab-kb",
        retrieval=Retrieval(Mock(return_value=reader), Mock(side_effect=assess), cards),
        profile=ModelProfile(10000, 128, len),
        render=Envelope("系统提示", ({"name": "reader"},)).render,
        recent=1,
    )


def test_once_per_plan_and_original_question_used_for_review():
    kw = params()
    result = plan_request(**kw)
    adapter = kw["retrieval"]
    adapter.open_reader.assert_called_once_with("lab", "lab-kb", allow_public=False)
    adapter.open_reader.return_value.retrieve_with_score.assert_called_once_with("改写的查询", 3, "lab")
    assert [call.args[1] for call in adapter.assess.call_args_list] == [QUESTION, QUESTION]
    assert len(result.options) == 4
    best = result.require_fit()
    assert best.evidence.reference_map == (1, 1, 2)
    assert best.evidence.sources[1]["page"] == 2
    assert [m.mid for m in best.history] == ["a", "c", "d"]
    assert "系统提示" in best.serialized and "reader" in best.serialized


def test_boundary_and_no_silent_truncation():
    kw = params()
    minimum = plan_request(**kw).require_fit().units
    kw["profile"] = ModelProfile(minimum + 128, 128, len)
    assert plan_request(**kw).require_fit().units == minimum
    kw["profile"] = ModelProfile(minimum + 127, 128, len)
    with pytest.raises(ValueError, match="no safe input"):
        plan_request(**kw).require_fit()


@pytest.mark.parametrize("scope", [Scope("other", SCOPE.session), Scope(SCOPE.owner, "other")])
def test_deny_mismatched_scope_before_retrieval(scope):
    kw = params()
    kw["scope"] = scope
    with pytest.raises(KeyError):
        plan_request(**kw)
    kw["retrieval"].open_reader.assert_not_called()


@pytest.mark.parametrize(
    "extra",
    [
        dict(source="b"),
        dict(supplemental=True),
        dict(lexical_fallback=True),
        dict(char_start=None),
        dict(text_digest="x"),
    ],
)
def test_no_simplification_across_protected_hits(extra):
    review = Retrieval(None, assess, cards).review(QUESTION, (hit(), hit(), hit(**extra)))
    assert review.candidate is review.original


def test_changed_assessment_and_mismatched_citation_fall_back():
    hits = (hit(), hit())

    def mismatched(items):
        result = cards(items)
        if len(items) == 1:
            result[0]["source"] = "wrong"
        return result

    def changed(items, question):
        return {**assess(items, question), "weak": len(items) == 1}

    for adapter in [Retrieval(None, changed, cards), Retrieval(None, assess, mismatched)]:
        reviewed = adapter.review(QUESTION, hits)
        assert reviewed.candidate is reviewed.original


def test_recovery_is_pinned_even_when_minimizing_input():
    kw = params()
    kw["archive_ref"] = kw["history_ref"]
    kw["history_ref"] = kw["store"].save(SCOPE, (Message("brief", "summary", "已安排。"), *HISTORY[1:]))
    for option in plan_request(**kw).options:
        assert option.history[0].origin == "summary"
        assert option.history[1].sources == ("a",)
        assert option.history[1].source_origin == "user"
        assert option.history[1].text == HISTORY[0].text


def test_tool_exchange_kept_and_unmatched_uses_original():
    pair = (Message("call", "assistant", "请查询", "ref"), Message("result", "tool", "返回", "ref"))
    history = (*pair, *HISTORY)
    assert history_option(history, history, QUESTION, recent=1)[:2] == pair
    assert history_option(history, history, "树莓派", recent=1) == history


def test_original_reader_errors_are_not_retried():
    kw = params()
    reader = Mock(side_effect=PermissionError)
    kw["retrieval"] = replace(kw["retrieval"], open_reader=reader)
    with pytest.raises(PermissionError):
        plan_request(**kw)
    reader.assert_called_once()
