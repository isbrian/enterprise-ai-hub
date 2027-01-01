/*
 * AI 嵌入元件：給既有系統（VB.NET/Java + jQuery 頁面）用的漸進式導入方式。
 * 用法：在舊頁面加一行 <script src="/static/ai-widget.js" data-api-base=""></script>
 * 不依賴 CDN：有 jQuery 就用 jQuery，沒有就用原生 fetch/DOM，兩條路都能跑。
 */
(function () {
  "use strict";
  var script = document.currentScript;
  var apiBase = (script && script.getAttribute("data-api-base")) || "";

  function mount() {
    var box = document.createElement("div");
    box.id = "ai-hub-widget";
    box.innerHTML =
      '<div style="border:2px solid #2563eb;border-radius:8px;padding:12px;max-width:520px;' +
      'font-family:system-ui,sans-serif;background:#eff6ff">' +
      '<strong>AI 助理（智慧中台元件）</strong>' +
      '<div style="margin:8px 0"><input id="ai-hub-input" size="36" ' +
      'value="查 A 據點 SKU-001 的庫存"> <button id="ai-hub-send">詢問</button></div>' +
      '<div id="ai-hub-reply" style="white-space:pre-wrap"></div></div>';
    document.body.appendChild(box);

    function ask() {
      var message = document.getElementById("ai-hub-input").value;
      var reply = document.getElementById("ai-hub-reply");
      reply.textContent = "查詢中…";
      var done = function (data) { reply.textContent = data.reply || JSON.stringify(data); };
      var fail = function (err) { reply.textContent = "查詢失敗：" + err; };
      if (window.jQuery) {
        window.jQuery.ajax({
          url: apiBase + "/agent/run", method: "POST",
          contentType: "application/json",
          data: JSON.stringify({ message: message })
        }).done(done).fail(function (xhr) { fail(xhr.status); });
      } else {
        fetch(apiBase + "/agent/run", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ message: message })
        }).then(function (r) { return r.json(); }).then(done).catch(fail);
      }
    }
    document.getElementById("ai-hub-send").addEventListener("click", ask);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", mount);
  } else {
    mount();
  }
})();
