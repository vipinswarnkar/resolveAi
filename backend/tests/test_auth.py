import time

import jwt

from app.core.config import get_settings
from tests.conftest import API, headers_for, register


def test_register_login_me(client):
    data = register(client)
    assert data["user"]["email"] == "asha@example.com"
    assert "hashed_password" not in data["user"]

    r = client.post(f"{API}/auth/login", json={"email": "asha@example.com", "password": "Passw0rd!x"})
    assert r.status_code == 200
    me = client.get(f"{API}/auth/me", headers=headers_for(r.json()))
    assert me.status_code == 200 and me.json()["name"] == "Asha Rao"


def test_email_is_case_insensitive_and_unique(client):
    register(client, "Asha@Example.com")
    r = client.post(f"{API}/auth/register",
                    json={"name": "X", "email": "asha@example.com", "password": "Passw0rd!x"})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "conflict"


def test_weak_password_rejected(client):
    r = client.post(f"{API}/auth/register",
                    json={"name": "X", "email": "x@example.com", "password": "short"})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "validation_error"
    r = client.post(f"{API}/auth/register",
                    json={"name": "X", "email": "x@example.com", "password": "onlyletters"})
    assert r.status_code == 422


def test_wrong_password_and_unknown_user_same_error(client):
    register(client)
    a = client.post(f"{API}/auth/login", json={"email": "asha@example.com", "password": "nope12345"})
    b = client.post(f"{API}/auth/login", json={"email": "ghost@example.com", "password": "nope12345"})
    assert a.status_code == b.status_code == 401
    assert a.json()["error"]["message"] == b.json()["error"]["message"]


def test_protected_routes_require_token(client):
    for path in ("/auth/me", "/complaints", "/dashboard/summary", "/evidence"):
        r = client.get(f"{API}{path}")
        assert r.status_code == 401, path
    r = client.get(f"{API}/auth/me", headers={"Authorization": "Bearer garbage"})
    assert r.status_code == 401


def test_refresh_token_flow_and_type_confusion(client):
    data = register(client)
    r = client.post(f"{API}/auth/refresh", json={"refresh_token": data["tokens"]["refresh_token"]})
    assert r.status_code == 200
    assert client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"}).status_code == 200
    # A refresh token must not work as an access token, and vice versa.
    assert client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {data['tokens']['refresh_token']}"}).status_code == 401
    assert client.post(f"{API}/auth/refresh", json={"refresh_token": data["tokens"]["access_token"]}).status_code == 401


def test_expired_token_rejected(client):
    data = register(client)
    s = get_settings()
    uid = data["user"]["id"]
    expired = jwt.encode({"sub": uid, "type": "access", "exp": int(time.time()) - 10},
                         s.jwt_secret_key, algorithm=s.jwt_algorithm)
    r = client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {expired}"})
    assert r.status_code == 401


def test_update_profile_change_password_delete_account(client):
    data = register(client)
    h = headers_for(data)
    r = client.patch(f"{API}/auth/me", headers=h,
                     json={"name": "New Name", "notification_prefs": {"email_updates": False, "follow_up_reminders": True}})
    assert r.status_code == 200 and r.json()["name"] == "New Name"
    assert r.json()["notification_prefs"]["email_updates"] is False

    assert client.post(f"{API}/auth/change-password", headers=h,
                       json={"current_password": "wrong", "new_password": "Newpass123"}).status_code == 422
    assert client.post(f"{API}/auth/change-password", headers=h,
                       json={"current_password": "Passw0rd!x", "new_password": "Newpass123"}).status_code == 204
    # Changing the password ends every existing session, this one included.
    assert client.get(f"{API}/auth/me", headers=h).status_code == 401
    r = client.post(f"{API}/auth/login", json={"email": "asha@example.com", "password": "Newpass123"})
    assert r.status_code == 200
    h = headers_for(r.json())

    assert client.request("DELETE", f"{API}/auth/me", headers=h, json={"password": "bad"}).status_code == 422
    assert client.request("DELETE", f"{API}/auth/me", headers=h, json={"password": "Newpass123"}).status_code == 204
    assert client.get(f"{API}/auth/me", headers=h).status_code == 401


def test_auth_rate_limit(client, monkeypatch):
    from app.core import rate_limit
    monkeypatch.setattr(rate_limit, "get_settings", lambda: type("S", (), {"rate_limit_per_minute": 3, "rate_limit_backend": "memory", "task_runner": "inline"})())
    codes = [client.post(f"{API}/auth/login", json={"email": "a@example.com", "password": "x"}).status_code
             for _ in range(5)]
    assert codes[:3] == [401, 401, 401] and codes[3:] == [429, 429]


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["database"] == "up" and r.json()["mock_mode"] is True
