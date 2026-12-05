"""S1 激励计划发奖脚本（CSV 驱动，默认 dry-run）

用法：
    # 只看会发生什么，不写库（默认）
    python tools/event_award.py --csv awards.csv

    # 真的写库
    python tools/event_award.py --csv awards.csv --apply

    # 只发给某人（主人自己测试用）
    python tools/event_award.py --test-owner 苞米呀 --apply

CSV 格式（表头必须完全一致）：
    username,badge,vip_days,reset_cards
    小明,gold,30,1
    小红,silver,25,1
    小刚,green,20,1

    badge 取值：gold | silver | green | zhi | admin | orange（留空表示不发牌）
    vip_days：发几张天数的 VIP 卡，空或 0 表示不发
    reset_cards：发几张重置卡，空或 0 表示不发

★ 为什么默认 dry-run
    发奖是不可逆的对外动作（钱、权益）。项目约定「对外发消息等不可逆动作
    仍需先问」。所以脚本的默认行为是**只报告、不落库**，
    要真正执行必须显式加 --apply。

★ 为什么用 CSV 而不是自动算
    材料规定名次由评审打分决定（event_score 三项均分），不是按提问数排。
    分数在 Excel 里算、有人复核，脚本只负责把定好的结果照单发下去，
    不在这里做任何排名判断。
"""
from __future__ import annotations

import argparse
import csv
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
# 直接跑 `python tools/event_award.py` 时，脚本目录会被塞进 sys.path[0]，
# 但仓库根不在，`import config` / `from core import ...` 都会失败。
# 上面这一行把根插进去，同时把脚本自己的目录挪到最后，避免遮蔽同名模块。

from core import event_assets  # noqa: E402

VALID_BADGES = {"gold", "silver", "green", "zhi", "admin", "orange", ""}


def _resolve_uid(username: str) -> str | None:
    """用户名 → uid。找不到返回 None（不猜、不模糊匹配）。"""
    rows = event_assets._q("SELECT id FROM users WHERE username=?", (username,))
    return rows[0]["id"] if rows else None


def _uid_exists(uid: str) -> bool:
    """直接按 uid 校验存在性（2026-12-05 加）。

    主人线上测试要靠 uid 直接给某个人发卡 —— 用户不一定报用户名，
    也可能有重名。这里只做**精确 id 匹配**，不猜、不模糊。
    """
    rows = event_assets._q("SELECT id FROM users WHERE id=?", (uid,))
    return bool(rows)


def _read_csv(path: str) -> list[dict]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    need = {"username", "badge", "vip_days", "reset_cards"}
    if rows and not need.issubset({k.strip() for k in rows[0].keys()}):
        raise SystemExit(f"CSV 表头不对，需要：{', '.join(sorted(need))}")
    return rows


def award_one(username: str, badge: str, vip_days: int, reset_cards: int,
              source: str, apply: bool, uid: str | None = None,
              nickname: str = "") -> dict:
    """给一个人发奖。apply=False 时只检查、不落库。

    ★ 双保险（2026-12-05 主人要求）：
      · 只给 username → 按登录名找，找不到就报错
      · 只给 uid      → 按 id 找
      · **两个都给**  → 必须对得上，对不上直接报错拒发
        （防止手滑把卡发给别人；username 本身有唯一索引，
         但 uid 和 username 来自不同地方，仍可能对错位）
      · 再给 nickname → 顺带核对昵称，不符就警告（不拦，昵称可改）

    username 在库里有唯一索引（idx_users_name），所以不存在重名歧义。
    """
    out = {"username": username or uid or "", "ok": False,
           "actions": [], "error": None, "warnings": []}

    if badge.strip() and badge.strip() not in VALID_BADGES:
        out["error"] = f"未知的 badge：{badge!r}"
        return out

    rows = []
    if uid:
        rows = event_assets._q(
            "SELECT id, username, nickname FROM users WHERE id=?", (uid,))
        if not rows:
            out["error"] = "该 uid 不存在"
            return out
        # 两个都给了 → 必须一致
        if username:
            if (rows[0]["username"] or "") != username:
                out["error"] = (
                    f"uid 和用户名对不上：uid 属于 "
                    f"「{rows[0]['username']}」，不是「{username}」")
                return out
    else:
        rows = event_assets._q(
            "SELECT id, username, nickname FROM users WHERE username=?",
            (username,))
        if not rows:
            out["error"] = "用户不存在"
            return out
        uid = rows[0]["id"]

    row = rows[0]
    out["uid"] = uid
    out["username"] = row["username"] or ""

    # 昵称核对：只提示，不拦（用户可以自己改昵称）
    if nickname:
        real_nick = (row["nickname"] or "").strip()
        if real_nick != nickname:
            out["warnings"].append(
                f"昵称不一致：库内是「{real_nick}」，你给的是「{nickname}」"
                "（昵称可改，所以不拦，请自行确认）")

    if vip_days > 0:
        out["actions"].append(f"发 VIP {vip_days} 天（未启用，用户自己激活）")
        if apply:
            event_assets.grant_vip(uid, days=vip_days, source=source)

    if reset_cards > 0:
        out["actions"].append(f"发重置卡 {reset_cards} 张")
        if apply:
            event_assets.grant_reset_card(uid, source=source, count=reset_cards)

    if badge.strip():
        out["actions"].append(f"发身份牌 {badge.strip()}（永久）")
        if apply:
            event_assets.grant_badge(uid, code=badge.strip(), event_code="S1")

    out["ok"] = True
    return out


def lookup(kw: str, limit: int = 20) -> list[dict]:
    """按用户名/昵称模糊找人，返回 id + username + nickname。

    主人不知道对方 uid，只记得名字 —— 先查再发。
    username 有唯一索引所以精确查只会有一条；这里用 LIKE 是为了
    「名字记不全」也能搜到，搜到多条会全部列出来让人自己挑。
    """
    kw = kw.strip()
    if not kw:
        return []
    rows = event_assets._q(
        "SELECT id, username, nickname FROM users"
        " WHERE username LIKE ? OR nickname LIKE ?"
        " ORDER BY username LIMIT ?",
        (f"%{kw}%", f"%{kw}%", max(1, limit)))
    return [dict(r) for r in rows]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="S1 激励计划发奖（默认 dry-run）")
    ap.add_argument("--csv", help="发奖表路径")
    ap.add_argument("--apply", action="store_true", help="真的写库（不加则只报告）")
    ap.add_argument("--find", help="按名字/昵称查人，只显示 uid 不发卡")
    ap.add_argument("--list", action="store_true", help="列出用户（名字 + uid），配合 --limit")
    ap.add_argument("--limit", type=int, default=30, help="--find/--list 最多显示几条")
    ap.add_argument("--test-owner", help="只给这个用户名发测试权益")
    ap.add_argument("--uid", help="直接给这个 uid 发测试权益（线上测试用）")
    ap.add_argument("--user", help="给这个用户名发测试权益")
    ap.add_argument("--nickname", help="昵称，给了就顺带核对（不一致只警告不拦）")
    ap.add_argument("--vip-days", type=int, default=30, help="VIP 天数")
    ap.add_argument("--reset-cards", type=int, default=1, help="重置卡张数")
    ap.add_argument("--badge", default="gold", help="身份牌（留空不发）")
    ap.add_argument("--source", default="event_s1", help="发放来源标记")
    args = ap.parse_args(argv)

    event_assets.ensure_tables()

    # ---- 只查不发：先看清是谁 ----
    if args.find or args.list:
        if args.find:
            rows = lookup(args.find, args.limit)
            title = f"搜索「{args.find}」"
        else:
            rows = event_assets._q(
                "SELECT id, username, nickname FROM users"
                " ORDER BY username LIMIT ?", (max(1, args.limit),))
            rows = [dict(r) for r in rows]
            title = "全部用户"
        print(f"=== {title} · 共 {len(rows)} 人 ===")
        for r in rows:
            nick = (r["nickname"] or "").strip()
            extra = f"（昵称 {nick}）" if nick and nick != r["username"] else ""
            print(f"  {r['username'] or '(无用户名)'}{extra}")
            print(f"    uid: {r['id']}")
        if not rows:
            print("  （没找到）")
        return 0 if rows else 1

    jobs: list[dict] = []

    if args.uid or args.user:
        # 线上测试：按 uid / 用户名发，两个都给就做一致性校验
        jobs.append({"uid": (args.uid or "").strip(),
                     "username": (args.user or "").strip(),
                     "nickname": (args.nickname or "").strip(),
                     "badge": args.badge.strip(),
                     "vip_days": max(0, args.vip_days),
                     "reset_cards": max(0, args.reset_cards)})
    elif args.test_owner:
        # 主人测试用：金穗 + VIP 30 天 + 重置卡 1 张
        jobs.append({"username": args.test_owner, "badge": "gold",
                     "vip_days": 30, "reset_cards": 1})
    elif args.csv:
        for r in _read_csv(args.csv):
            jobs.append({
                "username": (r.get("username") or "").strip(),
                "badge": (r.get("badge") or "").strip(),
                "vip_days": int((r.get("vip_days") or "0").strip() or 0),
                "reset_cards": int((r.get("reset_cards") or "0").strip() or 0),
            })
    else:
        ap.print_help()
        return 2

    mode = "APPLY（真的写库）" if args.apply else "DRY-RUN（不写库）"
    print(f"=== S1 发奖 · {mode} ===")
    print(f"数据库：{event_assets._db_path()}")
    print()

    ok = 0
    for j in jobs:
        r = award_one(j["username"], j["badge"], j["vip_days"], j["reset_cards"],
                      args.source, args.apply,
                      uid=j.get("uid") or None,
                      nickname=j.get("nickname") or "")
        if r["ok"]:
            ok += 1
            label = r["username"] or r.get("uid")
            print(f"  ✓ {label}  (uid {r['uid']})")
            for a in r["actions"]:
                print(f"      · {a}")
            for w in r.get("warnings") or []:
                print(f"      ⚠ {w}")
        else:
            print(f"  ✗ {r['username']} — {r['error']}")

    print()
    print(f"成功 {ok} / {len(jobs)}")
    if not args.apply:
        print("以上为预演，未写库。确认无误后加 --apply 执行。")
    return 0 if ok == len(jobs) else 1


if __name__ == "__main__":
    raise SystemExit(main())