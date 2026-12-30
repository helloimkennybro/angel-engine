import sys
sys.path.insert(0, '.')
from engine.rig import spine
d = spine.SkeletonData('characters/yuuka/rig/Yuuka_home.skel')
print('version', d.version, 'hash', d.hash)
print('bones', len(d.bones), 'slots', len(d.slots), 'ik', len(d.ik), 'tc', len(d.transform), 'path', len(d.path))
print('skins', [s['name'] for s in d.skins])
print('anims', len(d.animations))
print(sorted(d.animations)[:80])
kinds = {}
for a in d.animations.values():
    for t in a.timelines:
        kinds[t.kind] = kinds.get(t.kind, 0) + 1
print('timeline kinds', kinds)
print('att kinds', {a.kind for s in d.skins for e in s['attachments'].values() for a in e.values()})
