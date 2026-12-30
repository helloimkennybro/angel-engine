"""Compare a Swift harness vertex dump (packed float32 x,y) against a Python reference .npy."""
import sys

import numpy as np

ref = np.load(sys.argv[1]).astype(np.float64)
sw = np.fromfile(sys.argv[2], dtype=np.float32).reshape(-1, 2).astype(np.float64)
print('ref', ref.shape, 'swift', sw.shape)
if ref.shape != sw.shape:
    n = min(len(ref), len(sw))
    print('SHAPE MISMATCH; comparing first', n)
    ref, sw = ref[:n], sw[:n]
d = np.abs(ref - sw)
dist = np.hypot(*(ref - sw).T)
print('max abs per axis', d.max(0))
print('mean abs', d.mean(0), 'rms', np.sqrt((d ** 2).mean(0)))
print('max distance %.4f  mean distance %.4f' % (dist.max(), dist.mean()))
worst = int(dist.argmax())
print('worst vertex', worst, 'ref', ref[worst], 'swift', sw[worst])
for q in (50, 90, 99, 99.9):
    print('p%.1f distance %.4f' % (q, np.percentile(dist, q)))
