"""可选 Keenable 联网搜索后端：默认仍是 Serper，只有 WEB_SEARCH_PROVIDER=keenable 才切换。不联网。"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import config, serper  # noqa: E402


class _Resp:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


class _FakeClient:
    def __init__(self, payload=None, fail=False):
        self.payload = payload or {}
        self.fail = fail
        self.calls = []

    def post(self, url, headers=None, json=None):
        self.calls.append({"url": url, "headers": headers or {}, "json": json or {}})
        if self.fail:
            raise RuntimeError("boom")
        return _Resp(self.payload)


def _setup(monkeypatch, provider="serper", serper_key="sk", keenable_key="", keyless=False):
    monkeypatch.setattr(config, "WEB_SEARCH_PROVIDER", provider)
    monkeypatch.setattr(config, "SERPER_API_KEY", serper_key)
    monkeypatch.setattr(config, "KEENABLE_API_KEY", keenable_key)
    monkeypatch.setattr(config, "KEENABLE_KEYLESS", keyless)
    serper._cache.clear()
    serper._inflight.clear()


def test_default_provider_is_serper(monkeypatch):
    _setup(monkeypatch)
    fake = _FakeClient({"organic": [{"title": "t", "link": "https://a.cn", "snippet": "s"}]})
    monkeypatch.setattr(serper, "_client", fake)
    assert serper.web_search_provider() == "serper"
    data = serper.search_web("什么是向量检索", 3)
    assert data["organic"][0]["link"] == "https://a.cn"
    assert fake.calls[0]["url"] == "https://google.serper.dev/search"


def test_keenable_key_alone_does_not_switch(monkeypatch):
    _setup(monkeypatch, keenable_key="kk")
    assert serper.web_search_provider() == "serper"


def test_unknown_provider_falls_back_to_serper(monkeypatch):
    _setup(monkeypatch, provider="something-else")
    assert serper.web_search_provider() == "serper"


def test_keenable_keyed_maps_to_organic(monkeypatch):
    _setup(monkeypatch, provider="keenable", keenable_key="kk")
    fake = _FakeClient(
        {"results": [{"title": "标题", "url": "https://b.cn/x", "snippet": "摘要"}]}
    )
    monkeypatch.setattr(serper, "_client", fake)
    data = serper.search_web("什么是向量检索", 3)
    assert data == {"organic": [{"title": "标题", "link": "https://b.cn/x", "snippet": "摘要"}]}
    call = fake.calls[0]
    assert call["url"] == "https://api.keenable.ai/v1/search"
    assert call["headers"]["X-API-Key"] == "kk"
    assert call["json"]["max_results"] == 3


def test_keenable_without_key_or_keyless_is_not_configured(monkeypatch):
    _setup(monkeypatch, provider="keenable")
    fake = _FakeClient()
    monkeypatch.setattr(serper, "_client", fake)
    assert not serper.web_search_configured()
    assert serper.search_web("什么是向量检索", 3) is None
    assert fake.calls == []
    assert "KEENABLE_API_KEY" in serper.missing_web_search_key_message()


def test_keenable_keyless_only_when_opted_in(monkeypatch):
    _setup(monkeypatch, provider="keenable", keyless=True)
    fake = _FakeClient({"results": [{"title": "t", "url": "https://c.cn", "snippet": "s"}]})
    monkeypatch.setattr(serper, "_client", fake)
    assert serper.web_search_configured()
    data = serper.search_web("什么是向量检索", 3)
    assert data["organic"][0]["link"] == "https://c.cn"
    call = fake.calls[0]
    assert call["url"] == "https://api.keenable.ai/v1/search/public"
    assert "X-API-Key" not in call["headers"]
    assert call["headers"]["X-Keenable-Title"]


def test_keenable_failure_returns_none(monkeypatch):
    _setup(monkeypatch, provider="keenable", keenable_key="kk")
    fake = _FakeClient(fail=True)
    monkeypatch.setattr(serper, "_client", fake)
    assert serper.search_web("什么是向量检索", 3) is None


def test_web_search_tool_uses_keenable(monkeypatch):
    from agent import tools

    _setup(monkeypatch, provider="keenable", keenable_key="kk")
    fake = _FakeClient(
        {"results": [{"title": "标题", "url": "https://d.cn/1", "snippet": "摘要"}]}
    )
    monkeypatch.setattr(serper, "_client", fake)
    out = tools.web_search.invoke({"query": "什么是向量检索", "max_results": 3})
    assert "https://d.cn/1" in out
    assert fake.calls[0]["url"] == "https://api.keenable.ai/v1/search"
