"""Grade without consulting the mapping. Reject incomplete runs."""

import json
import sys
from pathlib import Path


def grade(answers, gold):
    if len(answers) != 240 or {a["uid"] for a in answers} != set(gold) or len(gold) != 240:
        raise ValueError("Incomplete or duplicate batch")
    return {a["uid"]: a["stop"] == "stop" and a["answer"].strip() == gold[a["uid"]] for a in answers}


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    answers = [json.loads(line) for line in (folder / "answers.jsonl").read_text(encoding="utf8").splitlines()]
    scores = grade(answers, json.loads((folder / "gold.json").read_text(encoding="utf8")))
    with (folder / "scores.json").open("x", encoding="utf8") as f:
        json.dump(scores, f)
