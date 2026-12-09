#!/usr/bin/env python3
"""Draws the app icon (same mark as web/icon.svg) and writes macos/AppIcon.icns. Needs Pillow."""
import subprocess, tempfile
from pathlib import Path
from PIL import Image, ImageDraw

S = 1024
LIME, INK, FG = (198, 243, 107, 255), (21, 23, 28, 255), (242, 243, 245)


def draw(size=S):
    k = 4  # supersample
    n = size * k
    img = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pad = n * 100 // 1024  # macOS icon grid: 824px body inside 1024
    body = n - 2 * pad
    u = body / 64  # svg units
    def P(x, y): return (pad + x * u, pad + y * u)
    d.rounded_rectangle([P(0, 0), P(64, 64)], radius=15 * u, fill=INK)
    d.rounded_rectangle([P(1, 1), P(63, 63)], radius=14 * u, outline=(42, 46, 55, 255), width=max(1, int(2 * u)))
    d.line([P(14, 22), P(23, 30), P(14, 38)], fill=LIME, width=int(5 * u), joint="curve")
    for cx, cy in (P(14, 22), P(14, 38)):
        r = 2.5 * u; d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=LIME)
    for x, y, w, col in ((29, 19, 22, LIME), (29, 28, 15, FG + (217,)), (29, 37, 19, FG + (115,)), (14, 46, 37, FG + (51,))):
        d.rounded_rectangle([P(x, y), P(x + w, y + 5)], radius=2.5 * u, fill=col)
    return img.resize((size, size), Image.LANCZOS)


here = Path(__file__).resolve().parent
with tempfile.TemporaryDirectory() as t:
    iconset = Path(t) / "AppIcon.iconset"
    iconset.mkdir()
    big = draw()
    for s in (16, 32, 128, 256, 512):
        big.resize((s, s), Image.LANCZOS).save(iconset / f"icon_{s}x{s}.png")
        big.resize((s * 2, s * 2), Image.LANCZOS).save(iconset / f"icon_{s}x{s}@2x.png")
    subprocess.check_call(["iconutil", "-c", "icns", str(iconset), "-o", str(here / "AppIcon.icns")])
    big.save(here / "AppIcon.png")
print("wrote", here / "AppIcon.icns")
