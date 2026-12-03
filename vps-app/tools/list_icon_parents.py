"""APP_MASTER の drive_file_id のアイコンが入っている Drive のフォルダを一覧にする（.env の ICON_FOLDER_IDS を埋めるため）。

読むだけ（Sheets の読み取りと Drive の files.get だけ。書き込みの API は使わない）。
委任の鍵（/data/delegate.json）を使うので、api のコンテナの中で動かす。/opt/portal で:

    sg docker -c "docker compose exec -T api python - < tools/list_icon_parents.py"

api が動いていないとき（例: production にして ICON_FOLDER_IDS が空で止まった）は exec の代わりに
`docker compose run --rm -T --no-deps api python - < tools/list_icon_parents.py` を使う。

出力: アイコンごとの「ファイル ID・カード名・表示中か・種類・大きさ・親のフォルダ」と、フォルダごとのまとめ、
そのまま .env に写せる `ICON_FOLDER_IDS=...` の行（表示中のカードのアイコンの親だけ）。
"""
from __future__ import annotations

import sys
from typing import Any, TextIO
from urllib.parse import quote

DRIVE_FILES_URL = "https://www.googleapis.com/drive/v3/files/"
TIMEOUT_SECONDS = 10


def icon_rows(raw: dict[str, Any]) -> list[tuple[str, str, bool]]:
    """APP_MASTER の icon_source=drive_file_id の行 → [(ファイル ID, カード名, 画面に出ている行か)]。隠れた行も含める。"""
    from app import portal

    rows = raw.get(portal.SHEET_APP_MASTER) or []
    if not rows:
        return []
    shown_ids = portal.build_portal(raw).iconIds
    headers = [portal.js_str(h).strip().lower() for h in rows[0]]
    col = portal.index_columns(headers)
    result: list[tuple[str, str, bool]] = []
    seen: set[str] = set()
    for row in rows[portal.APP_DATA_START_ROW - portal.APP_HEADER_ROW:]:
        def text(name: str) -> str:
            index = col[name]
            return portal.js_str(row[index] if index < len(row) else "").strip()

        if text("icon_source").lower() != "drive_file_id":
            continue
        file_id = text("icon_value")
        if not portal.DRIVE_ID_RE.match(file_id) or file_id in seen:
            continue
        seen.add(file_id)
        result.append((file_id, text("label"), file_id in shown_ids))
    return result


def drive_get(session: Any, file_id: str, fields: str) -> dict[str, Any] | None:
    resp = session.get(
        DRIVE_FILES_URL + quote(file_id, safe=""),
        params={"fields": fields, "supportsAllDrives": "true"},
        timeout=TIMEOUT_SECONDS,
    )
    if resp.status_code != 200:
        return {"error": f"HTTP {resp.status_code}"}
    return resp.json()


def report(session: Any, raw: dict[str, Any], out: TextIO) -> list[str]:
    """一覧を out に書き、表示中のアイコンの親のフォルダ ID（重なりなし・出てきた順）を返す。"""
    icons = icon_rows(raw)
    if not icons:
        print("APP_MASTER に icon_source=drive_file_id の行がありません。", file=out)
        return []
    folder_names: dict[str, str] = {}
    folder_count: dict[str, int] = {}
    shown_folders: list[str] = []

    def folder_name(folder_id: str) -> str:
        if folder_id not in folder_names:
            meta = drive_get(session, folder_id, "name") or {}
            folder_names[folder_id] = meta.get("name") or f"（名前を読めません: {meta.get('error', '?')}）"
        return folder_names[folder_id]

    print("# アイコンごと（file_id / カード / 表示 / 種類 / 大きさ / 親のフォルダ）", file=out)
    for file_id, label, shown in icons:
        meta = drive_get(session, file_id, "name,parents,mimeType,size") or {}
        if "error" in meta:
            print(f"{file_id}\t{label}\t{'表示中' if shown else '非表示'}\t読めません（{meta['error']}）", file=out)
            continue
        parents = meta.get("parents") or []
        parent_text = ", ".join(f"{p}（{folder_name(p)}）" for p in parents) or "（親なし）"
        print(f"{file_id}\t{label}\t{'表示中' if shown else '非表示'}\t{meta.get('mimeType', '?')}\t"
              f"{meta.get('size', '?')}\t{parent_text}", file=out)
        for p in parents:
            folder_count[p] = folder_count.get(p, 0) + 1
            if shown and p not in shown_folders:
                shown_folders.append(p)

    print("", file=out)
    print("# フォルダごと（folder_id / 名前 / アイコンの数）", file=out)
    for folder_id, count in folder_count.items():
        print(f"{folder_id}\t{folder_name(folder_id)}\t{count}", file=out)
    print("", file=out)
    print("# .env に写す行（表示中のカードのアイコンの親だけ。中身を確かめてから使う）", file=out)
    print("ICON_FOLDER_IDS=" + ",".join(shown_folders), file=out)
    return shown_folders


def main() -> int:
    from google.auth.transport.requests import AuthorizedSession

    from app import sheets
    from app.config import Settings
    from app.google_delegate import get_delegate_credentials

    # ICON_FOLDER_IDS が空でも読めるように、ここでは staging として設定を読む（読むだけの道具なので差は無い）
    settings = Settings(app_env="staging")  # type: ignore[call-arg]
    raw = sheets.fetch_sheets(settings)
    session = AuthorizedSession(get_delegate_credentials(settings))
    report(session, raw, sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
