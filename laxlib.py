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
SHORTCODE_RE = re.compile(r"\{\{(event|date|venue):([a-z0-9-]+)\}\}")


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
    if "events" in meta:
        meta["events"] = [x.strip() for x in meta["events"].strip("[]").split(",") if x.strip()]
    return meta, body


def load_articles(directory=ARTICLES_DIR):
    articles = []
    for path in sorted(Path(directory).glob("*.md")):
        meta, body = parse_front_matter(path.read_text(encoding="utf-8"))
        meta["_path"] = path
        meta["_body"] = body
        meta.setdefault("events", [])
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
