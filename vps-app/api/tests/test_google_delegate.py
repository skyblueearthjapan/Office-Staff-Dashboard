"""委任（imaizumi@ の 1 回の許可）。リフレッシュトークンは /data/delegate.json（600）に置く。"""
import json
import os
from urllib.parse import parse_qs, urlparse

import pytest

from app import auth, google_delegate
from app.google_delegate import DelegateNotAuthorized, delegate_authorized, get_delegate_credentials
from test_auth import KEY, make_id_token

ADMIN = "owner@lineworks-local.info"
ALL_SCOPES = " ".join(google_delegate.DELEGATE_SCOPES)


@pytest.fixture
def fake_google(monkeypatch):
    monkeypatch.setattr(auth, "resolve_signing_key", lambda token: KEY.public_key())
    holder = {"email": ADMIN, "refresh_token": "1//refresh-token", "scope": ALL_SCOPES}

    def _exchange(code, redirect_uri, verifier, settings):
        holder["redirect_uri"] = redirect_uri
        tokens = {"id_token": make_id_token(holder["nonce"], email=holder["email"]), "scope": holder["scope"]}
        if holder["refresh_token"]:
            tokens["refresh_token"] = holder["refresh_token"]
        return tokens

    monkeypatch.setattr(auth, "exchange_code", _exchange)
    return holder


def start(client):
    resp = client.get("/auth/google-delegate/start")
    assert resp.status_code == 302, resp.text
    return {k: v[0] for k, v in parse_qs(urlparse(resp.headers["location"]).query).items()}


def test_not_authorized(settings):
    assert not delegate_authorized(settings)
    with pytest.raises(DelegateNotAuthorized):
        get_delegate_credentials(settings)


def test_start_requires_owner(client, login_as):
    assert client.get("/auth/google-delegate/start").status_code == 302  # 未ログインはログインへ
    login_as("someone@lineworks-local.info")
    assert client.get("/auth/google-delegate/start").status_code == 403


def test_start_requests_readonly_scopes_offline(client, login_as):
    login_as(ADMIN)
    q = start(client)
    assert q["access_type"] == "offline" and q["prompt"] == "consent"
    assert q["login_hint"] == ADMIN
    assert q["redirect_uri"] == "https://portal.lineworks-local.net/auth/google-delegate/callback"
    assert set(q["scope"].split()) == {
        "openid", "email",
        "https://www.googleapis.com/auth/spreadsheets.readonly",
        "https://www.googleapis.com/auth/drive.readonly",
    }


def test_callback_stores_token_file(client, login_as, fake_google, settings):
    login_as(ADMIN)
    q = start(client)
    fake_google["nonce"] = q["nonce"]
    resp = client.get("/auth/google-delegate/callback", params={"code": "c", "state": q["state"]})
    assert resp.status_code == 200, resp.text
    path = settings.delegate_file
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["account_email"] == ADMIN and data["granted_by"] == ADMIN
    assert data["refresh_token"] == "1//refresh-token"
    assert not path.with_name(path.name + ".tmp").exists()
    if os.name == "posix":
        assert (path.stat().st_mode & 0o777) == 0o600
    assert delegate_authorized(settings)
    creds = get_delegate_credentials(settings)
    assert creds.refresh_token == "1//refresh-token"
    assert creds.client_id == settings.google_oauth_client_id
    assert get_delegate_credentials(settings) is creds  # 使い回す


@pytest.mark.parametrize(
    "change",
    [
        {"email": "someone@lineworks-local.info"},  # 委任は DELEGATE_EMAIL だけ
        {"refresh_token": ""},
        {"scope": "openid email https://www.googleapis.com/auth/drive.readonly"},  # スプレッドシートを外された
    ],
)
def test_callback_rejects_bad_grants(client, login_as, fake_google, settings, change):
    login_as(ADMIN)
    q = start(client)
    fake_google.update(change)
    fake_google["nonce"] = q["nonce"]
    resp = client.get("/auth/google-delegate/callback", params={"code": "c", "state": q["state"]})
    assert resp.status_code == 403
    assert not settings.delegate_file.exists()


def test_broken_token_file_is_reported(settings):
    settings.delegate_file.parent.mkdir(parents=True)
    settings.delegate_file.write_text("{not json", encoding="utf-8")
    with pytest.raises(DelegateNotAuthorized):
        get_delegate_credentials(settings)
