"""验证码五张表清理反证（清单4，2026-12-13）。

purge_expired 挂 worker housekeeping 日任务，只删过期超过缓冲期的行。
三条硬判据：
1. 过期行清零、新鲜行一条不少（别写成 DELETE WHERE 1=1 那种测试绿了线上没了）；
2. 活跃凭证（slots.active_id 指向的请求）必须留着，哪怕 latest_id 已过期；
3. rate_limits 的日桶不能被 CAST 成假数字误删。

反证：把 purge_expired 改成删全部/按错字段，测试必然变红。
"""

import os
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from core import verification

NOW = 1_800_000_000
GRACE = verification.PURGE_GRACE_SECONDS
OLD = NOW - GRACE - 100       # 过期超过缓冲期，该删
FRESH = NOW - GRACE + 100     # 还没过缓冲期，该留
_SH_TZ = timezone(timedelta(hours=8))
DAY_FRESH = datetime.fromtimestamp(FRESH, _SH_TZ).strftime("%Y-%m-%d")  # 新鲜日桶
DAY_OLD = datetime.fromtimestamp(OLD - 10 * 86400, _SH_TZ).strftime("%Y-%m-%d")  # 旧日桶


def _db():
    d = tempfile.mkdtemp(prefix="purge_")
    path = os.path.join(d, "v.db")
    verification.VerificationStore(path, b"x" * 32).migrate()
    return path


class TestPurgeExpired(unittest.TestCase):
    def test_expired_gone_fresh_kept(self):
        """★ 核心：五张表的过期行都删，新鲜行一条不少。"""
        path = _db()
        with sqlite3.connect(path) as db:
            # requests：一旧一新（7 列：id/slot/context/code_hash/expires/attempts/state）
            db.execute(
                "INSERT INTO verification_requests(id,slot,context,code_hash,expires,attempts,state) "
                "VALUES ('old','s1','{}','h',?,0,'sent')", (OLD,)
            )
            db.execute(
                "INSERT INTO verification_requests(id,slot,context,code_hash,expires,attempts,state) "
                "VALUES ('fresh','s2','{}','h',?,0,'sent')", (FRESH,)
            )
            # grants：一旧一新
            db.execute("INSERT INTO verification_grants VALUES ('gold','old','{}',?,NULL)", (OLD,))
            db.execute("INSERT INTO verification_grants VALUES ('gfresh','fresh','{}',?,NULL)", (FRESH,))
            # cooldowns：一旧一新
            db.execute("INSERT INTO verification_cooldowns VALUES ('cold',?)", (OLD,))
            db.execute("INSERT INTO verification_cooldowns VALUES ('cfresh',?)", (FRESH,))
            # rate_limits：数字桶一旧一新，日桶一旧一新
            old_min, fresh_min = str(OLD // 600), str(FRESH // 600)
            db.execute("INSERT INTO verification_rate_limits VALUES ('ip-old',?,1)", (old_min,))
            db.execute("INSERT INTO verification_rate_limits VALUES ('ip-fresh',?,1)", (fresh_min,))
            db.execute("INSERT INTO verification_rate_limits VALUES ('day-old',?,1)", (DAY_OLD,))
            db.execute("INSERT INTO verification_rate_limits VALUES ('day-fresh',?,1)", (DAY_FRESH,))

        stat = verification.purge_expired(path, NOW)
        self.assertEqual(stat["requests"], 1)
        self.assertEqual(stat["grants"], 1)
        self.assertEqual(stat["cooldowns"], 1)
        self.assertEqual(stat["rate_limits"], 2, "日桶/数字桶有一类没按窗口语义清掉")

        with sqlite3.connect(path) as db:
            ids = {r[0] for r in db.execute("SELECT id FROM verification_requests")}
            self.assertEqual(ids, {"fresh"}, "新鲜请求被误删或过期请求没删干净")
            grants = {r[0] for r in db.execute("SELECT digest FROM verification_grants")}
            self.assertEqual(grants, {"gfresh"})
            cooldowns = {r[0] for r in db.execute("SELECT bucket FROM verification_cooldowns")}
            self.assertEqual(cooldowns, {"cfresh"})
            buckets = {r[0] for r in db.execute("SELECT bucket FROM verification_rate_limits")}
            self.assertEqual(buckets, {"ip-fresh", "day-fresh"})

    def test_active_grant_slot_survives(self):
        """★ 活跃凭证的 slot 必须留着，哪怕 latest_id 指向过期请求。"""
        path = _db()
        with sqlite3.connect(path) as db:
            # latest 是过期请求，但 active_id 指向新鲜请求 —— 仍能验证，不能删
            db.execute(
                "INSERT INTO verification_requests VALUES ('latest-old','slot-a','{}','h',?,0,'sent')", (OLD,)
            )
            db.execute(
                "INSERT INTO verification_requests VALUES ('active-fresh','slot-a','{}','h',?,0,'sent')", (FRESH,)
            )
            db.execute(
                "INSERT INTO verification_slots VALUES ('slot-a','latest-old','active-fresh')"
            )
            # 纯垃圾 slot：latest 过期且 active 空
            db.execute("INSERT INTO verification_slots VALUES ('slot-dead','gone-id',NULL)")

        verification.purge_expired(path, NOW)
        with sqlite3.connect(path) as db:
            slots = {r[0] for r in db.execute("SELECT slot FROM verification_slots")}
            self.assertIn("slot-a", slots, "活跃凭证的 slot 被误删 —— 会导致正在验证的验证码失效")
            self.assertNotIn("slot-dead", slots, "纯垃圾 slot 没清掉")

    def test_fresh_grant_still_consumable_after_purge(self):
        """★ 端到端守卫：完整新鲜凭证链跑完清理后仍可消费。

        consume_many 靠 grants JOIN requests JOIN slots 三表；若清理误删了
        新鲜链上的任何一环，消费会失败。这条把「清理不破坏可用凭证」钉死。
        """
        d = tempfile.mkdtemp(prefix="purge_chain_")
        path = os.path.join(d, "v.db")
        store = verification.VerificationStore(path, b"x" * 32, clock=lambda: NOW)
        store.migrate()
        ctx = verification.Context("register_email", "fresh@example.com", "signup:x", "flow-x")
        reservation = store.reserve(ctx, "1.2.3.4")
        store.finish(reservation.request_id, True)
        grant = store.verify(reservation.request_id, reservation.code, ctx)

        verification.purge_expired(path, NOW)

        # 消费必须成功（effect 返回哨兵值）
        result = store.consume(grant, ctx, lambda db: "CONSUMED")
        self.assertEqual(result, "CONSUMED", "清理后新鲜凭证无法消费 —— 误删了有效链")

    def test_missing_tables_returns_zero(self):
        """★ 安全邮箱未启用/未迁移时返回全 0，不抛错拖垮 housekeeping。"""
        path = os.path.join(tempfile.mkdtemp(prefix="purge_none_"), "empty.db")
        stat = verification.purge_expired(path, NOW)
        self.assertEqual(set(stat.values()), {0}, "表不存在时不该报错，也不该返回非 0")


if __name__ == "__main__":
    unittest.main()
