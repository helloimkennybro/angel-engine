"""Cubism physics (physics3.json): pendulum strands driven by parameters (head angle, body sway ...) that write
other parameters (hair, ribbons, skirt, ears ...). A Python implementation of the published algorithm of Live2D's
Cubism Web Framework (CubismPhysics): input normalisation, damped particle chains with air resistance, the 30 fps
sub-stepping of the rig's own Fps, and the interpolation between the last two steps. Live2D Open Software License
terms apply to the algorithm; see docs/CUBISM.md.

    ph = Physics(model, path_to_physics3_json)
    ph.evaluate(dt)            # after the animation wrote its parameters, before CubismModel.update()
"""
import json
import math

AIR_RESISTANCE = 5.0
MAX_WEIGHT = 100.0
MOVEMENT_THRESHOLD = 0.001
MAX_DELTA = 5.0


def _sign(v):
    return 1 if v > 0 else (-1 if v < 0 else 0)


def _direction_to_radian(fx, fy, tx, ty):
    r = math.atan2(ty, tx) - math.atan2(fy, fx)
    while r < -math.pi:
        r += 2 * math.pi
    while r > math.pi:
        r -= 2 * math.pi
    return r


def _normalize(value, pmin, pmax, pdef, nmin, nmax, ndef, inverted):
    hi, lo = max(pmax, pmin), min(pmax, pmin)
    value = min(max(value, lo), hi)
    nlo, nhi = min(nmin, nmax), max(nmin, nmax)
    middle = lo + abs(hi - lo) / 2.0
    d = value - middle
    s = _sign(d)
    result = 0.0
    if s == 1:
        plen = hi - middle
        if plen != 0.0:
            result = d * ((nhi - ndef) / plen) + ndef
    elif s == -1:
        plen = lo - middle
        if plen != 0.0:
            result = d * ((nlo - ndef) / plen) + ndef
    else:
        result = ndef
    return result if inverted else -result


class _Particle:
    __slots__ = ('mobility', 'delay', 'accel', 'radius', 'px', 'py', 'lx', 'ly', 'gx', 'gy', 'vx', 'vy')

    def __init__(self, mobility, delay, accel, radius):
        self.mobility, self.delay, self.accel, self.radius = mobility, delay, accel, radius
        self.px = self.py = self.lx = self.ly = self.vx = self.vy = 0.0
        self.gx, self.gy = 0.0, 1.0


class _Setting:
    def __init__(self, j):
        self.inputs = [(i['Source']['Id'], i['Weight'], i['Type'], bool(i['Reflect'])) for i in j['Input']]
        self.outputs = [(o['Destination']['Id'], int(o['VertexIndex']), float(o['Scale']), float(o['Weight']), o['Type'],
                         bool(o['Reflect'])) for o in j['Output']]
        self.verts = [(v['Mobility'], v['Delay'], v['Acceleration'], v['Radius']) for v in j['Vertices']]
        n = j['Normalization']
        self.pos = (n['Position']['Minimum'], n['Position']['Maximum'], n['Position']['Default'])
        self.ang = (n['Angle']['Minimum'], n['Angle']['Maximum'], n['Angle']['Default'])
        self.reset()
        self.cur = [0.0] * len(self.outputs)
        self.prev = [0.0] * len(self.outputs)

    def reset(self):
        self.particles = [_Particle(*v) for v in self.verts]
        for k in range(1, len(self.particles)):                                    # a chain hanging straight down the +y axis
            p, q = self.particles[k - 1], self.particles[k]
            q.px, q.py = p.px, p.py + q.radius
            q.lx, q.ly = q.px, q.py


class Physics:
    def __init__(self, model, path):
        with open(path, encoding='utf-8') as f:
            j = json.load(f)
        meta = j['Meta']
        self.model = model
        self.fps = float(meta.get('Fps', 0) or 0)
        g = meta.get('EffectiveForces', {})
        self.gravity = (float(g.get('Gravity', {}).get('X', 0)), float(g.get('Gravity', {}).get('Y', -1)))
        self.wind = (float(g.get('Wind', {}).get('X', 0)), float(g.get('Wind', {}).get('Y', 0)))
        self.settings = [_Setting(s) for s in j['PhysicsSettings']]
        self.index = model.param_index
        self.out_scale = {}                       # destination parameter id -> multiplier on what the physics writes (a character can calm the body)
        self.remain = 0.0
        self.caches = None
        self.input_caches = None
        self.enabled = True
        self.stabilize()

    def kick(self, params, vx):
        """A poke: the pendulums that drive these output parameters get a sideways push on every moving particle, and the
        model's own physics swing it out and settle it (Camellia's chest, character.json vtuber.bounce)."""
        for st in self.settings:
            if any(o[0] in params for o in st.outputs):
                for q in st.particles[1:]:
                    q.vx += vx

    # -- helpers
    def _read_inputs(self, st, values):
        tx = ty = angle = 0.0
        m = self.model
        for pid, weight, typ, reflect in st.inputs:
            i = self.index.get(pid)
            if i is None:
                continue
            w = weight / MAX_WEIGHT
            if typ == 'X':
                tx += _normalize(values[i], m.pmin[i], m.pmax[i], m.pdef[i], st.pos[0], st.pos[1], st.pos[2], reflect) * w
            elif typ == 'Y':
                ty += _normalize(values[i], m.pmin[i], m.pmax[i], m.pdef[i], st.pos[0], st.pos[1], st.pos[2], reflect) * w
            else:
                angle += _normalize(values[i], m.pmin[i], m.pmax[i], m.pdef[i], st.ang[0], st.ang[1], st.ang[2], reflect) * w
        r = math.radians(-angle)                                                   # (the reference applies x first, then y with the new x)
        tx = tx * math.cos(r) - ty * math.sin(r)
        ty = tx * math.sin(r) + ty * math.cos(r)
        return tx, ty, angle

    def stabilize(self):
        """Settle every chain on the current parameters (start-up, character switch)."""
        values = self.model.value
        for st in self.settings:
            st.reset()
            tx, ty, angle = self._read_inputs(st, values)
            parts = st.particles
            parts[0].px, parts[0].py = tx, ty
            rad = math.radians(angle)
            gx, gy = math.sin(rad), math.cos(rad)
            n = math.hypot(gx, gy) or 1.0
            gx, gy = gx / n, gy / n
            thresh = MOVEMENT_THRESHOLD * st.pos[1]
            for k in range(1, len(parts)):
                p = parts[k]
                fx, fy = gx * p.accel + self.wind[0], gy * p.accel + self.wind[1]
                p.lx, p.ly = p.px, p.py
                p.vx = p.vy = 0.0
                fn = math.hypot(fx, fy) or 1.0
                p.px = parts[k - 1].px + fx / fn * p.radius
                p.py = parts[k - 1].py + fy / fn * p.radius
                if abs(p.px) < thresh:
                    p.px = 0.0
                p.gx, p.gy = gx, gy
        self.remain = 0.0
        self.caches = self.input_caches = None
        for st in self.settings:
            st.cur = [0.0] * len(st.outputs)
            st.prev = [0.0] * len(st.outputs)

    def _step_particles(self, st, tx, ty, angle, dt):
        parts = st.particles
        parts[0].px, parts[0].py = tx, ty
        rad = math.radians(angle)
        gx, gy = math.sin(rad), math.cos(rad)
        n = math.hypot(gx, gy) or 1.0
        gx, gy = gx / n, gy / n
        thresh = MOVEMENT_THRESHOLD * st.pos[1]
        for k in range(1, len(parts)):
            p, q = parts[k], parts[k - 1]
            fx, fy = gx * p.accel + self.wind[0], gy * p.accel + self.wind[1]
            p.lx, p.ly = p.px, p.py
            delay = p.delay * dt * 30.0
            dx, dy = p.px - q.px, p.py - q.py
            r = _direction_to_radian(p.gx, p.gy, gx, gy) / AIR_RESISTANCE
            dx = math.cos(r) * dx - dy * math.sin(r)
            dy = math.sin(r) * dx + dy * math.cos(r)                              # (new dx, as in the reference)
            p.px, p.py = q.px + dx, q.py + dy
            p.px += p.vx * delay + fx * delay * delay
            p.py += p.vy * delay + fy * delay * delay
            nx, ny = p.px - q.px, p.py - q.py
            nn = math.hypot(nx, ny)
            if nn > 0:
                nx, ny = nx / nn, ny / nn
            p.px, p.py = q.px + nx * p.radius, q.py + ny * p.radius
            if abs(p.px) < thresh:
                p.px = 0.0
            if delay != 0.0:
                p.vx = (p.px - p.lx) / delay * p.mobility
                p.vy = (p.py - p.ly) / delay * p.mobility
            p.gx, p.gy = gx, gy

    def _output_value(self, st, out):
        pid, vi, scale, weight, typ, reflect = out
        parts = st.particles
        if vi < 1 or vi >= len(parts):
            return None
        tx = parts[vi].px - parts[vi - 1].px
        ty = parts[vi].py - parts[vi - 1].py
        if typ == 'X':
            v = -tx if reflect else tx
        elif typ == 'Y':
            v = -ty if reflect else ty
        else:
            if vi >= 2:
                px, py = parts[vi - 1].px - parts[vi - 2].px, parts[vi - 1].py - parts[vi - 2].py
            else:
                px, py = -self.gravity[0], -self.gravity[1]
            v = _direction_to_radian(px, py, tx, ty)
            if reflect:
                v = -v
        return v

    def _write(self, arr, i, translation, out):
        m = self.model
        value = translation * out[2]
        value = min(max(value, m.pmin[i]), m.pmax[i])
        w = out[3] / MAX_WEIGHT
        arr[i] = value if w >= 1.0 else arr[i] * (1.0 - w) + value * w

    # -- per frame
    def evaluate(self, dt):
        if dt <= 0 or not self.enabled:
            return
        m = self.model
        values = m.value
        self.remain += dt
        if self.remain > MAX_DELTA:
            self.remain = 0.0
        if self.caches is None:
            self.caches = [float(v) for v in values]
            self.input_caches = [float(v) for v in values]
        step = 1.0 / self.fps if self.fps > 0 else dt
        while self.remain >= step:
            for st in self.settings:
                st.prev = list(st.cur)
            w = step / self.remain
            for k in range(len(values)):
                c = self.input_caches[k] * (1.0 - w) + float(values[k]) * w
                self.caches[k] = self.input_caches[k] = c
            for st in self.settings:
                tx, ty, angle = self._read_inputs(st, self.caches)
                self._step_particles(st, tx, ty, angle, step)
                for k, out in enumerate(st.outputs):
                    i = self.index.get(out[0])
                    v = self._output_value(st, out)
                    if i is None or v is None:
                        continue
                    st.cur[k] = v
                    self._write(self.caches, i, v, out)
            self.remain -= step
        alpha = self.remain / step if step > 0 else 0.0
        out_values = {}
        for st in self.settings:
            for k, out in enumerate(st.outputs):
                i = self.index.get(out[0])
                if i is None:
                    continue
                v = st.prev[k] * (1.0 - alpha) + st.cur[k] * alpha
                cur = out_values.get(i, float(values[i]))
                value = min(max(v * out[2] * self.out_scale.get(out[0], 1.0), m.pmin[i]), m.pmax[i])
                w = out[3] / MAX_WEIGHT
                out_values[i] = value if w >= 1.0 else cur * (1.0 - w) + value * w
        for i, v in out_values.items():
            if v != values[i]:
                values[i] = v
                m._dirty.add(i)
