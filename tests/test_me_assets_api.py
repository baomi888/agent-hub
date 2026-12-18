"""API 层测试：/api/me/assets 与三个操作端点。

做法：单独建一个临时 FastAPI app，只挂这一个 router，
用 dependency_overrides 绕过登录鉴权 —— 这样**完全不碰主系统的 main.py**。

重点验证三件事：
  1. 归属隔离（别人的卡 → 404，不是 403）
  2. 状态语义（未启用 / 生效中 / 用完）
  3. 失败不静默（没卡 → 400，不能假装成功）
"""
import os
import sys
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """独立 app + 独立库 + 伪造登录态。"""
    from api import me_assets
    from core import event_assets
    from core.auth import get_current_user

    p = tmp_path / "api.db"
    monkeypatch.setattr(event_assets, "_db_path", lambda: str(p))
    event_assets._cache_clear()
    event_assets.ensure_tables()

    app = FastAPI()
    app.include_router(me_assets.router, prefix="/api/me")
    app.dependency_overrides[get_current_user] = lambda: "u-alice"

    yield TestClient(app), event_assets
    event_assets._cache_clear()


# ============================================================
# GET /api/me/assets
# ============================================================

class TestGetAssets:
    def test_empty_state(self, client):
        """新用户：什么都没发，不能报错。"""
        c, _ = client
        r = c.get("/api/me/assets")
        assert r.status_code == 200
        d = r.json()
        assert d["vip"] == []
        assert d["reset_cards"] == 0
        assert d["badges"] == []
        assert d["wearing"] is None
        assert d["vip_until"] == 0

    def test_shows_idle_vip(self, client):
        """未启用的 VIP 必须出现在卡包里 —— 这是「留着用」的前提。"""
        c, ea = client
        ea.grant_vip("u-alice", days=30, source="event_s1")

        d = c.get("/api/me/assets").json()
        assert len(d["vip"]) == 1
        v = d["vip"][0]
        assert v["status"] == "idle"
        assert v["days"] == 30
        assert v["ends_at"] is None
        assert v["days_left"] == 0
        # 负向：未启用不能让 vip_until 有值
        assert d["vip_until"] == 0

    def test_shows_active_vip_with_days_left(self, client):
        c, ea = client
        ea.grant_vip("u-alice", days=30, source="event_s1")
        gid = ea.list_vip("u-alice")[0]["id"]
        c.post(f"/api/me/vip/{gid}/activate")

        d = c.get("/api/me/assets").json()
        v = [x for x in d["vip"] if x["id"] == gid][0]
        assert v["status"] == "active"
        assert v["days_left"] == pytest.approx(30, abs=0.1)
        assert d["vip_until"] > int(time.time())

    def test_counts_only_unused_cards(self, client):
        """用掉一张后，剩余数量要减一。"""
        c, ea = client
        ea.grant_reset_card("u-alice", source="event_s1", count=2)

        assert c.get("/api/me/assets").json()["reset_cards"] == 2
        c.post("/api/me/reset-card/use")
        assert c.get("/api/me/assets").json()["reset_cards"] == 1


# ============================================================
# POST /api/me/vip/{gid}/activate
# ============================================================

class TestActivateVip:
    def test_activate_starts_timer(self, client):
        c, ea = client
        ea.grant_vip("u-alice", days=30, source="event_s1")
        gid = ea.list_vip("u-alice")[0]["id"]

        r = c.post(f"/api/me/vip/{gid}/activate")
        assert r.status_code == 200
        d = r.json()
        assert d["status"] == "active"
        assert d["ends_at"] - d["starts_at"] == 30 * 86400

    def test_activate_twice_is_400(self, client):
        c, ea = client
        ea.grant_vip("u-alice", days=30, source="event_s1")
        gid = ea.list_vip("u-alice")[0]["id"]

        assert c.post(f"/api/me/vip/{gid}/activate").status_code == 200
        r = c.post(f"/api/me/vip/{gid}/activate")
        assert r.status_code == 400, "重复启用必须拒绝"

    def test_activate_others_card_is_404(self, client):
        """★ 归属失败返回 404，不是 403 —— 项目惯例。"""
        c, ea = client
        ea.grant_vip("u-bob", days=30, source="event_s1")
        gid = ea.list_vip("u-bob")[0]["id"]

        r = c.post(f"/api/me/vip/{gid}/activate")
        assert r.status_code == 404

        # 负向：bob 的卡一张没被动过
        assert ea.list_vip("u-bob")[0]["status"] == "idle"

    def test_activate_nonexistent_is_404(self, client):
        c, _ = client
        assert c.post("/api/me/vip/99999/activate").status_code == 404

    def test_cannot_stack_two_vips(self, client):
        """已有一张生效中，第二张启用要被拒。"""
        c, ea = client
        ea.grant_vip("u-alice", days=30, source="event_s1")
        ea.grant_vip("u-alice", days=10, source="event_s1")
        a, b = ea.list_vip("u-alice")

        assert c.post(f"/api/me/vip/{a['id']}/activate").status_code == 200
        r = c.post(f"/api/me/vip/{b['id']}/activate")
        assert r.status_code == 400

        # 负向：第二张仍然是 idle
        rows = {x["id"]: x for x in ea.list_vip("u-alice")}
        assert rows[b["id"]]["status"] == "idle"


# ============================================================
# POST /api/me/reset-card/use
# ============================================================

class TestUseResetCard:
    def test_use_decrements(self, client):
        c, ea = client
        ea.grant_reset_card("u-alice", source="event_s1", count=3)

        r = c.post("/api/me/reset-card/use")
        assert r.status_code == 200
        assert r.json()["reset_cards"] == 2

    def test_use_with_none_is_400(self, client):
        """没卡时不能用，也不能静默成功。"""
        c, _ = client
        r = c.post("/api/me/reset-card/use")
        assert r.status_code == 400

    def test_cannot_use_others_cards(self, client):
        c, ea = client
        ea.grant_reset_card("u-bob", source="event_s1", count=2)

        r = c.post("/api/me/reset-card/use")
        assert r.status_code == 400
        # 负向：bob 的卡没少
        assert ea.count_reset_cards("u-bob") == 2


# ============================================================
# POST /api/me/wear
# ============================================================

class TestWear:
    def test_wear_and_unwear(self, client):
        c, ea = client
        ea.grant_badge("u-alice", code="gold", event_code="S1")

        r = c.post("/api/me/wear", json={"code": "gold"})
        assert r.status_code == 200
        assert r.json()["wearing"] == "gold"

        r = c.post("/api/me/wear", json={"code": None})
        assert r.json()["wearing"] is None

    def test_switch_only_keeps_one(self, client):
        """★ 不允许同时佩戴：换戴后只能剩一块。"""
        c, ea = client
        ea.grant_badge("u-alice", code="gold", event_code="S1")
        ea.grant_badge("u-alice", code="admin", event_code="STAFF")

        c.post("/api/me/wear", json={"code": "gold"})
        c.post("/api/me/wear", json={"code": "admin"})

        assert c.get("/api/me/assets").json()["wearing"] == "admin"
        n = ea._q("SELECT COUNT(*) AS n FROM user_wear WHERE user_id=?", ("u-alice",))[0]["n"]
        assert n == 1

    def test_wear_unowned_is_404(self, client):
        c, _ = client
        r = c.post("/api/me/wear", json={"code": "gold"})
        assert r.status_code == 404


# ============================================================
# 端到端：主人这次的测试场景
# ============================================================

class TestOwnerScenario:
    def test_gold_vip_resetcard_then_activate(self, client):
        """主人要的测试发放：金穗 + VIP 30 天 + 重置卡 1 张。

        完整走一遍：发放 → 卡包可见 → 启用 VIP → 配额放行。
        """
        c, ea = client

        # 发奖
        ea.grant_badge("u-alice", code="gold", event_code="S1")
        ea.grant_vip("u-alice", days=30, source="event_s1")
        ea.grant_reset_card("u-alice", source="event_s1", count=1)

        # 卡包总览
        d = c.get("/api/me/assets").json()
        assert [b["code"] for b in d["badges"]] == ["gold"]
        assert len(d["vip"]) == 1
        assert d["reset_cards"] == 1
        assert d["vip_until"] == 0, "还没启用，不能有权益"

        # 启用前：不放行配额
        assert ea.should_bypass_quota("u-alice") is False

        # 启用
        gid = d["vip"][0]["id"]
        assert c.post(f"/api/me/vip/{gid}/activate").status_code == 200

        # 启用后：放行
        assert ea.should_bypass_quota("u-alice") is True
        assert c.get("/api/me/assets").json()["vip_until"] > int(time.time())