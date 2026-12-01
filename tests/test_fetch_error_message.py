"""回归：连接层英文错误不得到达用户气泡（2026-12-01 用户实测 `network error`）。

前端没有单测框架，这里用 Python 读 TS 源文件做两件事：
  1. 把 `describeFetchError` 的函数体抽成等价 JS 交给 node 执行，逐条验翻译；
  2. 静态断言 sse.ts / page.tsx **真的调用了**它 —— 防止"函数写了但没接上"
     的假绿（只验函数本身，调用点断了照样出问题）。

node 不可用跳过函数体测试，但静态断言始终跑。
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ERRORS_TS = ROOT / "frontend" / "src" / "lib" / "errors.ts"
SSE_TS = ROOT / "frontend" / "src" / "lib" / "sse.ts"
PAGE_TSX = ROOT / "frontend" / "src" / "app" / "(console)" / "page.tsx"


@pytest.fixture(scope="module")
def fn_body() -> str:
    src = ERRORS_TS.read_text(encoding="utf-8")
    m = re.search(
        r"export function describeFetchError\(e: unknown\): string \{(.*?)\n\}",
        src,
        re.S,
    )
    assert m, "describeFetchError 必须存在且签名未变"
    return m.group(1)


@pytest.mark.parametrize(
    ("raw", "should_translate"),
    [
        ("network error", True),
        ("Network Error", True),
        ("Failed to fetch", True),
        ("Load failed", True),
        ("TypeError: Failed to fetch", True),
        ("TypeError: Network request failed", True),
        ("networkrequestfailed", True),
        # 不该误伤的：后端业务错误已经翻译成中文，原样保留
        ("服务暂时不可用，请稍后重试", False),
        ("HTTP 500", False),
        ("请求参数有误：code: Field required", False),
    ],
)
def test_describe_fetch_error(fn_body: str, raw: str, should_translate: bool):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 不可用")
    script = "function describeFetchError(e) {" + fn_body + "}\n"
    script += (
        "const r = describeFetchError(new Error("
        + json.dumps(raw, ensure_ascii=False)
        + ")); process.stdout.write(JSON.stringify(r));"
    )
    out = subprocess.run(
        [node, "-e", script], capture_output=True, text=True, timeout=15, check=True
    )
    result = json.loads(out.stdout)
    translated = result != raw
    assert translated is should_translate, f"{raw!r} -> {result!r}"
    if should_translate:
        assert "连接中断" in result and "重试" in result, result


def test_sse_calls_translator_on_both_fetch_and_read():
    """fetch 失败与 reader.read 中断两条路径都要翻译，且 AbortError 保留。"""
    src = SSE_TS.read_text(encoding="utf-8")
    assert "describeFetchError" in src, "sse.ts 必须导入翻译函数"
    # 两处 throw new Error(describeFetchError(...))：fetch 层 + read 层
    assert src.count("throw new Error(describeFetchError(e))") == 2, (
        "sse.ts 需要在 fetch catch 和 reader.read catch 都调用翻译函数"
    )
    assert src.count('e.name === "AbortError"') == 2, (
        "两条路径都要保留 AbortError，否则用户点停止会被当成错误"
    )


def test_page_calls_translator_as_fallback():
    src = PAGE_TSX.read_text(encoding="utf-8")
    assert "const detail = describeFetchError(e);" in src, (
        "page.tsx 的 catch 兜底也要翻译，否则 player 等其它来源的英文会漏出去"
    )


def test_translator_does_not_touch_business_errors(fn_body: str):
    """反证：业务错误文案不能被误判成网络问题。"""
    node = shutil.which("node")
    if not node:
        pytest.skip("node 不可用")
    script = "function describeFetchError(e) {" + fn_body + "}\n"
    script += (
        "const cases = "
        + json.dumps(
            ["服务暂时不可用，请稍后重试", "HTTP 429", "请求参数有误：x: bad"],
            ensure_ascii=False,
        )
        + ";\n"
    )
    script += (
        "const out = cases.map(c => describeFetchError(new Error(c)));"
        " process.stdout.write(JSON.stringify(out));"
    )
    out = subprocess.run(
        [node, "-e", script], capture_output=True, text=True, timeout=15, check=True
    )
    assert json.loads(out.stdout) == [
        "服务暂时不可用，请稍后重试",
        "HTTP 429",
        "请求参数有误：x: bad",
    ]
