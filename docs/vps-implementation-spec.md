# 社内ポータル VPS 版 実装仕様

2026-12-03。計画書 `docs/vps-migration-plan.md` 9 章の決定（URL `portal`、設定は今の表のまま、Google ログインあり、機能は今のまま）に基づく。

## 1. 変えないこと

- 見た目・カードの並び（sort 昇順）・大きさ 8 種・開き方 3 種（new_tab / same_tab / embed）・表示条件（`enabled=TRUE` かつ `status=OK`、label と url が空なら出さない）。`src/Code.gs` と `src/Index.html` の挙動が正。
- 設定はスプレッドシート `1DdhbJuz-zyS_2pKcM8y6Xf2pHofuzwNDgoW9eWcB0yg` の SETTINGS と APP_MASTER（3 行目が見出し、4 行目から）。見出しは小文字にして名前で列を探す（GAS と同じ）。
- ポータルはシートに一切書き込まない（読むだけ）。

## 2. 足すこと

### 2-1. タブ付きの埋め込みカード

- 今は別の GAS（`AKfycbxjWGi…`）が 4 タブを持ち、ポータルはそれを丸ごと iframe で埋め込んでいる。VPS 版ではタブをポータル自身が描く。
- 設定は同じスプレッドシートの新しいタブ `EMBED_TABS`（1 行目が見出し、2 行目から）。列: `enabled`・`parent_key`（APP_MASTER の key）・`sort`・`label`・`icon`（Material Symbols の名前。例 `flight`、`meeting_room`、`directions_car`、`restaurant_menu`）・`color`（帯の色。例 `#1e88e5`）・`url`・`status`。表示条件は APP_MASTER と同じ。
- APP_MASTER の `open_mode=embed` の行で、その key を `parent_key` に持つ EMBED_TABS の行が 1 つ以上あれば、そのカードはタブ付きで描く。無ければ今と同じく url を 1 枚の iframe で出す。**GAS 版はこのタブを読まないので、切り替え前にシートへ足しても今の本番に影響しない。**
- 見た目は `docs/img/current-portal-2026-12-03.png` の超特大カードに合わせる（カード見出しの下に灰色の帯、タブの上辺に色の線、選ばれたタブは白）。
- iframe は最初のタブだけ読み込み、ほかは初めて押したときに読み込む。一度読み込んだタブは切り替えても消さない（入力中の内容を失わないため）。最後に選んだタブを `localStorage` に覚える。各タブに「別のタブで開く」の小さなリンクを付ける。

### 2-2. アイコンの取り次ぎ

- `drive_file_id` のアイコンは、api が委任のトークンで Drive から取り、`/icon/<fileId>` で返す（ディスクに 1 日キャッシュ）。**APP_MASTER・EMBED_TABS に載っている ID だけ**返す（何でも取れる中継にしない）。`image_url` はそのまま。

## 3. 作り（`vps-app/`）

参照実装は `D:\projects\bento-yoyaku-app\vps-app`（auth・google_delegate・nginx・cloudflare・compose の書き方）。写した後、bento 固有の文字列（bento、お弁当、URL、ID、Tunnel 名）が grep で 0 件であること。

| 項目 | 値 |
|---|---|
| アプリ名・置き場 | `portal`・`/opt/portal` |
| 公開 URL | `https://portal.lineworks-local.net` |
| Tunnel | `portal-vps`（ingress `http://web:80`） |
| docker サブネット | `10.100.0.0/24`（10.96 は bento が使用、10.97〜10.99 は移行中の 3 件のために空けておく） |
| コンテナ | `portal-api`・`portal-web`・`portal-tunnel` |
| OAuth クライアント | `Internal Portal (VPS)`（GCP `sebastian01`）。リダイレクト URI は `/auth/callback` と `/auth/google-delegate/callback` |

- **DB を持たない。** ログインは署名付き cookie（`HttpOnly`・`Secure`・`SameSite=Lax`、持ち時間 90 日）。Google ログインは `hd=lineworks-local.info` を確かめる。
- 委任（imaizumi@ の 1 回の許可）の refresh token は volume `/data/delegate.json`（600）に置く。スコープは `spreadsheets.readonly` と `drive.readonly`。
- シートは Sheets API の `values.batchGet` で読み、60 秒キャッシュ。API が失敗したら最後に読めた内容で描き、ページ下に小さく「設定の読み込みに失敗（〇時〇分の内容）」を出す。一度も読めていなければ GAS と同じエラーページ。
- 安全装置: `.env` の `PORTAL_SHEET_ID` を使う。`APP_ENV=staging` で本番の ID を使っていても、読むだけなので許す（書き込みは 1 つも無い）。
- CSP: `frame-src` は `'self' https://*.lineworks-local.net https://script.google.com https://*.googleusercontent.com https://docs.google.com https://drive.google.com`、`frame-ancestors` は `.env` の `FRAME_ANCESTORS`（既定 `'self'`）。
- `/healthz` は `{"ok": true, "env": APP_ENV, "sheet_cache_age_s": …}`。
- 埋め込む側のアプリ（inout・rooms・car・bento）は、各アプリの `FRAME_ANCESTORS` に `https://portal.lineworks-local.net` を足してもらう（各担当へ連絡）。

## 4. テスト

pytest: シートの行の絞り込みと並び（GAS と同じ結果）、layout の正規化、EMBED_TABS の有無で描き方が変わる、アイコンの中継が載っていない ID を拒む、未ログインはログインへ、`hd` 違いは拒む、API 失敗時に前の内容で描く、CSP ヘッダー。
