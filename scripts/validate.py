#!/usr/bin/env python3
"""大会データ・記事・生成ページの検証。エラーがあれば終了コード1。

  python3 scripts/validate.py            # データ検証 + dist/ の内部リンク検証
  python3 scripts/validate.py --data-only
  python3 scripts/validate.py --base-file old-events.json   # 既存IDの削除も検出

チェック内容:
  - 大会: 必須項目、ID形式・重複、日付形式（date / checked_at / original_date / history）、
          区分・状態の値、series の存在、URL形式、確認日が未来でないこと
  - 記事: 必須項目、slug 重複、日付、状態、存在しない大会IDへの参照（前付け・本文の両方）
  - 生成ページ: href/src の内部リンク先とページ内アンカーの存在、<title> の重複
  - 警告: 記事本文に日付・時刻を直接書いている箇所（大会データの参照を推奨）
"""
import argparse
import html.parser
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit, unquote

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import laxlib as L  # noqa: E402

REQUIRED_EVENT = ["id", "series", "category", "round", "date", "region", "venue", "status", "sources", "checked_at"]
REQUIRED_ARTICLE = ["title", "slug", "date", "status", "events", "summary"]
ARTICLE_STATUSES = {"draft", "published"}

errors, warnings = [], []


def err(msg):
    errors.append(msg)


def warn(msg):
    warnings.append(msg)


def check_url(where, url):
    if not isinstance(url, str) or not re.match(r"^https://[^\s]+$", url):
        err("%s: URLは https:// で始まる必要があります: %r" % (where, url))


def check_date(where, value):
    try:
        return L.parse_date(value)
    except (ValueError, TypeError) as ex:
        err("%s: 不正な日付 %r（%s）" % (where, value, ex))
        return None


def validate_events(data, base=None):
    today = L.today_jst()
    series = data.get("series", {})
    for sid, s in series.items():
        for k in ("name", "official_name", "category", "official_url"):
            if not s.get(k):
                err("series[%s]: %s がありません" % (sid, k))
        if s.get("official_url"):
            check_url("series[%s].official_url" % sid, s["official_url"])
    seen = {}
    events = data.get("events")
    if not isinstance(events, list):
        err("events.json: events が配列ではありません")
        return {}
    for i, ev in enumerate(events):
        where = "events[%d](%s)" % (i, ev.get("id", "?"))
        for k in REQUIRED_EVENT:
            if ev.get(k) in (None, "", []):
                err("%s: 必須項目 %s がありません" % (where, k))
        eid = ev.get("id", "")
        if eid and not L.ID_RE.match(eid):
            err("%s: IDは英小文字・数字・ハイフンのみ: %r" % (where, eid))
        if eid in seen:
            err("%s: IDが重複しています（events[%d] と同じ）" % (where, seen[eid]))
        seen[eid] = i
        if ev.get("series") and ev["series"] not in series:
            err("%s: series %r が定義されていません" % (where, ev["series"]))
        if ev.get("category") and ev["category"] not in L.CATEGORIES:
            err("%s: category は %s のいずれか: %r" % (where, L.CATEGORIES, ev["category"]))
        if ev.get("status") and ev["status"] not in L.STATUSES:
            err("%s: status は %s のいずれか: %r" % (where, list(L.STATUSES), ev["status"]))
        if ev.get("date"):
            check_date(where + ".date", ev["date"])
        if ev.get("original_date"):
            check_date(where + ".original_date", ev["original_date"])
        if ev.get("checked_at"):
            c = check_date(where + ".checked_at", ev["checked_at"])
            if c and c > today:
                err("%s: checked_at %s が未来の日付です" % (where, c))
        for j, s in enumerate(ev.get("sources") or []):
            if not s.get("label"):
                err("%s.sources[%d]: label がありません" % (where, j))
            check_url("%s.sources[%d]" % (where, j), s.get("url"))
        if ev.get("tickets"):
            check_url(where + ".tickets", ev["tickets"].get("url"))
        for j, s in enumerate(ev.get("streaming") or []):
            check_url("%s.streaming[%d]" % (where, j), s.get("url"))
            if not s.get("label"):
                err("%s.streaming[%d]: label がありません" % (where, j))
        for j, g in enumerate(ev.get("games") or []):
            if not g.get("division") or not g.get("matchup"):
                err("%s.games[%d]: division と matchup が必要です" % (where, j))
            if g.get("start") and not re.fullmatch(r"\d{1,2}:\d{2}", g["start"]):
                err("%s.games[%d]: start は HH:MM 形式: %r" % (where, j, g["start"]))
        for j, h in enumerate(ev.get("history") or []):
            check_date("%s.history[%d]" % (where, j), h.get("date"))
        if ev.get("status") == "postponed" and not ev.get("status_note") and not ev.get("original_date"):
            warn("%s: 延期の大会は status_note か original_date の記載を推奨" % where)
    if base is not None:
        old_ids = {ev["id"] for ev in base.get("events", [])}
        for gone in sorted(old_ids - set(seen)):
            err("既存の大会ID %s が削除されています。終了・中止の大会も履歴として残してください" % gone)
    return {ev.get("id"): ev for ev in events}


DATE_IN_TEXT = re.compile(r"\d{1,2}月\d{1,2}日|\d{1,2}/\d{1,2}|\d{1,2}:\d{2}")


def validate_articles(articles, events_by_id):
    slugs = {}
    for a in articles:
        where = "articles/%s" % a["_path"].name
        for k in REQUIRED_ARTICLE:
            if a.get(k) in (None, "", []):
                err("%s: 必須項目 %s がありません" % (where, k))
        if a.get("slug"):
            if not L.ID_RE.match(a["slug"]):
                err("%s: slug は英小文字・数字・ハイフンのみ: %r" % (where, a["slug"]))
            if a["slug"] in slugs:
                err("%s: slug が %s と重複しています" % (where, slugs[a["slug"]]))
            slugs[a["slug"]] = where
        if a.get("date"):
            check_date(where + ".date", a["date"])
        if a.get("status") and a["status"] not in ARTICLE_STATUSES:
            err("%s: status は draft / published: %r" % (where, a["status"]))
        for eid in a.get("events", []):
            if eid not in events_by_id:
                err("%s: 前付け events に存在しない大会ID %s" % (where, eid))
        body = a["_body"]
        for m in L.SHORTCODE_RE.finditer(body):
            if m.group(2) not in events_by_id:
                err("%s: 本文に存在しない大会ID %s" % (where, m.group(2)))
            elif m.group(1) == "event" and m.group(2) not in a.get("events", []):
                warn("%s: 本文の大会ID %s が前付け events にありません" % (where, m.group(2)))
        plain = re.sub(r"<!--.*?-->", "", L.SHORTCODE_RE.sub("", body), flags=re.S)
        for m in DATE_IN_TEXT.finditer(plain):
            warn("%s: 本文に日付・時刻 %r を直接記載しています。{{date:ID}} や {{event:ID}} で大会データを参照してください"
                 % (where, m.group(0)))


class LinkParser(html.parser.HTMLParser):
    def __init__(self):
        super().__init__()
        self.links, self.ids, self.title, self._in_title = [], set(), "", False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if a.get("id"):
            self.ids.add(a["id"])
        for k in ("href", "src"):
            if a.get(k):
                self.links.append(a[k])
        if tag == "title":
            self._in_title = True

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data


def validate_dist(dist):
    if not dist.exists():
        err("dist/ がありません。先に python3 build.py を実行してください")
        return
    pages = {}
    for p in dist.rglob("*.html"):
        lp = LinkParser()
        lp.feed(p.read_text(encoding="utf-8"))
        pages[p.resolve()] = lp
    titles = {}
    for p, lp in pages.items():
        rel = p.relative_to(dist.resolve())
        if not lp.title.strip():
            err("dist/%s: <title> がありません" % rel)
        elif lp.title in titles:
            err("dist/%s: <title> が dist/%s と重複: %s" % (rel, titles[lp.title], lp.title))
        else:
            titles[lp.title] = rel
        if "{{" in p.read_text(encoding="utf-8"):
            err("dist/%s: 未置換のテンプレート記号 {{ が残っています" % rel)
        for link in lp.links:
            u = urlsplit(link)
            if u.scheme or link.startswith("//") or link.startswith("mailto:"):
                continue
            if link.startswith("/"):
                err("dist/%s: ルート相対リンクは公開先のパスに依存するため不可: %s" % (rel, link))
                continue
            if u.path:
                target = (p.parent / unquote(u.path)).resolve()
                if target.is_dir() or u.path.endswith("/"):
                    target = target / "index.html"
            else:
                target = p
            if not target.exists():
                err("dist/%s: リンク切れ %s" % (rel, link))
                continue
            if u.fragment and target in pages and u.fragment not in pages[target].ids:
                err("dist/%s: アンカー #%s が %s にありません" % (rel, u.fragment, target.relative_to(dist.resolve())))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-only", action="store_true")
    ap.add_argument("--events", default=str(L.EVENTS_FILE))
    ap.add_argument("--articles", default=str(L.ARTICLES_DIR))
    ap.add_argument("--dist", default=str(L.ROOT / "dist"))
    ap.add_argument("--base-file", help="比較元の events.json（IDの削除を検出）")
    args = ap.parse_args(argv)
    try:
        data = L.load_events(args.events)
    except Exception as ex:
        err("events.json を読めません: %s" % ex)
        data = {"events": []}
    base = L.load_events(args.base_file) if args.base_file else None
    by_id = validate_events(data, base)
    try:
        articles = L.load_articles(args.articles)
    except Exception as ex:
        err("記事を読めません: %s" % ex)
        articles = []
    validate_articles(articles, by_id)
    if not args.data_only:
        validate_dist(Path(args.dist))
    for w in warnings:
        print("警告: " + w)
    for x in errors:
        print("エラー: " + x)
    print("検証結果: エラー %d 件、警告 %d 件（大会 %d 件、記事 %d 本）" % (len(errors), len(warnings), len(by_id), len(articles)))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
