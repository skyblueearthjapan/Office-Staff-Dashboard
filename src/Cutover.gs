/**
 * Cutover.gs - VPS 版の社内ポータルへの切り替え（転送モード）
 *
 * スクリプトプロパティ CUTOVER_URL に値が入っている間は、doGet がダッシュボードの代わりに
 * 「新しいポータルへ移る」小さなページを返す。ブックマークや Google サイトの埋め込みから古い URL を開いた人も、
 * 新しいポータルへ移れるようにするため（移行計画 9 章の決めごと 5）。
 * - ページは画面全体（window.top）を新しい URL へ移そうとする。ブラウザが止めたとき用に、
 *   target="_top" の大きなリンクも出す（押せば必ず移れる）。
 * - CUTOVER_URL が空・無いときは、今までとまったく同じ動き（doGet は今のダッシュボードを返す）。
 * - CUTOVER_URL が https:// の URL の形でないとき（例: on）は、既定の CUTOVER_DEFAULT_URL へ送る。
 *
 * 入れる・外すは、GAS エディタの「プロジェクトの設定」→「スクリプト プロパティ」で行う（手順は docs/vps-migration-plan.md）。
 * 画面から google.script.run で呼べないよう、ここの関数はすべて名前の最後に _ を付ける。
 */

const CUTOVER_URL_KEY = "CUTOVER_URL";
const CUTOVER_DEFAULT_URL = "https://portal.lineworks-local.net/";
const CUTOVER_URL_PATTERN = /^https:\/\/[^\s"'<>\\()]+$/;

/**
 * 転送先の URL。転送モードでなければ ""。
 * プロパティを読めないときも ""（今までと同じ動きを優先する）。
 */
function getCutoverUrl_() {
  let value = "";
  try {
    value = String(PropertiesService.getScriptProperties().getProperty(CUTOVER_URL_KEY) || "").trim();
  } catch (err) {
    Logger.log("getCutoverUrl_: " + err);
    return "";
  }
  if (!value) return "";
  if (!CUTOVER_URL_PATTERN.test(value)) {
    Logger.log("getCutoverUrl_: " + CUTOVER_URL_KEY + " が URL の形ではないため、既定の " + CUTOVER_DEFAULT_URL + " を使います");
    return CUTOVER_DEFAULT_URL;
  }
  return value;
}

/**
 * 転送のページ。GAS の画面は iframe の中で動くので、画面全体を移すには window.top を使う。
 * 自動の移動はブラウザが止めることがある（クリックなしの window.top の移動）ため、target="_top" のリンクも必ず出す。
 */
function renderCutoverPage_(url) {
  const safeUrl = escapeHtml_(url);
  const jsUrl = JSON.stringify(url).replace(/</g, "\\u003c");
  const html = [
    '<!DOCTYPE html><html lang="ja"><head><meta charset="utf-8">',
    '<meta name="viewport" content="width=device-width, initial-scale=1">',
    '<base target="_top">',
    "<style>",
    "body{font-family:sans-serif;margin:40px 16px;line-height:1.7;color:#222;text-align:center;background:#EAF5EE}",
    ".go{display:inline-block;padding:16px 32px;font-size:20px;font-weight:bold;color:#fff;background:#3E8E6D;",
    "border-radius:8px;text-decoration:none}",
    ".url{font-size:14px;color:#555;word-break:break-all}",
    "</style></head><body>",
    '<h1 style="font-size:20px">社内ポータルは新しいアドレスへ移りました</h1>',
    "<p>自動で移らないときは、下のボタンを押してください。</p>",
    '<p><a class="go" href="' + safeUrl + '" target="_top">新しい社内ポータルを開く</a></p>',
    '<p class="url">新しいアドレス: ' + safeUrl + "<br>ブックマークはそのままでも使えますが、差し替えておくと速く開けます。</p>",
    "<script>",
    "(function(){var u=" + jsUrl + ";",
    // 止められたら何もしない（この iframe の中で開き直すと、新しいポータルは埋め込みを断るので白くなる。ボタンを残す）
    "try{window.top.location.replace(u);}catch(e){}})();",
    "</script>",
    "</body></html>",
  ].join("");
  return HtmlService.createHtmlOutput(html)
    .setTitle("社内ポータル（移転しました）")
    .setXFrameOptionsMode(HtmlService.XFrameOptionsMode.ALLOWALL);
}
