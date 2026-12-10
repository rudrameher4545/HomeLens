#!/usr/bin/env python3
"""Generate a demo/benchmark library from public-domain sample images (scikit-image) plus synthetic
photos with EXIF dates. Usage: make_demo_library.py DEST [--synthetic N]"""

import argparse
import random
import sys
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dest", type=Path)
    ap.add_argument("--synthetic", type=int, default=300)
    a = ap.parse_args()
    backend = Path(__file__).resolve().parents[1] / "backend"
    sys.path[:0] = [str(backend), str(backend / "tests")]
    from conftest import build_library

    if not (a.dest / "people").exists():
        build_library(a.dest)
    rnd = random.Random(42)
    out = a.dest / "synthetic"
    out.mkdir(exist_ok=True)
    base = datetime(2024, 1, 1)
    for i in range(a.synthetic):
        p = (
            out
            / f"{(base + timedelta(days=i // 6)).strftime('%Y-%m')}"
            / f"IMG_{i:05d}.jpg"
        )
        if p.exists():
            continue
        p.parent.mkdir(exist_ok=True)
        w, h = rnd.choice(
            [
                (4032, 3024),
                (3024, 4032),
                (1920, 1080),
                (1080, 1920),
                (2048, 2048),
                (3000, 2000),
            ]
        )
        sw, sh = w // 8, h // 8
        c1 = np.array([rnd.randint(0, 255) for _ in range(3)], np.float32)
        c2 = np.array([rnd.randint(0, 255) for _ in range(3)], np.float32)
        t = np.linspace(0, 1, sh)[:, None, None]
        arr = (c1 * (1 - t) + c2 * t).repeat(sw, axis=1).astype(np.uint8)
        im = Image.fromarray(arr)
        d = ImageDraw.Draw(im)
        for _ in range(6):
            x, y, r = rnd.randint(0, sw), rnd.randint(0, sh), rnd.randint(10, sw // 3)
            d.ellipse(
                [x - r, y - r, x + r, y + r],
                fill=tuple(rnd.randint(0, 255) for _ in range(3)),
            )
        im = im.filter(ImageFilter.GaussianBlur(3)).resize(
            (w, h), Image.Resampling.BILINEAR
        )
        exif = Image.Exif()
        sub = exif.get_ifd(0x8769)
        dt = base + timedelta(
            days=i // 6, hours=rnd.randint(8, 20), minutes=rnd.randint(0, 59)
        )
        exif[0x010F] = "DemoCam"
        exif[0x0110] = "Synthetic 1"
        sub[0x9003] = dt.strftime("%Y:%m:%d %H:%M:%S")
        im.save(p, quality=88, exif=exif)
    print("demo library at", a.dest)


if __name__ == "__main__":
    main()
