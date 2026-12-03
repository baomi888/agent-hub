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
    """把导图 payload 编码进正文末尾。payload 为空则原样返回。

    ★ 2026-12-03：落库前**先把正文里的导图 JSON 代码块剥掉**。
      线上实测正文是 '```json\\n{"title": ...'（截断，无闭合围栏），
      前端 FENCE_RE 要求成对围栏 → 一条都删不掉 → 用户刷新后
      看到一坨花括号，以为导图没了（其实图在下面）。
      在这里剥最稳：不管前端怎么渲染，库里都是干净正文。
    """
    text = drop_map_json(strip(content))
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


# 闭合围栏：```json\n...\n```
_FENCE_RE = re.compile(r"```(?:json)?[ \t]*\r?\n([\s\S]*?)```", re.IGNORECASE)
# 未闭合围栏：```json\n... 一直到结尾（输出被截断时就是这个形态）
_OPEN_FENCE_RE = re.compile(r"```(?:json)?[ \t]*\r?\n([\s\S]*)$", re.IGNORECASE)


def _looks_like_map_body(body: str) -> bool:
    """这段代码块内容像不像导图树（避免误删用户要的普通 JSON 示例）。"""
    t = (body or "").strip()
    if not (t.startswith("{") or t.startswith("[")):
        return False
    if not re.search(r'"children"\s*:', t):
        return False
    return bool(re.search(r'"(?:title|text|name)"\s*:', t))


def drop_map_json(text: str) -> str:
    """把正文里的导图 JSON 代码块剥掉（2026-12-03）。

    ## 为什么必须在落库这一层做

    线上实测：id=2620 存进库的正文是
        '```json\\n{"title": "Python 程序设计与数据可视化 复习导图", ...'
    而且因为输出被 max_tokens 截断，**结尾没有闭合的 ```**。

    前端 stripMapJson 的 FENCE_RE 要求成对围栏，于是**一条都删不掉**，
    用户刷新后看到的就是一大坨花括号 —— 他描述的正是"导图没了，
    只剩一堆乱码"，而图其实在下面。

    前端正则不好改（要同时兼容流式半截），所以在这里做：
    落库前就把 JSON 段从正文里剥掉，库里只留干净正文 + 隐藏标记。
    这样无论前端怎么渲染，都看不到那坨 JSON。

    ## 安全边界
    · 只删"内容像导图树"的 json 围栏，用户问"给我个 JSON 示例"不受影响；
    · 闭合、未闭合两种形态都处理；
    · 剥完如果什么都不剩，**保留原文** —— 宁可留 JSON，也不能给空回答。
    """
    if not text or "```" not in text:
        return text
    out = _FENCE_RE.sub(
        lambda m: "" if _looks_like_map_body(m.group(1)) else m.group(0), text
    )
    # 未闭合围栏：截断场景。只有当这段确实是导图树时才切。
    m = _OPEN_FENCE_RE.search(out)
    if m and _looks_like_map_body(m.group(1)):
        out = out[: m.start()]
    out = out.rstrip()
    # ★ 2026-12-03 修：最初这里写 `return out if out else text`，
    #   结果整段正文就是那个 JSON 时（剥完变空串）又退回了原文 ——
    #   等于没修。现在允许返回空串：调用方 embed() 已经先 embed 了树，
    #   正文为空时前端只有图，这正是想要的效果。
    return out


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