"""シートの行の絞り込み・並び・正規化（src/Code.gs と同じ結果になること）。"""
import copy

import pytest

from app import portal
from conftest import APP_HEADERS, SAMPLE_RAW, app_row


def labels(apps):
    return [a.label for a in apps]


def test_filter_and_sort_match_gas():
    data = portal.build_portal(copy.deepcopy(SAMPLE_RAW))
    assert labels(data.apps) == [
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
    assert data.dashboardTitle == "LINEWORKS　社内ポータルサイト"
    assert data.portalUrl == ""


def test_same_sort_keeps_sheet_order_and_empty_sort_is_zero():
    rows = [
        APP_HEADERS,
        app_row(True, 5, "a", "A", "https://a"),
        app_row(True, 5, "b", "B", "https://b"),
        app_row(True, "", "c", "C（sort が空＝Number('') は 0）", "https://c"),
        app_row(True, "abc", "d", "D（数でない＝9999）", "https://d"),
        app_row(True, " 3 ", "e", "E（前後の空白は数になる）", "https://e"),
    ]
    apps = portal.load_apps(rows, "new_tab")
    assert [a.key for a in apps] == ["c", "e", "a", "b", "d"]
    assert [a.sort for a in apps] == [0, 3, 5, 5, 9999]


@pytest.mark.parametrize(
    "enabled,shown",
    [(True, True), ("TRUE", True), ("true", True), ("1", True), (1, True), ("yes", True), ("Y", True),
     (False, False), ("FALSE", False), ("", False), (0, False), ("no", False), (None, False)],
)
def test_enabled_values(enabled, shown):
    rows = [APP_HEADERS, app_row(enabled, 1, "k", "L", "https://u")]
    assert bool(portal.load_apps(rows, "new_tab")) is shown


@pytest.mark.parametrize("status,shown", [("OK", True), (" OK ", True), ("ok", False), ("", False), ("NG", False)])
def test_status_must_be_ok(status, shown):
    rows = [APP_HEADERS, app_row(True, 1, "k", "L", "https://u", status=status)]
    assert bool(portal.load_apps(rows, "new_tab")) is shown


@pytest.mark.parametrize(
    "layout,expected",
    [("small", "small"), ("WIDE", "wide"), (" xwide ", "xwide"), ("tall", "tall"), ("full", "full"),
     ("halffull", "halffull"), ("big", "big"), ("superbig", "superbig"), ("", "small"), ("huge", "small"),
     (None, "small")],
)
def test_layout_normalisation(layout, expected):
    rows = [APP_HEADERS, app_row(True, 1, "k", "L", "https://u", layout=layout)]
    assert portal.load_apps(rows, "new_tab")[0].layout == expected


def test_open_mode_falls_back_to_settings_default():
    rows = [APP_HEADERS, app_row(True, 1, "k", "L", "https://u", open_mode="")]
    assert portal.load_apps(rows, "same_tab")[0].openMode == "same_tab"
    data = portal.build_portal({"SETTINGS": None, "APP_MASTER": rows, "EMBED_TABS": None})
    assert data.apps[0].openMode == "new_tab"  # SETTINGS が無いときの既定


@pytest.mark.parametrize(
    "source,value,expected",
    [
        ("drive_file_id", "1AbCdEfGhIjKlMnOpQrStUvWxYz012345", "/icon/1AbCdEfGhIjKlMnOpQrStUvWxYz012345"),
        ("DRIVE_FILE_ID", "1AbCdEfGhIjKlMnOpQrStUvWxYz012345", "/icon/1AbCdEfGhIjKlMnOpQrStUvWxYz012345"),
        ("drive_file_id", "", ""),
        ("drive_file_id", "../etc/passwd", ""),
        ("image_url", "https://example.com/a.png", "https://example.com/a.png"),
        ("image_url", "", ""),
        # CSS・HTML に混ぜられる文字を含む値はアイコンなし（image_url の検査）
        ("image_url", "http://example.com/a.png", ""),
        ("image_url", "javascript:alert(1)", ""),
        ("image_url", "https://e.com/a.png');background:url('https://evil", ""),
        ("image_url", 'https://e.com/a.png"onerror=x', ""),
        ("image_url", "https://e.com/a(1).png", ""),
        ("image_url", "https://e.com/a\\.png", ""),
        ("image_url", "https://e.com/a b.png", ""),
        ("image_url", "https://e.com/a\n.png", ""),
        ("image_url", "https://e.com/a　.png", ""),
        ("image_url", "https://e.com/<a>.png", ""),
        ("image_url", "https://", ""),
        ("image_url", "https://example.com/img/a.png?w=200&h=100#x", "https://example.com/img/a.png?w=200&h=100#x"),
        ("none", "x", ""),
        ("", "x", ""),
        ("other", "x", ""),
    ],
)
def test_icon_url_rules(source, value, expected):
    rows = [APP_HEADERS, app_row(True, 1, "k", "L", "https://u", icon_source=source, icon_value=value)]
    assert portal.load_apps(rows, "new_tab")[0].iconUrl == expected


def test_icon_ids_are_only_from_shown_rows():
    raw = copy.deepcopy(SAMPLE_RAW)
    raw["APP_MASTER"].append(app_row(False, 1, "hidden", "隠れた行", "https://h",
                                     icon_source="drive_file_id", icon_value="1HiddenHiddenHiddenHidden0000"))
    data = portal.build_portal(raw)
    assert data.iconIds == frozenset({"1AbCdEfGhIjKlMnOpQrStUvWxYz012345"})


def test_short_rows_and_column_order_by_header_name():
    # API は行末の空のセルを省く。列の並びが違っても見出しの名前で探す
    headers = ["label", "url", "enabled", "status", "sort", "key", "category", "layout",
               "icon_source", "icon_value", "open_mode", "note"]
    rows = [headers, ["名前", "https://u", True, "OK", 2]]
    apps = portal.load_apps(rows, "new_tab")
    assert len(apps) == 1
    a = apps[0]
    assert (a.label, a.url, a.sort, a.layout, a.openMode, a.note, a.iconUrl) == ("名前", "https://u", 2, "small", "new_tab", "", "")


def test_numbers_are_stringified_like_js():
    rows = [APP_HEADERS, app_row(True, 1.0, 12, "100", "https://u", note=1.5)]
    a = portal.load_apps(rows, "new_tab")[0]
    assert (a.key, a.label, a.note) == ("12", "100", "1.5")


def test_missing_column_reads_first_column_like_gas():
    # GAS の indexColumns_ は見つからない列に 0 番目の列を使う（そのまま写す）
    headers = ["enabled", "sort", "key", "label", "url", "status"]
    rows = [headers, [True, 1, "k", "L", "https://u", "OK"]]
    a = portal.load_apps(rows, "same_tab")[0]
    assert a.layout == "small"  # "true" は大きさの名前でないので small
    assert a.note == "true" and a.category == "true"


def test_empty_or_missing_app_master():
    assert portal.load_apps(None, "new_tab") == []
    assert portal.load_apps([], "new_tab") == []
    assert portal.load_apps([APP_HEADERS], "new_tab") == []
    data = portal.build_portal({"SETTINGS": None, "APP_MASTER": None, "EMBED_TABS": None})
    assert data.apps == [] and not data.hasApps
    assert data.dashboardTitle == "社内ダッシュボード"


def test_settings_reads_a_and_b_columns():
    s = portal.load_settings([["ダッシュボード表示名", " 見出し "], ["社内ポータルURL", "https://p"], [], ["既定の開き方"]])
    assert s["dashboardTitle"] == "見出し" and s["portalUrl"] == "https://p" and s["defaultOpenMode"] == "new_tab"


# ===== EMBED_TABS =====


def test_tabs_attach_to_embed_parent_in_sort_order():
    raw = copy.deepcopy(SAMPLE_RAW)
    raw["EMBED_TABS"][1:5] = list(reversed(raw["EMBED_TABS"][1:5]))  # シートの順を逆にしても sort で並ぶ
    data = portal.build_portal(raw)
    trip = next(a for a in data.apps if a.key == "business_trip")
    assert [t.label for t in trip.tabs] == ["出張管理ボード", "会議室予約", "車両予約", "お弁当予約"]
    assert [t.icon for t in trip.tabs] == ["flight", "meeting_room", "directions_car", "restaurant_menu"]
    assert trip.tabs[0].color == "#1e88e5"
    assert data.hasTabs
    # embed でないカードにはタブを付けない
    assert all(not a.tabs for a in data.apps if a.key != "business_trip")


def test_tabs_only_for_embed_rows():
    raw = copy.deepcopy(SAMPLE_RAW)
    raw["EMBED_TABS"].append([True, "daily_report", 1, "日報タブ", "edit", "#123456", "https://x", "OK"])
    data = portal.build_portal(raw)
    daily = next(a for a in data.apps if a.key == "daily_report")
    assert daily.openMode == "new_tab" and daily.tabs == []


def test_no_embed_tabs_sheet_means_single_iframe():
    raw = copy.deepcopy(SAMPLE_RAW)
    raw["EMBED_TABS"] = None
    data = portal.build_portal(raw)
    trip = next(a for a in data.apps if a.key == "business_trip")
    assert trip.tabs == [] and not data.hasTabs


@pytest.mark.parametrize(
    "row,shown",
    [
        ([True, "p", 1, "L", "flight", "#fff", "https://u", "OK"], True),
        ([False, "p", 1, "L", "flight", "#fff", "https://u", "OK"], False),
        ([True, "p", 1, "L", "flight", "#fff", "https://u", "NG"], False),
        ([True, "p", 1, "", "flight", "#fff", "https://u", "OK"], False),
        ([True, "p", 1, "L", "flight", "#fff", "", "OK"], False),
        ([True, "", 1, "L", "flight", "#fff", "https://u", "OK"], False),
    ],
)
def test_tab_filter(row, shown):
    rows = [["enabled", "parent_key", "sort", "label", "icon", "color", "url", "status"], row]
    assert bool(portal.load_tabs(rows).get("p")) is shown


def test_tab_color_and_icon_are_sanitised():
    rows = [
        ["enabled", "parent_key", "sort", "label", "icon", "color", "url", "status"],
        [True, "p", 1, "A", "flight", "red; background:url(x)", "https://u", "OK"],
        [True, "p", 2, "B", "<script>", "#1E88E5", "https://u", "OK"],
        [True, "p", 3, "C"],  # 行末の列が無い → status が空で出さない
    ]
    tabs = portal.load_tabs(rows)["p"]
    assert [(t.label, t.icon, t.color) for t in tabs] == [("A", "flight", portal.DEFAULT_TAB_COLOR), ("B", "", "#1E88E5")]


@pytest.mark.parametrize(
    "value,expected",
    [(None, ""), ("", ""), (0, ""), (0.0, ""), (False, ""), (True, "true"), (1, "1"), (1.0, "1"), (2.5, "2.5"), ("a", "a")],
)
def test_js_str(value, expected):
    assert portal.js_str(value) == expected


@pytest.mark.parametrize(
    "value,expected",
    [(None, 0), ("", 0), ("  ", 0), (True, 1), (False, 0), (7, 7), ("7", 7), ("1e2", 100), ("0x10", 16),
     ("abc", 9999), ("Infinity", 9999), (float("inf"), 9999), ("1,000", 9999)],
)
def test_js_number(value, expected):
    assert portal.js_number(value, 9999) == expected
