"""Runtime logo: the halo is stored as a shading map + an alpha map and coloured on demand.

    brand.logo_image('auto')            black on light UIs, white on dark UIs (by the UI surface colour)
    brand.logo_image('dark')            black ink          brand.logo_image('light')   white ink
    brand.logo_image('dark', tint=(73, 132, 232))          accent-tinted (live colour changes)

The result is a PIL RGBA image; `tools/make_logo.py` writes the maps and the static OS icons.
"""
import os
from functools import lru_cache

import numpy as np
from PIL import Image

BRAND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', 'assets', 'brand'))


@lru_cache(maxsize=1)
def _maps():
    shade = np.asarray(Image.open(os.path.join(BRAND_DIR, 'halo_shade.png')).convert('L'), np.float32) / 255
    alpha = np.asarray(Image.open(os.path.join(BRAND_DIR, 'halo_alpha.png')).convert('L'), np.float32) / 255
    return shade, alpha


INK = {'dark': (10, 10, 12), 'light': (250, 250, 252)}


def compose(shade, alpha, ink, tint=None):
    """RGBA silhouette: a flat colour through the halo's alpha map (no shading, no shadow).

    ink 'dark' = black for light UIs, 'light' = white for dark UIs; tint = any accent colour.
    `shade` is kept in the signature (the lighting map is still stored) but is not used.
    """
    rgb = np.array(tint if tint is not None else INK[ink], np.float32)
    out = np.empty(alpha.shape + (4,), np.uint8)
    out[..., :3] = np.clip(rgb, 0, 255).astype(np.uint8)
    out[..., 3] = np.clip(alpha * 255 + 0.5, 0, 255).astype(np.uint8)
    return Image.fromarray(out, 'RGBA')


def luminance(rgb):
    lin = [(c / 255 / 12.92 if c / 255 <= 0.04045 else ((c / 255 + 0.055) / 1.055) ** 2.4) for c in rgb[:3]]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def ink_for(surface_rgb):
    """'dark' ink on light surfaces, 'light' ink on dark ones."""
    return 'dark' if luminance(surface_rgb) > 0.18 else 'light'


def logo_image(ink='auto', tint=None, size=None, surface=(255, 255, 255)):
    if ink == 'auto':
        ink = ink_for(surface)
    img = compose(*_maps(), ink, tint)
    return img.resize((size, size), Image.LANCZOS) if size else img
