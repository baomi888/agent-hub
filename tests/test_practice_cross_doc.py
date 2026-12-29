"""HTTP, SQLite and generation regressions with scripted model output."""

import asyncio
import json
import sqlite3
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import practice
from core.auth import get_current_user
from core.practice_store import PracticeStore


@pytest.fixture
def setup(tmp_path, monkeypatch, request):
    path = str(tmp_path / "review.db")
    with sqlite3.connect(path) as conn:
        conn.executescript("""
            CREATE TABLE conversations(id TEXT PRIMARY KEY, owner_id TEXT);
            CREATE TABLE messages(id INTEGER PRIMARY KEY, conversation_id TEXT, role TEXT,
                content TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'done');
            INSERT INTO conversations VALUES ('s', 'student');
            INSERT INTO messages(id, conversation_id, role, status) VALUES (1, 's', 'assistant', 'done');
        """)
    repo = PracticeStore(path)
    source = "【材料1】Kettle.md\n正确答案是 Spoon。\n\n【材料2】Python.md\n正确答案是 json.loads。"
    if getattr(request, "param", False):
        source = ("【材料1】A卷.md [文档D1]\n1. Kettle的图形化设计工具是什么？\nA. Spoon\nB. Word\n\n"
                  "【材料2】A卷参考答案.md [文档D2]\nA卷参考答案\n第1题：答案：A\n解析：Spoon用于设计转换。")
    part = repo.freeze("student", "s", 1, {
        "title": "跨文档练习", "introduction": "两个课程",
        "questions": [
            {"question_id": "q1", "kind": "single_choice", "prompt": "Kettle的图形化设计工具是什么？",
             "options": [{"id": "A", "text": "Spoon"}, {"id": "B", "text": "Word"}], "answers": ["A"]},
            {"question_id": "q2", "kind": "single_choice", "prompt": "Python解析JSON字符串的函数是什么？",
             "options": [{"id": "A", "text": "json.load"}, {"id": "B", "text": "json.loads"}], "answers": ["B"]},
        ],
    }, source, "scripted")
    calls = []
    response = {"items": [], "overview": "模型声称全部正确"}

    class Adapter:
        async def assess_batch(self, context):
            calls.append(context)
            return response

    monkeypatch.setattr(practice, "_adapter", Adapter)
    monkeypatch.setattr(practice, "get_practice_store", lambda: repo)
    app = FastAPI()
    app.include_router(practice.router, prefix="/practice")
    app.dependency_overrides[get_current_user] = lambda: "student"
    with TestClient(app) as client:
        yield client, f"/practice/s/{part['artifact_id']}", calls, response


def submit(client, url, qid, answer, attempt):
    result = client.post(url + "/attempts", json={"attempt_id": attempt, "question_id": qid,
                                                  "revision": 1, "answer": answer})
    assert result.status_code == 200, result.text
    return result.json()


def item(qid, verdict, feedback, reference):
    return {"question_id": qid, "verdict": verdict, "feedback": feedback, "reference_answer": reference}


def test_http_reversed_ids_swapped_references_and_wrong_verdict(setup):
    c, url, calls, response = setup
    assert submit(c, url, "q1", "B", "a1")["correct"] is False
    assert submit(c, url, "q2", "B", "a2")["correct"] is True
    response["items"] = [item("q2", "correct", "Spoon是Kettle的图形界面。", "A. Spoon"),
                         item("q1", "correct", "json.loads解析字符串。", "B. json.loads")]
    r = c.post(url + "/batch-review")
    assert r.status_code == 200, r.text
    result = r.json()
    assert [i["question_id"] for i in result["items"]] == ["q1", "q2"]
    assert [i["reference_answer"] for i in result["items"]] == ["A. Spoon", "B. json.loads"]
    assert [i["verdict"] for i in result["items"]] == ["incorrect", "correct"]
    assert all("暂不展示" in i["feedback"] for i in result["items"])
    assert "正确 1" in result["overview"] and "错误 1" in result["overview"]
    assert c.post(url + "/batch-review").json() == result and len(calls) == 1


def test_http_new_attempt_and_partial_submission_invalidate_review(setup):
    c, url, calls, response = setup
    submit(c, url, "q1", "B", "a1")
    response["items"] = [item("q1", "incorrect", "Spoon是图形界面。", "A. Spoon")]
    assert c.post(url + "/batch-review").status_code == 200
    submit(c, url, "q1", "A", "a2")
    submit(c, url, "q2", "B", "a3")
    response["items"] = [item("q1", "correct", "Spoon是图形界面。", "A. Spoon"),
                         item("q2", "correct", "loads解析字符串。", "B. json.loads")]
    r = c.post(url + "/batch-review")
    assert r.status_code == 200, r.text
    assert len(calls) == 2 and "正确 2" in r.json()["overview"]


@pytest.mark.parametrize("bad_ids", [["q1", "q1"], ["q1", "q3"], ["q1"]])
def test_http_rejects_duplicate_unknown_missing_ids_and_allows_retry(setup, bad_ids):
    c, url, calls, response = setup
    submit(c, url, "q1", "A", "a1")
    submit(c, url, "q2", "B", "a2")
    response["items"] = [item(qid, "correct", "x", "A") for qid in bad_ids]
    assert c.post(url + "/batch-review").status_code == 422
    response["items"] = [item("q1", "correct", "Spoon是图形界面。", "A. Spoon"),
                         item("q2", "correct", "loads解析字符串。", "B. json.loads")]
    assert c.post(url + "/batch-review").status_code == 200 and len(calls) == 2


def test_http_reference_matches_but_semantic_explanation_is_other_question(setup):
    c, url, _, response = setup
    submit(c, url, "q1", "A", "a1")
    submit(c, url, "q2", "B", "a2")
    response["items"] = [item("q1", "correct", "json.loads解析JSON字符串。", "A. Spoon"),
                         item("q2", "correct", "Spoon是Kettle的图形界面。", "B. json.loads")]
    r = c.post(url + "/batch-review")
    assert r.status_code == 200
    assert all("暂不展示" in i["feedback"] for i in r.json()["items"]), "语义解析串题仍通过结构闸门"


@pytest.mark.parametrize("setup", [True], indirect=True)
def test_http_prefers_verified_original_explanation(setup):
    c, url, calls, response = setup
    submit(c, url, "q1", "A", "a1")
    response["items"] = [item("q1", "correct", "模型生成的错误解析。", "A. Spoon")]
    result = c.post(url + "/batch-review")
    assert result.status_code == 200, result.text
    assert calls[0]["questions"][0]["source_explanation"] == "Spoon用于设计转换。"
    assert result.json()["items"][0]["feedback"] == "Spoon用于设计转换。"


def scripted_generation(source, labels):
    from service.practice_deepseek import DeepSeekPracticeAdapter

    class Client:
        def bind(self, **kwargs):
            return self

        async def ainvoke(self, messages):
            return SimpleNamespace(content=json.dumps({
                "title": "Kettle练习", "introduction": "请作答", "questions": [{
                    "question_id": "q1", "kind": "single_choice", "prompt": "Kettle的图形化设计工具是什么？",
                    "options": [{"id": "A", "text": "Spoon"}, {"id": "B", "text": "Word"}],
                    "answers": [next(labels)],
                }],
            }))

    return asyncio.run(DeepSeekPracticeAdapter(Client()).generate("出1道单选题", source))


def test_generation_retries_invalid_inline_answer_and_accepts_correct_one():
    source = "【材料1】A卷.md [文档D1]\n1. Kettle的图形化设计工具是什么？\nA. Spoon\nB. Word\n答案：A"
    result = scripted_generation(source, iter(["B", "A"]))
    assert result.questions[0].answers == ["A"]


def test_generation_rejects_wrong_answer_from_separate_answer_sheet():
    source = ("【材料1】A卷.md [文档D1]\n1. Kettle的图形化设计工具是什么？\nA. Spoon\nB. Word\n\n"
              "【材料2】A卷参考答案.md [文档D2]\nA卷第1题：答案：A")
    result = scripted_generation(source, iter(["B", "A"]))
    assert result.questions[0].answers == ["A"], "独立答案表的错误标准答案被生成器接受"


def test_comparison_with_own_anchor_is_not_discarded():
    from service.practice_review import question_anchors, refers_to_other_question

    own = question_anchors({"prompt": "Kettle设计工具", "options": [{"text": "Spoon"}], "answers": ["A"]})
    other = {"json.loads", "python"}
    assert refers_to_other_question("json.loads解析字符串。", own, own | other)
    assert not refers_to_other_question("Spoon不是Python的json.loads。", own, own | other)
