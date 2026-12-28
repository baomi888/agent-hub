"""Vendor independent, closed practice contracts and their public projection."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

ShortText = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=200)]
BodyText = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=8000)]
OptionalText = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, max_length=8000)]
AnswerText = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=4000)]
# 模型生成的 SVG 题图（第三档）：入库前必须过 core/svg_safe.sanitize_svg，
# 这里只管长度上限 —— 安全是消毒模块的事，schema 不重复也不放松。
DiagramText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=20000)]


class ClosedModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class PracticeOption(ClosedModel):
    id: ShortText
    text: BodyText


class PracticeImage(ClosedModel):
    """题目配图引用（2026-12-27 出题带图第二档）。

    src 固定为 ``kbimg:{kb_id}:{filename}`` —— 来自出题材料里的
    〔kbimg:...〕标记（kb/kb_media.py）。模型只许照抄材料里的标记，
    编造的 src 会在 api/practice_review.py 的闸门里被剥掉。
    """

    src: ShortText


class PracticeQuestion(ClosedModel):
    question_id: ShortText
    kind: Literal["fill_blank", "single_choice", "short_answer"]
    prompt: BodyText
    options: list[PracticeOption] = Field(default_factory=list, max_length=6)
    answers: list[AnswerText] = Field(default_factory=list, max_length=12)
    case_sensitive: bool = True
    rubric: OptionalText = ""
    example_answer: OptionalText = ""
    # 物理大题/几何题的配图：资料库原图引用，最多 3 张，可不带
    images: list[PracticeImage] = Field(default_factory=list, max_length=3)
    # 模型按题意画的 SVG 矢量图（第三档）：经 sanitize_svg 消毒后进库
    diagram: OptionalText = ""

    @model_validator(mode="after")
    def validate_kind(self):
        # Pydantic has already checked the shared fields once. Only the selected
        # kind's business rules run here, without repeating type/length checks.
        _QUESTION_VALIDATORS[self.kind](self)
        return self


def _validate_fill_blank(question: PracticeQuestion) -> None:
    if question.prompt.count("___") != 1 or "____" in question.prompt:
        raise ValueError("fill_blank requires exactly one ___ blank")
    if not question.answers or question.options:
        raise ValueError("fill_blank requires answers and no options")


def _validate_single_choice(question: PracticeQuestion) -> None:
    ids = [option.id for option in question.options]
    if not 2 <= len(ids) <= 6 or len(set(ids)) != len(ids):
        raise ValueError("single_choice requires 2-6 unique options")
    if len(question.answers) != 1 or question.answers[0] not in ids:
        raise ValueError("single_choice answer must identify exactly one option")


def _validate_short_answer(question: PracticeQuestion) -> None:
    if not question.rubric or not question.example_answer:
        raise ValueError("short answers require rubric and example_answer")
    if question.options or question.answers:
        raise ValueError("short answers cannot have rule options or answers")


_QUESTION_VALIDATORS = {
    "fill_blank": _validate_fill_blank,
    "single_choice": _validate_single_choice,
    "short_answer": _validate_short_answer,
}


class PracticeDraft(ClosedModel):
    title: ShortText
    introduction: BodyText
    # 上限 100（2026-12-27 二次放宽，用户明确要求"想出多少题就出多少题"）：
    # 第一版 6 的上限把「出 10 道题」整次拒绝（模型出 10 → validate 失败
    # → 重试还是 10 → 出题失败）；100 仍保留一道滥用闸（防模型失控一次烧
    # 几十万 token），前端按 total 动态分题渲染，无数量假设。
    questions: list[PracticeQuestion] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def unique_questions(self):
        ids = [question.question_id for question in self.questions]
        if len(set(ids)) != len(ids):
            raise ValueError("question_id must be unique in a draft")
        return self


class PracticeAssessment(ClosedModel):
    verdict: Literal["correct", "partial", "incorrect", "uncertain"]
    feedback: BodyText
    reference_answer: BodyText


def validate_draft(value) -> PracticeDraft:
    return PracticeDraft.model_validate(value)


def grade_rule(question: PracticeQuestion | dict, answer: str) -> bool | None:
    q = question if isinstance(question, PracticeQuestion) else PracticeQuestion.model_validate(question)
    if q.kind == "short_answer":
        return None
    if not isinstance(answer, str):
        raise ValueError("answer must be a string")
    answer = answer.strip()
    expected = q.answers
    if not q.case_sensitive and q.kind == "fill_blank":
        answer, expected = answer.casefold(), [v.casefold() for v in expected]
    return answer in expected


def public_part(artifact: dict, attempts: list[dict]) -> dict:
    draft = validate_draft(artifact["draft"])
    # ★ 2026-12-27 修复：投影此前漏了 diagram/images —— SSE 当场出题有图，
    #   页面刷新/历史加载走这个投影，图就没了（用户实测截图定位）。
    #   图在投影出口统一重过两道闸，覆盖所有历史库存行（它们存的是
    #   消毒/过滤前的原文）：
    #   - diagram 现场消毒（core/svg_safe.py），拒绝即空串 —— 图没了题还在；
    #   - images 只保留 src 能对上 source_snapshot 里真实 〔kbimg:...〕
    #     标记的引用（与 api/practice_review._strip_fake_images 同一套口径），
    #     编造的 src 不会经历史接口漏到前端去 404。
    from core.svg_safe import sanitize_svg
    from kb.kb_media import MATERIAL_REF_RE, REF_RE

    allowed = set(MATERIAL_REF_RE.findall(str(artifact.get("source_snapshot") or "")))
    return {
        "type": "practice",
        "part_id": artifact["part_id"],
        "artifact_id": artifact["artifact_id"],
        "revision": artifact.get("revision", 1),
        "title": draft.title,
        "introduction": draft.introduction,
        "questions": [
            {
                "question_id": q.question_id,
                "kind": q.kind,
                "prompt": q.prompt,
                "options": [option.model_dump() for option in q.options],
                "rule": None
                if q.kind == "short_answer"
                else {"answers": q.answers, "case_sensitive": q.case_sensitive},
                "images": [
                    {"src": img.src}
                    for img in q.images
                    if (m := REF_RE.match(img.src)) and m.groups() in allowed
                ],
                "diagram": (sanitize_svg(q.diagram) or "") if q.diagram else "",
                "attempts": [dict(a) for a in attempts if a["question_id"] == q.question_id],
            }
            for q in draft.questions
        ],
    }


# ==================== 整组批阅（2026-12-04，方案 A1） ====================
# 用户要求：「全部练习做完后，系统统一批改，然后出解析」。
#
# 为什么不复用 PracticeAssessment：那个是**单题**形状
# （verdict/feedback/reference_answer），一次只能装一道题。
# 这里要一次装下整组，并且带一段"总评"——像老师批完整张卷子先说一句
# "这次做得不错，第 3 题的思路要再理清楚"，再逐题讲。
#
# 注意：不改任何已有的表结构。整组批阅是"一次调用产出一份结果"，
# 结果以一条消息的形式挂在会话里；每题卡片照旧从 practice_attempts
# 读自己的对错（那是本地判分，本来就即时）。

class PracticeBatchItem(ClosedModel):
    """整组批阅里，单道题的一段讲解。"""
    question_id: ShortText
    # 与单题判分同义的四种结论，保持一致，前端不用两套映射
    verdict: Literal["correct", "partial", "incorrect", "uncertain"]
    # 为什么对/错、正确思路是什么、下一步怎么练
    feedback: BodyText
    reference_answer: OptionalText = ""


class PracticeBatchReview(ClosedModel):
    """整组批阅结果：一段总评 + 逐题讲解。"""
    # 老师开场白：这组整体表现、共性问题（必须能独立读懂，不依赖上下文）
    overview: BodyText
    # 逐题讲解，顺序与题目顺序一致。上限与 PracticeDraft.questions 同步放宽
    # （2026-12-27：题目上限 100 —— items 仍卡 12 会把大组卡在批阅入口）。
    items: list[PracticeBatchItem] = Field(min_length=1, max_length=100)


def validate_batch_review(payload: dict, question_ids: list[str]) -> PracticeBatchReview:
    """校验整组批阅结果，并保证题号集合与本次批改的题一致。

    模型偶尔会漏题或多编题号。漏题让前端那块空着，
    多编的题号前端根本渲染不出来 —— 两种都要在落库前拦掉，
    而不是等用户看到一块空白。
    """
    review = PracticeBatchReview.model_validate(payload)
    got = [item.question_id for item in review.items]
    if len(set(got)) != len(got):
        raise ValueError("batch review has duplicated question_id")
    missing = [qid for qid in question_ids if qid not in set(got)]
    if missing:
        raise ValueError(f"batch review missing questions: {missing}")
    extra = [qid for qid in got if qid not in set(question_ids)]
    if extra:
        raise ValueError(f"batch review has unknown questions: {extra}")
    return review
