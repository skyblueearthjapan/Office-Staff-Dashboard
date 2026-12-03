"""Google ログインと署名付き cookie のセッション（未ログインはログインへ、hd 違いは拒む）。"""
import time
from urllib.parse import parse_qs, urlparse

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from itsdangerous import URLSafeTimedSerializer

from app import auth

CLIENT_ID = "test-client-id.apps.googleusercontent.com"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def make_id_token(nonce, key=KEY, **overrides):
    now = int(time.time())
    claims = {
        "iss": "https://accounts.google.com",
        "aud": CLIENT_ID,
        "azp": CLIENT_ID,
        "sub": "1234567890",
        "iat": now,
        "exp": now + 600,
        "nonce": nonce,
        "email": "Tanaka@lineworks-local.info",
        "email_verified": True,
        "hd": "lineworks-local.info",
    }
    claims.update(overrides)
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": "k1"})


@pytest.fixture(autouse=True)
def fake_google(monkeypatch):
    monkeypatch.setattr(auth, "resolve_signing_key", lambda token: KEY.public_key())
    holder = {"claims": {}, "key": KEY, "calls": []}

    def _exchange(code, redirect_uri, verifier, settings):
        holder["calls"].append((code, redirect_uri, verifier))
        claims = {"nonce": holder["nonce"], **holder["claims"]}
        return {"id_token": make_id_token(claims.pop("nonce"), key=holder["key"], **claims)}

    monkeypatch.setattr(auth, "exchange_code", _exchange)
    return holder


def start_login(client, next_path=None):
    resp = client.get("/auth/login", params={"next": next_path} if next_path else None)
    assert resp.status_code == 302
    q = parse_qs(urlparse(resp.headers["location"]).query)
    return resp, {k: v[0] for k, v in q.items()}


def finish_login(client, fake_google, params, state=None):
    fake_google["nonce"] = params["nonce"]
    return client.get("/auth/callback", params={"code": "abc", "state": state or params["state"]})


def test_login_redirect_has_state_nonce_pkce_and_hd(client):
    resp, q = start_login(client)
    assert resp.headers["location"].startswith(auth.GOOGLE_AUTH_URL)
    assert q["client_id"] == CLIENT_ID
    assert q["redirect_uri"] == "https://portal.lineworks-local.net/auth/callback"
    assert q["hd"] == "lineworks-local.info"
    assert q["code_challenge_method"] == "S256"
    assert len(q["state"]) > 30 and len(q["nonce"]) > 30
    cookie = resp.headers["set-cookie"]
    assert auth.LOGIN_FLOW_COOKIE in cookie and "HttpOnly" in cookie and "Secure" in cookie
    assert "samesite=lax" in cookie.lower()


def test_successful_login_sets_signed_cookie_and_returns(client, fake_google):
    _, q = start_login(client, "/?a=1")
    resp = finish_login(client, fake_google, q)
    assert resp.status_code == 302
    assert resp.headers["location"] == "/?a=1"
    session_cookie = next(c for c in resp.headers.get_list("set-cookie") if c.startswith(auth.SESSION_COOKIE + "="))
    lower = session_cookie.lower()
    assert "httponly" in lower and "secure" in lower and "samesite=lax" in lower and "path=/" in lower
    assert f"max-age={90 * 86400}" in lower
    assert fake_google["calls"][0][2]  # PKCE の verifier がトークン交換に渡っている
    # そのままポータルが開ける
    client.cookies.set(auth.SESSION_COOKIE, session_cookie.split(";", 1)[0].split("=", 1)[1])
    assert client.get("/").status_code == 200


def test_state_mismatch_is_rejected(client, fake_google):
    _, q = start_login(client)
    resp = finish_login(client, fake_google, q, state="wrong-state")
    assert resp.status_code == 403
    assert not any(c.startswith(auth.SESSION_COOKIE + "=") for c in resp.headers.get_list("set-cookie"))


def test_callback_without_flow_cookie_is_rejected(client, fake_google):
    fake_google["nonce"] = "n"
    resp = client.get("/auth/callback", params={"code": "abc", "state": "s"})
    assert resp.status_code == 403


@pytest.mark.parametrize(
    "claims",
    [
        {"nonce": "other-nonce"},
        {"aud": "someone-else"},
        {"azp": "someone-else"},
        {"iss": "https://evil.example.com"},
        {"exp": int(time.time()) - 3600, "iat": int(time.time()) - 7200},
        {"email_verified": False},
        {"email_verified": None},
        {"hd": "gmail.com"},
        {"hd": "lineworks.co.jp"},
        {"hd": None},
        {"email": "tanaka@gmail.com"},
        {"sub": None},
    ],
)
def test_bad_id_token_claims_are_rejected(client, fake_google, claims):
    fake_google["claims"] = claims
    _, q = start_login(client)
    resp = finish_login(client, fake_google, q)
    assert resp.status_code == 403
    assert not any(c.startswith(auth.SESSION_COOKIE + "=") for c in resp.headers.get_list("set-cookie"))


def test_bad_signature_is_rejected(client, fake_google):
    fake_google["key"] = OTHER_KEY
    _, q = start_login(client)
    assert finish_login(client, fake_google, q).status_code == 403


def test_google_error_param_is_rejected(client):
    _, q = start_login(client)
    resp = client.get("/auth/callback", params={"error": "access_denied", "state": q["state"]})
    assert resp.status_code == 403


@pytest.mark.parametrize(
    "value,expected",
    [
        ("/?x=1", "/?x=1"),
        ("//evil.example.com/", "/"),
        ("https://evil.example.com/", "/"),
        ("/\\evil.example.com", "/"),
        ("/auth/login", "/"),
        ("", "/"),
        (None, "/"),
        ("/a\nb", "/"),
    ],
)
def test_safe_next(value, expected):
    assert auth.safe_next(value) == expected


def test_tampered_session_cookie_is_rejected(client, login_as):
    login_as("someone@lineworks-local.info")
    assert client.get("/").status_code == 200
    value = client.cookies.get(auth.SESSION_COOKIE)
    client.cookies.set(auth.SESSION_COOKIE, value[:-2] + ("AA" if not value.endswith("AA") else "BB"))
    assert client.get("/").status_code == 302


def test_cookie_signed_with_other_secret_is_rejected(client, settings):
    forged = URLSafeTimedSerializer("x" * 40, salt="session").dumps({"email": "someone@lineworks-local.info"})
    client.cookies.set(auth.SESSION_COOKIE, forged)
    assert client.get("/").status_code == 302


def test_session_for_other_domain_is_rejected(client, settings):
    token = URLSafeTimedSerializer(settings.session_secret, salt="session").dumps({"email": "a@gmail.com"})
    client.cookies.set(auth.SESSION_COOKIE, token)
    assert client.get("/").status_code == 302


def test_session_expires_after_max_age(client, settings, monkeypatch, login_as):
    login_as("someone@lineworks-local.info")
    assert client.get("/").status_code == 200
    real = time.time
    monkeypatch.setattr("itsdangerous.timed.time.time", lambda: real() + 90 * 86400 + 60)
    assert client.get("/").status_code == 302


def test_logout_clears_cookie_and_is_post_only(client, login_as):
    login_as("someone@lineworks-local.info")
    assert client.get("/auth/logout").status_code == 405
    resp = client.post("/auth/logout")
    assert resp.status_code == 200
    cleared = next(c for c in resp.headers.get_list("set-cookie") if c.startswith(auth.SESSION_COOKIE + "="))
    assert "max-age=0" in cleared.lower()


def test_cookie_names_are_portal():
    assert auth.SESSION_COOKIE == "__Host-portal_session"
    assert auth.LOGIN_FLOW_COOKIE == "__Host-portal_login"


def test_user_name_is_local_part():
    u = auth.user_from_email(" Tanaka.Taro@lineworks-local.info ")
    assert u.email == "tanaka.taro@lineworks-local.info" and u.name == "tanaka.taro"
