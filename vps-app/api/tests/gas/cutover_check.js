// src/Code.gs + src/Cutover.gs を node の vm で読み、doGet の動きを確かめる（GAS には触らない）
const fs = require("fs");
const vm = require("vm");
const path = require("path");
const assert = require("assert");
const src = process.argv[2];

function run(propValue, propThrows) {
  const log = [];
  let frame = null;
  const out = (html) => ({
    html, title: "", setTitle(t) { this.title = t; return this; },
    setXFrameOptionsMode(m) { frame = m; this.frame = m; return this; },
  });
  const ctx = {
    Logger: { log: (m) => log.push(m) },
    PropertiesService: { getScriptProperties: () => ({ getProperty: (k) => {
      if (propThrows) throw new Error("boom");
      assert.strictEqual(k, "CUTOVER_URL"); return propValue; } }) },
    HtmlService: {
      XFrameOptionsMode: { ALLOWALL: "ALLOWALL" },
      createHtmlOutput: (h) => out(h),
      createTemplateFromFile: () => ({ evaluate: () => out("<DASHBOARD>") }),
    },
    SpreadsheetApp: { getActiveSpreadsheet: () => ({ getSheetByName: () => null }) },
    Utilities: { formatDate: () => "2026-12-03 10:00" },
    Session: { getScriptTimeZone: () => "Asia/Tokyo" },
  };
  vm.createContext(ctx);
  const code = ["Code.gs", "Cutover.gs"].map((f) => fs.readFileSync(path.join(src, f), "utf8")).join("\n");
  vm.runInContext(code + "\n;globalThis.__r = doGet({parameter:{}});", ctx);
  return { r: ctx.__r, log };
}

// 1) 空・無い・読めない → 今までと同じ（ダッシュボードまたは元のエラーページ。転送ページではない）
for (const [v, t] of [[null, false], ["", false], ["   ", false], [null, true]]) {
  const { r } = run(v, t);
  assert(!r.html.includes("新しいアドレスへ移りました"), "normal path for " + v);
}
// 2) URL → 転送ページ
let { r } = run("https://portal.lineworks-local.net/", false);
assert(r.html.includes('href="https://portal.lineworks-local.net/" target="_top"'));
assert(r.html.includes('window.top.location.replace(u)'));
assert.strictEqual(r.frame, "ALLOWALL");
// インラインの script が JS として正しい
const script = r.html.match(/<script>([\s\S]*?)<\/script>/)[1];
new vm.Script(script);
// 3) 形の違う値 → 既定の URL
({ r } = run("on", false));
assert(r.html.includes('href="https://portal.lineworks-local.net/"'));
({ r } = run('https://x"><script>alert(1)</script>', false));
assert(!r.html.includes("alert(1)") && r.html.includes('href="https://portal.lineworks-local.net/"'));
({ r } = run("javascript:alert(1)", false));
assert(!r.html.includes("javascript:"));
// 4) 別の URL もそのまま使える
({ r } = run("https://example.lineworks-local.net/x?a=1&b=2", false));
assert(r.html.includes('href="https://example.lineworks-local.net/x?a=1&amp;b=2"'));
assert(r.html.includes('"https://example.lineworks-local.net/x?a=1&b=2"'));
console.log("ok");
