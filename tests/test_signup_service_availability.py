"""邮箱服务关闭时，轻量注册仍可用；邮箱注册仍需验证服务。"""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.auth import router
from core import account, config, quota, session


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(session, "_db_path", lambda: str(tmp_path / "signup.db"))
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "ALLOW_SIGNUP", True)
    monkeypatch.setattr(config, "SECURITY_EMAIL_ENABLED", False)
    monkeypatch.setattr(config, "ADMIN_USERNAMES", ["reserved_admin"])
    session._init_db()
    account._ensure_tables()
    quota._ensure_tables()
    app = FastAPI()
    app.include_router(router, prefix="/api/auth")
    with TestClient(app) as cli:
        yield cli


@pytest.mark.parametrize("email_fields", [{}, {"email": "", "email_grant": ""}])
def test_no_email_signup_does_not_require_mail_service(client, email_fields):
    response = client.post(
        "/api/auth/register/",
        json={"username": "new_user", "password": "Signup_pass_9", **email_fields},
    )
    assert response.status_code == 200, response.text
    assert "baomi_session" in response.cookies
    assert client.get("/api/auth/me/").status_code == 200


def test_no_email_signup_still_obeys_closed_signup(client, monkeypatch):
    monkeypatch.setattr(config, "ALLOW_SIGNUP", False)
    response = client.post("/api/auth/register/", json={"username": "new_user", "password": "Signup_pass_9"})
    assert response.status_code == 403, response.text
    assert account.get_user_by_username("new_user") is None


def test_no_email_signup_still_reserves_admin_names(client):
    response = client.post("/api/auth/register/", json={"username": "reserved_admin", "password": "Signup_pass_9"})
    assert response.status_code == 403, response.text


def test_email_signup_still_requires_mail_service(client):
    response = client.post(
        "/api/auth/register/",
        json={"username": "new_user", "password": "Signup_pass_9",
              "email": "a@example.com", "email_grant": "forged-proof"},
    )
    assert response.status_code == 503, response.text
    assert account.get_user_by_username("new_user") is None


def test_signup_config_reports_email_optional(client):
    assert client.get("/api/auth/config/").json()["require_email"] is False
