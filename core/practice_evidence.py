"""Conservative question/answer associations over frozen retrieval material."""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass

from core.practice_schema import PracticeDraft, PracticeQuestion

_BLOCK = re.compile(r"【(?:材料|答案解析)\d+】([^\n]*)\n")
_NUMBER = re.compile(r"^(?:第\s*)?(\d{1,4})\s*(?:题\s*[:：]?|[.．、)）])\s*")
_OPTION = re.compile(r"(?<!\S)([A-FＡ-Ｆ])[.．、:：)）]\s*")
_ANSWER = re.compile(r"^(?:【答案】|(?:参考|正确|标准)?答案\s*[:：是为])\s*([A-FＡ-Ｆ])"
                     r"(?=$|\s|[.。．、,，;；:：]|【解析】|解析|解释|详解|项)")
_EXPLANATION = re.compile(r"^(?:[.。．、,，;；:：\s]*)(?:【解析】|(?:答案)?(?:解析|解释|详解)\s*[:：]?)\s*(.+)")
_SHEET_SUFFIX = re.compile(r"[\s_\-（(]*(?:参考答案|标准答案|答案(?:及解析|解析)?)[）)\s]*$")


def normalize(value: str) -> str:
    # Whitespace inside code/math options can carry meaning; don't erase it.
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", value)).strip().rstrip("。")


def source_title(name: str) -> str:
    base = re.split(r"[/\\]", name)[-1]
    return re.sub(r"\s+", "", re.sub(r"\.[a-zA-Z0-9]{1,6}$", "", unicodedata.normalize("NFKC", base)))


def answer_sheet_title(name: str) -> str:
    """An explicit answer-file suffix, never a fuzzy filename similarity."""
    name = source_title(name)
    title = _SHEET_SUFFIX.sub("", name)
    return title if title != name and len(title) >= 2 and title not in {"题库", "试题", "练习"} else ""


@dataclass(frozen=True)
class MaterialBlock:
    document: str
    source: str
    text: str


@dataclass(frozen=True)
class ChoiceRecord:
    document: str
    source: str
    number: str
    stem: str
    options: tuple[tuple[str, str], ...]
    answer: str = ""
    explanation: str = ""


def material_blocks(source: str) -> list[MaterialBlock]:
    material = source.split("【对话上下文", 1)[0]
    matches = list(_BLOCK.finditer(material))
    if not matches:
        attachments = re.findall(r"【文件[：:]([^\n】]+)】\n(.*?)\n【文件结束】", material, re.DOTALL)
        if attachments:
            return [MaterialBlock(f"attachment{i}", name, text) for i, (name, text) in enumerate(attachments)]
        return [MaterialBlock("raw", "", material)]
    blocks = []
    for i, marker in enumerate(matches):
        header = marker[1]
        group = re.search(r"\[文档D(\d+)\]", header)
        name = re.split(r" 第\d+页|（相关度 | \[", header, maxsplit=1)[0].strip()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(material)
        blocks.append(MaterialBlock(f"D{group[1]}" if group else f"block{i}", name, material[marker.end():end]))
    return blocks


def _read_answer(line: str) -> tuple[str, str]:
    match = _ANSWER.match(line)
    if not match:
        return "", ""
    explanation = _EXPLANATION.match(line[match.end():])
    return unicodedata.normalize("NFKC", match[1]), explanation[1].strip() if explanation else ""


def choice_records(block: MaterialBlock) -> list[ChoiceRecord]:
    """Parse only complete consecutive stem + option records; no guessed joins."""
    lines = []
    for raw in block.text.splitlines():
        line = raw.strip()
        if not line:
            continue
        first_option = _OPTION.search(line)
        if _NUMBER.match(line) and first_option and first_option.start() > 0:
            lines.extend((line[:first_option.start()].strip(), line[first_option.start():]))
        else:
            lines.append(line)
    records = []
    for i, line in enumerate(lines[:-1]):
        if _OPTION.match(line) or _ANSWER.match(line):
            continue
        number = _NUMBER.match(line)
        stem = line[number.end():] if number else line
        if len(normalize(stem)) < 4:
            continue
        options: list[tuple[str, str]] = []
        j = i + 1
        while j < len(lines) and _OPTION.match(lines[j]):
            markers = list(_OPTION.finditer(lines[j]))
            for k, marker in enumerate(markers):
                end = markers[k + 1].start() if k + 1 < len(markers) else len(lines[j])
                options.append((unicodedata.normalize("NFKC", marker[1]), normalize(lines[j][marker.end():end])))
            j += 1
        if not 2 <= len(options) <= 6 or len(dict(options)) != len(options):
            continue
        if any(not text for _, text in options) or len({text for _, text in options}) != len(options):
            continue
        answer, explanation = _read_answer(lines[j]) if j < len(lines) else ("", "")
        if answer and not explanation and j + 1 < len(lines):
            match = _EXPLANATION.match(lines[j + 1])
            explanation = match[1].strip() if match else ""
        question_number = unicodedata.normalize("NFKC", number[1]) if number else ""
        records.append(ChoiceRecord(block.document, block.source, question_number,
                                    normalize(stem), tuple(options), answer, explanation))
    return records


def numbered_keys(text: str, title: str = "") -> dict[str, set[tuple[str, str]]]:
    """Read explicitly numbered answer lines; compact keys require an answer heading."""
    keys: dict[str, set[tuple[str, str]]] = defaultdict(set)
    compact = False
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for i, raw in enumerate(lines):
        line = raw.strip()
        if title and line.startswith(title):
            line = line[len(title):].strip()
        if re.fullmatch(r"(?:参考|标准|正确)?答案(?:及解析|解析)?[:：]?", line):
            compact = True
            continue
        number = _NUMBER.match(line)
        if not number:
            continue
        body = line[number.end():]
        answer, explanation = _read_answer(body)
        if not answer and compact and re.fullmatch(r"[A-FＡ-Ｆ]", body):
            answer = unicodedata.normalize("NFKC", body)
        if answer:
            if not explanation and i + 1 < len(lines):
                match = _EXPLANATION.match(lines[i + 1])
                explanation = match[1].strip() if match else ""
            keys[unicodedata.normalize("NFKC", number[1])].add((answer, explanation))
    return keys


def sheet_target(name: str, text: str, records: list[ChoiceRecord]) -> str | None:
    """Require a unique exam identity, explicit title in the sheet, and shared numbers."""
    title = answer_sheet_title(name)
    if not title or not unicodedata.normalize("NFKC", text).lstrip().startswith(title):
        return None
    # 同前缀的补考卷、不同年级或不同版本不能仅凭题号绑定。
    suffix = unicodedata.normalize("NFKC", text).lstrip()[len(title):].split("\n", 1)[0].strip()
    if suffix and not (_NUMBER.match(suffix) or _SHEET_SUFFIX.fullmatch(suffix.rstrip(":"))):
        return None
    numbers = numbered_keys(text, title)
    targets = {r.document for r in records if source_title(r.source) == title and r.number in numbers}
    # A second version with the same display title is ambiguous even if its
    # currently retrieved questions have different numbers.
    versions = {r.document for r in records if source_title(r.source) == title}
    return next(iter(targets)) if len(targets) == len(versions) == 1 else None


class ChoiceEvidence:
    def __init__(self, source: str):
        blocks = material_blocks(source)
        self.records = list(dict.fromkeys(record for block in blocks for record in choice_records(block)))
        self.by_question: dict[tuple[str, frozenset[str]], list[ChoiceRecord]] = defaultdict(list)
        self.by_number: dict[tuple[str, str], set[tuple[str, tuple[tuple[str, str], ...]]]] = defaultdict(set)
        for record in self.records:
            self.by_question[record.stem, frozenset(dict(record.options).values())].append(record)
            self.by_number[record.document, record.number].add((record.stem, record.options))
        self.keys: dict[tuple[str, str], set[tuple[str, str]]] = defaultdict(set)
        for block in blocks:
            if block.document == "raw":
                continue  # conversation text has no stable document/number namespace
            target = sheet_target(block.source, block.text, self.records)
            if answer_sheet_title(block.source) and target is None:
                continue  # unbound answers must never become a global key table
            for number, answers in numbered_keys(block.text, answer_sheet_title(block.source)).items():
                self.keys[target or block.document, number].update(answers)

    def match(self, question: PracticeQuestion) -> tuple[set[str], set[str]]:
        if question.kind != "single_choice":
            return set(), set()
        options = {o.id: normalize(o.text) for o in question.options}
        texts = frozenset(options.values())
        stem = normalize(_NUMBER.sub("", question.prompt, count=1))
        supported, explanations = set(), set()
        for record in self.by_question.get((stem, texts), []):
            original = dict(record.options)
            keys = {(record.answer, record.explanation)} if record.answer else set()
            number = (record.document, record.number)
            if record.number and len(self.by_number[number]) == 1:
                keys |= self.keys.get((record.document, record.number), set())
            for answer, explanation in keys:
                if answer in original:
                    supported.add(original[answer])
                    # A source explanation may mention original option labels.
                    # Do not display those unchanged after an option shuffle.
                    reordered = original != options
                    has_label = re.search(r"(?<![A-Za-z0-9])[A-FＡ-Ｆ](?![A-Za-z0-9])", explanation)
                    if explanation and not (reordered and has_label):
                        explanations.add(explanation)
        return supported, explanations

    def explanation(self, question: PracticeQuestion) -> str:
        supported, explanations = self.match(question)
        selected = next((normalize(o.text) for o in question.options if o.id in question.answers), "")
        if supported == {selected} and len(explanations) == 1:
            return next(iter(explanations))[:8000]
        return ""


    def validate(self, draft: PracticeDraft) -> None:
        for question in draft.questions:
            if question.kind != "single_choice":
                continue
            options = {o.id: normalize(o.text) for o in question.options}
            if len(set(options.values())) != len(options):
                raise ValueError("选择题包含重复选项")
            supported, _ = self.match(question)
            if supported and supported != {options[question.answers[0]]}:
                raise ValueError("选择题答案与原题选项或标准答案不一致")


def check_original_answers(draft: PracticeDraft, source: str) -> None:
    ChoiceEvidence(source).validate(draft)
