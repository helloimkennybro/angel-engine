#!/usr/bin/env python3
"""Refresh the CPM repository staging (cpm_repo/packages/<id>/) from the characters' own JSON.

    python3 tools/stage_cpm.py

Copies, per character, only data that is safe to publish and that a fresh install needs: character.json, lines*.json, assets.json and the
voice setup (voices/voice.json, voices/breath.json, voices/clip_metadata/manifest.json: emotion picks, measured gains and clip measurements;
never audio, never transcripts). package.json (the catalog card) and LICENCE-NOTICE.txt are written by hand and left alone.
Stdlib only."""
import json
import os
import shutil

HERE = os.path.dirname(os.path.abspath(__file__))
GAME = os.path.dirname(HERE)
CPM = os.path.join(GAME, 'cpm_repo', 'packages')
TOP = ('character.json', 'assets.json', 'lines.json', 'lines_en.json')
VOICE = ('voices/voice.json', 'voices/breath.json', 'voices/clip_metadata/manifest.json')


def stage():
    n = 0
    for cid in sorted(os.listdir(CPM)):
        dst = os.path.join(CPM, cid)
        src = os.path.join(GAME, 'characters', cid)
        if not os.path.isfile(os.path.join(dst, 'package.json')) or not os.path.isdir(src):
            continue
        for rel in TOP + VOICE:
            s, d = os.path.join(src, *rel.split('/')), os.path.join(dst, *rel.split('/'))
            if os.path.isfile(s):
                os.makedirs(os.path.dirname(d), exist_ok=True)
                shutil.copyfile(s, d)
                n += 1
            elif os.path.isfile(d):
                os.remove(d)                 # no longer exists in the character: do not leave a stale copy
    print('staged %d files' % n)


if __name__ == '__main__':
    stage()
