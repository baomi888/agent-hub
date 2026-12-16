"""守卫测试：输入预算裁剪保留最近一条助手结构化长清单（任务 214）。

背景：用户让助手列出 100 道判断题，下一轮说「把答案替换后给我全部解析」。
CHAT_HISTORY_MAX_CHARS=24000 的裁剪从最新往旧累计，超预算就 break ——
上一轮的 100 题长清单如果超过预算会被整条丢掉，模型只能重编题。
"""

from __future__ import annotations

import sys

sys.path.insert(0, ".")

from core import context_compress as cc


def _quiz_answer(n: int = 100) -> str:
    lines = []
    for i in range(1, n + 1):
        lines.append(
            f"{i}. 第{i}题：关于注意与记忆关系的说法是否正确？（×）\n"
            f"解析：注意是记忆编码的前提，第{i}题把二者关系说反了，"
            f"正确说法见教材第{i}章第二节，复述是短时记忆进入长时记忆的必要条件，"
            f"而长时记忆的容量理论上是无限的，编码方式与提取线索共同决定保持效果。"
        )
    return "\n".join(lines)


def test_recent_structured_answer_survives_budget_trim():
    quiz = _quiz_answer(100)
    assert len(quiz) > 12000, "样本必须超过下面设置的预算，才会触发豁免分支"
    history = [
        {"role": "user", "content": "早期的旧问题"},
        {"role": "assistant", "content": "早期的旧回答"},
        {"role": "user", "content": "把复习资料里的判断题全部列出来"},
        {"role": "assistant", "content": quiz},
        {"role": "user", "content": "把答案替换之后给我全部的解析"},
    ]
    # 预算故意设得比清单本身还小，模拟 24000 字预算下清单被挤掉的场景
    out = cc.trim_with_prelude(history, 12000)

    texts = [m["content"] for m in out]
    assert any("第100题" in t for t in texts), "上一轮的结构化长清单被预算裁剪丢掉了"
    assert texts[-1] == "把答案替换之后给我全部的解析", "最新提问必须在最末尾"


def test_structured_answer_is_capped():
    huge = _quiz_answer(400)  # 远超单条硬上限
    history = [
        {"role": "user", "content": "列题"},
        {"role": "assistant", "content": huge},
        {"role": "user", "content": "给我解析"},
    ]
    out = cc.trim_with_prelude(history, 12000)
    kept_assist = [m for m in out if m["role"] == "assistant"]
    assert len(kept_assist) == 1
    assert len(kept_assist[0]["content"]) <= cc._TRIM_STRUCT_MAX_CHARS + 50


def test_plain_long_answer_still_trimmed():
    """普通长回答（非清单）不享受豁免，预算语义不变。"""
    plain = "这是一段很长的普通回答。" * 4000  # ~4.8 万字，无编号结构
    history = [
        {"role": "user", "content": "随便聊聊"},
        {"role": "assistant", "content": plain},
        {"role": "user", "content": "继续"},
    ]
    out = cc.trim_with_prelude(history, 3000)
    texts = [m["content"] for m in out]
    assert not any("很长的普通回答" in t for t in texts), "普通长回答不该被豁免"
    assert texts[-1] == "继续"


def test_older_structured_answer_not_exempted():
    """更早的清单不豁免：只有紧邻当前问题的那条助手回答才放行。"""
    quiz = _quiz_answer(100)
    history = [
        {"role": "user", "content": "列题"},
        {"role": "assistant", "content": quiz},
        {"role": "user", "content": "先聊点别的"},
        {"role": "assistant", "content": "好的，聊什么？"},
        {"role": "user", "content": "今天天气"},
    ]
    out = cc.trim_with_prelude(history, 5000)
    texts = [m["content"] for m in out]
    assert not any("第100题" in t for t in texts)
