"""Cubism animation players that write parameters: motion3.json clips, exp3.json expressions, automatic blinking
and breathing. The curve evaluation (linear, Bezier, stepped, inverse stepped) and the expression blend modes
(Add, Multiply, Overwrite) follow the formats documented by Live2D; see docs/CUBISM.md."""
import json
import math
import os
import random


class Motion:
    """A motion3.json: parameter / part-opacity curves over time."""

    def __init__(self, path):
        with open(path, encoding='utf-8') as f:
            j = json.load(f)
        meta = j['Meta']
        self.duration = float(meta['Duration'])
        self.loop = bool(meta.get('Loop', False))
        self.restricted = bool(meta.get('AreBeziersRestricted', True))
        self.curves = []                                       # (target, id, segments) segments: [type, p0t, p0v, ...]
        for c in j['Curves']:
            d = c['Segments']
            segs = []
            t0, v0 = d[0], d[1]
            i = 2
            while i < len(d):
                kind = int(d[i])
                if kind == 1:
                    segs.append((1, t0, v0, d[i + 1], d[i + 2], d[i + 3], d[i + 4], d[i + 5], d[i + 6]))
                    t0, v0, i = d[i + 5], d[i + 6], i + 7
                else:
                    segs.append((kind, t0, v0, d[i + 1], d[i + 2]))
                    t0, v0, i = d[i + 1], d[i + 2], i + 3
            self.curves.append((c['Target'], c['Id'], segs))

    def _bezier(self, s, t):
        _, t0, v0, t1, v1, t2, v2, t3, v3 = s
        if self.restricted:
            u = (t - t0) / (t3 - t0) if t3 != t0 else 0.0
        else:
            lo, hi = 0.0, 1.0
            for _ in range(24):                                # find u with x(u) = t
                u = (lo + hi) / 2
                a = 1 - u
                x = a * a * a * t0 + 3 * a * a * u * t1 + 3 * a * u * u * t2 + u * u * u * t3
                if x < t:
                    lo = u
                else:
                    hi = u
            u = (lo + hi) / 2
        a = 1 - u
        return a * a * a * v0 + 3 * a * a * u * v1 + 3 * a * u * u * v2 + u * u * u * v3

    def value(self, segs, t):
        for s in segs:
            end = s[7] if s[0] == 1 else s[3]
            if t <= end:
                k = s[0]
                if k == 0:
                    t0, v0, t1, v1 = s[1], s[2], s[3], s[4]
                    return v0 + (v1 - v0) * ((t - t0) / (t1 - t0)) if t1 != t0 else v1
                if k == 1:
                    return self._bezier(s, t)
                if k == 2:
                    return s[2]
                return s[4]
        last = segs[-1]
        return last[8] if last[0] == 1 else last[4]

    def sample(self, t):
        """{(target, id): value} at time t (seconds; looped when the clip loops)."""
        if self.loop and self.duration > 0:
            t %= self.duration
        else:
            t = min(t, self.duration)
        return {(tg, pid): self.value(segs, t) for tg, pid, segs in self.curves if segs}

    def finished(self, t):
        return not self.loop and t >= self.duration


class Expression:
    """An exp3.json: parameters added to / multiplied into / written over the animation's values."""

    def __init__(self, path):
        with open(path, encoding='utf-8') as f:
            j = json.load(f)
        self.name = os.path.splitext(os.path.splitext(os.path.basename(path))[0])[0]
        self.params = [(p['Id'], float(p['Value']), p.get('Blend', 'Add')) for p in j.get('Parameters', [])]


class Expressions:
    """Several expressions at once, each fading in and out (weight eases toward its target)."""
    FADE = 0.35

    def __init__(self, folder_or_files=()):
        self.items = {}
        self.weight = {}
        self.target = {}
        for p in folder_or_files:
            e = Expression(p)
            self.items[e.name] = e
            self.weight[e.name] = 0.0
            self.target[e.name] = 0.0

    def names(self):
        return list(self.items)

    def set(self, name, on=True, level=1.0):
        if name in self.items:
            self.target[name] = float(level) if on else 0.0

    def clear(self):
        for k in self.target:
            self.target[k] = 0.0

    def update(self, dt):
        step = dt / self.FADE
        for k, tgt in self.target.items():
            w = self.weight[k]
            self.weight[k] = min(w + step, tgt) if w < tgt else max(w - step, tgt)

    def apply(self, model):
        for k, e in self.items.items():
            w = self.weight[k]
            if w <= 0.0:
                continue
            for pid, v, blend in e.params:
                i = model.param_index.get(pid)
                if i is None:
                    continue
                cur = float(model.value[i])
                if blend == 'Multiply':
                    model.set(pid, cur * (1.0 + (v - 1.0) * w))
                elif blend == 'Overwrite':
                    model.set(pid, cur * (1.0 - w) + v * w)
                else:
                    model.set(pid, cur + v * w)


class Blink:
    """Automatic blinking: the eyes close over 0.1 s, stay shut 0.05 s and open over 0.15 s, every 2.5 to 5.5 s."""
    CLOSE, SHUT, OPEN = 0.10, 0.05, 0.15

    def __init__(self, left='ParamEyeLOpen', right='ParamEyeROpen', seed=None):
        self.ids = (left, right)
        self.rng = random.Random(seed)
        self.t = self.rng.uniform(1.5, 3.5)
        self.phase = None                                       # None waiting, else seconds into the blink
        self.enabled = True

    def blink_now(self):
        if self.phase is None:
            self.phase = 0.0

    def update(self, dt, model):
        if not self.enabled:
            return
        if self.phase is None:
            self.t -= dt
            if self.t <= 0:
                self.phase = 0.0
            return
        self.phase += dt
        p = self.phase
        if p < self.CLOSE:
            k = 1 - p / self.CLOSE
        elif p < self.CLOSE + self.SHUT:
            k = 0.0
        elif p < self.CLOSE + self.SHUT + self.OPEN:
            k = (p - self.CLOSE - self.SHUT) / self.OPEN
        else:
            self.phase = None
            self.t = self.rng.uniform(2.5, 5.5)
            return
        k = k * k * (3 - 2 * k)
        for pid in self.ids:
            i = model.param_index.get(pid)
            if i is not None:
                model.set(pid, float(model.value[i]) * k)


class Breath:
    """Slow sine waves added to the head and body angles and ParamBreath (the SDK's standard breathing)."""
    #       parameter        offset peak  cycle   weight
    WAVES = [('ParamAngleX', 0.0, 1.5, 6.5345, 0.5), ('ParamAngleY', 0.0, 1.0, 3.5345, 0.5),
             ('ParamAngleZ', 0.0, 1.2, 5.5345, 0.5), ('ParamBodyAngleX', 0.0, 1.0, 15.5345, 0.5),
             ('ParamBreath', 0.5, 0.5, 3.2345, 1.0)]

    def __init__(self):
        self.t = 0.0
        self.enabled = True
        self.scale = 1.0

    def update(self, dt, model):
        self.t += dt
        if not self.enabled:
            return
        for pid, off, peak, cycle, w in self.WAVES:
            model.add(pid, (off + peak * math.sin(2 * math.pi * self.t / cycle)) * self.scale, w)
