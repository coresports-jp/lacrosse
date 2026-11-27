#!/usr/bin/env python3
"""events.json の変更前後を比べ、PR本文用のMarkdownを出力する。

  python3 scripts/diff_events.py --base origin/main          # git の比較元
  python3 scripts/diff_events.py --base-file old-events.json # ファイル同士
  python3 scripts/diff_events.py --base origin/main --json   # 機械可読

分類: 新規 / 延期 / 中止 / 日程変更 / 会場変更 / その他の変更 / 削除（エラー扱い）
変更がなければ「変更なし」と出力し、終了コード 3 を返す（ルーティンはPRを作らない）。
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import laxlib as L  # noqa: E402

IGNORE = {"checked_at", "history"}


def load_base(args):
    if args.base_file:
        return L.load_events(args.base_file)
    try:
        out = subprocess.run(["git", "show", "%s:events.json" % args.base], cwd=L.ROOT,
                             check=True, capture_output=True, text=True).stdout
    except subprocess.CalledProcessError as ex:
        sys.exit("比較元 %s の events.json を取得できません: %s" % (args.base, ex.stderr.strip()))
    return json.loads(out)


def fmt(v):
    if v is None or v == "" or v == []:
        return "（なし）"
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False)
    return str(v)


def classify(old, new):
    kinds = []
    if new["status"] != old["status"]:
        kinds.append({"postponed": "延期", "cancelled": "中止", "scheduled": "開催予定に戻る"}[new["status"]])
    if new["date"] != old["date"]:
        kinds.append("日程変更")
    if new["venue"] != old["venue"] or new.get("region") != old.get("region"):
        kinds.append("会場変更")
    return kinds or ["その他の変更"]


def diff(base, head):
    old = {ev["id"]: ev for ev in base.get("events", [])}
    new = {ev["id"]: ev for ev in head.get("events", [])}
    result = {"added": [], "changed": [], "removed": [], "rechecked": []}
    for eid, ev in new.items():
        if eid not in old:
            result["added"].append(ev)
            continue
        o = old[eid]
        fields = [k for k in sorted(set(o) | set(ev)) if k not in IGNORE and o.get(k) != ev.get(k)]
        if fields:
            result["changed"].append({"id": eid, "kinds": classify(o, ev),
                                      "fields": [(k, o.get(k), ev.get(k)) for k in fields], "event": ev})
        elif o.get("checked_at") != ev.get("checked_at"):
            result["rechecked"].append(eid)
    result["removed"] = [old[eid] for eid in old if eid not in new]
    return result


def to_markdown(r):
    lines = []
    if r["removed"]:
        lines.append("### ⚠ 削除された大会（要確認・原則禁止）")
        for ev in r["removed"]:
            lines.append("- `%s` %s %s" % (ev["id"], ev["date"], ev["venue"]))
        lines.append("")
    if r["added"]:
        lines.append("### 新規大会")
        lines.append("| ID | 開催日 | 区分 | ラウンド | 会場 | 出典 |")
        lines.append("|---|---|---|---|---|---|")
        for ev in r["added"]:
            lines.append("| `%s` | %s | %s | %s | %s | %s |" % (
                ev["id"], ev["date"], ev["category"], ev["round"], ev["venue"],
                " ".join("[%s](%s)" % (s["label"], s["url"]) for s in ev["sources"])))
        lines.append("")
    if r["changed"]:
        lines.append("### 変更")
        for c in r["changed"]:
            lines.append("#### `%s`（%s）" % (c["id"], "・".join(c["kinds"])))
            lines.append("| 項目 | 変更前 | 変更後 |")
            lines.append("|---|---|---|")
            for k, a, b in c["fields"]:
                lines.append("| %s | %s | %s |" % (k, fmt(a).replace("|", "\\|"), fmt(b).replace("|", "\\|")))
            lines.append("出典: " + " ".join("[%s](%s)" % (s["label"], s["url"]) for s in c["event"]["sources"]))
            lines.append("")
    if r["rechecked"]:
        lines.append("### 内容変更なし・確認日のみ更新")
        lines.append(", ".join("`%s`" % x for x in r["rechecked"]))
        lines.append("")
    return "\n".join(lines).strip() or "変更なし"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="origin/main")
    ap.add_argument("--base-file")
    ap.add_argument("--head-file", default=str(L.EVENTS_FILE))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    r = diff(load_base(args), L.load_events(args.head_file))
    if args.json:
        print(json.dumps({k: (v if k == "rechecked" else [x.get("id") if "id" in x else x for x in v])
                          for k, v in r.items()}, ensure_ascii=False, indent=1))
    else:
        print(to_markdown(r))
    if not (r["added"] or r["changed"] or r["removed"]):
        return 3
    return 1 if r["removed"] else 0


if __name__ == "__main__":
    sys.exit(main())
