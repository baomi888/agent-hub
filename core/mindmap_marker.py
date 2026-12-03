"""导图树的持久化：藏在正文末尾的隐藏标记（2026-12-03）

## 为什么不用数据库新列

给 `messages` 加 `mindmap` 列需要 `ALTER TABLE`。这台机器的 SQLite 是 WAL 模式，
今天已经真实踩过一次 `attempt to write a readonly database`（后端进程占着库）。
为了一个"附加显示"的能力去动核心表，风险与收益不匹配。

所以改走**零迁移**方案：把树编码后放在正文末尾的 HTML 注释里

    ...正文...
    <!--mindmap:{"ok":true,"tree":{...}}-->

好处：
  * 完全不动表结构，老数据老消息零影响；
  * 消息本来就是 TEXT，多存几百字节没有代价；
  * 刷新/退出重进后，前端从 content 里把标记剥出来就能重画图；
  * Markdown 渲染天然不显示 HTML 注释 —— 但**不能依赖这一点**，
    因为我们的 renderContent 是自己写的解析器，所以前端会显式剥离。

## 硬约束

  * 标记必须在**最末尾**：前端只认最后一个标记，正文中间出现同名字符串不受影响；
  * 只允许出现一次：写入前先剥掉旧的，避免多次追加层层套娃；
  * 剥标记要**幂等**：剥过一次再剥还是一样的结果。
"""

from __future__ import annotations

import json
import logging
import re

log = logging.getLogger(__name__)

# 用 HTML 注释包起来：即使前端哪一步漏了剥离，肉眼也不会看到一大坨 JSON
MARKER_OPEN = "<!--mindmap:"
MARKER_CLOSE = "-->"

# 匹配末尾的标记（贪婪到最后一个 -->）
_MARKER_RE = re.compile(r"\n?<!--mindmap:(\{.*?\})-->\s*$", re.DOTALL)


def embed(content: str, payload: dict) -> str:
    """把导图 payload 编码进正文末尾。payload 为空则原样返回。"""
    text = strip(content)
    if not payload:
        return text
    try:
        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    except Exception:  # noqa: BLE001 序列化失败就当没有导图，绝不能影响正文
        log.warning("导图 payload 序列化失败，跳过嵌入", exc_info=True)
        return text
    # </script> 之类的极端内容可能截断注释，转义掉尖括号
    raw = raw.replace("<", "\\u003c").replace(">", "\\u003e")
    return text + "\n" + MARKER_OPEN + raw + MARKER_CLOSE


def strip(content: str) -> str:
    """从正文末尾剥掉导图标记，返回纯正文。幂等。"""
    if not content or MARKER_OPEN not in content:
        return content or ""
    return _MARKER_RE.sub("", content).rstrip()


def extract(content: str) -> dict | None:
    """从正文里取出导图 payload；没有或解析失败返回 None。"""
    if not content or MARKER_OPEN not in content:
        return None
    m = _MARKER_RE.search(content)
    if not m:
        return None
    try:
        obj = json.loads(m.group(1).replace("\\u003c", "<").replace("\\u003e", ">"))
    except Exception:  # noqa: BLE001 坏标记当没有，不让它把整条消息搞坏
        log.info("导图标记解析失败，已忽略")
        return None
    return obj if isinstance(obj, dict) else None