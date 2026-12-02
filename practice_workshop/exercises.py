"""完整业务规则示例；接口约定见 docs/chat-practice-handwork.md。

只依赖标准库。公共规则在入口检查一次，题型专属规则按 kind 分流。
生产主流程仍使用 core/practice_schema.py 的严格 Pydantic 契约。
"""


def _nonempty_text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _validate_common_question(question: dict) -> None:
    if not isinstance(question, dict):
        raise ValueError("题目必须是字典")
    if not _nonempty_text(question.get("question_id")) or not _nonempty_text(question.get("prompt")):
        raise ValueError("题号和题干不能为空")
    kind = question.get("kind")
    if not isinstance(kind, str) or kind not in _QUESTION_VALIDATORS:
        raise ValueError("不支持的题型")
    options, answers = question.get("options", []), question.get("answers", [])
    if not isinstance(options, list) or not isinstance(answers, list):
        raise ValueError("选项和标准答案必须是列表")
    if any(not _nonempty_text(answer) for answer in answers):
        raise ValueError("标准答案必须是非空文本")
    for option in options:
        if (
            not isinstance(option, dict)
            or not _nonempty_text(option.get("id"))
            or not _nonempty_text(option.get("text"))
        ):
            raise ValueError("选项必须包含非空的 ID 和文本")
    if not isinstance(question.get("case_sensitive", True), bool):
        raise ValueError("大小写开关必须是布尔值")
    if any(not isinstance(question.get(field, ""), str) for field in ("rubric", "example_answer")):
        raise ValueError("评分标准和示例答案必须是文本")


def _validate_fill_blank(question: dict) -> None:
    if question["prompt"].count("___") != 1 or "____" in question["prompt"]:
        raise ValueError("填空题必须恰好包含一个三下划线占位符 ___")
    if not question.get("answers") or question.get("options"):
        raise ValueError("填空题必须提供标准答案，且不能有选项")


def _validate_single_choice(question: dict) -> None:
    ids = [option["id"] for option in question.get("options", [])]
    if not 2 <= len(ids) <= 6 or len(set(ids)) != len(ids):
        raise ValueError("单选题必须包含 2–6 个 ID 唯一的选项")
    answers = question.get("answers", [])
    if len(answers) != 1 or answers[0] not in ids:
        raise ValueError("单选题必须恰好有一个匹配选项 ID 的答案")


def _validate_short_answer(question: dict) -> None:
    if not _nonempty_text(question.get("rubric")) or not _nonempty_text(question.get("example_answer")):
        raise ValueError("简答题必须提供评分标准和示例答案")
    if question.get("options") or question.get("answers"):
        raise ValueError("简答题不能携带选项或规则答案")


_QUESTION_VALIDATORS = {
    "fill_blank": _validate_fill_blank,
    "single_choice": _validate_single_choice,
    "short_answer": _validate_short_answer,
}


def validate_question(question: dict) -> dict:
    """校验草案题目的业务规则；合法返回副本，不合法抛 ValueError。"""
    _validate_common_question(question)
    _QUESTION_VALIDATORS[question["kind"]](question)
    return dict(question)


def grade_rule(question: dict, answer: str) -> bool | None:
    """先校验题目；填空/单选返回 bool，简答返回 None。"""
    checked = validate_question(question)
    if checked["kind"] == "short_answer":
        return None
    if not isinstance(answer, str):
        raise ValueError("作答必须是文本")
    actual, expected = answer.strip(), checked["answers"]
    if checked["kind"] == "fill_blank" and not checked.get("case_sensitive", True):
        actual, expected = actual.casefold(), [value.casefold() for value in expected]
    return actual in expected


def same_submission(saved: dict, submitted: dict) -> bool:
    """比较四个提交字段，保留答案原文；缺字段返回 False。"""
    fields = ("attempt_id", "question_id", "revision", "answer")
    return all(field in saved and field in submitted and saved[field] == submitted[field] for field in fields)
