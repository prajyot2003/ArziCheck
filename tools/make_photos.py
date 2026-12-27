"""Turns a text bundle into pictures that look like phone photos of printed pages: tilted, unevenly lit and a little soft.

    python -m tools.make_photos data/bundles/b001 data/photos/b001 --font /path/to/a-Devanagari-font.ttf
    python -m tools.make_photos data/bundles/b001 /tmp/blurred --font ... --blur 5

These are practice pictures. They don't replace photos of real printed specimens, which have folds, glare and shadows.
"""
import argparse
import random
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

TABLE = (112, 96, 82)
LINE = 46


def photo(text, font, seed, blur):
    rnd = random.Random(seed)
    lines = [part for line in text.splitlines() for part in (textwrap.wrap(line, 85, replace_whitespace=False, drop_whitespace=False) or [""])]
    page = Image.new("RGB", (1240, 110 + LINE * len(lines)), (250, 249, 244))
    draw = ImageDraw.Draw(page)
    for n, line in enumerate(lines):
        draw.text((60, 50 + n * LINE), line, font=font, fill=(35, 35, 45))

    w, h = page.width + 200, page.height + 200
    scene = Image.new("RGB", (w, h), TABLE)
    scene.paste(page, (100, 100))
    corners = [(0, 0), (0, h), (w, h), (w, 0)]
    moved = [c + rnd.uniform(-30, 30) for corner in corners for c in corner]
    scene = scene.transform((w, h), Image.Transform.QUAD, moved, Image.Resampling.BICUBIC, fillcolor=TABLE)
    scene = scene.rotate(rnd.uniform(-2, 2), Image.Resampling.BICUBIC, fillcolor=TABLE)
    shade = Image.linear_gradient("L").rotate(90).resize((w, h)).point(lambda v: v * 0.4)  # darker towards one side
    scene.paste((30, 25, 20), (0, 0), shade)
    return scene.filter(ImageFilter.GaussianBlur(blur))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("bundle", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--font", required=True)
    p.add_argument("--blur", type=float, default=0.8)
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    font = ImageFont.truetype(a.font, 25)
    for seed, f in enumerate(sorted(a.bundle.glob("*.txt"))):
        photo(f.read_text(encoding="utf-8"), font, seed, a.blur).save(a.out / f"{f.stem}.jpg", quality=75)
