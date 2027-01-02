"""Create searchable, public read-only practicum collections from approved local lessons.

Run after copying data/practice into this checkout. Idempotent for indexed courses.
"""

import json
from pathlib import Path

from kb import pipelines


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "data" / "practice" / "catalog.json"
OWNER = "practicum_content"


def save(data):
    temp = CATALOG.with_suffix(".json.tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    temp.replace(CATALOG)


def main():
    data = json.loads(CATALOG.read_text(encoding="utf8"))
    for course in data["courses"]:
        if course.get("indexed") and course.get("kb_id"):
            print(course["id"], "already indexed", flush=True)
            continue
        kb_id = course.get("kb_id")
        if not kb_id:
            kb_id, _ = pipelines.create_kb(OWNER, course["title"] + " · 实训案例")
            course["kb_id"] = kb_id
            save(data)
        text = [course["title"], course["intro"], course.get("requirements", "")]
        for case in data["cases"]:
            if case["course"] != course["id"]:
                continue
            text += ["作品：" + case["title"], "作者：" + case["author"], case["intro"]]
            for source in case["sources"]:
                filename = CATALOG.parent / case["id"] / ("code" + source["id"] + ".txt")
                text += ["来源：" + case["title"] + "/" + source["name"], filename.read_text(encoding="utf8")]
        index_file = CATALOG.parent / (course["id"] + "-index.txt")
        index_file.write_text("\n".join(text), encoding="utf8")
        pipe = pipelines.get_or_create(OWNER, kb_id)
        chunks = pipe.build_index(
            900, 100, [str(index_file)],
            source_names=[course["title"] + "-教学语料.txt"],
            mode="rebuild", defer_topics=True,
        )
        if not chunks:
            raise RuntimeError("No indexed chunks for " + course["id"])
        pipelines.set_public(OWNER, kb_id, True, desc=course["intro"], access="preview")
        course["indexed"] = True
        save(data)
        print(course["id"], chunks, flush=True)


if __name__ == "__main__":
    main()
