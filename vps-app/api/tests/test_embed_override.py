"""EMBED_TABS_OVERRIDE（ステージング専用の EMBED_TABS の上書き）。"""
import json

import pytest

from app import portal
from app.sheets import apply_staging_override
from tests.conftest import make_settings

ROWS = [
    ["enabled", "parent_key", "sort", "label", "icon", "color", "url", "status"],
    [True, "business_trip", 1, "出張管理ボード", "flight", "#1e88e5", "https://inout.lineworks-local.net/", "OK"],
]


def test_override_replaces_sheet_tabs_in_staging():
    s = make_settings(app_env="staging", embed_tabs_override=json.dumps(ROWS))
    out = apply_staging_override(s, {portal.SHEET_EMBED_TABS: None, "APP_MASTER": [["x"]]})
    assert out[portal.SHEET_EMBED_TABS] == ROWS
    assert out["APP_MASTER"] == [["x"]]


def test_empty_override_keeps_sheet():
    s = make_settings(app_env="staging")
    raw = {portal.SHEET_EMBED_TABS: [["a"]]}
    assert apply_staging_override(s, raw)[portal.SHEET_EMBED_TABS] == [["a"]]


def test_override_refused_in_production():
    with pytest.raises(ValueError):
        make_settings(app_env="production", icon_folder_ids="1abcdefghijklmnopqrstuvwxyz", embed_tabs_override=json.dumps(ROWS))


@pytest.mark.parametrize("bad", ["not json", json.dumps({"a": 1}), json.dumps([1, 2])])
def test_bad_override_refused(bad):
    with pytest.raises(ValueError):
        make_settings(app_env="staging", embed_tabs_override=bad)
