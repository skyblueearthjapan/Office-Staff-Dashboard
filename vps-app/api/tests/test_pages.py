"""画面 `/`・manifest・/healthz（ログインの振り分け、カードの描き方、タブ、読み込み失敗のとき）。"""
import re

from conftest import TRIP_URL

USER = "someone@lineworks-local.info"


def cards(html):
    return re.findall(r'<section class="card ([^"]*)" aria-label="([^"]*)"', html)


def test_not_logged_in_redirects_to_login(client):
    resp = client.get("/?x=1")
    assert resp.status_code == 302
    assert resp.headers["location"] == "/auth/login?next=%2F%3Fx%3D1"
    assert resp.headers["cache-control"] == "no-store"


def test_not_logged_in_inside_iframe_shows_top_level_login_button(client):
    resp = client.get("/", headers={"Sec-Fetch-Dest": "iframe"})
    assert resp.status_code == 200
    assert 'target="_top"' in resp.text and "/auth/login?next=%2F" in resp.text


def test_page_renders_all_cards_in_order(client, login_as):
    login_as(USER)
    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.text
    assert "<title>LINEWORKS　社内ポータルサイト</title>" in html
    found = cards(html)
    assert [label for _, label in found] == [
        "作業日報管理",
        "残業・休日出勤申請",
        "休暇届け申請",
        "生産工程ビューア",
        "DOVE-出図図面管理",
        "社長予定",
        "出張管理ボード／会議室予約／車両予約／お弁当予約",
        "STOCKー在庫管理",
        "図面管理アプリ「ズメーン」",
        "cafe Tamu ＆ cafe みゆき",
    ]
    classes = dict((label, cls.split()) for cls, label in found)
    assert classes["作業日報管理"] == ["small", "no-image"]
    assert classes["DOVE-出図図面管理"] == ["small"]
    assert classes["STOCKー在庫管理"] == ["halffull", "no-image"]
    assert classes["図面管理アプリ「ズメーン」"] == ["xwide", "no-image"]
    assert classes["cafe Tamu ＆ cafe みゆき"] == ["full", "no-image"]
    assert classes["出張管理ボード／会議室予約／車両予約／お弁当予約"] == ["embed-card", "tabbed", "superbig"]
    # 出さない行
    for hidden in ("無効の行", "status が OK でない行", "url が空の行"):
        assert hidden not in html


def test_link_targets_match_gas(client, login_as):
    login_as(USER)
    html = client.get("/").text
    # new_tab → _blank、same_tab → _top
    assert re.search(r'href="https://daily-report.lineworks-local.net"\s+target="_blank"', html)
    assert re.search(r'href="https://overtime.lineworks-local.net"\s+target="_top"', html)
    assert re.search(r'href="https://zume-n.com"\s+target="_blank"', html)
    # drive_file_id は api の取り次ぎ。背景は style 属性ではなく <img>（シートの値を CSS に入れない）
    assert '<div class="cardBg"><img src="/icon/1AbCdEfGhIjKlMnOpQrStUvWxYz012345" alt=""></div>' in html
    assert "background-image" not in html
    assert "drive.google.com/thumbnail" not in html
    # フォールバックのアイコンは label の先頭 2 文字
    assert '<span class="iconFallback">作業</span>' in html


def test_tabbed_card_has_tab_bar_and_lazy_iframes(client, login_as):
    login_as(USER)
    html = client.get("/").text
    assert 'class="tabBar" role="tablist"' in html
    tabs = re.findall(r'data-tab-name="([^"]+)"\s+style="--tab-color: ([^;"]+);"', html)
    assert tabs == [("出張管理ボード", "#1e88e5"), ("会議室予約", "#43a047"), ("車両予約", "#fb8c00"),
                    ("お弁当予約", "#e53935")]
    for icon in ("flight", "meeting_room", "directions_car", "restaurant_menu"):
        assert f'<span class="material-symbols-outlined" aria-hidden="true">{icon}</span>' in html
    # 最初のタブの iframe だけ src を付けて描く（JS が無くても出る）。ほかは data-src だけ（押したときに portal.js が入れる）。
    # 親の url の iframe は出さない
    iframes = re.findall(r"<iframe[^>]*>", html)
    assert len(iframes) == 4 and all("data-src=" in f for f in iframes)
    assert ' src="https://inout.lineworks-local.net/"' in iframes[0] and " hidden" not in iframes[0]
    assert all(" src=" not in f and " hidden" in f for f in iframes[1:])
    assert TRIP_URL not in html
    # 別のタブで開くリンクがタブごとにある
    assert html.count(">別のタブで開く</a>") == 4
    assert 'href="https://inout.lineworks-local.net/" target="_blank"' in html
    assert "無効のタブ" not in html
    assert "fonts.googleapis.com/css2?family=Material+Symbols+Outlined" in html
    assert '<script src="/static/portal.js" defer></script>' in html
    # インラインの script は無い（CSP の script-src 'self'）
    assert not re.search(r"<script(?![^>]*\ssrc=)[^>]*>", html)


def test_without_embed_tabs_the_embed_card_is_one_iframe(client, login_as, fake_sheets):
    fake_sheets.raw["EMBED_TABS"] = None
    login_as(USER)
    html = client.get("/").text
    assert "tabBar" not in html and "Material+Symbols" not in html
    iframes = re.findall(r"<iframe[^>]*>", html)
    assert len(iframes) == 1 and f'src="{TRIP_URL}"' in iframes[0]
    assert ("embed-card superbig", "出張管理ボード／会議室予約／車両予約／お弁当予約") in cards(html)


def test_portal_url_button_and_empty_state(client, login_as, fake_sheets):
    fake_sheets.raw["SETTINGS"][1] = ["社内ポータルURL", "https://example.lineworks-local.net/top"]
    fake_sheets.raw["APP_MASTER"] = fake_sheets.raw["APP_MASTER"][:1]
    login_as(USER)
    html = client.get("/").text
    assert 'class="btn" href="https://example.lineworks-local.net/top" target="_blank"' in html
    assert "表示できるアプリがありません" in html


def test_values_are_escaped(client, login_as, fake_sheets):
    fake_sheets.raw["APP_MASTER"][1][4] = '<img src=x onerror=alert(1)>"'
    login_as(USER)
    html = client.get("/").text
    assert "<img src=x" not in html and "&lt;img src=x onerror=alert(1)&gt;&#34;" in html


def test_image_url_with_css_breaking_characters_is_treated_as_no_icon(client, login_as, fake_sheets):
    row = fake_sheets.raw["APP_MASTER"][1]  # 作業日報管理
    row[7], row[8] = "image_url", "https://e.com/a.png');background:url('https://evil.example/x"
    ok = fake_sheets.raw["APP_MASTER"][2]  # 残業・休日出勤申請
    ok[7], ok[8] = "image_url", "https://example.com/icon.png"
    login_as(USER)
    html = client.get("/").text
    assert "evil.example" not in html
    classes = dict((label, c.split()) for c, label in cards(html))
    assert classes["作業日報管理"] == ["small", "no-image"]
    assert '<span class="iconFallback">作業</span>' in html
    assert '<div class="cardBg"><img src="https://example.com/icon.png" alt=""></div>' in html
    assert classes["残業・休日出勤申請"] == ["small"]


def test_card_background_css_keeps_gas_look():
    from pathlib import Path

    css = (Path(__file__).resolve().parents[2] / "web" / "static" / "portal.css")
    if not css.exists():
        import pytest

        pytest.skip("リポジトリの外（イメージの中）では確かめない")
    text = css.read_text(encoding="utf-8")
    rule = re.search(r"\.cardBg > img \{([^}]*)\}", text).group(1)
    for decl in ("position: absolute;", "inset: 0;", "object-fit: cover;", "object-position: center;"):
        assert decl in rule


def test_api_failure_renders_last_good_content_with_note(client, login_as, fake_sheets, clock):
    login_as(USER)
    first = client.get("/").text
    assert "設定の読み込みに失敗" not in first
    fake_sheets.raw["APP_MASTER"][1][4] = "新しい名前"
    fake_sheets.fail = True
    clock.now += 61
    # 期限切れの 1 回目は前の内容をすぐ返し、裏で読み直す（ここで失敗する）
    assert "設定の読み込みに失敗" not in client.get("/").text
    resp = client.get("/")
    assert resp.status_code == 200
    assert "作業日報管理" in resp.text and "新しい名前" not in resp.text
    assert re.search(r"設定の読み込みに失敗（\d{1,2}時\d{1,2}分の内容）", resp.text)
    # 直ったら（裏の読み直しの次の表示から）新しい内容になり、注意書きは消える
    fake_sheets.fail = False
    clock.now += 61
    client.get("/")
    resp = client.get("/")
    assert "新しい名前" in resp.text and "設定の読み込みに失敗" not in resp.text


def test_never_loaded_shows_gas_error_page(client, login_as, fake_sheets):
    fake_sheets.fail = True
    login_as(USER)
    resp = client.get("/")
    assert resp.status_code == 503
    assert "<title>エラー</title>" in resp.text and "エラーが発生しました" in resp.text
    assert "管理者にお問い合わせください。" in resp.text


def test_sheet_is_cached_for_60_seconds(client, login_as, fake_sheets, clock):
    login_as(USER)
    client.get("/")
    client.get("/")
    assert fake_sheets.calls == 1
    clock.now += 59
    client.get("/")
    assert fake_sheets.calls == 1
    clock.now += 2
    client.get("/")
    assert fake_sheets.calls == 2


def test_failed_fetch_is_not_retried_within_60_seconds(client, login_as, fake_sheets, clock):
    login_as(USER)
    client.get("/")
    fake_sheets.fail = True
    clock.now += 61
    client.get("/")
    client.get("/")
    assert fake_sheets.calls == 2


def test_manifest_requires_login_and_uses_title(client, login_as):
    assert client.get("/manifest.webmanifest").status_code == 401
    login_as(USER)
    resp = client.get("/manifest.webmanifest")
    assert resp.status_code == 200
    body = resp.json()
    assert body["name"] == "LINEWORKS　社内ポータルサイト" and body["short_name"] == "社内ポータル"
    assert body["icons"][0]["src"] == "/static/icon.jpg"


def test_healthz_reports_env_and_cache_age(client, login_as, clock):
    resp = client.get("/healthz")
    assert resp.json() == {"ok": True, "env": "staging", "sheet_cache_age_s": None}
    login_as(USER)
    client.get("/")
    clock.now += 12.5
    assert client.get("/healthz").json() == {"ok": True, "env": "staging", "sheet_cache_age_s": 12.5}
