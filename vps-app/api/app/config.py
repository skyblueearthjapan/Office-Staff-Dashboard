"""環境変数の読み込み。必須の値が欠けている・形が違うときは起動しない（fail-closed）。

スプレッドシートの ID を読むのはこのファイルだけ（PORTAL_SHEET_ID）。
ポータルはシートを読むだけで、書き込みは 1 つも無い。そのため APP_ENV=staging で本番のシートの ID を
使っていても止めない（実装仕様 3 章の安全装置）。
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# 今の本番のスプレッドシート「社内ダッシュボード」（GAS 版がつながっているもの）。.env.example の見本の値。
PROD_SHEET_ID = "1DdhbJuz-zyS_2pKcM8y6Xf2pHofuzwNDgoW9eWcB0yg"

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+$")
_SHEET_ID_RE = re.compile(r"^[A-Za-z0-9_-]{20,200}$")
_DRIVE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{10,200}$")
# frame-ancestors に書いてよい値: 'self' / 'none' / https://ホスト（ポート可・パスなし）
_FRAME_SOURCE_RE = re.compile(r"^(?:'self'|'none'|https://[A-Za-z0-9.-]+(?::\d+)?)$")


def split_emails(value: str | None) -> list[str]:
    """カンマ・改行・セミコロン区切りのメール。小文字にして空を除く。"""
    return [e.strip().lower() for e in re.split(r"[,\n;]", value or "") if e.strip()]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore", case_sensitive=False)

    app_env: Literal["staging", "production"]
    public_origin: str = Field(min_length=1)

    # Google ログイン（OAuth クライアント「Internal Portal (VPS)」）
    google_oauth_client_id: str = Field(min_length=1)
    google_oauth_client_secret: str = Field(min_length=1)
    session_secret: str = Field(min_length=32)
    session_max_age_days: int = Field(default=90, ge=1, le=90)
    allowed_domain: str = Field(min_length=1)
    # 委任（/auth/google-delegate/start）を始めてよい人
    bootstrap_admins: str = Field(min_length=1)

    # 委任（Sheets・Drive を DELEGATE_EMAIL の権限で読む）
    delegate_email: str = Field(min_length=1)

    # 設定のスプレッドシート（SETTINGS・APP_MASTER・EMBED_TABS）
    portal_sheet_id: str = Field(min_length=1)

    # 委任の鍵（delegate.json）とアイコンのキャッシュを置くところ（compose の volume）
    data_dir: str = "/data"

    # この画面を iframe で埋め込んでよい親（CSP の frame-ancestors。web の CSP にも同じ値を使う）
    frame_ancestors: str = "'self'"

    # /icon/<id> で返してよい画像を置く Drive のフォルダの ID（カンマ区切り）。
    # 親がこの中にあるファイルだけを返す。本番（production）で空なら起動しない。staging では空でも動く（警告を出す）
    icon_folder_ids: str = ""
    # ステージングだけで使う、EMBED_TABS の上書き（JSON の 2 次元配列。1 行目が見出し）。
    # 本番のシートを書き換えずに、新しい URL のタブを試すため。production で値があると起動しない
    embed_tabs_override: str = ""

    @field_validator("public_origin")
    @classmethod
    def _origin(cls, v: str) -> str:
        v = v.strip().rstrip("/")
        if not v.startswith("https://"):
            raise ValueError("PUBLIC_ORIGIN は https:// で始めてください")
        return v

    @field_validator("portal_sheet_id")
    @classmethod
    def _sheet_id(cls, v: str) -> str:
        v = v.strip()
        if not _SHEET_ID_RE.match(v):
            raise ValueError("PORTAL_SHEET_ID がスプレッドシートの ID の形ではありません")
        return v

    @field_validator("frame_ancestors")
    @classmethod
    def _frame_ancestors(cls, v: str) -> str:
        tokens = v.split()
        if not tokens:
            raise ValueError("FRAME_ANCESTORS が空です（既定は 'self'。.env では二重引用符で囲む）")
        for token in tokens:
            if not _FRAME_SOURCE_RE.match(token):
                raise ValueError(f"FRAME_ANCESTORS に使えない値です: {token}（'self' は単引用符ごと書く）")
        if "'none'" in tokens and len(tokens) > 1:
            raise ValueError("FRAME_ANCESTORS の 'none' はほかの値と一緒に書けません")
        return " ".join(tokens)

    @field_validator("allowed_domain", "delegate_email")
    @classmethod
    def _lower(cls, v: str) -> str:
        return v.strip().lower()

    @model_validator(mode="after")
    def _safety(self) -> "Settings":
        if not self.bootstrap_admin_list:
            raise ValueError("BOOTSTRAP_ADMINS が空です")
        if not _EMAIL_RE.match(self.delegate_email) or not self.delegate_email.endswith("@" + self.allowed_domain):
            raise ValueError("DELEGATE_EMAIL は社内ドメインのアドレスにしてください")
        if self.app_env == "production" and not self.icon_folder_id_list:
            raise ValueError(
                "ICON_FOLDER_IDS が空です。本番（APP_ENV=production）では、アイコンの画像を置く Drive のフォルダの ID を"
                "カンマ区切りで書いてください（調べ方は docs/RUNBOOK.md の「アイコンのフォルダ」。tools/list_icon_parents.py）"
            )
        if self.embed_tabs_override.strip():
            if self.app_env == "production":
                raise ValueError("EMBED_TABS_OVERRIDE はステージング専用です。本番（APP_ENV=production）では空にしてください")
            self.embed_tabs_override_rows  # 形の確認（JSON でなければここで止まる）
        return self

    @property
    def embed_tabs_override_rows(self) -> list[list] | None:
        """EMBED_TABS_OVERRIDE を 2 次元配列にして返す。空なら None。"""
        import json

        text = self.embed_tabs_override.strip()
        if not text:
            return None
        rows = json.loads(text)
        if not isinstance(rows, list) or not all(isinstance(r, list) for r in rows):
            raise ValueError("EMBED_TABS_OVERRIDE は JSON の 2 次元配列（1 行目が見出し）にしてください")
        return rows

    @field_validator("icon_folder_ids")
    @classmethod
    def _icon_folder_ids(cls, v: str) -> str:
        ids = [x.strip() for x in re.split(r"[,\s]+", v or "") if x.strip()]
        for folder_id in ids:
            if not _DRIVE_ID_RE.match(folder_id):
                raise ValueError(f"ICON_FOLDER_IDS に Drive のフォルダの ID の形でない値があります: {folder_id}")
        return ",".join(ids)

    @property
    def icon_folder_id_list(self) -> frozenset[str]:
        return frozenset(x for x in self.icon_folder_ids.split(",") if x)

    @property
    def bootstrap_admin_list(self) -> list[str]:
        return split_emails(self.bootstrap_admins)

    @property
    def is_staging(self) -> bool:
        return self.app_env == "staging"

    @property
    def oauth_redirect_uri(self) -> str:
        return self.public_origin + "/auth/callback"

    @property
    def delegate_redirect_uri(self) -> str:
        return self.public_origin + "/auth/google-delegate/callback"

    @property
    def delegate_file(self) -> Path:
        return Path(self.data_dir) / "delegate.json"

    @property
    def icon_cache_dir(self) -> Path:
        return Path(self.data_dir) / "icon-cache"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
