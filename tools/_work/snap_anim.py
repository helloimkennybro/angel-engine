"""Apply animations to a rig at fixed times and snapshot the pose (see sample.py)."""
import sys

sys.path.insert(0, '.')
sys.path.insert(0, 'tools/_work')

from engine.rig import spine
import sample

ANIMS = ['Idle_01', 'Start_Idle_01', 'Talk_01_M', 'Pat_01_M', 'Pat_01_A', 'Look_01_M',
         'Talk_03_M', 'Dev_Idle', 'Dev_Hair', 'Dummy']
TIMES = [0.0, 0.37, 1.1, 2.5]


def main(rig_dir, skel_name, out, physics=True):
    pages, regions = spine.load_atlas(rig_dir + '/' + skel_name + '.atlas')
    data = spine.SkeletonData(rig_dir + '/' + skel_name + '.skel')
    print('version', data.version, 'bones', len(data.bones), 'slots', len(data.slots),
          'anims', len(data.animations))
    samples = {}
    for name in ANIMS:
        if name not in data.animations:
            print('  missing', name)
            continue
        for t in TIMES:
            skel = spine.Skeleton(data, regions)
            state = spine.AnimationState(skel)
            state.set(0, name, loop=False, mix=0)
            state.update(t)
            state.apply()
            skel.update_world()
            samples['%s@%g' % (name, t)] = sample.sample(skel)
    sample.save(out, samples)
    print('wrote', out, len(samples), 'samples')


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2], sys.argv[3])
