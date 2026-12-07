"""S1 激励计划 · 权益发放与生效测试（先写测试，再写实现 TDD）

覆盖四块：
  A. VIP 卡「留着用」—— 发放不计时，用户启用才开始算，永久可启用
  B. 重置卡「留着用」—— 一张一行，永久保留，用掉才少
  C. 身份牌 —— 永久、不可重复发放、佩戴唯一
  D. 配额短路 —— VIP 期内不拦，过期回落

每条测试都带**负向断言**：不只验证"该发生的发生了"，
还要验证"不该发生的确实没发生"。

⚠️ 这些测试当前会 FAIL —— 因为 core/vip.py 等还没写。
   这是预期的：测试先行，实现去满足它们。
"""
import os
import sqlite3
import sys
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


# ============================================================
# 夹具：每个用例一个独立临时库
# ============================================================

@pytest.fixture()
def db(tmp_path, monkeypatch):
    """独立临时库 + 建表。

    跟项目惯例一致：把路径 monkeypatch 进去，用后即弃。
    还要清 VIP 缓存 —— 它是进程级全局字典，跨用例会串味。
    """
    from core import event_assets

    p = tmp_path / "assets.db"
    monkeypatch.setattr(event_assets, "_db_path", lambda: str(p))
    event_assets._cache_clear()
    event_assets.ensure_tables()
    yield str(p)
    event_assets._cache_clear()


@pytest.fixture()
def uid():
    return "u-alice"


@pytest.fixture()
def other():
    return "u-bob"


# ============================================================
# A. VIP 卡：发放不计时，启用才开始算
# ============================================================

class TestVipGrant:
    def test_grant_does_not_start_timer(self, db, uid):
        """发一张 VIP 30 天，不该立刻开始计时。

        这是主人最核心的要求：用户自己决定什么时候用。
        """
        from core import event_assets as ea

        ea.grant_vip(uid, days=30, source="event_s1")
        rows = ea.list_vip(uid)

        assert len(rows) == 1
        g = rows[0]
        assert g["status"] == "idle", "发放后必须是 idle，不能直接 active"
        assert g["days"] == 30
        # 负向：既然还没启用，就不该有起止时间
        assert g["starts_at"] is None, "未启用的卡不该有开始时间"
        assert g["ends_at"] is None, "未启用的卡不该有结束时间"

    def test_idle_grant_never_expires(self, db, uid, monkeypatch):
        """未启用的卡，放多久都不算过期。

        主人说「VIP 卡没有启用期限」—— 这条是硬约束。
        """
        from core import event_assets as ea

        ea.grant_vip(uid, days=30, source="event_s1")

        # 模拟过了 3 年
        future = int(time.time()) + 3 * 365 * 86400
        monkeypatch.setattr(ea, "_now", lambda: future)

        rows = ea.list_vip(uid)
        assert rows[0]["status"] == "idle", "过了 3 年，未启用的卡仍然是 idle"
        # 负向：不能变成 expired
        assert rows[0]["status"] != "expired"

    def test_activate_starts_30_days(self, db, uid):
        """启用后，从此刻起算 30 天。"""
        from core import event_assets as ea

        ea.grant_vip(uid, days=30, source="event_s1")
        gid = ea.list_vip(uid)[0]["id"]

        before = int(time.time())
        ea.activate_vip(uid, gid)
        after = int(time.time())

        g = [x for x in ea.list_vip(uid) if x["id"] == gid][0]
        assert g["status"] == "active"
        assert before <= g["starts_at"] <= after
        assert g["ends_at"] - g["starts_at"] == 30 * 86400

    def test_cannot_activate_twice(self, db, uid):
        """同一张卡不能启用两次。"""
        from core import event_assets as ea

        ea.grant_vip(uid, days=30, source="event_s1")
        gid = ea.list_vip(uid)[0]["id"]
        ea.activate_vip(uid, gid)

        with pytest.raises(ea.AlreadyActive):
            ea.activate_vip(uid, gid)

    def test_cannot_activate_while_another_active(self, db, uid):
        """已有一张生效中，第二张不能同时启用（不允许叠加）。"""
        from core import event_assets as ea

        ea.grant_vip(uid, days=30, source="event_s1")
        ea.grant_vip(uid, days=10, source="event_s1")
        first, second = ea.list_vip(uid)

        ea.activate_vip(uid, first["id"])
        with pytest.raises(ea.AlreadyActive):
            ea.activate_vip(uid, second["id"])

        # 负向：第二张仍然保持 idle
        rows = {x["id"]: x for x in ea.list_vip(uid)}
        assert rows[second["id"]]["status"] == "idle"

    def test_cannot_activate_others_card(self, db, uid, other):
        """不能启用别人的卡 —— 归属校验失败。"""
        from core import event_assets as ea

        ea.grant_vip(other, days=30, source="event_s1")
        gid = ea.list_vip(other)[0]["id"]

        with pytest.raises(ea.NotOwner):
            ea.activate_vip(uid, gid)

    def test_active_until_returns_end_ts(self, db, uid):
        """生效中返回到期时间戳；未启用返回 0。"""
        from core import event_assets as ea

        ea.grant_vip(uid, days=30, source="event_s1")
        assert ea.vip_until(uid) == 0, "未启用时 vip_until 必须是 0"

        gid = ea.list_vip(uid)[0]["id"]
        ea.activate_vip(uid, gid)
        assert ea.vip_until(uid) > int(time.time())

    def test_expired_vip_returns_zero(self, db, uid, monkeypatch):
        """到期后 vip_until 回到 0。"""
        from core import event_assets as ea

        ea.grant_vip(uid, days=30, source="event_s1")
        gid = ea.list_vip(uid)[0]["id"]
        ea.activate_vip(uid, gid)

        future = int(time.time()) + 31 * 86400
        monkeypatch.setattr(ea, "_now", lambda: future)
        assert ea.vip_until(uid) == 0, "过期后不能再返回正数"


# ============================================================
# B. 重置卡：一张一行，永久保留
# ============================================================

class TestResetCard:
    def test_single_card_is_one_row(self, db, uid):
        """一张卡 = 一行，不是计数列。"""
        from core import event_assets as ea

        ea.grant_reset_card(uid, source="event_s1", count=1)
        assert ea.count_reset_cards(uid) == 1

        rows = ea._q("SELECT * FROM reset_card WHERE user_id=?", (uid,))
        assert len(rows) == 1, "一张卡必须是一行，便于追溯"

    def test_grant_three_makes_three_rows(self, db, uid):
        """发 3 张 = 3 行，每行独立可追溯。"""
        from core import event_assets as ea

        ea.grant_reset_card(uid, source="event_s1", count=3)
        assert ea.count_reset_cards(uid) == 3

    def test_card_before_use_has_no_used_at(self, db, uid):
        """没用过的卡 used_at 必须是 NULL —— 这是「留着」的判据。"""
        from core import event_assets as ea

        ea.grant_reset_card(uid, source="event_s1")
        row = ea._q("SELECT * FROM reset_card WHERE user_id=?", (uid,))[0]
        assert row["used_at"] is None

    def test_card_never_expires(self, db, uid, monkeypatch):
        """重置卡放三年也还在。"""
        from core import event_assets as ea

        ea.grant_reset_card(uid, source="event_s1")
        future = int(time.time()) + 3 * 365 * 86400
        monkeypatch.setattr(ea, "_now", lambda: future)
        assert ea.count_reset_cards(uid) == 1, "卡不能过期"

    def test_use_consumes_one(self, db, uid):
        """用掉一张，数量 -1，used_at 被填上。"""
        from core import event_assets as ea

        ea.grant_reset_card(uid, source="event_s1", count=2)
        assert ea.count_reset_cards(uid) == 2

        ea.use_reset_card(uid)
        assert ea.count_reset_cards(uid) == 1

        used = ea._q(
            "SELECT * FROM reset_card WHERE user_id=? AND used_at IS NOT NULL", (uid,))
        assert len(used) == 1
        assert used[0]["used_day"] is not None, "要记下是哪天用的，便于对账"

    def test_use_when_none_left_raises(self, db, uid):
        """没有卡时用卡要报错，不能默默成功。"""
        from core import event_assets as ea

        with pytest.raises(ea.NoCardLeft):
            ea.use_reset_card(uid)

    def test_cannot_use_others_card(self, db, uid, other):
        """不能消耗别人的卡。"""
        from core import event_assets as ea

        ea.grant_reset_card(other, source="event_s1", count=2)
        with pytest.raises(ea.NoCardLeft):
            ea.use_reset_card(uid)

        # 负向：别人的卡一张没少
        assert ea.count_reset_cards(other) == 2


# ============================================================
# C. 身份牌：永久、唯一佩戴
# ============================================================

class TestBadge:
    def test_grant_badge(self, db, uid):
        from core import event_assets as ea

        ea.grant_badge(uid, code="gold", event_code="S1")
        assert [b["code"] for b in ea.list_badges(uid)] == ["gold"]

    def test_badge_not_duplicated(self, db, uid):
        """同一块牌发两次，不该出现两块。"""
        from core import event_assets as ea

        ea.grant_badge(uid, code="gold", event_code="S1")
        ea.grant_badge(uid, code="gold", event_code="S1")
        assert len(ea.list_badges(uid)) == 1

    def test_badge_is_permanent(self, db, uid, monkeypatch):
        """永久牌，十年后还在，且没有回收字段。"""
        from core import event_assets as ea

        ea.grant_badge(uid, code="silver", event_code="S1")
        future = int(time.time()) + 10 * 365 * 86400
        monkeypatch.setattr(ea, "_now", lambda: future)
        assert len(ea.list_badges(uid)) == 1

    def test_wear_only_one(self, db, uid):
        """佩戴唯一：戴了 gold 再戴 admin，前者被换下。"""
        from core import event_assets as ea

        ea.grant_badge(uid, code="gold", event_code="S1")
        ea.grant_badge(uid, code="admin", event_code="STAFF")

        ea.wear_badge(uid, "gold")
        assert ea.wearing(uid) == "gold"

        ea.wear_badge(uid, "admin")
        assert ea.wearing(uid) == "admin", "换戴后只能剩一块"

        # 负向：数据库里不能同时存在两条 wearing=1
        n = ea._q("SELECT COUNT(*) AS n FROM user_wear WHERE user_id=?", (uid,))[0]["n"]
        assert n == 1

    def test_cannot_wear_unowned_badge(self, db, uid):
        """没拥有的牌不能戴。"""
        from core import event_assets as ea

        with pytest.raises(ea.NotOwner):
            ea.wear_badge(uid, "gold")

    def test_unwear(self, db, uid):
        from core import event_assets as ea

        ea.grant_badge(uid, code="zhi", event_code="S1")
        ea.wear_badge(uid, "zhi")
        ea.wear_badge(uid, None)
        assert ea.wearing(uid) is None


# ============================================================
# D. 配额短路
# ============================================================

class TestQuotaShortCircuit:
    def test_vip_not_limited(self, db, uid):
        """VIP 生效期内，配额判定放行。"""
        from core import event_assets as ea

        ea.grant_vip(uid, days=30, source="event_s1")
        ea.activate_vip(uid, ea.list_vip(uid)[0]["id"])
        assert ea.should_bypass_quota(uid) is True

    def test_idle_vip_does_not_bypass(self, db, uid):
        """发了但没启用 —— **不放行**。

        这是最容易被写错的地方：有卡 ≠ 有权益。
        """
        from core import event_assets as ea

        ea.grant_vip(uid, days=30, source="event_s1")
        assert ea.should_bypass_quota(uid) is False, "未启用的卡不能放开配额"

    def test_non_vip_not_bypass(self, db, uid):
        assert __import__("core.event_assets", fromlist=["x"]).should_bypass_quota(uid) is False


# ============================================================
# E. 迁移幂等
# ============================================================

class TestMigration:
    def test_ensure_tables_idempotent(self, db):
        """重复建表不报错、不丢数据。"""
        from core import event_assets as ea

        ea.ensure_tables()
        ea.ensure_tables()
        ea.grant_vip("u1", days=30, source="test")
        ea.ensure_tables()
        assert len(ea.list_vip("u1")) == 1

    def test_vip_grant_allows_null_times(self, db):
        """vip_grant 的 starts_at/ends_at 必须允许 NULL。

        材料原文写的是 NOT NULL —— 那样就没法「先发后用」，
        这是对材料的**有意偏离**，必须有测试锁住。
        """
        from core import event_assets as ea

        info = ea._q("PRAGMA table_info(vip_grant)")
        cols = {r["name"]: r for r in info}
        assert cols["starts_at"]["notnull"] == 0, "starts_at 必须可为空"
        assert cols["ends_at"]["notnull"] == 0, "ends_at 必须可为空"
        assert "status" in cols, "必须有 status 字段区分 idle/active/expired"