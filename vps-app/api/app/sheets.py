"""設定のスプレッドシートを読む（Sheets API の values.batchGet。委任の権限）と、60 秒のキャッシュ。

- 読むだけ。書き込みの API（values.update・batchUpdate など）は 1 つも使わない。
- まずシートの名前の一覧を取り、ある分だけ batchGet する（EMBED_TABS が無い間も、ほかを読めるように）。
- 読めなかったときは、最後に読めた内容を返し、画面に「設定の読み込みに失敗（〇時〇分の内容）」を出す。
  一度も読めていなければ SheetUnavailable（画面は GAS と同じエラーページ）。
- 失敗した後も 60 秒は読みに行かない（API が止まっている間、開くたびに待たせないため）。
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
TIMEOUT_SECONDS = 20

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
        return result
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


class PortalCache:
    """60 秒のキャッシュ。fetcher・clock はテストで差し替える。"""

    def __init__(self, fetcher: Callable[[Settings], RawSheets] = fetch_sheets,
                 clock: Callable[[], float] = time.time, ttl: float = CACHE_SECONDS):
        self.fetcher = fetcher
        self.clock = clock
        self.ttl = ttl
        self._lock = threading.Lock()
        self._data: portal.PortalData | None = None
        self._fetched_at: float | None = None
        self._last_attempt: float | None = None
        self._last_failed = False

    def reset(self) -> None:
        with self._lock:
            self._data = None
            self._fetched_at = None
            self._last_attempt = None
            self._last_failed = False

    def age_seconds(self) -> float | None:
        """最後に読めてからの秒数（一度も読めていなければ None）。/healthz 用。"""
        if self._fetched_at is None:
            return None
        return round(max(0.0, self.clock() - self._fetched_at), 1)

    def get(self, settings: Settings) -> Snapshot:
        with self._lock:
            now = self.clock()
            # 一度も読めていないときは毎回読みに行く（委任を許可した直後などに、すぐ出せるように）
            if self._data is None or self._last_attempt is None or now - self._last_attempt >= self.ttl:
                self._last_attempt = now
                try:
                    self._data = portal.build_portal(self.fetcher(settings))
                    self._fetched_at = now
                    self._last_failed = False
                except Exception:  # noqa: BLE001 - どんな失敗でも前の内容で描く
                    log.exception("シートの読み込みに失敗")
                    self._last_failed = True
            if self._data is None or self._fetched_at is None:
                raise SheetUnavailable("設定のスプレッドシートを読み込めませんでした。")
            return Snapshot(data=self._data, fetched_at=self._fetched_at, stale=self._last_failed)

    def icon_ids(self) -> frozenset[str]:
        """最後に読めた内容に載っている Drive のファイル ID。"""
        return self._data.iconIds if self._data is not None else frozenset()


cache = PortalCache()
