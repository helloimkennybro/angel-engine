"""App-like AnimationState scenario snapshot: intro+idle, talk switching, clear, add.
Exercises the code paths the app uses (set/add/clear/update/apply/update_world)."""
import sys

sys.path.insert(0, '.')
sys.path.insert(0, 'tools/_work')

from engine.rig import spine
import sample


def main(rig_dir, skel_name, out):
    pages, regions = spine.load_atlas(rig_dir + '/' + skel_name + '.atlas')
    data = spine.SkeletonData(rig_dir + '/' + skel_name + '.skel')
    skel = spine.Skeleton(data, regions)
    state = spine.AnimationState(skel)
    events = []
    state.on_event = lambda *e: events.append(e)
    done = []
    state.on_complete = lambda i, n: done.append((i, n))
    state.set(0, 'Start_Idle_01', loop=False, mix=0)
    state.add(0, 'Idle_01', loop=True, mix=0.3)
    samples = {}
    dt = 1 / 60
    for frame in range(240):
        if frame == 60:
            state.set(1, 'Talk_01_M', loop=False, mix=0.25)
            state.set(2, 'Talk_01_A', loop=False, mix=0.25)
        if frame == 90:
            state.set(1, 'Talk_02_M', loop=False, mix=0.2)
            state.set(2, 'Talk_02_A', loop=False, mix=0.2)
        if frame == 130:
            state.clear(1, mix=0.3)
            state.clear(2, mix=0.3)
        if frame == 170:
            state.set(1, 'Pat_01_M', loop=False, mix=0.15)
            state.set(2, 'Pat_01_A', loop=False, mix=0.15)
        state.update(dt)
        state.apply()
        skel.update_world()
        if frame % 10 == 0:
            samples['f%d' % frame] = sample.sample(skel)
    sample.save(out, samples)
    print('wrote', out, len(samples), 'events', len(events), 'complete', done[:6])


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2], sys.argv[3])
