"""アイコンの取り次ぎ `/icon/<fileId>`（シートに載っている ID だけ、許したフォルダの画像だけ、10MB まで、1 日キャッシュ）。"""
import json
import time

import pytest

from app import icons
from conftest import make_settings

USER = "someone@lineworks-local.info"
LISTED = "1AbCdEfGhIjKlMnOpQrStUvWxYz012345"
FOLDER = "1IconFolderIconFolderIconFolder00"
OTHER_FOLDER = "1OtherFolderOtherFolderOtherFold"
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


@pytest.fixture
def settings(tmp_path):
    return make_settings(data_dir=str(tmp_path / "data"), icon_folder_ids=FOLDER)


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def drive(monkeypatch):
    """Drive の files.get（メタデータ）と中身の取得を偽物にする。"""
    holder = {
        "meta_calls": [], "calls": [], "body": PNG,
        "meta": {"parents": [FOLDER], "mimeType": "image/png", "size": str(len(PNG))},
        "clock": FakeClock(),
    }

    def _meta(file_id, settings):
        holder["meta_calls"].append(file_id)
        return dict(holder["meta"])

    def _fetch(file_id, settings, max_bytes):
        holder["calls"].append(file_id)
        assert max_bytes == icons.MAX_BYTES
        return holder["body"]

    monkeypatch.setattr(icons, "meta_fetcher", _meta)
    monkeypatch.setattr(icons, "fetcher", _fetch)
    monkeypatch.setattr(icons, "clock", holder["clock"])
    monkeypatch.setattr(icons, "_negative", {})
    return holder


def test_requires_login(client, drive):
    assert client.get(f"/icon/{LISTED}").status_code == 401
    assert drive["calls"] == [] and drive["meta_calls"] == []


def test_unlisted_id_is_rejected(client, login_as, drive):
    login_as(USER)
    assert client.get("/icon/1ZzZzZzZzZzZzZzZzZzZzZzZzZzZz99").status_code == 404
    assert client.get("/icon/..%2F..%2Fetc").status_code == 404
    assert drive["calls"] == [] and drive["meta_calls"] == []


def test_id_of_hidden_row_is_rejected(client, login_as, drive, fake_sheets):
    from conftest import app_row

    fake_sheets.raw["APP_MASTER"].append(app_row(False, 1, "h", "隠れた行", "https://h",
                                                 icon_source="drive_file_id", icon_value="1HiddenHiddenHiddenHidden0000"))
    login_as(USER)
    assert client.get("/icon/1HiddenHiddenHiddenHidden0000").status_code == 404
    assert drive["calls"] == []


def test_listed_id_is_fetched_and_cached_for_a_day(client, login_as, drive, settings):
    login_as(USER)
    resp = client.get(f"/icon/{LISTED}")
    assert resp.status_code == 200
    assert resp.content == PNG and resp.headers["content-type"] == "image/png"
    assert (settings.icon_cache_dir / f"{LISTED}.bin").read_bytes() == PNG
    assert client.get(f"/icon/{LISTED}").status_code == 200
    assert drive["calls"] == [LISTED] and drive["meta_calls"] == [LISTED]  # 2 回目はディスクから
    # 1 日たったら取り直す
    meta = settings.icon_cache_dir / f"{LISTED}.json"
    meta.write_text(json.dumps({"content_type": "image/png", "parents": [FOLDER], "saved_at": time.time() - 86401}),
                    encoding="utf-8")
    assert client.get(f"/icon/{LISTED}").status_code == 200
    assert drive["calls"] == [LISTED, LISTED]


def test_file_outside_allowed_folders_is_not_downloaded(client, login_as, drive, settings):
    drive["meta"]["parents"] = [OTHER_FOLDER]
    login_as(USER)
    assert client.get(f"/icon/{LISTED}").status_code == 403
    assert drive["calls"] == []  # 中身は取りに行かない
    assert not (settings.icon_cache_dir / f"{LISTED}.bin").exists()


def test_file_with_no_parents_is_rejected(client, login_as, drive):
    drive["meta"].pop("parents")
    login_as(USER)
    assert client.get(f"/icon/{LISTED}").status_code == 403
    assert drive["calls"] == []


def test_non_image_is_not_served(client, login_as, drive, settings):
    drive["meta"]["mimeType"] = "text/html"
    login_as(USER)
    assert client.get(f"/icon/{LISTED}").status_code == 415
    assert drive["calls"] == []
    assert not (settings.icon_cache_dir / f"{LISTED}.bin").exists()


@pytest.mark.parametrize("size", [str(icons.MAX_BYTES + 1), None, "abc"])
def test_too_large_or_unknown_size_is_not_downloaded(client, login_as, drive, size):
    drive["meta"]["size"] = size
    login_as(USER)
    assert client.get(f"/icon/{LISTED}").status_code == 415
    assert drive["calls"] == []


def test_exactly_10mb_is_allowed(client, login_as, drive):
    drive["meta"]["size"] = str(icons.MAX_BYTES)
    login_as(USER)
    assert client.get(f"/icon/{LISTED}").status_code == 200


def test_rejection_is_remembered_for_10_minutes(client, login_as, drive):
    drive["meta"]["parents"] = [OTHER_FOLDER]
    login_as(USER)
    assert client.get(f"/icon/{LISTED}").status_code == 403
    drive["clock"].now += 599
    assert client.get(f"/icon/{LISTED}").status_code == 403
    assert drive["meta_calls"] == [LISTED]  # 10 分の間は Drive に聞かない
    drive["meta"]["parents"] = [FOLDER]  # フォルダへ移した
    drive["clock"].now += 2
    assert client.get(f"/icon/{LISTED}").status_code == 200
    assert drive["meta_calls"] == [LISTED, LISTED]


def test_drive_failure_is_502_and_not_remembered(client, login_as, drive, monkeypatch):
    def _fail(file_id, settings):
        drive["meta_calls"].append(file_id)
        raise icons.IconFetchError("drive files.get: HTTP 500")

    monkeypatch.setattr(icons, "meta_fetcher", _fail)
    login_as(USER)
    assert client.get(f"/icon/{LISTED}").status_code == 502
    assert client.get(f"/icon/{LISTED}").status_code == 502
    assert len(drive["meta_calls"]) == 2  # 一時的な失敗は覚えない


def test_cached_file_from_a_removed_folder_is_rechecked(client, login_as, drive, settings, app):
    from app.config import get_settings

    login_as(USER)
    assert client.get(f"/icon/{LISTED}").status_code == 200
    # ICON_FOLDER_IDS からフォルダを外した
    narrowed = make_settings(data_dir=settings.data_dir, icon_folder_ids=OTHER_FOLDER)
    app.dependency_overrides[get_settings] = lambda: narrowed
    assert client.get(f"/icon/{LISTED}").status_code == 403
    assert drive["meta_calls"] == [LISTED, LISTED]


def test_empty_folder_list_in_staging_does_not_filter(client, login_as, drive, app, tmp_path):
    from app.config import get_settings

    staging = make_settings(data_dir=str(tmp_path / "d2"))
    assert staging.is_staging and not staging.icon_folder_id_list
    app.dependency_overrides[get_settings] = lambda: staging
    drive["meta"]["parents"] = [OTHER_FOLDER]
    login_as(USER)
    assert client.get(f"/icon/{LISTED}").status_code == 200


# ===== Drive の呼び方（中身はストリームで受け、10MB を超えたら打ち切る） =====


class FakeResponse:
    def __init__(self, status_code=200, chunks=(), json_body=None):
        self.status_code = status_code
        self.chunks = list(chunks)
        self.json_body = json_body
        self.read_chunks = 0
        self.closed = False

    def iter_content(self, size):
        for chunk in self.chunks:
            self.read_chunks += 1
            yield chunk

    def json(self):
        return self.json_body

    def close(self):
        self.closed = True


class FakeSession:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.response


def test_download_streams_and_aborts_past_limit(monkeypatch, settings):
    resp = FakeResponse(chunks=[b"a" * 6, b"b" * 6, b"c" * 6, b"d" * 6])
    session = FakeSession(resp)
    monkeypatch.setattr(icons, "_session", lambda s: session)
    with pytest.raises(icons.IconRejected) as exc:
        icons.download_drive_file(LISTED, settings, 10)
    assert exc.value.status == 415
    assert resp.read_chunks == 2 and resp.closed  # 超えたところで読むのをやめる
    url, kwargs = session.calls[0]
    assert kwargs["stream"] is True and kwargs["params"]["alt"] == "media"
    assert kwargs["timeout"] <= 5


def test_download_returns_body_within_limit(monkeypatch, settings):
    resp = FakeResponse(chunks=[b"ab", b"cd"])
    monkeypatch.setattr(icons, "_session", lambda s: FakeSession(resp))
    assert icons.download_drive_file(LISTED, settings, 10) == b"abcd"
    assert resp.closed


def test_meta_asks_only_for_parents_type_and_size(monkeypatch, settings):
    session = FakeSession(FakeResponse(json_body={"parents": [FOLDER], "mimeType": "image/png", "size": "3"}))
    monkeypatch.setattr(icons, "_session", lambda s: session)
    assert icons.fetch_drive_meta(LISTED, settings)["parents"] == [FOLDER]
    assert session.calls[0][1]["params"]["fields"] == "parents,mimeType,size"
    session404 = FakeSession(FakeResponse(status_code=404))
    monkeypatch.setattr(icons, "_session", lambda s: session404)
    with pytest.raises(icons.IconRejected):
        icons.fetch_drive_meta(LISTED, settings)


# ===== 設定（ICON_FOLDER_IDS） =====


def test_production_without_icon_folders_refuses_to_start():
    with pytest.raises(ValueError, match="ICON_FOLDER_IDS"):
        make_settings(app_env="production")
    ok = make_settings(app_env="production", icon_folder_ids=f" {FOLDER} , {OTHER_FOLDER} ")
    assert ok.icon_folder_id_list == frozenset({FOLDER, OTHER_FOLDER})


def test_icon_folder_ids_must_look_like_drive_ids():
    with pytest.raises(ValueError, match="ICON_FOLDER_IDS"):
        make_settings(icon_folder_ids="https://drive.google.com/drive/folders/x")


def test_staging_without_icon_folders_starts_with_warning(caplog):
    import logging

    from app.main import create_app

    with caplog.at_level(logging.WARNING):
        create_app()
    assert "ICON_FOLDER_IDS が空です" in caplog.text
