"""Extra reference poses for Swift cross-checks (pat pose, mid-cutscene)."""
import json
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
jn = ChestJiggle(sk)
sk.post_pose.append(jn.pose)

for name, t, out in (('Pat_01_M', 0.37, '/tmp/ios_ref_pat.npy'),
                     ('Start_Idle_01', 5.0, '/tmp/ios_ref_intro5.npy'),
                     ('Idle_01', 1.7, '/tmp/ios_ref_idle17.npy')):
    state = spine.AnimationState(sk)
    state.set(0, name, loop=True, mix=0)
    state.apply()
    state.update(t)
    state.apply()
    sk.update_world(0.0)
    v = jn.apply(sk.vertices())
    np.save(out, v)
    print(name, t, 'verts', len(v), 'bbox', v.min(0).round(2), v.max(0).round(2), '->', out)
