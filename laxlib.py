"""LAX FIELD 共通ライブラリ：大会データと記事の読み込み、日本時間の扱い。

build.py / scripts/validate.py / scripts/diff_events.py から共通で使う。
標準ライブラリのみ（Python 3.9 以上）。
"""
import datetime as dt
import json
import re
from pathlib import Path

try:
    from zoneinfo import ZoneInfo
    JST = ZoneInfo("Asia/Tokyo")
except Exception:  # zoneinfo が使えない環境向け
    JST = dt.timezone(dt.timedelta(hours=9), "JST")

ROOT = Path(__file__).resolve().parent
EVENTS_FILE = ROOT / "events.json"
ARTICLES_DIR = ROOT / "articles"
SITE_FILE = ROOT / "site.json"
SPORT_FILE = ROOT / "sport.json"   # 競技ごとに変える設定（区分・男女・順位表の項目）

WEEKDAYS = "月火水木金土日"
SPORT = json.loads(SPORT_FILE.read_text(encoding="utf-8"))
CATEGORIES = SPORT["categories"]
TEAM_KINDS = SPORT["team_kinds"]
DIVISIONS = SPORT["divisions"]
STATUSES = {"scheduled": "開催予定", "postponed": "延期", "cancelled": "中止"}
ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
SHORTCODE_RE = re.compile(r"\{\{(event|date|venue|results):([a-z0-9-]+)\}\}")   # 大会IDを参照
REF_RE = re.compile(r"\{\{(team|league|standings):([a-z0-9-]+)\}\}")            # チーム・リーグIDを参照

# 記事の種類（前付け type）。label は一覧の表示名、en はカバーの英字
ARTICLE_TYPES = {
    "memo": {"label": "観戦メモ", "en": "MATCH NOTE"},
    "preview": {"label": "プレビュー", "en": "PREVIEW"},
    "recap": {"label": "試合レポート", "en": "RECAP"},
    "standings": {"label": "リーグ戦まとめ", "en": "STANDINGS"},
    "feature": {"label": "特集", "en": "FEATURE"},
}
LIST_FIELDS = ("events", "leagues", "teams")


def today_jst():
    return dt.datetime.now(JST).date()


def parse_date(value):
    """YYYY-MM-DD を date に。不正なら ValueError。"""
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("日付は YYYY-MM-DD 形式で指定してください: %r" % (value,))
    return dt.date.fromisoformat(value)


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_site():
    return load_json(SITE_FILE)


def load_events(path=EVENTS_FILE):
    return load_json(path)


def parse_front_matter(text):
    """--- で囲んだ key: value 形式の前付けを読む（依存ライブラリなし）。"""
    if not text.startswith("---\n"):
        return {}, text
    end = text.find("\n---", 4)
    if end < 0:
        return {}, text
    head = text[4:end]
    body = text[end + 4:].lstrip("\n")
    meta = {}
    for line in head.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if ":" not in line:
            raise ValueError("前付けの行を解釈できません: %r" % line)
        key, value = line.split(":", 1)
        meta[key.strip()] = value.strip()
    for k in LIST_FIELDS:
        if k in meta:
            meta[k] = [x.strip() for x in meta[k].strip("[]").split(",") if x.strip()]
    return meta, body


def load_articles(directory=ARTICLES_DIR):
    articles = []
    for path in sorted(Path(directory).glob("*.md")):
        meta, body = parse_front_matter(path.read_text(encoding="utf-8"))
        meta["_path"] = path
        meta["_body"] = body
        for k in LIST_FIELDS:
            meta.setdefault(k, [])
        meta.setdefault("type", "memo")
        meta.setdefault("author", "editorial")
        articles.append(meta)
    return articles


def event_when(event, today=None):
    """日本時間の今日を基準に upcoming / today / finished を返す。"""
    today = today or today_jst()
    d = parse_date(event["date"])
    if d > today:
        return "upcoming"
    if d == today:
        return "today"
    return "finished"


def venue_name(event, venues_by_id):
    """大会の会場表示名（会場名 + ピッチ等の詳細）。"""
    v = venues_by_id.get(event.get("venue_id"))
    name = v["name"] if v else event.get("venue_id", "")
    return name + (" " + event["venue_detail"] if event.get("venue_detail") else "")


def game_result(game):
    """スコアがあれば (勝者ID, 敗者ID, 勝者得点, 敗者得点)。同点は勝者・敗者を teams の順に返す。"""
    if not game.get("score") or not game.get("teams"):
        return None
    (a, b), (sa, sb) = game["teams"], game["score"]
    return (a, b, sa, sb) if sa >= sb else (b, a, sb, sa)


def fmt_date(value, with_year=True):
    d = parse_date(value) if isinstance(value, str) else value
    s = "%d月%d日（%s）" % (d.month, d.day, WEEKDAYS[d.weekday()])
    return ("%d年" % d.year + s) if with_year else s


NUM_RE = re.compile(r"\d+")
SCORE_RE = re.compile(r"(\d+)\s*(?:-|－|–|対)\s*(\d+)")


def article_facts(article, data):
    """記事が使ってよい事実（数字・スコア）を大会データから集める。AI記事の事実検証と scripts/factsheet.py で使う。

    対象: 前付けの events / leagues / teams、その大会に出るチームの掲載試合すべて、そのチームが載っている順位表。
    """
    events = {ev["id"]: ev for ev in data["events"]}
    leagues = {lg["id"]: lg for lg in data.get("leagues", [])}
    teams = set(article.get("teams", []))
    evs = [events[i] for i in article.get("events", []) if i in events]
    for ev in evs:
        for g in ev.get("games", []):
            teams.update(g.get("teams") or [])
    for i in article.get("leagues", []):
        if i in leagues:
            teams.update(r["team"] for r in leagues[i]["standings"])
    games = [(ev, g) for ev in data["events"] for g in ev.get("games", [])
             if ev in evs or set(g.get("teams") or []) & teams]
    lgs = [lg for lg in leagues.values() if lg["id"] in article.get("leagues", [])
           or any(r["team"] in teams for r in lg["standings"])]
    numbers, scores = set(), set()

    def add_text(t):
        numbers.update(int(x) for x in NUM_RE.findall(str(t)))

    for ev, g in games:
        add_text(ev["date"]); add_text(ev["round"]); add_text(data["series"][ev["series"]]["name"])
        add_text(g.get("start", "")); add_text(g["matchup"])
        if g.get("score"):
            a, b = g["score"]
            numbers.update((a, b))
            scores.update(((a, b), (b, a)))
    for lg in lgs:
        add_text(lg["name"]); add_text(lg.get("season", "")); add_text(lg.get("as_of", ""))
        for r in lg["standings"]:
            for v in r.values():
                add_text(v)
    return {"numbers": numbers, "scores": scores, "teams": teams, "games": games, "leagues": lgs}
