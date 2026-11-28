#!/usr/bin/env python3
"""サイトのキービジュアルと記事カバーの背景画像を生成する（Pillow が必要。サイトのビルドには不要）。

  python3 scripts/make_visuals.py         # static/img/ に書き出す

実在の選手・チーム・会場は描かない（抽象的なスティックとボール、フィールドのみ）。
画像生成AIで作った写真に差し替える場合は docs/image-prompts.md を参照し、同じファイル名で static/img/ に置く。
"""
import math
import random
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

OUT = Path(__file__).resolve().parent.parent / "static" / "img"
TEAL_D, TEAL, TEAL_L = (6, 32, 27), (14, 79, 67), (35, 128, 106)
INK = (12, 15, 14)
LIME = (212, 255, 63)
PAPER = (236, 237, 231)
random.seed(7)


def gradient(w, h, stops, center=(0.75, 0.25), radius=1.1):
    """放射グラデーション。stops = [(位置0-1, (r,g,b)), ...]"""
    small = Image.new("RGB", (w // 8, h // 8))
    px = small.load()
    sw, sh = small.size
    for y in range(sh):
        for x in range(sw):
            d = math.hypot(x / sw - center[0], (y / sh - center[1]) * sh / sw) / radius
            d = min(d, 1)
            for (p0, c0), (p1, c1) in zip(stops, stops[1:]):
                if p0 <= d <= p1:
                    t = (d - p0) / (p1 - p0 or 1)
                    px[x, y] = tuple(int(a + (b - a) * t) for a, b in zip(c0, c1))
                    break
    return small.resize((w, h), Image.BICUBIC)


def grain(img, amount=18):
    noise = Image.effect_noise(img.size, 64).convert("RGB")
    noise = noise.point(lambda v: 128 + (v - 128) * amount // 64)
    return ImageChops.overlay(img, noise)


def vignette(img, strength=0.55):
    w, h = img.size
    mask = gradient(w, h, [(0, (255, 255, 255)), (0.55, (255, 255, 255)), (1, (0, 0, 0))], center=(0.5, 0.5), radius=0.95)
    dark = Image.new("RGB", img.size, (0, 0, 0))
    return Image.composite(img, Image.blend(img, dark, strength), mask.convert("L"))


def catmull(points, n=8):
    """制御点をなめらかにつなぐ（閉じた曲線）。"""
    out = []
    m = len(points)
    for i in range(m):
        p0, p1, p2, p3 = points[i - 1], points[i], points[(i + 1) % m], points[(i + 2) % m]
        for k in range(n):
            t = k / n
            out.append(tuple(0.5 * ((2 * b) + (-a + c) * t + (2 * a - 5 * b + 4 * c - d) * t * t + (-a + 3 * b - 3 * c + d) * t ** 3)
                             for a, b, c, d in zip(p0, p1, p2, p3)))
    return out


def transform(pts, scale, cx, cy, angle):
    a = math.radians(angle)
    out = []
    for x, y in pts:
        x, y = x * scale, (y - 0.5) * scale * 1.15
        out.append((cx + x * math.cos(a) - y * math.sin(a), cy + x * math.sin(a) + y * math.cos(a)))
    return out


def head_points(scale, cx, cy, angle):
    """スティックのヘッド（上が広く、のどが細い形）の外形。"""
    side = [(0.50, 0.04), (0.55, 0.20), (0.48, 0.42), (0.33, 0.66), (0.17, 0.88), (0.08, 1.06)]
    ctrl = [(0.0, -0.03)] + side + [(0.0, 1.12)] + [(-x, y) for x, y in reversed(side)]
    return transform(catmull(ctrl), scale, cx, cy, angle)


def draw_stick(size, cx, cy, scale, angle, mesh_color=(230, 238, 228), frame=(244, 246, 240), shaft=True):
    """スティックのヘッドとネットを透過レイヤーに描く（2倍で描いて縮小）。"""
    S = 2
    W, H = size[0] * S, size[1] * S
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    pts = head_points(scale * S, cx * S, cy * S, angle)
    # ネット（ひし形の網目）をヘッドの形で切り抜く
    mesh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    md = ImageDraw.Draw(mesh)
    step = int(scale * S * 0.075)
    for k in range(-W, W * 2, step):
        md.line([(k, 0), (k + H, H)], fill=mesh_color + (150,), width=max(2, S * 2))
        md.line([(k, 0), (k - H, H)], fill=mesh_color + (150,), width=max(2, S * 2))
    clip = Image.new("L", (W, H), 0)
    ImageDraw.Draw(clip).polygon(pts, fill=255)
    layer.paste(mesh, (0, 0), ImageChops.multiply(clip, mesh.split()[3]))
    d.line(pts + [pts[0]], fill=frame + (255,), width=int(scale * S * 0.045), joint="curve")
    if shaft:
        (bx, by), (ex, ey) = transform([(0, 1.08), (0, 4.0)], scale * S, cx * S, cy * S, angle)
        d.line([(bx, by), (ex, ey)], fill=(30, 36, 34, 255), width=int(scale * S * 0.06))
    return layer.resize(size, Image.LANCZOS)


def ball(size, x, y, r, streak=(0, 0), color=LIME):
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    sx, sy = streak
    n = 14
    for i in range(n, 0, -1):
        t = i / n
        d.ellipse([x + sx * t - r * (1 - .4 * t), y + sy * t - r * (1 - .4 * t), x + sx * t + r * (1 - .4 * t), y + sy * t + r * (1 - .4 * t)],
                  fill=color + (int(70 * (1 - t)),))
    layer = layer.filter(ImageFilter.GaussianBlur(r * 0.25))
    core = Image.new("RGBA", size, (0, 0, 0, 0))
    cd = ImageDraw.Draw(core)
    cd.ellipse([x - r, y - r, x + r, y + r], fill=color + (255,))
    shade = tuple(int(c * 0.78) for c in color)
    cd.chord([x - r, y - r, x + r, y + r], 20, 160, fill=shade + (255,))
    layer.alpha_composite(core)
    return layer


def hero():
    w, h = 1800, 1100
    img = gradient(w, h, [(0, TEAL_L), (0.45, TEAL), (1, TEAL_D)], center=(0.72, 0.35))
    # 奥のぼけたスティック
    far = draw_stick((w, h), 380, 820, 520, -28, mesh_color=(120, 180, 160), frame=(150, 200, 185), shaft=False)
    far = far.filter(ImageFilter.GaussianBlur(18))
    img.paste(far, (0, 0), far)
    near = draw_stick((w, h), 1240, 520, 760, 24)
    shadow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    shadow.paste((0, 0, 0, 120), (30, 40), near.split()[3])
    shadow = shadow.filter(ImageFilter.GaussianBlur(24))
    img.paste(shadow, (0, 0), shadow)
    img.paste(near, (0, 0), near)
    b = ball((w, h), 1110, 430, 58, streak=(-520, 260))
    img.paste(b, (0, 0), b)
    img = vignette(grain(img, 22), 0.5)
    img.save(OUT / "hero.jpg", quality=82, optimize=True, progressive=True)


def field(name, base, line, w=1600, h=1000, dark=True):
    img = gradient(w, h, [(0, tuple(min(255, c + 22) for c in base)), (1, base)], center=(0.3, 0.2), radius=1.3)
    d = ImageDraw.Draw(img, "RGBA")
    # 芝の帯
    for i in range(0, w, 160):
        d.rectangle([i, 0, i + 80, h], fill=(255, 255, 255, 6 if dark else 10))
    d.line([(w * 0.62, 0), (w * 0.62, h)], fill=line + (110,), width=6)
    d.ellipse([w * 0.62 - 230, h * 0.5 - 230, w * 0.62 + 230, h * 0.5 + 230], outline=line + (90,), width=5)
    d.arc([w * 0.05, h * 0.15, w * 0.35, h * 0.85], 270, 90, fill=line + (70,), width=5)
    img = grain(img, 26)
    img = vignette(img, 0.35)
    img.save(OUT / name, quality=80, optimize=True, progressive=True)


def cover(name, base, accent, stick_color, angle, ball_pos, w=1200, h=750):
    img = gradient(w, h, [(0, tuple(min(255, c + 30) for c in base)), (0.6, base), (1, tuple(max(0, c - 18) for c in base))], center=(0.8, 0.2))
    st = draw_stick((w, h), int(w * 0.78), int(h * 0.45), int(h * 0.62), angle, mesh_color=stick_color, frame=stick_color, shaft=True)
    st = st.filter(ImageFilter.GaussianBlur(1.2))
    img.paste(st, (0, 0), st)
    b = ball((w, h), int(w * ball_pos[0]), int(h * ball_pos[1]), 30, streak=(-260, 90), color=accent)
    img.paste(b, (0, 0), b)
    img = vignette(grain(img, 20), 0.4)
    img.save(OUT / name, quality=80, optimize=True, progressive=True)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    hero()
    field("field-dark.jpg", (13, 22, 19), (220, 235, 225))
    field("field-teal.jpg", TEAL, (210, 240, 228))
    cover("cover-recap.jpg", INK, LIME, (200, 210, 205), 30, (0.62, 0.30))
    cover("cover-preview.jpg", TEAL, (255, 255, 255), (190, 230, 215), -22, (0.58, 0.62))
    cover("cover-standings.jpg", (40, 46, 44), LIME, (170, 180, 176), 12, (0.60, 0.25))
    cover("cover-memo.jpg", (17, 96, 80), LIME, (205, 240, 226), -34, (0.64, 0.35))
    cover("cover-feature.jpg", (24, 28, 27), (255, 138, 61), (215, 220, 216), 40, (0.60, 0.40))
    for p in sorted(OUT.glob("*.jpg")):
        print("%s %d KB" % (p.relative_to(OUT.parent.parent), p.stat().st_size // 1024))


if __name__ == "__main__":
    main()
