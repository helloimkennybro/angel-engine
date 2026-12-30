"""Snapshot a posed skeleton: per-attachment world vertices and per-bone world matrices.

Used to compare the 3.8 rig before/after the 4.2 work, and the 3.8 vs 4.2 exports.
"""
import json
import sys

import numpy as np

sys.path.insert(0, '.')


def sample(skel):
    """Return {slot name: {attachment name: (n, 2) float64 world vertices}}, {bone name: matrix+world xy}."""
    verts = skel.vertices().astype(np.float64)
    atts = {}
    for slot in skel.slots:
        att = slot.attachment
        if att is None or att.kind not in ('mesh', 'region', 'clipping'):
            continue
        if att not in skel.ranges:
            continue
        first, n = skel.ranges[att][:2]
        atts.setdefault(slot.data.name, {})[att.name] = verts[first:first + n]
    bones = {}
    for b in skel.bones:
        bones[b.data.name] = [b.a, b.b, b.c, b.d, b.world_x, b.world_y,
                              b.x, b.y, b.rotation, b.scale_x, b.scale_y, b.shear_x, b.shear_y]
    return atts, bones


def save(path, samples):
    """samples: {(label): (atts, bones)} -> .npz + .json manifest."""
    manifest = {}
    arrays = {}
    for label, (atts, bones) in samples.items():
        mi = {}
        for slot_name, entries in atts.items():
            mi[slot_name] = {}
            for att_name, v in entries.items():
                key = '%s|%s|%s' % (label, slot_name, att_name)
                i = len(arrays)
                arrays['a%d' % i] = v
                mi[slot_name][att_name] = 'a%d' % i
        manifest[label] = {'atts': mi, 'bones': bones}
    np.savez_compressed(path + '.npz', **arrays)
    with open(path + '.json', 'w') as f:
        json.dump(manifest, f)


def load(path):
    z = np.load(path + '.npz')
    with open(path + '.json') as f:
        manifest = json.load(f)
    out = {}
    for label, m in manifest.items():
        atts = {s: {a: z[k] for a, k in e.items()} for s, e in m['atts'].items()}
        out[label] = (atts, m['bones'])
    return out
