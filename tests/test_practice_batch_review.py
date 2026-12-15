"""整组批阅（方案 A1）的存储层测试。

用户要求：「全部练习做完 → 统一批改 → 出解析」，
并且**不要再让用户特意选知识库**。

这里验证的是新增的 practice_batch_reviews 三个方法：
  claim_batch_review / complete_batch_review / fail_batch_review
重点覆盖：
  · 没作答不能交卷
  · 不要求 exported_kb_id（这正是单题评阅那道卡住用户的门槛）
  · 已批改过的直接回放，不重复烧模型
  · 正在进行中不能重复交
  · 失败不清空作答，可以再交一次
  · 删组时批改结果跟着清掉（不留孤儿行）
"""

import sqlite3

import pytest

from core.practice_store import PracticeConflict, PracticeNotFound, PracticeStore


def draft():
    return {
        "title": "面向对象",
        "introduction": "请作答",
        "questions": [
            {
                "question_id": "q1",
                "kind": "single_choice",
                "prompt": "三大特性是？",
                "options": [{"id": "A", "text": "封装继承多态"}, {"id": "B", "text": "类对象方法"}],
                "answers": ["A"],
                "case_sensitive": True,
            },
            {
                "question_id": "q2",
                "kind": "fill_blank",
                "prompt": "类体里方法外定义的是 ___ 变量。",
                "answers": ["类"],
                "example_answer": "类变量",
            },
        ],
    }


@pytest.fixture
def store(tmp_path):
    path = str(tmp_path / "practice.db")
    with sqlite3.connect(path) as conn:
        conn.executescript("""
            CREATE TABLE conversations(id TEXT PRIMARY KEY, owner_id TEXT);
            CREATE TABLE messages(id INTEGER PRIMARY KEY, conversation_id TEXT, role TEXT,
                content TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'done');
            INSERT INTO conversations VALUES ('s', 'alice'), ('other', 'bob');
            INSERT INTO messages(id, conversation_id, role, status) VALUES
                (1, 's', 'assistant', 'done'), (2, 's', 'assistant', 'done'),
                (3, 's', 'user', 'done'), (4, 'other', 'assistant', 'done');
        """)
    return PracticeStore(path)


def frozen(store):
    return store.freeze("alice", "s", 1, draft(), "PRIVATE_SOURCE", "test-model")


def answer(store, part, question_id, attempt_id, value):
    return store.submit("alice", "s", part["artifact_id"], attempt_id, question_id, part["revision"], value)


REVIEW_OK = {
    "overview": "两道对了 1 道。三大特性记对了，但类变量这题没答上来。下一步建议：把类变量和实例变量各写一遍验证。",
    "items": [
        {"question_id": "q1", "verdict": "correct", "feedback": "三大特性记对了。", "reference_answer": "封装继承多态"},
        {
            "question_id": "q2",
            "verdict": "incorrect",
            "feedback": "类体里、方法外定义的是类变量。",
            "reference_answer": "类",
        },
    ],
}


def test_no_answer_cannot_submit(store):
    """一道都没答时不能交卷 —— 否则白白烧模型。"""
    part = frozen(store)
    with pytest.raises(PracticeConflict):
        store.claim_batch_review("alice", "s", part["artifact_id"])


def test_batch_review_does_not_require_knowledge_base(store):
    """★ 核心回归：整组批阅**不要求** exported_kb_id。

    单题 claim_review 有一道硬门槛 `if not attempt["exported_kb_id"]` 会抛
    "save this answer to a knowledge base before review" —— 用户就是被它挡住的。
    整组批阅不应该再要求那个前置步骤。
    """
    part = frozen(store)
    answer(store, part, "q1", "a1", "A")
    # 注意：这里**没有**调 export，模拟用户完全不选资料库
    claim = store.claim_batch_review("alice", "s", part["artifact_id"])
    assert claim["status"] == "claimed"
    assert claim["token"]
    assert claim["answered"] == ["q1"]


def test_only_answered_questions_are_reviewed(store):
    """只交了 1 道，就只批那 1 道，不会把没答的也算进去。"""
    part = frozen(store)
    answer(store, part, "q1", "a1", "A")
    claim = store.claim_batch_review("alice", "s", part["artifact_id"])
    assert claim["answered"] == ["q1"]


def test_complete_then_replay_without_recompute(store):
    """批完一次后，再交卷直接回放结果，不重复调用模型。"""
    part = frozen(store)
    answer(store, part, "q1", "a1", "A")
    answer(store, part, "q2", "a2", "实例")
    claim = store.claim_batch_review("alice", "s", part["artifact_id"])
    store.complete_batch_review(
        "alice", "s", part["artifact_id"], claim["token"], REVIEW_OK["overview"], REVIEW_OK["items"]
    )
    again = store.claim_batch_review("alice", "s", part["artifact_id"])
    assert again["status"] == "done"
    assert again["token"] is None
    assert again["overview"] == REVIEW_OK["overview"]
    assert [i["question_id"] for i in again["items"]] == ["q1", "q2"]


def test_cannot_claim_twice_while_running(store):
    """正在批的时候再点一次交卷，要被挡住（防重复烧模型）。"""
    part = frozen(store)
    answer(store, part, "q1", "a1", "A")
    store.claim_batch_review("alice", "s", part["artifact_id"])
    with pytest.raises(PracticeConflict):
        store.claim_batch_review("alice", "s", part["artifact_id"])


def test_failed_review_keeps_answers_and_allows_retry(store):
    """批改失败：作答必须还在，而且能再交一次。"""
    part = frozen(store)
    answer(store, part, "q1", "a1", "A")
    claim = store.claim_batch_review("alice", "s", part["artifact_id"])
    store.fail_batch_review("alice", "s", part["artifact_id"], claim["token"])
    # 作答没丢
    saved = store.get_attempt("alice", "s", part["artifact_id"], "a1")
    assert saved["answer"] == "A"
    # 可以再交
    retry = store.claim_batch_review("alice", "s", part["artifact_id"])
    assert retry["status"] == "claimed"


def test_stale_token_cannot_complete(store):
    """用旧 token 落库要被拒（并发保护）。"""
    part = frozen(store)
    answer(store, part, "q1", "a1", "A")
    claim = store.claim_batch_review("alice", "s", part["artifact_id"])
    with pytest.raises(PracticeConflict):
        store.complete_batch_review(
            "alice", "s", part["artifact_id"], "bogus-token", "x", REVIEW_OK["items"]
        )
    assert claim["token"] != "bogus-token"


def test_other_user_cannot_claim(store):
    """别人的组不能交卷（归属校验）。"""
    part = frozen(store)
    answer(store, part, "q1", "a1", "A")
    with pytest.raises(PracticeNotFound):
        store.claim_batch_review("bob", "other", part["artifact_id"])


def test_batch_rows_removed_with_artifact(store):
    """删掉练习组时，批改结果跟着删，不留孤儿行。"""
    part = frozen(store)
    answer(store, part, "q1", "a1", "A")
    claim = store.claim_batch_review("alice", "s", part["artifact_id"])
    store.complete_batch_review(
        "alice", "s", part["artifact_id"], claim["token"], "总评", REVIEW_OK["items"]
    )
    with sqlite3.connect(store.path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM practice_batch_reviews").fetchone()[0] == 1
        conn.execute("DELETE FROM practice_artifacts WHERE artifact_id=?", (part["artifact_id"],))
    with sqlite3.connect(store.path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM practice_batch_reviews").fetchone()[0] == 0

def test_batch_review_context_includes_only_answered(store):
    """交给模型的上下文：只含有作答的题，且带标准答案与评分标准。"""
    part = frozen(store)
    answer(store, part, "q1", "a1", "A")
    ctx = store.batch_review_context("alice", "s", part["artifact_id"])
    ids = [q["question_id"] for q in ctx["questions"]]
    assert ids == ["q1"], "没作答的题不该交给模型"
    q1 = ctx["questions"][0]
    assert q1["student_answer"] == "A"
    assert q1["answers"] == ["A"], "要带标准答案，模型才能判对错"
    assert q1["prompt"]
    assert ctx["title"] == "面向对象"


def test_batch_review_context_carries_rubric_for_short_answer(store):
    """简答题要带评分标准，否则模型没法按标准打分。"""
    d = {
        "title": "t",
        "introduction": "i",
        "questions": [
            {
                "question_id": "q1",
                "kind": "short_answer",
                "prompt": "解释封装",
                "rubric": "必须提到隐藏内部实现",
                "example_answer": "把数据和方法包起来，对外只暴露接口",
            }
        ],
    }
    part = store.freeze("alice", "s", 2, d, "SRC", "m")
    store.submit("alice", "s", part["artifact_id"], "a1", "q1", part["revision"], "封装就是打包")
    ctx = store.batch_review_context("alice", "s", part["artifact_id"])
    q = ctx["questions"][0]
    assert q["rubric"] == "必须提到隐藏内部实现"
    assert q["student_answer"] == "封装就是打包"
