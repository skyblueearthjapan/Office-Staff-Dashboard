"""アイコンの取り次ぎ `/icon/<fileId>`（シートに載っている ID だけ、画像だけ、1 日キャッシュ）。"""
import json
import time

import pytest

from app import icons

USER = "someone@lineworks-local.info"
LISTED = "1AbCdEfGhIjKlMnOpQrStUvWxYz012345"
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


@pytest.fixture
def drive(monkeypatch):
    holder = {"calls": [], "body": PNG, "type": "image/png"}

    def _fetch(file_id, settings):
        holder["calls"].append(file_id)
        return holder["body"], holder["type"]

    monkeypatch.setattr(icons, "fetcher", _fetch)
    return holder


def test_requires_login(client, drive):
    assert client.get(f"/icon/{LISTED}").status_code == 401
    assert drive["calls"] == []


def test_unlisted_id_is_rejected(client, login_as, drive):
    login_as(USER)
    assert client.get("/icon/1ZzZzZzZzZzZzZzZzZzZzZzZzZzZz99").status_code == 404
    assert client.get("/icon/..%2F..%2Fetc").status_code == 404
    assert drive["calls"] == []


def test_id_of_hidden_row_is_rejected(client, login_as, drive, fake_sheets):
    from conftest import app_row

    fake_sheets.raw["APP_MASTER"].append(app_row(False, 1, "h", "隠れた行", "https://h",
                                                 icon_source="drive_file_id", icon_value="1HiddenHiddenHiddenHidden0000"))
    login_as(USER)
    assert client.get("/icon/1HiddenHiddenHiddenHidden0000").status_code == 404
    assert drive["calls"] == []


def test_listed_id_is_fetched_and_cached_for_a_day(client, login_as, drive, settings, monkeypatch):
    login_as(USER)
    resp = client.get(f"/icon/{LISTED}")
    assert resp.status_code == 200
    assert resp.content == PNG and resp.headers["content-type"] == "image/png"
    assert (settings.icon_cache_dir / f"{LISTED}.bin").read_bytes() == PNG
    assert client.get(f"/icon/{LISTED}").status_code == 200
    assert drive["calls"] == [LISTED]  # 2 回目はディスクから
    # 1 日たったら取り直す
    meta = settings.icon_cache_dir / f"{LISTED}.json"
    meta.write_text(json.dumps({"content_type": "image/png", "saved_at": time.time() - 86401}), encoding="utf-8")
    assert client.get(f"/icon/{LISTED}").status_code == 200
    assert drive["calls"] == [LISTED, LISTED]


def test_non_image_is_not_served(client, login_as, drive, settings):
    drive["body"], drive["type"] = b"<html><script>alert(1)</script>", "text/html"
    login_as(USER)
    assert client.get(f"/icon/{LISTED}").status_code == 415
    assert not (settings.icon_cache_dir / f"{LISTED}.bin").exists()


def test_drive_failure_is_502(client, login_as, monkeypatch):
    def _fail(file_id, settings):
        raise icons.IconFetchError("drive files.get: HTTP 404")

    monkeypatch.setattr(icons, "fetcher", _fail)
    login_as(USER)
    assert client.get(f"/icon/{LISTED}").status_code == 502
