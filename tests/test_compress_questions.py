"""早期提问保真回归（2026-12-05）：压缩后不能说"你没问过"。

背景
----
`build_compressed_segment` 原先把 user/assistant 混成一大段交给
`extractive_compress`，只保留"首句 + 含实体句 + 末句"。于是长会话第一次
压缩之后，批里中间的提问（不含 URL/文件名）整条消失——普通用户表现为
"很早的问题被压没了"，模型下一轮答"你没问过"。

现在默认走 `compress_turns`：user 行按条保留原文（超了截尾），
assistant 行只留首/末句。本文件锁住这个口径：

  A 不含实体的中间提问仍在压缩段里（旧实现必挂）
  B 长提问截断保留开头、不整条丢
  C 长助手回答被压短、保留结论
  D 段总长受预算约束
  E 注入 compressor 时仍走整段旧行为（测试/LLM 摘要口子不变）
  F 端到端：maybe_compress 落库的压缩块含第 0 问

离线、不联网、不碰真实 data/。
"""

from __future__ import annotations

import os
import sys
import tempfile

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)

_TMP = tempfile.mkdtemp(prefix="ctx_q_", dir=_ROOT)
os.environ["DATA_DIR"] = _TMP
# import core.session 时模块级 _init_db() 会立刻开库；必须钉到临时库，
# 否则会去开真实 data/sessions.db（WAL 建 -wal 被目录 ACL 拒，直接抛
# "unable to open database file"），而且可能污染真实数据。
os.environ["AGENT_HUB_DB"] = os.path.join(_TMP, "sessions.db")

try:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
except Exception:  # noqa: BLE001
    pass

from core import config  # noqa: E402

config.COMPRESS_ENABLED = True
config.COMPRESS_MAX_CONTEXT_CHARS = 300
config.COMPRESS_KEEP_TURNS = 2
config.COMPRESS_KEEP_TURNS_EXPANDED = 4
config.COMPRESS_MAX_SUMMARY_CHARS = 4000
config.COMPRESS_MAX_SEGMENTS = 12
config.COMPRESS_USER_KEEP_CHARS = 200
config.COMPRESS_ASSIST_KEEP_CHARS = 80

from core import context_compress as cc  # noqa: E402
from core import session as store  # noqa: E402

FAILS: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(("  PASS  " if cond else "  FAIL  ") + name + (("  " + str(detail)) if detail else ""))
    if not cond:
        FAILS.append(name)


def _long_assistant() -> str:
    return "先写需求分析，再实现核心功能，最后补测试和文档。" * 6


def main() -> int:
    # ---------- A：中间提问不丢 ----------
    print("[A] 不含实体的中间提问仍在压缩段里")
    msgs = []
    for i in range(6):
        msgs.append({"role": "user", "content": f"第{i}问：我下周要交课程设计，先做哪部分"})
        msgs.append({"role": "assistant", "content": _long_assistant()})
    seg = cc.compress_turns(msgs, max_chars=400)
    check("第 0 问在", "第0问" in seg, seg[:30])
    check("中间第 3 问也在", "第3问" in seg, seg)
    check("末尾第 5 问也在", "第5问" in seg, seg[-60:])
    check("每一行都有角色前缀", seg.count("用户: ") == 6 and seg.count("助手: ") == 6)

    # ---------- B：长提问截断保留开头 ----------
    print("\n[B] 长提问截断保留开头、不整条丢")
    long_q = "我想问一个特别长的问题：" + "关于复习计划的细节，" * 12 + "最后这里要保留吗"
    seg_b = cc.compress_turns(
        [{"role": "user", "content": long_q}, {"role": "assistant", "content": "收到。"}],
        max_chars=200,
        user_chars=60,
    )
    check("以提问开头", seg_b.startswith("用户: 我想问一个特别长的问题："), seg_b[:30])
    check("截断有省略号", seg_b.splitlines()[0].endswith("…"), seg_b.splitlines()[0])
    check("段长受限", len(seg_b) <= 200, len(seg_b))

    # ---------- C：助手回答压短 ----------
    print("\n[C] 长助手回答被压短、保留结论")
    seg_c = cc.compress_turns(
        [{"role": "user", "content": "怎么复习"}, {"role": "assistant", "content": _long_assistant()}],
        max_chars=400,
        assist_chars=80,
    )
    line = [ln for ln in seg_c.splitlines() if ln.startswith("助手: ")][0]
    check("助手行不超过额度", len(line) <= len("助手: ") + 80 + 2, len(line))
    check("结论句还在", "补测试和文档" in line, line)

    # ---------- D：总预算 ----------
    print("\n[D] 段总长受预算约束")
    many = []
    for i in range(12):
        many.append({"role": "user", "content": f"第{i}问：" + "这个问题很长，" * 20})
        many.append({"role": "assistant", "content": _long_assistant()})
    seg_d = cc.compress_turns(many, max_chars=300)
    check("不超过预算", len(seg_d) <= 300, len(seg_d))

    # ---------- E：注入 compressor 仍走整段旧行为 ----------
    print("\n[E] 注入 compressor 时仍走整段旧行为")
    seg_e, raw_e = cc.build_compressed_segment(msgs, compressor=lambda _raw: "一句话总结")
    check("整段交给注入的压缩器", seg_e == "一句话总结", seg_e)
    check("原始文本含角色前缀", raw_e.startswith("user: 第0问"), raw_e[:20])

    # ---------- F：端到端落库 ----------
    print("\n[F] 端到端：maybe_compress 落库的压缩块含第 0 问")
    try:
        import langchain_core  # noqa: F401  落库路径经 kb.dialogue_import 切句，要它
    except Exception:  # noqa: BLE001
        # 精简环境（只有 dotenv）没装 langchain；落库路径只用 Document 这个数据壳，
        # 现场注入最小实现即可，不引入额外依赖。
        import types

        class _Doc:
            def __init__(self, page_content: str = "", metadata: dict | None = None) -> None:
                self.page_content = page_content
                self.metadata = metadata or {}

        _lc = types.ModuleType("langchain_core")
        _docs = types.ModuleType("langchain_core.documents")
        _docs.Document = _Doc  # type: ignore[attr-defined]
        _lc.documents = _docs  # type: ignore[attr-defined]
        sys.modules["langchain_core"] = _lc
        sys.modules["langchain_core.documents"] = _docs
    store._db_path = lambda: os.path.join(_TMP, "questions.db")  # type: ignore[assignment]
    store._init_db()
    sid = "s_questions"
    with store._get_conn() as conn:  # noqa: SLF001
        conn.execute(
            "INSERT INTO conversations (id, owner_id, title, created_at, updated_at) "
            "VALUES (?,?,?,?,?)",
            (sid, "u1", sid, 0, 0),
        )
    for i in range(8):
        store.add_message("u1", sid, "user", f"第{i}问：我下周要交课程设计，先做哪部分")
        store.add_message("u1", sid, "assistant", _long_assistant())
    r = cc.maybe_compress("u1", sid, force=True)
    check("压缩写入成功", r["ok"] is True, r)
    block, _upto = cc.load_summary("u1", sid)
    rendered = block.render()
    check("压缩块里有第 0 问", "第0问" in rendered, rendered[:80])
    check("压缩块保留角色行", "用户: " in rendered and "助手: " in rendered)
    out = cc.assemble_history("u1", sid, store.get_messages("u1", sid))
    check("组装后的历史里仍能看到第 0 问", any("第0问" in m["content"] for m in out))

    # ---------- G：输入预算裁剪不丢压缩前置 ----------
    # 第二条丢法：api/chat.py 按 CHAT_HISTORY_MAX_CHARS 从最新往旧裁，
    # 压缩前置是最旧的一条，会被第一个丢。trim_with_prelude 把它钉住。
    print("\n[G] 输入预算裁剪不丢压缩前置")
    prelude = {"role": "user", "content": cc.PRELUDE_HEAD + "[COMPRESSED-1] 用户: 第0问"}
    ack = {"role": "assistant", "content": cc.PRELUDE_ACK}
    tail = []
    for i in range(40):
        tail.append({"role": "user", "content": f"最近第{i}问：" + "细节" * 30})
        tail.append({"role": "assistant", "content": "回答" * 30})
    trimmed = cc.trim_with_prelude([prelude, ack] + tail, 400)
    check("前置仍在首位", bool(trimmed) and trimmed[0] is prelude)
    check("确实裁掉了旧消息", len(trimmed) < len(tail) + 2, len(trimmed))
    check("最新一轮还在", trimmed[-1] is tail[-1])
    big = {"role": "user", "content": cc.PRELUDE_HEAD + "很长的摘要" * 100}
    t2 = cc.trim_with_prelude([big] + tail, 100)
    check("前置自身超预算也不丢", t2[0] is big)
    no_pre = cc.trim_with_prelude(tail, 400)
    check("没有前置时按老口径裁", len(no_pre) < len(tail) and no_pre[-1] is tail[-1])

    print()
    if FAILS:
        print(f"SELF-CHECK FAILED：{len(FAILS)} 项 -> {FAILS}")
        return 1
    print(
        "SELF-CHECK PASSED：中间提问 / 长提问截断 / 助手压短 / 预算 / 注入口子 / "
        "端到端 / 前置钉住 全部符合预期"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
