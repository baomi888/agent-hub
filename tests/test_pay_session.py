import base64
import hashlib
import hmac
import json
import time

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.auth import router
from core import account, token_store
from core.auth import COOKIE_NAME, create_token


def test_pay_session_uses_existing_account_and_pins_origin(monkeypatch):
    secret = "payment-test-identity-secret-with-32-bytes"
    origin = "https://pay.myzhisui.cn"
    uid = "abcd1234"
    monkeypatch.setenv("PAY_IDENTITY_SECRET", secret)
    monkeypatch.setenv("PAY_PUBLIC_ORIGIN", origin)
    monkeypatch.setattr(account, "get_user", lambda requested: {
        "status": account.STATUS_ENABLE, "username": "customer",
    } if requested == uid else None)
    monkeypatch.setattr(account, "is_deleted", lambda uid: False)
    monkeypatch.setattr(token_store, "is_revoked", lambda _jti: False)
    app = FastAPI()
    app.include_router(router, prefix="/api/auth")
    client = TestClient(app, base_url="https://myzhisui.cn")
    path = "/api/auth/pay-session"

    assert client.post(path, headers={"Origin": origin}).status_code == 401
    client.cookies.set(COOKIE_NAME, create_token(uid, username="customer"))
    denied = client.post(path, headers={"Origin": "https://other.myzhisui.cn"})
    assert denied.status_code == 403
    assert "Access-Control-Allow-Origin" not in denied.headers
    response = client.post(path, headers={"Origin": origin})
    assert response.status_code == 200
    assert response.headers["Access-Control-Allow-Origin"] == origin
    assert response.headers["Cache-Control"] == "no-store"
    body, signature = response.json()["token"].split(".")
    assert hmac.compare_digest(signature, hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest())
    payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    assert payload["sub"] == uid
    assert payload["aud"] == "zhisui-pay"
    assert 0 < payload["exp"] - int(time.time()) <= 120

    monkeypatch.delenv("PAY_IDENTITY_SECRET")
    assert client.post(path, headers={"Origin": origin}).status_code == 503
