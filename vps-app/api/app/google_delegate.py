"""委任トークン: DELEGATE_EMAIL（スプレッドシートの持ち主）の権限で Sheets・Drive を読む。

流れ: BOOTSTRAP_ADMINS の人が /auth/google-delegate/start を開く → Google の同意画面（DELEGATE_EMAIL でログイン）→
/auth/google-delegate/callback でリフレッシュトークンを /data/delegate.json（権限 600）に保存する。
DB を持たないので、ファイルに置く（実装仕様 3 章）。volume の中だけにあり、git にもイメージにも入らない。
スコープは読むだけ: openid email spreadsheets.readonly drive.readonly。
"""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse, Response

from app import auth
from app.auth import (
    GOOGLE_TOKEN_URL,
    CurrentUser,
    LoginRejected,
    _clear_cookie,
    begin_oauth,
    get_optional_user,
    is_bootstrap_admin,
    load_oauth_flow,
    message_page,
    safe_next,
    verify_id_token,
)
from app.config import Settings, get_settings

JST = ZoneInfo("Asia/Tokyo")
DELEGATE_FLOW_COOKIE = "__Host-portal_delegate"
DELEGATE_SCOPES = (
    "openid",
    "email",
    "https://www.googleapis.com/auth/spreadsheets.readonly",
    "https://www.googleapis.com/auth/drive.readonly",
)
# 同意画面で外されると困るもの（openid・email は id_token で確かめる）
REQUIRED_API_SCOPES = DELEGATE_SCOPES[2:]

router = APIRouter()

_lock = threading.Lock()
_creds_cache: dict[str, Any] = {}  # 同じ鍵なら Credentials を使い回す（アクセストークンを 1 時間ほど持ち越す）


class DelegateNotAuthorized(RuntimeError):
    """委任がまだ許可されていない・ファイルが読めない。"""


def save_delegate_token(path: Path, *, account_email: str, refresh_token: str, scopes: str, granted_by: str) -> None:
    """権限 600 の一時ファイルに書いてから置き換える（途中で止まっても壊れたファイルを残さない）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "account_email": account_email,
        "refresh_token": refresh_token,
        "scopes": scopes,
        "granted_by": granted_by,
        "granted_at": datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S"),
    }
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)
    with _lock:
        _creds_cache.clear()


def load_delegate_token(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise DelegateNotAuthorized(
            "Google の委任がまだ許可されていません。オーナーが /auth/google-delegate/start から許可してください。"
        ) from exc
    except (OSError, ValueError) as exc:
        raise DelegateNotAuthorized("委任の鍵のファイルを読めません。") from exc
    if not isinstance(data, dict) or not data.get("refresh_token"):
        raise DelegateNotAuthorized("委任の鍵のファイルの中身が正しくありません。")
    return data


def get_delegate_credentials(settings: Settings):
    """委任アカウントの Credentials（google.oauth2.credentials.Credentials）。最初の API 呼び出しで自動更新される。"""
    from google.oauth2.credentials import Credentials

    data = load_delegate_token(settings.delegate_file)
    cache_key = data["refresh_token"]
    with _lock:
        cached = _creds_cache.get(cache_key)
        if cached is not None:
            return cached
        creds = Credentials(
            token=None,
            refresh_token=data["refresh_token"],
            token_uri=GOOGLE_TOKEN_URL,
            client_id=settings.google_oauth_client_id,
            client_secret=settings.google_oauth_client_secret,
            scopes=str(data.get("scopes") or "").split() or list(REQUIRED_API_SCOPES),
        )
        _creds_cache.clear()
        _creds_cache[cache_key] = creds
        return creds


def delegate_authorized(settings: Settings) -> bool:
    try:
        load_delegate_token(settings.delegate_file)
    except DelegateNotAuthorized:
        return False
    return True


@router.get("/auth/google-delegate/start")
def delegate_start(
    request: Request,
    user: CurrentUser | None = Depends(get_optional_user),
    settings: Settings = Depends(get_settings),
) -> Response:
    if user is None:
        return RedirectResponse("/auth/login", status_code=302)
    if not is_bootstrap_admin(user.email, settings):
        return message_page("許可できません", "Google の許可はオーナーだけが行えます。", 403)
    return begin_oauth(
        settings=settings,
        cookie_name=DELEGATE_FLOW_COOKIE,
        redirect_uri=settings.delegate_redirect_uri,
        scope=" ".join(DELEGATE_SCOPES),
        extra_params={"access_type": "offline", "prompt": "consent", "login_hint": settings.delegate_email},
        flow_data={"by": user.email, "next": safe_next(request.query_params.get("next"))},
    )


@router.get("/auth/google-delegate/callback")
def delegate_callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    user: CurrentUser | None = Depends(get_optional_user),
    settings: Settings = Depends(get_settings),
) -> Response:
    try:
        flow = load_oauth_flow(request, settings, DELEGATE_FLOW_COOKIE, state)
        if user is None or user.email != flow.get("by") or not is_bootstrap_admin(user.email, settings):
            raise LoginRejected("許可を始めた人のログインが確かめられません。もう一度お試しください。")
        if error or not code:
            raise LoginRejected("許可が取り消されました。")
        tokens = auth.exchange_code(code, settings.delegate_redirect_uri, flow["verifier"], settings)
        claims = verify_id_token(tokens.get("id_token", ""), nonce=flow["nonce"], settings=settings)
        if claims["email"] != settings.delegate_email:
            raise LoginRejected(f"許可は {settings.delegate_email} のアカウントで行ってください。")
        refresh_token = tokens.get("refresh_token")
        if not refresh_token:
            raise LoginRejected("Google から更新用の鍵を受け取れませんでした。もう一度お試しください。")
        granted = set(str(tokens.get("scope", "")).split())
        missing = [s for s in REQUIRED_API_SCOPES if s not in granted]
        if missing:
            raise LoginRejected("同意画面ですべての項目（スプレッドシート・ドライブ）にチェックを入れてください。")
    except LoginRejected as exc:
        page = message_page("Google の許可ができませんでした", str(exc), 403)
        _clear_cookie(page, DELEGATE_FLOW_COOKIE)
        return page

    save_delegate_token(
        settings.delegate_file,
        account_email=claims["email"],
        refresh_token=refresh_token,
        scopes=" ".join(sorted(granted)),
        granted_by=user.email,
    )
    page = message_page(
        "Google の許可を保存しました",
        f"{claims['email']} の権限でスプレッドシートとドライブを読みます。",
        200,
        flow.get("next") or "/",
        "ポータルへ戻る",
    )
    _clear_cookie(page, DELEGATE_FLOW_COOKIE)
    return page
