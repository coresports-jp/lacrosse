#!/usr/bin/env python3
"""AIが記事を書くための「ファクトシート」を大会データから作る。

記事に書いてよい事実はここに出たものだけ（scripts/validate.py が author: ai の記事の数字とスコアを照合する）。

  python3 scripts/factsheet.py --event jnclc2026-sf-tokyo
  python3 scripts/factsheet.py --league kanto-u-m-2026-a
  python3 scripts/factsheet.py --event jclc2026-final --team grizzlies --team neo
  python3 scripts/factsheet.py --suggest          # 今書ける記事の候補を一覧
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import laxlib as L  # noqa: E402


def team_name(tid, teams):
    return teams[tid]["name"] if tid in teams else tid


def game_line(ev, g, teams, series):
    s = "- %s %s %s %s：%s" % (ev["date"], series[ev["series"]]["name"], ev["round"], g["division"], g["matchup"])
    if g.get("start"):
        s += "（開始 %s）" % g["start"]
    if L.game_result(g):
        w, l, ws, ls = L.game_result(g)
        s += " → 結果 %s %d-%d %s" % (team_name(w, teams), ws, ls, team_name(l, teams))
        if g.get("result_note"):
            s += "（%s）" % g["result_note"]
    elif L.event_when(ev) == "finished":
        s += " → 結果は未掲載（書かない）"
    return s


def standings_lines(lg, teams, only=None):
    cols = L.SPORT["standings_columns"]
    out = ["### %s（%s・%s／星取表 %s 更新）" % (lg["name"], lg["category"], lg["division"], lg.get("as_of", "?")),
           "| 順位 | チーム | " + " | ".join(c["label"] for c in cols) + " |",
           "|---|---|" + "---|" * len(cols)]
    for r in lg["standings"]:
        if only and r["team"] not in only:
            continue
        out.append("| %s | %s (`%s`) | %s |" % (r["rank"], team_name(r["team"], teams), r["team"],
                                              " | ".join(str(r.get(c["key"], "–")) for c in cols)))
    return out


def sheet(args, data):
    teams = {t["id"]: t for t in data["teams"]}
    venues = {v["id"]: v for v in data["venues"]}
    series = data["series"]
    a = {"events": args.event or [], "leagues": args.league or [], "teams": args.team or []}
    facts = L.article_facts(a, data)
    out = ["# ファクトシート", "", "記事の前付けに `events: %s` `leagues: %s` `teams: %s` を書くと、この範囲の数字が事実検証の対象になる。" % (
        ", ".join(a["events"]), ", ".join(a["leagues"]), ", ".join(sorted(facts["teams"]))), ""]
    evs = {ev["id"]: ev for ev in data["events"]}
    for eid in a["events"]:
        ev = evs[eid]
        out += ["## 大会 `%s`" % eid,
                "- 大会: %s（%s）%s" % (series[ev["series"]]["name"], ev["category"], ev["round"]),
                "- 日付: %s（本文には書かず {{date:%s}} を使う）／状態: %s" % (ev["date"], eid, L.STATUSES[ev["status"]]),
                "- 会場: %s %s（本文では {{venue:%s}}）" % (venues[ev["venue_id"]]["name"], ev.get("venue_detail", ""), eid),
                "- チケット: %s／配信: %s" % ("公式案内あり" if ev.get("tickets") else "公式案内なし（書かない）",
                                         "公式案内あり" if ev.get("streaming") else "公式案内なし（書かない）"),
                "- 確認日: %s／出典: %s" % (ev["checked_at"], ev["sources"][0]["url"])]
        if ev.get("summary"):
            out.append("- 紹介文: %s" % ev["summary"])
        out += [game_line(ev, g, teams, series) for g in ev.get("games", [])] + [""]
    out.append("## チームの掲載試合（日付順）")
    for tid in sorted(facts["teams"], key=lambda t: team_name(t, teams)):
        games = [(ev, g) for ev, g in facts["games"] if tid in (g.get("teams") or [])]
        if not games:
            continue
        out.append("### %s (`%s`・%s)" % (team_name(tid, teams), tid, teams[tid]["kind"]))
        out += [game_line(ev, g, teams, series) for ev, g in sorted(games, key=lambda x: x[0]["date"])]
    out.append("")
    if facts["leagues"]:
        out.append("## 順位表（公式の星取表の数字。計算・推測しない）")
        for lg in facts["leagues"]:
            only = None if lg["id"] in a["leagues"] else facts["teams"]
            out += standings_lines(lg, teams, only) + [""]
    out += ["## 書いてはいけないこと",
            "- 上にない数字・スコア・順位・日付（検証でエラーになる）。選手名・監督名・観客数・天候・試合内容の描写",
            "- 結果が未掲載の試合の勝敗。「優勝候補」などの予想や断定",
            "- 公式ページの文章の転載。事実は自分の言葉でまとめる"]
    return "\n".join(out)


def suggest(data):
    today = L.today_jst()
    out = ["# 記事の候補（%s 時点）" % today]
    for ev in data["events"]:
        when = L.event_when(ev, today)
        has = any(L.game_result(g) for g in ev.get("games", []))
        if when == "finished" and has:
            out.append("- recap: `--event %s`（結果あり）" % ev["id"])
        elif when != "finished" and ev["status"] == "scheduled" and any(g.get("teams") for g in ev.get("games", [])):
            out.append("- preview: `--event %s`（対戦確定・%s）" % (ev["id"], ev["date"]))
    for lg in data.get("leagues", []):
        out.append("- standings: `--league %s`（%s）" % (lg["id"], lg["name"]))
    return "\n".join(out)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--event", action="append")
    p.add_argument("--league", action="append")
    p.add_argument("--team", action="append")
    p.add_argument("--suggest", action="store_true")
    args = p.parse_args(argv)
    data = L.load_events()
    if args.suggest:
        print(suggest(data))
        return 0
    if not (args.event or args.league or args.team):
        p.error("--event / --league / --team のいずれかを指定してください")
    print(sheet(args, data))
    return 0


if __name__ == "__main__":
    sys.exit(main())
