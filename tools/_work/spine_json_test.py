"""Spine JSON == Spine binary. For every <name>.json / <name>.skel pair in a folder (Esoteric's public example exports are what this was made
against): the data the two readers make must be the same, and posed with every animation at many times the two skeletons must agree
(bone world transforms, slot attachments, mesh vertices). Usage: python3 -I tools/_work/spine_json_test.py <folder with the pairs and an atlas>"""
import glob, os, sys
import numpy as np
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME)
from engine.rig import spine
folder = sys.argv[1] if len(sys.argv) > 1 else ''
ok = fail = 0
def check(name, cond, extra=''):
    global ok, fail
    ok += 1 if cond else 0; fail += 0 if cond else 1
    print(('PASS ' if cond else 'FAIL ') + name + ((' ' + str(extra)) if extra else ''), flush=True)
def same(a, b, path, diffs):
    if isinstance(a, np.ndarray) or isinstance(b, np.ndarray):
        a, b = np.asarray(a), np.asarray(b)
        if a.shape != b.shape or (a.size and not np.allclose(a, b, atol=0.02, rtol=1e-3)):   # (Spine's JSON export keeps 2 decimals, the binary full floats)
            diffs.append('%s: arrays differ %s vs %s' % (path, a.shape, b.shape))
    elif isinstance(a, float) or isinstance(b, float):
        if a is None or b is None or abs(a - b) > 0.02 + 1e-3 * abs(a):
            diffs.append('%s: %r vs %r' % (path, a, b))
    elif isinstance(a, (list, tuple)):
        if not isinstance(b, (list, tuple)) or len(a) != len(b):
            diffs.append('%s: length %s vs %s' % (path, len(a), len(b) if hasattr(b, '__len__') else b))
        else:
            for i, (x, y) in enumerate(zip(a, b)): same(x, y, '%s[%d]' % (path, i), diffs)
    elif isinstance(a, dict):
        if not isinstance(b, dict) or set(a) != set(b):
            diffs.append('%s: keys %s vs %s' % (path, sorted(map(str, a))[:6], sorted(map(str, b))[:6]))
        else:
            for k in a: same(a[k], b[k], '%s.%s' % (path, k), diffs)
    elif hasattr(a, '__dict__') and not isinstance(a, (str, bytes)):
        if type(a).__name__ != type(b).__name__ and not (hasattr(b, '__dict__')):
            diffs.append('%s: type %s vs %s' % (path, type(a).__name__, type(b).__name__)); return
        for k in set(vars(a)) | set(vars(b)):
            if k in ('parent', 'deform_parent', 'hash', 'version', 'bone', 'target', 'bones') and not isinstance(getattr(a, k, None), (list, type(None))):
                x, y = getattr(a, k, None), getattr(b, k, None)
                if hasattr(x, 'name') and hasattr(y, 'name'):
                    if x.name != y.name: diffs.append('%s.%s: %s vs %s' % (path, k, x.name, y.name))
                continue
            if k in ('hash', 'version', 'fps', '_linked'): continue
            if k == 'bend' and len(getattr(a, 'bones', ())) == 1: continue          # (a one-bone IK has no bend direction: exporters differ)
            if k == 'bones' and isinstance(getattr(a, k, None), list) and a.__class__.__name__ in ('IkData', 'TransformData', 'PathData'):
                if [x.name for x in a.bones] != [x.name for x in b.bones]: diffs.append('%s.bones differ' % path)
                continue
            if k in ('bone', 'target') and hasattr(getattr(a, k, None), 'name'):
                if getattr(a, k).name != getattr(b, k).name: diffs.append('%s.%s differ' % (path, k))
                continue
            if not hasattr(a, k) or not hasattr(b, k): diffs.append('%s: attribute %s only on one side' % (path, k)); continue
            same(getattr(a, k), getattr(b, k), '%s.%s' % (path, k), diffs)
    else:
        if a != b and not (a in (None, '') and b in (None, '')): diffs.append('%s: %r vs %r' % (path, a, b))
def timeline_key(tl):
    t = tl.target
    if isinstance(t, tuple): t = (t[0], t[1].name)
    return (tl.kind, repr(t), getattr(tl, 'axis', None))
for js in sorted(glob.glob(os.path.join(folder, '*.json'))):
    name = os.path.splitext(os.path.basename(js))[0]; sk = os.path.join(folder, name + '.skel')
    if not os.path.exists(sk): continue
    print('\n==', name)
    A, B = spine.SkeletonData(sk), spine.SkeletonData(js)
    check('both are Spine %s skeletons' % A.version[:3], A.version[:3] == B.version[:3])
    for part in [p_ for p_ in ('bones', 'slots', 'ik', 'transform', 'path', 'physics', 'events') if hasattr(A, p_)]:
        d = []; same(getattr(A, part), getattr(B, part), part, d); check('%s are the same (%d)' % (part, len(getattr(A, part))), not d, d[:3])
    d = []; same(A.skins, B.skins, 'skins', d); check('skins and attachments are the same (%d skins)' % len(A.skins), not d, d[:4])
    check('the same animations', set(A.animations) == set(B.animations), sorted(set(A.animations) ^ set(B.animations))[:4])
    bad = []
    for an in A.animations:
        a, b = A.animations[an], B.animations[an]
        if abs(a.duration - b.duration) > 1e-4: bad.append('%s duration %.3f vs %.3f' % (an, a.duration, b.duration)); continue
        ka = sorted(map(timeline_key, a.timelines)), sorted(map(timeline_key, b.timelines))
        if ka[0] != ka[1]: bad.append('%s timelines differ: %s' % (an, sorted(set(ka[0]) ^ set(ka[1]))[:2])); continue
        mb = {timeline_key(t): t for t in b.timelines}
        for t in a.timelines:
            u = mb[timeline_key(t)]; d = []
            same(t.times, u.times, 'times', d); same(t.values, u.values, 'values', d); same(t.curves, u.curves, 'curves', d)
            if d: bad.append('%s %s: %s' % (an, timeline_key(t)[:2], d[0])); break
    check('every animation\'s timelines are the same (%d animations)' % len(A.animations), not bad, bad[:3])
    atlas = os.path.join(folder, name.split('-')[0] + '.atlas')
    if os.path.exists(atlas):
        pages, regions = spine.load_atlas(atlas)
        worst = vworst = 0.0; frames = attach_diff = 0
        for an in A.animations:
            sa, sb = spine.Skeleton(A, regions), spine.Skeleton(B, regions)
            stA, stB = spine.AnimationState(sa), spine.AnimationState(sb)
            stA.set(0, an, loop=True, mix=0); stB.set(0, an, loop=True, mix=0)
            stA.update(A.animations[an].duration * 0.0137); stB.update(A.animations[an].duration * 0.0137)    # off the key times: a 2-decimal key time can sit either side of a stepped key
            for k in range(38):                                     # (not the loop's last frames: the JSON's 2-decimal times can put one side just past the wrap)
                dt = max(0.001, A.animations[an].duration / 40)
                stA.update(dt); stB.update(dt); stA.apply(); stB.apply()
                for sk_ in (sa, sb): sk_.update_world(dt) if getattr(sk_.data, 'is42', False) else sk_.update_world()
                wa = np.array([[b.a, b.b, b.c, b.d, b.world_x, b.world_y] for b in sa.bones]); wb = np.array([[b.a, b.b, b.c, b.d, b.world_x, b.world_y] for b in sb.bones])
                worst = max(worst, float(np.abs(wa - wb).max())); frames += 1
                va, vb = sa.vertices(), sb.vertices()
                ra = {(att.slot_index, att.name): rng for att, rng in sa.ranges.items()}; rb = {(att.slot_index, att.name): rng for att, rng in sb.ranges.items()}
                if set(ra) != set(rb): vworst = 1e9                      # (the two lay their attachments out in a different order: compare by attachment)
                else:
                    for key_, (st_a, n_a, *_) in ra.items():
                        st_b, n_b = rb[key_][:2]
                        if n_a != n_b: vworst = 1e9
                        else: vworst = max(vworst, float(np.abs(va[st_a:st_a + n_a] - vb[st_b:st_b + n_b]).max()))
                shown_a = [getattr(sl, 'attachment', None) and getattr(sl.attachment, 'name', sl.attachment) for sl in sa.slots]
                shown_b = [getattr(sl, 'attachment', None) and getattr(sl.attachment, 'name', sl.attachment) for sl in sb.slots]
                attach_diff += shown_a != shown_b
        check('the posed meshes agree (%d vertices, every animation)' % len(va), vworst < 0.01 * A.height, 'worst %.3f (vertex weights and positions are rounded to 2 decimals in a JSON export)' % vworst)
        check('the same attachments are shown in every pose', attach_diff == 0, '%d poses differ' % attach_diff)
        check('posed with every animation, the bones agree (%d poses)' % frames, worst < 0.0035 * A.height, 'worst difference %.3f (of a skeleton %.0f tall: the JSON export keeps 2 decimals)' % (worst, A.height))
print('\n%d passed, %d failed' % (ok, fail)); sys.exit(1 if fail else 0)
