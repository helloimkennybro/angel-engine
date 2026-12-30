"""Cut her talk gestures into short body-only clips, for the "posture" speaking style.

    python3 tools/make_posture_clips.py <character id> [--per-gesture 2] [--length 5.0,7.0] [--skip REGEX]

Each of the character's speech gestures (character.json "controller" > "GESTURES", e.g. Talk_01_M ... Talk_05_M) lasts 13-22 s and
moves her body, her head and her face together. This takes passages of them (about 5-7 s) and writes each as an animation file in
characters/<id>/clips/posture_*.json with the SAME body motion, without the face: the bones whose names match --skip (eyes, brows,
mouth, lashes, lids, blush, sweat) are left out, so nothing in a clip can close her eyes, move her brows or change her mouth.
(The Talk_0N_A animations, which swap the eye / mouth drawings, are not used at all.) A passage is picked where the body moves most
and starts and ends while it moves slowly, so it blends in and out of her idle (POSTURE_MIX) without a jump.

The files are plain data: open them in the Studio's Pose tab under Shipped animations, or delete one. The files named posture_*.json in
clips/ belong to this tool (it replaces them on each run); your own animations go to animations/.

Then, in the character's character.json "controller_tuning":
    "POSTURE_SPEECH": true, "POSTURE_CLIPS": [<the names this prints>], "SPEAK_GLANCES": false
To keep her head and neck out of the clips as well (the head follows the gaze alone), use  --skip 'eye|brow|mouse|mouth|lash|lid|blush|flush|sweat|tear|head|neck'.
"""
import argparse
import glob
import json
import os
import re
import sys

GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, GAME)
from engine.rig import custom_anim as CA, spine                       # noqa: E402

FACE = r'eye|brow|mouse|mouth|lash|lid|blush|flush|sweat|tear'
FPS = 30.0
SCALE = {'rotate': 0.5, 'shear': 0.5, 'translate': 10.0, 'scale': 0.05}      # one "unit" of motion per kind: 0.5 degree, 10 units, 5 %


def channels(data, name, skip):
    """[(sampler, kind)] of every body channel of a shipped animation."""
    anim = CA.shipped(data, name)
    bones = {b.index: b.name for b in data.bones}
    groups = {}
    for tl in anim.timelines:
        if tl.kind in CA.KINDS and tl.target in bones and not skip.search(bones[tl.target]):
            groups.setdefault((tl.target, tl.kind), []).append(tl)
    return [(CA._channel_sampler(tls, kind), kind) for (_bi, kind), tls in sorted(groups.items())]


def speed_profile(chs, duration):
    """Body speed (sum of normalized channel speeds) at each 1/FPS step."""
    n = int(duration * FPS)
    prev, out = None, []
    for i in range(n + 1):
        t = i / FPS
        cur = [f(t) for f, _k in chs]
        if prev is None:
            out.append(0.0)
        else:
            out.append(sum(abs(a - b) / SCALE[k] * FPS for (_f, k), c, p in zip(chs, cur, prev) for a, b in zip(c, p)))
        prev = cur
    return out


def pick(profile, lengths, count, edge=0.5):
    """Up to `count` non-overlapping (start, length) passages: lively, and slow at both ends."""
    e = max(1, int(edge * FPS))
    cands = []
    for length in lengths:
        n = int(length * FPS)
        for s in range(0, len(profile) - n, 5):
            body = profile[s:s + n]
            head, tail = profile[s:s + e], profile[s + n - e:s + n]
            mean, h, t = sum(body) / n, sum(head) / e, sum(tail) / e
            cands.append((mean - 5.0 * (h + t) / 2, s / FPS, length, mean, h, t))
    cap = 12.0                                       # a passage should start and end this slow; a gesture that is fast all the way gets looser edges
    while cap < 200 and not [c for c in cands if c[4] < cap and c[5] < cap]:
        cap *= 1.5
    cands = [c for c in cands if c[4] < cap and c[5] < cap]
    cands.sort(reverse=True)
    chosen = []
    for score, start, length, mean, h, t in cands:
        if all(start + length + 0.5 <= c[1] or c[1] + c[2] + 0.5 <= start for c in chosen):
            chosen.append((score, start, length, mean, h, t))
            if len(chosen) == count:
                break
    return sorted(chosen, key=lambda c: c[1])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('character')
    ap.add_argument('--per-gesture', type=int, default=2)
    ap.add_argument('--length', default='5.0,8.0', help='shortest,longest passage (seconds)')
    ap.add_argument('--skip', default=FACE, help='bones with a name matching this (case-insensitive regex) are left out')
    a = ap.parse_args()
    folder = os.path.join(GAME, 'characters', a.character)
    if not os.path.isfile(os.path.join(folder, 'character.json')):
        sys.exit('no such character: ' + a.character)
    with open(os.path.join(folder, 'character.json'), encoding='utf-8') as f:
        cfg = json.load(f)
    data = spine.SkeletonData(os.path.join(folder, cfg['rig']['skeleton']))
    skip = re.compile(a.skip, re.I)
    lo, hi = (float(x) for x in a.length.split(','))
    lengths = [lo + (hi - lo) * i / 6 for i in range(7)]
    gestures = [g for g in cfg['controller']['GESTURES'] if g in data.animations]
    out = os.path.join(folder, 'clips')
    os.makedirs(out, exist_ok=True)
    for old in glob.glob(os.path.join(out, 'posture_*.json')):
        os.remove(old)
    names = []
    print('%-12s %6s %6s %8s %8s %8s' % ('passage', 'from', 'length', 'motion', 'start', 'end'))
    for g in gestures:
        chs = channels(data, g, skip)
        prof = speed_profile(chs, data.animations[g].duration)
        for k, (_score, start, length, mean, h, t) in enumerate(pick(prof, lengths, a.per_gesture), 1):
            name = 'posture_%s_%d' % (g[:-len(cfg['animations']['body_suffix'])].lower().replace('_', ''), k)
            doc = CA.window_of_shipped(data, g, start, start + length, skip, name)
            with open(os.path.join(out, name + '.json'), 'w', encoding='utf-8') as f:
                json.dump(doc, f, indent=1, ensure_ascii=False)
                f.write('\n')
            names.append(name)
            print('%-12s %6.1f %6.1f %8.1f %8.1f %8.1f   (%d bones)' % (name[8:], start, length, mean, h, t, len(doc['bones'])))
    print('\nwrote %d clips to %s' % (len(names), out))
    print('"POSTURE_SPEECH": true, "POSTURE_CLIPS": %s, "SPEAK_GLANCES": false' % json.dumps(names))


if __name__ == '__main__':
    main()
