"""Check explicit evidence requirements without changing retrieval or claiming entailment."""

import re
import unicodedata

from kb import policy

_ORG = re.compile(
    r"(?:^|[、,，;；]|以及|和|与|及)\s*(?:(?:同时|另外|此外|并且)\s*)?"
    r"([\u4e00-\u9fff]{2,16}?(?:大学|学院|医院|公司|研究院))")
_YEAR = re.compile(r"(?<!\d)(20\d{2})(?:年(?!级|届)|[-/]\d{1,2})")
_DATE = r"(?:20\d{2}年)?\d{1,2}月\d{1,2}[日号]|20\d{2}[-/]\d{1,2}[-/]\d{1,2}"
_PUBLICATION = re.compile(r"(?:网页)?(?:发布日期|发布时间|更新日期|更新时间|发文日期)\s*[:：]?\s*(?:" + _DATE + r")")
_NUMBER = r"(?:\d+(?:\.\d+)?|[零〇一二两三四五六七八九十百千万]+)"
_DETAILS = (
    ("date", re.compile(r"具体日期|截止日期|哪[一]?天|几月几[日号]|几号|何日"), re.compile(_DATE)),
    ("money", re.compile(r"票价|费用|收费|多少钱|价格|金额|费(?:各|分别)?(?:是)?多少"), re.compile(
        rf"(?:[¥￥]\s*{_NUMBER}|{_NUMBER}\s*(?:元|人民币)|免费|免收|不收费)"
    )),
    ("floor", re.compile(r"楼层|几楼|第几层|哪[一]?层"), re.compile(rf"(?:第|地下)?{_NUMBER}[楼层]|[Bb]\d+层")),
)
_QUESTION = re.compile(
    r"请问|请|比较|对比|对照|具体|分别|是否|多少|什么|如何|哪些|哪个|在哪|什么时候|可以|能否|是多少|有关|相关"
)
_GENERIC = {
    "本科", "科生", "研究", "究生", "学生", "图书", "书馆", "日期",
    "时间", "政策", "规定", "规则", "新规", "办理", "申请", "截止",
}


def _normalize(text):
    return unicodedata.normalize("NFKC", text or "").lower()


def _scopes(question):
    question = re.sub(r"^(?:请问|请|比较|对比|对照)+", "", question)
    return list(dict.fromkeys(
        m[1] for m in _ORG.finditer(question)
        if not m[1].startswith(("本", "该", "所在", "学校", "任课"))
    ))


def comparison_topic(question):
    """仅识别明确共享同一比较维度的机构，独立子问题仍分别处理。"""
    q = _normalize(question)
    match = re.search(r"在([^,;。？！?!]{2,32}?)方面(?:有何|有什么|的|存在哪些)?(?:区别|差异|不同)", q)
    if not match:
        match = re.search(r"(?:大学|学院|医院|公司|研究院)的([^,;。？！?!]{2,32}?)(?:分别|各)(?:是|有|为|多少)", q)
    if not match:
        return [], ""
    scopes = _scopes(q[:match.start(1)])
    return (scopes, match[1]) if len(scopes) >= 2 else ([], "")


def _clauses(text):
    """Keep comma-separated modifiers together, split explicit changes of subject or year."""
    for paragraph in re.split(r"[。；;\n]", text):
        parts = []
        years, scopes = set(), set()
        for part in re.split(r"[,，]", paragraph):
            local_years = set(_YEAR.findall(part))
            local_scopes = set(_scopes(part.strip()))
            if parts and ((local_years and years and local_years != years)
                          or (local_scopes and scopes and local_scopes != scopes)):
                yield "，".join(parts)
                parts, years, scopes = [], set(), set()
            parts.append(part)
            years.update(local_years)
            scopes.update(local_scopes)
        if parts:
            yield "，".join(parts)


def check(question, hits, tokenize):
    """Return missing explicit requirements, not a binary factual verdict.

    Match requirements on a candidate, not on a bag of unrelated snippets.
    Comparison objects may be supported by different candidates. A passed check
    only means no obvious missing requirement was detected.
    """
    question = _normalize(question)
    scopes = _scopes(question)
    years = set(_YEAR.findall(question))
    period = policy.query_period(question) if years else None
    details = [(name, pattern) for name, cue, pattern in _DETAILS if cue.search(question)]
    # Listing fee types or explaining payment is not asking for a monetary value.
    if not re.search(r"多少|几元|多少钱|具体金额", question):
        details = [(name, pattern) for name, pattern in details if name != "money"]
    if not re.search(r"多少|多少钱|几|什么|具体|哪|何|截止日期|楼层[?？]?$", question):
        details = []
    topic = _YEAR.sub(" ", question)
    for scope in scopes:
        topic = topic.replace(scope, " ")
    for _, cue, _ in _DETAILS:
        # Keep fee names such as 学费 and 住宿费 as topic terms.
        topic = cue.sub(lambda m: "费" if m[0].startswith("费") else " ", topic)
    if "多少" in question:
        # “借阅额度多少”中的额度是询问量词，原文常用“可借30册”作答。
        topic = re.sub(r"额度|数量|数额", " ", topic)
    terms = {t for t in tokenize(_QUESTION.sub(" ", topic)) if len(t) >= 2} - _GENERIC
    _, shared = comparison_topic(question)
    shared_terms = set(tokenize(shared)) - _GENERIC
    # 简短的单机构金额、数量问题不能仅靠机构名或一个共同词通过。
    quantity = len(scopes) == 1 and "多少" in question and not re.search(r"[,;、]|以及|和|与|分别|各多少", question)
    required_terms = shared_terms or terms
    minimum = 2 if (shared_terms or quantity) and len(required_terms) >= 3 else 1

    def related(text):
        return not required_terms or len(required_terms.intersection(tokenize(text))) >= minimum

    candidates = []
    for doc, _ in hits:
        body = _normalize(doc.page_content)
        section = _normalize(doc.metadata.get("section_path") or "")
        scope_text = body + "\n" + section
        facts = body if re.search(r"发布|更新|发文", question) else _PUBLICATION.sub(" ", body)
        explicit_years = set(_YEAR.findall(facts + "\n" + _PUBLICATION.sub(" ", section)))
        # A declared validity interval can establish applicability, not an answer value.
        validity = policy.time_bias(doc.metadata, period)
        covered = validity > 0
        if validity < 0:
            explicit_years = set()
        topical = related(facts + "\n" + section)
        mentioned_scopes = {scope for scope in scopes if scope in scope_text}
        found = []
        for clause in _clauses(facts) if details else ():
            local_scopes = {scope for scope in mentioned_scopes if scope in clause}
            if not local_scopes and len(mentioned_scopes) == 1 and not _scopes(clause.strip()):
                local_scopes = mentioned_scopes
            local_years = set(_YEAR.findall(clause))
            if not local_years and len(explicit_years) == 1:
                local_years = explicit_years
            values = set()
            for name, pattern in details:
                if not pattern.search(clause):
                    continue
                if (name == "date" and "截止" in question
                        and not re.search(r"截止|截至|最迟|之前|以前|报名时间|申请时间", clause)):
                    continue
                if not related(clause + "\n" + section):
                    continue
                values.add(name)
            if values:
                found.append((local_scopes, local_years, values))
        candidates.append((scope_text, explicit_years, covered, topical, found))

    issues = []
    for scope in scopes or [""]:
        matches = [c for c in candidates if not scope or scope in c[0]]
        if not matches:
            issues.append("scope:" + scope if scope else "no_evidence")
            continue
        if years or details or shared_terms or quantity:
            topical = [c for c in matches if c[3]]
            if not topical:
                issues.append("topic")
                continue
            for year in sorted(years):
                if not any(year in c[1] or c[2] for c in topical):
                    issues.append("year:" + year)
            # The requested value must be supported for each requested year:
            # a 2026 price cannot fill a missing 2027 price.
            for year in sorted(years) or [None]:
                eligible = [c for c in topical if year is None or c[2] or year in c[1]]
                if not eligible:
                    continue
                values = [names for c in eligible for objs, dates, names in c[4]
                          if (not scope or scope in objs)
                          and (year is None or year in dates or (c[2] and not dates))]
                for name, _ in details:
                    if not any(name in names for names in values):
                        issues.append(name)
                if details and not any(all(name in names for name, _ in details) for names in values):
                    if all(any(name in names for names in values) for name, _ in details):
                        issues.append("combined_requirements")
    return list(dict.fromkeys(issues))
