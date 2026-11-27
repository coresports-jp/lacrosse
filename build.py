#!/usr/bin/env python3
"""LAX FIELD 静的サイト生成。

原本: events.json（大会・会場・チーム・リーグ）/ sport.json / articles/*.md / site.json / templates/ / static/
生成物: dist/ （毎回削除して作り直す。手で編集しない）

使い方:
  python3 build.py              # dist/ を生成
  python3 build.py --drafts     # 下書き記事も含めて生成（確認用。公開には使わない）
  python3 build.py --serve      # 生成後 http://localhost:8000 で配信
  python3 build.py --today 2026-12-01   # 基準日（日本時間）を指定して生成（確認用）
  python3 build.py --events test.json --out /tmp/preview   # 別データで確認用に生成
"""
import argparse
import html
import json
import re
import shutil
import sys
from pathlib import Path

import laxlib as L

ROOT = L.ROOT
DIST = ROOT / "dist"
TEMPLATE = (ROOT / "templates" / "base.html").read_text(encoding="utf-8")

e = html.escape


# ---------- 共通 ----------

def short_name(series):
    name = re.sub(r"^第\d+回", "", series["name"])
    return name.replace("ラクロス", "").replace("大会", "")


def event_title(ev, series):
    return "%s %s" % (short_name(series[ev["series"]]), ev["round"])


def page(out_path, title, content, ctx, description=None, kind="page", nav=None, og_type="website"):
    depth = len(Path(out_path).parts) - 1
    root = "../" * depth
    site = ctx["site"]
    canonical = ""
    if site.get("base_url"):
        url = site["base_url"].rstrip("/") + "/" + str(out_path).replace("index.html", "")
        canonical = '<link rel="canonical" href="%s">\n' % e(url)
    values = {
        "title": e(title),
        "description": e(description or site["description"]),
        "root": root,
        "content": content.replace("{{root}}", root),
        "page_kind": kind,
        "build_date": ctx["today"].isoformat(),
        "canonical": canonical,
        "og_type": og_type,
    }
    for key in ("calendar", "teams", "venues", "notes", "guide"):
        values["nav_" + key] = ' aria-current="page"' if nav == key else ""
    out = TEMPLATE
    for k, v in values.items():
        out = out.replace("{{%s}}" % k, v)
    target = DIST / out_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(out, encoding="utf-8")
    ctx["pages"].append(str(out_path))


def ext_link(url, label, cls=""):
    c = ' class="%s"' % cls if cls else ""
    return '<a%s href="%s" rel="noopener" target="_blank">%s</a>' % (c, e(url), e(label))


def vname(ev, ctx):
    return L.venue_name(ev, ctx["venues_by_id"])


def team_link(tid, ctx):
    t = ctx["teams_by_id"][tid]
    return '<a href="{{root}}teams/%s/">%s</a>' % (tid, e(t["name"]))


def venue_html(ev, ctx):
    detail = (" " + e(ev["venue_detail"])) if ev.get("venue_detail") else ""
    return '<a href="{{root}}venues/%s/">%s</a>%s' % (ev["venue_id"], e(ctx["venues_by_id"][ev["venue_id"]]["name"]), detail)


def matchup_html(g, ctx):
    """対戦表示。チームIDがあればチーム名をチームページへのリンクにする（括弧の補足は残す）。"""
    parts = g["matchup"].split(" vs ")
    if not g.get("teams") or len(parts) != 2:
        return e(g["matchup"])
    out = []
    for part, tid in zip(parts, g["teams"]):
        name = ctx["teams_by_id"][tid]["name"]
        out.append(team_link(tid, ctx) + e(part[len(name):]) if part.startswith(name) else e(part))
    return " vs ".join(out)


def game_line(g, ctx):
    return "<li><b>%s %s</b> %s</li>" % (e(g["division"]), e(g.get("start", "")), matchup_html(g, ctx))


def result_html(g, ctx):
    r = L.game_result(g)
    if not r:
        return ""
    w, l, ws, ls = r
    note = "（%s）" % e(g["result_note"]) if g.get("result_note") else ""
    return "%s %d-%d %s%s" % (team_link(w, ctx), ws, ls, team_link(l, ctx), note)


def times_text(ev):
    return " ／ ".join("%s %s" % (g["division"], g["start"]) for g in ev.get("games", []) if g.get("start"))


def status_badges(ev, when):
    out = []
    if ev["status"] == "postponed":
        out.append('<span class="badge badge-postponed">延期</span>')
    elif ev["status"] == "cancelled":
        out.append('<span class="badge badge-cancelled">中止</span>')
    label = {"today": "本日開催", "finished": "終了", "upcoming": ""}[when]
    out.append('<span class="badge badge-when" data-when-badge>%s</span>' % label)
    return "".join(out)


def status_line(ev):
    if ev["status"] == "postponed":
        msg = "この大会は延期されました。"
        if ev.get("original_date"):
            msg += "当初の予定は%sです。" % L.fmt_date(ev["original_date"])
        if ev.get("status_note"):
            msg += ev["status_note"]
        return '<p class="status-note postponed">%s</p>' % e(msg)
    if ev["status"] == "cancelled":
        msg = "この大会は中止になりました。" + ev.get("status_note", "")
        return '<p class="status-note cancelled">%s</p>' % e(msg)
    return ""


def fixture(ev, ctx, heading="h3"):
    d = L.parse_date(ev["date"])
    when = L.event_when(ev, ctx["today"])
    series = ctx["series"]
    times = times_text(ev)
    official = ev["sources"][0]["url"]
    return """<article class="fixture status-{status} when-{when}" id="ev-{id}" data-category="{cat}" data-region="{region}" data-date="{date}" data-status="{status}">
  <time class="fx-date" datetime="{date}"><span class="md">{m}.{dd}</span><small>{y} / {wd}</small></time>
  <div class="fx-main">
    <div class="meta">{cat} <span aria-hidden="true">·</span> {region} {badges}</div>
    <{h}><a href="{{{{root}}}}events/{id}/">{title}</a></{h}>
    <p class="venue">{venue}</p>
    {times}{status_line}
  </div>
  {source}
</article>""".format(
        status=ev["status"], when=when, id=ev["id"], cat=e(ev["category"]), region=e(ev["region"]),
        date=ev["date"], m=d.month, dd="%02d" % d.day, y=d.year, wd=L.WEEKDAYS[d.weekday()],
        badges=status_badges(ev, when), h=heading, title=e(event_title(ev, series)), venue=venue_html(ev, ctx),
        times=('<p class="times">%s</p>' % e(times)) if times else "",
        status_line=status_line(ev),
        source=ext_link(official, "公式案内", "source"),
    )


# ---------- 記事（簡易Markdown） ----------

def inline(text, ctx):
    def short(m):
        kind, eid = m.group(1), m.group(2)
        ev = ctx["events_by_id"].get(eid)
        if ev is None:
            raise SystemExit("記事内の大会IDが見つかりません: %s" % eid)
        if kind == "date":
            return '<a href="{{root}}events/%s/">%s</a>' % (eid, e(L.fmt_date(ev["date"], with_year=False)))
        if kind == "venue":
            return '<a href="{{root}}venues/%s/">%s</a>' % (ev["venue_id"], e(vname(ev, ctx)))
        return m.group(0)

    parts = []
    pos = 0
    for m in L.SHORTCODE_RE.finditer(text):
        parts.append(e(text[pos:m.start()]))
        parts.append(short(m))
        pos = m.end()
    parts.append(e(text[pos:]))
    s = "".join(parts)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)",
               lambda m: '<a href="%s" rel="noopener" target="_blank">%s</a>' % (m.group(2), m.group(1)), s)
    return s


def render_markdown(body, ctx):
    body = re.sub(r"<!--.*?-->", "", body, flags=re.S)
    out, para, items = [], [], []

    def flush():
        if para:
            out.append("<p>%s</p>" % inline(" ".join(para), ctx))
            para.clear()
        if items:
            out.append("<ul>%s</ul>" % "".join("<li>%s</li>" % inline(i, ctx) for i in items))
            items.clear()

    for raw in body.splitlines():
        line = raw.strip()
        m = re.fullmatch(r"\{\{event:([a-z0-9-]+)\}\}", line)
        if not line:
            flush()
        elif m:
            flush()
            ev = ctx["events_by_id"].get(m.group(1))
            if ev is None:
                raise SystemExit("記事内の大会IDが見つかりません: %s" % m.group(1))
            out.append(event_panel(ev, ctx))
        elif line.startswith("### "):
            flush(); out.append("<h3>%s</h3>" % inline(line[4:], ctx))
        elif line.startswith("## "):
            flush(); out.append("<h2>%s</h2>" % inline(line[3:], ctx))
        elif line.startswith("- "):
            if para:
                flush()
            items.append(line[2:])
        else:
            if items:
                flush()
            para.append(line)
    flush()
    return "\n".join(out)


def event_panel(ev, ctx):
    """記事内に差し込む大会カード。日程・会場・時刻・チケット・配信は大会データから描画する。"""
    when = L.event_when(ev, ctx["today"])
    rows = [
        ("開催日", e(L.fmt_date(ev["date"]))),
        ("会場", venue_html(ev, ctx) + ("（%s）" % e(ev["venue_note"]) if ev.get("venue_note") else "")),
    ]
    games = "".join(game_line(g, ctx) for g in ev.get("games", []))
    links = []
    if ev.get("tickets"):
        links.append(ext_link(ev["tickets"]["url"], "チケット（公式案内）", "btn"))
    for s in ev.get("streaming", []):
        links.append(ext_link(s["url"], "配信：" + s["label"], "btn btn-ghost"))
    links.append(ext_link(ev["sources"][0]["url"], "公式の大会情報", "btn btn-ghost"))
    return """<aside class="event-panel status-{status} when-{when}" data-date="{date}">
  <div class="meta">{cat} · {region} {badges}</div>
  <h3><a href="{{{{root}}}}events/{id}/">{title}</a></h3>
  {status_line}
  <dl>{rows}</dl>
  {games}
  <div class="actions">{links}</div>
  <p class="fine">大会データ 確認日 {checked}</p>
</aside>""".format(
        status=ev["status"], when=when, date=ev["date"], cat=e(ev["category"]), region=e(ev["region"]),
        badges=status_badges(ev, when), id=ev["id"], title=e(event_title(ev, ctx["series"])),
        status_line=status_line(ev),
        rows="".join("<div><dt>%s</dt><dd>%s</dd></div>" % (e(k), v) for k, v in rows),
        games=('<ul class="games">%s</ul>' % games) if games else "",
        links="".join(links), checked=e(ev["checked_at"]),
    )


def article_card(a, ctx):
    d = L.parse_date(a["date"])
    return """<article class="note-card">
  <time datetime="{date}">{label}</time>
  <h3><a href="{{{{root}}}}notes/{slug}/">{title}</a></h3>
  <p>{summary}</p>
</article>""".format(date=a["date"], label=e(L.fmt_date(d)), slug=a["slug"], title=e(a["title"]),
                     summary=e(a.get("summary", "")))


# ---------- ページ ----------

def build_index(ctx):
    events = ctx["events"]
    upcoming = [ev for ev in events if L.event_when(ev, ctx["today"]) != "finished"][:4]
    up_html = "\n".join(fixture(ev, ctx) for ev in upcoming) or \
        '<p class="empty">現在、掲載している開催予定の大会はありません。</p>'
    notes = ctx["articles"][:3]
    notes_html = "\n".join(article_card(a, ctx) for a in notes) or \
        '<p class="empty">観戦メモはまだありません。</p>'
    res = latest_results(ctx)
    results_html = ""
    if res:
        results_html = """<section class="wrap section" id="results">
  <div class="section-heading"><div><p class="eyebrow">LATEST RESULTS</p><h2>最新の結果</h2></div><a class="muted-link" href="{{root}}teams/">チーム別に見る</a></div>
  <ul class="result-list">%s</ul>
</section>""" % "".join('<li><a class="rl-event" href="{{root}}events/%s/">%s %s</a><span class="rl-score"><b>%s</b> %s</span></li>' % (
            ev["id"], e(L.fmt_date(ev["date"], with_year=False)), e(event_title(ev, ctx["series"])), e(g["division"]), result_html(g, ctx))
            for ev, g in res)
    content = """<section class="hero">
  <div class="wrap hero-inner">
    <p class="eyebrow">JAPAN LACROSSE GUIDE</p>
    <h1>ラクロスを、<br>観に行こう<span>。</span></h1>
    <p class="intro">大学・クラブの全国大会の日程と観戦情報。<br>いつ、どこで観られるかをまとめています。</p>
    <div class="hero-actions"><a class="primary" href="{{root}}calendar/">大会日程を見る</a><a class="secondary" href="{{root}}guide/">はじめての観戦</a></div>
  </div>
</section>
<section class="wrap section" id="upcoming">
  <div class="section-heading"><div><p class="eyebrow">NEXT MATCHES</p><h2>直近の大会</h2></div><a class="muted-link" href="{{root}}calendar/">すべての日程</a></div>
  <div class="fixtures" data-hide-finished>%s</div>
  <p class="empty" data-empty-upcoming hidden>現在、掲載している開催予定の大会はありません。<a href="{{root}}calendar/?when=finished">終了した大会</a></p>
</section>
%s
<section class="wrap section" id="notes">
  <div class="section-heading"><div><p class="eyebrow">WEEKEND NOTES</p><h2>今週末の観戦メモ</h2></div><a class="muted-link" href="{{root}}notes/">記事一覧</a></div>
  <div class="note-grid">%s</div>
</section>
<section class="guide-band">
  <div class="wrap section guide-teaser">
    <div><p class="eyebrow">FIRST GAME</p><h2>はじめてのラクロス観戦</h2>
    <p>大会の選び方、チケットと会場の確認、試合の見どころを3つのステップで紹介します。</p></div>
    <a class="primary" href="{{root}}guide/">観戦ガイドを読む</a>
  </div>
</section>""" % (up_html, results_html, notes_html)
    page("index.html", "%s｜%s" % (ctx["site"]["title"], ctx["site"]["tagline"]), content, ctx, kind="home")


def build_calendar(ctx):
    events = ctx["events"]
    regions = []
    for ev in events:
        if ev["region"] not in regions:
            regions.append(ev["region"])
    cats = [c for c in L.CATEGORIES if any(ev["category"] == c for ev in events)]
    cat_buttons = '<button type="button" data-filter="cat" data-value="" aria-pressed="true">すべて</button>' + "".join(
        '<button type="button" data-filter="cat" data-value="%s" aria-pressed="false">%s</button>' % (e(c), e(c)) for c in cats)
    region_opts = '<option value="">すべて</option>' + "".join('<option value="%s">%s</option>' % (e(r), e(r)) for r in regions)
    items = "\n".join(fixture(ev, ctx) for ev in events)
    content = """<section class="wrap section page-head">
  <p class="eyebrow">MATCH CALENDAR</p>
  <h1>大会日程</h1>
  <p class="lead">大学・クラブの全国大会を開催日順に掲載しています。日付は日本時間です。延期・中止は一覧にラベルで表示します。</p>
</section>
<section class="wrap section" id="schedule">
  <form class="filters" aria-label="大会の絞り込み" onsubmit="return false">
    <div class="filter-group"><span class="filter-label">区分</span><div class="tabs" role="group" aria-label="区分">%s</div></div>
    <label class="filter-group"><span class="filter-label">開催地</span><select id="region" name="region">%s</select></label>
    <label class="filter-group"><span class="filter-label">時期</span><select id="when" name="when">
      <option value="upcoming">開催予定</option><option value="finished">終了</option><option value="">すべて</option></select></label>
  </form>
  <p class="result-count" id="result-count" aria-live="polite"></p>
  <div class="fixtures" id="events">%s</div>
  <p class="empty" id="empty" hidden>条件に合う大会はありません。絞り込み条件を変更してください。<button type="button" id="reset" class="linkish">条件をリセット</button></p>
  <p class="fine">掲載対象は編集部が公式発表を確認した大会です。地区大会は情報源を確認でき次第追加します。<a href="%s" rel="noopener" target="_blank">日本ラクロス協会 全国大会一覧</a></p>
</section>""" % (cat_buttons, region_opts, items, e(ctx["site"]["jla_national_top"]))
    page("calendar/index.html", "大会日程｜%s" % ctx["site"]["title"], content, ctx, kind="calendar", nav="calendar",
         description="大学・クラブのラクロス全国大会の日程、会場、チケット・配信の公式案内。")


def build_event_pages(ctx):
    for ev in ctx["events"]:
        when = L.event_when(ev, ctx["today"])
        series = ctx["series"][ev["series"]]
        title = event_title(ev, ctx["series"])
        rows = [("開催日", e(L.fmt_date(ev["date"])) + ('<small>（当初 %s）</small>' % e(L.fmt_date(ev["original_date"])) if ev.get("original_date") else "")),
                ("会場", venue_html(ev, ctx) + ('<small>%s</small>' % e(ev["venue_note"]) if ev.get("venue_note") else "")),
                ("開催地", e(ev["region"])),
                ("大会", e(series["official_name"])),
                ("ラウンド", e(ev["round"]))]
        if ev.get("games"):
            rows.append(("試合", '<ul class="games">%s</ul>' % "".join(game_line(g, ctx) for g in ev["games"])))
        else:
            rows.append(("開始時刻", "公式発表を確認中です"))
        rows.append(("チケット", (ext_link(ev["tickets"]["url"], "公式の購入案内") + "<small>%s</small>" % e(ev["tickets"].get("note", "")))
                     if ev.get("tickets") else "公式発表を確認中です"))
        rows.append(("配信", "<br>".join(ext_link(s["url"], s["label"]) for s in ev["streaming"])
                     if ev.get("streaming") else "公式に案内された配信は確認できていません"))
        results = [(g["division"], result_html(g, ctx)) for g in ev.get("games", []) if L.game_result(g)]
        if results:
            rows.append(("結果", '<ul class="games">%s</ul>' % "".join(
                "<li><b>%s</b> %s</li>" % (e(d), r) for d, r in results)))
        rows.append(("出典", "<br>".join(ext_link(s["url"], s["label"]) for s in ev["sources"])))
        rows.append(("確認日", e(ev["checked_at"])))
        related = [a for a in ctx["articles"] if ev["id"] in a["events"]]
        rel_html = ""
        if related:
            rel_html = '<section class="related"><h2>この大会の観戦メモ</h2>%s</section>' % "".join(article_card(a, ctx) for a in related)
        history = "".join("<li><time>%s</time> %s</li>" % (e(h["date"]), e(h["change"])) for h in ev.get("history", []))
        content = """<section class="wrap section page-head event-head status-{status} when-{when}" data-date="{date}">
  <p class="crumbs"><a href="{{{{root}}}}calendar/">大会日程</a> / {cat}</p>
  <div class="meta">{cat} · {region} {badges}</div>
  <h1>{title}</h1>
  <p class="lead">{summary}</p>
  {status_line}
</section>
<section class="wrap section narrow">
  <dl class="detail">{rows}</dl>
  <div class="actions">{ticket}{official}</div>
  {related}
  <details class="history"><summary>掲載内容の更新履歴</summary><ul>{history}</ul></details>
  <p class="fine">開始時刻・チケット・配信は公式に確認できた項目だけを掲載しています。最新情報は主催者の公式案内を確認してください。</p>
</section>""".format(
            status=ev["status"], when=when, date=ev["date"], cat=e(ev["category"]), region=e(ev["region"]),
            badges=status_badges(ev, when), title=e(title), summary=e(ev.get("summary", "")),
            status_line=status_line(ev),
            rows="".join('<div><dt>%s</dt><dd>%s</dd></div>' % (e(k), v) for k, v in rows),
            ticket=ext_link(ev["tickets"]["url"], "チケットの公式案内", "btn") if ev.get("tickets") else "",
            official=ext_link(series["official_url"], "大会の公式ページ", "btn btn-ghost"),
            related=rel_html, history=history)
        desc = "%s %s・%s。日程、会場、チケット・配信の公式案内。" % (L.fmt_date(ev["date"]), vname(ev, ctx), title)
        page("events/%s/index.html" % ev["id"], "%s %s会場（%s）｜%s" % (title, ev["region"], L.fmt_date(ev["date"], with_year=False), ctx["site"]["title"]),
             content, ctx, description=desc, kind="event", nav="calendar")


def team_games(tid, ctx):
    """チームが出る試合を日付順に [(event, game, opponent_id)]。"""
    out = []
    for ev in ctx["events"]:
        for g in ev.get("games", []):
            if tid in (g.get("teams") or []):
                a, b = g["teams"]
                out.append((ev, g, b if a == tid else a))
    return out


def outcome(tid, g):
    """チームから見た結果 ('勝'|'敗'|'分', 自分の得点, 相手の得点) または None。"""
    if not L.game_result(g):
        return None
    i = g["teams"].index(tid)
    mine, theirs = g["score"][i], g["score"][1 - i]
    return ("勝" if mine > theirs else "敗" if mine < theirs else "分"), mine, theirs


def build_teams(ctx):
    teams = ctx["teams"]
    if not teams:
        return
    groups = []
    for kind in L.TEAM_KINDS:
        members = sorted((t for t in teams if t["kind"] == kind), key=lambda t: t["name"])
        if not members:
            continue
        cards = []
        for t in members:
            games = team_games(t["id"], ctx)
            divs = [d for d in L.DIVISIONS if any(g["division"] == d for _, g, _ in games)]
            cards.append('<article class="note-card team-card"><h3><a href="{{root}}teams/%s/">%s</a></h3><p>%s ・ 掲載試合 %d</p></article>'
                         % (t["id"], e(t["name"]), e("・".join(divs) or "—"), len(games)))
        groups.append('<h2 class="group-h">%s</h2><div class="note-grid">%s</div>' % (e(kind), "".join(cards)))
    content = """<section class="wrap section page-head">
  <p class="eyebrow">TEAMS</p>
  <h1>チーム</h1>
  <p class="lead">掲載している大会に出場したチームです。試合予定と結果は各大会の公式発表から表示しています。</p>
</section>
<section class="wrap section">%s
  <p class="fine">選手個人の情報は掲載していません。チームの詳しい情報は各チームの公式サイト・SNSをご確認ください。</p>
</section>""" % "".join(groups)
    page("teams/index.html", "チーム｜%s" % ctx["site"]["title"], content, ctx, kind="teams", nav="teams",
         description="ラクロスの大学・クラブチームごとの試合予定と結果。")

    for t in teams:
        games = team_games(t["id"], ctx)
        rows, record = [], {}
        for ev, g, opp in games:
            res = outcome(t["id"], g)
            if res:
                rec = record.setdefault(g["division"], {"勝": 0, "敗": 0, "分": 0})
                rec[res[0]] += 1
                cell = '<b class="res res-%s">%s</b> %d-%d' % ({"勝": "w", "敗": "l", "分": "d"}[res[0]], res[0], res[1], res[2])
                if g.get("result_note"):
                    cell += "（%s）" % e(g["result_note"])
            elif ev["status"] != "scheduled":
                cell = L.STATUSES[ev["status"]]
            elif L.event_when(ev, ctx["today"]) == "finished":
                cell = "結果未掲載"
            else:
                cell = "開始 %s" % e(g["start"]) if g.get("start") else "開催予定"
            rows.append('<tr class="when-%s"><td data-label="日付"><time datetime="%s">%s</time></td><td data-label="大会"><a href="{{root}}events/%s/">%s</a></td><td data-label="区分">%s</td><td data-label="相手">%s</td><td data-label="会場">%s</td><td data-label="結果"><span>%s</span></td></tr>' % (
                L.event_when(ev, ctx["today"]), ev["date"], e(L.fmt_date(ev["date"], with_year=False)), ev["id"],
                e(event_title(ev, ctx["series"])), e(g["division"]), team_link(opp, ctx), venue_html(ev, ctx), cell))
        summary = " ／ ".join("%s %d勝%d敗%s" % (d, r["勝"], r["敗"], ("%d分" % r["分"]) if r["分"] else "")
                              for d, r in sorted(record.items(), key=lambda x: L.DIVISIONS.index(x[0])))
        ev_ids = {ev["id"] for ev, _, _ in games}
        related = [a for a in ctx["articles"] if ev_ids & set(a["events"])]
        rel_html = ('<section class="related"><h2>このチームが出る試合の観戦メモ</h2>%s</section>'
                    % "".join(article_card(a, ctx) for a in related)) if related else ""
        info = [("区分", e(t["kind"]))]
        if t.get("league"):
            lg = ctx["leagues_by_id"][t["league"]]
            info.append(("リーグ", '<a href="{{root}}leagues/%s/">%s</a>' % (lg["id"], e(lg["name"]))))
        if t.get("links"):
            info.append(("公式", "<br>".join(ext_link(x["url"], x["label"]) for x in t["links"])))
        if summary:
            info.append(("掲載試合の成績", e(summary)))
        content = """<section class="wrap section page-head">
  <p class="crumbs"><a href="{{root}}teams/">チーム</a> / %s</p>
  <h1>%s</h1>
</section>
<section class="wrap section">
  <dl class="detail narrow">%s</dl>
  <h2 class="group-h">試合</h2>
  <div class="table-wrap"><table class="data stack">
    <thead><tr><th>日付</th><th>大会</th><th>区分</th><th>相手</th><th>会場</th><th>結果</th></tr></thead>
    <tbody>%s</tbody>
  </table></div>
  <p class="fine">成績は LAX FIELD に掲載している試合だけで数えています。結果は公式の試合結果を確認できたものだけを表示します。選手個人の情報は掲載していません。</p>
  %s
</section>""" % (e(t["kind"]), e(t["name"]), "".join('<div><dt>%s</dt><dd>%s</dd></div>' % (e(k), v) for k, v in info),
                 "".join(rows), rel_html)
        page("teams/%s/index.html" % t["id"], "%s｜チーム｜%s" % (t["name"], ctx["site"]["title"]), content, ctx,
             description="%s（%s）のラクロスの試合予定と結果。" % (t["name"], t["kind"]), kind="team", nav="teams")


def build_venues(ctx):
    venues = ctx["venues"]
    if not venues:
        return
    regions = []
    for ev in ctx["events"]:
        r = ctx["venues_by_id"][ev["venue_id"]]["region"]
        if r not in regions:
            regions.append(r)
    regions += [v["region"] for v in venues if v["region"] not in regions]
    groups = []
    for r in regions:
        cards = []
        for v in sorted((v for v in venues if v["region"] == r), key=lambda v: v["name"]):
            n = sum(1 for ev in ctx["events"] if ev["venue_id"] == v["id"])
            cards.append('<article class="note-card"><h3><a href="{{root}}venues/%s/">%s</a></h3><p>%s ・ 掲載大会 %d</p></article>'
                         % (v["id"], e(v["name"]), e(v.get("area") or v["region"]), n))
        groups.append('<h2 class="group-h">%s</h2><div class="note-grid">%s</div>' % (e(r), "".join(cards)))
    content = """<section class="wrap section page-head">
  <p class="eyebrow">VENUES</p>
  <h1>会場</h1>
  <p class="lead">掲載している大会の会場です。会場ごとに開催予定と、各大会の公式案内にあるアクセス情報をまとめています。</p>
</section>
<section class="wrap section">%s</section>""" % "".join(groups)
    page("venues/index.html", "会場｜%s" % ctx["site"]["title"], content, ctx, kind="venues", nav="venues",
         description="ラクロスの大会会場ごとの開催予定とアクセス情報。")

    for v in venues:
        evs = [ev for ev in ctx["events"] if ev["venue_id"] == v["id"]]
        notes, seen = [], set()
        for ev in evs:
            if ev.get("venue_note") and ev["venue_note"] not in seen:
                seen.add(ev["venue_note"])
                notes.append('<li>%s <small>（<a href="{{root}}events/%s/">%s</a>の公式案内より・確認日 %s）</small></li>' % (
                    e(ev["venue_note"]), ev["id"], e(event_title(ev, ctx["series"])), e(ev["checked_at"])))
        info = [("所在地", e(v.get("area") or "公式案内を確認中です")), ("開催地", e(v["region"]))]
        if v.get("url"):
            info.append(("施設の公式案内", ext_link(v["url"], v["name"])))
        content = """<section class="wrap section page-head">
  <p class="crumbs"><a href="{{root}}venues/">会場</a> / %s</p>
  <h1>%s</h1>
</section>
<section class="wrap section">
  <dl class="detail narrow">%s</dl>
  %s
  <h2 class="group-h">この会場の大会</h2>
  <div class="fixtures">%s</div>
  <p class="fine">会場の設備・交通・駐車場の最新情報は、施設と各大会の公式案内を確認してください。</p>
</section>""" % (e(v["region"]), e(v["name"]), "".join('<div><dt>%s</dt><dd>%s</dd></div>' % (e(k), x) for k, x in info),
                 ('<h2 class="group-h">アクセス・来場の注意</h2><ul class="plain">%s</ul>' % "".join(notes)) if notes else "",
                 "\n".join(fixture(ev, ctx) for ev in evs))
        page("venues/%s/index.html" % v["id"], "%s｜会場｜%s" % (v["name"], ctx["site"]["title"]), content, ctx,
             description="%s（%s）で開催されるラクロスの大会とアクセス情報。" % (v["name"], v.get("area") or v["region"]),
             kind="venue", nav="venues")


def build_leagues(ctx):
    """リーグ順位表。公式に公表された順位・数字だけを載せる（計算しない）。データがなければページを作らない。"""
    leagues = ctx["leagues"]
    if not leagues:
        return
    cols = L.SPORT["standings_columns"]
    cards = "".join('<article class="note-card"><h3><a href="{{root}}leagues/%s/">%s</a></h3><p>%s ・ %s ・ 確認日 %s</p></article>' % (
        lg["id"], e(lg["name"]), e(lg["category"]), e(lg["division"]), e(lg["checked_at"])) for lg in leagues)
    content = """<section class="wrap section page-head"><p class="eyebrow">STANDINGS</p><h1>リーグ順位</h1>
  <p class="lead">各リーグの主催者が公表した順位表を掲載しています。</p></section>
<section class="wrap section"><div class="note-grid">%s</div></section>""" % cards
    page("leagues/index.html", "リーグ順位｜%s" % ctx["site"]["title"], content, ctx, kind="leagues", nav="teams",
         description="ラクロスのリーグ戦の順位表（公式発表）。")
    for lg in leagues:
        head = "".join("<th>%s</th>" % e(c["label"]) for c in cols)
        body = "".join("<tr><td>%s</td><td>%s</td>%s</tr>" % (
            e(str(r["rank"])), team_link(r["team"], ctx),
            "".join("<td>%s</td>" % e(str(r.get(c["key"], "–"))) for c in cols)) for r in lg.get("standings", []))
        content = """<section class="wrap section page-head"><p class="crumbs"><a href="{{root}}leagues/">リーグ順位</a> / %s</p>
  <h1>%s</h1><p class="lead">%s ・ %s ・ %s</p></section>
<section class="wrap section">
  <div class="table-wrap"><table class="data"><thead><tr><th>順位</th><th>チーム</th>%s</tr></thead><tbody>%s</tbody></table></div>
  <p class="fine">出典: %s ・ 確認日 %s。順位と数字は公式発表のとおりで、LAX FIELD では計算していません。</p>
</section>""" % (e(lg["region"]), e(lg["name"]), e(lg["category"]), e(lg["division"]), e(lg.get("season", "")), head, body,
                 " ".join(ext_link(s["url"], s["label"]) for s in lg["sources"]), e(lg["checked_at"]))
        page("leagues/%s/index.html" % lg["id"], "%s｜リーグ順位｜%s" % (lg["name"], ctx["site"]["title"]), content, ctx,
             description="%sの順位表（公式発表）。" % lg["name"], kind="league", nav="teams")


def latest_results(ctx, limit=4):
    """結果が掲載された試合を新しい順に。"""
    out = [(ev, g) for ev in ctx["events"] for g in ev.get("games", []) if L.game_result(g)]
    out.sort(key=lambda x: x[0]["date"], reverse=True)
    return out[:limit]


def build_notes(ctx):
    items = "\n".join(article_card(a, ctx) for a in ctx["articles"]) or '<p class="empty">観戦メモはまだありません。</p>'
    content = """<section class="wrap section page-head">
  <p class="eyebrow">WEEKEND NOTES</p>
  <h1>今週末の観戦メモ</h1>
  <p class="lead">観戦できる試合が公式に確認できた週に、候補の試合・会場・チケットと配信の確認先をまとめます。案内が確認できない週は掲載しません。</p>
</section>
<section class="wrap section"><div class="note-grid">%s</div></section>""" % items
    page("notes/index.html", "今週末の観戦メモ｜%s" % ctx["site"]["title"], content, ctx, kind="notes", nav="notes",
         description="週末に観られるラクロスの試合と、チケット・配信の確認先。")
    for a in ctx["articles"]:
        body = render_markdown(a["_body"], ctx)
        evs = [ctx["events_by_id"][i] for i in a["events"]]
        evlist = "".join('<li><a href="{{root}}events/%s/">%s（%s）</a></li>' % (
            ev["id"], e(event_title(ev, ctx["series"])), e(L.fmt_date(ev["date"], with_year=False))) for ev in evs)
        draft = '<p class="status-note postponed">下書きプレビュー（公開版には含まれません）</p>' if a["status"] == "draft" else ""
        content = """<article class="wrap section narrow article">
  <p class="crumbs"><a href="{{root}}notes/">今週末の観戦メモ</a></p>
  %s
  <h1>%s</h1>
  <p class="byline"><time datetime="%s">%s</time> 公開 · LAX FIELD編集部</p>
  <p class="lead">%s</p>
  <div class="prose">%s</div>
  <section class="related"><h2>この記事の対象大会</h2><ul class="plain">%s</ul>
  <p class="fine">記事内の日程・会場・時刻・チケット・配信は大会データ（各大会ページ）から表示しています。</p></section>
</article>""" % (draft, e(a["title"]), a["date"], e(L.fmt_date(a["date"])), e(a.get("summary", "")), body, evlist)
        page("notes/%s/index.html" % a["slug"], "%s｜%s" % (a["title"], ctx["site"]["title"]), content, ctx,
             description=a.get("summary"), kind="article", nav="notes", og_type="article")


def build_guide(ctx):
    content = """<section class="wrap section page-head">
  <p class="eyebrow">FIRST GAME</p>
  <h1>はじめてのラクロス観戦</h1>
  <p class="lead">観たい試合を決めてから会場に着くまでの流れを、3つのステップで紹介します。</p>
</section>
<section class="wrap section narrow prose guide-steps">
  <h2><span>01</span>大会を選ぶ</h2>
  <p>母校や地元のチームを応援したいなら、大学やクラブの大会から探すのが近道です。<a href="{{root}}calendar/">大会日程</a>では区分と開催地で絞り込めます。秋から冬にかけては、各地区を勝ち抜いたチームによる全国大会が行われます。</p>
  <h2><span>02</span>チケットと会場を確認する</h2>
  <p>出かける前に、開催日、試合の開始時刻、会場の最寄り駅、チケットの販売方法を確認しておきましょう。全国大会はオンラインで前売りを販売し、当日券を前売りより高く設定している場合があります。各大会ページに、公式に確認できたチケットと配信の案内を載せています。</p>
  <p>現地に行けない日は、公式のライブ配信が用意されている大会もあります。</p>
  <h2><span>03</span>ボールの行方を追う</h2>
  <p>最初はスティックの先のボールに注目してください。パスで守備を動かす場面や、こぼれ球を拾って攻守が入れ替わる瞬間が見どころです。試合は男子がフェイスオフ、女子がドローで始まります。</p>
  <h2>観戦前のチェックリスト</h2>
  <ul>
    <li>開始時刻と会場（大会ページの「公式案内」で最新情報を確認）</li>
    <li>チケットの購入方法と当日券の有無</li>
    <li>会場までの交通手段（駐車場は混雑することがあります）</li>
    <li>屋外会場では防寒・日差し対策</li>
  </ul>
  <div class="actions"><a class="btn" href="{{root}}calendar/">大会日程を見る</a><a class="btn btn-ghost" href="%s" rel="noopener" target="_blank">日本ラクロス協会</a></div>
</section>""" % e(ctx["site"]["jla_top"])
    page("guide/index.html", "はじめてのラクロス観戦｜%s" % ctx["site"]["title"], content, ctx, kind="guide", nav="guide",
         description="ラクロスをはじめて観に行く人向けに、大会の選び方、チケットと会場の確認、試合の見どころを紹介します。")


def build_404(ctx):
    content = """<section class="wrap section page-head"><h1>ページが見つかりません</h1>
<p class="lead">URLが変わったか、削除された可能性があります。</p>
<div class="actions"><a class="btn" href="{{root}}calendar/">大会日程へ</a><a class="btn btn-ghost" href="{{root}}">トップへ</a></div></section>"""
    page("404.html", "ページが見つかりません｜%s" % ctx["site"]["title"], content, ctx, kind="404")


def build_data_json(ctx):
    """site.js と外部連携用に、公開中の大会データを書き出す。"""
    data = [dict({k: ev[k] for k in ("id", "category", "round", "date", "region", "venue_id", "status", "checked_at")},
                 venue=vname(ev, ctx)) for ev in ctx["events"]]
    (DIST / "events.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def build(today=None, drafts=False, events_path=None):
    site = L.load_site()
    data = L.load_events(events_path or L.EVENTS_FILE)
    events = sorted(data["events"], key=lambda ev: (ev["date"], ev["id"]))
    articles = [a for a in L.load_articles() if a.get("status") == "published" or (drafts and a.get("status") == "draft")]
    articles.sort(key=lambda a: (a["date"], a["slug"]), reverse=True)
    ctx = {"site": site, "series": data["series"], "events": events,
           "events_by_id": {ev["id"]: ev for ev in events}, "articles": articles,
           "venues": data.get("venues", []), "venues_by_id": {v["id"]: v for v in data.get("venues", [])},
           "teams": data.get("teams", []), "teams_by_id": {t["id"]: t for t in data.get("teams", [])},
           "leagues": data.get("leagues", []), "leagues_by_id": {g["id"]: g for g in data.get("leagues", [])},
           "today": today or L.today_jst(), "pages": []}
    if DIST.exists():
        shutil.rmtree(DIST)
    DIST.mkdir()
    shutil.copytree(ROOT / "static", DIST / "static")
    build_index(ctx)
    build_calendar(ctx)
    build_event_pages(ctx)
    build_teams(ctx)
    build_venues(ctx)
    build_leagues(ctx)
    build_notes(ctx)
    build_guide(ctx)
    build_404(ctx)
    build_data_json(ctx)
    (DIST / ".nojekyll").write_text("", encoding="utf-8")
    return ctx


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--drafts", action="store_true", help="下書き記事も生成する（確認用）")
    p.add_argument("--today", help="基準日 YYYY-MM-DD（日本時間）")
    p.add_argument("--serve", action="store_true", help="生成後にローカルサーバーを起動")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--events", help="大会データのパス（確認用。既定は events.json）")
    p.add_argument("--out", help="出力先（確認用。既定は dist/）")
    args = p.parse_args(argv)
    global DIST
    if args.out:
        DIST = Path(args.out).resolve()
    today = L.parse_date(args.today) if args.today else None
    ctx = build(today=today, drafts=args.drafts, events_path=args.events)
    print("%s に %d ページを生成しました（基準日 %s JST, 記事 %d 本%s）" % (
        DIST.name + "/", len(ctx["pages"]), ctx["today"], len(ctx["articles"]), "、下書き含む" if args.drafts else ""))
    if args.serve:
        import functools
        import http.server
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(DIST))
        print("http://localhost:%d/ で配信中（Ctrl+C で終了）" % args.port)
        http.server.ThreadingHTTPServer(("127.0.0.1", args.port), handler).serve_forever()


if __name__ == "__main__":
    sys.exit(main())
