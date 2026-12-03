# 社内ポータル（社内ダッシュボード）VPS 移行計画書（下書き・段階 0）

2026-12-03 作成。下調べの結果と、オーナーに決めてもらうことをまとめる。決定が入ったら 9 章に書き足す。

## 1. 結論（案）

- 社内ポータル（GAS の Web アプリ）を VPS へ移し、`https://〇〇.lineworks-local.net` で開けるようにする。
- 移す理由: ポータルの超特大カード（key `business_trip`）が、別の GAS アプリを iframe で埋め込み、その中のタブで「出張管理ボード／会議室予約／車両予約／お弁当予約」を切り替えている。この 4 つは VPS へ移行中で、移った後は GAS（`*.googleusercontent.com`）の枠の中ではログインの cookie が届かず、今の形で映せなくなる見込み。ポータルも `lineworks-local.net` に置けば同じサイトの中の埋め込みになり、映せる（お弁当の計画書 4-2・決定 #3 と同じ考え）。
- 作りは今と同じ（カードの並び・大きさ・アイコン・開き方）。自由度を上げる範囲は 9 章で決める。

## 2. 今の作り（確認済み）

| 項目 | 値 |
|---|---|
| GAS scriptId | `14cIfzsfoEb2Fn-VfjfsXU4zsiWJglHeLkxCKGhKLVlweVJAytemiMxaY`（`.clasp.json`） |
| 本番 deploymentId・版 | `AKfycbx2eyJMOYP9o--GPBuhY-pj071IIR6Kqb_0xALwwNzdLQZux0dIAlL3P9EoCucnzXA` @18（ほかに @HEAD） |
| 持ち主 | `imaizumi@lineworks-local.info`（clasp で確認） |
| 公開 | 自分として実行・ドメイン内（`appsscript.json`） |
| データ | スプレッドシート「社内ダッシュボード」`1DdhbJuz-zyS_2pKcM8y6Xf2pHofuzwNDgoW9eWcB0yg`。SETTINGS（A=項目名、B=値）と APP_MASTER（3 行目が見出し、4 行目から） |
| 画面 | `src/Index.html` 1 枚。カードの大きさ 8 種（small/wide/xwide/tall/full/halffull/big/superbig）、開き方 3 種（new_tab/same_tab/embed） |
| 書き込み | なし（読むだけのアプリ。メール・PDF・トリガーなし） |

APP_MASTER の表示中の行（2026-12-03 に gviz で読んだ。読むだけ）:

| sort | key | label | url | layout | open_mode |
|---|---|---|---|---|---|
| 1 | daily_report | 作業日報管理 | daily-report.lineworks-local.net | small | new_tab |
| 2 | overtime_request | 残業・休日出勤申請 | overtime.lineworks-local.net | small | same_tab |
| 3 | leave_request | 休暇届け申請 | leave.lineworks-local.net | small | same_tab |
| 5 | production_board | DOVE-出図図面管理 | dove.lineworks-local.net | small | same_tab |
| 6 | ceo_schedule | 社長予定 | GAS `AKfycbxbDym…` | small | same_tab |
| 7 | business_trip | 出張管理ボード／会議室予約／車両予約／お弁当予約 | GAS `AKfycbxjWGi…` | superbig | **embed** |
| 13 | chat＆meet | 社内ビデオ電話＿ＬＷＭｅｅｔ＿見せて伝える | GAS `AKfycbwEd57…` | xwide | same_tab |
| 15 | ズメーン | 図面管理アプリ「ズメーン」 | zume-n.com | xwide | new_tab |
| 12 | Electrical-Work-Scheduling | 電気工事スケジューラー | GAS `AKfycbyD1YK…` | xwide | same_tab |
| 13 | Team Task Management | 技術部タスク管理 | GAS `AKfycbwgIMK…` | small | same_tab |
| 9 | Job Parts Request | 工番購入部品申請 | parts.lineworks-local.net | xwide | same_tab |
| 10 | Supplies Request App | 貯蔵品購入部品申請 | supplies.lineworks-local.net | small | same_tab |
| 8 | Stock Viewer | STOCKー在庫管理 | zaiko.lineworks-local.net | halffull | same_tab |
| 150 | cafetamu | cafe Tamu ＆ cafe みゆき | GAS `AKfycbwShxx…` | full | same_tab |
| 13 | workreport | デジタル作業書 | work-report.lineworks-local.net | small | same_tab |
| — | Production-Schedule-Viewer | 生産工程ビューア | psv.lineworks-local.net | small | same_tab |

sort 170〜500 に label 空の行が多数ある（画面には出ない）。status 列は一部の行で空に見えた【要確認：gviz の表示の都合か、実際に空か】。

## 3. 埋め込みの中のタブ（確認済み・一部未調査）

- 超特大カードの url は GAS の Web アプリ `AKfycbxjWGi…`。中に Material アイコンつきのタブが 4 つ（flight 出張管理ボード／meeting_room 会議室予約／directions_car 車両予約／restaurant_menu お弁当予約）。
- **この入れ物の GAS のソースは、手元のリポジトリで見つかっていない**（`D:\projects` を deploymentId で検索して 0 件、clasp の一覧にもない。スプレッドシートに付いたスクリプトの見込み）。次に探す。
- 中身の 4 アプリはそれぞれ別のセッションで VPS 移行中:

| タブ | 移行先 URL | リポジトリ | 埋め込みへの備え |
|---|---|---|---|
| 出張管理ボード（外出記入板） | `inout.lineworks-local.net` | `D:\projects\office-toolset\-inout-board` | 【要確認】 |
| 会議室予約 | `rooms.lineworks-local.net` | `D:\projects\office-toolset\calendar_booking_system` | 【要確認】 |
| 車両予約 | `car.lineworks-local.net` | `D:\projects\car-management-system` | 【要確認】 |
| お弁当予約 | `bento.lineworks-local.net` | `D:\projects\bento-yoyaku-app` | あり（`FRAME_ANCESTORS`、枠の中で未ログインなら `target="_top"` のログインボタン） |

## 4. 移行先の構成（案）

- 前の移行と同じ VPS `srv1508169`、`/opt/〇〇`、Cloudflare Tunnel、FastAPI＋nginx。ポータルは読むだけなので DB を持たない案も取れる（9 章で決める）。
- タブの入れ物はポータルの中に作り直す（超特大カードの中に 4 タブ、各タブは VPS 版のアプリを iframe で表示）。
- 4 アプリの CSP `frame-ancestors` に新しいポータルの URL を足してもらう（各アプリの担当セッションへ連絡）。
- 公開 URL の名前・ログインの要否・設定の置き場はオーナーに決めてもらう。

## 9. オーナーに決めてもらうこと

| # | 項目 | おすすめ | 決定 |
|---|---|---|---|
| 1 | 公開 URL | `portal.lineworks-local.net` | **`portal`**（2026-12-03 オーナー） |
| 2 | カードとタブの設定の置き場 | 今の APP_MASTER のまま（タブの設定もシートに足す） | **今の表のまま**（2026-12-03 オーナー） |
| 3 | ログイン | Google ログイン（埋め込むアプリが要るため） | **Google ログインあり**（2026-12-03 オーナー） |
| 4 | 自由度を上げたいところ | — | **とりあえず今のまま**（2026-12-03 オーナー。後で決める） |
| 5 | 切り替えの順番と古い URL | ポータルを先に出し、古い GAS の URL は新しいポータルへ自動で移す | **そのとおり**（2026-12-03 オーナー）。オーナーの心配は「社員全員のポータルの URL を入れ替える手間」。GAS の `doGet` を移転モード（新しい URL へ自動で移す）にし、期限を決めずに残すので、社員は何も変えなくてよい。4 タブは当面いまの GAS 版を映し、各アプリの切り替えの日に EMBED_TABS の url を差し替える |
| 6 | 入れ物の GAS（`AKfycbxjWGi…`）のソース | 探す | **上田が探す**（2026-12-03 オーナー）。見つからなくても、ポータル側でタブを作り直すので進められる |

## 6. 4 タブのアプリを切り替える日の順番（2026-12-03、4 件の担当と合意）

ポータルの VPS 版が先に本番になっている前提。各アプリ（出張管理ボード・会議室・車両・お弁当）の切り替えの日は次の順にする。

1. 古い GAS を移転モードにする（書き込みは断る）。ポータルの枠の中では、自動でポータル全体を移さない（案内と `target="_blank"` のボタンだけ）。直接開いた人は今までどおり自動で移る。
2. 最終の移行と照合の後、新しいアプリの `FRAME_ANCESTORS` に `https://portal.lineworks-local.net` を入れて本番で起動する。
3. 担当から上田（ポータル）へ連絡 → 上田が EMBED_TABS の url を新しい URL に差し替え、映ることを確かめて返事する。

1〜3 の約 10 分は、ポータルのタブに移転の案内が出る。最初に案に出した「EMBED_TABS を先に替える」順は取り消した（古い GAS と新アプリの両方で書けてしまい、データが 2 か所に分かれるため。車両の担当の指摘）。

## 7. 古い GAS 版のポータルを新しいポータルへ移す（転送モード）

9 章の決定 5 のための仕組み。古いポータルの URL（ブックマーク・Google サイトの埋め込み）を開いた人を、新しいポータルへ移す。社員は URL を入れ替えなくてよい。

- 作り: `src/Cutover.gs`。スクリプトプロパティ `CUTOVER_URL` に値が入っている間、`doGet` はダッシュボードの代わりに小さなページを返す。ページは画面全体（`window.top`）を新しい URL へ移そうとし、あわせて「新しい社内ポータルを開く」ボタン（`target="_top"`）を出す。
- `CUTOVER_URL` が空・無いときは、今までとまったく同じ動き。値が `https://` の URL の形でないとき（例 `on`）は、既定の `https://portal.lineworks-local.net/` へ送る。
- 自動の移動は、ブラウザが止めることがある（GAS の画面は Google の枠の中の iframe で動き、クリックなしで画面全体を移すのを Chrome などが止める）。止められたときはボタンが残るので、押せば移れる。どちらになるかは、入れた後に実際のブラウザで確かめる（未確認）。
- スクリプトプロパティは、すべてのデプロイ（版）で共通。`Cutover.gs` の無い今の版は `CUTOVER_URL` を読まないので、値を入れても今の本番は変わらない。

### 入れる前の準備（ディレクターが、オーナーの許可を得てから行う）

1. `src/` を GAS へ送る（`clasp push`）。この時点では本番のデプロイは前の版のまま。
2. 確かめ（任意）: `CUTOVER_URL` を入れて、テスト用の URL（`/dev`。エディタの権限がある人だけ開ける）で転送ページが出ることを見る。見たら `CUTOVER_URL` を消す。
3. 今の本番のデプロイ（同じ deploymentId）に新しい版を出す。`CUTOVER_URL` が無いので、見た目も動きも今と同じ。開いて今のダッシュボードが出ることを確かめる。

### 入れる（切り替えの日。新しいポータルが本番になった後）

- GAS エディタの「プロジェクトの設定」→「スクリプト プロパティ」で、`CUTOVER_URL` = `https://portal.lineworks-local.net/` を足して保存する。すぐ効く（デプロイのし直しは要らない）。
- 古い URL を直接開いたとき、Google サイトの埋め込みから開いたときの両方で、新しいポータルへ移れる（自動、またはボタン）ことを確かめる。

### 外す（戻すとき）

- 同じ画面で `CUTOVER_URL` を消す（または値を空にする）。すぐ今のダッシュボードに戻る。デプロイのし直しは要らない。

| 7 | 4 タブのアプリとポータルの切り替えの順 | ポータルと同じ日に揃える | **ポータルが本番になってから、または同じ日**（2026-12-03 オーナー。会議室の「準備ができしだい日中でも」の決定を受けて確認）。4 件の担当に連絡済み |

## 8. 進み具合（2026-12-03 21:40）

- ステージング: `https://portal.lineworks-local.net`（VPS `/opt/portal`、タグ `ee8fa2b`、Tunnel `portal-vps`、OAuth クライアント `Internal Portal (VPS)`）。委任の許可は済み（オーナー、21:25 ごろ）。
- Edge で確かめたこと: 今の GAS の 4 タブの入れ物（`AKfycbxjWGi…`）を新しいポータルの枠に入れても表示される（出張管理ボードの表が出た）。アイコンは 16 枚とも表示（GAS 版では出ていなかった）。
- ステージングだけ `EMBED_TABS_OVERRIDE` で 4 タブを新しい URL（inout / rooms / car / bento）にして、出張管理ボードの VPS 版がタブに出ることを確かめた。本番のシートは書き換えていない。
- アイコン 16 枚はマイドライブの一番上にある。専用フォルダ「社内ポータル_アイコン」へ移す（決定 8、2026-12-03 オーナー。ファイル ID は変わらない）。移したら `ICON_FOLDER_IDS` にそのフォルダの ID を書く。
- 本番にするときは EMBED_TABS を足さず、今の GAS の入れ物をそのまま埋め込む（表示を確かめ済み）。最初のアプリの切り替えの日に、EMBED_TABS を 4 行で足す（残り 3 つは今の GAS の URL。各担当に聞く）。

| 8 | アイコンの置き場 | 専用フォルダに移す | **専用フォルダに移す（上田がブラウザで行う）**（2026-12-03 オーナー） |
