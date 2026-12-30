"""DragonBones check: load a sample (skeleton + _tex.json + its texture page), pose each animation at a few times and rasterise it on the CPU
(textured triangles, painter's order) into one contact sheet.  usage: dragonbones_render.py <name_ske.json> <out.png> [animation ...]"""
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, '.')
from engine.rig import spine  # noqa: E402


def raster(img, skel, pages, view, size):
    """img: RGBA float canvas (h, w, 4); draws the skeleton's meshes in draw order."""
    verts = skel.vertices().astype(np.float64)
    h, w = img.shape[:2]
    x0, y0, scale = view
    for i in skel.draw_order:
        slot = skel.slots[i]
        att = slot.attachment
        if att is None or att.kind not in ('mesh', 'region') or att not in skel.ranges or slot.color[3] <= 0:
            continue
        first = skel.ranges[att][0]
        uv = skel.uvs
        pg = int(skel.pages[first])
        tex = pages[pg]
        th, tw = tex.shape[:2]
        tris = skel.triangles[att].reshape(-1, 3)
        sx = (verts[:, 0] - x0) * scale
        sy = h - (verts[:, 1] - y0) * scale
        for t in tris:
            px, py = sx[t], sy[t]
            minx, maxx = int(max(0, np.floor(px.min()))), int(min(w - 1, np.ceil(px.max())))
            miny, maxy = int(max(0, np.floor(py.min()))), int(min(h - 1, np.ceil(py.max())))
            if maxx < minx or maxy < miny:
                continue
            gx, gy = np.meshgrid(np.arange(minx, maxx + 1) + 0.5, np.arange(miny, maxy + 1) + 0.5)
            d = (py[1] - py[2]) * (px[0] - px[2]) + (px[2] - px[1]) * (py[0] - py[2])
            if abs(d) < 1e-9:
                continue
            l0 = ((py[1] - py[2]) * (gx - px[2]) + (px[2] - px[1]) * (gy - py[2])) / d
            l1 = ((py[2] - py[0]) * (gx - px[2]) + (px[0] - px[2]) * (gy - py[2])) / d
            l2 = 1 - l0 - l1
            m = (l0 >= -0.01) & (l1 >= -0.01) & (l2 >= -0.01)
            if not m.any():
                continue
            u = l0 * uv[t[0], 0] + l1 * uv[t[1], 0] + l2 * uv[t[2], 0]
            vv = l0 * uv[t[0], 1] + l1 * uv[t[1], 1] + l2 * uv[t[2], 1]
            tx = np.clip((u * tw).astype(int), 0, tw - 1)
            ty = np.clip((vv * th).astype(int), 0, th - 1)
            c = tex[ty, tx].astype(np.float32) / 255.0
            a = (c[..., 3] * slot.color[3] * att.color[3])[..., None]
            region = img[miny:maxy + 1, minx:maxx + 1]
            col = c[..., :3] * np.array(slot.color[:3]) * np.array(att.color[:3])
            out = np.concatenate([col * a + region[..., :3] * (1 - a), np.maximum(region[..., 3:], a)], axis=2)
            region[m] = out[m]


def main(ske, out, anims):
    tex_json = ske.replace('_ske.json', '_tex.json')
    pages, regions = spine.load_atlas(tex_json)
    data = spine.SkeletonData(ske)
    print('bones', len(data.bones), 'slots', len(data.slots), 'animations', list(data.animations))
    textures = [np.asarray(Image.open(os.path.join(os.path.dirname(tex_json), p)).convert('RGBA')) for p in pages]
    names = anims or list(data.animations)[:4]
    times = (0.0, 0.3, 0.6, 0.9)
    cell = 360
    sheet = Image.new('RGB', (cell * len(times), cell * len(names)), (40, 44, 52))
    for r, name in enumerate(names):
        for c, t in enumerate(times):
            skel = spine.Skeleton(data, regions)
            state = spine.AnimationState(skel)
            state.set(0, name, loop=True, mix=0)
            state.update(t)
            state.apply()
            skel.update_world()
            v = skel.vertices()
            lo, hi = v.min(0), v.max(0)
            scale = (cell - 20) / max(hi[0] - lo[0], hi[1] - lo[1], 1.0)
            img = np.zeros((cell, cell, 4), np.float32)
            img[..., :3] = (0.16, 0.17, 0.2)
            center = (lo + hi) / 2
            raster(img, skel, textures, (center[0] - cell / 2 / scale, center[1] - cell / 2 / scale, scale), cell)
            sheet.paste(Image.fromarray((np.clip(img[..., :3], 0, 1) * 255).astype(np.uint8)), (c * cell, r * cell))
            ImageDraw.Draw(sheet).text((c * cell + 6, r * cell + 4), '%s @ %.1fs' % (name, t), fill=(255, 255, 255))
    sheet.save(out)
    print('saved', out)


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2], sys.argv[3:])
