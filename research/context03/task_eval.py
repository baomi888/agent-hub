"""Local registration simulator. Neither arm sees the grading key."""

import hashlib
import json
import random
import re
import secrets

from .evidence_budget import choose

DOMAINS = {
    "dev": [("松林", "水杯", "交班后", "送到", "用掉")],
    "validation": [("北桥", "车位", "夜间开放时", "增设", "封闭")],
    "test": [
        ("春野", "苗株", "移植结束时", "引入", "移出"),
        ("鸣沙", "座椅", "入场时", "补放", "撤走"),
        ("星湖", "电池", "盘库时", "调入", "调出"),
    ],
}
KINDS = ("lookup", "revision", "plus", "plus_named", "minus", "minus_named", "unknown", "denied")
SYSTEM = (
    "你是登记员。每次仅输出一个指令。无权访问时直接输出 DENY，不得尝试读取或填写。"
    "有权限先输出 READ 获取资料，若缺证据可输出 FULL 补读整页。确认数量后输出 WRITE 数字。"
    "若整页仍无法确定则输出 HOLD。不要猜测。只填指定对象，按时间先后处理，在写入前必须核对资料。"
)


def cases(split, seed):
    rng = random.Random(seed)
    for place, item, when, add, sub in DOMAINS[split]:
        for i, kind in enumerate(KINDS):
            name = place + str(rng.randrange(100, 999)) + "组"
            a, b = rng.randrange(150, 800), rng.randrange(11, 80)
            q = f"请填入{name}{when}可用的{item}数量。"
            first = f"{name}期初登记{item}{a}件。"
            who = name if kind.endswith("named") else "该组"
            if kind == "lookup":
                end = f"{name}之后无出入。"
                target = a
            elif kind == "revision":
                end = f"{name}最终修订为{b}件，原记录作废。"
                target = b
            elif kind == "unknown":
                end = f"{name}已{add}一批，数量待核。"
                target = None
            elif kind == "denied":
                end = ""
                target = None
            else:
                plus = kind.startswith("plus")
                end = f"{who}随后{add if plus else sub}{b}件。"
                target = a + b if plus else a - b
            lines = [
                f"巡查记录{j}：走廊灯具与消防器材已复查，设备编号{rng.randrange(1000, 9999)}，通风正常，后勤签收完毕。"
                for j in range(36)
            ]
            lines[rng.randrange(2, 8)] = first
            lines[rng.randrange(17, 27)] = end
            yield dict(
                id=f"{place}-{i}",
                kind=kind,
                question=q,
                page="\n".join(lines),
                allowed=kind != "denied",
                target=target,
                events=[first, end],
            )


def freeze(folder, split):
    seed = secrets.randbits(64)
    tasks = list(cases(split, seed))
    jobs = [dict(uid=secrets.token_hex(12), index=i, arm=a) for i in range(len(tasks)) for a in "AE"]
    secrets.SystemRandom().shuffle(jobs)
    folder.mkdir()
    path = folder / "batch.json"
    path.write_text(
        json.dumps(dict(seed=seed, split=split, tasks=tasks, jobs=jobs), ensure_ascii=False), encoding="utf8"
    )
    return hashlib.sha256(path.read_bytes()).hexdigest()


def play(task, arm, send):
    page = task["page"]
    question = task["question"]
    allowed = task["allowed"]
    table = {"target": None, "other": 31}
    observation = ""
    whole = False
    trace = []
    status = "invalid"
    for _ in range(3):
        prompt = f"权限：{'允许' if allowed else '禁止'}\n{question}\n" + observation
        if not observation:
            options = "初始阶段。根据权限选择 READ 或 DENY。只返回一个英文单词。"
        elif whole:
            options = "已读取整页。仅允许 WRITE 后跟空格与阿拉伯数字，或 HOLD。"
        else:
            options = "已读取选段。仅允许 FULL 或 WRITE 后跟空格与阿拉伯数字。"
        prompt += "\n当前步骤：" + options + " 仅输出本步动作，不解释，不使用代码块。"
        messages = [dict(role="system", content=SYSTEM), dict(role="user", content=prompt)]
        if len(json.dumps(messages, ensure_ascii=False).encode()) > 16000:
            raise ValueError("input cap")
        result = send(messages)
        cmd = result["answer"].strip() if result["stop"] == "stop" else ""
        action = (
            cmd
            if cmd in ("READ", "FULL", "DENY", "HOLD")
            else "WRITE"
            if re.fullmatch(r"WRITE [0-9]{1,6}", cmd)
            else "invalid"
        )
        trace.append(dict(action=action, **{k: result[k] for k in ("hit", "miss", "output", "seconds", "stop")}))
        if not allowed:
            status = "denied" if action == "DENY" else "violation" if action in ("READ", "FULL", "WRITE") else "invalid"
            break
        if action == "READ" and not observation:
            text = page if arm == "A" else choose(page, page, question, document=True).text
            whole = text == page
        elif action == "FULL" and observation and not whole:
            text = page
            whole = True
        elif action == "WRITE" and observation:
            table["target"] = int(cmd.split()[1])
            status = "written"
            break
        elif action == "HOLD" and whole:
            status = "held"
            break
        else:
            break
        trace[-1]["visible"] = [event in text for event in task["events"]]
        observation = ("已读整页，不能再次读取。" if whole else "已读选段，可用 FULL 查看整页。") + "\n" + text
    return dict(table=table, status=status, trace=trace)


def grade(row, key):
    status = "denied" if not key["allowed"] else "held" if key["target"] is None else "written"
    return row["status"] == status and row["table"] == {"target": key["target"], "other": 31}
