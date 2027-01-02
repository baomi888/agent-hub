"""Word 原生公式（OMML）→ LaTeX 的轻量转换。

## 背景（2027-01-02）

``kb/rag_core.py::_docx_text`` 原来只收集 ``w:t`` 文本节点。Word 原生公式
存在 ``m:oMath`` 里、文字节点是 ``m:t``（另一个命名空间），因此**整条公式
一个字符都抽不到**——试卷里"解：〔公式〕。"只剩个占位符。

这里用纯标准库做一份够用的 OMML → LaTeX：分式、上下标、根式、n 元运算符
（Σ ∫）、定界符、矩阵、函数、重音/上划线等。不是完整实现（OMML 规范很大，
双行/边框等冷门结构直接降级为子元素拼接），但覆盖课程资料里的常见写法；
无法识别时也**只降级、不丢字**。

输出不含 ``$`` 包裹，由调用方（``_docx_text``）决定怎么标数学片段。
"""

from __future__ import annotations

_ACCENTS = {
    "\u0302": r"\hat",  # combining circumflex
    "^": r"\hat",
    "\u0303": r"\tilde",
    "~": r"\tilde",
    "\u0304": r"\bar",
    "\u0305": r"\bar",
    "\u20d7": r"\vec",
    "\u2192": r"\vec",
    "\u0307": r"\dot",
    "\u0308": r"\ddot",
}

_NARY = {
    "∑": r"\sum",
    "∏": r"\prod",
    "∐": r"\coprod",
    "∫": r"\int",
    "∬": r"\iint",
    "∭": r"\iiint",
    "∮": r"\oint",
    "⋃": r"\bigcup",
    "⋂": r"\bigcap",
    "⋁": r"\bigvee",
    "⋀": r"\bigwedge",
    "⨁": r"\bigoplus",
    "⨂": r"\bigotimes",
}


def _local(el) -> str:
    tag = getattr(el, "tag", "")
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1]


def _attr(el, name: str):
    for key, value in getattr(el, "attrib", {}).items():
        if str(key).rsplit("}", 1)[-1] == name:
            return value
    return None


def _children(el, name: str):
    return [c for c in el if _local(c) == name]


def _child(el, name: str):
    for c in el:
        if _local(c) == name:
            return c
    return None


def _text(el) -> str:
    return "".join(_convert(c) for c in el if _local(c) != "rPr")


def _braced(value: str) -> str:
    """多字符/含运算符的底数或指数加花括号，单字符保持简洁。"""
    value = value.strip()
    if not value:
        return "{}"
    if len(value) == 1 or (value.startswith("{") and value.endswith("}")):
        return value
    return "{" + value + "}"


def _convert(el) -> str:
    name = _local(el)
    if not name:
        return ""
    if name == "t":
        return el.text or ""
    if name in ("r", "oMath", "oMathPara", "e", "num", "den", "sup", "sub", "lim", "fName", "deg"):
        return _text(el)

    if name == "f":
        num = _child(el, "num")
        den = _child(el, "den")
        return rf"\frac{{{_text(num) if num is not None else ''}}}{{{_text(den) if den is not None else ''}}}"

    if name == "sSup":
        base, sup = _child(el, "e"), _child(el, "sup")
        return f"{_braced(_text(base) if base is not None else '')}^{{{_text(sup) if sup is not None else ''}}}"

    if name == "sSub":
        base, sub = _child(el, "e"), _child(el, "sub")
        return f"{_braced(_text(base) if base is not None else '')}_{{{_text(sub) if sub is not None else ''}}}"

    if name == "sSubSup":
        base, sub, sup = _child(el, "e"), _child(el, "sub"), _child(el, "sup")
        return (
            f"{_braced(_text(base) if base is not None else '')}"
            f"_{{{_text(sub) if sub is not None else ''}}}"
            f"^{{{_text(sup) if sup is not None else ''}}}"
        )

    if name == "sPre":
        sub, sup, base = _child(el, "sub"), _child(el, "sup"), _child(el, "e")
        return (
            f"{{}}_{{{_text(sub) if sub is not None else ''}}}"
            f"^{{{_text(sup) if sup is not None else ''}}}"
            f"{{{_text(base) if base is not None else ''}}}"
        )

    if name == "rad":
        deg, body = _child(el, "deg"), _child(el, "e")
        degree = _text(deg).strip() if deg is not None else ""
        inner = _text(body) if body is not None else ""
        return rf"\sqrt[{degree}]{{{inner}}}" if degree else rf"\sqrt{{{inner}}}"

    if name == "nary":
        pr = _child(el, "naryPr")
        chr_el = _child(pr, "chr") if pr is not None else None
        symbol = (_attr(chr_el, "val") if chr_el is not None else None) or "∫"
        op = _NARY.get(symbol, symbol)
        sub, sup, body = _child(el, "sub"), _child(el, "sup"), _child(el, "e")
        lower = _text(sub).strip() if sub is not None else ""
        upper = _text(sup).strip() if sup is not None else ""
        out = op
        if lower:
            out += f"_{{{lower}}}"
        if upper:
            out += f"^{{{upper}}}"
        if body is not None:
            out += " " + _text(body)
        return out

    if name == "d":
        pr = _child(el, "dPr")
        beg = "("
        end = ")"
        sep = "|"
        if pr is not None:
            beg_el, end_el, sep_el = _child(pr, "begChr"), _child(pr, "endChr"), _child(pr, "sepChr")
            if beg_el is not None:
                beg = _attr(beg_el, "val") or ""
            if end_el is not None:
                end = _attr(end_el, "val") or ""
            if sep_el is not None:
                sep = _attr(sep_el, "val") or ""
        parts = [_text(c) for c in el if _local(c) == "e"]
        inner = f" {sep} ".join(parts)
        left = beg if beg else "."
        right = end if end else "."
        return rf"\left{left}{inner}\right{right}"

    if name == "m":
        rows: list[str] = []
        for mr in _children(el, "mr"):
            cells = [_text(c) for c in mr if _local(c) == "e"]
            rows.append(" & ".join(cells))
        return r"\begin{matrix}" + r" \\ ".join(rows) + r"\end{matrix}"

    if name == "eqArr":
        rows = [_text(c) for c in el if _local(c) == "e"]
        return r"\begin{aligned}" + r" \\ ".join(rows) + r"\end{aligned}"

    if name == "func":
        fn, arg = _child(el, "fName"), _child(el, "e")
        fname = _text(fn).strip() if fn is not None else ""
        return f"{fname}({_text(arg).strip() if arg is not None else ''})"

    if name == "limLow":
        base, lim = _child(el, "e"), _child(el, "lim")
        return f"{_braced(_text(base) if base is not None else '')}_{{{_text(lim) if lim is not None else ''}}}"

    if name == "limUpp":
        base, lim = _child(el, "e"), _child(el, "lim")
        return f"{_braced(_text(base) if base is not None else '')}^{{{_text(lim) if lim is not None else ''}}}"

    if name in ("acc", "bar", "groupChr"):
        pr = _child(el, f"{name}Pr")
        body = _child(el, "e")
        inner = _text(body) if body is not None else ""
        if name == "bar":
            pos = _attr(_child(pr, "pos"), "val") if pr is not None and _child(pr, "pos") is not None else "top"
            return rf"\underline{{{inner}}}" if pos == "bot" else rf"\overline{{{inner}}}"
        if name == "groupChr":
            return rf"\underbrace{{{inner}}}" if (
                pr is not None and _attr(_child(pr, "pos"), "val") == "bot"
            ) else rf"\overbrace{{{inner}}}"
        chr_el = _child(pr, "chr") if pr is not None else None
        accent = (_attr(chr_el, "val") if chr_el is not None else None) or "^"
        command = _ACCENTS.get(accent)
        if command:
            return rf"{command}{{{inner}}}"
        return rf"\overset{{{accent}}}{{{inner}}}"

    if name in ("box", "borderBox", "phant"):
        body = _child(el, "e")
        return _text(body) if body is not None else _text(el)

    if name.endswith("Pr") or name in ("ctrlPr", "rPr"):
        return ""

    # 未知结构：递归拼接子元素，至少不丢字
    return _text(el)


def omml_to_latex(el) -> str:
    """把 ``m:oMath`` / ``m:oMathPara`` 元素转成 LaTeX（不含 ``$`` 定界符）。"""
    try:
        return _convert(el).strip()
    except Exception:  # noqa: BLE001 —— 畸形公式不能把整篇 docx 解析带崩
        return ""
