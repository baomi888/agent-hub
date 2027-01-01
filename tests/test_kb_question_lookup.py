"""Numbered PDF exercises use the original page and survive follow-ups."""

import base64
import io
from types import SimpleNamespace

import pymupdf
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from langchain_core.documents import Document
from PIL import Image
from test_chat_practice import frames

from agent.tools import kb_search
from api import chat
from core import session
from core.auth import get_current_user
from kb import pipelines, question_lookup

FILENAME = "磁场和电磁感应-48-复习题.pdf"
ASK = "按磁场试卷第13页的第7 题的图给我解说一下"
FOLLOWUPS = (
    "为什么积分要a+b，不是2b",
    "nizaixiangyixia",
    "宽是b,距离导线也是b",
    "你确定找到了原题吗，在这里乱说",
    "那你一开始为什么要乱说",
)


@pytest.fixture
def pdfs(tmp_path, monkeypatch):
    def make_pdf(name, text):
        with pymupdf.open() as pdf:
            for page in range(1, 14):
                p = pdf.new_page()
                p.insert_text((60, 50), f"Page {page}: decoy")
                if page == 13:
                    p.insert_text((60, 90), "6. Adjacent exercise.")
                    p.insert_text((60, 120), "7. A rectangle has length a and width b. Gap = b. See the diagram.")
                    p.insert_text((60, 230), "8. An unrelated next exercise.")
                    p.draw_rect(pymupdf.Rect(150, 140, 190, 210), fill=(1, 0, 0))
                    p.draw_line((120, 140), (120, 210))
                    p.insert_text((60, 200), text)
            pdf.save(tmp_path / name)

    files = [FILENAME, "磁场和电磁感应答案-48.pdf"]
    for name in files:
        make_pdf(name, "Original diagram" if name == FILENAME else "Answer-sheet decoy")
    monkeypatch.setattr(pipelines, "owner_of", lambda kid: "student")
    monkeypatch.setattr(pipelines, "is_public", lambda kid: False)
    monkeypatch.setattr(pipelines, "get_files", lambda *_: [{"name": name} for name in files])
    monkeypatch.setattr(pipelines, "source_path", lambda _, name: str(tmp_path / name))
    return files


def test_exact_file_page_and_question(pdfs):
    exercise = question_lookup.target(ASK, [])
    doc, image = question_lookup.load("student", "kb", exercise)
    assert doc.metadata["source"] == FILENAME and doc.metadata["page"] == 12
    assert "length a and width b" in doc.page_content
    assert "Adjacent exercise" not in doc.page_content
    assert "unrelated next exercise" not in doc.page_content
    assert "Answer-sheet decoy" not in doc.page_content
    with Image.open(io.BytesIO(base64.b64decode(image.split(",", 1)[1]))) as picture:
        assert picture.format == "JPEG"
        width, height = picture.size
        red, green, blue = picture.getpixel((int(width * 165 / 595), int(height * 165 / 842)))
        assert red > 220 and green < 45 and blue < 45
    assert question_lookup.load("other", "kb", exercise) is None
    assert question_lookup.load("student", "kb", question_lookup.Exercise("磁场试卷", 12, 7)) is None
    assert question_lookup.load("student", "kb", question_lookup.Exercise("磁场试卷", 13, 9)) is None
    pdfs.append("磁场补考试卷.pdf")
    assert question_lookup.load("student", "kb", exercise) is None


def test_followup_ends_after_topic_switch():
    history = [{"role": "user", "content": ASK}, {"role": "assistant", "content": "wrong page"}]
    for question in FOLLOWUPS:
        assert question_lookup.target(question, history) == question_lookup.target(ASK, [])
        history.append({"role": "user", "content": question})
    assert question_lookup.target("为什么天空是蓝色", history) is None
    history.append({"role": "user", "content": "换个话题，看看近代量子试卷"})
    assert question_lookup.target("再想一下", history) is None
    assert question_lookup.target("解释第14页第2题", history).page == 14


def test_chat_reuses_original_question_and_image(pdfs, tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_HUB_DB", str(tmp_path / "test.db"))
    session._init_db()
    sid = session.create_conversation("student", "exercise", kb_id="kb")["id"]
    session.add_message("student", sid, "user", "解释第 12 页")
    session.add_message("student", sid, "assistant", "不应传给模型的旧答案")
    monkeypatch.setattr(pipelines, "exists", lambda *a, **kw: True)
    monkeypatch.setattr(pipelines, "get_or_create", lambda *a, **kw: pytest.fail("semantic retrieval ran"))
    monkeypatch.setattr(chat.quota, "consume", lambda *a: None)
    monkeypatch.setattr(chat, "_schedule_compress", lambda *a: None)
    monkeypatch.setattr(chat.config, "USER_TAG_HOOK_ENABLED", False)
    monkeypatch.setattr(chat, "get_vision_llm", lambda **kw: object())

    async def acquire():
        return SimpleNamespace(release=lambda: None)

    async def plan(*args):
        return SimpleNamespace(mode="agent")

    prompts = []

    async def stream(_model, messages, _request, acc, _upstreams, **kwargs):
        assert kwargs["path"] == "vision"
        assert len(messages) == 2
        text, image = messages[-1].content
        assert "第13页第7题" in text["text"]
        assert "length a and width b" in text["text"]
        assert image["image_url"]["url"].startswith("data:image/jpeg;base64,")
        prompts.append(text["text"])
        acc.text = "The upper bound is 2b [1]."
        yield chat._sse("token", {"text": acc.text})

    monkeypatch.setattr(chat.llm_gate, "acquire", acquire)
    monkeypatch.setattr(chat, "_plan_route", plan)
    monkeypatch.setattr(chat, "_stream_llm", stream)

    app = FastAPI()
    app.include_router(chat.router, prefix="/api/chat")
    app.dependency_overrides[get_current_user] = lambda: "student"
    with TestClient(app) as client:
        for question in (ASK, *FOLLOWUPS):
            events = dict(frames(client.post("/api/chat/stream", json={"sid": sid, "question": question})))
            assert "error" not in events
            assert len(events["sources"]["items"]) == 1
            source = events["sources"]["items"][0]
            assert (source["id"], source["source"], source["page"]) == (1, FILENAME, 13)
            assert events["done"]["refs"].count("**[") == 1
            assert question in prompts[-1]
        events = dict(
            frames(
                client.post(
                    "/api/chat/stream",
                    json={
                        "sid": sid,
                        "question": "按磁场试卷第12页第7题讲解",
                    },
                )
            )
        )
        assert "sources" not in events and "未能核对" in events["done"]["answer"]
    assert len(prompts) == 6


def test_repeated_agent_searches_keep_one_reference(monkeypatch):
    doc = Document(
        page_content="7. A rectangle has length a and width b.",
        metadata={
            "source": FILENAME,
            "page": 12,
            "supplemental": True,
        },
    )
    duplicate = doc.model_copy(update={"page_content": "7.  A rectangle has length a and width b."})
    other = doc.model_copy(update={"metadata": doc.metadata | {"page": 11}})
    batches = iter([[(doc, 0.8)], [(duplicate, 0.2), (other, 0.4), (doc, 0.8)]])
    pipe = SimpleNamespace(peek=lambda: 2, retrieve_with_score=lambda *args: next(batches))
    monkeypatch.setattr(pipelines, "get_or_create", lambda *a, **kw: pipe)
    monkeypatch.setattr("core.data_boundary.kb_origin_map", lambda *a: {})
    bag = []
    config = {"configurable": {"owner_id": "student", "kb_id": "kb", "kb_hits": bag}}
    first = kb_search.invoke({"query": "第13页第7题"}, config=config)
    second = kb_search.invoke({"query": "为什么积分要a+b"}, config=config)
    assert first.count("**[1]**") == second.count("**[1]**") == 1
    assert second.count("**[2]**") == 1 and "**[3]**" not in second
    assert [fragment.metadata["page"] for fragment, _ in bag] == [12, 11]
