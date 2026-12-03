"""設定のスプレッドシートを読む（Sheets API の values.batchGet。委任の権限）と、60 秒のキャッシュ。

- 読むだけ。書き込みの API（values.update・batchUpdate など）は 1 つも使わない。
- まずシートの名前の一覧を取り、ある分だけ batchGet する（EMBED_TABS が無い間も、ほかを読めるように）。
- 前に読めた内容があれば、それをすぐ返す。60 秒たっていれば、裏で 1 本だけ読み直す（同時に 2 本は走らせない）。
  利用者を API の応答で待たせるのは、一度も読めていないとき（起動直後の最初の読み込み）だけ。
- API を呼んでいる間はロックを持たない（ロックは中身の読み書きの一瞬だけ）。
- 読めなかったときは、最後に読めた内容を返し、画面に「設定の読み込みに失敗（〇時〇分の内容）」を出す。
  一度も読めていなければ SheetUnavailable（画面は GAS と同じエラーページ）。
- 失敗した後も 60 秒は読みに行かない（API が止まっている間、何度も呼ばないため）。
  ただし一度も読めていない間は、開くたびに読みに行く。
"""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable
from urllib.parse import quote
from zoneinfo import ZoneInfo

from app import portal
from app.config import Settings

log = logging.getLogger(__name__)

JST = ZoneInfo("Asia/Tokyo")
API_BASE = "https://sheets.googleapis.com/v4/spreadsheets"
CACHE_SECONDS = 60
TIMEOUT_SECONDS = 5  # 最初の読み込みだけは利用者を待たせるので短くする

# シート名 → 読む範囲（GAS と同じ: SETTINGS は 200 行の A・B 列、APP_MASTER は 3 行目から、EMBED_TABS は 1 行目から）
RANGES = {
    portal.SHEET_SETTINGS: "A1:B200",
    portal.SHEET_APP_MASTER: f"A{portal.APP_HEADER_ROW}:ZZ",
    portal.SHEET_EMBED_TABS: f"A{portal.TABS_HEADER_ROW}:ZZ",
}

RawSheets = dict[str, "list[list[Any]] | None"]


class SheetUnavailable(RuntimeError):
    """設定を一度も読めていない。"""


def _a1(sheet: str, cells: str) -> str:
    return "'" + sheet.replace("'", "''") + "'!" + cells


def fetch_sheets(settings: Settings) -> RawSheets:
    """委任の権限でシートを読み、{シート名: values（無いシートは None）} を返す。"""
    from google.auth.transport.requests import AuthorizedSession

    from app.google_delegate import get_delegate_credentials

    session = AuthorizedSession(get_delegate_credentials(settings))
    base = f"{API_BASE}/{quote(settings.portal_sheet_id, safe='')}"

    meta = session.get(base, params={"fields": "sheets.properties.title"}, timeout=TIMEOUT_SECONDS)
    if meta.status_code != 200:
        raise RuntimeError(f"spreadsheets.get: HTTP {meta.status_code}")
    titles = {s.get("properties", {}).get("title") for s in meta.json().get("sheets", [])}

    wanted = [name for name in RANGES if name in titles]
    result: RawSheets = {name: None for name in RANGES}
    if not wanted:
        return apply_staging_override(settings, result)
    resp = session.get(
        f"{base}/values:batchGet",
        params=[("ranges", _a1(n, RANGES[n])) for n in wanted]
        + [("valueRenderOption", "UNFORMATTED_VALUE"), ("majorDimension", "ROWS")],
        timeout=TIMEOUT_SECONDS,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"values.batchGet: HTTP {resp.status_code}")
    for name, vr in zip(wanted, resp.json().get("valueRanges", [])):
        result[name] = vr.get("values", [])
    return apply_staging_override(settings, result)


def apply_staging_override(settings: Settings, result: RawSheets) -> RawSheets:
    """ステージングで EMBED_TABS_OVERRIDE があれば、シートの EMBED_TABS の代わりに使う（本番では起動時に断っている）。"""
    rows = settings.embed_tabs_override_rows
    if rows is not None and settings.is_staging:
        result[portal.SHEET_EMBED_TABS] = rows
    return result


@dataclass
class Snapshot:
    data: portal.PortalData
    fetched_at: float  # time.time()
    stale: bool  # 今回の読み込みに失敗し、前の内容を返しているとき True

    @property
    def fetched_label(self) -> str:
        """「〇時〇分」（日本時間）。"""
        t = datetime.fromtimestamp(self.fetched_at, JST)
        return f"{t.hour}時{t.minute}分"


def _start_thread(target: Callable[[], None]) -> None:
    threading.Thread(target=target, name="portal-sheet-refresh", daemon=True).start()


class PortalCache:
    """60 秒のキャッシュ。期限が切れたら前の内容を返しつつ、裏で 1 本だけ読み直す。

    fetcher・clock・spawn（裏で動かす関数。既定は daemon のスレッド）はテストで差し替える。
    """

    def __init__(self, fetcher: Callable[[Settings], RawSheets] = fetch_sheets,
                 clock: Callable[[], float] = time.time, ttl: float = CACHE_SECONDS,
                 spawn: Callable[[Callable[[], None]], None] = _start_thread):
        self.fetcher = fetcher
        self.clock = clock
        self.ttl = ttl
        self.spawn = spawn
        self._lock = threading.Lock()  # 中身の読み書きの間だけ持つ（API を呼ぶ間は持たない）
        self._data: portal.PortalData | None = None
        self._fetched_at: float | None = None
        self._last_attempt: float | None = None
        self._last_failed = False
        self._refreshing = False

    def reset(self) -> None:
        with self._lock:
            self._data = None
            self._fetched_at = None
            self._last_attempt = None
            self._last_failed = False
            self._refreshing = False

    def age_seconds(self) -> float | None:
        """最後に読めてからの秒数（一度も読めていなければ None）。/healthz 用。"""
        if self._fetched_at is None:
            return None
        return round(max(0.0, self.clock() - self._fetched_at), 1)

    def _load(self, settings: Settings) -> bool:
        """API から読み、結果を入れる（ロックの外で呼ぶ）。読めたら True。"""
        try:
            data = portal.build_portal(self.fetcher(settings))
        except Exception:  # noqa: BLE001 - どんな失敗でも前の内容で描く
            log.exception("シートの読み込みに失敗")
            with self._lock:
                self._last_failed = True
            return False
        with self._lock:
            self._data = data
            self._fetched_at = self.clock()
            self._last_failed = False
        return True

    def _refresh_in_background(self, settings: Settings) -> None:
        try:
            self._load(settings)
        finally:
            with self._lock:
                self._refreshing = False

    def get(self, settings: Settings) -> Snapshot:
        start_refresh = False
        with self._lock:
            now = self.clock()
            if self._data is not None and self._fetched_at is not None:
                snap = Snapshot(data=self._data, fetched_at=self._fetched_at, stale=self._last_failed)
                due = self._last_attempt is None or now - self._last_attempt >= self.ttl
                if due and not self._refreshing:
                    self._refreshing = True
                    self._last_attempt = now
                    start_refresh = True
            else:
                snap = None
                self._last_attempt = now
        if snap is not None:
            # 前の内容をすぐ返す。読み直しは裏で（返す内容は読み直しの前のもの）
            if start_refresh:
                try:
                    self.spawn(lambda: self._refresh_in_background(settings))
                except Exception:  # noqa: BLE001 - スレッドを作れなくても前の内容で描く
                    log.exception("シートの読み直しを始められません")
                    with self._lock:
                        self._refreshing = False
            return snap

        # 一度も読めていない: ここだけは利用者を待たせて読む（委任を許可した直後などに、すぐ出せるように）
        self._load(settings)
        with self._lock:
            if self._data is None or self._fetched_at is None:
                raise SheetUnavailable("設定のスプレッドシートを読み込めませんでした。")
            return Snapshot(data=self._data, fetched_at=self._fetched_at, stale=self._last_failed)

    def icon_ids(self) -> frozenset[str]:
        """最後に読めた内容に載っている Drive のファイル ID。"""
        return self._data.iconIds if self._data is not None else frozenset()


cache = PortalCache()
