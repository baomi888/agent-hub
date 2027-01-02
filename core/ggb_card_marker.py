"""画图卡片（ggb_draw 工具产物）的持久化：藏在正文末尾的隐藏标记。

与 `core/mindmap_marker.py` 同一套零迁移思路，先读那份文件的完整说明
（为什么不动表结构、为什么放末尾、为什么必须幂等）。差异点只有两个：

1. payload 是**数组**：同一轮回答模型可能调多次 ggb_draw（画两张图），
   `<!--ggbcard:[{...},{...}]-->`。
2. 嵌入顺序：ggbcard 标记在 mindmap 标记**之前**——mindmap 的剥离正则
   锚定"正文最末尾"（`<!--mindmap:...-->\\s*$`），ggbcard 必须排在它前面，
   否则刷新后导图标记剥不掉（会露出一坨 JSON）。调用方（api/chat.py 的
   _clean_text）负责保证这个顺序。

硬约束（与 mindmap_marker 相同）：
  * 幂等：embed 前先剥掉旧标记，剥过一次再剥结果一致；
  * 只在末尾追加一次；序列化失败静默跳过，绝不影响正文落库。
"""

from __future__ import annotations

import json
import logging
import re

log = logging.getLogger(__name__)

MARKER_OPEN = "<!--ggbcard:"
MARKER_CLOSE = "-->"

# 剥离：按"完整段"删（从 <!--ggbcard: 到最近的 -->），残缺段也能整段清掉，
# 不会把正文中间的内容误伤（懒惰匹配到第一个 --> 为止）。
_STRIP_RE = re.compile(r"\n?<!--ggbcard:[\s\S]*?-->")
# 提取：先切段，再在段内取首个 [ 到最后一个 ] 之间的 JSON。
# 段内截断（题目里出现 \u003c 转义后不可能有 -->，正常嵌入不会截断；
# 手改/极端情况）时该段解析失败即跳过，不影响其他段。
_SEGMENT_RE = re.compile(r"<!--ggbcard:([\s\S]*?)-->")


def embed(content: str, cards: list[dict] | None) -> str:
    """把画图卡片数组编码进正文末尾。cards 为空则只做剥离清理后原样返回。"""
    text = strip(content or "")
    if not cards:
        return text
    try:
        raw = json.dumps(cards, ensure_ascii=False, separators=(",", ":"))
    except Exception:  # noqa: BLE001 序列化失败就当没有卡片，绝不能影响正文
        log.warning("ggb 卡片 payload 序列化失败，跳过嵌入", exc_info=True)
        return text
    # </script> / 注释截断的极端内容：转义掉尖括号（与 mindmap_marker 同一招）
    raw = raw.replace("<", "\\u003c").replace(">", "\\u003e")
    return text + "\n" + MARKER_OPEN + raw + MARKER_CLOSE


def strip(content: str) -> str:
    """从正文里剥掉所有画图卡片标记，返回纯正文。幂等。"""
    if not content or MARKER_OPEN not in content:
        return content or ""
    return _STRIP_RE.sub("", content).rstrip()


def extract(content: str) -> list[dict]:
    """从正文里提取卡片数组（刷新后前端恢复用）。没有或解析失败返回 []。"""
    if not content or MARKER_OPEN not in content:
        return []
    out: list[dict] = []
    for m in _SEGMENT_RE.finditer(content):
        seg = m.group(1)
        i, j = seg.find("["), seg.rfind("]")
        if i < 0 or j <= i:
            continue
        try:
            raw = seg[i : j + 1].replace("\\u003c", "<").replace("\\u003e", ">")
            data = json.loads(raw)
            if isinstance(data, list):
                out.extend(x for x in data if isinstance(x, dict))
        except Exception:  # noqa: BLE001 —— 标记残缺（截断/手改）就跳过这段
            log.debug("ggb 卡片标记解析失败，跳过", exc_info=True)
    return out
