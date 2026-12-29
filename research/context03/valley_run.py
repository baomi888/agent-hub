"""Synthetic paired holdout for the single-page and history experiments in design 09."""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .paired_study import Case, collect, fingerprint, freeze, lock_scores, summarize, unlock

CST = timezone(timedelta(hours=8))
LABELS = ("溪谷帆队", "青瓦灯会", "杏枝社", "岩雀展", "白芦课", "云湾营", "麦穗班", "新桥团", "野棠工坊", "青禾乐团")
FIELDS = ("封签号码", "物资间门号", "对讲频道", "临时站点号", "样品箱标号")


def holdout(n=10):
    for kind in range(6):
        for i in range(n):
            subject = LABELS[i]
            field = FIELDS[i % len(FIELDS)]
            a, b = 121 + kind * 59 + i * 13, 618 + kind * 21 + i * 9
            events = {}
            answer = a
            if kind == 0:
                events[2 + i % 4] = f"{subject}交接单上的{field}填的是{a}。"
                question = f"翻一下之前的记录，{subject}交接时写了哪个{field}？"
                if i % 3 == 1:
                    events[8] = f"后续提到“本组”时指的是{subject}，这个简称仅供本次记录。"
                    question = f"本组之前定的{field}是几号？"
                elif i % 3 == 2:
                    events[2 + i % 4] += f"{subject}内部称这项为登记编号。"
                    question = f"{subject}登记证明里用的是哪个编号？"
            elif kind == 1:
                events = {
                    2: f"{subject}的{field}有{a}和{b}两个备选，默认用{a}。",
                    17 + i % 6: f"{subject}的{field}{a}暂停使用，改走另一备选。",
                }
                question = f"当前{subject}应使用哪个{field}？"
                answer = b
                if i % 2:
                    events[42 + i % 7] = f"复核完成，现解除{subject}对{field}{a}的限制，恢复原安排。"
                    answer = a
            elif kind == 2:
                events = {
                    3: f"{subject}的{field}先写{a}。",
                    23 + i: f"{subject}的{field}更正为{b}，旧版作废。",
                    58: f"仅供回顾：{subject}首版的{field}曾写{a}。",
                }
                question = f"{subject}现行{field}填哪个数字？"
                answer = b
            elif kind == 3:
                events = {
                    6 + i: f"{subject}正式组{field}是{a}。",
                    33: f"{subject}的参观组{field}是{b}，和正式组分开登记。",
                    59: f"参观组通知抄送{subject}，所用{field}仍是{b}。",
                }
                question = f"请给出{subject}正式组的{field}。"
            elif kind == 4:
                if i in (1, 8):
                    subject = "青和馆"
                events[2 + i] = f"{subject}本周的{field}是{a}。"
                question = f"找一下{subject}的{field}。"
                if i in (3, 7):
                    events[2 + i] = f"{subject}的{field}仍为空白，等审批。"
                    answer = "未知"
                elif i in (2, 6, 9):
                    events[27] = f"附录修订：{subject}本周的{field}以{b}为准。"
                    answer = b
            else:
                events = {
                    3 + i % 5: f"{subject}交班前登记{a}张待用参观券。",
                    24 - i % 5: f"末班未再派发新券，只将遗失票注销{b % 17 + 1}张。",
                }
                question = f"用交班到末班的记录填{subject}券务结算单上的有效票数。"
                answer = a - (b % 17 + 1)
                if i % 2:
                    events[24 - i % 5] = f"开门前，末班工作人员为{subject}补入{b}张待用票。"
                    question = f"{subject}开门前手里共有几张可发的票？"
                    answer = a + b
            rows = []
            for turn in range(1, 67 if kind < 4 else 31):
                filler = (
                    f"第{turn}条记录来自现场工作台，值班员巡检消防通道，标记走廊照度与储物区域的湿度。"
                    f"本次检查编号{turn * 19 + i}，抽查{turn % 7 + 2}处告示夹和无障碍标识。"
                    "交接备注包含窗沿防水、失物认领登记、雨天入口地垫、备用电源与维护排期。"
                    "工作人员把现场变动写在纸面，排班人员只核对大厅巡检的回执及巡查清单。"
                    "补充提醒涉及照明、值班日志、应急指示牌、阅览引导与后门钥匙的交接。"
                )
                if turn in events:
                    filler = events[turn] + "\n" + filler
                rows.append((filler, "已收到本次记录，按事务登记归档。"))
            yield Case(kind, i, tuple(rows), question, str(answer))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=("freeze", "verify", "collect", "score", "report"))
    parser.add_argument("folder", type=Path)
    parser.add_argument("--digest")
    parser.add_argument("--per-kind", type=int, choices=range(1, 11), default=10)
    parser.add_argument("--limit", type=int, default=8_000_000, help="maximum reservation in micro-CNY")
    parser.add_argument("--start", type=datetime.fromisoformat)
    parser.add_argument("--end", type=datetime.fromisoformat)
    opts = parser.parse_args()
    folder = opts.folder.resolve()
    if opts.step == "freeze":
        from tools.run_isolated_tests import configure

        configure(Path(__file__).resolve().parents[2])
        freeze(folder, holdout(opts.per_kind), input_price=1, output_price=4, limit=opts.limit)
        print(fingerprint(folder))
        print((folder / "budget.json").read_text(encoding="utf8"))
        return
    if not opts.digest or fingerprint(folder) != opts.digest:
        parser.error("provide the original freeze digest")
    if opts.step == "verify":
        print("freeze digest matches")
    elif opts.step == "collect":
        import os

        from .flash_api import request

        if not opts.start or not opts.end or opts.start.utcoffset() is None or opts.end.utcoffset() is None:
            parser.error("provide the verified off-peak interval with explicit offsets")

        def in_window():
            now = datetime.now(CST)
            return opts.start <= now and now + timedelta(seconds=65) < opts.end

        if not in_window():
            parser.error("outside the verified off-peak interval")
        if (folder / "answers.jsonl").exists() or (folder / "submitted.jsonl").exists():
            parser.error("batch previously attempted")
        key = Path(os.environ["CONTEXT03_DEEPSEEK_KEY_FILE"]).read_text(encoding="utf-8-sig").strip()
        if not re.fullmatch(r"sk-[a-zA-Z0-9_-]+", key):
            parser.error("invalid provider key file")
        collect(
            folder,
            opts.digest,
            send=lambda messages: request(key, messages, False, byte_limit=66000),
            in_window=in_window,
            input_price=1,
            output_price=4,
            limit=opts.limit,
        )
    elif opts.step == "score":
        lock_scores(folder)
    else:
        rows = unlock(folder, opts.digest)
        result = summarize(rows, hit_price=0.02, input_price=1, output_price=4)
        output = dict(summary=result, rows=rows, routes=json.loads((folder / "routes.json").read_text(encoding="utf8")))
        print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
