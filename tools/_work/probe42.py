import sys, collections
from engine.rig import spine

path = sys.argv[1]
d = spine.SkeletonData(path)
print('class', type(d).__module__, 'version', d.version, 'refscale', getattr(d, 'reference_scale', None))
print('bones', len(d.bones), 'slots', len(d.slots), 'skins', len(d.skins),
      'ik', len(d.ik), 'transform', len(d.transform), 'path', len(d.path), 'physics', len(d.physics))
print('animations', len(d.animations))
print('invisible slots', sum(1 for b in d.bones if getattr(b, 'skin_required', False)))
modes = collections.Counter(b.mode for b in d.bones)
print('bone modes', dict(modes))
kinds = collections.Counter()
atts = collections.Counter()
seq = 0
for a in d.animations.values():
    for t in a.timelines:
        kinds[t.kind] += 1
print('timeline kinds', dict(kinds))
for sk in d.skins:
    for sl, entries in sk['attachments'].items():
        for name, at in entries.items():
            atts[at.kind] += 1
            if getattr(at, 'sequence', None):
                seq += 1
print('attachments', dict(atts), 'sequences', seq)
for c in d.physics:
    print('physics', c.name, 'order', c.order, 'bone', c.bone.name, 'x/y/rot/sx/shx',
          (c.x, c.y, c.rotate, c.scale_x, c.shear_x), 'step', c.step, 'mix', c.mix)
for c in d.path:
    print('path', c.name, 'order', c.order, 'target', c.target.name)
print('regions', end=' ')
pages, regions = spine.load_atlas(sys.argv[2])
print(len(regions), 'pages', pages)
# sanity: every attachment path exists (sequence names may add digits)
missing = set()
for sk in d.skins:
    for sl, entries in sk['attachments'].items():
        for name, at in entries.items():
            if at.kind in ('region', 'mesh'):
                p = at.path
                if p not in regions and not any(k.startswith(p) for k in regions):
                    missing.add(p)
print('missing regions', len(missing), list(missing)[:5])
print('slot blend modes', collections.Counter(s.blend for s in d.slots))
