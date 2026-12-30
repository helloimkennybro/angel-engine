#!/usr/bin/env python3
"""Angel Engine logo: a 3D donut seen at a tilt, reading as an angel halo.

Ray-marches a torus once and keeps two single-channel maps (see engine/app/brand.py):

    assets/brand/halo_shade.png   L   lighting, 0 = shadow, 255 = highlight
    assets/brand/halo_alpha.png   L   silhouette coverage (anti-aliased)

Everything else (black on light, white on dark, any accent tint) is derived from those two
maps at runtime, so the logo can invert and recolour live. This script also writes the static
files the OS needs (window/dock icons) and a preview sheet in images/.

    taskpolicy -b nice -n 20 python3 tools/make_logo.py
"""
from pathlib import Path

import sys

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from engine.app.brand import compose   # one source of truth for the colouring
BRAND = ROOT / "assets" / "brand"
IMAGES = ROOT / "images"

MAJOR, MINOR = 1.0, 0.19            # ring radius, tube radius (thin enough to read as a halo)
TILT, ROLL = np.deg2rad(40), np.deg2rad(-8)
FRAME = 1.34                        # half-width of the square view
SS = 3                              # supersampling
HOLE_UP = 0.07                      # how far the hole sits toward the far side (thin top, thick bottom)
SIZES = (16, 24, 32, 48, 64, 128, 256, 512)


def _ellipse_cov(x, y, a, b, scale):
    """Anti-aliased coverage of an axis-aligned ellipse, from a first-order signed distance (1 inside)."""
    e = np.sqrt((x / a) ** 2 + (y / b) ** 2) + 1e-9
    gx, gy = x / (a * a * e), y / (b * b * e)
    d = (e - 1.0) / np.maximum(np.hypot(gx, gy), 1e-9)          # distance in view units, negative inside
    return np.clip(0.5 - d * scale, 0.0, 1.0)


def render_maps(size=1024):
    """Return (shade, alpha) float arrays in [0, 1]. The halo is a pure silhouette of a tilted donut: an outer
    ellipse minus an inner one shifted away from the viewer, so the near side is thick and the far side thin
    (that asymmetry alone is what makes a flat shape read as a 3D ring). `shade` is unused, kept for the API."""
    n = size * SS
    lin = (np.arange(n, dtype=np.float32) + 0.5) / n * 2.0 - 1.0
    x, y = np.meshgrid(lin * FRAME, -lin * FRAME)
    c, s_ = np.cos(ROLL), np.sin(ROLL)
    xr, yr = x * c + y * s_, -x * s_ + y * c                      # the whole ring rolls a little
    scale = n / (2.0 * FRAME)
    outer = _ellipse_cov(xr, yr, 1.0, 0.64, scale)
    hole = _ellipse_cov(xr, yr - HOLE_UP, 0.83, 0.50, scale)
    cov = outer * (1.0 - hole)
    alpha = cov.reshape(size, SS, size, SS).mean((1, 3)).astype(np.float32)
    return alpha.copy(), alpha


def _to_png(arr):
    return Image.fromarray((np.clip(arr, 0, 1) * 255 + 0.5).astype(np.uint8), "L")


def icon_tile(mark, size, dark=False):
    """macOS-style rounded tile with the mark centred (OS icons need an opaque-ish tile)."""
    scale = 4
    big = size * scale
    tile = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    m = int(big * 0.055)
    ImageDraw.Draw(tile).rounded_rectangle((m, m, big - m, big - m), radius=int(big * 0.225),
                                           fill=(22, 23, 27, 255) if dark else (250, 250, 252, 255))
    inner = int(big * 0.76)
    glyph = mark.resize((inner, inner), Image.LANCZOS)
    tile.alpha_composite(glyph, ((big - inner) // 2, (big - inner) // 2))
    return tile.resize((size, size), Image.LANCZOS)


def main():
    BRAND.mkdir(parents=True, exist_ok=True)
    IMAGES.mkdir(exist_ok=True)
    shade, alpha = render_maps(1024)
    _to_png(shade).save(BRAND / "halo_shade.png")
    _to_png(alpha).save(BRAND / "halo_alpha.png")
    dark_ink = compose(shade, alpha, "dark")
    light_ink = compose(shade, alpha, "light")
    dark_ink.save(BRAND / "logo.png")
    dark_ink.save(BRAND / "logo_mono.png")
    dark_ink.save(BRAND / "logo_mono_dark.png")
    light_ink.save(BRAND / "logo_mono_light.png")
    for size in SIZES:
        icon_tile(dark_ink, size).save(BRAND / f"icon_{size}.png")
    # preview sheet: light UI, dark UI, tinted
    sheet = Image.new("RGB", (1500, 560), (255, 255, 255))
    d = ImageDraw.Draw(sheet)
    d.rectangle((500, 0, 1000, 560), fill=(18, 19, 23))
    tints = [(73, 132, 232), (211, 111, 145), (87, 151, 119)]
    big = 360
    sheet.paste(dark_ink.resize((big, big), Image.LANCZOS), (70, 40), dark_ink.resize((big, big), Image.LANCZOS))
    sheet.paste(light_ink.resize((big, big), Image.LANCZOS), (570, 40), light_ink.resize((big, big), Image.LANCZOS))
    t0 = compose(shade, alpha, "dark", tints[0]).resize((big, big), Image.LANCZOS)
    sheet.paste(t0, (1070, 40), t0)
    x = 70
    for size in (128, 64, 48, 32, 16):
        ic = icon_tile(dark_ink, size); sheet.paste(ic, (x, 430), ic); x += size + 24
    x = 570
    for size in (128, 64, 48, 32, 16):
        ic = icon_tile(light_ink, size, dark=True); sheet.paste(ic, (x, 430), ic); x += size + 24
    sheet.save(IMAGES / "50a_logo.png")
    print("ok")


if __name__ == "__main__":
    main()
