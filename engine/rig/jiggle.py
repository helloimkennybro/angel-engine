"""
Runtime chest jiggle for a Spine rig that has none.

The chest in this rig is drawn flat on the torso bone, with only a few big triangles over it. So at load time
the triangles around the chest are subdivided finely (in the renderer only: the skeleton, its weights and
deform animations are untouched), and every frame the dense vertices are displaced by two damped springs, one
per breast.

Each breast is mapped with two circles in the torso bone's frame, traced on the art (images/27b, 27c): the mass
(the apex and the lower pole, most of the bust, under the vest) and the root (the upper slope, where it joins the
chest wall). The bust runs from just under the collar down to the underbust crease, where the lighter vest over
it meets the darker vest below (near the button). The first map (one circle each, images/19c) sat on the upper
shirt only: the whole lower half was outside it and never moved. The mass's motion fades to nothing a little
past the crease, so the bust's lower outline itself moves and the vest under it stretches; within the bust it
is a flat core fading smoothly outward (radial smootherstep), a little more toward the lower pole (it hangs).
Every layer at a point gets the same displacement, so the shirt, the white lapels and the vest above them move
together and their lines never crack apart.

The motion is a two-stage pendulum per breast (Live2D's multi-pendulum physics, the usual way 2D rigs do it): the
root is a stiffer spring, so the upper slope moves about a third as far and a moment sooner; the mass hangs from
it on a softer spring, so the lower pole follows through later and further. Breasts trace a figure of eight,
mostly vertical, and lag the torso (Scurr et al., running studies): the vertical and sideways springs differ in
stiffness, and both lag the body's motion.

Rigid parts don't bend: the tie (painted into the shirt) moves as one piece across its width, like the sternum
under its centre line, and the ID card follows its pin. The inner edges of the breasts are tied to the sternum:
motion tapers to a third there (STERNUM), so the cleavage doesn't shear against the tie.

Motion: the springs (camera frame, stiffer sideways than vertically) bounce about 2.4 Hz with light damping, a
couple of visible swings. They are driven by the smoothed acceleration of the chest as the animations move the
body (breathing, talk gestures), plus kicks (a head pat) and pokes (a click on the chest: a push down and away
from the finger, plus a press that flattens the bust a moment before it springs back). Tissue resists lifting
more than falling, keeps its volume (tall and narrow swinging down, short and wide on the way up), sags toward
gravity when the torso tilts, and the two sides are lightly coupled through the vest. The camera bone's pans and
zooms move her without shaking her; teleports (camera cuts) are ignored.
"""

import math

import numpy as np

from engine import pack


def _tri_dist(p, c):
    """Distance from point c to each triangle in p (T, 3, 2); 0 inside."""
    a, b, d = p[:, 0], p[:, 1], p[:, 2]
    def seg(u, v):
        e = v - u
        t = np.clip(((c - u) * e).sum(1) / np.maximum((e * e).sum(1), 1e-12), 0, 1)
        return np.hypot(*(u + e * t[:, None] - c).T)
    dist = np.minimum(np.minimum(seg(a, b), seg(b, d)), seg(d, a))
    cross = lambda u, v: (v[:, 0] - u[:, 0]) * (c[1] - u[:, 1]) - (v[:, 1] - u[:, 1]) * (c[0] - u[:, 0])
    s1, s2, s3 = cross(a, b), cross(b, d), cross(d, a)
    inside = ((s1 >= 0) & (s2 >= 0) & (s3 >= 0)) | ((s1 <= 0) & (s2 <= 0) & (s3 <= 0))
    return np.where(inside, 0.0, dist)


def _smoother(t):
    t = np.clip(t, 0.0, 1.0)
    return t * t * t * (t * (6 * t - 15) + 10)


ACTIVE = False                                       # the current character has chest physics (set by configure)


def configure(character):
    """The chest map (circles, roots, tie, rigid parts, in the frame bone's space) and its physics tuning
    (character.json "chest"). Only for a character marked "adult": true that has a full chest map; every other character (Yuuka
    has none since v1.1.0) gets NoChest."""
    global ACTIVE
    from engine.behavior.touch import is_adult
    cfg = getattr(character, 'cfg', character)           # (a character pack, or its character.json as a dict)
    chest = cfg.get('chest') if isinstance(cfg, dict) else None
    ACTIVE = bool(is_adult(character) and isinstance(chest, dict) and chest.get('CENTERS'))
    if ACTIVE:
        pack.configure(ChestJiggle, chest)


class NoChest:
    """A Spine character without chest physics: the same surface as ChestJiggle, adding no vertices and moving nothing."""
    bone = None
    HIT_CIRCLES = None

    def __init__(self, skel):
        self.triangles = {}
        self.extra = 0
        self.idx = np.zeros((0, 3), np.int64)
        self.uvs = np.zeros((0,) + skel.uvs.shape[1:], skel.uvs.dtype)
        self.pages = np.zeros((0,) + skel.pages.shape[1:], skel.pages.dtype)

    def apply(self, verts):
        return verts.astype(np.float32, copy=False)

    def step(self, dt, awake=True):
        pass

    def pose(self, _skel):
        pass

    def hit(self, x, y):
        return None

    def poke(self, x, y):
        return False


class ChestJiggle:
    FRAME = None  # character.json chest: the springs ride on this bone
    CAMERA = None  # character.json chest: the rig's camera (pans, rotates, zooms the whole scene)
    BONES = None  # character.json chest: what may move
    # Torso2's frame: x runs up the spine, y across (+y = her right = screen left). Her right (screen left) first.
    # Traced landmarks (images/27b): her right: top of the slope (310, 122), side (181, 329), cleavage (66, 59),
    # underbust (-83, 244), (-2, 351), (-147, 123); her left: top (196, -187), side (-61, -244), cleavage (21, 0),
    # underbust (-196, -73), (-183, 14), (-215, -165).
    CENTERS = None  # character.json chest: the masses (apex / lower pole)
    RADIUS = None  # character.json chest: their motion is gone this far out: just past the underbust
    ROOTS = None  # character.json chest: the upper slopes
    ROOT_RADIUS = None  # character.json chest
    CORE = None  # character.json chest: inner share of the radius that moves as one piece
    HANG = None  # character.json chest: toward the lower pole up to this much more, the top this much less
    HIT = None  # character.json chest: clicks count inside this share of each circle
    HIT_CIRCLES = None  # character.json chest (optional): [x, y, radius, side] circles (torso-local) that count as the chest; none: the masses and roots above
    # the tie, measured from the art: (x along the spine, y of its two edges); rigid across its width
    TIE = None  # character.json chest
    STERNUM = None  # character.json chest: the inner edges are tied to the sternum (under the tie): motion
                                                     # there is this share, flat this far either side of the tie's centre
                                                     # line, rising to full over the next this many units (a free
                                                     # cleavage sheared against the tie: images/27d)
    TIE_FEATHER = None  # character.json chest: units over which the shirt beside it blends into the tie
    RIGID = None  # character.json chest: attachment -> the point it hangs from (torso-local)
    CELL = None  # character.json chest: chest triangles are cut into pieces about this big (units)
    MAX_SUBDIVIDE = None  # character.json chest

    OMEGA = None  # character.json chest: vertical stiffness (rad/s): ~2.4 Hz
    ROOT_STIFF = None  # character.json chest: the root spring is this much stiffer (~1/3 the travel, sooner)
    ROOT_POKE = None  # character.json chest: share of a click / kick the root takes
    SIDEWAYS = None  # character.json chest: sideways is this much stiffer...
    SIDE_GAIN = None  # character.json chest: ...and reacts this much less
    DAMPING = None  # character.json chest: fraction of critical damping: a bounce, a rebound, a settle
    GAIN = None  # character.json chest: exaggeration of the body's real acceleration (anime)
    ACC_SMOOTH = None  # character.json chest: low-pass on that acceleration (s): no shivering from frame noise
    MAX = None  # character.json chest: largest displacement (skeleton units)
    UP_STIFF = None  # character.json chest: stiffness factor while above rest (tissue resists lifting)
    SQUASH = None  # character.json chest: volume-keeping stretch at MAX vertical travel
    SAG = None  # character.json chest: hanging length for the gravity sag when the torso tilts (units)
    COUPLE = None  # character.json chest: vest coupling between the two sides (share of stiffness)
    DRIVE_SAG = None  # character.json chest: body motion alone pushes the mass at most about this far (units)
    TELEPORT = None  # character.json chest: anchor speeds above this are cuts / pose snaps, not motion (units/s)
    KICK = None  # character.json chest: velocity of a kick (units/s)
    POKE = None  # character.json chest: velocity of a click on the chest (units/s)
    POKE_OTHER = None  # character.json chest: share the other side gets
    POKE_AREA = None  # character.json chest: click area, relative to the circle
    PRESS = None  # character.json chest: press spring: omega, damping, kick velocity (1/s), largest share
    WAKE = None  # character.json chest: s over which the jiggle fades in after the opening cutscene

    def __init__(self, skel):
        self.skel = skel
        self.bone = skel.find_bone(self.FRAME)
        self.camera = skel.find_bone(self.CAMERA)
        skel.set_to_setup()
        skel.update_world()
        self.rest_angle = self._spine_angle()
        rest = skel.vertices().astype(np.float64)
        self._refine(skel, rest)

        n = len(self.CENTERS)
        self.anchor_local = self.centers()
        self.offset = np.zeros((n, 2))               # the mass's displacement per breast (camera frame)
        self.velocity = np.zeros((n, 2))
        self.root = np.zeros((n, 2))                 # the root's (the mass hangs from it)
        self.root_v = np.zeros((n, 2))
        self.press = np.zeros(n)                     # flattening per breast (share of its size; - is pressed in)
        self.press_v = np.zeros(n)
        self.acc = np.zeros((n, 2))                  # smoothed anchor acceleration
        self.prev_pos = None
        self.prev_vel = np.zeros((n, 2))
        self.dt = 0.0
        # Asleep (stiff) through the opening cutscene: its pans, the first frames' pose snap and her settling into the
        # idle shook the springs, a "boing" in the first second and through the cutscene (the user's ask, 2026-12-12).
        # The body is still tracked meanwhile, so waking starts from a settled filter; then the springs' drive and the
        # displacement fade in over WAKE (smootherstep): no kick.
        self.awake = False
        self.wake_t = 0.0

    def centers(self):
        return [tuple(c) for c in self.CENTERS]

    # ---- load time

    def _tie(self, pos, feather):
        """How much each torso-local point is on the tie (0..1, feathered at its edges)."""
        x = np.array([r[0] for r in self.TIE], float)
        lo = np.interp(pos[:, 0], x, [r[1] for r in self.TIE])
        hi = np.interp(pos[:, 0], x, [r[2] for r in self.TIE])
        inside = np.minimum(pos[:, 1] - lo, hi - pos[:, 1])          # distance inside its edges
        along = np.minimum(pos[:, 0] - x[0], x[-1] - pos[:, 0])       # ...and its ends
        return _smoother(0.5 + np.minimum(inside, along) / feather)

    def _sternum(self, pos):
        """The tie's centre line at each point's height, and the taper toward it (STERNUM)."""
        x = np.array([r[0] for r in self.TIE], float)
        mid = np.interp(pos[:, 0], x, [(r[1] + r[2]) / 2 for r in self.TIE])
        low, flat, span = self.STERNUM
        return mid, low + (1 - low) * _smoother((np.abs(pos[:, 1] - mid) - flat) / span)

    def _disc(self, pos, c, r):
        rel = (pos - c) / r
        return rel, 1.0 - _smoother((np.sqrt((rel ** 2).sum(1)) - self.CORE) / (1.0 - self.CORE))

    def _field(self, pos):
        """Per breast: the share of the mass's and of the root's motion each torso-local point follows (no tie /
        rigid rules). The root's reach is what the mass's leaves (their sum stays <= 1: no seam between them)."""
        mass, root = [], []
        for c, rc in zip(self.CENTERS, self.ROOTS):
            rel, w = self._disc(pos, c, self.RADIUS)
            span = np.hypot(*np.subtract(c, rc))
            down = np.subtract(c, rc) / span if span > 0 else np.zeros(2)  # root -> mass: the way it hangs
            w *= np.clip(1.0 + self.HANG * (rel @ down), 1.0 - self.HANG, 1.0 + self.HANG)
            w = np.minimum(w, 1.0)
            mass.append(w)
            root.append(self._disc(pos, rc, self.ROOT_RADIUS)[1] * (1.0 - w))
        taper = self._sternum(pos)[1]
        return [w * taper for w in mass], [w * taper for w in root]

    def _refine(self, skel, rest):
        """Subdivides every triangle near the chest; dense vertices are barycentric mixes of originals."""
        bone_ids = [skel.find_bone(n).index for n in self.BONES if skel.find_bone(n)]
        # per original vertex: share of its skinning on the torso bones (0..1): arms and hair over the chest stay
        on_torso = np.isin(skel.inf_bone, bone_ids)
        torso_share = np.bincount(skel.inf_vertex, skel.inf_w * on_torso, skel.vertex_count)

        b = self.bone                                # rest positions in the torso's frame
        inv = np.linalg.inv(np.array([[b.a, b.b], [b.c, b.d]]))
        local = (rest - (b.world_x, b.world_y)) @ inv.T
        # everything that may move lies in this box, and nothing moves at its edge: triangles outside it are left
        # whole, and their edges shared with cut ones stay put (no cracks)
        tie = np.array(self.TIE, float)
        lo = np.minimum(np.minimum(np.min(self.CENTERS, axis=0) - self.RADIUS, np.min(self.ROOTS, axis=0) - self.ROOT_RADIUS),
                        (tie[:, 0].min(), tie[:, 1].min()))
        hi = np.maximum(np.maximum(np.max(self.CENTERS, axis=0) + self.RADIUS, np.max(self.ROOTS, axis=0) + self.ROOT_RADIUS),
                        (tie[:, 0].max(), tie[:, 2].max()))
        names = {id(s.attachment): s.data.name for s in skel.slots if s.attachment is not None}

        idx, wts, owner, self.triangles = [], [], [], {}
        base = skel.vertex_count
        count = 0
        for att, tris in skel.triangles.items():
            if tris is None:
                continue
            t = tris.reshape(-1, 3)
            p = local[t]                             # (T, 3, 2)
            near = (p.max(1) >= lo).all(1) & (p.min(1) <= hi).all(1) & (torso_share[t].max(1) > 0)
            near &= self._reached(p, tie)            # only where something moves: elsewhere the weights are 0, so
                                                     # the edges a cut triangle shares with a whole one stay put
            if names.get(id(att)) in self.RIGID and near.any():
                near[:] = True                       # a rigid part is cut whole: it moves as one piece
            if not near.any():
                continue
            # one subdivision level per mesh (shared edges must match: no cracks), fine enough for the
            # biggest chest triangle
            edges = np.linalg.norm(p - np.roll(p, 1, axis=1), axis=2)[near].max()
            bary, cells = self._template(int(min(self.MAX_SUBDIVIDE, max(2, math.ceil(edges / self.CELL)))))
            parts = []
            for k, tri in enumerate(t):
                if not near[k]:
                    parts.append(tri)
                    continue
                idx.append(np.broadcast_to(tri, (len(bary), 3)))
                wts.append(bary)
                owner.append(np.full(len(bary), id(att)))
                parts.append((cells + base + count).ravel())
                count += len(bary)
            self.triangles[att] = np.concatenate(parts).astype(np.int32)
        self.idx = np.concatenate(idx) if idx else np.zeros((0, 3), np.int64)
        self.wts = np.concatenate(wts) if wts else np.zeros((0, 3))
        owner = np.concatenate(owner) if owner else np.zeros(0, np.int64)
        self.uvs = np.einsum('mk,mkc->mc', self.wts, skel.uvs[self.idx]).astype(np.float32)
        self.pages = skel.pages[self.idx[:, 0]]

        pos = np.einsum('mk,mkc->mc', self.wts, local[self.idx])
        share = np.einsum('mk,mk->m', self.wts, torso_share[self.idx])
        mass, root = self._field(pos)
        # the tie moves as one piece across its width: like the sternum under its centre line at that height
        tie = self._tie(pos, self.TIE_FEATHER)
        mass_c, root_c = self._field(np.stack([pos[:, 0], self._sternum(pos)[0]], 1))
        self.weights = [((1 - tie) * w + tie * c) * share for w, c in zip(mass, mass_c)]
        self.root_weights = [((1 - tie) * w + tie * c) * share for w, c in zip(root, root_c)]
        # rigid attachments: every vertex takes the weights of the point it hangs from
        for att in self.triangles:
            pin = self.RIGID.get(names.get(id(att)))
            if pin is not None:
                sel = owner == id(att)
                at_m, at_r = self._field(np.array([pin], float))
                for w, a in zip(self.weights, at_m):
                    w[sel] = a[0] * share[sel]
                for w, a in zip(self.root_weights, at_r):
                    w[sel] = a[0] * share[sel]
        self.weights = [w[:, None] for w in self.weights]
        self.root_weights = [w[:, None] for w in self.root_weights]
        # per frame: displacement = W @ (each spring's world offset); W = [mass weights..., root weights...]
        self.W = np.concatenate(self.weights + self.root_weights, 1).astype(np.float32)
        self.Wm = np.concatenate(self.weights, 1).astype(np.float32)
        self.pivots = self.centers()                 # stretch / press about each breast's centre
        self.extra = len(self.idx)

    def _reached(self, p, tie):
        """Triangles (T, 3, 2), torso-local, that overlap a circle (mass or root) or the tie's box."""
        hit = np.zeros(len(p), bool)
        for c, r in [(c, self.RADIUS) for c in self.CENTERS] + [(c, self.ROOT_RADIUS) for c in self.ROOTS]:
            hit |= _tri_dist(p, np.asarray(c, float)) < r
        lo = (tie[:, 0].min(), tie[:, 1].min() - self.TIE_FEATHER)
        hi = (tie[:, 0].max(), tie[:, 2].max() + self.TIE_FEATHER)
        hit |= (p.max(1) >= lo).all(1) & (p.min(1) <= hi).all(1)
        return hit

    @staticmethod
    def _template(n):
        """Barycentric grid points and triangles that cut one triangle into n^2."""
        grid = [(i, j) for i in range(n + 1) for j in range(n + 1 - i)]
        index = {g: k for k, g in enumerate(grid)}
        bary = np.array([(1 - (i + j) / n, i / n, j / n) for i, j in grid])
        cells = []
        for i in range(n):
            for j in range(n - i):
                cells.append((index[i, j], index[i + 1, j], index[i, j + 1]))
                if i + j < n - 1:
                    cells.append((index[i + 1, j], index[i + 1, j + 1], index[i, j + 1]))
        return bary, np.array(cells, dtype=np.int64)

    # ---- every frame

    def step(self, dt, awake=True):
        """Called before the skeleton is posed; the springs integrate in pose(). awake=False: held stiff."""
        self.dt = dt
        self.awake = awake

    def live(self):
        """How much of the jiggle shows: 0 asleep, rising to 1 over WAKE after it wakes."""
        return float(_smoother(self.wake_t / self.WAKE)) if self.awake else 0.0

    def _camera(self):
        """Camera frame -> world linear map (2x2); identity if the rig has no camera bone."""
        c = self.camera
        return np.eye(2) if c is None else np.array([[c.a, c.b], [c.c, c.d]])

    def _to_camera(self, x, y):
        return (x, y) if self.camera is None else self.camera.world_to_local(x, y)

    def _spine_angle(self):
        """Direction of the torso bone's x axis (up the spine) in the camera frame (radians)."""
        v = np.linalg.solve(self._camera(), (self.bone.a, self.bone.c))
        return math.atan2(v[1], v[0])

    def _sag(self):
        """Rest offset from gravity: as the torso tilts by d, the hanging mass swings back toward vertical."""
        d = self._spine_angle() - self.rest_angle
        d = (d + math.pi) % (2 * math.pi) - math.pi
        return np.array([-self.SAG * math.sin(d), -self.SAG * (1 - math.cos(d))])

    def kick(self, x, y):
        """Gives the chest a push in world direction (x, y) (unit-ish)."""
        d = np.linalg.solve(self._camera(), (x, y))
        d *= math.hypot(x, y) / max(np.hypot(*d), 1e-9)          # direction only
        v = np.array([d[0] * self.SIDE_GAIN, d[1]]) * self.KICK * self.live()
        self.velocity += v
        self.root_v += v * self.ROOT_POKE

    def hit(self, x, y):
        """Which breast world (x, y) is on (0: her right / screen left, 1: her left), or None."""
        lx, ly = self.bone.world_to_local(x, y)
        best = None
        if self.HIT_CIRCLES:                         # the studio's own interaction area (it moves no physics)
            for cx, cy, r, side in self.HIT_CIRCLES:
                d = math.hypot(lx - cx, ly - cy) / max(r, 1e-6)
                if d < 1.0 and (best is None or d < best[1]):
                    best = (int(side), d)
            return None if best is None else best[0]
        for i, (c, rc) in enumerate(zip(self.CENTERS, self.ROOTS)):
            d = min(math.hypot(lx - c[0], ly - c[1]) / (self.RADIUS * self.HIT),
                    math.hypot(lx - rc[0], ly - rc[1]) / (self.ROOT_RADIUS * self.HIT))
            if d < 1.0 and (best is None or d < best[1]):
                best = (i, d)
        return None if best is None else best[0]

    def poke(self, x, y):
        """A click at world (x, y): if it's on the chest, that side is pressed in and bounces (down, a little away
        from the finger), the other side a bit. Returns whether it hit."""
        i = self.hit(x, y)
        if i is None:
            return False
        if self.live() <= 0.0:
            return True                              # asleep (the cutscene): a hit, but it stays still
        cx, cy = self.bone.local_to_world(*self.CENTERS[i])
        away = np.linalg.solve(self._camera(), (cx - x, cy - y))  # in the camera frame, like the springs
        away = away / max(np.hypot(*away), 1e-6)
        down = np.linalg.solve(self._camera(), (0.0, -1.0))
        down = down / max(np.hypot(*down), 1e-6)
        push = (down + 0.35 * away) * self.POKE * (self.SIDE_GAIN, 1.0)
        for k in range(len(self.velocity)):
            # replace the motion along the push (don't add: a spring already swinging up would eat it),
            # so every click bounces the same
            share = 1.0 if k == i else self.POKE_OTHER
            p = push * share
            n = p / max(np.hypot(*p), 1e-9)
            self.velocity[k] += p - n * min(self.velocity[k] @ n, np.hypot(*p))
            r = p * self.ROOT_POKE
            self.root_v[k] += r - n * min(self.root_v[k] @ n, np.hypot(*r))
            self.press_v[k] = min(self.press_v[k], -self.PRESS[2] * share)
        return True

    def pose(self, _skel):
        b, dt = self.bone, self.dt
        pos = np.array([self._to_camera(*b.local_to_world(*a)) for a in self.anchor_local])
        if dt <= 0:
            return
        if self.prev_pos is None:
            self.prev_pos = pos
            return
        vel = (pos - self.prev_pos) / dt
        self.prev_pos = pos
        if np.abs(vel).max() > self.TELEPORT:      # a cut: start over from here
            self.prev_vel[:] = 0
            self.acc[:] = 0
            return
        acc = (vel - self.prev_vel) / dt
        self.prev_vel = vel
        self.acc += (acc - self.acc) * (1 - math.exp(-dt / self.ACC_SMOOTH))
        if not self.awake:                           # held stiff: nothing builds up
            for a in (self.offset, self.velocity, self.root, self.root_v, self.press, self.press_v):
                a[:] = 0
            self.wake_t = 0.0
            return
        self.wake_t = min(self.WAKE, self.wake_t + dt)
        live = self.live()
        drive = -self.GAIN * self.acc * (self.SIDE_GAIN, 1.0) * live   # inertia: the mass lags behind the body
        w = np.array([self.OMEGA * self.SIDEWAYS, self.OMEGA])
        cap = self.DRIVE_SAG * w * w                 # soft cap: big body moves bounce, they don't drag it along
        drive = cap * np.tanh(drive / cap)
        steps = max(1, math.ceil(dt * 240))
        h = dt / steps
        eq = self._sag()
        up = math.sqrt(self.UP_STIFF)
        pw, pz = self.PRESS[0], self.PRESS[1]
        wr = w * self.ROOT_STIFF
        for _ in range(steps):                       # semi-implicit Euler
            # the root: a stiff spring on the chest wall
            kr = np.tile(wr, (len(self.root), 1))
            ar = -kr * kr * (self.root - eq) - 2 * self.DAMPING * kr * self.root_v + drive
            self.root_v += ar * h
            self.root += self.root_v * h
            # the mass hangs from it: its spring pulls toward where the root has gone
            k = np.tile(w, (len(self.offset), 1))
            k[:, 1] *= np.where(self.offset[:, 1] > self.root[:, 1] + eq[1], up, 1.0)   # stiffer while lifted
            a = -k * k * (self.offset - self.root - eq) - 2 * self.DAMPING * k * (self.velocity - self.root_v) + drive
            a -= self.COUPLE * k * k * (self.offset - self.offset[::-1])   # the vest ties both sides together
            self.velocity += a * h
            self.offset += self.velocity * h
            self.press_v += (-pw * pw * self.press - 2 * pz * pw * self.press_v) * h
            self.press += self.press_v * h
        limit = self.PRESS[3]
        self.press = limit * np.tanh(self.press / limit)
        for off, vel in ((self.offset, self.velocity), (self.root, self.root_v)):
            for i in range(len(off)):                # soft limit
                length = np.hypot(*off[i])
                if length > self.MAX * 0.6:
                    lim = self.MAX * (0.6 + 0.4 * math.tanh((length - self.MAX * 0.6) / (self.MAX * 0.4)))
                    off[i] *= lim / length
                    radial = vel[i] @ off[i] / max(length, 1e-9)
                    if radial > 0:
                        vel[i] -= 0.5 * radial * off[i] / length

    def apply(self, verts):
        """Skinned vertices (n, 2) -> the renderer's vertex array with the dense chest vertices appended."""
        v = verts.astype(np.float32, copy=False)
        w = self.wts
        base = w[:, :1] * v[self.idx[:, 0]] + w[:, 1:2] * v[self.idx[:, 1]] + w[:, 2:] * v[self.idx[:, 2]]
        cam = self._camera()
        inv = np.linalg.inv(cam)
        live = self.live()
        moves = live * np.concatenate([self.offset, self.root]) @ cam.T     # camera frame -> world: zooms with the shot
        dense = base + self.W @ moves.astype(np.float32)
        for i, (off, press, pivot) in enumerate(zip(self.offset, self.press, self.pivots)):
            # keep the volume: tall and narrow while hanging low, short and wide while lifted; a press flattens
            s = 1.0 + self.SQUASH * max(-1.0, min(1.0, -off[1] / self.MAX))
            S = live * ((1.0 + press) * (cam @ np.diag((1.0 / s, s)) @ inv) - np.eye(2))
            p = np.asarray(self.bone.local_to_world(*pivot), np.float32)
            dense += self.Wm[:, i:i + 1] * ((base - p) @ S.T.astype(np.float32))
        return np.concatenate([verts, dense.astype(np.float32, copy=False)])
