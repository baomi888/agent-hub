"""手写练习验收：python -m unittest practice_workshop.acceptance -v。

故意不使用 test_ 文件名，不会混入生产 pytest 的默认发现范围。
只有标准库依赖；未填写 exercises.py 时失败是预期。
"""

import copy
import unittest

from practice_workshop import exercises


def blank(**changes):
    return {
        "question_id": "q1",
        "kind": "fill_blank",
        "prompt": "解析字符串调用 json.___。",
        "options": [],
        "answers": ["loads"],
        "case_sensitive": True,
        "rubric": "",
        "example_answer": "json.loads(text)",
        **changes,
    }


def choice(**changes):
    return blank(
        kind="single_choice",
        prompt="哪个函数接收字符串？",
        options=[{"id": "A", "text": "load"}, {"id": "B", "text": "loads"}],
        answers=["B"],
        **changes,
    )


def short(**changes):
    return blank(
        kind="short_answer",
        prompt="解释 load 和 loads 的区别。",
        answers=[],
        rubric="说明文件对象与字符串的区别",
        example_answer="load 读文件对象，loads 解析字符串。",
        **changes,
    )


class QuestionValidation(unittest.TestCase):
    def test_accepts_all_three_question_kinds(self):
        for question in (blank(), choice(), short()):
            with self.subTest(kind=question["kind"]):
                self.assertEqual(exercises.validate_question(question), question)

    def test_returns_copy_without_mutating_input(self):
        question = blank()
        before = copy.deepcopy(question)
        validated = exercises.validate_question(question)
        self.assertIsNot(validated, question)
        self.assertEqual(question, before)

    def test_rejects_empty_identity_or_prompt(self):
        for changes in ({"question_id": " "}, {"prompt": " "}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                exercises.validate_question(blank(**changes))

    def test_rejects_unknown_kind(self):
        with self.assertRaises(ValueError):
            exercises.validate_question(blank(kind="code_execution"))

    def test_blank_requires_exactly_one_marker(self):
        for prompt in ("没有空", "___ 与 ___", "四条线 ____"):
            with self.subTest(prompt=prompt), self.assertRaises(ValueError):
                exercises.validate_question(blank(prompt=prompt))

    def test_blank_requires_nonempty_answers(self):
        for answers in ([], [" "]):
            with self.subTest(answers=answers), self.assertRaises(ValueError):
                exercises.validate_question(blank(answers=answers))

    def test_blank_cannot_have_options(self):
        with self.assertRaises(ValueError):
            exercises.validate_question(blank(options=[{"id": "A", "text": "loads"}]))

    def test_choice_requires_two_to_six_options(self):
        for count in (1, 7):
            question = choice()
            question["options"] = [{"id": str(i), "text": str(i)} for i in range(count)]
            question["answers"] = ["0"]
            with self.subTest(count=count), self.assertRaises(ValueError):
                exercises.validate_question(question)

    def test_choice_rejects_duplicate_or_blank_option(self):
        for field, value in (("id", "A"), ("id", " "), ("text", " ")):
            question = choice()
            question["options"][1][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                exercises.validate_question(question)

    def test_choice_answer_must_be_one_valid_id(self):
        for answers in ([], ["C"], ["A", "B"]):
            question = choice()
            question["answers"] = answers
            with self.subTest(answers=answers), self.assertRaises(ValueError):
                exercises.validate_question(question)

    def test_short_requires_rubric_and_example(self):
        for field in ("rubric", "example_answer"):
            question = short()
            question[field] = " "
            with self.subTest(field=field), self.assertRaises(ValueError):
                exercises.validate_question(question)

    def test_short_cannot_carry_rule_answers_or_options(self):
        for field, value in (("answers", ["loads"]), ("options", [{"id": "A", "text": "load"}])):
            question = short()
            question[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                exercises.validate_question(question)


class RuleGrading(unittest.TestCase):
    def test_trim_only_at_ends(self):
        self.assertIs(exercises.grade_rule(blank(), " loads \n"), True)
        self.assertIs(exercises.grade_rule(blank(), "lo ads"), False)

    def test_default_is_case_sensitive(self):
        self.assertIs(exercises.grade_rule(blank(), "Loads"), False)

    def test_explicit_case_insensitive_fill(self):
        self.assertIs(exercises.grade_rule(blank(case_sensitive=False), "Loads"), True)

    def test_accepts_alternative_fill_answer(self):
        self.assertIs(exercises.grade_rule(blank(answers=["loads", "json.loads"]), "json.loads"), True)

    def test_choice_uses_exact_id_even_if_case_flag_is_false(self):
        question = choice()
        question["case_sensitive"] = False
        for answer, expected in ((" B ", True), ("A", False), ("b", False), ("loads", False)):
            with self.subTest(answer=answer):
                self.assertIs(exercises.grade_rule(question, answer), expected)

    def test_short_is_ungraded(self):
        self.assertIsNone(exercises.grade_rule(short(), "load 读文件"))

    def test_invalid_question_does_not_produce_a_score(self):
        with self.assertRaises(ValueError):
            exercises.grade_rule(blank(answers=[]), "loads")


class SubmissionIdentity(unittest.TestCase):
    def setUp(self):
        self.body = {"attempt_id": "attempt-1", "question_id": "q1", "revision": 1, "answer": "loads"}

    def test_network_retry_is_same_submission(self):
        saved = {**self.body, "correct": True, "review_status": "idle"}
        self.assertIs(exercises.same_submission(saved, dict(self.body)), True)

    def test_each_changed_identity_field_is_a_different_submission(self):
        for field, value in (("attempt_id", "attempt-2"), ("question_id", "q2"), ("revision", 2)):
            with self.subTest(field=field):
                self.assertIs(exercises.same_submission(self.body, {**self.body, field: value}), False)

    def test_raw_answer_changes_even_when_grade_would_match(self):
        self.assertIs(exercises.same_submission(self.body, {**self.body, "answer": " loads "}), False)

    def test_missing_fields_are_never_equal(self):
        for field in self.body:
            incomplete = dict(self.body)
            del incomplete[field]
            with self.subTest(field=field):
                self.assertIs(exercises.same_submission(self.body, incomplete), False)
                self.assertIs(exercises.same_submission(incomplete, incomplete), False)


if __name__ == "__main__":
    unittest.main()
