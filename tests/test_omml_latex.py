"""docx 原生公式（OMML）→ LaTeX 测试（2027-01-02，Issue #91）。"""

from __future__ import annotations

import sys
import zipfile
from xml.etree import ElementTree as ET

sys.path.insert(0, ".")

from kb import omml, rag_core

_M = "http://schemas.openxmlformats.org/officeDocument/2006/math"


def _conv(body: str) -> str:
    el = ET.fromstring(f'<m:oMath xmlns:m="{_M}">{body}</m:oMath>')
    return omml.omml_to_latex(el)


def _r(text: str) -> str:
    return f"<m:r><m:t>{text}</m:t></m:r>"


def test_fraction_and_superscript():
    assert _conv(f"<m:f><m:num>{_r('a')}</m:num><m:den>{_r('b')}</m:den></m:f>") == r"\frac{a}{b}"
    assert _conv(f"<m:sSup><m:e>{_r('x')}</m:e><m:sup>{_r('2')}</m:sup></m:sSup>") == "x^{2}"


def test_subscript_and_radical():
    assert _conv(f"<m:sSub><m:e>{_r('x')}</m:e><m:sub>{_r('i')}</m:sub></m:sSub>") == "x_{i}"
    assert _conv(f"<m:rad><m:radPr/><m:deg><m:r><m:t>3</m:t></m:r></m:deg><m:e>{_r('x')}</m:e></m:rad>") == (
        r"\sqrt[3]{x}"
    )
    assert _conv(f"<m:rad><m:radPr/><m:deg/><m:e>{_r('y')}</m:e></m:rad>") == r"\sqrt{y}"


def test_nary_and_delimiter():
    nary = (
        '<m:nary><m:naryPr><m:chr m:val="∑"/></m:naryPr>'
        f"<m:sub>{_r('i=1')}</m:sub><m:sup>{_r('n')}</m:sup><m:e>{_r('x')}</m:e></m:nary>"
    )
    assert _conv(nary) == r"\sum_{i=1}^{n} x"
    delim = f'<m:d><m:dPr><m:begChr m:val="("/><m:endChr m:val="]"/></m:dPr><m:e>{_r("a")}</m:e></m:d>'
    assert _conv(delim) == r"\left(a\right]"


def test_matrix_and_unknown_structure_keeps_text():
    matrix = (
        "<m:m>"
        f"<m:mr><m:e>{_r('a')}</m:e><m:e>{_r('b')}</m:e></m:mr>"
        f"<m:mr><m:e>{_r('c')}</m:e><m:e>{_r('d')}</m:e></m:mr>"
        "</m:m>"
    )
    assert _conv(matrix) == r"\begin{matrix}a & b \\ c & d\end{matrix}"
    # 未知标签也要把里面的文字拼出来，不能丢
    assert _conv(f"<m:phant><m:e>{_r('keep')}</m:e></m:phant>") == "keep"


def test_docx_text_inlines_omml_as_latex(tmp_path):
    """_docx_text 要把 m:oMath 变成 $...$，同时保留前后的 w:t 文字。"""
    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    xml = f"""<w:document xmlns:w="{w}" xmlns:m="{_M}"><w:body>
    <w:p><w:r><w:t xml:space="preserve">解：</w:t></w:r>
    <m:oMath><m:f><m:num><m:r><m:t>a</m:t></m:r></m:num><m:den><m:r><m:t>b</m:t></m:r></m:den></m:f></m:oMath>
    <w:r><w:t>。</w:t></w:r></w:p>
    </w:body></w:document>"""
    path = tmp_path / "formula.docx"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", xml)
    text = rag_core._docx_text(str(path))
    assert "解：" in text
    assert r"$\frac{a}{b}$" in text
    assert "。" in text
