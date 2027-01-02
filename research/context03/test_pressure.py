import pytest

from .context import Archive, Message, Scope
from .pressure import ModelProfile, preview, recover


def test_context_budget_respects_model_profile():
    archive = Archive()
    scope = Scope("a", "session")
    profile = ModelProfile(140, 20, len)
    source = Message("m42", "tool", "header\n" * 100 + "needle: value", call_id="c1")
    result = preview(archive, scope, source, profile, overhead=50)
    assert result.call_id == "c1"
    assert result.text.startswith("header")
    assert len(result.text) <= 70
    assert recover(archive, scope, result, "needle", 32).text.endswith("needle: value")
    assert recover(archive, scope, result, "", len(source.text)).text == source.text
    with pytest.raises(ValueError):
        preview(archive, scope, source, profile, overhead=120)


def test_handoff_does_not_overwrite_new_state():
    from .context import Handoff, merge_handoff

    state = Handoff("s", "revise quiz", 9, "pending", "m9")
    old = Handoff("s", "revise quiz", 8, "completed", "m8")
    assert merge_handoff(state, old, {"m8", "m9"}) == state
    assert merge_handoff(old, state, {"m8", "m9"}) == state
    assert merge_handoff(old, state, {"m8"}) == old


def test_route_full_and_ambiguous_questions_without_losing_content():
    from .pressure import route

    scope = Scope("a", "s")
    profile = ModelProfile(4096, 256, len)
    message = Message("m", "tool", "first entry\n" + "study guide\n" * 180 + "botany room 617", "call")
    for query in ("全文", "complete record", "study guide", "unrelated"):
        assert route(Archive(), scope, message, query, profile, 50).text == message.text
    short = route(Archive(), scope, message, "botany room", profile, 50)
    assert "617" in short.text and len(short.text) < 700
    assert short.call_id == "call"
    tiny = ModelProfile(256, 50, len)
    assert len(route(Archive(), scope, message, "全文", tiny, 10).text) <= 196


def test_conservative_selection_keeps_distant_corrections_and_multiple_fields():
    from .request_cost import observations

    for query, last in [("答疑时间", "更正，时间为周四。"), ("答疑时间和地点", "地点为南楼。")]:
        source = "答疑时间为周一。\n" + "背景材料\n" * 300 + last
        assert last not in observations("single", source, query)[0]
        assert observations("conservative", source, query) == [source]


def test_preview_uses_only_observed_content_to_decide_whether_to_read_again():
    from .request_cost import observations

    filler = "campus notes\n" * 160
    answer = "botany seminar room 617"
    assert len(observations("preview", answer + "\n" + filler, "botany seminar")) == 1
    parts = observations("preview", filler + answer, "botany seminar")
    assert len(parts) == 2 and parts[1].endswith(answer)
    assert observations("preview", filler + answer, "全文")[1] == filler + answer
