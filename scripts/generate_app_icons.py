#!/usr/bin/env python3
"""Regenerate ZenInvest / ZENOUZ.ai home-screen and PWA icons.

Writes PNGs into dashboard/frontend/public/ from the Graph Theory Z mark.
Requires Pillow: poetry run pip install pillow
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

OUT = Path(__file__).resolve().parents[1] / "dashboard" / "frontend" / "public"

NODES = [
    (16, 18, 3.3),
    (27, 18, 2.4),
    (38, 18, 2.4),
    (49, 18, 3.3),
    (42, 27, 2.6),
    (32, 36, 3.2),
    (22, 46, 2.6),
    (16, 52, 3.3),
    (27, 52, 2.4),
    (38, 52, 2.4),
    (49, 52, 3.3),
]
EDGES = [
    (16, 18, 27, 18),
    (27, 18, 38, 18),
    (38, 18, 49, 18),
    (49, 18, 42, 27),
    (42, 27, 32, 36),
    (32, 36, 22, 46),
    (22, 46, 16, 52),
    (16, 52, 27, 52),
    (27, 52, 38, 52),
    (38, 52, 49, 52),
]
CROSS = [
    (27, 18, 42, 27),
    (38, 18, 32, 36),
    (22, 46, 27, 52),
    (32, 36, 38, 52),
]

CYAN = (0, 212, 255)
EMERALD = (0, 255, 163)
BG0 = (6, 6, 10)
BG1 = (10, 14, 28)
VIOLET = (99, 50, 255)


def lerp(c0: tuple[int, int, int], c1: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return tuple(int(a + (b - a) * t) for a, b in zip(c0, c1))


def brand_color(x: float, y: float, size: int) -> tuple[int, int, int]:
    t = (x + y) / (2 * size)
    return lerp(CYAN, EMERALD, max(0.0, min(1.0, t)))


def render(size: int, *, maskable_pad: bool = False) -> Image.Image:
    img = Image.new("RGB", (size, size), BG0)
    px = img.load()
    for y in range(size):
        for x in range(size):
            t = (x * 0.55 + y * 0.45) / size
            base = lerp(BG0, BG1, t)
            d1 = ((x / size) ** 2 + (y / size) ** 2) ** 0.5
            d2 = (((size - x) / size) ** 2 + ((size - y) / size) ** 2) ** 0.5
            v = max(0.0, 1.0 - d1 * 1.35) * 0.22
            e = max(0.0, 1.0 - d2 * 1.45) * 0.16
            c = lerp(base, VIOLET, v)
            c = lerp(c, EMERALD, e * 0.35)
            c = lerp(c, CYAN, e * 0.25)
            px[x, y] = c

    margin = size * (0.18 if maskable_pad else 0.13)

    def map_pt(x: float, y: float) -> tuple[float, float]:
        sx = (x - 12) / 40
        sy = (y - 12) / 40
        return margin + sx * (size - 2 * margin), margin + sy * (size - 2 * margin)

    glow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow)
    for x1, y1, x2, y2 in EDGES:
        p1 = map_pt(x1, y1)
        p2 = map_pt(x2, y2)
        mid = ((p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2)
        c = brand_color(mid[0], mid[1], size) + (90,)
        gdraw.line([p1, p2], fill=c, width=max(4, int(size * 0.05)))
    for x, y, r in NODES:
        px_, py_ = map_pt(x, y)
        radius = max(3, (r / 3.3) * size * 0.07)
        c = brand_color(px_, py_, size) + (110,)
        gdraw.ellipse([px_ - radius, py_ - radius, px_ + radius, py_ + radius], fill=c)
    glow = glow.filter(ImageFilter.GaussianBlur(radius=max(1, size // 48)))
    img = Image.alpha_composite(img.convert("RGBA"), glow).convert("RGB")
    draw = ImageDraw.Draw(img)

    for x1, y1, x2, y2 in CROSS:
        p1 = map_pt(x1, y1)
        p2 = map_pt(x2, y2)
        mid = ((p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2)
        c = lerp(BG0, brand_color(mid[0], mid[1], size), 0.28)
        draw.line([p1, p2], fill=c, width=max(1, int(size * 0.008)))

    for x1, y1, x2, y2 in EDGES:
        p1 = map_pt(x1, y1)
        p2 = map_pt(x2, y2)
        mid = ((p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2)
        c = brand_color(mid[0], mid[1], size)
        draw.line([p1, p2], fill=c, width=max(2, int(size * 0.03)))

    for x, y, r in NODES:
        px_, py_ = map_pt(x, y)
        radius = max(2, (r / 3.3) * size * 0.048)
        c = brand_color(px_, py_, size)
        halo = lerp(BG0, c, 0.4)
        draw.ellipse(
            [px_ - radius * 1.6, py_ - radius * 1.6, px_ + radius * 1.6, py_ + radius * 1.6],
            fill=halo,
        )
        draw.ellipse([px_ - radius, py_ - radius, px_ + radius, py_ + radius], fill=c)

    return img


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    render(180).save(OUT / "apple-touch-icon.png", optimize=True)
    render(180).save(OUT / "apple-touch-icon-180.png", optimize=True)
    render(192).save(OUT / "icon-192.png", optimize=True)
    render(512).save(OUT / "icon-512.png", optimize=True)
    render(512, maskable_pad=True).save(OUT / "icon-512-maskable.png", optimize=True)
    render(32).save(OUT / "favicon-32.png", optimize=True)
    print(f"Wrote app icons to {OUT}")


if __name__ == "__main__":
    main()
