"""core/quota.py 的 VIP 短路测试 —— 改代码前先写，锁住现有行为不回归。

这个文件守两件事：
  1. **改动前**：普通用户的限额、管理员放行、超限不扣等现有行为一条都不能变
  2. **改动后**：VIP 生效期内放行，未启用的卡**不放行**

为什么单独一个文件：quota.py 管着所有人能不能提问，改错了全站都废。
把它和 event_assets 的测试分开，回归时一眼能看出是哪边出问题。
"""
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


@pytest.fixture()
def q(tmp_path, monkeypatch):
    """独立库 + 独立额度配置。"""
    from core import event_assets, quota

    p = tmp_path / "q.db"
    monkeypatch.setattr(quota, "_db_path", lambda: str(p), raising=False)
    monkeypatch.setattr(event_assets, "_db_path", lambda: str(p))
    event_assets._cache_clear()

    # 清掉进程内窗口与缓存（项目 conftest 的惯例）
    quota._HITS.clear()
    if hasattr(quota, "_pending"):
        quota._pending.clear()
    if hasattr(quota, "_last_flush"):
        quota._last_flush.clear()

    quota.ensure_tables() if hasattr(quota, "ensure_tables") else None
    event_assets.ensure_tables()
    yield quota, event_assets
    event_assets._cache_clear()


# ============================================================
# 第一组：现有行为不能变（回归护栏）
# ============================================================

class TestExistingBehaviourUnchanged:
    def test_normal_user_hits_limit(self, q):
        """普通用户超过限额要抛 QuotaExceeded。"""
        quota, _ = q
        limit = quota._limit_of("ask")
        if not limit:
            pytest.skip("ask 没配限额，跳过")

        uid = "u-normal"
        quota.bump_usage(uid, "ask", limit)
        with pytest.raises(quota.QuotaExceeded):
            quota.guard(uid, "ask")

    def test_under_limit_passes(self, q):
        """没到限额要能过。"""
        quota, _ = q
        uid = "u-under"
        quota.guard(uid, "ask")   # 不该抛

    def test_admin_bypasses(self, q, monkeypatch):
        """管理员直接放行，且不记账。"""
        quota, _ = q
        monkeypatch.setattr(quota, "_is_admin", lambda uid: uid == "u-admin")
        assert quota.consume("u-admin", "ask") == 0

    def test_exceed_does_not_consume(self, q):
        """超限时不扣额度 —— 否则重试会把计数越推越高。"""
        quota, _ = q
        limit = quota._limit_of("ask")
        if not limit:
            pytest.skip("ask 没配限额，跳过")

        uid = "u-noconsume"
        quota.bump_usage(uid, "ask", limit)
        before = quota.usage_today(uid, "ask")
        with pytest.raises(quota.QuotaExceeded):
            quota.consume(uid, "ask")
        assert quota.usage_today(uid, "ask") == before, "超限后计数不能变"


# ============================================================
# 第二组：VIP 短路（本次新增的行为）
# ============================================================

class TestVipShortCircuit:
    def test_idle_vip_does_not_bypass(self, q):
        """★ 最关键的一条：发了卡但没启用，配额照常拦。"""
        quota, ea = q
        uid = "u-idle"
        ea.grant_vip(uid, days=30, source="event_s1")

        limit = quota._limit_of("ask")
        if not limit:
            pytest.skip("ask 没配限额，跳过")

        quota.bump_usage(uid, "ask", limit)
        with pytest.raises(quota.QuotaExceeded):
            quota.guard(uid, "ask")

    def test_active_vip_bypasses(self, q):
        """VIP 生效期内，超了也不拦。"""
        quota, ea = q
        uid = "u-active"
        ea.grant_vip(uid, days=30, source="event_s1")
        ea.activate_vip(uid, ea.list_vip(uid)[0]["id"])

        limit = quota._limit_of("ask")
        if not limit:
            pytest.skip("ask 没配限额，跳过")

        quota.bump_usage(uid, "ask", limit * 2)
        quota.guard(uid, "ask")   # 不该抛

    def test_active_vip_consume_still_counts(self, q):
        """★ VIP 期内消费仍要记账 —— 否则丢掉用量统计。"""
        quota, ea = q
        uid = "u-active-count"
        ea.grant_vip(uid, days=30, source="event_s1")
        ea.activate_vip(uid, ea.list_vip(uid)[0]["id"])

        before = quota.usage_today(uid, "ask")
        quota.consume(uid, "ask")
        after = quota.usage_today(uid, "ask")
        assert after == before + 1, "VIP 期内也要记用量"

    def test_expired_vip_back_to_normal(self, q, monkeypatch):
        """VIP 到期后回落普通限额。"""
        quota, ea = q
        uid = "u-expired"
        ea.grant_vip(uid, days=30, source="event_s1")
        ea.activate_vip(uid, ea.list_vip(uid)[0]["id"])

        # 模拟 31 天后
        import time
        future = int(time.time()) + 31 * 86400
        monkeypatch.setattr(ea, "_now", lambda: future)
        ea._cache_clear()

        limit = quota._limit_of("ask")
        if not limit:
            pytest.skip("ask 没配限额，跳过")

        quota.bump_usage(uid, "ask", limit)
        with pytest.raises(quota.QuotaExceeded):
            quota.guard(uid, "ask")

    def test_no_assets_table_does_not_crash(self, q):
        """★ 表还没建时不能让 quota 崩 —— 这是上线顺序的保险。

        新表在第一次访问时才建。如果 quota 在迁移之前被调用，
        should_bypass_quota 抛异常会让所有提问 500。必须静默返回 False。
        """
        quota, ea = q
        import sqlite3
        # 删掉表，模拟"还没迁移"
        with sqlite3.connect(ea._db_path()) as c:
            c.execute("DROP TABLE IF EXISTS vip_grant")

        quota.guard("u-nobody", "ask")   # 不该 500