"""FastAPI の入口。画面 `/`（pages.py）、`/icon/<fileId>`、/auth/*（/auth/google-delegate/* を含む）、/healthz。

起動時に設定を読む（欠けていれば起動しない）。DB は持たない。
CSP などの応答ヘッダーは web（nginx）が付ける（api は付けない。web/nginx.conf）。
起動: `uvicorn --factory app.main:create_app`
"""
from __future__ import annotations

import logging

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from app import auth, google_delegate, icons, pages, sheets
from app.config import get_settings

log = logging.getLogger(__name__)


def create_app() -> FastAPI:
    settings = get_settings()  # fail-closed: 必須の値が欠けていればここで止まる
    logging.basicConfig(level=logging.INFO)
    log.info("starting portal api (APP_ENV=%s)", settings.app_env)
    if not settings.icon_folder_id_list:
        # production では config が起動を止める。staging だけここに来る
        log.warning("ICON_FOLDER_IDS が空です。/icon/<id> はフォルダで絞らずに返します（staging だけ許す）")

    app = FastAPI(title="portal", docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/healthz")
    def healthz() -> JSONResponse:
        # env は切り替えの確認（staging / production）に使う。秘密は出さない。
        return JSONResponse(
            {"ok": True, "env": settings.app_env, "sheet_cache_age_s": sheets.cache.age_seconds()},
            headers={"Cache-Control": "no-store"},
        )

    app.include_router(auth.router)
    app.include_router(google_delegate.router)
    app.include_router(icons.router)
    app.include_router(pages.router)
    return app
