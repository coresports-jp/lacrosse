// LAX FIELD — 日本時間の今日を基準に「本日／終了」表示を更新し、大会日程を絞り込む。
(function () {
  "use strict";

  // 日本時間の今日（YYYY-MM-DD）。閲覧者の端末のタイムゾーンに依存しない。
  function todayJST() {
    var parts = new Intl.DateTimeFormat("en-CA", {
      timeZone: "Asia/Tokyo", year: "numeric", month: "2-digit", day: "2-digit"
    }).formatToParts(new Date());
    var o = {};
    parts.forEach(function (p) { o[p.type] = p.value; });
    return o.year + "-" + o.month + "-" + o.day;
  }

  var today = todayJST();

  function whenOf(date) {
    if (date > today) return "upcoming";
    if (date === today) return "today";
    return "finished";
  }

  // ビルド後に日付が進んでも、表示が日本時間の今日に合うよう更新する
  document.querySelectorAll("[data-date]").forEach(function (el) {
    var w = whenOf(el.getAttribute("data-date"));
    el.classList.remove("when-upcoming", "when-today", "when-finished");
    el.classList.add("when-" + w);
    el.setAttribute("data-when", w);
    var badge = el.querySelector("[data-when-badge]");
    if (badge) badge.textContent = { today: "本日開催", finished: "終了", upcoming: "" }[w];
  });

  // トップの「直近の大会」：終了したものは隠す
  document.querySelectorAll("[data-hide-finished]").forEach(function (box) {
    var visible = 0;
    box.querySelectorAll(".fixture").forEach(function (f) {
      var hide = f.getAttribute("data-when") === "finished";
      f.hidden = hide;
      if (!hide) visible++;
    });
    var empty = document.querySelector("[data-empty-upcoming]");
    if (empty) empty.hidden = visible > 0;
  });

  // 大会日程の絞り込み
  var list = document.getElementById("events");
  if (!list) return;
  var region = document.getElementById("region");
  var when = document.getElementById("when");
  var empty = document.getElementById("empty");
  var count = document.getElementById("result-count");
  var catButtons = Array.prototype.slice.call(document.querySelectorAll('[data-filter="cat"]'));
  var state = { cat: "", region: "", when: "upcoming" };

  var params = new URLSearchParams(location.search);
  ["cat", "region", "when"].forEach(function (k) { if (params.has(k)) state[k] = params.get(k); });

  function apply(push) {
    var shown = 0;
    list.querySelectorAll(".fixture").forEach(function (f) {
      var ok = (!state.cat || f.dataset.category === state.cat) &&
        (!state.region || f.dataset.region === state.region) &&
        (!state.when ||
          (state.when === "upcoming" && f.dataset.when !== "finished") ||
          (state.when === "finished" && f.dataset.when === "finished"));
      f.hidden = !ok;
      if (ok) shown++;
    });
    empty.hidden = shown !== 0;
    count.textContent = shown + "件の大会";
    catButtons.forEach(function (b) { b.setAttribute("aria-pressed", String(b.dataset.value === state.cat)); });
    region.value = state.region;
    when.value = state.when;
    if (push) {
      var q = new URLSearchParams();
      if (state.cat) q.set("cat", state.cat);
      if (state.region) q.set("region", state.region);
      if (state.when !== "upcoming") q.set("when", state.when);
      var s = q.toString();
      history.replaceState(null, "", location.pathname + (s ? "?" + s : ""));
    }
  }

  catButtons.forEach(function (b) {
    b.addEventListener("click", function () { state.cat = b.dataset.value; apply(true); });
  });
  region.addEventListener("change", function () { state.region = region.value; apply(true); });
  when.addEventListener("change", function () { state.when = when.value; apply(true); });
  document.getElementById("reset").addEventListener("click", function () {
    state = { cat: "", region: "", when: "upcoming" }; apply(true);
  });
  apply(false);
})();

// 次の試合までのカウントダウン（日本時間の開始時刻から計算。JSがなくても日時は表示される）
(function () {
  "use strict";
  var card = document.querySelector("[data-start]");
  var out = card && card.querySelector("[data-countdown]");
  if (!out) return;
  var start = new Date(card.getAttribute("data-start")).getTime();
  function pad(n) { return (n < 10 ? "0" : "") + n; }
  function tick() {
    var diff = start - Date.now();
    if (diff <= 0) {
      out.textContent = diff > -4 * 3600 * 1000 ? "本日開催中（試合状況は公式でご確認ください）" : "";
      return false;
    }
    var d = Math.floor(diff / 86400000), h = Math.floor(diff / 3600000) % 24, m = Math.floor(diff / 60000) % 60;
    out.innerHTML = "開始まで " + (d ? "<b>" + d + "</b>日 " : "") + "<b>" + pad(h) + "</b>時間 <b>" + pad(m) + "</b>分";
    return true;
  }
  if (tick()) setInterval(tick, 30000);
})();

// 共有ボタン（端末の共有機能。なければURLをコピー）
(function () {
  "use strict";
  document.querySelectorAll("[data-share]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var data = { title: document.title, url: location.href };
      if (navigator.share) { navigator.share(data).catch(function () {}); return; }
      if (navigator.clipboard) {
        navigator.clipboard.writeText(location.href).then(function () {
          btn.textContent = "URLをコピーしました";
          setTimeout(function () { btn.textContent = "共有"; }, 2000);
        });
      }
    });
  });
})();

// 数字のカウントアップ（画面に入ったとき。動きを減らす設定ではそのまま表示）
(function () {
  "use strict";
  var els = document.querySelectorAll("[data-count]");
  if (!els.length || !("IntersectionObserver" in window)) return;
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  var io = new IntersectionObserver(function (entries) {
    entries.forEach(function (en) {
      if (!en.isIntersecting) return;
      io.unobserve(en.target);
      var el = en.target, to = parseInt(el.getAttribute("data-count"), 10), t0 = null;
      function step(ts) {
        if (t0 === null) t0 = ts;
        var p = Math.min(1, (ts - t0) / 900);
        el.textContent = String(Math.round(to * (1 - Math.pow(1 - p, 3))));
        if (p < 1) requestAnimationFrame(step);
      }
      el.textContent = "0";
      requestAnimationFrame(step);
    });
  }, { threshold: 0.4 });
  els.forEach(function (el) { io.observe(el); });
})();

// 記事一覧：種類で絞り込み（?type= でURLに残す）
(function () {
  "use strict";
  var buttons = Array.prototype.slice.call(document.querySelectorAll("[data-type-filter]"));
  var list = document.getElementById("posts");
  if (!buttons.length || !list) return;
  function apply(type, push) {
    list.querySelectorAll(".post-card").forEach(function (c) { c.hidden = !!type && c.getAttribute("data-type") !== type; });
    buttons.forEach(function (b) { b.setAttribute("aria-pressed", String(b.getAttribute("data-type-filter") === type)); });
    if (push) history.replaceState(null, "", location.pathname + (type ? "?type=" + type : ""));
  }
  buttons.forEach(function (b) {
    b.addEventListener("click", function () { apply(b.getAttribute("data-type-filter"), true); });
  });
  apply(new URLSearchParams(location.search).get("type") || "", false);
})();

// 記事の読了バー
(function () {
  "use strict";
  var bar = document.querySelector(".read-progress");
  var body = document.querySelector(".article");
  if (!bar || !body) return;
  function update() {
    var r = body.getBoundingClientRect();
    var total = r.height - window.innerHeight;
    var p = total > 0 ? Math.min(1, Math.max(0, -r.top / total)) : 1;
    bar.style.setProperty("--p", p.toFixed(3));
  }
  window.addEventListener("scroll", update, { passive: true });
  update();
})();
