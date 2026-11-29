#!/usr/bin/env python3
"""静的サイト生成（サイト名・ブランドは site.json の title / brand / sport_name / sport_en）。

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


def asset_version():
    """CSS・JSの内容から短い版番号を作る（更新後に古いキャッシュが使われないように URL に付ける）。"""
    import hashlib
    h = hashlib.sha1()
    for name in ("style.css", "site.js"):
        h.update((ROOT / "static" / name).read_bytes())
    return h.hexdigest()[:8]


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
        "content": brandify(content, site).replace("{{root}}", root),
        "page_kind": kind,
        "build_date": ctx["today"].isoformat(),
        "canonical": canonical,
        "og_type": og_type,
    }
    for key in ("home", "calendar", "teams", "venues", "leagues", "notes", "guide"):
        values["nav_" + key] = ' aria-current="page"' if nav == key else ""
    for k in ("brand", "sport_name", "sport_en", "governing_body", "org_url", "operator"):
        values[k] = e(site[k])
    values["site_title"] = e(site["title"])
    values["asset_v"] = ctx.setdefault("asset_v", asset_version())
    values["tracking_tags"] = tracking_tags(site)
    out = TEMPLATE
    for k, v in values.items():
        out = out.replace("{{%s}}" % k, v)
    target = DIST / out_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(out, encoding="utf-8")
    ctx["pages"].append(str(out_path))



TRACKING_FORMATS = {"ga4": r"G-[A-Z0-9]{4,}", "google_ads": r"AW-\d{6,}", "meta_pixel": r"\d{10,20}"}


def tracking_tags(site):
    """site.json の tracking に ID があるタグだけを <head> に出す（空なら何も出さない）。
    ga4: Google アナリティクス（G-...）、google_ads: Google 広告（AW-...）、meta_pixel: Meta ピクセル（数字）。
    プライバシーポリシー（https://coresports.jp/privacy/ の「外部送信」）に載っているサービスだけを入れる。"""
    import re as _re
    t = site.get("tracking", {})
    for k, v in t.items():
        if k not in TRACKING_FORMATS:
            raise SystemExit("site.json tracking.%s は未対応です（%s）" % (k, " / ".join(TRACKING_FORMATS)))
        if v and not _re.fullmatch(TRACKING_FORMATS[k], v):
            raise SystemExit("site.json tracking.%s の形式が違います: %r" % (k, v))
    disclosed = set(site.get("tracking_disclosed", []))
    for k, v in t.items():
        if v and k not in disclosed:
            raise SystemExit("site.json tracking.%s に ID がありますが、tracking_disclosed にありません。先にプライバシーポリシー"
                             "（https://coresports.jp/privacy/ の外部送信）にこのサービスを記載し、公開してから tracking_disclosed に %s を追加してください" % (k, k))
    out = []
    gtag_ids = [x for x in (t.get("ga4"), t.get("google_ads")) if x]
    if gtag_ids:
        out.append('<script async src="https://www.googletagmanager.com/gtag/js?id=%s"></script>\n'
                   "<script>window.dataLayer=window.dataLayer||[];function gtag(){dataLayer.push(arguments);}gtag('js',new Date());%s</script>"
                   % (gtag_ids[0], "".join("gtag('config','%s');" % x for x in gtag_ids)))
    if t.get("meta_pixel"):
        out.append("<script>!function(f,b,e,v,n,t,s){if(f.fbq)return;n=f.fbq=function(){n.callMethod?n.callMethod.apply(n,arguments):n.queue.push(arguments)};"
                   "if(!f._fbq)f._fbq=n;n.push=n;n.loaded=!0;n.version='2.0';n.queue=[];t=b.createElement(e);t.async=!0;t.src=v;"
                   "s=b.getElementsByTagName(e)[0];s.parentNode.insertBefore(t,s)}(window,document,'script','https://connect.facebook.net/en_US/fbevents.js');"
                   "fbq('init','%s');fbq('track','PageView');</script>\n"
                   '<noscript><img height="1" width="1" style="display:none" alt="" src="https://www.facebook.com/tr?id=%s&amp;ev=PageView&amp;noscript=1"></noscript>'
                   % (t["meta_pixel"], t["meta_pixel"]))
    return "\n".join(out)


def brandify(text, site):
    """本文中の {{site_title}} / {{brand}} を site.json の値に置き換える（他競技に転用するときに文言を直さなくてよいように）。"""
    return (text.replace("{{site_title}}", e(site["title"])).replace("{{brand}}", e(site["brand"]))
            .replace("{{sport_en}}", e(site["sport_en"])))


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
    return '%s <span class="sc">%d-%d</span> %s%s' % (team_link(w, ctx), ws, ls, team_link(l, ctx), note)


ILLUST = ROOT / "static" / "illust"


def illust(name):
    """static/illust の SVG をページに埋め込む（アニメーションを CSS で制御するため）。"""
    return (ILLUST / name).read_text(encoding="utf-8")


def ad_slot(name, ctx):
    """広告・アフィリエイト枠。ads.json の items が空なら何も出さない（--ads-preview では枠の位置を表示）。"""
    slot = ctx["ads"].get("slots", {}).get(name)
    if slot is None:
        raise SystemExit("ads.json に枠 %s がありません" % name)
    items = slot.get("items", [])
    size = e(slot.get("size", "banner"))
    if not items:
        if not ctx["ads_preview"]:
            return ""
        return '<aside class="ad-slot ad-%s ad-empty" aria-label="広告枠"><p class="ad-label">広告</p><p class="ad-ph">広告枠 %s<br><small>%s</small></p></aside>' % (
            size, e(name), e(slot.get("note", "")))
    out = []
    for it in items:
        if it.get("html"):
            out.append('<div class="ad-item ad-raw">%s%s</div>' % (it["html"], '<small class="ad-kind">成果報酬型広告</small>' if it.get("kind") == "affiliate" else ""))
            continue
        img = ('<img src="{{root}}%s" alt="" loading="lazy" width="%d" height="%d">' % (
            e(it["image"]), it.get("width", 120), it.get("height", 120))) if it.get("image") else ""
        out.append('<a class="ad-item" href="%s" rel="sponsored noopener" target="_blank">%s<span class="ad-text"><b>%s</b>%s%s</span></a>' % (
            e(it["url"]), img, e(it["title"]), ("<span>%s</span>" % e(it["text"])) if it.get("text") else "",
            "<small>%s%s</small>" % (("提供：%s" % e(it["advertiser"])) if it.get("advertiser") else "",
                                     "（成果報酬型広告）" if it.get("kind") == "affiliate" else "")))
    return '<aside class="ad-slot ad-%s" aria-label="広告"><p class="ad-label">広告</p>%s</aside>' % (size, "".join(out))


def first_start(ev):
    starts = sorted(g["start"].zfill(5) for g in ev.get("games", []) if g.get("start"))
    return starts[0] if starts else None


def next_match(ctx):
    """日本時間で今日以降、開催予定の最初の大会。"""
    for ev in ctx["events"]:
        if ev["status"] == "scheduled" and L.event_when(ev, ctx["today"]) != "finished":
            return ev
    return None


def ics_text(ev, ctx):
    """大会1件のカレンダー登録用 .ics。開始時刻が公式にない場合は終日予定。終了時刻は公式にないので入れない。"""
    import datetime as dt
    st = first_start(ev)
    if st:
        h, m = map(int, st.split(":"))
        d = L.parse_date(ev["date"])
        utc = dt.datetime(d.year, d.month, d.day, h, m, tzinfo=L.JST).astimezone(dt.timezone.utc)
        dtstart = "DTSTART:%s" % utc.strftime("%Y%m%dT%H%M%SZ")
    else:
        dtstart = "DTSTART;VALUE=DATE:%s" % ev["date"].replace("-", "")
    desc = "\\n".join(["%s %s %s" % (g["division"], g.get("start", ""), g["matchup"]) for g in ev.get("games", [])]
                       + ["公式案内: %s" % ev["sources"][0]["url"], "最新情報は公式案内を確認してください（%s）" % ctx["site"]["title"]])
    esc = lambda x: x.replace("\\", "\\\\").replace(",", "\\,").replace(";", "\\;")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//%s//JA" % ctx["site"]["title"], "CALSCALE:GREGORIAN", "BEGIN:VEVENT",
             "UID:%s@laxfield" % ev["id"],  # 登録済みカレンダーとの重複を防ぐため、ブランド変更後も UID は変えない "DTSTAMP:%sT000000Z" % ctx["today"].strftime("%Y%m%d"), dtstart,
             "SUMMARY:%s" % esc(event_title(ev, ctx["series"])), "LOCATION:%s" % esc(vname(ev, ctx)),
             "DESCRIPTION:%s" % esc(desc).replace("\\\\n", "\\n"), "URL:%s" % ev["sources"][0]["url"]]
    if ev["status"] == "cancelled":
        lines.append("STATUS:CANCELLED")
    lines += ["END:VEVENT", "END:VCALENDAR"]
    return "\r\n".join(lines) + "\r\n"


def monogram(name):
    """チームの頭文字アイコン（ロゴは使わない）。色は名前から決める。"""
    import hashlib
    hue = int(hashlib.md5(name.encode()).hexdigest()[:4], 16) % 360
    ch = name.strip()[0]
    return '<span class="monogram" style="--hue:%d" aria-hidden="true">%s</span>' % (hue, e(ch))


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

    def ref(m):
        kind, rid = m.group(1), m.group(2)
        if kind == "team":
            if rid not in ctx["teams_by_id"]:
                raise SystemExit("記事内のチームIDが見つかりません: %s" % rid)
            return team_link(rid, ctx)
        if kind == "league":
            lg = ctx["leagues_by_id"].get(rid)
            if lg is None:
                raise SystemExit("記事内のリーグIDが見つかりません: %s" % rid)
            return '<a href="{{root}}leagues/%s/">%s</a>' % (rid, e(lg["name"]))
        return m.group(0)

    # チーム・リーグのリンクはエスケープ後に戻すため、いったん番号に置き換える
    refs = []

    def stash(m):
        refs.append(ref(m))
        return "\x00%d\x00" % (len(refs) - 1)

    text = L.REF_RE.sub(stash, text)
    parts = []
    pos = 0
    for m in L.SHORTCODE_RE.finditer(text):
        parts.append(e(text[pos:m.start()]))
        parts.append(short(m))
        pos = m.end()
    parts.append(e(text[pos:]))
    s = "".join(parts)
    s = re.sub("\x00(\\d+)\x00", lambda m: refs[int(m.group(1))], s)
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
        blk = re.fullmatch(r"\{\{(results|standings):([a-z0-9-]+)\}\}", line)
        if blk:
            flush()
            out.append(results_block(blk.group(2), ctx) if blk.group(1) == "results" else league_block(blk.group(2), ctx))
            continue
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


def results_block(eid, ctx):
    """記事内に差し込む大会の結果（大会データのスコアから表示）。"""
    ev = ctx["events_by_id"].get(eid)
    if ev is None:
        raise SystemExit("記事内の大会IDが見つかりません: %s" % eid)
    rows = "".join('<li><b>%s</b><span>%s</span></li>' % (e(g["division"]), result_html(g, ctx) or "結果未掲載")
                   for g in ev.get("games", []))
    return '<aside class="result-panel"><p class="rp-head"><a href="{{root}}events/%s/">%s</a> <small>%s ・ %s</small></p><ul>%s</ul><p class="fine">スコアは公式発表（確認日 %s）</p></aside>' % (
        eid, e(event_title(ev, ctx["series"])), e(L.fmt_date(ev["date"], with_year=False)), e(vname(ev, ctx)), rows, e(ev["checked_at"]))


def league_block(lid, ctx):
    lg = ctx["leagues_by_id"].get(lid)
    if lg is None:
        raise SystemExit("記事内のリーグIDが見つかりません: %s" % lid)
    return '<aside class="league-panel"><p class="rp-head"><a href="{{root}}leagues/%s/">%s</a></p>%s<p class="fine">公式の星取表（%s 更新）より ・ 確認日 %s</p></aside>' % (
        lid, e(lg["name"]), standings_table(lg, ctx), e(lg.get("as_of", "")), e(lg["checked_at"]))


# static/img の画像（トップ背景・記事カバー・帯の背景）に添える表記。site.json の image_credit（画像生成AIなら「AI生成イメージ」）
SITE_IMAGE_CREDIT = ""


def img_credit():
    return ('<small class="img-credit">%s</small>' % e(SITE_IMAGE_CREDIT)) if SITE_IMAGE_CREDIT else ""


def type_of(a):
    return L.ARTICLE_TYPES.get(a.get("type", "memo"), L.ARTICLE_TYPES["memo"])


def cover(a, cls="cover"):
    """記事のカバー。前付け image があれば写真、なければ種類ごとの背景に英字ラベルを重ねる。"""
    t = type_of(a)
    img = a.get("image") or "static/img/cover-%s.jpg" % a.get("type", "memo")
    alt = a.get("image_alt", "")
    credit_text = a.get("image_credit") if a.get("image") else SITE_IMAGE_CREDIT
    credit = ('<small class="cv-credit">%s</small>' % e(credit_text)) if credit_text else ""
    load = 'fetchpriority="high"' if cls == "article-cover" else 'loading="lazy" decoding="async"'
    return '<div class="%s"><img src="{{root}}%s" alt="%s" %s><span class="cv-en" aria-hidden="true">%s</span>%s</div>' % (
        cls, e(img), e(alt), load, e(t["en"]), credit)


def ai_badge(a):
    return '<span class="chip chip-ai" title="大会データをもとにAIが下書きし、編集部が確認">AI×編集部</span>' if a.get("author") == "ai" else ""


def article_card(a, ctx, cls="post-card"):
    t = type_of(a)
    return """<article class="{cls}" data-type="{type}">
  <a class="pc-link" href="{{{{root}}}}notes/{slug}/">{cover}</a>
  <div class="pc-body">
    <p class="pc-meta"><span class="chip">{label}</span>{ai}<time datetime="{date}">{dlabel}</time></p>
    <h3><a href="{{{{root}}}}notes/{slug}/">{title}</a></h3>
    <p>{summary}</p>
  </div>
</article>""".format(cls=cls, type=e(a.get("type", "memo")), slug=a["slug"], cover=cover(a), label=e(t["label"]), ai=ai_badge(a),
                     date=a["date"], dlabel=e(L.fmt_date(a["date"], with_year=False)), title=e(a["title"]),
                     summary=e(a.get("summary", "")))


def related_articles(ctx, events=(), teams=(), leagues=(), exclude=None, limit=3):
    ev, tm, lg = set(events), set(teams), set(leagues)
    out = []
    for a in ctx["articles"]:
        if a is exclude:
            continue
        a_teams = set(a.get("teams", []))
        for eid in a["events"]:
            for g in ctx["events_by_id"][eid].get("games", []):
                a_teams.update(g.get("teams") or [])
        if ev & set(a["events"]) or tm & a_teams or lg & set(a.get("leagues", [])):
            out.append(a)
    return out[:limit]


def bracket(label):
    return '<p class="eyebrow">%s</p>' % e(label)


# ---------- ページ ----------

def ticker_items(ctx):
    """横に流れる帯：開催予定の大会と最新の結果。"""
    items = []
    for ev in ctx["events"]:
        if L.event_when(ev, ctx["today"]) != "finished" and ev["status"] == "scheduled":
            d = L.parse_date(ev["date"])
            items.append('<a href="{{root}}events/%s/"><b>%d.%02d</b> %s ・ %s</a>' % (
                ev["id"], d.month, d.day, e(event_title(ev, ctx["series"])), e(ev["region"])))
    for ev, g in latest_results(ctx, limit=6):
        w, l, ws, ls = L.game_result(g)
        items.append('<a href="{{root}}events/%s/"><b>RESULT</b> %s %s %d-%d %s</a>' % (
            ev["id"], e(g["division"]), e(ctx["teams_by_id"][w]["name"]), ws, ls, e(ctx["teams_by_id"][l]["name"])))
    return items


def ticker(ctx):
    items = ticker_items(ctx)
    if not items:
        return ""
    row = '<span class="tk-dot" aria-hidden="true"></span>'.join(items)
    return """<div class="ticker" role="region" aria-label="開催予定と最新の結果">
  <div class="tk-track"><div class="tk-row">%s<span class="tk-dot" aria-hidden="true"></span></div><div class="tk-row" aria-hidden="true">%s<span class="tk-dot"></span></div></div>
</div>""" % (row, row.replace('<a href', '<a tabindex="-1" href'))


def next_card(ctx):
    nm = next_match(ctx)
    if not nm:
        return ""
    st = first_start(nm)
    iso = "%sT%s:00+09:00" % (nm["date"], st) if st else ""
    games = "".join('<li><b>%s</b>%s</li>' % (e(g["division"]), matchup_html(g, ctx)) for g in nm.get("games", [])[:2])
    return """<div class="next-card" data-date="%s"%s>
      <p class="nc-label">( NEXT MATCH )</p>
      <a class="nc-title" href="{{root}}events/%s/">%s</a>
      <p class="nc-meta"><time datetime="%s">%s%s</time> ・ %s</p>
      <ul class="nc-games">%s</ul>
      <p class="nc-count" data-countdown aria-live="off">%s</p>
    </div>""" % (nm["date"], (' data-start="%s"' % iso) if iso else "", nm["id"], e(event_title(nm, ctx["series"])),
                 iso or nm["date"], e(L.fmt_date(nm["date"], with_year=False)), (" " + st) if st else "",
                 e(vname(nm, ctx)), games, "開始時刻は公式発表を確認中" if not st else "")


def stats_row(ctx):
    n_results = sum(1 for ev in ctx["events"] for g in ev.get("games", []) if L.game_result(g))
    stats = [(len(ctx["events"]), "大会", "calendar/"), (len(ctx["teams"]), "チーム", "teams/"),
             (len(ctx["leagues"]), "リーグ順位表", "leagues/"), (n_results, "試合結果", "calendar/?when=finished")]
    return "".join('<a class="stat" href="{{root}}%s"><b data-count="%d">%d</b><span>%s</span></a>' % (href, n, n, e(label))
                   for n, label, href in stats if n)


def league_leaders(ctx, limit=None):
    out = []
    for lg in ctx["leagues"][:limit]:
        if not lg["standings"]:
            continue
        top = ctx["teams_by_id"][lg["standings"][0]["team"]]
        out.append('<a class="leader" href="{{root}}leagues/%s/"><span class="ld-meta">%s ・ %s ・ %s</span><b>%s</b><span class="ld-pts">勝ち点 %s</span></a>' % (
            lg["id"], e(lg["region"]), e(lg["category"]), e(lg["division"]), e(top["name"]), e(str(lg["standings"][0].get("points", "–")))))
    return "".join(out)


def build_index(ctx):
    events = ctx["events"]
    upcoming = [ev for ev in events if L.event_when(ev, ctx["today"]) != "finished"][:4]
    up_html = "\n".join(fixture(ev, ctx) for ev in upcoming) or \
        '<p class="empty">現在、掲載している開催予定の大会はありません。</p>'
    arts = ctx["articles"]
    feat_html = ""
    if arts:
        feat_html = """<section class="band band-ink reveal" id="stories">
  <div class="wrap section">
    <div class="section-heading"><div>%s<h2>記事<span>大会データから、試合の前後を読む。</span></h2></div><a class="pill-link" href="{{root}}notes/">すべての記事</a></div>
    <div class="post-grid">%s%s</div>
  </div>
</section>""" % (bracket("( STORIES )"), article_card(arts[0], ctx, "post-card is-lead"), "".join(article_card(a, ctx) for a in arts[1:5]))
    res = latest_results(ctx, limit=6)
    results_html = ""
    if res:
        results_html = """<section class="wrap section reveal" id="results">
  <div class="section-heading"><div>%s<h2>最新の結果<span>公式発表のスコア</span></h2></div><a class="pill-link" href="{{root}}teams/">チーム別に見る</a></div>
  <ul class="result-list scroller">%s</ul>
</section>""" % (bracket("( LATEST RESULTS )"), "".join(
            '<li><a class="rl-event" href="{{root}}events/%s/">%s %s</a><span class="rl-score"><b>%s</b> %s</span></li>' % (
                ev["id"], e(L.fmt_date(ev["date"], with_year=False)), e(event_title(ev, ctx["series"])), e(g["division"]), result_html(g, ctx))
            for ev, g in res))
    leaders = league_leaders(ctx)
    leaders_html = ""
    if leaders:
        leaders_html = """<section class="wrap section reveal" id="leagues">
  <div class="section-heading"><div>%s<h2>地区リーグの1位<span>星取表の最新</span></h2></div><a class="pill-link" href="{{root}}leagues/">順位表を見る</a></div>
  <div class="leaders">%s</div>
</section>""" % (bracket("( STANDINGS )"), leaders)
    steps = [("guide-find.svg", "試合を探す", "区分と開催地で絞り込み", "calendar/"),
             ("guide-check.svg", "チケットを確認", "公式の購入先と配信", "guide/#step-2"),
             ("guide-go.svg", "会場へ行く", "アクセスと来場の注意", "venues/"),
             ("guide-watch.svg", "ボールを追う", "はじめての見どころ", "guide/#step-3")]
    steps_html = "".join('<a class="step-tile" href="{{root}}%s"><i>0%d</i>%s<b>%s</b><span>%s</span></a>' % (href, i + 1, illust(img), t, d)
                         for i, (img, t, d, href) in enumerate(steps))
    lead = ctx["articles"][0] if ctx["articles"] else None
    lead_mini = ('<a class="mini-card" href="{{root}}notes/%s/">%s<span><small>%s</small>%s</span></a>' % (
        lead["slug"], cover(lead, "mini-cover"), e(type_of(lead)["label"]), e(lead["title"]))) if lead else ""
    content = """<section class="hero">
  <img class="hero-bg" src="{{root}}%s" alt="" fetchpriority="high">%s
  <div class="wrap hero-inner">
    <div class="hero-top">%s<p class="hero-coord">JAPAN ・ {{sport_en}} ・ SPECTATOR GUIDE</p></div>
    <p class="wordmark" aria-hidden="true">{{sport_en}}<span>.</span></p>
    <div class="hero-grid">
      <div class="hero-copy">
        <h1>ラクロスを、<br>観に行こう。</h1>
        <p class="intro">大学・クラブの全国大会と地区リーグ。いつ、どこで観られるかを公式発表からまとめています。</p>
        <div class="hero-actions"><a class="primary" href="{{root}}calendar/">大会日程を見る</a><a class="secondary" href="{{root}}guide/">はじめての観戦</a></div>
        %s
      </div>
      %s
    </div>
  </div>
</section>
%s
<section class="wrap section statement reveal">
  %s
  <h2 class="big-two-tone">公式発表だけで、<span>週末の観戦予定が立つ。</span></h2>
  <div class="stats">%s</div>
</section>
<section class="wrap section" id="upcoming">
  <div class="section-heading"><div>%s<h2>直近の大会<span>日本時間で自動更新</span></h2></div><a class="pill-link" href="{{root}}calendar/">すべての日程</a></div>
  <div class="fixtures" data-hide-finished>%s</div>
  <p class="empty" data-empty-upcoming hidden>現在、掲載している開催予定の大会はありません。<a href="{{root}}calendar/?when=finished">終了した大会</a></p>
</section>
%s
%s
<div class="wrap">%s</div>
%s
<section class="band band-field reveal">
  %s
  <div class="wrap section">
    <div class="section-heading"><div>%s<h2>はじめてのラクロス観戦<span>4つのステップ</span></h2></div><a class="pill-link pill-light" href="{{root}}guide/">観戦ガイドを読む</a></div>
    <div class="step-grid">%s</div>
  </div>
</section>""" % (e(ctx["site"].get("hero_image", "static/img/hero.jpg")), img_credit(), bracket("( %s ・ %s GUIDE )" % (ctx["site"]["brand"].upper(), ctx["site"]["sport_en"])), lead_mini, next_card(ctx), ticker(ctx),
                  bracket("( WHY %s )" % ctx["site"]["brand"].upper()), stats_row(ctx), bracket("( NEXT MATCHES )"), up_html, feat_html, results_html,
                  ad_slot("home-mid", ctx), leaders_html, img_credit(), bracket("( FIRST GAME )"), steps_html)
    page("index.html", "%s｜%s" % (ctx["site"]["title"], ctx["site"]["tagline"]), content, ctx, kind="home", nav="home")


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
  <p class="eyebrow">( MATCH CALENDAR )</p>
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
  %s
</section>""" % (cat_buttons, region_opts, items, e(ctx["site"]["jla_national_top"]), ad_slot("calendar-bottom", ctx))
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
        related = related_articles(ctx, events=[ev["id"]])
        rel_html = ('<section class="related"><h2>この大会の記事</h2><div class="post-grid">%s</div></section>' % "".join(article_card(a, ctx) for a in related)) if related else ""
        history = "".join("<li><time>%s</time> %s</li>" % (e(h["date"]), e(h["change"])) for h in ev.get("history", []))
        history = ('<details class="history"><summary>掲載内容の更新履歴</summary><ul>%s</ul></details>' % history) if history else ""
        content = """<section class="wrap section page-head event-head status-{status} when-{when}" data-date="{date}">
  <p class="crumbs"><a href="{{{{root}}}}calendar/">大会日程</a> / {cat}</p>
  <div class="meta">{cat} · {region} {badges}</div>
  <h1>{title}</h1>
  <p class="lead">{summary}</p>
  {status_line}
</section>
<section class="wrap section narrow">
  <dl class="detail">{rows}</dl>
  <div class="actions">{ticket}{official}<a class="btn btn-ghost" href="event.ics" download>カレンダーに追加</a><button type="button" class="btn btn-ghost" data-share>共有</button></div>
  {ad}
  {related}
  {history}
  <p class="fine">開始時刻・チケット・配信は公式に確認できた項目だけを掲載しています。最新情報は主催者の公式案内を確認してください。</p>
</section>""".format(
            status=ev["status"], when=when, date=ev["date"], cat=e(ev["category"]), region=e(ev["region"]),
            badges=status_badges(ev, when), title=e(title), summary=e(ev.get("summary", "")),
            status_line=status_line(ev),
            rows="".join('<div><dt>%s</dt><dd>%s</dd></div>' % (e(k), v) for k, v in rows),
            ticket=ext_link(ev["tickets"]["url"], "チケットの公式案内", "btn") if ev.get("tickets") else "",
            official=ext_link(series["official_url"], "大会の公式ページ", "btn btn-ghost"),
            related=rel_html, history=history, ad=ad_slot("event-detail", ctx))
        desc = "%s %s・%s。日程、会場、チケット・配信の公式案内。" % (L.fmt_date(ev["date"]), vname(ev, ctx), title)
        (DIST / "events" / ev["id"]).mkdir(parents=True, exist_ok=True)
        (DIST / "events" / ev["id"] / "event.ics").write_bytes(ics_text(ev, ctx).encode("utf-8"))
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
            divs = [d for d in L.DIVISIONS if any(g["division"] == d for _, g, _ in games)
                    or any(lg["division"] == d and any(r["team"] == t["id"] for r in lg["standings"]) for lg in ctx["leagues"])]
            nlg = sum(1 for lg in ctx["leagues"] if any(r["team"] == t["id"] for r in lg["standings"]))
            cards.append('<article class="note-card team-card">%s<div><h3><a href="{{root}}teams/%s/">%s</a></h3><p>%s ・ %s</p></div></article>'
                         % (monogram(t["name"]), t["id"], e(t["name"]), e("・".join(divs) or "—"),
                            ("全国大会 %d試合" % len(games)) if games else ("リーグ順位 %d" % nlg)))
        groups.append('<h2 class="group-h">%s</h2><div class="note-grid">%s</div>' % (e(kind), "".join(cards)))
    content = """<section class="wrap section page-head">
  <p class="eyebrow">( TEAMS )</p>
  <h1>チーム</h1>
  <p class="lead">掲載している大会に出場したチームです。試合予定と結果は各大会の公式発表から表示しています。</p>
</section>
<section class="wrap section">%s%s
  <p class="fine">選手個人の情報は掲載していません。チームの詳しい情報は各チームの公式サイト・SNSをご確認ください。</p>
</section>""" % (('<p class="actions"><a class="btn btn-ghost" href="{{root}}leagues/">リーグ順位表を見る</a></p>' if ctx["leagues"] else ""), "".join(groups))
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
        related = related_articles(ctx, events=ev_ids, teams=[t["id"]])
        rel_html = ('<section class="related"><h2>このチームの記事</h2><div class="post-grid">%s</div></section>'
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
  <div class="team-title">%s<h1>%s</h1></div>
</section>
<section class="wrap section">
  <dl class="detail narrow">%s</dl>
  %s
  <p class="fine">成績は {{site_title}} に掲載している試合だけで数えています。結果は公式の試合結果を確認できたものだけを表示します。選手個人の情報は掲載していません。</p>
  %s
  %s
</section>""" % (e(t["kind"]), monogram(t["name"]), e(t["name"]), "".join('<div><dt>%s</dt><dd>%s</dd></div>' % (e(k), v) for k, v in info),
                 ("""<h2 class="group-h">全国大会の試合</h2>
  <div class="table-wrap"><table class="data stack">
    <thead><tr><th>日付</th><th>大会</th><th>区分</th><th>相手</th><th>会場</th><th>結果</th></tr></thead>
    <tbody>%s</tbody>
  </table></div>""" % "".join(rows)) if rows else '<p class="empty">{{site_title}} に掲載している全国大会の試合はまだありません。</p>',
                 standings_block(t, ctx) + rel_html, ad_slot("team-bottom", ctx))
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
  <p class="eyebrow">( VENUES )</p>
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
  <div class="venue-head"><h1>%s</h1><div class="venue-art">%s</div></div>
</section>
<section class="wrap section">
  <dl class="detail narrow">%s</dl>
  %s
  <h2 class="group-h">この会場の大会</h2>
  <div class="fixtures">%s</div>
  <p class="fine">会場の設備・交通・駐車場の最新情報は、施設と各大会の公式案内を確認してください。</p>
  %s
</section>""" % (e(v["region"]), e(v["name"]), illust("field.svg"), "".join('<div><dt>%s</dt><dd>%s</dd></div>' % (e(k), x) for k, x in info),
                 ('<h2 class="group-h">アクセス・来場の注意</h2><ul class="plain">%s</ul>' % "".join(notes)) if notes else "",
                 "\n".join(fixture(ev, ctx) for ev in evs), ad_slot("venue-bottom", ctx))
        page("venues/%s/index.html" % v["id"], "%s｜会場｜%s" % (v["name"], ctx["site"]["title"]), content, ctx,
             description="%s（%s）で開催されるラクロスの大会とアクセス情報。" % (v["name"], v.get("area") or v["region"]),
             kind="venue", nav="venues")


def standings_table(lg, ctx, highlight=None):
    cols = L.SPORT["standings_columns"]
    head = "".join("<th>%s</th>" % e(c["label"]) for c in cols)
    body = "".join('<tr%s><td>%s</td><td>%s</td>%s</tr>' % (
        ' class="is-team"' if r["team"] == highlight else "", e(str(r["rank"])), team_link(r["team"], ctx),
        "".join("<td>%s</td>" % e(str(r.get(c["key"], "–"))) for c in cols)) for r in lg.get("standings", []))
    return '<div class="table-wrap"><table class="data standings"><thead><tr><th>順位</th><th>チーム</th>%s</tr></thead><tbody>%s</tbody></table></div>' % (head, body)


def standings_block(team, ctx):
    """チームページに所属リーグの順位表を出す（公式発表の数字のみ）。"""
    lgs = [lg for lg in ctx["leagues"] if any(r["team"] == team["id"] for r in lg.get("standings", []))]
    out = []
    for lg in lgs:
        out.append('<h2 class="group-h">%s</h2>%s<p class="fine">出典: %s ・ 確認日 %s ・ <a href="{{root}}leagues/%s/">順位表のページ</a></p>' % (
            e(lg["name"]), standings_table(lg, ctx, team["id"]),
            " ".join(ext_link(x["url"], x["label"]) for x in lg["sources"]), e(lg["checked_at"]), lg["id"]))
    return "".join(out)


def build_leagues(ctx):
    """リーグ順位表。公式に公表された順位・数字だけを載せる（計算しない）。データがなければページを作らない。"""
    leagues = ctx["leagues"]
    if not leagues:
        return
    groups = []
    for cat in L.CATEGORIES:
        lgs = [lg for lg in leagues if lg["category"] == cat]
        if not lgs:
            continue
        cards = "".join('<article class="note-card league-card"><p class="meta">%s ・ %s</p><h3><a href="{{root}}leagues/%s/">%s</a></h3><p>1位 %s ・ %s 更新</p></article>' % (
            e(lg["region"]), e(lg["division"]), lg["id"], e(lg["name"]),
            e(ctx["teams_by_id"][lg["standings"][0]["team"]]["name"]) if lg["standings"] else "—", e(lg.get("as_of", lg["checked_at"]))) for lg in lgs)
        groups.append('<h2 class="group-h">%s</h2><div class="note-grid">%s</div>' % (e(cat), cards))
    content = """<section class="wrap section page-head"><p class="eyebrow">( STANDINGS )</p><h1>リーグ順位</h1>
  <p class="lead">日本ラクロス協会が公開している各地区リーグの星取表から、最上位の部の順位を掲載しています。</p></section>
<section class="wrap section">%s
  <p class="fine">順位・勝ち点などの数字は公式の星取表のとおりで、{{site_title}} では計算していません。リーグ戦の後に行われるプレーオフや入れ替え戦の結果は含みません。</p>
</section>""" % "".join(groups)
    page("leagues/index.html", "リーグ順位｜%s" % ctx["site"]["title"], content, ctx, kind="leagues",
         description="ラクロスの地区学生リーグ・クラブリーグの順位表（日本ラクロス協会の星取表より）。", nav="leagues")
    for lg in leagues:
        content = """<section class="wrap section page-head"><p class="crumbs"><a href="{{root}}leagues/">リーグ順位</a> / %s</p>
  <h1>%s</h1><p class="lead">%s ・ %s ・ %s</p></section>
<section class="wrap section">
  %s
  <p class="fine">公式の星取表（%s 更新）時点の順位です。出典: %s ・ 確認日 %s。数字は公式発表のとおりで、{{site_title}} では計算していません。プレーオフ・入れ替え戦の結果は含みません。</p>
  %s
</section>""" % (e(lg["region"]), e(lg["name"]), e(lg["category"]), e(lg["division"]), e(lg.get("season", "")), standings_table(lg, ctx), e(lg.get("as_of", "")),
                 " ".join(ext_link(s["url"], s["label"]) for s in lg["sources"]), e(lg["checked_at"]),
                 (lambda rel: ('<section class="related"><h2>このリーグの記事</h2><div class="post-grid">%s</div></section>' % "".join(article_card(a, ctx) for a in rel)) if rel else "")(
                     related_articles(ctx, leagues=[lg["id"]])))
        page("leagues/%s/index.html" % lg["id"], "%s｜リーグ順位｜%s" % (lg["name"], ctx["site"]["title"]), content, ctx,
             description="%sの順位表（公式発表）。" % lg["name"], kind="league", nav="leagues")


def latest_results(ctx, limit=4):
    """結果が掲載された試合を新しい順に。"""
    out = [(ev, g) for ev in ctx["events"] for g in ev.get("games", []) if L.game_result(g)]
    out.sort(key=lambda x: x[0]["date"], reverse=True)
    return out[:limit]


def build_notes(ctx):
    arts = ctx["articles"]
    types = [k for k in L.ARTICLE_TYPES if any(a.get("type", "memo") == k for a in arts)]
    chips = '<button type="button" data-type-filter="" aria-pressed="true">すべて</button>' + "".join(
        '<button type="button" data-type-filter="%s" aria-pressed="false">%s</button>' % (k, e(L.ARTICLE_TYPES[k]["label"])) for k in types)
    items = "\n".join(article_card(a, ctx, "post-card is-lead" if i == 0 else "post-card") for i, a in enumerate(arts)) \
        or '<p class="empty">記事はまだありません。</p>'
    content = """<section class="wrap section page-head">
  <p class="eyebrow">( STORIES )</p>
  <h1>記事</h1>
  <p class="lead">観戦メモ、プレビュー、試合レポート、リーグ戦のまとめ。どの記事も、{{site_title}} が公式発表から確認した大会データ（日程・対戦・スコア・順位表）をもとに書いています。</p>
</section>
<section class="wrap section">
  <div class="tabs type-tabs" role="group" aria-label="記事の種類">%s</div>
  <div class="post-grid" id="posts">%s</div>
  <p class="fine ai-note">「AI×編集部」の記事は、公式発表から確認した大会データだけを材料にAIが下書きし、編集部が承認したものだけを公開しています。取材にもとづく記事ではありません。本文のスコアと2桁以上の数字は、公開の処理の中で大会データと自動で照合しています。<a href="{{org_url}}editorial/">編集方針・AIの利用</a></p>
</section>""" % (chips if len(types) > 1 else "", items)
    page("notes/index.html", "記事｜%s" % ctx["site"]["title"], content, ctx, kind="notes", nav="notes",
         description="ラクロスの観戦メモ、大会プレビュー、試合レポート、リーグ戦のまとめ。")
    for a in arts:
        t = type_of(a)
        body = render_markdown(a["_body"], ctx)
        evs = [ctx["events_by_id"][i] for i in a["events"]]
        lgs = [ctx["leagues_by_id"][i] for i in a.get("leagues", [])]
        evlist = "".join('<li><a href="{{root}}events/%s/">%s（%s）</a></li>' % (
            ev["id"], e(event_title(ev, ctx["series"])), e(L.fmt_date(ev["date"], with_year=False))) for ev in evs)
        evlist += "".join('<li><a href="{{root}}leagues/%s/">%s</a></li>' % (lg["id"], e(lg["name"])) for lg in lgs)
        draft = '<p class="status-note postponed">下書きプレビュー（公開版には含まれません）</p>' if a["status"] == "draft" else ""
        author = "{{site_title}} 編集部" if a.get("author") != "ai" else "AI下書き・{{site_title}} 編集部承認"
        disclosure = ""
        if a.get("author") == "ai":
            disclosure = '<aside class="ai-disclosure"><b>この記事のつくり方</b><p>{{site_title}} の大会データ（公式発表から編集部が確認した日程・対戦・スコア・順位表）だけを材料にAIが下書きし、編集部が承認して公開しました（承認日 %s）。取材にもとづく記事ではなく、試合内容の描写や選手個人の情報は含みません。本文のスコアと2桁以上の数字は、公開の処理の中で大会データと自動で照合しています。<a href="{{org_url}}editorial/">編集方針・AIの利用</a></p></aside>' % e(a.get("reviewed_at", ""))
        rel = related_articles(ctx, events=a["events"], teams=a.get("teams", []), leagues=a.get("leagues", []), exclude=a)
        rel_html = ('<section class="related"><h2>関連する記事</h2><div class="post-grid">%s</div></section>' % "".join(article_card(x, ctx) for x in rel)) if rel else ""
        content = """<div class="read-progress" aria-hidden="true"></div>
<article class="wrap section article">
  <header class="article-head">
    <p class="crumbs"><a href="{{root}}notes/">記事</a> / %s</p>
    %s
    <p class="pc-meta"><span class="chip">%s</span>%s</p>
    <h1>%s</h1>
    <p class="byline"><time datetime="%s">%s</time> 公開 · %s</p>
    %s
  </header>
  <div class="narrow article-body">
    <p class="lead">%s</p>
    <div class="prose">%s</div>
    %s
    <div class="actions"><button type="button" class="btn btn-ghost" data-share>共有</button></div>
    %s
    <section class="related"><h2>この記事のデータ</h2><ul class="plain">%s</ul>
    <p class="fine">記事内の日程・会場・時刻・チケット・配信・スコア・順位は大会データ（各大会ページ・順位表）から表示しています。</p></section>
  </div>
  %s
</article>""" % (e(t["label"]), draft, e(t["label"]), ai_badge(a), e(a["title"]), a["date"], e(L.fmt_date(a["date"])), e(author),
                 cover(a, "article-cover"), e(a.get("summary", "")), body, disclosure, ad_slot("article-bottom", ctx), evlist, rel_html)
        page("notes/%s/index.html" % a["slug"], "%s｜%s" % (a["title"], ctx["site"]["title"]), content, ctx,
             description=a.get("summary"), kind="article", nav="notes", og_type="article")


def build_guide(ctx):
    content = """<section class="wrap section page-head">
  <p class="eyebrow">( FIRST GAME )</p>
  <h1>はじめてのラクロス観戦</h1>
  <p class="lead">観たい試合を決めてから会場に着くまでの流れを、3つのステップで紹介します。</p>
</section>
<section class="wrap section narrow prose guide-steps">
  <h2 id="step-1"><span>01</span>大会を選ぶ</h2>
  <div class="guide-illust">%s</div>
  <p>母校や地元のチームを応援したいなら、大学やクラブの大会から探すのが近道です。<a href="{{root}}calendar/">大会日程</a>では区分と開催地で絞り込めます。秋から冬にかけては、各地区を勝ち抜いたチームによる全国大会が行われます。</p>
  <h2 id="step-2"><span>02</span>チケットと会場を確認する</h2>
  <div class="guide-illust">%s</div>
  <p>出かける前に、開催日、試合の開始時刻、会場の最寄り駅、チケットの販売方法を確認しておきましょう。全国大会はオンラインで前売りを販売し、当日券を前売りより高く設定している場合があります。各大会ページに、公式に確認できたチケットと配信の案内を載せています。</p>
  <p>現地に行けない日は、公式のライブ配信が用意されている大会もあります。</p>
  <h2 id="step-3"><span>03</span>ボールの行方を追う</h2>
  <div class="guide-illust">%s</div>
  <p>最初はスティックの先のボールに注目してください。パスで守備を動かす場面や、こぼれ球を拾って攻守が入れ替わる瞬間が見どころです。試合は男子がフェイスオフ、女子がドローで始まります。</p>
  <h2>観戦前のチェックリスト</h2>
  <ul>
    <li>開始時刻と会場（大会ページの「公式案内」で最新情報を確認）</li>
    <li>チケットの購入方法と当日券の有無</li>
    <li>会場までの交通手段（駐車場は混雑することがあります）</li>
    <li>屋外会場では防寒・日差し対策</li>
  </ul>
  <div class="actions"><a class="btn" href="{{root}}calendar/">大会日程を見る</a><a class="btn btn-ghost" href="%s" rel="noopener" target="_blank">日本ラクロス協会</a></div>
</section>""" % (illust("guide-find.svg"), illust("guide-check.svg"), illust("guide-watch.svg"), e(ctx["site"]["jla_top"]))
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


def build(today=None, drafts=False, events_path=None, ads_preview=False):
    global SITE_IMAGE_CREDIT
    site = L.load_site()
    SITE_IMAGE_CREDIT = site.get("image_credit", "")
    data = L.load_events(events_path or L.EVENTS_FILE)
    events = sorted(data["events"], key=lambda ev: (ev["date"], ev["id"]))
    articles = [a for a in L.load_articles() if a.get("status") == "published" or (drafts and a.get("status") == "draft")]
    articles.sort(key=lambda a: (a["date"], a["slug"]), reverse=True)
    ctx = {"site": site, "series": data["series"], "events": events,
           "events_by_id": {ev["id"]: ev for ev in events}, "articles": articles,
           "venues": data.get("venues", []), "venues_by_id": {v["id"]: v for v in data.get("venues", [])},
           "teams": data.get("teams", []), "teams_by_id": {t["id"]: t for t in data.get("teams", [])},
           "leagues": data.get("leagues", []), "leagues_by_id": {g["id"]: g for g in data.get("leagues", [])},
           "ads": L.load_json(ROOT / "ads.json"), "ads_preview": ads_preview,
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
    p.add_argument("--ads-preview", action="store_true", help="空の広告枠も位置がわかるように表示する（確認用）")
    args = p.parse_args(argv)
    global DIST
    if args.out:
        DIST = Path(args.out).resolve()
    today = L.parse_date(args.today) if args.today else None
    ctx = build(today=today, drafts=args.drafts, events_path=args.events, ads_preview=args.ads_preview)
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
