"""Build synthetic requests offline in an isolated database. No provider credentials."""

import json
import random
import secrets
import sys
from pathlib import Path

from tools.run_isolated_tests import configure

from .context import Archive, Message, Scope, compact
from .evidence_budget import select
from .history_checks import augment
from .request_cost import observations

TOPICS = "青瓷展 纸鸢营 山地测绘 夜间观星 古籍修复 陶艺坊 竹编课 木版画 岩芯采样 潮汐调查".split()
FIELDS = "柜号 车次编号 集合点编号 席位号 箱号 仓位号 门牌号 排队号 样本号 设备号".split()
SYSTEM = (
    "根据按时间排列的记录解答问题。遵守用户限制，采用最后有效的信息。"
    "仅输出所求的数字，不要单位或解释。资料不足只输出未知。"
)


def fixtures(k, i, extended=False):
    rng = random.Random((94615 if extended else 31415) + k * 100 + i)
    x, y, z = rng.sample(range(101, 990), 3)
    topic, field = TOPICS[i], FIELDS[i]
    q = f"{topic}的{field}是多少？"
    fact = f"{topic}的{field}为{x}。"
    events = {1 + i % 5: fact}
    answer = x
    if k == 1:
        events = {2 + i % 4: f"{topic}可用{field}为{x}或{y}。", 8 + i % 9: f"{topic}禁止使用{field}{x}。"}
        q = f"{topic}应该选哪个{field}？"
        answer = y
    elif k == 2:
        events[11 + i * 2] = f"{topic}的{field}从今天起换成{y}，原安排失效。"
        answer = y
    elif k == 3:
        events = {21 + i % 8: fact, 15: f"{topic}预备组的{field}为{y}。", 30: f"另一场{topic}体验班的{field}为{z}。"}
        q = f"{topic}本场的{field}是多少？排除预备组与体验班。"
    elif k == 4:
        events = {3 + i * 3: fact}
        if i % 2:
            events[34] = f"更正：本次{topic}使用的{field}是{z}。"
            answer = z
    elif k == 5:
        team = "赤橙黄绿青蓝紫白黑灰"[i] + "杉队"
        events = {3 + i: f"{topic}由{team}负责，原有{x}份耗材。", 29 - i: f"{team}领取额外耗材{y}份。"}
        q = f"{topic}负责队领取后合计有多少份耗材？"
        answer = x + y
    if extended:
        # Keep tasks structurally matched, with new entities, evidence positions and numbers.
        new = "灯塔写生 地质实习 模型赛 植物标本 法语角 木偶剧 观鸟课 石刻拓印 定向赛 马术营".split()[i]
        q = q.replace(topic, new)
        if k < 4:
            events = {t * 2 + 1: text.replace(topic, new) for t, text in events.items()}
        else:
            events = {t: text.replace(topic, new) for t, text in events.items()}
    rows = []
    for turn in range(1, 71 if extended and k < 4 else 36):
        notes = []
        for _ in range(7 if k < 4 else 4):
            name = rng.choice([t for t in TOPICS if t != topic])
            a, b = rng.sample(range(11, 99), 2)
            notes.append(
                rng.choice(
                    [
                        f"{name}筹备组登记了{a}名志愿者，活动现场需安排{b}把椅子。",
                        f"{name}后勤清点：备用纸张{a}包，展板{b}块，待核实库存。",
                        f"{name}第{a}次讨论确认，现场讲解时间为{b}分钟，下午复盘。",
                        f"关于{name}，请核对第{a}页的排班表，上午场共{b}名观众。",
                    ]
                )
            )
        if extended:
            notes[0] = f"{new}宣传采编第{turn}次核对了{rng.randint(10, 99)}张照片。"
        if turn in events:
            notes.insert(2, events[turn])
        rows.append(("\n".join(notes), f"已登记第{turn}批记录。下次讨论将核对现场物料、签到安排和剩余席位。"))
    return rows, q, str(answer)


def views(rows, q, doc):
    if doc:
        full = "\n".join(u for u, _ in rows)
        return (full, observations("conservative", full, q)[0], select(full, q), select(full, q, True))
    from core import context_compress as cc
    from core import session

    owner = "synthetic"
    sid = session.create_conversation(owner)["id"]
    for u, a in rows:
        session.add_message(owner, sid, "user", u)
        session.add_message(owner, sid, "assistant", a)
        r = cc.maybe_compress(owner, sid)
        if not r["ok"] and r["reason"] != "below_threshold":
            raise RuntimeError("compression failed")
    default = "\n".join(m["content"] for m in cc.assemble_history(owner, sid, session.get_messages(owner, sid)))
    compressed = cc.load_summary(owner, sid)[1] > 0
    if compressed != (len(rows) > 35) or compressed != default.startswith(cc.PRELUDE_HEAD):
        raise ValueError("unexpected compression state")
    history = tuple(
        Message(str(i), m["role"], m["content"])
        for i, m in enumerate(session.get_messages(owner, sid, limit_turns=None, include_system=False))
    )
    archive = "\n".join(m.text for m in history)
    evidence = compact(Archive(), Scope(owner, sid), history, q, keep=12).evidence
    previous = augment(default, evidence, compressed=compressed)
    return default, previous, select(default, q), select(archive, q, True)


def build(out, extended=False):
    configure(Path(__file__).resolve().parents[2])
    jobs, mapping, gold = [], {}, {}
    for k in range(6):
        for i in range(10):
            rows, q, answer = fixtures(k, i, extended)
            for arm, context in zip("ABCD", views(rows, q, k >= 4), strict=True):
                uid = secrets.token_hex(10)
                jobs.append(
                    dict(
                        uid=uid,
                        messages=[
                            dict(role="system", content=SYSTEM),
                            dict(role="user", content=context + "\n问题：" + q),
                        ],
                    )
                )
                mapping[uid] = [k, i, arm]
                gold[uid] = answer
    secrets.SystemRandom().shuffle(jobs)
    for name, obj in [("jobs", jobs), ("mapping", mapping), ("gold", gold)]:
        (out / (name + ".json")).write_text(json.dumps(obj, ensure_ascii=False), encoding="utf8")
    lengths = [len(json.dumps(j["messages"], ensure_ascii=False).encode()) for j in jobs]
    print(len(jobs), max(lengths), sum(lengths))


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve(), "--extended" in sys.argv)


def candidates(rows, query, *, document):
    """Generate matched inputs from fresh fixtures, without access to the expected answer."""
    from .evidence_budget import choose

    baseline, previous, _, expanded = views(rows, query, document)
    archive = "\n".join(u for u, _ in rows) if document else "\n".join(line for pair in rows for line in pair)
    decision = choose(baseline, archive, query, document=document)
    return {"A": baseline, "B": previous, "D": expanded, "E": decision.text}, decision.route
