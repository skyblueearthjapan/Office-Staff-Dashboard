# 社内ポータル VPS 版 運用手順

デプロイ・戻し・秘密の置き場の手順です。値の正はリポジトリの直下の `docs/vps-implementation-spec.md`（実装仕様）です。作業の前に必ず読み合わせます。

## 最初に確かめること（毎回）

- `ssh lineworks-vps-user "hostname"` が `srv1508169` を返すこと。違えばすぐ中止します。
- `srv1300618` には絶対に触れません（別会社の本番が同居しています）。
- 置き場は `/opt/portal`。リポジトリの `vps-app/` の**中身**をここに直置きします（git のフォルダではありません。`.env` も直下）。ほかの `/opt/*` とコンテナには触れません。
- docker は `sg docker -c '...'` で動かします（lineworks ユーザーは sudo 不可）。
- コンテナ・ボリューム・ネットワークは `portal-` で始まるものだけを扱います（`portal-api`・`portal-web`・`portal-tunnel`、`portal-data`、`portal-net`）。サブネットは `10.100.0.0/24`、web は `10.100.0.10` です。

## 作りの要点

- DB を持ちません。ログインは署名付き cookie（90 日）、委任の鍵は volume `portal-data` の `/data/delegate.json`（権限 600）です。
- 設定はスプレッドシート「社内ダッシュボード」の SETTINGS・APP_MASTER・EMBED_TABS を読むだけです（60 秒キャッシュ）。書き込みは 1 つもありません。
- 60 秒たった後は、前の内容をすぐ出し、裏で 1 本だけ読み直します。利用者がシートの読み込みを待つのは、api を起動して最初に開いたときだけです（API の時間切れは 5 秒）。
- シートを読めなかったときは、最後に読めた内容で描き、ページの下に「設定の読み込みに失敗（〇時〇分の内容）」を出します。一度も読めていなければ GAS 版と同じエラーページです。
- アイコン（`icon_source=drive_file_id`）は api が委任の権限で Drive から取り、`/icon/<fileId>` で返します（`/data/icon-cache` に 1 日）。返すのは、シートの表示する行に載っていて、`.env` の `ICON_FOLDER_IDS` のフォルダに入っている画像（10MB まで）だけです。返せなかったものは 10 分覚えます。
- `icon_source=image_url` は `https://` で、引用符・括弧・バックスラッシュ・空白を含まない値だけを使います。ほかはアイコンなし（名前の先頭 2 文字）で描きます。

## 秘密の置き場

| もの | 置き場 | 備考 |
|---|---|---|
| `.env`（OAuth のクライアント secret、SESSION_SECRET、TUNNEL_TOKEN） | VPS の `/opt/portal/.env`（`chmod 600`） | git に入れない。チャットに貼らない。見本は `.env.example`。確かめるときは `grep -E '^(APP_ENV\|APP_IMAGE_TAG)=' .env` のように秘密でない値だけを出す |
| 手元の控え | `C:\Users\imaizumi.LINEWORKS-NET\.secrets\portal\` | git の外 |
| 委任トークン（DELEGATE_EMAIL のスプレッドシート・ドライブを読む権限） | volume `portal-data` の `/data/delegate.json`（権限 600） | 消えたら、オーナーが `/auth/google-delegate/start` から許可し直す |

`.env` の `FRAME_ANCESTORS` は `FRAME_ANCESTORS="'self'"` のように二重引用符で囲みます（囲まないと compose が単引用符を外し、api が起動しません）。

## 初回の準備（実行前にオーナーへ値を見せて一声かける）

1. `/opt/portal` を作り、lineworks ユーザーに渡す（root の作業）。
2. 手元の `.env`（`.env.example` から作る）を送る: `ssh lineworks-vps-user 'umask 077; cat > /opt/portal/.env && chmod 600 /opt/portal/.env' < vps.env`
3. Cloudflare Tunnel `portal-vps` を作る: 手元で `python vps-app/cloudflare/setup_tunnel.py --dry-run` → 問題なければ `--out <秘密の置き場>/tunnel.env`。`portal.lineworks-local.net` → `http://web:80`。同じ名前の Tunnel・同じホスト名の DNS が既にあれば止まります。トークンを `.env` の `TUNNEL_TOKEN` へ。
4. Google Cloud（プロジェクト `sebastian01`）に OAuth クライアント `Internal Portal (VPS)` を作り、リダイレクト URI を 2 つ登録する。
   - `https://portal.lineworks-local.net/auth/callback`
   - `https://portal.lineworks-local.net/auth/google-delegate/callback`
5. 下の「デプロイ」で起動する。
6. オーナーに、ログインしてから `https://portal.lineworks-local.net/auth/google-delegate/start` を開いてスプレッドシート・ドライブ（読み取り）を許可してもらう（未ログインで開くと 1 回目はログインだけで終わるので、もう一度同じアドレスを開く）。
7. 埋め込む側のアプリ（inout・rooms・car・bento）の担当へ、各アプリの `FRAME_ANCESTORS` に `https://portal.lineworks-local.net` を足してもらうよう連絡する（実装仕様 3 章）。

## アイコンのフォルダ（ICON_FOLDER_IDS）

`/icon/<fileId>` は、親のフォルダが `ICON_FOLDER_IDS` にある画像だけを返します。`APP_ENV=production` で空のときは api が起動しません（staging は警告をログに出して、フォルダで絞らずに動きます）。production に変える前に、次の手順で埋めます。

1. api のコンテナで道具を動かします（読むだけです。Sheets の読み取りと Drive の files.get だけを使います）。

   ```sh
   ssh lineworks-vps-user 'test "$(hostname)" = srv1508169 || exit 9; cd /opt/portal && sg docker -c "docker compose exec -T api python - < tools/list_icon_parents.py"'
   ```

   api が止まっているときは `exec` の代わりに `docker compose run --rm -T --no-deps api python - < tools/list_icon_parents.py` を使います。
2. 出力を読みます。アイコンごとの親のフォルダ（ID と名前）、フォルダごとの数、最後に `ICON_FOLDER_IDS=...`（表示中のカードのアイコンの親）の行が出ます。フォルダの名前を見て、アイコンの置き場として正しいことを確かめます（「マイドライブ」の直下のように広すぎるフォルダなら、アイコンを専用のフォルダへ移してから、もう一度動かします）。
3. オーナーに値を見せてから、`/opt/portal/.env` の `ICON_FOLDER_IDS=` に書き、`sg docker -c "docker compose up -d api"` で api を作り直します。
4. 画面でアイコンが出ることを確かめます。出ないときは api のログに `icon rejected (outside ICON_FOLDER_IDS ...)` が出ています（覚えるのは 10 分なので、直した後は 10 分待つか api を作り直します）。

アイコンを足すときは、`ICON_FOLDER_IDS` のフォルダに画像を置き、そのファイルの ID を APP_MASTER の `icon_value` に書きます。

## 全員をログアウトさせる（SESSION_SECRET を変える）

ログインは `SESSION_SECRET` で署名した cookie（90 日）です。サーバーにセッションの一覧が無いので、1 人だけを締め出すことはできません。辞めた人がいたときなど、今のログインをすべて無効にしたいときは `SESSION_SECRET` を変えます。

1. 手元で新しい値を作ります: `python -c "import secrets; print(secrets.token_urlsafe(48))"`（32 文字以上）。手元の控え（`.secrets\portal\`）も同じ値に直します。
2. `/opt/portal/.env` の `SESSION_SECRET=` を書き換え、`sg docker -c "docker compose up -d api"` で api を作り直します（`restart` では `.env` が読み直されません）。
3. 全員のログインが切れ、次に開いたときに Google のログインからやり直しになります。辞めた人の Google アカウントは、Google Workspace の管理画面で止めておきます（止めないと、もう一度ログインできてしまいます）。

値はチャットやコミットに貼りません。

## タブ付きの埋め込みカード（EMBED_TABS）

- スプレッドシートに新しいタブ `EMBED_TABS` を足します。1 行目が見出しで、列は `enabled`・`parent_key`・`sort`・`label`・`icon`・`color`・`url`・`status` です。
- `parent_key` は APP_MASTER の `key`（今は `business_trip`）です。その行の `open_mode` が `embed` で、EMBED_TABS に表示する行が 1 つ以上あれば、タブ付きで描きます。無ければ今と同じく url を 1 枚の iframe で出します。
- GAS 版はこのタブを読まないので、切り替えの前に足しても今の本番に影響しません。
- `icon` は Material Symbols の名前（例 `flight`、`meeting_room`、`directions_car`、`restaurant_menu`）、`color` は帯の色（例 `#1e88e5`）です。形の違う値は使いません（アイコンなし・既定の緑）。

## デプロイ（git archive 方式）

手元のリポジトリで、**コミット済みの** `vps-app/` を送ります（未コミットの変更は送られません。手元で消したファイルは VPS に残るので、要らなくなったものは VPS でも消します）。

```sh
cd /d/projects/office-staff-dashboard
git archive --format=tar HEAD vps-app | ssh lineworks-vps-user 'test "$(hostname)" = srv1508169 || exit 9; rm -rf /tmp/portal-sync && mkdir -p /tmp/portal-sync && tar -x -C /tmp/portal-sync && cp -a /tmp/portal-sync/vps-app/. /opt/portal/ && rm -rf /tmp/portal-sync && echo synced'
```

イメージにタグを付けて出し、タグは `.env` の `APP_IMAGE_TAG` に書きます（コマンド行だけで渡すと、後の `docker compose up -d` で古いタグに戻ります）。

```sh
TAG=$(git rev-parse --short HEAD)    # 手元で求める（VPS は git のフォルダではない）
ssh lineworks-vps-user 'grep -E "^APP_IMAGE_TAG=" /opt/portal/.env; sg docker -c "docker image ls portal-app"'   # 今のタグを控える
ssh lineworks-vps-user "test \"\$(hostname)\" = srv1508169 || exit 9; cd /opt/portal && sed -i 's/^APP_IMAGE_TAG=.*/APP_IMAGE_TAG=$TAG/' .env && sg docker -c 'docker compose build api' && sg docker -c 'docker compose up -d' && sg docker -c 'docker compose ps'"
```

- build と起動は時間がかかることがあります。`timeout 590 ssh ...` を裏で流します。
- 設定の値が欠けている・形が違うときは、api は起動しません（ログに名前が出ます）。
- 画面の静的ファイル（`web/static/`）は nginx が配ります。差し替えは同期だけで効きます（`expires -1`）。
- 確かめ: `sg docker -c "docker compose exec -T web wget -qO- http://127.0.0.1/healthz"` が `{"ok":true,"env":"staging","sheet_cache_age_s":…}`（まだ誰も開いていなければ `null`）。外から `curl -s https://portal.lineworks-local.net/healthz` が 200。
- 入口の確かめ（curl）: `/` 302（ログインへ）、`/icon/<id>` 401（未ログイン）、`/auth/login` 302（`hd`・PKCE・state・nonce 付き）、CSP（`frame-ancestors` が `.env` の値、`frame-src` が実装仕様 3 章の値）などのヘッダ。
- 初めて出すとき・`PORTAL_NET_SUBNET` を変えたときは `docker compose down` → `up -d` でネットワークを作り直します（volume `portal-data` は消えません。`down -v` は使いません）。

## テスト

手元（Windows）:

```sh
cd vps-app/api
py -3.13 -m venv .venv            # 初回だけ（.venv は git に入れない）
.venv/Scripts/python -m pip install -r requirements-dev.txt
.venv/Scripts/python -m pytest -q -p no:cacheprovider
```

VPS（イメージの中）:

```sh
sg docker -c "docker build --target test -t portal-app:test /opt/portal/api"
sg docker -c "docker run --rm portal-app:test"
```

`pytest` を直接呼ぶと `app` が見つからずに止まることがあります（`python -m pytest` で呼ぶ）。nginx・compose の設定のテストは、イメージの中ではファイルが無いので飛ばされます（手元で回す）。結果の最後の行（passed/failed の数）まで読みます。

## ロールバック

### アプリの版を戻す

```sh
cd /opt/portal
sg docker -c "docker image ls portal-app"          # 前のタグを探す
sed -i 's/^APP_IMAGE_TAG=.*/APP_IMAGE_TAG=<前のタグ>/' .env
sg docker -c "docker compose up -d api"
```

### GAS 版へ戻す

ポータルは読むだけなので、データの戻しはありません。GAS 版（今の本番の deploymentId）は残したままにしておき、案内する URL を GAS 版に戻すだけです。EMBED_TABS は GAS 版が読まないので、そのままでかまいません。

## 確かめること

- 外からの死活監視
- この手順書を VPS で読むだけのリハーサルを 1 回行う
