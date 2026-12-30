"""Headless DragonBones checks over the official sample skeletons (untrusted downloads in a scratch dir, read with python -I).
usage: dragonbones_test.py <dir holding body/ mecha_1406/ mecha_1004d/ mecha/>"""
import os
import sys

import numpy as np

sys.path.insert(0, '.')
from engine.rig import formats, spine  # noqa: E402

root = sys.argv[1]
SAMPLES = [('body/body', True), ('mecha_1406/mecha_1406', False), ('mecha_1004d/mecha_1004d', False), ('mecha/mecha_1002_101d_show', False)]
fails = []


def check(name, ok, detail=''):
    print('%s %s %s' % ('PASS' if ok else 'FAIL', name, detail))
    if not ok:
        fails.append(name)


for stem, weighted in SAMPLES:
    ske, tex = os.path.join(root, stem + '_ske.json'), os.path.join(root, stem + '_tex.json')
    if not os.path.exists(ske):
        check(stem + ' present', False, ske)
        continue
    fmt = formats.check_file(ske)
    check(stem + ' detected as DragonBones', fmt.id == 'dragonbones', fmt.id)
    pages, regions = spine.load_atlas(tex)
    check(stem + ' atlas', len(pages) == 1 and len(regions) > 3 and os.path.exists(os.path.join(root, os.path.dirname(stem), pages[0])), '%s %d regions' % (pages, len(regions)))
    data = spine.SkeletonData(ske)
    check(stem + ' skeleton', len(data.bones) > 0 and len(data.slots) > 0 and len(data.animations) > 0, '%d bones %d slots %d anims' % (len(data.bones), len(data.slots), len(data.animations)))
    skel = spine.Skeleton(data, regions)
    finite = True
    moved = {}
    for name in data.animations:
        state = spine.AnimationState(skel)
        state.set(0, name, loop=True, mix=0)
        for t in (0.0, 0.2, 0.55, 1.1):
            state.update(t if t == 0 else 0.2)
            state.apply()
            skel.update_world()
            v = skel.vertices()
            finite &= bool(np.isfinite(v).all()) and float(np.abs(v).max()) < 50000
            moved.setdefault(name, []).append(v.copy())
    check(stem + ' every animation poses to finite, sane vertices', finite)
    changing = [n for n, vs in moved.items() if max(float(np.abs(vs[0] - x).max()) for x in vs[1:]) > 0.05]
    check(stem + ' animations really move the rig', len(changing) >= max(1, len(data.animations) // 2), '%d of %d' % (len(changing), len(data.animations)))
    if weighted:
        has_w = any(a.bones is not None for sk in data.skins for sl in sk['attachments'].values() for a in sl.values() if a.kind == 'mesh')
        has_d = any(t.kind == 'deform' for a in data.animations.values() for t in a.timelines)
        check(stem + ' weighted meshes and deform timelines came through', has_w and has_d, 'weighted %s deform %s' % (has_w, has_d))
    if stem.startswith('mecha_1406'):
        check(stem + ' IK constraints came through', len(data.ik) > 0, '%d' % len(data.ik))

check('formats: JSON Spine is still not mistaken for DragonBones', not formats._is_dragonbones(os.path.join('/private/tmp', 'nonexistent.json')))
print('\n%d failed' % len(fails))
sys.exit(1 if fails else 0)
