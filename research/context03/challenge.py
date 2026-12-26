"""Post-hoc Chinese stress probes of the task router. Keep separate from the first ten documents."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

from .context import Archive, Message, Scope
from .pressure import ModelProfile, route

# query, early entry, later entry, required fragments (empty tuple means the entire document).
CASES = [
    ("概率论答疑在哪间教室", "概率论答疑安排在东楼四零二。", "线性代数移至西楼。", ("东楼四零二",)),
    ("重修申请最晚几号", "本学期不设线下窗口。", "重修申请须在九月十日前提交。", ("九月十日",)),
    ("把所有活动逐条列出", "演讲比赛在周一。", "辩论赛在周五。", ()),
    ("补考登记时间", "补考登记时间为周三。", "补考登记时间为周四。", ("周三", "周四")),
    ("图书馆续借最多延长几天", "图书馆续借最多延长几天？旧问答作废。", "新规规定借期可再延十四日。", ("十四日",)),
    (
        "奖学金申诉的地点和截止时间",
        "奖学金申诉的地点是二楼服务台。",
        "异议受理至本周五中午。",
        ("二楼服务台", "本周五中午"),
    ),
    ("校园卡冻结如何办理", "校园卡冻结如何办理，参见后文。", "遗失后拨打校内分机六六三。", ("六六三",)),
    ("实验室预约开放日", "上次实验室预约开放日为周一。", "更正，本周改为周四。", ("周四",)),
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("model", "tokenizer", "out"):
        parser.add_argument("--" + arg, type=Path, required=True)
    args = parser.parse_args()

    def count(text):
        proc = subprocess.run(
            [str(args.tokenizer), "-m", str(args.model), "--ids", "--stdin", "--no-escape"],
            input=text.encode(),
            capture_output=True,
            check=True,
            timeout=60,
        )
        return len(json.loads(proc.stdout))

    rows = []
    profile = ModelProfile(4096, 256, count)
    for i, (query, early, late, required) in enumerate(CASES, 1):
        filler = "\n".join(f"资料第{j}条，值班人员核对座位并在离开前关闭门窗。" for j in range(50))
        source = f"{early}\n{filler}\n{late}"
        assert 1200 < len(source) < 12000
        msg = Message("m1", "tool", source, "call-1")
        prompt = f"[user] {query}\n[assistant] kb_read_file\n[tool] "
        result = route(Archive(), Scope("lab", str(i)), msg, query, profile, count(prompt))
        row = {"query": query, "early": early, "late": late, "need": required}
        for group, text in (("R", source), ("F", result.text)):
            n = count(prompt + text)
            if n > profile.window - profile.reserved:
                raise ValueError(f"case {i} too large: {n}")
            row[group] = {
                "input": n,
                "full": text == source,
                "visible": all(s in text for s in required) if required else text == source,
            }
        rows.append(row)
    record = {"model_sha256": hashlib.sha256(args.model.read_bytes()).hexdigest(), "cases": rows}
    args.out.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for g in ("R", "F"):
        print(g, sum(r[g]["input"] for r in rows), sum(r[g]["visible"] for r in rows))


if __name__ == "__main__":
    main()
