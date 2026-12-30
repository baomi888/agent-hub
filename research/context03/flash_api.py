"""Opt-in DeepSeek Flash experiment. No retries, redirects, credentials or reasoning in logs."""

import http.client
import json
import sys
import time
from pathlib import Path


def request(key, messages, think, *, byte_limit=30000, max_tokens=512, effort=None):
    if (
        type(max_tokens) is not int
        or not 1 <= max_tokens <= 3072
        or (effort is not None and (not think or effort != "high"))
    ):
        raise ValueError("invalid generation options")
    payload = json.dumps(
        dict(
            model="deepseek-flash",
            messages=messages,
            max_tokens=max_tokens,
            **({"reasoning_effort": effort} if effort else {}),
            thinking={"type": "enabled" if think else "disabled"},
        ),
        ensure_ascii=False,
    ).encode()
    if len(payload) > min(byte_limit, 66000):
        raise ValueError("input cap")
    conn = http.client.HTTPSConnection("api.deepseek.com", timeout=60)
    start = time.monotonic()
    try:
        conn.request(
            "POST",
            "/chat/completions",
            body=payload,
            headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
        )
        response = conn.getresponse()
        if response.status != 200:
            raise RuntimeError(f"HTTP {response.status}")
        data = json.loads(response.read())
    finally:
        conn.close()
    elapsed = time.monotonic() - start
    u = data["usage"]
    h, m, out = (u[k] for k in ("prompt_cache_hit_tokens", "prompt_cache_miss_tokens", "completion_tokens"))
    if h + m != u["prompt_tokens"] or h + m > len(payload) + 1024 or out > max_tokens:
        raise ValueError("unexpected usage")
    c = data["choices"][0]
    return dict(
        model=data["model"],
        hit=h,
        miss=m,
        output=out,
        created=data["created"],
        reason=(u.get("completion_tokens_details") or {}).get("reasoning_tokens"),
        seconds=round(elapsed, 3),
        stop=c["finish_reason"],
        answer=c["message"]["content"] or "",
    )


def pilot():
    key = Path(sys.argv[1]).read_text(encoding="utf-8-sig").strip()
    for mode in [False, True]:
        result = request(key, [dict(role="user", content="青山小组的柜号是625。只输出柜号数字。")], mode)
        print({k: v for k, v in result.items() if k != "answer"}, result["answer"].strip() == "625", flush=True)
        if result["answer"].strip() != "625":
            break


def batch(folder, key):
    from concurrent.futures import ThreadPoolExecutor

    jobs = json.loads((folder / "jobs.json").read_text(encoding="utf8"))
    # Worst-case peak rate, no cache. Reserve one token per byte + template overhead.
    reserve = sum((len(json.dumps(j["messages"], ensure_ascii=False).encode()) + 2048) * 2 + 512 * 8 for j in jobs)
    if len(jobs) != 240 or reserve > 9_900_000:
        raise ValueError("budget")
    print("Reserved CNY", reserve / 1e6, flush=True)

    def worker(j):
        return dict(uid=j["uid"], **request(key, j["messages"], False))

    with (folder / "answers.jsonl").open("x", encoding="utf8") as f, ThreadPoolExecutor(5) as pool:
        for i, r in enumerate(pool.map(worker, jobs), 1):
            print(json.dumps(r, ensure_ascii=False), file=f, flush=True)
            if i % 40 == 0:
                print("Completed", i, flush=True)


if __name__ == "__main__":
    if len(sys.argv) == 3:
        batch(Path(sys.argv[2]), Path(sys.argv[1]).read_text(encoding="utf-8-sig").strip())
    elif len(sys.argv) == 2:
        pilot()
