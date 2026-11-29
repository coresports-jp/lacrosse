#!/usr/bin/env python3
"""Gemini API（Google AI Studio）で写真調のビジュアルを生成する。標準ライブラリのみ。

APIキーは環境変数 GEMINI_API_KEY（または GOOGLE_API_KEY）、~/.config/niche-sports/.env（全スポーツ共通）、
プロジェクト直下の .env（git 管理外）の順に探す。
キーをファイルに書き込んだり表示したりはしない。画像生成は有料（無料枠なし）。

  python3 scripts/gen_images.py --list                      # 生成できる画像の一覧
  python3 scripts/gen_images.py hero cover-recap            # .cache/generated/ に試作（サイトは変わらない）
  python3 scripts/gen_images.py --all                       # サイト用の全画像を試作
  python3 scripts/gen_images.py --article 2026-11-29-univ-first-round   # 記事のカバーを試作
  python3 scripts/gen_images.py --apply hero                # 試作を static/img/ に反映
  python3 scripts/gen_images.py --apply --article <slug>    # 記事の static/photos/ に反映し、前付けに image を追加

プロンプトは docs/image-prompts.json。実在の選手・チーム・会場に見える画像は作らない（プロンプトで禁止している）。
"""
import argparse
import base64
import json
import os
import re
import shutil
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import laxlib as L  # noqa: E402

PROMPTS = ROOT / "docs" / "image-prompts.json"
STAGE = ROOT / ".cache" / "generated"
API = "https://generativelanguage.googleapis.com/v1beta"


# APIキーの置き場所（上から順に探す）。全スポーツ共通の場所を推奨
SHARED_ENV = Path.home() / ".config" / "niche-sports" / ".env"


def api_key():
    for k in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
        if os.environ.get(k):
            return os.environ[k]
    for env in (SHARED_ENV, ROOT / ".env"):
        if not env.exists():
            continue
        for line in env.read_text(encoding="utf-8").splitlines():
            m = re.match(r"\s*(?:export\s+)?(GEMINI_API_KEY|GOOGLE_API_KEY)\s*=\s*['\"]?([^'\"\s]+)", line)
            if m:
                return m.group(2)
    raise SystemExit("APIキーが見つかりません。%s に GEMINI_API_KEY=... を書いてください（どのリポジトリにも入れない場所）。" % SHARED_ENV)


def post(url, body, key, extra_headers=None):
    headers = {"Content-Type": "application/json", "x-goog-api-key": key}
    headers.update(extra_headers or {})
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            return json.load(r)
    except urllib.error.HTTPError as ex:
        detail = ex.read().decode("utf-8", "replace")[:600]
        raise RuntimeError("HTTP %d: %s" % (ex.code, detail))


def find_image(obj):
    """応答のどこかにある画像（base64）を探す。Interactions API と generateContent の両方の形に対応。"""
    if isinstance(obj, dict):
        if obj.get("type") == "image" and isinstance(obj.get("data"), str):
            return obj["data"], obj.get("mime_type") or obj.get("mimeType")
        inline = obj.get("inlineData") or obj.get("inline_data")
        if isinstance(inline, dict) and inline.get("data"):
            return inline["data"], inline.get("mimeType") or inline.get("mime_type")
        for v in obj.values():
            r = find_image(v)
            if r:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = find_image(v)
            if r:
                return r
    return None


def generate(prompt, aspect, size, model, key):
    """画像1枚を生成して (bytes, mime) を返す。Interactions API を使い、失敗したら generateContent で再試行する。"""
    errors = []
    body = {"model": model, "input": prompt,
            "response_format": {"type": "image", "mime_type": "image/jpeg", "aspect_ratio": aspect, "image_size": size}}
    try:
        res = post(API + "/interactions", body, key, {"Api-Revision": "2026-05-20"})
        img = find_image(res)
        if img:
            return base64.b64decode(img[0]), img[1] or "image/jpeg"
        errors.append("interactions: 応答に画像がありません: %s" % json.dumps(res, ensure_ascii=False)[:300])
    except RuntimeError as ex:
        errors.append("interactions: %s" % ex)
    body = {"contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseModalities": ["IMAGE"], "imageConfig": {"aspectRatio": aspect, "imageSize": size}}}
    try:
        res = post("%s/models/%s:generateContent" % (API, model), body, key)
        img = find_image(res)
        if img:
            return base64.b64decode(img[0]), img[1] or "image/png"
        errors.append("generateContent: 応答に画像がありません: %s" % json.dumps(res, ensure_ascii=False)[:300])
    except RuntimeError as ex:
        errors.append("generateContent: %s" % ex)
    raise RuntimeError("\n  ".join(errors))


def save_jpeg(data, mime, path, max_width):
    """JPEG で保存。Pillow があれば幅を揃えて圧縮する（なければそのまま保存）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        from io import BytesIO
        from PIL import Image
        im = Image.open(BytesIO(data)).convert("RGB")
        if im.width > max_width:
            im = im.resize((max_width, round(im.height * max_width / im.width)), Image.LANCZOS)
        im.save(path, "JPEG", quality=82, optimize=True, progressive=True)
    except ImportError:
        if "png" in (mime or ""):
            path = path.with_suffix(".png")
        path.write_bytes(data)
    return path


def article_job(slug, cfg):
    arts = {a["slug"]: a for a in L.load_articles()}
    if slug not in arts:
        raise SystemExit("記事 %s が見つかりません" % slug)
    a = arts[slug]
    scene = cfg["article_scenes"].get(a.get("type", "memo"), cfg["article_scenes"]["memo"])
    return {"name": slug, "file": "static/photos/%s.jpg" % slug, "aspect": "16:9", "size": "1K", "width": 1600,
            "prompt": scene, "article": a}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("names", nargs="*", help="docs/image-prompts.json の images のキー")
    p.add_argument("--all", action="store_true")
    p.add_argument("--article", help="記事の slug（記事カバーを作る）")
    p.add_argument("--apply", action="store_true", help="試作した画像をサイトに反映する（APIは呼ばない）")
    p.add_argument("--list", action="store_true")
    p.add_argument("--model", help="モデルID（既定は docs/image-prompts.json の model）")
    args = p.parse_args(argv)
    cfg = L.load_json(PROMPTS)
    images = cfg["images"]
    if args.list:
        for k, v in images.items():
            print("%-18s %-28s %s %s" % (k, v["file"], v["aspect"], v["size"]))
        return 0
    jobs = []
    names = list(images) if args.all else args.names
    for n in names:
        if n not in images:
            raise SystemExit("不明な画像名: %s（--list で一覧）" % n)
        jobs.append(dict(images[n], name=n))
    if args.article:
        jobs.append(article_job(args.article, cfg))
    if not jobs:
        p.error("画像名、--all、--article のどれかを指定してください")

    if args.apply:
        for j in jobs:
            src = STAGE / Path(j["file"]).name
            if not src.exists():
                raise SystemExit("試作がありません: %s（先に --apply なしで生成してください）" % src.relative_to(ROOT))
            dest = ROOT / j["file"]
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
            print("反映: %s" % j["file"])
            if j.get("article"):
                set_front_matter(j["article"]["_path"], {"image": j["file"], "image_credit": "AI生成イメージ",
                                                         "image_alt": cfg["article_alt"]})
                print("前付けに image / image_alt / image_credit を追加: %s" % j["article"]["_path"].name)
        return 0

    key = api_key()
    model = args.model or cfg["model"]
    failed = 0
    for j in jobs:
        prompt = "%s. %s. %s" % (j["prompt"], cfg["style"], cfg["guardrails"])
        print("生成中: %s（%s, %s %s）" % (j["name"], model, j["aspect"], j["size"]), flush=True)
        try:
            data, mime = generate(prompt, j["aspect"], j["size"], model, key)
        except RuntimeError as ex:
            failed += 1
            print("  失敗:\n  %s" % ex)
            continue
        out = save_jpeg(data, mime, STAGE / Path(j["file"]).name, j.get("width", 1600))
        print("  保存: %s（%d KB）" % (out.relative_to(ROOT), out.stat().st_size // 1024))
    if not failed:
        print("確認したら --apply を付けて同じ指定で実行すると、サイトに反映されます。")
    return 1 if failed else 0


def set_front_matter(path, values):
    text = path.read_text(encoding="utf-8")
    end = text.find("\n---", 4)
    head, rest = text[:end], text[end:]
    for k, v in values.items():
        if re.search(r"(?m)^%s:" % k, head):
            head = re.sub(r"(?m)^%s:.*$" % k, "%s: %s" % (k, v), head)
        else:
            head += "\n%s: %s" % (k, v)
    path.write_text(head + rest, encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
