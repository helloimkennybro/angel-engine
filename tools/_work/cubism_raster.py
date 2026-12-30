"""CPU reference rasterizer for a Cubism model: draws the evaluated meshes in draw order (no masks) to a PNG.
   python3 tools/_work/cubism_raster.py <model3.json> <out.png> [ParamId=value ...] [--crop x0,y0,x1,y1] [--w 700]
A slow but dependency-free way to check the geometry (and a regression test for the evaluator)."""
import os, sys
import numpy as np
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME)
from PIL import Image
from engine.rig.cubism import CubismModel

def render(model, W=700, crop=None, tex_scale=2):
    c = model
    texs = []
    for p in c.texture_paths:
        im = Image.open(p).convert('RGBA'); im = im.resize((im.width // tex_scale, im.height // tex_scale), Image.LANCZOS)
        a = np.asarray(im, np.float32) / 255.0; a[..., :3] *= a[..., 3:4]; texs.append(a)       # premultiplied
    cw, ch = c.canvas['size']; ppu = c.canvas['ppu']
    x0, y0, x1, y1 = crop or (-cw / ppu / 2, -ch / ppu / 2, cw / ppu / 2, ch / ppu / 2)       # canvas units, y up
    H = int(round(W * (y1 - y0) / (x1 - x0)))
    img = np.zeros((H, W, 4), np.float32); img[..., :3] = 0.93; img[..., 3] = 1
    sx, sy = W / (x1 - x0), H / (y1 - y0)
    D = c.moc.deformers
    def chain(i):
        d = int(c.moc.meshes.parent[i]); out = []
        while d >= 0:
            out.append(d); d = int(D.parent[d])
        return out
    sel = os.environ.get('CHAIN')                      # 'warps' | 'rot' | 'has:11' | 'not:11'
    def chain_ok(i):
        if not sel: return True
        ch = chain(i); rots = [d for d in ch if D.type[d] == 1]
        if sel == 'warps': return not rots
        if sel == 'rot': return bool(rots)
        k, v = sel.split(':'); return (int(v) in ch) == (k == 'has')
    only = os.environ.get('ONLY_PART'); keep = None if not only else {c.part_ids.index(x) for x in only.split(',')}
    def tris(i):
        """Yield (xa, xb, ya, yb, inside-mask, u, v) for every triangle of mesh i, in pixel space."""
        P = np.empty((c.mesh_vc[i], 2), np.float32); P[:, 0] = (c.pos[i][:, 0] - x0) * sx; P[:, 1] = (y1 - c.pos[i][:, 1]) * sy
        UV = c.uv[i]
        for t in c.index[i].reshape(-1, 3):
            a, b, d = P[t[0]], P[t[1]], P[t[2]]
            xa, xb = max(int(min(a[0], b[0], d[0])), 0), min(int(max(a[0], b[0], d[0])) + 1, W)
            ya, yb = max(int(min(a[1], b[1], d[1])), 0), min(int(max(a[1], b[1], d[1])) + 1, H)
            if xa >= xb or ya >= yb: continue
            den = (b[1] - d[1]) * (a[0] - d[0]) + (d[0] - b[0]) * (a[1] - d[1])
            if abs(den) < 1e-9: continue
            gx, gy = np.meshgrid(np.arange(xa, xb) + 0.5, np.arange(ya, yb) + 0.5)
            l1 = ((b[1] - d[1]) * (gx - d[0]) + (d[0] - b[0]) * (gy - d[1])) / den
            l2 = ((d[1] - a[1]) * (gx - d[0]) + (a[0] - d[0]) * (gy - d[1])) / den
            l3 = 1 - l1 - l2
            m = (l1 >= -1e-4) & (l2 >= -1e-4) & (l3 >= -1e-4)
            if not m.any(): continue
            u = l1 * UV[t[0], 0] + l2 * UV[t[1], 0] + l3 * UV[t[2], 0]; v = l1 * UV[t[0], 1] + l2 * UV[t[1], 1] + l3 * UV[t[2], 1]
            yield xa, xb, ya, yb, m, u, v
    mask_cache = {}
    def mask_of(i):
        """Union (alpha-over) of the texture alpha of the meshes that clip mesh i, over the whole picture."""
        key = tuple(c.masks[i])
        if key not in mask_cache:
            acc = np.zeros((H, W), np.float32)
            for j in key:
                if not c.mesh_vc[j]: continue
                tex = texs[c.texture_no[j]]; th, tw = tex.shape[:2]
                for xa, xb, ya, yb, m, u, v in tris(j):
                    al = tex[np.clip((v * th).astype(int), 0, th - 1), np.clip((u * tw).astype(int), 0, tw - 1), 3]
                    r = acc[ya:yb, xa:xb]; r[m] = al[m] + r[m] * (1 - al[m])
            mask_cache[key] = acc
        return mask_cache[key]
    use_masks = not os.environ.get('NO_MASKS')
    for i in c.order:
        if keep is not None and c.mesh_visible_part[i] not in keep: continue
        if not chain_ok(i): continue
        if not c.mesh_vc[i] or c.opacity[i] <= 0.001 or c.mesh_user_opacity[i] <= 0: continue
        tex = texs[c.texture_no[i]]; th, tw = tex.shape[:2]
        op = float(c.opacity[i]) * float(c.mesh_user_opacity[i]); mode = c.blend_mode[i]
        mk = mask_of(i) if (use_masks and c.masks[i]) else None
        for xa, xb, ya, yb, m, u, v in tris(i):
            s = tex[np.clip((v * th).astype(int), 0, th - 1), np.clip((u * tw).astype(int), 0, tw - 1)] * op
            if mk is not None:
                k = mk[ya:yb, xa:xb]; s = s * ((1 - k) if c.inverted[i] else k)[..., None]
            reg = img[ya:yb, xa:xb]
            if mode == 1: reg[m, :3] += s[m, :3]
            elif mode == 2: reg[m, :3] *= (s[m, :3] + (1 - s[m, 3:4]))
            else: reg[m] = s[m] + reg[m] * (1 - s[m, 3:4])
    return Image.fromarray((np.clip(img[..., :3], 0, 1) * 255).astype(np.uint8))

if __name__ == '__main__':
    path, out = sys.argv[1], sys.argv[2]
    crop = None; W = 700; sets = []
    args = sys.argv[3:]
    i = 0
    while i < len(args):
        if args[i] == '--crop': crop = tuple(float(v) for v in args[i + 1].split(',')); i += 2
        elif args[i] == '--w': W = int(args[i + 1]); i += 2
        else: k, v = args[i].split('='); sets.append((k, float(v))); i += 1
    if os.environ.get("LAST_FAST"): CubismModel.LAST_AXIS_FASTEST = True
    m = CubismModel(path)
    for k, v in sets: m.set(k, v)
    m.update(); render(m, W, crop).save(out); print('saved', out)
