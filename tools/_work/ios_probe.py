"""Probe for the iOS port: mesh size, jiggle refinement, bounding boxes, and reference poses.

Writes nothing unless asked; prints counts.  Pose dumps (optional) go to /tmp for comparing Swift.
"""
import json
import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.abspath(os.path.dirname(__file__) + '/../..'))
from engine.rig import spine
from engine.rig.jiggle import ChestJiggle
import engine.rig.jiggle as jig

ROOT = os.path.abspath(os.path.dirname(__file__) + '/../..')
CHAR = os.path.join(ROOT, 'characters/yuuka')
cfg = json.load(open(os.path.join(CHAR, 'character.json')))
jig.configure(cfg)

rig = cfg['rig']
pages, regions = spine.load_atlas(os.path.join(CHAR, rig['atlas']))
data = spine.SkeletonData(os.path.join(CHAR, rig['skeleton']))
sk = spine.Skeleton(data, regions)
print('skeleton verts', sk.vertex_count, 'slots', len(sk.slots), 'bones', len(sk.bones))
jn = ChestJiggle(sk)
sk.post_pose.append(jn.pose)
print('jiggle extra', jn.extra, 'dense triangles total', sum(len(t) // 3 for t in jn.triangles.values()))
print('total tris', sum(len(t) // 3 for t in {**sk.triangles, **jn.triangles}.values() if t is not None))

state = spine.AnimationState(sk)
A = cfg['animations']
state.set(0, A['intro'], loop=False, mix=0)
state.add(0, A['idle'], loop=True, mix=0.3)

def dump(name, t, path=None):
    state.apply()
    state.update(t)
    state.apply()
    sk.update_world(0.0)
    v = jn.apply(sk.vertices()).astype(np.float64)
    print(name, 'verts', len(v), 'bbox', v.min(0).round(2), v.max(0).round(2),
          'size', (v.max(0) - v.min(0)).round(2))
    if path:
        np.save(path, v)
        print('saved', path, os.path.getsize(path))

# intro is 0..? Idle_01 duration
print('intro', data.animations[A['intro']].duration, 'idle', data.animations[A['idle']].duration)

for t in (0.0, 0.5, 2.0, 5.0):
    dump('intro t=%.1f' % t, t)
dump('idle t=1.0', data.animations[A['intro']].duration + 0.3 + 1.0, '/tmp/ios_ref_idle1.npy')

# per-animation sample used for Swift cross-checks
for nm in ('Idle_01', 'Pat_01_M', 'Pat_01_A', 'Start_Idle_01'):
    if nm not in data.animations:
        continue
    st = spine.AnimationState(sk)
    st.set(0, nm, loop=True, mix=0)
    st.apply(); st.update(0.37); st.apply(); sk.update_world(0.0)
    v = jn.apply(sk.vertices())
    print('anim', nm, 'dur', round(data.animations[nm].duration, 3), 'bbox', v.min(0).round(1), v.max(0).round(1))
