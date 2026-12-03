"""テストの土台。FastAPI を https://testserver で動かし、シートの読み込みは偽物に差し替える。

- `settings` フィクスチャ: テスト用の Settings（APP_ENV=staging。DATA_DIR は一時フォルダ）。`make_settings(**上書き)` で別の値。
- `client` フィクスチャ: TestClient（リダイレクトは追わない）。
- `login_as(email)`: そのメールでログインした状態のクッキーを client に付ける。
- `fake_sheets` フィクスチャ: シートの中身（SAMPLE_RAW の写し）。書き換えると次の読み込みに効く。
  `fake_sheets.fail = True` で読み込みを失敗させる。期限切れの後の読み直しは、その場で（同じスレッドで）走る。
"""
from __future__ import annotations

import copy
import os

PORTAL_SHEET = "1DdhbJuz-zyS_2pKcM8y6Xf2pHofuzwNDgoW9eWcB0yg"
ORIGIN = "https://portal.lineworks-local.net"

# app を import する前に環境変数をそろえる（config は起動時に必須値を確かめる）
TEST_ENV = {
    "APP_ENV": "staging",
    "PUBLIC_ORIGIN": ORIGIN,
    "GOOGLE_OAUTH_CLIENT_ID": "test-client-id.apps.googleusercontent.com",
    "GOOGLE_OAUTH_CLIENT_SECRET": "test-client-secret",
    "SESSION_SECRET": "test-session-secret-0123456789abcdef0123456789",
    "SESSION_MAX_AGE_DAYS": "90",
    "ALLOWED_DOMAIN": "lineworks-local.info",
    "BOOTSTRAP_ADMINS": "owner@lineworks-local.info",
    "DELEGATE_EMAIL": "owner@lineworks-local.info",
    "PORTAL_SHEET_ID": PORTAL_SHEET,
    "FRAME_ANCESTORS": "'self'",
}
for _k, _v in TEST_ENV.items():
    os.environ[_k] = _v

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import google_delegate, sheets  # noqa: E402
from app.auth import create_session  # noqa: E402
from app.config import Settings, get_settings  # noqa: E402
from app.main import create_app  # noqa: E402

TRIP_URL = "https://script.google.com/a/macros/lineworks-local.info/s/AKfycb-trip-container/exec"

# APP_MASTER の見出し（3 行目）。並びは今のシートと違ってよい（名前で列を探す）
APP_HEADERS = ["enabled", "sort", "key", "category", "label", "url", "layout",
               "icon_source", "icon_value", "open_mode", "note", "status"]


def app_row(enabled, sort, key, label, url, layout="small", icon_source="none", icon_value="",
            open_mode="same_tab", note="", status="OK", category=""):
    return [enabled, sort, key, category, label, url, layout, icon_source, icon_value, open_mode, note, status]


# 計画書 2 章の APP_MASTER の表示中の行を元にした見本（UNFORMATTED_VALUE と同じ型: 真偽・数・文字）
SAMPLE_RAW = {
    "SETTINGS": [
        ["ダッシュボード表示名", "LINEWORKS　社内ポータルサイト"],
        ["社内ポータルURL", ""],
        ["既定の開き方", "new_tab"],
    ],
    "APP_MASTER": [
        APP_HEADERS,
        app_row(True, 1, "daily_report", "作業日報管理", "https://daily-report.lineworks-local.net", open_mode="new_tab"),
        app_row(True, 2, "overtime_request", "残業・休日出勤申請", "https://overtime.lineworks-local.net"),
        app_row(True, 3, "leave_request", "休暇届け申請", "https://leave.lineworks-local.net"),
        app_row(True, 5, "production_board", "DOVE-出図図面管理", "https://dove.lineworks-local.net",
                icon_source="drive_file_id", icon_value="1AbCdEfGhIjKlMnOpQrStUvWxYz012345"),
        app_row(True, 6, "ceo_schedule", "社長予定", "https://script.google.com/a/macros/x/s/AKfycb-ceo/exec"),
        app_row(True, 7, "business_trip", "出張管理ボード／会議室予約／車両予約／お弁当予約", TRIP_URL,
                layout="superbig", open_mode="embed"),
        app_row(True, 8, "Stock Viewer", "STOCKー在庫管理", "https://zaiko.lineworks-local.net", layout="halffull"),
        app_row(True, 15, "ズメーン", "図面管理アプリ「ズメーン」", "https://zume-n.com", layout="xwide", open_mode="new_tab"),
        app_row(True, 4, "Production-Schedule-Viewer", "生産工程ビューア", "https://psv.lineworks-local.net"),
        app_row(True, 150, "cafetamu", "cafe Tamu ＆ cafe みゆき", "https://script.google.com/a/macros/x/s/AKfycb-cafe/exec",
                layout="full"),
        # 出さない行
        app_row(False, 9, "disabled", "無効の行", "https://disabled.example.com"),
        app_row(True, 10, "ng", "status が OK でない行", "https://ng.example.com", status="NG"),
        app_row(True, 170, "", "", "", status="OK"),
        app_row(True, 11, "nourl", "url が空の行", ""),
    ],
    "EMBED_TABS": [
        ["enabled", "parent_key", "sort", "label", "icon", "color", "url", "status"],
        [True, "business_trip", 1, "出張管理ボード", "flight", "#1e88e5", "https://inout.lineworks-local.net/", "OK"],
        [True, "business_trip", 2, "会議室予約", "meeting_room", "#43a047", "https://rooms.lineworks-local.net/", "OK"],
        [True, "business_trip", 3, "車両予約", "directions_car", "#fb8c00", "https://car.lineworks-local.net/", "OK"],
        [True, "business_trip", 4, "お弁当予約", "restaurant_menu", "#e53935", "https://bento.lineworks-local.net/", "OK"],
        [False, "business_trip", 5, "無効のタブ", "block", "#000000", "https://off.lineworks-local.net/", "OK"],
    ],
}


def make_settings(**overrides) -> Settings:
    values = {k.lower(): v for k, v in TEST_ENV.items()}
    values.update(overrides)
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]


@pytest.fixture
def settings(tmp_path) -> Settings:
    return make_settings(data_dir=str(tmp_path / "data"))


class FakeSheets:
    def __init__(self):
        self.raw = copy.deepcopy(SAMPLE_RAW)
        self.fail = False
        self.calls = 0

    def __call__(self, settings):
        self.calls += 1
        if self.fail:
            raise RuntimeError("Sheets API: HTTP 503")
        return copy.deepcopy(self.raw)


class Clock:
    def __init__(self, start: float = 1_800_000_000.0):
        self.now = start

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture(autouse=True)
def fake_sheets(monkeypatch, clock):
    """シートの読み込みを偽物にする（本物の API には行かない）。キャッシュはテストごとに空。"""
    fake = FakeSheets()
    # 裏の読み直しはその場で走らせる（テストの結果を決まったものにする。本物はスレッド）
    monkeypatch.setattr(sheets, "cache", sheets.PortalCache(fetcher=fake, clock=clock, spawn=lambda fn: fn()))
    google_delegate._creds_cache.clear()
    return fake


@pytest.fixture
def app(settings):
    application = create_app()
    application.dependency_overrides[get_settings] = lambda: settings
    return application


@pytest.fixture
def client(app) -> TestClient:
    return TestClient(app, base_url="https://testserver", follow_redirects=False)


def login(client: TestClient, email: str, settings: Settings | None = None) -> None:
    """email でログインしたセッションのクッキーを client に付ける。"""
    from fastapi.responses import Response

    response = Response()
    create_session(response, email, settings or make_settings())
    for header in response.headers.getlist("set-cookie"):
        name, _, rest = header.partition("=")
        client.cookies.set(name, rest.split(";", 1)[0])


@pytest.fixture
def login_as(client, settings):
    """login_as('someone@lineworks-local.info') でその人としてログインする。"""
    return lambda email: login(client, email, settings)
