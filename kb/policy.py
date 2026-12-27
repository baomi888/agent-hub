"""保守的政策时效元数据。只识别明确完整日期，不从文件名推断。"""

import calendar
import re
from datetime import date
from itertools import combinations
from pathlib import PurePath

_DATE = r"(20\d{2})(?:年|-)(\d{1,2})(?:月|-)(\d{1,2})日?(?!\d)"
_FULL = re.compile(r"(?<!\d)" + _DATE + r"(?!\d)")
_MONTH = re.compile(r"(?<!\d)(20\d{2})年(\d{1,2})月")
_YEAR = re.compile(r"(?<!\d)(20\d{2})年(?!\d)")
_SCOPE = r"本(?:办法|规定|通知|细则|条例|规则|制度|文件|方案)"
_FROM = re.compile(
    rf"(?:{_SCOPE}\s*自\s*{_DATE}\s*起?\s*(?:施行|执行|生效)"
    rf"|(?:^|\n)\s*(?:生效日期|施行日期|有效期自)\s*[:：]\s*{_DATE})",
    re.MULTILINE,
)
_THROUGH = re.compile(
    rf"(?:{_SCOPE}\s*(?:的)?有效期(?:至|截至)\s*{_DATE}"
    rf"|(?:^|\n)\s*(?:有效期至|有效截止日期)\s*[:：]\s*{_DATE})",
    re.MULTILINE,
)


def _parsed(parts):
    try:
        return date(*map(int, parts)).isoformat()
    except (TypeError, ValueError):
        return None


def extract_validity(docs):
    """有效截止日按包含当日处理。多个不同声明时不生成该边界。"""
    values = {}
    for key, pattern in (("effective_from", _FROM), ("effective_through", _THROUGH)):
        found = set()
        for doc in docs:
            for match in pattern.finditer(doc.page_content):
                groups = match.groups()
                value = _parsed(groups[:3] if groups[0] else groups[3:6])
                if value is None:
                    found.add(None)
                else:
                    found.add(value)
        if len(found) == 1 and None not in found:
            values[key] = found.pop()
    if values.get("effective_from", "") > values.get("effective_through", "9999"):
        return {}
    return values


def query_period(question):
    """只有一个明确时间范围才参与偏序；多年份对比及年级不参与。"""
    periods = []
    def full(match):
        day = _parsed(match.groups())
        periods.append((day, day) if day else None)
        return " "
    def month(match):
        y, m = map(int, match.groups())
        try:
            periods.append((date(y, m, 1).isoformat(), date(y, m, calendar.monthrange(y, m)[1]).isoformat()))
        except ValueError:
            periods.append(None)
        return " "
    rest = _MONTH.sub(month, _FULL.sub(full, question or ""))
    for match in _YEAR.finditer(rest):
        year = match[1]
        periods.append((year + "-01-01", year + "-12-31"))
    distinct = set(periods)
    return next(iter(distinct)) if len(distinct) == 1 else None


def time_bias(meta, period):
    """明确不重叠降权、明确覆盖加权；日期缺失或仅部分重叠保持中性。"""
    if not period:
        return 0.0
    start, end = period
    valid_from, through = meta.get("effective_from"), meta.get("effective_through")
    if (valid_from and valid_from > end) or (through and through < start):
        return -0.12
    if valid_from and through and valid_from <= start and through >= end:
        return 0.06
    return 0.0


def citation_dates(hits):
    return [
        {"ref": i, **{k: d.metadata[k] for k in ("effective_from", "effective_through") if d.metadata.get(k)}}
        for i, (d, _) in enumerate(hits, 1)
        if d.metadata.get("effective_from") or d.metadata.get("effective_through")
    ]


# 只比对同名版本中明确独立的一行截止日期，不把不同事项或例外条款混为一谈。
_DEADLINE = re.compile(
    rf"^\s*([\u4e00-\u9fffA-Za-z0-9]{{2,40}}?(?:报名|申请|提交)截止(?:时间|日期))"
    rf"\s*(?:为|[:：])\s*{_DATE}\s*[。；;]?\s*$",
    re.MULTILINE,
)


def _deadline_claims(doc):
    claims = {}
    for match in _DEADLINE.finditer(doc.page_content):
        day = _parsed(match.groups()[1:])
        if day:
            claims.setdefault(match[1], set()).add(day)
    return claims


def _family(source):
    path = PurePath(source.replace("\\", "/"))
    return re.sub(r" \(\d{1,9}\)$", "", path.stem) + path.suffix.casefold()


def _disjoint(a, b):
    return any(
        x.get("effective_through") and y.get("effective_from")
        and x["effective_through"] < y["effective_from"]
        for x, y in ((a, b), (b, a))
    )


def possible_conflicts(hits):
    """至多三组疑似冲突；原文没有证明适用范围相同，不能判定哪版正确。"""
    entries = [(i, d.metadata, _deadline_claims(d)) for i, (d, _) in enumerate(hits, 1)]
    conflicts = []
    for (i, a, claims_a), (j, b, claims_b) in combinations(entries, 2):
        sa, sb = a.get("source"), b.get("source")
        if not sa or not sb or _family(sa) != _family(sb) or _disjoint(a, b):
            continue
        if sa == sb and (
            not a.get("original_digest") or not b.get("original_digest")
            or a["original_digest"] == b["original_digest"]
        ):
            continue
        if a.get("original_digest") and a["original_digest"] == b.get("original_digest"):
            continue
        if a.get("section_path") and b.get("section_path") and a["section_path"] != b["section_path"]:
            continue
        if any(
            len(days) == len(claims_b[key]) == 1 and days != claims_b[key]
            for key, days in claims_a.items() if key in claims_b
        ):
            conflicts.append([i, j])
            if len(conflicts) == 3:
                break
    return conflicts


def conflict_note(assessment):
    pairs = assessment.get("policy_conflicts") or []
    if not pairs:
        return ""
    refs = "、".join(f"[{a}] 与 [{b}]" for a, b in pairs)
    return (
        f"【疑似政策冲突】同名版本的明确截止日期不一致：{refs}。"
        "核对适用对象、例外和时效；无法确认时并列引用差异，不擅自选定一版。"
    )


def validity_note(assessment):
    dates = assessment.get("policy_dates") or []
    if not dates:
        return ""
    lines = [
        "【原文明确声明的时效边界】",
        "核对问题时间与适用范围；未知边界不能推定永久有效或已经失效。旧版可用于历史问题。",
    ]
    for item in dates:
        lines.append(
            f"[{item['ref']}] 生效：{item.get('effective_from', '未知')}；"
            f"有效截止（含当日）：{item.get('effective_through', '未知')}"
        )
    return "\n".join(lines)
