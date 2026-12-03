/*
 * 社内ポータル VPS 版の画面の JS（CSP の script-src 'self' のため、インラインの script は使わない）。
 *
 * タブ付きの埋め込みカード（実装仕様 2-1）:
 * - 最初のタブの iframe は api が src 付きで描く（JS が無くても出るように）。ほかのタブは初めて出すときに
 *   読み込む（src は data-src から入れる）。覚えたタブを出すときも同じ。
 * - 一度読み込んだタブは、切り替えても消さない（隠すだけ。入力中の内容を失わないため）。
 * - 最後に選んだタブを localStorage に覚え、次に開いたときはそのタブを出す。
 * - 各タブの「別のタブで開く」リンクは、選ばれているタブの分だけ見せる。
 */
(function () {
  "use strict";

  var STORAGE_PREFIX = "portal.embedTab.";

  function readSaved(key) {
    try {
      return window.localStorage.getItem(STORAGE_PREFIX + key);
    } catch (e) {
      return null; // localStorage が使えない（プライベートモードなど）
    }
  }

  function writeSaved(key, value) {
    try {
      window.localStorage.setItem(STORAGE_PREFIX + key, value);
    } catch (e) {
      /* 覚えられなくても動きは変えない */
    }
  }

  function setupTabbedCard(card) {
    var key = card.getAttribute("data-tabs-key") || "";
    var tabs = Array.prototype.slice.call(card.querySelectorAll(".tab[data-tab]"));
    var frames = Array.prototype.slice.call(card.querySelectorAll("iframe[data-tab]"));
    var links = Array.prototype.slice.call(card.querySelectorAll(".tabOpen[data-tab]"));
    if (!tabs.length) return;

    function select(index, remember) {
      tabs.forEach(function (tab, i) {
        var on = i === index;
        tab.setAttribute("aria-selected", on ? "true" : "false");
        tab.setAttribute("tabindex", on ? "0" : "-1");
      });
      frames.forEach(function (frame, i) {
        if (i === index) {
          if (!frame.getAttribute("src")) {
            frame.setAttribute("src", frame.getAttribute("data-src"));
          }
          frame.hidden = false;
        } else {
          frame.hidden = true;
        }
      });
      links.forEach(function (link, i) {
        link.hidden = i !== index;
      });
      if (remember) {
        writeSaved(key, tabs[index].getAttribute("data-tab-name") || "");
      }
    }

    tabs.forEach(function (tab, i) {
      tab.addEventListener("click", function () {
        select(i, true);
      });
      // 左右の矢印キーでタブを移る（WAI-ARIA のタブの決まり）
      tab.addEventListener("keydown", function (ev) {
        var next = -1;
        if (ev.key === "ArrowRight") next = (i + 1) % tabs.length;
        if (ev.key === "ArrowLeft") next = (i - 1 + tabs.length) % tabs.length;
        if (next >= 0) {
          ev.preventDefault();
          select(next, true);
          tabs[next].focus();
        }
      });
    });

    var saved = readSaved(key);
    var start = 0;
    if (saved) {
      tabs.forEach(function (tab, i) {
        if (tab.getAttribute("data-tab-name") === saved) start = i;
      });
    }
    select(start, false);
  }

  function init() {
    var cards = document.querySelectorAll(".card.embed-card.tabbed");
    Array.prototype.forEach.call(cards, setupTabbedCard);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
