#!/usr/bin/env python3
"""大会データ・記事・生成ページの検証。エラーがあれば終了コード1。

  python3 scripts/validate.py            # データ検証 + dist/ の内部リンク検証
  python3 scripts/validate.py --data-only
  python3 scripts/validate.py --base-file old-events.json   # 既存IDの削除も検出

チェック内容:
  - 大会: 必須項目、ID形式・重複、日付形式（date / checked_at / original_date / history）、
          区分・状態の値、series・会場IDの存在、URL形式、確認日が未来でないこと
  - 試合: チームIDの存在、スコアの形式（teams と同じ並びの整数2つ）
  - 会場・チーム・リーグ: 必須項目、ID形式・重複、参照先の存在、使われていない項目（警告）
  - --base-file 指定時: 大会・会場・チーム・リーグのIDの削除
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

REQUIRED_EVENT = ["id", "series", "category", "round", "date", "region", "venue_id", "status", "sources", "checked_at"]
REQUIRED_VENUE = ["id", "name", "region"]
REQUIRED_TEAM = ["id", "name", "kind"]
REQUIRED_LEAGUE = ["id", "name", "category", "division", "region", "standings", "sources", "checked_at"]
COLLECTIONS = ("venues", "teams", "leagues")
REQUIRED_ARTICLE = ["title", "slug", "date", "status", "summary"]
ARTICLE_AUTHORS = {"editorial", "ai"}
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


def validate_collection(name, items, required):
    """会場・チーム・リーグの共通チェック。{id: item} を返す。"""
    out = {}
    if not isinstance(items, list):
        err("events.json: %s が配列ではありません" % name)
        return out
    for i, it in enumerate(items):
        where = "%s[%d](%s)" % (name, i, it.get("id", "?"))
        for k in required:
            if it.get(k) in (None, "", []):
                err("%s: 必須項目 %s がありません" % (where, k))
        iid = it.get("id", "")
        if iid and not L.ID_RE.match(iid):
            err("%s: IDは英小文字・数字・ハイフンのみ: %r" % (where, iid))
        if iid in out:
            err("%s: IDが重複しています" % where)
        out[iid] = it
        if it.get("url"):
            check_url(where + ".url", it["url"])
        for j, x in enumerate(it.get("links") or []):
            check_url("%s.links[%d]" % (where, j), x.get("url"))
            if not x.get("label"):
                err("%s.links[%d]: label がありません" % (where, j))
    return out


def validate_events(data, base=None):
    today = L.today_jst()
    series = data.get("series", {})
    venues = validate_collection("venues", data.get("venues", []), REQUIRED_VENUE)
    teams = validate_collection("teams", data.get("teams", []), REQUIRED_TEAM)
    leagues = validate_collection("leagues", data.get("leagues", []), REQUIRED_LEAGUE)
    for tid, t in teams.items():
        if t.get("kind") and t["kind"] not in L.TEAM_KINDS:
            err("teams(%s): kind は %s のいずれか: %r" % (tid, L.TEAM_KINDS, t["kind"]))
        if t.get("league") and t["league"] not in leagues:
            err("teams(%s): league %r が定義されていません" % (tid, t["league"]))
    for lid, lg in leagues.items():
        if lg.get("category") and lg["category"] not in L.CATEGORIES:
            err("leagues(%s): category は %s のいずれか" % (lid, L.CATEGORIES))
        if lg.get("division") and lg["division"] not in L.DIVISIONS:
            err("leagues(%s): division は %s のいずれか" % (lid, L.DIVISIONS))
        if lg.get("checked_at"):
            c = check_date("leagues(%s).checked_at" % lid, lg["checked_at"])
            if c and c > today:
                err("leagues(%s): checked_at %s が未来の日付です" % (lid, c))
        if lg.get("as_of"):
            check_date("leagues(%s).as_of" % lid, lg["as_of"])
        for j, s in enumerate(lg.get("sources") or []):
            check_url("leagues(%s).sources[%d]" % (lid, j), s.get("url"))
        for j, r in enumerate(lg.get("standings") or []):
            if r.get("team") not in teams:
                err("leagues(%s).standings[%d]: 存在しないチームID %r" % (lid, j, r.get("team")))
            if not isinstance(r.get("rank"), int):
                err("leagues(%s).standings[%d]: rank は整数" % (lid, j))
    used_venues, used_teams = set(), set()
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
        if ev.get("venue_id"):
            used_venues.add(ev["venue_id"])
            if ev["venue_id"] not in venues:
                err("%s: venue_id %r が venues に定義されていません" % (where, ev["venue_id"]))
            elif ev.get("region") and venues[ev["venue_id"]].get("region") != ev["region"]:
                err("%s: region %r が会場の region %r と一致しません" % (where, ev["region"], venues[ev["venue_id"]].get("region")))
        if "venue" in ev or "results" in ev:
            err("%s: venue / results は廃止しました。venue_id と games[].score を使ってください" % where)
        for j, g in enumerate(ev.get("games") or []):
            if not g.get("division") or not g.get("matchup"):
                err("%s.games[%d]: division と matchup が必要です" % (where, j))
            if g.get("division") and g["division"] not in L.DIVISIONS:
                err("%s.games[%d]: division は %s のいずれか: %r" % (where, j, L.DIVISIONS, g["division"]))
            gt = g.get("teams")
            if gt is not None:
                if not (isinstance(gt, list) and len(gt) == 2 and gt[0] != gt[1]):
                    err("%s.games[%d]: teams は異なるチームID 2つの配列" % (where, j))
                else:
                    for tid in gt:
                        used_teams.add(tid)
                        if tid not in teams:
                            err("%s.games[%d]: チームID %r が teams に定義されていません" % (where, j, tid))
            if "score" in g:
                sc = g["score"]
                if gt is None:
                    err("%s.games[%d]: score には teams が必要です" % (where, j))
                if not (isinstance(sc, list) and len(sc) == 2 and all(isinstance(x, int) and x >= 0 for x in sc)):
                    err("%s.games[%d]: score は teams と同じ並びの0以上の整数2つ: %r" % (where, j, sc))
                if ev.get("date") and ev["date"] > today.isoformat():
                    err("%s.games[%d]: 開催前の試合に score があります" % (where, j))
            if g.get("start") and not re.fullmatch(r"\d{1,2}:\d{2}", g["start"]):
                err("%s.games[%d]: start は HH:MM 形式: %r" % (where, j, g["start"]))
        for j, h in enumerate(ev.get("history") or []):
            check_date("%s.history[%d]" % (where, j), h.get("date"))
        if ev.get("status") == "postponed" and not ev.get("status_note") and not ev.get("original_date"):
            warn("%s: 延期の大会は status_note か original_date の記載を推奨" % where)
    for tid in sorted(set(teams) - used_teams):
        if not any(r.get("team") == tid for lg in leagues.values() for r in lg.get("standings", [])):
            warn("teams(%s): どの試合・順位表にも使われていません" % tid)
    for vid in sorted(set(venues) - used_venues):
        warn("venues(%s): どの大会にも使われていません" % vid)
    if base is not None:
        old_ids = {ev["id"] for ev in base.get("events", [])}
        for gone in sorted(old_ids - set(seen)):
            err("既存の大会ID %s が削除されています。終了・中止の大会も履歴として残してください" % gone)
        current = {"venues": venues, "teams": teams, "leagues": leagues}
        for name in COLLECTIONS:
            for gone in sorted({x["id"] for x in base.get(name, [])} - set(current[name])):
                err("既存の%sID %s が削除されています。公開済みのIDは残してください" % (
                    {"venues": "会場", "teams": "チーム", "leagues": "リーグ"}[name], gone))
    return {ev.get("id"): ev for ev in events}


DATE_IN_TEXT = re.compile(r"\d{1,2}月\d{1,2}日|\d{1,2}/\d{1,2}|\d{1,2}:\d{2}")


# 成果報酬（アフィリエイト）リンクのドメイン。記事本文には置かず、広告枠（ads.json）で表示する
AFFILIATE_HOSTS = re.compile(r"https?://(?:[\w-]+\.)*(?:a8\.net|moshimo\.com|valuecommerce\.com|valuecommerce\.ne\.jp|accesstrade\.net|"
                             r"afi-b\.com|felmat\.net|rentracks\.jp|linksynergy\.com|afl\.rakuten\.co\.jp|amzn\.to)\b|[?&]tag=[\w-]+-22\b", re.I)


def check_ai_facts(where, a, data):
    """AIが書いた記事（author: ai）の事実検証。本文の数字とスコアが大会データ・順位表にあるかを確かめる。

    - 「a-b」「a対b」の形はスコアとみなし、対象の試合に同じスコアがなければエラー
    - 10以上の数字は、対象の大会・試合・順位表に出てくる数字でなければエラー（1桁は件数などに使うので対象外）
    """
    facts = L.article_facts(a, data)
    body = re.sub(r"<!--.*?-->", "", a["_body"], flags=re.S)
    body = L.SHORTCODE_RE.sub("", L.REF_RE.sub("", body))
    body = re.sub(r"\]\(https?://[^)]+\)", "]", body)
    for m in L.SCORE_RE.finditer(body):
        pair = (int(m.group(1)), int(m.group(2)))
        if pair not in facts["scores"]:
            err("%s: スコア %r が対象の試合データにありません（AI記事の事実検証）" % (where, m.group(0)))
    rest = L.SCORE_RE.sub("", body)
    for m in L.NUM_RE.finditer(rest):
        n = int(m.group(0))
        if n >= 10 and n not in facts["numbers"]:
            err("%s: 数字 %s が対象の大会・試合・順位表のデータにありません（AI記事の事実検証）" % (where, m.group(0)))
    if not a.get("events") and not a.get("leagues"):
        err("%s: AI記事は前付け events か leagues で根拠のデータを指定してください" % where)


def validate_articles(articles, events_by_id, data=None):
    data = data or {"events": list(events_by_id.values()), "series": {}}
    team_ids = {t["id"] for t in data.get("teams", [])}
    league_ids = {lg["id"] for lg in data.get("leagues", [])}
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
        if not a.get("events") and not a.get("leagues"):
            err("%s: 前付け events（大会ID）か leagues（リーグID）のどちらかが必要です" % where)
        if a.get("type") not in L.ARTICLE_TYPES:
            err("%s: type は %s のいずれか: %r" % (where, " / ".join(L.ARTICLE_TYPES), a.get("type")))
        if a.get("author") not in ARTICLE_AUTHORS:
            err("%s: author は editorial / ai: %r" % (where, a.get("author")))
        if a.get("image") and not (L.ROOT / a["image"]).exists():
            err("%s: 画像 %s がありません" % (where, a["image"]))
        if a.get("image") and not a.get("image_credit"):
            err("%s: image を使う記事は image_credit が必要です（画像生成AIなら「AI生成イメージ」）" % where)
        if a.get("author") == "ai" and a.get("status") == "published":
            # 人の承認なしにAIの原稿が公開されないよう、承認日の記録を必須にする
            if not a.get("reviewed_at"):
                err("%s: AI記事を公開するには、編集者が承認した日を reviewed_at に記録してください" % where)
            else:
                check_date(where + ".reviewed_at", a["reviewed_at"])
        if AFFILIATE_HOSTS.search(a["_body"]):
            err("%s: 本文に成果報酬（アフィリエイト）リンクがあります。広告は ads.json の広告枠で表示してください（記事内に置く表示の仕組みはありません）" % where)
        for eid in a.get("events", []):
            if eid not in events_by_id:
                err("%s: 前付け events に存在しない大会ID %s" % (where, eid))
        for lid in a.get("leagues", []):
            if lid not in league_ids:
                err("%s: 前付け leagues に存在しないリーグID %s" % (where, lid))
        for tid in a.get("teams", []):
            if tid not in team_ids:
                err("%s: 前付け teams に存在しないチームID %s" % (where, tid))
        body = a["_body"]
        for m in L.SHORTCODE_RE.finditer(body):
            if m.group(2) not in events_by_id:
                err("%s: 本文に存在しない大会ID %s" % (where, m.group(2)))
            elif m.group(1) == "event" and m.group(2) not in a.get("events", []):
                warn("%s: 本文の大会ID %s が前付け events にありません" % (where, m.group(2)))
        for m in L.REF_RE.finditer(body):
            ok = m.group(2) in (team_ids if m.group(1) == "team" else league_ids)
            if not ok:
                err("%s: 本文に存在しない%sID %s" % (where, "チーム" if m.group(1) == "team" else "リーグ", m.group(2)))
        if a.get("author") == "ai" and "events" in data and "series" in data and data["series"]:
            check_ai_facts(where, a, data)
        plain = re.sub(r"<!--.*?-->", "", L.REF_RE.sub("", L.SHORTCODE_RE.sub("", body)), flags=re.S)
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


def validate_ads(path):
    """ads.json: 枠の定義、リンクの形式、画像の存在、危険なHTMLの禁止。"""
    try:
        ads = L.load_json(path)
    except Exception as ex:
        err("ads.json を読めません: %s" % ex)
        return
    for name, slot in ads.get("slots", {}).items():
        if slot.get("size") not in ("banner", "rect"):
            err("ads.json[%s]: size は banner / rect" % name)
        for j, it in enumerate(slot.get("items", [])):
            where = "ads.json[%s].items[%d]" % (name, j)
            if it.get("kind") not in ("ad", "affiliate"):
                err("%s: kind は ad（純広告）か affiliate（成果報酬型）を指定してください（読者への表示に使う）" % where)
            if it.get("html"):
                if re.search(r"<script|\son\w+\s*=|javascript:", it["html"], re.I):
                    err("%s: html に script・on〜属性・javascript: は使えません" % where)
                for a_tag in re.findall(r"<a\s[^>]*>", it["html"], re.I):
                    if not re.search(r"rel=[\"'][^\"']*sponsored", a_tag, re.I):
                        err("%s: html のリンクに rel=\"sponsored\" を付けてください（広告リンクであることを検索エンジンに伝える）" % where)
                continue
            if not it.get("title"):
                err("%s: title がありません" % where)
            check_url(where + ".url", it.get("url"))
            if it.get("image") and not (L.ROOT / it["image"]).exists():
                err("%s: 画像 %s がありません" % (where, it["image"]))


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
    validate_articles(articles, by_id, data)
    validate_ads(L.ROOT / "ads.json")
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
