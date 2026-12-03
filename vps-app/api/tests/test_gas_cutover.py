"""古い GAS 版（src/）の転送モード（src/Cutover.gs）。ファイルを読むだけ。GAS には触らない。

node があれば tests/gas/cutover_check.js で doGet を動かして確かめる（GAS の道具は偽物）。
"""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[3] / "src"
CHECK_JS = Path(__file__).resolve().parent / "gas" / "cutover_check.js"
pytestmark = pytest.mark.skipif(not (SRC / "Cutover.gs").exists(), reason="リポジトリの外では確かめない")


def read(name):
    return (SRC / name).read_text(encoding="utf-8")


def test_cutover_defaults_to_portal_and_has_no_other_app_values():
    code = read("Cutover.gs")
    assert 'const CUTOVER_URL_KEY = "CUTOVER_URL";' in code
    assert 'const CUTOVER_DEFAULT_URL = "https://portal.lineworks-local.net/";' in code
    for word in ("supplies", "chozouhin", "貯蔵品", "MIGRATED_TO_URL", "requestId"):
        assert word not in code, word
    assert "setXFrameOptionsMode(HtmlService.XFrameOptionsMode.ALLOWALL)" in code
    assert 'target="_top"' in code and "window.top.location.replace" in code
    # 画面から google.script.run で呼べる関数（名前が _ で終わらないもの）を足していない
    assert not [f for f in re.findall(r"^function (\w+)", code, flags=re.M) if not f.endswith("_")]


def test_doget_checks_cutover_first_and_keeps_allowall():
    code = read("Code.gs")
    body = code.split("function doGet(e) {", 1)[1]
    first = body.index("getCutoverUrl_()")
    assert first < body.index("SpreadsheetApp.getActiveSpreadsheet()")
    assert "return renderCutoverPage_(cutoverUrl);" in body
    assert "setXFrameOptionsMode(HtmlService.XFrameOptionsMode.ALLOWALL)" in body


@pytest.mark.skipif(shutil.which("node") is None, reason="node が無い")
def test_doget_behaviour_with_node():
    result = subprocess.run(["node", str(CHECK_JS), str(SRC)], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "ok"
