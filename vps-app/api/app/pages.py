"""画面の入口 `GET /`（GAS の doGet の代わり）と `GET /manifest.webmanifest`。

- ログインが要る（今の `access: DOMAIN` と同じ）。
  - 未ログイン: 普通は `/auth/login?next=<今のパスとクエリ>` へ 302。
  - `Sec-Fetch-Dest: iframe`（埋め込みの中）のときは login_top.html.j2 を 200 で返す。「ログイン」ボタンは
    `target="_top"` で画面全体を移す（iframe の中では Google のログイン画面を出せないため）。
- 設定を一度も読めていなければ、GAS の doGet の catch と同じエラーページ。
- テンプレートは `src/Index.html` を写したもの（templates/index.html.j2）。値は自動でエスケープする。
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote
from zoneinfo import ZoneInfo

import jinja2
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from app import auth, sheets
from app.config import Settings, get_settings

JST = ZoneInfo("Asia/Tokyo")
TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
_env = jinja2.Environment(
    loader=jinja2.FileSystemLoader(str(TEMPLATES_DIR)),
    autoescape=True,
    keep_trailing_newline=True,
)
_NO_STORE = {"Cache-Control": "no-store"}
SHORT_NAME = "社内ポータル"

router = APIRouter()


def render(template: str, status_code: int = 200, **context: Any) -> HTMLResponse:
    html = _env.get_template(template).render(**context)
    return HTMLResponse(html, status_code=status_code, headers=_NO_STORE)


def login_url_for(request: Request) -> str:
    """今のパスとクエリへ戻るログインの URL。"""
    here = request.url.path + (("?" + request.url.query) if request.url.query else "")
    return auth.LOGIN_URL + "?next=" + quote(auth.safe_next(here), safe="")


def format_date_time(d: datetime) -> str:
    """GAS の formatDateTime_（yyyy-MM-dd HH:mm、日本時間）。"""
    return d.astimezone(JST).strftime("%Y-%m-%d %H:%M")


@router.get("/", include_in_schema=False)
def page_entry(
    request: Request,
    user: auth.CurrentUser | None = Depends(auth.get_optional_user),
    settings: Settings = Depends(get_settings),
) -> Response:
    if user is None:
        login_url = login_url_for(request)
        if request.headers.get("sec-fetch-dest", "").lower() == "iframe":
            return render("login_top.html.j2", appTitle=SHORT_NAME, loginUrl=login_url)
        return RedirectResponse(login_url, status_code=302, headers=_NO_STORE)

    try:
        snap = sheets.cache.get(settings)
    except sheets.SheetUnavailable as exc:
        return render("error.html.j2", status_code=503, message=str(exc))

    data = snap.data
    return render(
        "index.html.j2",
        portalUrl=data.portalUrl,
        dashboardTitle=data.dashboardTitle,
        lastUpdated=format_date_time(datetime.now(JST)),
        apps=data.apps,
        hasApps=data.hasApps,
        hasTabs=data.hasTabs,
        staleLabel=snap.fetched_label if snap.stale else "",
    )


@router.get("/manifest.webmanifest", include_in_schema=False)
def manifest(
    user: auth.CurrentUser | None = Depends(auth.get_optional_user),
    settings: Settings = Depends(get_settings),
) -> Response:
    """GAS 版が JS で作っていた manifest（Chrome のインストール用）と同じ中身。"""
    if user is None:
        return Response(status_code=401, headers=_NO_STORE)
    try:
        title = sheets.cache.get(settings).data.dashboardTitle
    except sheets.SheetUnavailable:
        title = SHORT_NAME
    body = {
        "name": title,
        "short_name": SHORT_NAME,
        "start_url": "/",
        "icons": [
            {"src": "/static/icon.jpg", "sizes": "192x192", "type": "image/jpeg"},
            {"src": "/static/icon.jpg", "sizes": "512x512", "type": "image/jpeg"},
        ],
        "display": "standalone",
        "background_color": "#EAF5EE",
        "theme_color": "#3E8E6D",
    }
    return Response(
        json.dumps(body, ensure_ascii=False),
        media_type="application/manifest+json",
        headers=_NO_STORE,
    )
