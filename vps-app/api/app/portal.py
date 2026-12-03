"""シートの行 → 画面に出すデータ（`src/Code.gs` の loadSettings_・loadApps_・buildIconUrl_ と同じ結果にする）。

入力は Sheets API（valueRenderOption=UNFORMATTED_VALUE）の values（行の配列。行末の空のセルは省かれている）。
GAS の getValues と同じ型（文字・数・真偽）で来るので、JS の `(v || "").toString()` と `Number(v)` の
振る舞いをそのまま写す（js_str・js_number）。

足したもの（実装仕様 2-1）: EMBED_TABS（1 行目が見出し、2 行目から）。列は enabled・parent_key・sort・
label・icon・color・url・status。表示条件は APP_MASTER と同じ。
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any

SHEET_SETTINGS = "SETTINGS"
SHEET_APP_MASTER = "APP_MASTER"
SHEET_EMBED_TABS = "EMBED_TABS"
APP_HEADER_ROW = 3  # 1 から数える（GAS と同じ）
APP_DATA_START_ROW = 4
TABS_HEADER_ROW = 1
TABS_DATA_START_ROW = 2

SETTINGS_KEYS = {
    "DASHBOARD_TITLE": "ダッシュボード表示名",
    "PORTAL_URL": "社内ポータルURL",
    "DEFAULT_OPEN_MODE": "既定の開き方",
}
DEFAULT_TITLE = "社内ダッシュボード"
OPEN_MODE_NEW_TAB = "new_tab"
LAYOUTS = ("small", "wide", "xwide", "tall", "full", "halffull", "big", "superbig")
APP_COLUMNS = (
    "enabled", "sort", "key", "category", "label", "url", "layout",
    "icon_source", "icon_value", "open_mode", "note", "status",
)
TAB_COLUMNS = ("enabled", "parent_key", "sort", "label", "icon", "color", "url", "status")

# Drive のファイル ID の形（/icon/<id> に使う。ほかの文字は通さない）
DRIVE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{10,200}$")
# タブの帯の色（style 属性に入れるので、色の形だけ通す）
_COLOR_RE = re.compile(r"^(?:#[0-9A-Fa-f]{3,8}|[A-Za-z]{3,20})$")
# icon_source=image_url の値（https:// で、引用符・括弧・バックスラッシュ・空白・<>・制御文字を含まない）
_IMAGE_URL_RE = re.compile(r"https://[^\s'\"()\\<>\x00-\x1f\x7f]+")
# Material Symbols の名前
_ICON_NAME_RE = re.compile(r"^[a-z0-9_]{1,60}$")
DEFAULT_TAB_COLOR = "#6FBF8E"


# ===== JS の型変換を写す =====


def _js_number_to_str(n: float) -> str:
    """JS の数の toString（1.0 は "1"）。"""
    if isinstance(n, int):
        return str(n)
    if math.isnan(n):
        return "NaN"
    if math.isinf(n):
        return "Infinity" if n > 0 else "-Infinity"
    if n == int(n) and abs(n) < 1e21:
        return str(int(n))
    return repr(n)


def js_str(v: Any) -> str:
    """JS の `(v || "").toString()`。偽（空・0・false・null）は ""。"""
    if v is None or v is False:
        return ""
    if v is True:
        return "true"
    if isinstance(v, (int, float)):
        if v == 0 or v != v:  # 0 と NaN は偽
            return ""
        return _js_number_to_str(v)
    return str(v)


def js_number(v: Any, fallback: float) -> float:
    """GAS の toNumber_: `Number(v)` が有限ならその値、違えば fallback。空のセルは 0 になる（GAS と同じ）。"""
    if v is None:
        n: float = 0.0
    elif isinstance(v, bool):
        n = 1.0 if v else 0.0
    elif isinstance(v, (int, float)):
        n = float(v)
    else:
        text = str(v).strip()
        if text == "":
            n = 0.0
        else:
            try:
                if re.fullmatch(r"0[xX][0-9a-fA-F]+", text):
                    n = float(int(text, 16))
                elif re.fullmatch(r"[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?", text):
                    n = float(text)
                else:
                    n = float("nan")
            except ValueError:
                n = float("nan")
    return n if math.isfinite(n) else fallback


def normalize_bool(v: Any) -> bool:
    s = js_str(v).strip().lower()
    return s in ("true", "1", "yes", "y")


def _cell(row: list[Any], index: int) -> Any:
    """API は行末の空のセルを省くので、無い列は空のセルとして読む。"""
    return row[index] if 0 <= index < len(row) else ""


# ===== データ =====


@dataclass
class EmbedTab:
    sort: float
    label: str
    icon: str
    color: str
    url: str


@dataclass
class App:
    sort: float
    key: str
    category: str
    label: str
    url: str
    layout: str
    iconSource: str
    iconValue: str
    openMode: str
    note: str
    iconUrl: str = ""
    tabs: list[EmbedTab] = field(default_factory=list)


@dataclass
class PortalData:
    dashboardTitle: str
    portalUrl: str
    defaultOpenMode: str
    apps: list[App]
    # /icon/<id> で返してよい Drive のファイル ID（画面に出す行に載っているものだけ）
    iconIds: frozenset[str]

    @property
    def hasApps(self) -> bool:
        return len(self.apps) > 0

    @property
    def hasTabs(self) -> bool:
        return any(a.tabs for a in self.apps)


# ===== SETTINGS =====


def load_settings(rows: list[list[Any]] | None) -> dict[str, Any]:
    """GAS の loadSettings_。シートが無い・空なら既定値。A 列=項目名、B 列=値、200 行まで。"""
    if not rows:
        return {"dashboardTitle": DEFAULT_TITLE, "portalUrl": "", "defaultOpenMode": OPEN_MODE_NEW_TAB, "raw": {}}
    mapping: dict[str, str] = {}
    for row in rows[:200]:
        key = js_str(_cell(row, 0)).strip()
        val = js_str(_cell(row, 1)).strip()
        if key:
            mapping[key] = val
    return {
        "dashboardTitle": mapping.get(SETTINGS_KEYS["DASHBOARD_TITLE"]) or DEFAULT_TITLE,
        "portalUrl": mapping.get(SETTINGS_KEYS["PORTAL_URL"]) or "",
        "defaultOpenMode": mapping.get(SETTINGS_KEYS["DEFAULT_OPEN_MODE"]) or OPEN_MODE_NEW_TAB,
        "raw": mapping,
    }


# ===== APP_MASTER =====


def _headers(row: list[Any]) -> list[str]:
    return [js_str(h).strip().lower() for h in row]


def index_columns(headers: list[str]) -> dict[str, int]:
    """GAS の indexColumns_。見つからない列は 0 番目の列を指す（GAS と同じ振る舞いを残す）。"""
    return {name: (headers.index(name) if name in headers else 0) for name in APP_COLUMNS}


def build_icon_url(icon_source: str, icon_value: str) -> str:
    """GAS の buildIconUrl_。drive_file_id は Drive のサムネイルの代わりに /icon/<id>（api が取り次ぐ。実装仕様 2-2）。"""
    if not icon_source or icon_source == "none":
        return ""
    if icon_source == "image_url":
        # https:// だけ。引用符・括弧・バックスラッシュ・空白・制御文字を含むものはアイコンなし（CSS・HTML に混ぜられないように）
        return icon_value if _IMAGE_URL_RE.fullmatch(icon_value or "") else ""
    if icon_source == "drive_file_id":
        if not icon_value or not DRIVE_ID_RE.match(icon_value):
            return ""
        return "/icon/" + icon_value
    return ""


def load_apps(rows: list[list[Any]] | None, default_open_mode: str) -> list[App]:
    """GAS の loadApps_。rows は 3 行目（見出し）から下。enabled=TRUE かつ status=OK、label と url がある行を sort 昇順。"""
    if not rows:
        return []
    data_start = APP_DATA_START_ROW - APP_HEADER_ROW  # rows[0] が見出し（3 行目）
    headers = _headers(rows[0])
    if not headers:
        return []
    col = index_columns(headers)

    def text(row: list[Any], name: str) -> str:
        return js_str(_cell(row, col[name])).strip()

    apps: list[App] = []
    for row in rows[data_start:]:
        if not normalize_bool(_cell(row, col["enabled"])):
            continue
        if text(row, "status") != "OK":
            continue
        layout = (js_str(_cell(row, col["layout"])) or "small").strip().lower()
        app = App(
            sort=js_number(_cell(row, col["sort"]), 9999),
            key=text(row, "key"),
            category=text(row, "category"),
            label=text(row, "label"),
            url=text(row, "url"),
            layout=layout if layout in LAYOUTS else "small",
            iconSource=text(row, "icon_source").lower(),
            iconValue=text(row, "icon_value"),
            openMode=text(row, "open_mode") or default_open_mode,
            note=text(row, "note"),
        )
        app.iconUrl = build_icon_url(app.iconSource, app.iconValue)
        if not app.label or not app.url:
            continue
        apps.append(app)
    apps.sort(key=lambda a: a.sort)  # 同じ sort はシートの順のまま（JS の sort も安定）
    return apps


# ===== EMBED_TABS =====


def load_tabs(rows: list[list[Any]] | None) -> dict[str, list[EmbedTab]]:
    """EMBED_TABS → {parent_key: [タブ（sort 昇順）]}。無い列は空として読む。"""
    if not rows:
        return {}
    headers = _headers(rows[TABS_HEADER_ROW - 1])
    col = {name: (headers.index(name) if name in headers else -1) for name in TAB_COLUMNS}

    def text(row: list[Any], name: str) -> str:
        return js_str(_cell(row, col[name])).strip()

    result: dict[str, list[EmbedTab]] = {}
    for row in rows[TABS_DATA_START_ROW - 1:]:
        if not normalize_bool(_cell(row, col["enabled"])):
            continue
        if text(row, "status") != "OK":
            continue
        parent = text(row, "parent_key")
        label = text(row, "label")
        url = text(row, "url")
        if not parent or not label or not url:
            continue
        icon = text(row, "icon")
        color = text(row, "color")
        result.setdefault(parent, []).append(
            EmbedTab(
                sort=js_number(_cell(row, col["sort"]), 9999),
                label=label,
                icon=icon if _ICON_NAME_RE.match(icon) else "",
                color=color if _COLOR_RE.match(color) else DEFAULT_TAB_COLOR,
                url=url,
            )
        )
    for tabs in result.values():
        tabs.sort(key=lambda t: t.sort)
    return result


# ===== まとめ =====


def build_portal(raw: dict[str, list[list[Any]] | None]) -> PortalData:
    """シート名 → values（シートが無ければ None）から、画面のデータを作る。"""
    settings = load_settings(raw.get(SHEET_SETTINGS))
    apps = load_apps(raw.get(SHEET_APP_MASTER), settings["defaultOpenMode"])
    tabs = load_tabs(raw.get(SHEET_EMBED_TABS))
    for app in apps:
        # open_mode=embed の行で、その key を parent_key に持つタブがあればタブ付きで描く
        if app.openMode == "embed" and app.key:
            app.tabs = tabs.get(app.key, [])
    icon_ids = frozenset(a.iconValue for a in apps if a.iconUrl.startswith("/icon/"))
    return PortalData(
        dashboardTitle=settings["dashboardTitle"],
        portalUrl=settings["portalUrl"],
        defaultOpenMode=settings["defaultOpenMode"],
        apps=apps,
        iconIds=icon_ids,
    )
