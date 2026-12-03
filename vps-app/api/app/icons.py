"""アイコンの取り次ぎ `GET /icon/<fileId>`（実装仕様 2-2）。

- icon_source=drive_file_id の画像を、委任の権限で Drive から取って返す（GAS 版は Drive のサムネイル URL を
  そのまま画面に出していたが、VPS では利用者のブラウザが Drive の閲覧権を持つとは限らないため）。
- 返すのは、設定のシート（APP_MASTER の表示する行）に載っている ID だけ。何でも取れる中継にしない。
- 画像（Content-Type が image/）だけを返す。大きさは 10MB まで。
- ディスク（/data/icon-cache）に 1 日キャッシュする。
"""
from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from typing import Callable
from urllib.parse import quote

from fastapi import APIRouter, Depends
from fastapi.responses import Response

from app import auth, sheets
from app.config import Settings, get_settings
from app.portal import DRIVE_ID_RE

log = logging.getLogger(__name__)

DRIVE_FILES_URL = "https://www.googleapis.com/drive/v3/files/"
CACHE_SECONDS = 86400
MAX_BYTES = 10 * 1024 * 1024
TIMEOUT_SECONDS = 20

router = APIRouter()


class IconFetchError(RuntimeError):
    pass


def fetch_drive_file(file_id: str, settings: Settings) -> tuple[bytes, str]:
    """Drive からファイルの中身と Content-Type を取る（委任の権限）。"""
    from google.auth.transport.requests import AuthorizedSession

    from app.google_delegate import get_delegate_credentials

    session = AuthorizedSession(get_delegate_credentials(settings))
    resp = session.get(
        DRIVE_FILES_URL + quote(file_id, safe=""),
        params={"alt": "media", "supportsAllDrives": "true"},
        timeout=TIMEOUT_SECONDS,
    )
    if resp.status_code != 200:
        raise IconFetchError(f"drive files.get: HTTP {resp.status_code}")
    return resp.content, resp.headers.get("Content-Type", "")


# テストで差し替える
fetcher: Callable[[str, Settings], tuple[bytes, str]] = fetch_drive_file


def _paths(settings: Settings, file_id: str) -> tuple[Path, Path]:
    base = settings.icon_cache_dir
    return base / f"{file_id}.bin", base / f"{file_id}.json"


def _read_cache(settings: Settings, file_id: str) -> tuple[bytes, str] | None:
    body_path, meta_path = _paths(settings, file_id)
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if time.time() - float(meta["saved_at"]) > CACHE_SECONDS:
            return None
        return body_path.read_bytes(), str(meta["content_type"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _write_cache(settings: Settings, file_id: str, body: bytes, content_type: str) -> None:
    body_path, meta_path = _paths(settings, file_id)
    try:
        body_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = body_path.with_name(body_path.name + ".tmp")
        tmp.write_bytes(body)
        os.replace(tmp, body_path)
        meta_path.write_text(json.dumps({"content_type": content_type, "saved_at": time.time()}), encoding="utf-8")
    except OSError:
        log.warning("icon cache write failed: %s", file_id)


def _image_type(content_type: str) -> str | None:
    value = (content_type or "").split(";", 1)[0].strip().lower()
    return value if value.startswith("image/") else None


@router.get("/icon/{file_id}", include_in_schema=False)
def icon(
    file_id: str,
    user: auth.CurrentUser | None = Depends(auth.get_optional_user),
    settings: Settings = Depends(get_settings),
) -> Response:
    if user is None:
        return Response(status_code=401, headers={"Cache-Control": "no-store"})
    if not DRIVE_ID_RE.match(file_id):
        return Response(status_code=404)
    # シートに載っている ID か（キャッシュが古ければ読み直す）
    try:
        sheets.cache.get(settings)
    except sheets.SheetUnavailable:
        return Response(status_code=503, headers={"Cache-Control": "no-store"})
    if file_id not in sheets.cache.icon_ids():
        return Response(status_code=404)

    cached = _read_cache(settings, file_id)
    if cached is None:
        try:
            body, content_type = fetcher(file_id, settings)
        except Exception:  # noqa: BLE001
            log.exception("icon fetch failed: %s", file_id)
            return Response(status_code=502, headers={"Cache-Control": "no-store"})
        image_type = _image_type(content_type)
        if image_type is None or len(body) > MAX_BYTES:
            log.warning("icon rejected (type=%s, size=%d): %s", content_type, len(body), file_id)
            return Response(status_code=415, headers={"Cache-Control": "no-store"})
        _write_cache(settings, file_id, body, image_type)
        cached = (body, image_type)

    body, content_type = cached
    return Response(
        body,
        media_type=content_type,
        headers={"Cache-Control": "private, max-age=3600"},  # nosniff・CSP は web（nginx）が付ける
    )
