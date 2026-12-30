"""Shipped animations -> documents: does the imported document move every bone exactly like the shipped animation, and
do the non-bone parts (face, slots) stay shipped? No window, reads only, writes nothing. Run via run1.sh.
    ship_import_check.py [character id]"""
import os
import sys

GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME)
os.chdir(GAME)
from engine import pack
from engine.rig import custom_anim as CA, spine

cid = sys.argv[1] if len(sys.argv) > 1 else 'yuuka'
pack.switch(cid)
rig = pack.current().get('rig')
pages, regions = spine.load_atlas(pack.current().path(rig['atlas']))
data = spine.SkeletonData(pack.current().path(rig['skeleton']))
skel = spine.Skeleton(data, regions)
res = []


def ok(name, cond, extra=''):
    res.append(bool(cond))
    print(('PASS ' if cond else 'FAIL ') + name + ((' ' + str(extra)) if extra != '' else ''))


def snapshot(anim, t):
    CA.pose(skel, anim, t)
    return [(b.x, b.y, b.rotation, b.scale_x, b.scale_y, b.shear_x, b.shear_y) for b in skel.bones]


names = sorted(n for n, a in data.animations.items() if not getattr(a, 'custom', False))
print(len(names), 'shipped animations on', cid)
worst_all, total_bake, bad = 0.0, 0, []
for n in names:
    base = data.animations[n]
    doc, notes = CA.import_shipped(data, n)
    mine = CA.build(data, doc)
    worst, where = 0.0, None
    steps = max(int(base.duration * 60), 2)
    key_times = sorted({x for tl in base.timelines if tl.kind in CA.KINDS for x in tl.times})
    for k in range(steps + 1):
        t = min(k / 60.0, base.duration)
        if any(abs(t - kt) < 0.002 for kt in key_times):      # (exactly on a key the two round to either side)
            continue
        a, b = snapshot(base, t), snapshot(mine, t)
        for bi, (ra, rb) in enumerate(zip(a, b)):
            for ci, (x, y) in enumerate(zip(ra, rb)):
                e = abs(x - y) * (50.0 if ci in (3, 4) else 1.0)   # (scales are ratios: 0.02 off counts like 1 px)
                if e > worst:
                    worst, where = e, (skel.bones[bi].data.name, ('x', 'y', 'rot', 'sx', 'sy', 'shx', 'shy')[ci], round(t, 2))
    worst_all = max(worst_all, worst)
    nb = sum(1 for x in notes if 'in-between' in x)
    if worst > 1.0:                                         # (units are pixels and degrees; a bezier refit is off by < 1)
        bad.append((n, round(worst, 4), where))
    # the non-bone timelines are the shipped ones
    other_a = [id(tl) for tl in base.timelines if tl.kind not in CA.KINDS]
    other_b = [id(tl) for tl in mine.timelines if tl.kind not in CA.KINDS]
    if other_a != other_b:
        bad.append((n, 'non-bone timelines differ'))
    if notes:
        print('  note', n, '|', '; '.join(notes)[:150])
ok('every imported document moves the bones like the shipped animation (worst %.4f)' % worst_all, not bad, bad[:6])

# in-place replace + restore
n = names[0]
doc, _ = CA.import_shipped(data, n)
doc['replace'] = True
doc['bones'][next(iter(doc['bones']))]['rotate'] = [{'t': 0.0, 'v': 33.0, 'i': 'linear'}, {'t': 0.5, 'v': 33.0, 'i': 'linear'}]
import json, tempfile
tmp = tempfile.mkdtemp()
with open(os.path.join(tmp, 'x.json'), 'w') as f:
    json.dump(doc, f)
orig = data.animations[n]
added = CA.register(data, tmp)
ok('an edited shipped animation replaces it by name', added == [n] and data.animations[n] is not orig and data.animations[n].custom)
ok('the shipped one is remembered', CA.shipped(data, n) is orig)
CA.unregister(data)
ok('removing the edit brings the shipped one back', data.animations[n] is orig and not getattr(orig, 'custom', False))
import shutil
shutil.rmtree(tmp, ignore_errors=True)
print('RESULT', sum(res), 'pass', len(res) - sum(res), 'fail')
