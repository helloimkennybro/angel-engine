import sys, time
import numpy as np
from engine.rig import spine, spine42

P38 = 'characters/yuuka/rig/Yuuka_home'
P42 = 'tools/_work/yuuka42/Yuuka_home'

pages38, reg38 = spine.load_atlas(P38 + '.atlas')
pages42, reg42 = spine.load_atlas(P42 + '.atlas')
d38 = spine.SkeletonData(P38 + '.skel')
d42 = spine.SkeletonData(P42 + '.skel')
s38 = spine.Skeleton(d38, reg38)
s42 = spine.Skeleton(d42, reg42)
b38 = {b.data.name: b for b in s38.bones}
b42 = {b.data.name: b for b in s42.bones}


def wrap(v):
    v = (v + 180.0) % 360.0 - 180.0
    return v


def rot_delta(a, b):
    return abs(wrap(a - b))


def stats(diffs):
    a = np.asarray(diffs)
    if not len(a):
        return (0, 0, 0)
    return (float(a.max()), float(np.median(a)), float(np.mean(a > 1e-4)))


def compare_bones(label):
    pose = []
    for name, a in b38.items():
        b = b42[name]
        for k in ('a', 'b', 'c', 'd', 'world_x', 'world_y', 'x', 'y',
                  'scale_x', 'scale_y', 'shear_x', 'shear_y'):
            pose.append(abs(getattr(a, k) - getattr(b, k)))
        pose.append(rot_delta(a.rotation, b.rotation))
    print(label, 'bones max/median/frac>1e-4', stats(pose))


def compare_verts(v38, v42, label=''):
    n = min(len(v38), len(v42))
    dv = np.abs(v38[:n].astype(np.float64) - v42[:n].astype(np.float64))
    print('   verts %s %d max %.5f median %.5f mean %.5f p99 %.5f' %
          (label, n, dv.max(), np.median(dv), dv.mean(), np.percentile(dv, 99)))


def setup():
    s38.set_to_setup(); s38.reset_deform(); s38.update_world()
    s42.set_to_setup(); s42.reset_deform(); s42.update_world()


setup()
compare_bones('setup')
compare_verts(s38.vertices(), s42.vertices())

names = ['Idle_01', 'Start_Idle_01', 'Talk_01_M', 'Pat_01_M', 'Talk_03_M', 'Talk_06_A']
times = [0.0, 0.05, 0.1, 0.25, 0.5, 1.0, 1.5, 2.0, 3.0]
for name in names:
    a_anim = d38.animations[name]
    b_anim = d42.animations[name]
    worst_b = 0.0
    worst_v = 0.0
    meds = []
    for t in times:
        s38.set_to_setup(); s38.reset_deform()
        if t <= a_anim.duration:
            for tl in a_anim.timelines:
                spine.apply_timeline(tl, s38, t, 1.0, False)
        s38.update_world()
        s42.set_to_setup(); s42.reset_deform()
        if t <= b_anim.duration:
            for tl in b_anim.timelines:
                spine42.apply_timeline(tl, s42, t, 1.0, False)
        s42.update_world()
        pose = []
        for bn, a in b38.items():
            b = b42[bn]
            for k in ('a', 'b', 'c', 'd', 'world_x', 'world_y'):
                pose.append(abs(getattr(a, k) - getattr(b, k)))
            pose.append(rot_delta(a.rotation, b.rotation))
        pb = max(pose)
        v38 = s38.vertices()
        v42 = s42.vertices()
        n = min(len(v38), len(v42))
        dv = np.abs(v38[:n].astype(np.float64) - v42[:n].astype(np.float64))
        pv = float(dv.max())
        meds.append(float(np.median(dv)))
        worst_b = max(worst_b, pb)
        worst_v = max(worst_v, pv)
    print('%s: bone max %.5f  vertex max %.5f  median(median) %.5f' %
          (name, worst_b, worst_v, float(np.median(meds))))

# manual transform-constraint / IK spot check at a mid time
for name, t in (('Start_Idle_01', 4.3), ('Talk_01_M', 1.5), ('Pat_01_M', 0.05)):
    a_anim = d38.animations[name]
    b_anim = d42.animations[name]
    s38.set_to_setup(); s38.reset_deform()
    for tl in a_anim.timelines:
        spine.apply_timeline(tl, s38, t, 1.0, False)
    s38.update_world()
    s42.set_to_setup(); s42.reset_deform()
    for tl in b_anim.timelines:
        spine42.apply_timeline(tl, s42, t, 1.0, False)
    s42.update_world()
    compare_verts(s38.vertices(), s42.vertices(), '%s@%.2f' % (name, t))
