"""tools/list_icon_parents.py（ICON_FOLDER_IDS を埋めるための一覧。読むだけ）。"""
import copy
import importlib.util
import io
import re
from pathlib import Path

import pytest

from conftest import SAMPLE_RAW, app_row

TOOL = Path(__file__).resolve().parents[2] / "tools" / "list_icon_parents.py"
pytestmark = pytest.mark.skipif(not TOOL.exists(), reason="リポジトリの外（イメージの中）では確かめない")

SHOWN = "1AbCdEfGhIjKlMnOpQrStUvWxYz012345"
HIDDEN = "1HiddenHiddenHiddenHidden0000"
FOLDER_A = "1FolderAFolderAFolderAFolderA00"
FOLDER_B = "1FolderBFolderBFolderBFolderB00"


@pytest.fixture
def tool():
    spec = importlib.util.spec_from_file_location("list_icon_parents", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Resp:
    def __init__(self, status_code, body=None):
        self.status_code = status_code
        self.body = body or {}

    def json(self):
        return self.body


class FakeDrive:
    FILES = {
        SHOWN: {"name": "dove.png", "parents": [FOLDER_A], "mimeType": "image/png", "size": "1234"},
        HIDDEN: {"name": "old.png", "parents": [FOLDER_B], "mimeType": "image/png", "size": "99"},
        FOLDER_A: {"name": "ポータルのアイコン"},
        FOLDER_B: {"name": "古いアイコン"},
    }

    def __init__(self):
        self.calls = []

    def get(self, url, params=None, timeout=None):
        file_id = url.rsplit("/", 1)[1]
        self.calls.append((file_id, params["fields"]))
        assert "alt" not in params  # 中身は取らない
        meta = self.FILES.get(file_id)
        return Resp(200, meta) if meta else Resp(404)


def raw_with_hidden_icon():
    raw = copy.deepcopy(SAMPLE_RAW)
    raw["APP_MASTER"].append(app_row(False, 1, "h", "隠れた行", "https://h",
                                     icon_source="drive_file_id", icon_value=HIDDEN))
    raw["APP_MASTER"].append(app_row(True, 1, "x", "ID の形でない", "https://x",
                                     icon_source="drive_file_id", icon_value="../bad"))
    return raw


def test_icon_rows_include_hidden_rows(tool):
    assert tool.icon_rows(raw_with_hidden_icon()) == [
        (SHOWN, "DOVE-出図図面管理", True),
        (HIDDEN, "隠れた行", False),
    ]


def test_report_lists_parents_and_suggests_env_line(tool):
    drive, out = FakeDrive(), io.StringIO()
    folders = tool.report(drive, raw_with_hidden_icon(), out)
    text = out.getvalue()
    assert folders == [FOLDER_A]  # 表示中のカードの分だけ
    assert f"ICON_FOLDER_IDS={FOLDER_A}\n" in text
    assert f"{FOLDER_A}（ポータルのアイコン）" in text and f"{FOLDER_B}（古いアイコン）" in text
    assert re.search(rf"{HIDDEN}\t隠れた行\t非表示", text)
    # フォルダの名前は 1 回ずつしか聞かない
    assert [c for c in drive.calls if c[0] == FOLDER_A] == [(FOLDER_A, "name")]


def test_unreadable_file_is_reported(tool):
    raw = copy.deepcopy(SAMPLE_RAW)
    dove = next(r for r in raw["APP_MASTER"] if r[2] == "production_board")
    dove[8] = "1MissingMissingMissingMissing00"  # icon_value
    out = io.StringIO()
    assert tool.report(FakeDrive(), raw, out) == []
    assert "読めません（HTTP 404）" in out.getvalue()


def test_tool_is_read_only():
    code = TOOL.read_text(encoding="utf-8")
    for word in ("session.post", "session.put", "session.patch", "session.delete", ".post(", "alt\": \"media"):
        assert word not in code, word
