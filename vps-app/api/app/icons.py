"""アイコンの取り次ぎ `GET /icon/<fileId>`（実装仕様 2-2）。

- icon_source=drive_file_id の画像を、委任の権限で Drive から取って返す（GAS 版は Drive のサムネイル URL を
  そのまま画面に出していたが、VPS では利用者のブラウザが Drive の閲覧権を持つとは限らないため）。
- 返すのは、設定のシート（APP_MASTER の表示する行）に載っている ID だけ。何でも取れる中継にしない。
- さらに、取る前に Drive の files.get（fields=parents,mimeType,size）で確かめ、次をすべて満たすものだけを返す。
  シートを書き換えられる人でも、委任アカウントが読める別のファイルを引き出せないようにするため。
  - 親のフォルダが .env の ICON_FOLDER_IDS のどれか（空のときは絞らない。staging だけ許す。config.py）
  - mimeType が image/ で始まる
  - 大きさが 10MB まで（中身はストリームで受け、10MB を超えたところで打ち切る）
- 返せなかったもの（フォルダの外・画像でない・大きすぎる・Drive に無い）は 10 分覚え、その間は Drive に聞かない。
- 返せたものはディスク（/data/icon-cache）に 1 日キャッシュする。
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote

from fastapi import APIRouter, Depends
from fastapi.responses import Response

from app import auth, sheets
from app.config import Settings, get_settings
from app.portal import DRIVE_ID_RE

log = logging.getLogger(__name__)

DRIVE_FILES_URL = "https://www.googleapis.com/drive/v3/files/"
META_FIELDS = "parents,mimeType,size"
CACHE_SECONDS = 86400
NEGATIVE_SECONDS = 600
MAX_BYTES = 10 * 1024 * 1024
TIMEOUT_SECONDS = 5
CHUNK_BYTES = 64 * 1024

router = APIRouter()


class IconFetchError(RuntimeError):
    """Drive から取れなかった（一時的なものとして扱い、覚えない）。"""


class IconRejected(RuntimeError):
    """返してはいけないもの（10 分覚える）。status は返す HTTP の番号。"""

    def __init__(self, status: int, reason: str):
        super().__init__(reason)
        self.status = status


def _session(settings: Settings):
    from google.auth.transport.requests import AuthorizedSession

    from app.google_delegate import get_delegate_credentials

    return AuthorizedSession(get_delegate_credentials(settings))


def fetch_drive_meta(file_id: str, settings: Settings) -> dict[str, Any]:
    """Drive の files.get で、親のフォルダ・種類・大きさだけを取る。"""
    resp = _session(settings).get(
        DRIVE_FILES_URL + quote(file_id, safe=""),
        params={"fields": META_FIELDS, "supportsAllDrives": "true"},
        timeout=TIMEOUT_SECONDS,
    )
    if resp.status_code == 404:
        raise IconRejected(404, "drive files.get: not found")
    if resp.status_code != 200:
        raise IconFetchError(f"drive files.get (meta): HTTP {resp.status_code}")
    return resp.json()


def download_drive_file(file_id: str, settings: Settings, max_bytes: int) -> bytes:
    """Drive からファイルの中身をストリームで取る。max_bytes を超えたら打ち切る。"""
    resp = _session(settings).get(
        DRIVE_FILES_URL + quote(file_id, safe=""),
        params={"alt": "media", "supportsAllDrives": "true"},
        timeout=TIMEOUT_SECONDS,
        stream=True,
    )
    try:
        if resp.status_code != 200:
            raise IconFetchError(f"drive files.get (media): HTTP {resp.status_code}")
        chunks: list[bytes] = []
        total = 0
        for chunk in resp.iter_content(CHUNK_BYTES):
            total += len(chunk)
            if total > max_bytes:
                raise IconRejected(415, f"too large (> {max_bytes} bytes)")
            chunks.append(chunk)
        return b"".join(chunks)
    finally:
        resp.close()


# テストで差し替える
meta_fetcher: Callable[[str, Settings], dict[str, Any]] = fetch_drive_meta
fetcher: Callable[[str, Settings, int], bytes] = download_drive_file
clock: Callable[[], float] = time.monotonic

# 返せなかった ID → (覚えておく期限, 返す HTTP の番号)
_negative: dict[str, tuple[float, int]] = {}
_negative_lock = threading.Lock()


def _negative_status(file_id: str) -> int | None:
    with _negative_lock:
        entry = _negative.get(file_id)
        if entry is None:
            return None
        if clock() >= entry[0]:
            del _negative[file_id]
            return None
        return entry[1]


def _remember_rejected(file_id: str, status: int) -> None:
    with _negative_lock:
        _negative[file_id] = (clock() + NEGATIVE_SECONDS, status)


def _image_type(content_type: str | None) -> str | None:
    value = (content_type or "").split(";", 1)[0].strip().lower()
    return value if value.startswith("image/") else None


def _folder_allowed(parents: Any, settings: Settings) -> bool:
    allowed = settings.icon_folder_id_list
    if not allowed:
        return True  # 空は staging だけ（production は config が起動を止める）
    return isinstance(parents, list) and any(p in allowed for p in parents)


def check_meta(meta: dict[str, Any], settings: Settings) -> str:
    """files.get の結果を確かめ、返してよければ Content-Type を返す。だめなら IconRejected。"""
    if not _folder_allowed(meta.get("parents"), settings):
        raise IconRejected(403, f"outside ICON_FOLDER_IDS (parents={meta.get('parents')})")
    image_type = _image_type(meta.get("mimeType"))
    if image_type is None:
        raise IconRejected(415, f"not an image ({meta.get('mimeType')})")
    try:
        size = int(meta.get("size"))
    except (TypeError, ValueError):
        raise IconRejected(415, "size unknown") from None
    if size > MAX_BYTES:
        raise IconRejected(415, f"too large ({size} bytes)")
    return image_type


def _paths(settings: Settings, file_id: str) -> tuple[Path, Path]:
    base = settings.icon_cache_dir
    return base / f"{file_id}.bin", base / f"{file_id}.json"


def _read_cache(settings: Settings, file_id: str) -> tuple[bytes, str] | None:
    body_path, meta_path = _paths(settings, file_id)
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if time.time() - float(meta["saved_at"]) > CACHE_SECONDS:
            return None
        # ICON_FOLDER_IDS を変えた後は、外れたフォルダの画像をキャッシュからも返さない
        if not _folder_allowed(meta.get("parents"), settings):
            return None
        return body_path.read_bytes(), str(meta["content_type"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _write_cache(settings: Settings, file_id: str, body: bytes, content_type: str, parents: Any) -> None:
    body_path, meta_path = _paths(settings, file_id)
    try:
        body_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = body_path.with_name(body_path.name + ".tmp")
        tmp.write_bytes(body)
        os.replace(tmp, body_path)
        meta_path.write_text(
            json.dumps({"content_type": content_type, "parents": parents if isinstance(parents, list) else [],
                        "saved_at": time.time()}),
            encoding="utf-8",
        )
    except OSError:
        log.warning("icon cache write failed: %s", file_id)


_NO_STORE = {"Cache-Control": "no-store"}


@router.get("/icon/{file_id}", include_in_schema=False)
def icon(
    file_id: str,
    user: auth.CurrentUser | None = Depends(auth.get_optional_user),
    settings: Settings = Depends(get_settings),
) -> Response:
    if user is None:
        return Response(status_code=401, headers=_NO_STORE)
    if not DRIVE_ID_RE.match(file_id):
        return Response(status_code=404)
    # シートに載っている ID か（キャッシュが古ければ裏で読み直す）
    try:
        sheets.cache.get(settings)
    except sheets.SheetUnavailable:
        return Response(status_code=503, headers=_NO_STORE)
    if file_id not in sheets.cache.icon_ids():
        return Response(status_code=404)

    rejected = _negative_status(file_id)
    if rejected is not None:
        return Response(status_code=rejected, headers=_NO_STORE)

    cached = _read_cache(settings, file_id)
    if cached is None:
        try:
            meta = meta_fetcher(file_id, settings)
            image_type = check_meta(meta, settings)
            body = fetcher(file_id, settings, MAX_BYTES)
        except IconRejected as exc:
            log.warning("icon rejected (%s): %s", exc, file_id)
            _remember_rejected(file_id, exc.status)
            return Response(status_code=exc.status, headers=_NO_STORE)
        except Exception:  # noqa: BLE001
            log.exception("icon fetch failed: %s", file_id)
            return Response(status_code=502, headers=_NO_STORE)
        _write_cache(settings, file_id, body, image_type, meta.get("parents"))
        cached = (body, image_type)

    body, content_type = cached
    return Response(
        body,
        media_type=content_type,
        headers={"Cache-Control": "private, max-age=3600"},  # nosniff・CSP は web（nginx）が付ける
    )
