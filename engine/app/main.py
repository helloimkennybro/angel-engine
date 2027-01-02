#!/usr/bin/env python3
"""
Yuuka's memorial lobby (Spine 4.2 rig) in an arcade window, with quiet looping music: a desktop assistant.

  UI (src/ui.py)  ☰ conversation (top left), ⚙ settings (top right), chat box + mic + send (bottom)
  Enter           send what you typed (she speaks it until the LLM brain exists)
  hover           she looks at the cursor
  click on head   head pat (hold; move to stroke): the hair above her eyes
  click on chest  poke (bounce); keep touching and she says something (touch.py, touch_lines.py)
  scroll          zoom            right-drag   pan
  T               (not while typing) a generated test line (Japanese TTS with [emotion] tags; neutral lines in between)
  B               background on / off
  Esc             leave the chat box / close a panel / quit

Usage:  python3 src/main.py [--no-voice]
        python3 src/main.py --shot images/01.png [--time 3] [--look x,y]   render one frame offscreen and exit
"""

import json
import logging
import math
import os
import threading
import queue
import signal
import subprocess
import sys
import time

import arcade
import arcade.gl
import numpy as np
import pyglet
from PIL import Image

from engine import eco, pack, paths
from engine.app import pick
from engine.rig import custom_anim
from engine.app import timeline
from engine.llm.service import (LLMService, persona_prompt, few_shot, sanitize_emotion_tags,
                                character_reply_guard, parse_bilingual_line)
from engine.app import platform_window
from engine.app.ui import char_name
from engine.app.lecture import LOOP_STOP, FirstSentence, LineStream, lecture_style, repeats, texting_style, trim_capped
from engine.llm import translator
from engine.llm.service import prebuild as prebuild_brain

log = logging.getLogger(__name__)
from engine.app.audio import Audio
from engine.app.ui import AssistantUI, PALETTE, TAG, slider_value, strip_tags
from engine.behavior import controller
from engine.behavior.controller import AnimationController
from engine.behavior import touch
from engine.behavior.touch import Touch, feel_of
from engine.rig import spine
from engine.rig import jiggle
from engine.rig.jiggle import ChestJiggle

VOICE_DIR = paths.VOICE
BRAND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', 'assets', 'brand'))

# Generated test lines: text with per-sentence [emotion intensity] tags (voice and face follow each sentence;
# untagged = neutral), its kana reading for lip-sync (no tags needed).
TEST_LINES = None  # character.json app



STAGE_KEYS = ('ROOM', 'CENTER', 'START_ZOOM', 'BACKGROUND', 'BACKDROP', 'ASPECT')
_STAGE_DEFAULTS = {}


def tune_gc():
    """Everything built so far (rigs, textures, UI) is moved out of the collector's sight and the young generation is collected far less
    often: a collection that walks the whole model's arrays was a 20-40 ms hitch in the middle of a pat."""
    import gc
    gc.collect()
    gc.freeze()
    gc.set_threshold(30000, 20, 100)


def reset_stage():
    """Put the framing values back to the engine's own before a character's stage is applied: a value the previous character set (Camellia's
    START_ZOOM 2.0, her backdrop) must not stay behind when the next one does not name it."""
    if not _STAGE_DEFAULTS:
        _STAGE_DEFAULTS.update({k: getattr(Viewer, k) for k in STAGE_KEYS if hasattr(Viewer, k)})
    for k, v in _STAGE_DEFAULTS.items():
        setattr(Viewer, k, v)


def configure(character):
    """Hand every part of the engine the character's values (character.json): controller, expression, eyes,
    lip-sync, chest, framing, gaze, pat area, test lines."""
    reset_stage()
    if rig_family(character) != 'spine':             # a Live2D character: its own behaviour (engine/rig/vtuber.py)
        touch.configure(character)
        pack.configure(sys.modules[__name__], character.get('app'))
        pack.configure(Viewer, character.get('stage'))
        return
    controller.configure(character)
    touch.configure(character)
    jiggle.configure(character)
    pack.configure(sys.modules[__name__], character.get('app'))
    pack.configure(Model, character.get('model'))
    pack.configure(Viewer, character.get('stage'))


def rig_family(character):
    """'spine' or 'cubism': which actor runs this character's rig (the registry in engine/rig/formats.py)."""
    from engine.rig import formats
    rig = character.cfg.get('rig') if hasattr(character, 'cfg') else character.get('rig')
    return formats.family(rig if isinstance(rig, dict) else {})


def is_cubism(character):
    return rig_family(character) == 'cubism'


def make_model(ctx):
    """The character's actor: a Spine-family rig (Model: Spine 3.6-4.2, DragonBones), or a Live2D Cubism one (rig/vtuber.py)."""
    from engine.rig import formats
    fam = rig_family(pack.current())
    if fam == 'spine':
        return Model(ctx)
    return formats.actor_class(fam)(ctx)


VERTEX = """
#version 330
uniform vec4 u_view;        // scale x, scale y, offset x, offset y: skeleton units -> NDC
in vec2 in_pos;
in vec2 in_uv;
in float in_page;
in vec4 in_color;
out vec2 v_uv;
out float v_page;
out vec4 v_color;
void main() {
    gl_Position = vec4(in_pos * u_view.xy + u_view.zw, 0.0, 1.0);
    v_uv = in_uv;
    v_page = in_page;
    v_color = in_color;
}
"""

FRAGMENT = """
#version 330
uniform sampler2D u_page0;
uniform sampler2D u_page1;
in vec2 v_uv;
in float v_page;
in vec4 v_color;
out vec4 f_color;
void main() {
    vec4 t = v_page < 0.5 ? texture(u_page0, v_uv) : texture(u_page1, v_uv);   // premultiplied
    f_color = t * vec4(v_color.rgb * v_color.a, v_color.a);
}
"""


def _hull(p):
    """Convex hull of 2-D points, counter-clockwise (monotone chain)."""
    p = sorted(set(map(tuple, np.asarray(p, float).round(3))))
    if len(p) < 3:
        return np.array(p)
    cross = lambda o, a, b: (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lo, hi = [], []
    for q in p:
        while len(lo) >= 2 and cross(lo[-2], lo[-1], q) <= 0:
            lo.pop()
        lo.append(q)
    for q in reversed(p):
        while len(hi) >= 2 and cross(hi[-2], hi[-1], q) <= 0:
            hi.pop()
        hi.append(q)
    return np.array(lo[:-1] + hi[:-1])


def _inside(hulls, pts):
    """Which points lie inside at least one of the convex hulls."""
    ok = np.zeros(len(pts), bool)
    for h in hulls:
        a, b = h, np.roll(h, -1, axis=0)
        c = ((b[:, 0] - a[:, 0])[None] * (pts[:, 1:2] - a[:, 1][None])
             - (b[:, 1] - a[:, 1])[None] * (pts[:, 0:1] - a[:, 0][None]))
        ok |= (c >= -1e-6).all(1)
    return ok


class Model:
    """Skeleton, animation state and the GPU buffers that draw it."""
    kind = 'spine'

    BG_SLOTS = None  # character.json model: slot name prefixes of the room behind her
    BG_MESHES = None  # character.json model: the room's art meshes (its outline frames the intro)
    EYE_KEY = None  # character.json model: the rig's gaze control bone (her eyes and head follow it)
    PAT_HAIR = None  # character.json model: pat area: mesh slots named with the first, not the second, under the third bone

    def __init__(self, ctx):
        self.ctx = ctx
        rig = pack.current().get('rig')
        atlas = pack.current().path(rig['atlas'])
        pages, regions = spine.load_atlas(atlas)
        self.data = spine.SkeletonData(pack.current().path(rig['skeleton']))
        custom_anim.register_shipped(self.data, pack.current().path('clips'))   # its shipped clips (posture adjustments ...)
        custom_anim.register(self.data, pack.current().path('animations'))   # the character's own animations (data files)
        self.skel = spine.Skeleton(self.data, regions)
        self.state = spine.AnimationState(self.skel)
        self.show_bg = True
        self.custom_bg = False                       # the user's own picture replaces her room
        self.bg = {s.index for s in self.skel.slots if s.data.name.startswith(self.BG_SLOTS)}

        self.textures = []
        for page in pages:
            img = np.asarray(Image.open(os.path.join(os.path.dirname(atlas), page)).convert('RGBA')).astype(np.float32)
            img[..., :3] *= img[..., 3:] / 255.0     # premultiply: no dark fringes when filtering
            tex = ctx.texture(img.shape[1::-1], components=4, data=img.astype(np.uint8).tobytes(),
                              filter=(ctx.LINEAR_MIPMAP_LINEAR, ctx.LINEAR))
            tex.build_mipmaps()
            self.textures.append(tex)

        sk = self.skel
        self.jiggle = ChestJiggle(sk) if jiggle.ACTIVE else jiggle.NoChest(sk)   # (chest physics: adult characters only)
        sk.post_pose.append(self.jiggle.pose)
        self.triangles = {**sk.triangles, **self.jiggle.triangles}

        self.program = ctx.program(vertex_shader=VERTEX, fragment_shader=FRAGMENT)
        self.program['u_page0'] = 0
        self.program['u_page1'] = 1
        n = sk.vertex_count + self.jiggle.extra
        uvs = np.concatenate([sk.uvs, self.jiggle.uvs])
        pages = np.concatenate([sk.pages, self.jiggle.pages])
        static = np.concatenate([uvs, pages[:, None]], axis=1).astype(np.float32)
        self.vbo_static = ctx.buffer(data=static.tobytes())
        self.vbo_pos = ctx.buffer(reserve=n * 8, usage='stream')
        self.vbo_color = ctx.buffer(reserve=n * 16, usage='stream')
        max_index = sum(len(t) for t in self.triangles.values() if t is not None)
        self.ibo = ctx.buffer(reserve=max_index * 4, usage='stream')
        self.geometry = ctx.geometry(
            [arcade.gl.BufferDescription(self.vbo_pos, '2f', ['in_pos']),
             arcade.gl.BufferDescription(self.vbo_static, '2f 1f', ['in_uv', 'in_page']),
             arcade.gl.BufferDescription(self.vbo_color, '4f', ['in_color'])],
            index_buffer=self.ibo, index_element_size=4, mode=ctx.TRIANGLES)
        self.colors = np.ones((n, 4), dtype=np.float32)
        self.blend = {0: (ctx.ONE, ctx.ONE_MINUS_SRC_ALPHA),      # normal (premultiplied)
                      1: (ctx.ONE, ctx.ONE),                      # additive
                      2: (ctx.DST_COLOR, ctx.ONE_MINUS_SRC_ALPHA),  # multiply
                      3: (ctx.ONE, ctx.ONE_MINUS_SRC_COLOR)}      # screen

        self.look_offset = np.zeros(2)               # eased Touch_Eye_Key offset (world units)
        self.look_vel = np.zeros(2)                  # its velocity (world units / s)
        self.look_want = np.zeros(2)                 # the offset the gaze is heading for (the eyes lead toward it)
        J = pack.current().get('joints')
        self.eye_key = sk.find_bone(self.EYE_KEY)
        self.irises = [sk.find_bone(J['iris_bone'][S]) for S in ('L', 'R')]
        self.aim = 0.0                               # 0..1: how much the look key alone aims the irises
        self.head = sk.find_bone(J['face_frame_bone'])
        self.pat_area = self._pat_area()             # hull of the hair above her eyes, in Head_Rot's frame

        self.ctrl = AnimationController(self)        # behavior, face features, gaze target
        self.state.on_complete = self.ctrl.on_complete
        A = pack.current().get('animations')
        self.state.set(0, A['intro'], loop=False, mix=0)
        self.state.add(0, A['idle'], loop=True, mix=0.3)
        timeline.mark('rig/skeleton loaded')

    # ---- interaction

    LOOK_RADIUS = None  # character.json model: how far the look target may move from rest (skeleton units)
    LOOK_REACH = None  # character.json model: cursor distance from her face that gets ~3/4 of LOOK_RADIUS
    LOOK_UP = None  # character.json model: vertical range relative to sideways
    LOOK_DOWN = None  # character.json model
    # Gaze follows its target on a critically damped spring: it eases in and settles like the authored head moves
    # (curve 0.25,0,0.75,1). The old exponential ease (6/s) started every glance at full speed in one frame
    # (Head_Back 0.7-0.95 px/frame^2, above the presets' p99 0.54). Same arrival: 90% in 0.39 s (was 0.38 s).
    LOOK_OMEGA = None  # character.json model: rad/s
    AIM_EASE = None  # character.json model: 1/s, irises easing to / from their animated pose
    RETARGET_JUMP = 110.0    # units: a target that moves farther than this between two frames is a retarget, not the pointer gliding
    RETARGET_SOFT = 0.5      # the look spring runs at this fraction of its speed right after a retarget, back to full over RETARGET_TIME
    RETARGET_TIME = 0.8
    IRIS_SMOOTH = 16.0   # 1/s: the irises (and the look key) cannot jump when a look animation starts or ends: an authored offset of 30 units arrived in one frame
    KEY_SMOOTH = 18.0

    def enter_idle(self):
        """No cutscene: she is simply there (the Studio, 'skip the opening')."""
        self.state.set(0, pack.current().get('animations')['idle'], loop=True, mix=0)

    pose_hook = None                                 # the Studio's Pose tab: sets the bones itself (no animation plays)

    def update(self, dt):
        if self.pose_hook is not None:
            self.skel.set_to_setup()
            self.pose_hook(self.skel)
            self.skel.update_world()
            return
        ctrl = self.ctrl
        ctrl.drain()                                 # worker commands, applied here on the main thread
        ctrl.update(dt)
        self.state.update(dt)
        self.state.apply()                           # (resets to the setup pose first)
        target = ctrl.gaze_target()
        # The animations' own iris offsets (Look_01_M holds both at (5.8, 18), about 9 units to her left; the
        # talk and intro poses glance aside) add to the look key and aimed her eyes beside the cursor. While a
        # target drives the key, ease the irises to setup so the key aims them (the expression's eye lead and
        # micro-saccades are added after, in apply_overrides).
        self.aim += ((target is not None) - self.aim) * (1 - math.exp(-dt * self.AIM_EASE))
        for b in self.irises:
            b.x += (b.data.x - b.x) * self.aim
            b.y += (b.data.y - b.y) * self.aim
        ctrl.apply_overrides()                       # face features, blink, mouth, overlays
        sm = getattr(self, '_iris_prev', None)       # whatever put the irises somewhere new (a look animation starting or ending, an expression's eye lead)
        ks = 1 - math.exp(-dt * float(getattr(self, 'IRIS_SMOOTH', 16.0)))    # can not teleport them: the move is spread over a few frames
        if sm is not None:
            for n, b in enumerate(self.irises):
                b.x = sm[n][0] + (b.x - sm[n][0]) * ks
                b.y = sm[n][1] + (b.y - sm[n][1]) * ks
        self._iris_prev = [(b.x, b.y) for b in self.irises]
        kp = getattr(self, '_key_prev', None)        # the look key's own animated position, the same: the look spring below is added on top, unfiltered
        if kp is not None:
            kk = 1 - math.exp(-dt * float(getattr(self, 'KEY_SMOOTH', 18.0)))
            self.eye_key.x = kp[0] + (self.eye_key.x - kp[0]) * kk
            self.eye_key.y = kp[1] + (self.eye_key.y - kp[1]) * kk
        self._key_prev = (self.eye_key.x, self.eye_key.y)
        # Gaze: move the rig's own look target toward the controller's target (the face, hair and eyes
        # follow it through the transform constraints). Converted with last frame's parent matrix.
        want = np.zeros(2)
        if target is not None:
            want = np.asarray(target) - self.gaze_rest()
            dist = np.hypot(*want)
            if dist > 0:
                want *= self.LOOK_RADIUS * math.tanh(dist / self.LOOK_REACH) / dist
                want[1] *= self.LOOK_UP if want[1] > 0 else self.LOOK_DOWN
        prev = self.look_want
        if np.hypot(*(want - prev)) > self.RETARGET_JUMP:          # a discrete retarget (talking starts or ends, a glance ends, the pointer is picked up again):
            self._retarget_t = 0.0                                 # ease the spring in for a moment so the eyes do not snap there
        self._retarget_t = min(getattr(self, '_retarget_t', 9.0) + dt, 9.0)
        soft = self.RETARGET_SOFT + (1.0 - self.RETARGET_SOFT) * min(1.0, self._retarget_t / self.RETARGET_TIME)
        self.look_want = want
        e, v, w = self.look_offset - want, self.look_vel, self.LOOK_OMEGA * soft   # exact spring step, any dt
        k = math.exp(-w * dt)
        j = (v + w * e) * dt
        self.look_vel = (v - w * j) * k
        self.look_offset = want + (e + j) * k
        p = self.eye_key.parent
        det = p.a * p.d - p.b * p.c
        ox, oy = self.look_offset
        self.eye_key.x += (ox * p.d - oy * p.b) / det
        self.eye_key.y += (oy * p.a - ox * p.c) / det
        self.jiggle.step(dt, awake=not self.ctrl.intro)   # stiff through the opening cutscene, then fades in
        self.skel.update_world()

    def gaze_rest(self):
        """Where the look target sits with no gaze offset (world units)."""
        k = self.eye_key
        return np.array(k.parent.local_to_world(k.data.x, k.data.y))

    def gaze_settled(self):
        return np.hypot(*self.look_offset) < 4.0

    PAT_MARGIN = None  # character.json model: the pat area reaches this far past the hair's outline (units)
    PAT_ABOVE_EYES = None  # character.json model: ...and starts this far above the eyes: the face itself is not a pat

    def _pat_area(self):
        """The head-pat area: the convex hull of the hair above her eyes (no twintails, clips or halo), in the head
        bone's frame so it follows the head (images/19e). Measured on the setup pose."""
        sk, h = self.skel, self.head
        sk.set_to_setup()
        sk.update_world()
        local = lambda b: np.array(h.world_to_local(b.world_x, b.world_y))
        J = pack.current().get('joints')
        e0, e1 = (local(sk.find_bone(J['iris_bone'][S])) for S in ('L', 'R'))
        along = (e1 - e0) / np.linalg.norm(e1 - e0)
        up = np.array([-along[1], along[0]])
        if (local(sk.find_bone(J['mouth_bones'][0])) - e0) @ up > 0:
            up = -up                                 # away from the mouth
        verts, pts = sk.vertices(), []
        for s in sk.slots:
            name = s.data.name.lower()
            hair, skip, under = self.PAT_HAIR
            if s.attachment is None or s.attachment.kind != 'mesh' or hair not in name or skip in name:
                continue
            b = s.bone
            while b is not None and b.data.name != under:
                b = b.parent
            if b is None:
                continue
            first, n = sk.ranges[s.attachment][:2]
            p = np.array([h.world_to_local(*v) for v in verts[first:first + n]])
            pts.append(p[(p - e0) @ up > self.PAT_ABOVE_EYES])
        hull = _hull(np.concatenate(pts))
        c = hull.mean(0)                             # grow it a little: a forgiving target
        d = hull - c
        return c + d * (1 + self.PAT_MARGIN / np.maximum(np.hypot(d[:, 0], d[:, 1]), 1e-6))[:, None]

    def on_head(self, x, y):
        return bool(_inside([self.pat_area], np.array([self.head.world_to_local(x, y)]))[0])

    def region_at(self, x, y):
        """The user's own touch area (character.json "regions", drawn in the Studio) at skeleton (x, y), or None.
        Each is a circle in a bone's frame: {id, name, bone, x, y, r, emotion, intensity, clip, lines}."""
        for r in reversed(pack.current().cfg.get('regions') or ()):
            bone = self.skel.find_bone(r.get('bone') or 'Torso2')
            if bone is None:
                continue
            lx, ly = bone.world_to_local(x, y)
            if math.hypot(lx - r['x'], ly - r['y']) < r['r']:
                return r
        return None

    def touch_region(self, x, y):
        """'head' (the hair above her eyes), 'chest' (the jiggle circles) or None, at skeleton (x, y)."""
        if self.on_head(x, y):
            return 'head'
        if 'chest' in (touch.PLACES or ()) and self.jiggle.hit(x, y) is not None:       # (the jiggle itself keeps running either way)
            return 'chest'
        return None

    def bg_outlines(self):
        """Outlines (convex hulls, counter-clockwise) of BG_01 + BG_02 as the intro moves them: where there is art.
        (The old inscribed box took the innermost vertex on each side; these meshes have interior vertices, so the
        box came out ~1970 units wide instead of ~3170 and the intro was zoomed 1.6x onto her face.)"""
        sk = self.skel
        verts = self.jiggle.apply(sk.vertices())
        hulls = []
        for i in self.bg:
            slot = sk.slots[i]
            att = slot.attachment
            if att is not None and att.kind == 'mesh' and slot.data.name in self.BG_MESHES:
                first, n = sk.ranges[att][:2]
                hulls.append(_hull(verts[first:first + n]))
        return hulls if len(hulls) == len(self.BG_MESHES) else None

    # ---- drawing

    def draw(self, view):
        sk, ctx = self.skel, self.ctx
        self.vbo_pos.write(self.jiggle.apply(sk.vertices()).tobytes())
        colors, segments, parts = self.colors, [], []
        count = 0
        for i in sk.draw_order:
            slot = sk.slots[i]
            att = slot.attachment
            if att is None or att.kind not in ('mesh', 'region') or (i in self.bg and (not self.show_bg or self.custom_bg)):
                continue
            c = slot.color
            if c[3] <= 0:
                continue
            tris = self.triangles[att]
            first, n = sk.ranges[att][:2]
            ac = att.color
            colors[first:first + n] = (c[0] * ac[0], c[1] * ac[1], c[2] * ac[2], c[3] * ac[3])
            blend = slot.data.blend
            if not segments or segments[-1][0] != blend:
                segments.append([blend, count, 0])
            segments[-1][2] += len(tris)
            parts.append(tris)
            count += len(tris)
        if not parts:
            return
        colors[sk.vertex_count:] = colors[self.jiggle.idx[:, 0]]   # dense chest vertices
        self.vbo_color.write(colors.tobytes())
        self.ibo.write(np.concatenate(parts).astype(np.int32).tobytes())
        self.program['u_view'] = view
        for k, tex in enumerate(self.textures):
            tex.use(k)
        ctx.enable(ctx.BLEND)
        for blend, first, n in segments:
            ctx.blend_func = self.blend[blend]
            self.geometry.render(self.program, first=first, vertices=n)


def _saved_setting(key, default=None):
    """A value from data/settings.json, read before the window exists (some settings decide how it is created)."""
    try:
        with open(os.path.join(paths.DATA, 'settings.json'), encoding='utf-8') as f:
            return json.load(f).get(key, default)
    except (OSError, ValueError, AttributeError):
        return default


class Viewer(arcade.Window):
    ROOM = None  # character.json stage: the background's extent (skeleton units): x0, y0, x1, y1
    CENTER = None  # character.json stage: default view center: her, from the pen hand up
    MAX_ZOOM = 4.0
    START_ZOOM = 1.0  # character.json stage: the zoom she is framed at (a Live2D character is usually framed closer)
    BACKGROUND = None  # character.json stage: canvas colour behind a character without a room ("#rrggbb")
    BACKDROP = None    # character.json stage: a sleek procedural backdrop (gradient, glow, bokeh) for such a character; see engine/app/backdrop.py
    TOUCH_STALE = 8.0                                # a touch line not started this long after it was asked for, with
                                                     # no touch for as long, is dropped (s): it would come out of nowhere.
                                                     # (5 s from the ask alone dropped every spam line: the voice queues
                                                     # them behind what it is making, the greeting at start-up)
    in_app_studio = False                            # the Studio is open inside this window (enter_studio)
    inset = (0, 0)                                   # (right, top) px of the window the view leaves free (Studio)
    OVERSCAN = 1.004                                 # the art's outermost pixel column is half-covered (blends white)
    FPS = 100                                        # steady frame rate
    WAKE_EARLY = 0.002                               # the event loop wakes ~1 ms late: wake early, sleep the rest

    MSAA = int(os.environ.get('ANGEL_MSAA') or (4 if _saved_setting('smooth_edges') else 0))   # edge smoothing samples; off by default: her sprites smooth their own edges (same look at 0/2/4) and 4 samples cost ~145 MB of video memory

    def __init__(self, visible=True):
        configure(pack.current())                    # the character's values, before anything uses them
        if '--no-llm-autoload' not in sys.argv:
            translator.preimport()                   # MLX / transformers imported now, before the window: not on a loader thread during the opening
            prebuild_brain()                   # and the brain's model object + tokenizer, the Python-heavy part of loading
        # No vsync: on the 120 Hz display every missed refresh doubled a frame (17-24 ms hitches), and 100 fps
        # can't lock to 120 Hz. Frames are paced on fixed deadlines instead (pace).
        super().__init__(1280, 720, f"Angel Engine — {pack.current().cfg['full_name']}",
                         resizable=True, vsync=False, samples=self.MSAA,
                         antialiasing=self.MSAA > 0, visible=visible, update_rate=1 / self.FPS, draw_rate=1 / self.FPS)
        timeline.mark('arcade window created')
        self.set_icon(pyglet.image.load(os.path.join(BRAND_DIR, 'icon_64.png')))
        self.window_kind = platform_window.setup(self, self.ASPECT, self.MIN_SIZE)   # mac / windows / fallback
        self.background_color = PALETTE['canvas']
        if visible:
            # Paint the bare canvas now: the first real frame is a rig load away, and until then macOS shows the
            # new window unpainted (white). The GL context and viewport are already current after the window.
            try:
                self._sync_viewport()
                self.clear()
                self.flip()
            except Exception:
                pass
        self._first_frame = False
        # arcade's pyglet interval reschedules from each (late) wake-up, so 10 ms frames drifted to ~11 ms.
        pyglet.clock.unschedule(self._dispatch_frame)
        self.deadline = self.last_frame = time.perf_counter()
        pyglet.clock.schedule_once(self.pace, 0)
        self.model = make_model(self.ctx)
        self._stage_background()
        self.studio = '--studio' in sys.argv         # the editor (engine/app/studio.py): alone, or inside this window (enter_studio)
        self.audio = Audio() if visible and not self.studio else None    # music, and her generated speech
        self.ctrl = self.model.ctrl
        self.ctrl.audio = self.audio
        self.voice = None
        self._voice_allowed = visible and '--no-voice' not in sys.argv
        self.start_voice()
        self.test_line = 0
        # The Python-heavy parts of loading (imports, model objects, tokenizers) were done before the window (prebuild), so the loader threads
        # that start now only map, warm and read in the prompt in small GPU steps: the opening does not stutter.
        self._load_models_pending = False
        self.llm = LLMService(auto_load='--no-llm-autoload' not in sys.argv)
        if '--no-llm-autoload' not in sys.argv:
            translator.warm()
        self._subtitles = {}                         # Japanese line -> its English (what the translator returned), for a card that shows later
        self._chat_buffer = ''
        self._chat_response = ''
        self._chat_tokens = 0
        self._chat_queue = []
        self._active_chat = None
        self._chat_face = None
        self._voice_chat_rid = None
        self._lecture = None                         # lecture mode: the reply being spoken as it is written (see _lecture_*)
        self._subs_later = []                        # subtitles held until she has spoken (voice on the processor: see _ask_subtitles_soon)
        self._lecture_log = {'rid': None, 'lines': []}
        if self.voice is not None:
            self.voice.on_chunk_play = self._on_chunk_play
        self.llm.gate = self._lecture_gate
        self.touch = Touch(self.model, self.ctrl, say=self.touch_line, cancel=self.touch_cancel, pending=self._voice_holds,
                           process=visible)          # its logic in its own process (touch_worker.py)
        self.touch_waiting = None                    # (rid, text, asked, held): a touch line not playing yet (held: last seen in her voice)
        from engine.app.perf_report import PerfReport
        self.perf = PerfReport(self)                 # data/performance.txt: frame times and which chip draws the window
        self._frame_dt, self._frame_t0 = 0.0, time.perf_counter()
        self.focus = list(self.CENTER)
        self.zoom = self.START_ZOOM
        self.background_color = PALETTE['canvas']
        self.heard = queue.Queue()                   # microphone transcripts from the voice relay thread
        self.bg_tex = None                           # the user's own background picture (Settings > Scene)
        if self.studio and visible:
            from engine.app.studio import StudioUI
            self.ui = StudioUI(self)
            self.model.enter_idle()                                                                # no cutscene: she is
            self.model.ctrl.end_intro()                                                            # there to be edited
        else:
            self.ui = AssistantUI(self, on_send=self.send, on_mic=self.mic_heard, on_setting=self.setting) if visible else None
        self.apply_persona()
        self.overrides_seen = self._override_stamp()
        self.overrides_check = 0.0
        self._shut_down = False
        if self.ui:
            for key in ('background', 'music', 'voice'):          # saved settings
                self.setting(key, self.ui.settings[key])
            if self.ui.settings.get('bg_image'):
                self.setting('bg_image', self.ui.settings['bg_image'])
            self.apply_music()
            for key in ('frame_rate', 'zoom_max', 'glass', 'skip_intro'):      # Settings > Advanced
                self.setting(key, self.ui.settings[key])
            self.apply_eco(first=True)

    def apply_eco(self, first=False):
        """Eco mode (Settings > Advanced; Auto turns it on for a budget computer): the cheaper settings everywhere, or back to normal."""
        if self.ui is None:
            return
        on = eco.active(self.ui.settings)
        self.eco_on = on
        translator._T.ECO = on
        if getattr(self, 'llm', None) is not None:
            self.llm.eco = on
        self.setting('frame_rate', self.ui.settings['frame_rate'])
        self.setting('glass', self.ui.settings['glass'])
        if first and on and eco.mode(self.ui.settings) == 'auto' and not self.ui.settings.get('eco_told'):
            self.ui.settings['eco_told'] = True
            self.ui._save('settings.json', self.ui.settings)
            self.ui.toast('Eco mode is on for this computer (' + ', '.join(eco.budget_reasons()) + '). Change it in Settings > Advanced.')

    def _stage_background(self):
        """A character with no room of its own (a Live2D model) stands on the colour its stage names."""
        c = self.BACKGROUND
        if c and getattr(self.model, 'kind', 'spine') != 'spine':
            self.background_color = tuple(int(c.lstrip('#')[i:i + 2], 16) for i in (0, 2, 4)) + (255,)
        if getattr(self.model, 'kind', 'spine') != 'spine' and (self.BACKDROP or c):
            if getattr(self, 'backdrop', None) is None:
                from engine.app.backdrop import Backdrop
                self.backdrop = Backdrop(self.ctx)
            self.backdrop.configure(self.BACKDROP, c)
        elif getattr(self, 'backdrop', None) is not None:
            self.backdrop.cfg = None

    def frame_view(self, size=None):
        """u_view for the window: the room fills it (cover), at the current zoom and center. During the intro the
        animation moves the background: zoom in only as far as needed to keep the view on the painted art."""
        w, h = size or self.get_size()
        ir, it = (0, 0) if size else self.inset      # the Studio's panel / tab strip take part of the window
        vw, vh = w - ir, h - it
        x0, y0, x1, y1 = self.ROOM
        s = max(vw / (x1 - x0), vh / (y1 - y0)) * self.zoom * self.OVERSCAN
        hw, hh = vw / s / 2, vh / s / 2              # keep the view inside the room
        cx = min(max(self.focus[0], x0 + hw), x1 - hw)
        cy = min(max(self.focus[1], y0 + hh), y1 - hh)
        self.focus = [cx, cy]
        intro = getattr(self, 'model', None) is not None and self.model.ctrl.intro
        hulls = self.model.bg_outlines() if intro else None
        if hulls is not None:
            s = self._fit_art(hulls, cx, cy, s, vw, vh)
        return (2 * s / w, 2 * s / h, -cx * 2 * s / w - ir / w, -cy * 2 * s / h - it / h)

    @staticmethod
    def _fit_art(hulls, cx, cy, s, w, h):
        """Smallest scale >= s at which the view (centred at cx, cy) lies on the art (window edge points checked)."""
        u = np.linspace(-1, 1, 9)
        edge = np.concatenate([np.stack([u, np.full(9, -1.0)], 1), np.stack([u, np.full(9, 1.0)], 1),
                               np.stack([np.full(9, -1.0), u], 1), np.stack([np.full(9, 1.0), u], 1)])
        fits = lambda k: _inside(hulls, np.array([cx, cy]) + edge * [w / k / 2, h / k / 2]).all()
        if fits(s):
            return s
        lo, hi = s, s * 4
        if not fits(hi):
            return hi
        for _ in range(18):
            mid = (lo + hi) / 2
            lo, hi = (lo, mid) if fits(mid) else (mid, hi)
        return hi

    def to_skeleton(self, x, y):
        sx, sy, ox, oy = self.frame_view()
        w, h = self.get_size()
        return (2 * x / w - 1 - ox) / sx, (2 * y / h - 1 - oy) / sy

    ASPECT = None  # character.json stage: the shape the room is framed for
    MIN_SIZE = (640, 360)
    # The room art is nearly square (3166 x 2832): a window of any other shape has to either crop it (she looked
    # zoomed in) or show past its edge (the white void). So the window keeps ASPECT while resized and the picture
    # scales as a whole. Fullscreen ignores it; a ~16:10 screen still fits inside the art.

    def _sync_viewport(self):
        """Match the GL viewport to the actual framebuffer (live resize can leave it stale, showing white).
        Set on GL directly too: arcade caches the viewport and skips the call when the value is unchanged, while
        pyglet's resize handling sets GL's viewport itself at 2x the framebuffer on Retina - the cache still said
        "correct" and everything was drawn 2x, zoomed onto her lower-left (images/14_live_resize_sheet.png)."""
        fw, fh = self.get_framebuffer_size()
        self.ctx.viewport = (0, 0, fw, fh)
        pyglet.gl.glViewport(0, 0, fw, fh)

    def pace(self, _):
        """One frame (update + draw) per 1/FPS deadline; deadlines advance by the period, not from the wake-up."""
        if self.closed:
            return
        now = time.perf_counter()
        if self.deadline > now:
            time.sleep(self.deadline - now)          # the last ~2 ms: time.sleep is precise, the event loop isn't
            now = time.perf_counter()
        dt, self.last_frame = now - self.last_frame, now
        self._dispatch_updates(dt)                   # arcade's clocks, then on_update
        if self.closed:                              # (closed in on_update or an input handler)
            return
        self.draw(dt)                                # on_draw, then flip
        self.ctx.gc()                                # free the GPU buffers the UI rebuilt this frame at once (arcade only does it when asked: they piled up, ~55 MB after opening a few panels)
        period = 1 / self.FPS
        self.deadline += period
        if self.deadline < now:                      # fell a frame behind (a stall): restart the cadence from now
            self.deadline = now + period
        pyglet.clock.schedule_once(self.pace, max(self.deadline - time.perf_counter() - self.WAKE_EARLY, 0))

    def on_resize(self, width, height):
        """Redraw at the new size right away. During a drag-resize Cocoa shows the window as soon as this returns;
        the paced frame usually isn't due yet, so the newly exposed area showed white and the old frame clipped."""
        super().on_resize(width, height)
        if getattr(self, 'window_kind', None) == 'fallback' and not self.fullscreen:
            fix = platform_window.fallback_size(width, height, self.ASPECT)
            if fix is not None:                      # no native aspect lock on this OS: correct after the fact
                self.set_size(*fix)
                return
        if not self.closed and getattr(self, 'model', None) is not None:
            self._sync_viewport()
            self.draw(0.0)                           # (arcade's _on_resize already set the viewport)

    # ---- assistant UI hooks

    def send(self, text, channel=None):
        """Store every typed turn; wait for model loading or an earlier reply instead of dropping it. channel 'text': typed in a
        messenger dock (MomoTalk): she answers like a text message, in its bubbles, without speaking it."""
        if self.ui is None:
            return
        from engine.app import timeline
        timeline.mark('chat: message in')
        user_text = strip_tags(text) or text
        self.ui.add('you', user_text)
        if channel:
            self.ui.cur['messages'][-1]['via'] = channel
        if not self.llm.connected and not self.llm.loading:
            self.ui.toast(self.llm.error or 'Load or connect a model in Settings → Model.')
            return
        conv = self.ui.cur
        self._chat_queue.append({'conversation': conv, 'message': conv['messages'][-1],
                                 'user_text': user_text, 'channel': channel})
        self._sync_chat_waiting()
        if self.llm.loading:
            self.ui.toast('%s is getting her brain ready. Your message is queued.' % char_name())
        self._dispatch_chat_queue()

    def _sync_chat_waiting(self):
        if self.ui:
            self.ui.waiting = bool(self._active_chat or self._chat_queue)

    def _chat_messages(self, request):
        messages = [{'role': 'system', 'content': persona_prompt(pack.current().cfg)}]   # (unchanged: the model's cached prompt prefix)
        messages += few_shot(pack.current().cfg)
        conversation = request['conversation']
        for item in conversation['messages']:
            if item['who'] == 'you':
                messages.append({'role': 'user', 'content': item['text']})
            else:
                messages.append({'role': 'assistant', 'content': item.get('raw') or item['text']})
            if item is request['message']:
                break
        if request.get('channel') == 'text' and messages[-1]['role'] == 'user':
            messages[-1] = dict(messages[-1], content=messages[-1]['content'] + '\n\n(' + texting_style(pack.current().cfg) + ')')
        elif self._lecture_enabled() and messages[-1]['role'] == 'user':
            messages[-1] = dict(messages[-1], content=messages[-1]['content'] + '\n\n(' + lecture_style() + ')')   # asked for in the question itself
        return messages

    def _dispatch_chat_queue(self):
        if self.ui is None or self._active_chat or not self._chat_queue:
            self._sync_chat_waiting()
            return
        if self._chat_face is not None:
            return
        if self._voice_chat_rid is not None:
            voice_done = self.voice is None or self._voice_chat_rid in self.voice.stats
            if self.ctrl.intro or self.ctrl.state == 'SPEAKING' or not voice_done:
                return
            self._voice_chat_rid = None
        if self.llm.loading or self.llm.busy:
            self._sync_chat_waiting()
            return
        if not self.llm.connected:
            self._chat_queue.clear()
            self._sync_chat_waiting()
            self.ui.toast(self.llm.error or 'The model is not connected; check Settings → Model.')
            return
        request = self._chat_queue[0]
        lecture = self._lecture_enabled() and not request.get('channel')     # (a text message is never a lecture)
        quick = not lecture and self._quick_enabled() and not request.get('channel')   # a normal spoken reply: her first sentence goes early
        from engine.app import timeline
        timeline.mark('chat: to the brain')
        if self.llm.submit(self._chat_messages(request), extra={'max_tokens': self.LECTURE_TOKENS} if lecture else None):
            self._chat_queue.pop(0)
            self._active_chat = request
            self._chat_response = ''
            self._chat_tokens = 0
            phrase = bool(not lecture and self.ui is not None and self.ui.settings.get('first_phrase'))
            self._lecture = {'stream': LineStream() if lecture else FirstSentence(phrase), 'rid': None, 'n': 0, 'lines': [], 'started': 0,
                             'dups': 0, 'halt': False, 'asked': set(), 'lecture': lecture, 'phrase': phrase} if (lecture or quick) else None
            self._sync_chat_waiting()
            self.ctrl.think()
        elif not self.llm.loading and not self.llm.busy:
            self._chat_queue.pop(0)
            self._sync_chat_waiting()
            self.ui.toast(self.llm.error or 'The model could not start this reply.')

    def _voice_tag(self, emotion, level):
        """The tag her voice gets for a brain line. Some emotions raise her pitch (happy, excited, surprised...):
        the character's "brain" -> "voice" config maps them to calmer voice emotions and caps the intensity, the
        way her written lines do (character.json)."""
        cfg = pack.current().cfg.get('brain', {}).get('voice', {})
        emotion = cfg.get('remap', {}).get(emotion, emotion)
        caps = cfg.get('cap', {})
        level = min(level, float(caps.get(emotion, caps.get('*', 1.0))))
        return emotion, level

    def _parse_reply_lines(self, text):
        """[(emotion, level, japanese, english, raw)] of a reply (or of a part of one): [emotion level] 日本語 ⟨⟩ English per line;
        an English-only line is the subtitle of the line before."""
        cfg = pack.current().cfg
        allowed = cfg.get('expression', {}).get('EMOTIONS', {})
        default = cfg.get('brain', {}).get('voice', {}).get('default', ['warm', 0.4])
        lines = []
        for raw in text.splitlines():
            raw = raw.strip()
            if not raw:
                continue
            parsed = parse_bilingual_line(raw, allowed)
            if translator.available():                # the subtitle always comes from the translator: whatever English the brain added is dropped
                parsed['english'] = ''
            if not parsed['japanese']:                # an English-only line: subtitle of the line before
                if parsed['english'] and lines:
                    e, k, jp, en, r = lines[-1]
                    lines[-1] = (e, k, jp, (en + ' ' + parsed['english']).strip(), r + '\n' + raw)
                continue
            emotion, level = parsed['emotion'], parsed['level']
            if not TAG.search(raw):                  # untagged: a calm default, not 'happy 0.6'
                emotion, level = default[0], float(default[1])
            lines.append((emotion, level, parsed['japanese'], parsed['english'], raw))
        return lines

    def _card_english(self, text):
        """The English of exactly the lines that are on the card, in the order they appear in it (not the whole reply's)."""
        found = sorted((text.find(jp), jp) for jp in self._subtitles if len(jp) >= 2 and jp in text)
        return ' '.join(self._subtitles[jp] for _pos, jp in found if self._subtitles[jp])

    def _subtitle_names(self):
        """persona.subtitle_names: {Japanese word: the name its subtitle prints} (Yuuka: 先生 -> Sensei)."""
        persona = pack.current().cfg.get('persona', {})
        names = persona.get('subtitle_names') if isinstance(persona, dict) else None
        return names if isinstance(names, dict) and names else None

    def _ask_subtitles(self, lines, asked=None):
        """Ask for the English of every line that has none (the translator makes it in the background; it arrives as a 'translation' event).
        `asked` (a set) keeps a line from being asked twice within one reply."""
        names = self._subtitle_names()
        for _e, _k, jp, en, _raw in lines:
            if en or (asked is not None and jp in asked):
                continue
            if asked is not None:
                asked.add(jp)
            cached = self._subtitles.get(jp)
            if cached:
                continue
            self.llm.translate_async(jp, japanese=True, names=names)

    def _cpu_voice(self):
        return self.voice is not None and (self.voice.info or {}).get('device') == 'cpu'

    def _ask_subtitles_soon(self, lines, asked=None):
        """_ask_subtitles, except where her voice runs on the processor (no graphics card): there the translator would take cores
        from her voice right when she starts, so the subtitles are asked for once she has finished (the card gets them then)."""
        if self._cpu_voice() and self._voice_chat_rid is not None:
            self._subs_later.append((lines, asked))
            return
        self._ask_subtitles(lines, asked)

    def _flush_subtitles(self):
        if self._subs_later and (self._voice_chat_rid is None or self.voice is None or self._voice_chat_rid in self.voice.stats):
            held, self._subs_later = self._subs_later, []
            for lines, asked in held:
                self._ask_subtitles(lines, asked)

    def _finish_reply(self, text):
        """A whole reply: [emotion level] 日本語 ⟨⟩ English per line. Spoken as ONE voice response (a new
        response per sentence cancelled the one before and sent her back to thinking mid-answer)."""
        cfg = pack.current().cfg
        lines = self._parse_reply_lines(text)
        if self.ui:
            self.ui.pending = None
        if not lines:
            if self.ui:
                self.ui.toast(f"{cfg.get('name', 'She')} returned no usable dialogue. Please try again.")
            return
        spoken_text = '\n'.join(f"[{e} {k:.2f}] {jp}" for e, k, jp, _en, _raw in
                                 ((*self._voice_tag(e, k), jp, en, raw) for e, k, jp, en, raw in lines))
        japanese = ''.join(jp for _e, _k, jp, _en, _raw in lines)
        english = ' '.join(en for _e, _k, _jp, en, _raw in lines if en)
        raw_reply = '\n'.join(raw for *_rest, raw in lines)
        first = lines[0]
        face_cfg = cfg.get('brain', {}).get('face', {})
        floor = min(1.0, max(0.0, float(face_cfg.get('intensity_floor', 0.6))))
        face_lines = [(emotion, max(level, floor)) for emotion, level, *_rest in lines]
        texted = (self._active_chat or {}).get('channel') == 'text'          # a text message: read, not heard
        speak = self.voice is not None and self.ui is not None and self.ui.settings['speak'] and not texted
        if speak:
            try:
                self._voice_chat_rid = self.voice.say(spoken_text, face=face_lines, phrase=bool(self.ui.settings.get('first_phrase')))
            except Exception:
                self.ui.toast('The voice could not start this reply; showing it as text.')
                speak = False
        if not speak:
            self._voice_chat_rid = None
            if texted:                               # a text: she shows how she feels about it, her lips do not move
                self.ctrl.reply_read()
                self.ctrl.calm('cue')
                self.ctrl.feel(face_lines[0][0], face_lines[0][1])
            else:
                self._start_unvoiced_reply(lines, face_lines, face_cfg)
            self.ctrl.line_unspoken()
        if self.ui:
            self.ui.add('yuuka', japanese, spoken=speak, english=english, emotion=first[0], raw=raw_reply)
            if texted:
                self.ui.cur['messages'][-1]['via'] = 'text'
                self.ui.card_text, self.ui.pending = '', None     # (her text is in the dock's bubbles, not on the card)
        self._ask_subtitles_soon(lines)              # the English of every line, made in the background

    # ---- lecture mode: she speaks each line as soon as the model has written it ------------------------------------------
    LECTURE_TOKENS = 1500                            # a lecture may be this long (a normal reply stops at the model's own limit)

    def _lecture_toggled(self, on):
        """Lecture mode switched in Settings. A reply is asked for in one mode or the other, so a switch made while one is already
        being written used to change nothing for it (she answered short, as asked). If that reply has not started writing, it is
        stopped and asked again as a lecture; if it has, the switch holds from the next message and the toast says so."""
        if not on or self.ui is None:
            return
        request = self._active_chat
        if request is None or (self._lecture is not None and self._lecture['lecture']) or not self.llm.busy:
            return
        if self._chat_tokens < 3 and self._lecture_enabled() and (self._lecture is None or self._lecture['rid'] is None):
            self._relecture = request
            self.llm.stop()
        else:
            self.ui.toast('Lecture mode starts with your next message.')

    def _quick_enabled(self):
        """A spoken normal reply is streamed (lecture.FirstSentence): her voice starts on her first sentence while the model writes
        the rest. ANGEL_QUICK_START=0 voices the finished reply instead (the old way, same takes)."""
        return bool(os.environ.get('ANGEL_QUICK_START', '1') != '0' and self.ui is not None and self.voice is not None
                    and self.ui.settings['speak'])

    def _lecture_enabled(self):
        return bool(self.ui is not None and self.ui.settings.get('lecture') and self.voice is not None
                    and self.ui.settings['speak'])

    def _lecture_feed(self, text):
        if self._lecture['halt']:                    # the loop guard has stopped the model: late tokens are dropped
            return
        for group in self._lecture['stream'].feed(text):
            self._lecture_send(group, final=False)

    def _lecture_finish(self, guarded, halted=False):
        """The model is done: the lines still waiting go out, the last one flagged final. `guarded` (the whole reply with
        its emotion tags cleaned) is what the chat history keeps."""
        st = self._lecture
        rest = [] if halted else st['stream'].feed('', final=True)   # (halted: the line being written was a repeat)
        if rest and st['lecture'] and self._chat_tokens >= self.LECTURE_TOKENS - 4:    # the token cap cut the reply: no unfinished tail is voiced
            cleaned = trim_capped(rest[-1])
            rest = rest[:-1] + ([cleaned] if cleaned else [])
            guarded = trim_capped(guarded)                           # (and the history keeps only what was said)
        if halted:
            guarded = '\n'.join(raw for *_x, raw in st['lines'])
        for k, group in enumerate(rest):
            self._lecture_send(group, final=k == len(rest) - 1)
        if st['n'] == 0:                             # nothing usable was ever written
            self._lecture = None
            self._finish_reply(guarded)
            return
        if not rest:                                 # (the last line went out earlier / halted): a short silence ends the speech
            self.voice.say('', rid=st['rid'], part=st['n'], final=True)
        if self.ui and self.ui.cur:
            for message in reversed(self.ui.cur['messages']):
                if message['who'] == 'yuuka':
                    message['raw'] = guarded
                    self.ui.save_chats()
                    break
        self._ask_subtitles_soon(st['lines'], st['asked'])   # (lines already asked while she was speaking are skipped)
        self._lecture = None

    def _lecture_send(self, group, final):
        st = self._lecture
        allowed = pack.current().cfg.get('expression', {}).get('EMOTIONS', {})
        lines = self._parse_reply_lines(sanitize_emotion_tags(group, allowed))
        if not lines:
            if final and st['n'] > 0:
                self.voice.say('', rid=st['rid'], part=st['n'], final=True)
                st['n'] += 1
            return
        said = ''.join(jp for _e, _k, jp, _en, _raw in st['lines'])
        fresh = [x for x in lines if not repeats(x[2], said)]       # the model looping: a line it already said is not said again
        if fresh:
            st['dups'] = 0
        lines = fresh
        if not lines:
            st['dups'] += 1
            if st['dups'] >= LOOP_STOP and not final:      # it keeps looping: the lecture ends here, cleanly
                st['halt'] = True
                self.llm.stop()
            elif final and st['n'] > 0:
                self.voice.say('', rid=st['rid'], part=st['n'], final=True)
                st['n'] += 1
            return
        cfg = pack.current().cfg
        face_cfg = cfg.get('brain', {}).get('face', {})
        floor = min(1.0, max(0.0, float(face_cfg.get('intensity_floor', 0.6))))
        face_lines = [(emotion, max(level, floor)) for emotion, level, *_rest in lines]
        spoken_text = '\n'.join(f"[{e} {k:.2f}] {jp}" for e, k, jp, _en, _raw in
                                 ((*self._voice_tag(e, k), jp, en, raw) for e, k, jp, en, raw in lines))
        japanese = ''.join(jp for _e, _k, jp, _en, _raw in lines)
        english = ' '.join(en for _e, _k, _jp, en, _raw in lines if en)
        raw_reply = '\n'.join(raw for *_rest, raw in lines)
        try:
            if st['rid'] is None:
                st['rid'] = self._voice_chat_rid = self.voice.say(spoken_text, face=face_lines, part=0, final=final,
                                                                   phrase=st.get('phrase', False))
                if self.ui:
                    self.ui.pending = None
                    self.ui.add('yuuka', japanese, spoken=True, english=english, emotion=lines[0][0], raw=raw_reply)
                    self.ui.pending = None           # the card follows the chunks as they play (_on_chunk_play)
            else:
                self.voice.say(spoken_text, rid=st['rid'], face=face_lines, part=st['n'], final=final)
                if self.ui:
                    self.ui.extend_last(japanese, english, raw_reply)
        except Exception:
            log.exception('lecture: the voice could not take a part')
            return
        st['n'] += 1
        st['lines'] += lines
        self._lecture_log = {'rid': st['rid'], 'lines': st['lines']}
        if translator.available():                   # the translator runs beside the brain: each line's English is made as soon as it is written
            self._ask_subtitles_soon(lines, st['asked'])

    LEAD_LINES = 3                                   # the model waits while she has this many lines written but not yet started

    def _lecture_gate(self):
        """May the model write on? Not while a line is being voiced (model and voice share the GPU: together both crawl and the
        audio runs dry) and not while she is LEAD_LINES ahead of her own voice. Open when the voice has failed or finished."""
        st = self._lecture
        if st is None or st['rid'] is None or self.voice is None or st['rid'] not in self.voice.requests:
            return True
        if st['n'] - self.voice.parts_done.get(st['rid'], 0) >= 1:
            return False
        return st['n'] - st['started'] < self.LEAD_LINES

    def _on_chunk_play(self, rid, text):
        """A chunk of a streamed reply starts playing: its line is on the card (with its English)."""
        log_ = self._lecture_log
        if self._lecture is not None and self._lecture['rid'] == rid:
            self._lecture['started'] += 1
        if self.ui is None or log_['rid'] != rid or not text:
            return
        for _e, _k, jp, en, _r in log_['lines']:         # (a subtitle the brain wrote itself, the translator-less way)
            if en and jp not in self._subtitles:
                self._subtitles[jp] = en
        self.ui.say(text, self._card_english(text))

    def stop_speaking(self):
        """Cmd/Ctrl+. : stop her mid-reply (a lecture can run for minutes): the model stops writing, the voice stops."""
        did = False
        if self.llm.busy:
            self.llm.stop()
            did = True
        rid = self._voice_chat_rid
        if rid is not None and self.voice is not None:
            self.voice.cancel(rid)
            self.voice.requests.pop(rid, None)
            self._voice_chat_rid = None
            did = True
        self._lecture = None
        self._chat_queue.clear()
        if self.ctrl.state in ('THINKING', 'SPEAKING'):
            self.ctrl.interrupt()
            did = True
        self._sync_chat_waiting()
        if did and self.ui:
            self.ui.toast('Stopped.')

    def _start_unvoiced_reply(self, lines, face_lines, face_cfg):
        """Animate a text-only reply with the same per-sentence emotions and authored talk gestures as speech."""
        if self._chat_face is not None:
            self.ctrl.speak_end(self._chat_face['rid'])
        rid = self.ctrl.new_response()
        now = time.perf_counter()
        char_rate = max(1.0, float(face_cfg.get('characters_per_second', 16.0)))
        pause = max(0.0, float(face_cfg.get('sentence_pause', 0.18)))
        cues = []
        at = now
        for (emotion, _level, japanese, _english, _raw), (_, face_level) in zip(lines, face_lines):
            cues.append((at, emotion, face_level))
            at += max(0.65, len(japanese) / char_rate) + pause
        self.ctrl.calm('cue')
        self.ctrl.feel(cues[0][1], cues[0][2])
        self.ctrl.speak_begin(rid=rid, gesture=True)
        self._chat_face = {'rid': rid, 'cues': cues, 'index': 1, 'ends_at': at}

    def _tick_unvoiced_reply(self):
        script = self._chat_face
        if script is None:
            return
        if self.ctrl.speech is None or self.ctrl.speech.get('rid') != script['rid']:
            self._chat_face = None
            self._dispatch_chat_queue()
            return
        now = time.perf_counter()
        while script['index'] < len(script['cues']) and now >= script['cues'][script['index']][0]:
            _at, emotion, level = script['cues'][script['index']]
            self.ctrl.calm('cue')
            self.ctrl.feel(emotion, level)
            self.ctrl.gesture()
            script['index'] += 1
        if now >= script['ends_at']:
            self.ctrl.speak_end(script['rid'])
            self._chat_face = None
            self._dispatch_chat_queue()

    def _llm_events(self):
        self._flush_subtitles()
        self.llm.flush_translations()
        for kind, value in self.llm.poll():
            if kind == 'token':
                self._chat_response += value
                self._chat_tokens += 1
                if self._lecture is not None:
                    self._lecture_feed(value)
            elif kind == 'stopped':                  # the model was stopped mid-reply
                again, self._relecture = getattr(self, '_relecture', None), None
                if again is not None and (self._lecture is None or not self._lecture['lecture']):   # lecture switched on before she had written anything: ask again, as a lecture
                    self._chat_response, self._active_chat, self._chat_tokens = '', None, 0
                    self._chat_queue.insert(0, again)
                    self._sync_chat_waiting()
                    continue
                if self._lecture is not None and self._lecture['halt']:      # by the loop guard: what was said is a complete lecture
                    self._lecture_finish(self._chat_response, halted=True)
                self._chat_response = ''
                self._active_chat = None
                self._lecture = None
                self._sync_chat_waiting()
            elif kind == 'done':
                request = self._active_chat
                user_text = request['user_text'] if request else ''
                guarded = character_reply_guard(user_text, self._chat_response, pack.current().cfg)
                if self._lecture is not None:
                    self._lecture_finish(guarded)
                else:
                    self._finish_reply(guarded)
                self._chat_response = ''
                self._active_chat = None
                self._sync_chat_waiting()
            elif kind == 'error':
                self._chat_response = ''
                if self._active_chat is not None:
                    self._active_chat = None
                elif self._chat_queue and not self.llm.loading:
                    self._chat_queue.clear()
                if self.ui:
                    self.ui.toast(('Model: ' + value)[:120])
                self._sync_chat_waiting()
            elif kind == 'loaded':
                if self.ui:
                    self.ui.toast('Model loaded.')
            elif kind == 'tested':
                if self.ui:
                    self.ui.toast('Connection test passed.')
            elif kind == 'downloaded':
                if self.ui:
                    self.ui.toast('Model download complete.')
            elif kind == 'browse':
                if self.ui:
                    self.ui.model_browse_result = value
                    if value.get('kind') == 'files':
                        self.ui.model_repo.set(value.get('repo_id', self.ui.model_repo.text))
            elif kind == 'download-cancelled':
                if self.ui:
                    self.ui.toast('Download paused; it can be resumed.')
            elif kind == 'translation':
                if self.ui and isinstance(value, tuple) and len(value) == 2:
                    source, translated = value
                    self._subtitles[source] = translated
                    if len(self._subtitles) > 400:
                        self._subtitles.pop(next(iter(self._subtitles)))
                    conv = self.ui.cur
                    if conv:
                        for message in reversed(conv['messages']):
                            if message['who'] == 'yuuka' and (
                                    source in message.get('text', '') or source in message.get('english', '')):
                                if source in message.get('text', ''):
                                    message['english'] = (message.get('english', '') + ' ' + translated).strip()
                                    if self.ui.card_text and source in self.ui.card_text:
                                        self.ui.card_english = self._card_english(self.ui.card_text)   # only the lines on the card
                                    if self.ui.pending and len(self.ui.pending) > 2 and source in self.ui.pending[0]:
                                        self.ui.pending = (*self.ui.pending[:2], message['english'])
                                else:
                                    message['text'] = translated
                                self.ui.save_chats()
                                break
        self._dispatch_chat_queue()

    @staticmethod
    def voice_files():
        """Her voice checkpoint and its codec, as they are on disk now (the default, or the one picked in setup / Settings)."""
        from engine.pkgmgr import models
        return models.voice_files()                  # (speech.cpp's program and model, or the PyTorch checkpoint and codec)

    def start_voice(self):
        """Start her voice process if it can run and is not running: at launch, and again when Settings has just installed the voice
        (no restart). Returns True when a voice process exists afterwards."""
        if getattr(self, 'voice', None) is not None:
            return True
        if not self._voice_allowed or not pack.current().cfg.get('voice') or not all(map(os.path.isfile, self.voice_files())):
            return False
        from engine.voice.voice_worker import VoiceService
        self.voice = VoiceService(self.ctrl)         # loads in its own process; the window doesn't wait
        self.ctrl.voice = self.voice
        if hasattr(self, '_lecture_log'):            # (started later than the launch: the hooks the launch sets)
            self.voice.on_chunk_play = self._on_chunk_play
        timeline.mark('voice server spawned')
        return True

    def touch_line(self, line):
        """Something she says because she keeps being touched (touch.py): spoken without a thinking pause. It
        enters the chat when she starts saying it (it may be cancelled before that: touch_cancel). Returns the
        response id, or None when there is no voice."""
        if self.llm.busy or self.ctrl.state == 'THINKING':      # she is writing a reply: no touch line (touch.py drops them too; this is the backstop)
            self.ctrl.line_unspoken()
            return None
        if self.voice is not None and not self.voice.ready.is_set():
            feel = feel_of(line)                     # still waking up: no line is queued (they all came at once when
            if feel is not None:                     # the voice was ready); her face still answers the touch
                self.ctrl.expr.feel(feel[0], feel[1], hold=2.5, source='reaction')
            self.ctrl.line_unspoken()
            return None
        if self.voice is not None and (self.ui is None or self.ui.settings['speak']):
            rid = self.voice.say(line, think=False, audit=False)   # (canned lines: no GPU read-back check)
            now = time.perf_counter()
            self.touch_waiting = (rid, strip_tags(line), now, now)
            return rid
        feel = feel_of(line)                         # no voice to carry the emotion: the face shows it
        if feel is not None:
            self.ctrl.feel(feel[0], feel[1], hold=2.5)
        self.ctrl.line_unspoken()
        if self.ui:
            self.ui.add('yuuka', strip_tags(line))
        return None

    def dock_line(self, line):
        """A line from her own package that a dock makes her say ([emotion level] 日本語: the ledger's comment on an expense). Her
        voice says it (Irodori, like every line) unless she is busy writing or speaking; her face shows it either way."""
        feel = feel_of(line)
        if feel is not None:
            self.ctrl.feel(feel[0], feel[1], hold=2.5)
        if self.llm.busy or self.ctrl.state in ('THINKING', 'SPEAKING') or self.voice is None or not self.voice.ready.is_set():
            return None
        if self.ui is not None and not self.ui.settings['speak']:
            return None
        return self.voice.say(line, think=False, audit=False)

    def touch_cancel(self, rid):
        """The touch moved to the other place before this line started playing: drop it (True)."""
        if not self.ctrl.cancel_pending(rid):
            return False
        if self.touch_waiting is not None and self.touch_waiting[0] == rid:
            self.touch_waiting = None
        return True

    def _voice_holds(self, rid):
        """True while her voice is still making response rid (from say() until its last sentence is made)."""
        v = self.voice
        return v is not None and rid in v.requests

    def _touch_line_started(self):
        w = self.touch_waiting
        if w is None:
            return
        if self._voice_holds(w[0]):                  # still being made (a slow PC takes well over 30 s): its text waits for it
            w = self.touch_waiting = (w[0], w[1], w[2], time.perf_counter())
        sp = self.ctrl.speech
        if sp is not None and sp.get('rid') == w[0]:                 # she is saying it now
            self.touch_waiting = None
            if self.ui:
                self.ui.add('yuuka', w[1])
        elif w[0] in self.ctrl.retired or time.perf_counter() - w[3] > 30:
            self.touch_waiting = None                                # cancelled, or the voice never came
        elif time.perf_counter() - w[2] > self.TOUCH_STALE and \
                time.monotonic() - getattr(self.touch, 'touched_at', -1e9) > self.TOUCH_STALE:
            self.touch_cancel(w[0])                                  # (the touching is long over)

    def mic_heard(self, audio16k):
        if self.voice is None or not self.voice.ready.is_set():
            self.ui.got_transcript(None)
            self.ui.toast('The microphone needs her voice to finish loading.' if self.voice is not None else
                          'The microphone needs the voice (started with --no-voice).')
            return
        self.voice.transcribe(audio16k, self.heard.put)

    def apply_music(self):
        """Loop the track the settings ask for: the user's own song (music_file), else the menu track picked in Settings > Scene
        (menu_track: '' = the character's own, or the app's first Blue Archive theme that is downloaded). Nothing changes when it is
        already playing."""
        if not self.audio:
            return
        from engine.app import menu_music
        s = self.ui.settings if self.ui else {}
        path = s.get('music_file') or ''
        if not (path and os.path.isfile(path)):
            try:
                c = menu_music.pick(s.get('menu_track') or '')
            except Exception as ex:                      # an unreadable list must not stop the music she already has
                print('(menu music: %s: %s)' % (type(ex).__name__, ex))
                c = None
            path = c['path'] if c and c['here'] else ''
        if path and path != self.audio.wanted:
            self.audio.set_music(path)

    def setting(self, key, value):
        if key == 'music' and self.audio:
            self.audio.music_gain = value
        elif key == 'voice' and self.audio:
            self.audio.voice_gain = value
        elif key == 'background':
            self.model.show_bg = bool(value)
        elif key == 'bg_image':
            self.bg_tex = None
            self.model.custom_bg = False
            if value and os.path.isfile(value):
                try:
                    self.bg_tex = arcade.load_texture(value)
                    self.model.custom_bg = True
                except Exception:
                    self.bg_tex = None
        elif key in ('music_file', 'menu_track'):
            self.apply_music()
        elif key == 'fullscreen':
            self.set_fullscreen(bool(value))
        elif key == 'lecture':
            self._lecture_toggled(bool(value))
        elif key == 'eco':
            self.apply_eco()
        elif key == 'frame_rate':
            self.FPS = eco.cap_fps(int(round(slider_value({'frame_rate': value}, 'frame_rate'))), self.ui.settings if self.ui else {})
            cap = getattr(self, 'model', None) and getattr(self.model, 'max_fps', None)
            if cap:
                self.FPS = min(self.FPS, int(cap))       # (a Live2D rig is evaluated in Python: 60 Hz keeps every frame inside its budget)
        elif key == 'zoom_max':
            self.MAX_ZOOM = slider_value({'zoom_max': value}, 'zoom_max')
            self.zoom = min(self.zoom, self.MAX_ZOOM)
        elif key == 'glass' and self.ui is not None:
            self.ui.set_glass(bool(value) and not eco.active(self.ui.settings))     # (eco mode: flat panels)
        elif key == 'skip_intro':
            if value:
                self.skip_intro()
        elif key == 'follow' and not value:
            self.ctrl.cursor(None)
        elif key == 'reset':
            self.zoom, self.focus = 1.0, list(self.CENTER)
        elif key == 'character':
            self.switch_character(value)

    def skip_intro(self):
        """Start straight in her idle (Settings > Advanced > Skip the opening; the Studio does the same)."""
        if self.ctrl.intro:
            self.model.enter_idle()
            self.ctrl.end_intro()

    def switch_character(self, cid):
        """Play another character (an outfit from the menu) without restarting the app: her model, animation
        controller and touch are rebuilt for it and her opening plays. The voice keeps running when both use the same
        voice files (a variant of the same character); otherwise it restarts for the new one."""
        if cid == pack.current().id:
            return False
        old_voice = pack.current().cfg.get('voice')
        old_music = pack.current().cfg.get('music')
        old_ctrl = self.ctrl
        if self.voice is not None:                   # nothing the old controller asked for may land on the new one
            for rid in list(self.voice.requests):
                self.voice.cancel(rid)
            self.voice.requests.clear()
        if self.audio:
            self.audio.stop_voice()
        self.touch_waiting = None
        procs = [p for p in (self.touch.ask_quit(),) if p is not None]
        new = pack.switch(cid)
        configure(new)
        self.set_caption(f"Angel Engine — {new.cfg['full_name']}")
        self.model = make_model(self.ctx)
        self.ctrl = self.model.ctrl
        self.ctrl._ids = old_ctrl._ids               # response ids keep counting (late messages can't collide)
        self.model.show_bg = old_ctrl.model.show_bg
        self.model.custom_bg = old_ctrl.model.custom_bg
        if self.ui is not None and self.ui.settings.get('skip_intro'):
            self.skip_intro()
        if self.audio and new.cfg.get('music') != old_music:
            gains = self.audio.music_gain, self.audio.voice_gain
            self.audio.close()
            self.audio = Audio()
            self.audio.music_gain, self.audio.voice_gain = gains
        self.apply_music()                           # (her own song, or the menu track picked in Settings, stays)
        self.ctrl.audio = self.audio
        if self.voice is not None:
            if new.cfg.get('voice') == old_voice:
                self.voice.ctrl = self.ctrl
            else:                                    # another character's voice: its own server
                procs += [p for p in (self.voice.ask_quit(),) if p is not None]
                from engine.voice.voice_worker import VoiceService
                self.voice = VoiceService(self.ctrl)
        self.ctrl.voice = self.voice
        self.touch = Touch(self.model, self.ctrl, say=self.touch_line, cancel=self.touch_cancel, pending=self._voice_holds,
                           process=self.ui is not None)
        self.zoom, self.focus = self.START_ZOOM, list(self.CENTER)
        self._stage_background()
        if self.ui and not self.ui.settings['follow']:
            self.ctrl.cursor(None)
        end_processes(procs, self.QUIT_GRACE)
        self.ctx.gc()                                # the old model's GPU buffers and textures
        tune_gc()
        return True

    def enter_studio(self):
        """Settings > Open Studio: the editor takes over this window (no second window). 'Back to chat' returns."""
        if self.studio or self.ui is None:
            return
        if getattr(self.model, 'kind', 'spine') == 'spine':
            from engine.app.studio import StudioUI
        else:
            from engine.rig import formats
            StudioUI = formats.editor_class(rig_family(pack.current()))
        if self.audio:
            self.audio.stop_voice()
        self.touch_waiting = None
        self._chat_ui, self._chat_view = self.ui, (self.zoom, list(self.focus))
        self.studio = self.in_app_studio = True
        self.ui = StudioUI(self)
        self.model.enter_idle()                                                                # no cutscene: she is
        self.ctrl.end_intro()                                                                  # there to be edited
        self.zoom, self.focus = (1.0 if getattr(self.model, 'kind', 'spine') == 'spine' else self.START_ZOOM), list(self.CENTER)

    def leave_studio(self):
        if not getattr(self, 'in_app_studio', False):
            return
        try:
            self.ui.close()
        except Exception:
            pass
        self.ui, self._chat_ui = self._chat_ui, None
        self.studio = self.in_app_studio = False
        self.inset = (0, 0)
        self.zoom, self.focus = self._chat_view[0], list(self._chat_view[1])
        self.ui.toast('Back to chat.')

    def status(self):
        """(label, kind) for the chat bar's status chip; kind picks its color: ok / busy / rec / load / off."""
        ui = self.ui
        if self.studio:
            return 'STUDIO', 'off'
        if self.llm.busy:
            return 'THINKING', 'busy'
        if ui.mic.recording:
            return f'REC  {ui.mic.seconds:.1f}s', 'rec'
        if ui.transcribing:
            return 'HEARING', 'busy'
        if self.voice is None:
            return 'VOICE OFF', 'off'
        if not ui.settings['speak']:
            return 'TEXT ONLY', 'off'
        if not self.voice.ready.is_set():
            return 'WAKING UP', 'load'
        if self.ctrl.state == 'THINKING':
            return 'THINKING', 'busy'
        if self.ctrl.state == 'SPEAKING':
            return 'SPEAKING', 'busy'
        return 'ONLINE', 'ok'

    # ---- the user's tweaks (data/overrides): the pop-up Studio writes them, this window picks them up live ------------

    def _override_stamp(self):
        cid = pack.current().id
        out = []
        for name in (cid, cid + '.lines'):
            try:
                out.append(os.stat(pack.override_file(name)).st_mtime_ns)
            except OSError:
                out.append(0)
        folder = pack.current().path('animations')
        try:
            out.append(max([os.stat(os.path.join(folder, f)).st_mtime_ns for f in os.listdir(folder)] or [0]))
        except OSError:
            out.append(0)
        return tuple(out)

    def apply_persona(self):
        """The character's own sampler settings (persona.generation) go on top of Settings > Model for her replies."""
        gen = (pack.current().cfg.get('persona') or {}).get('generation')
        self.llm.character_params = {k: v for k, v in (gen or {}).items() if not str(k).startswith('_')} \
            if isinstance(gen, dict) else {}

    def reload_config(self):
        """Re-read character.json + the user's overrides and hand the values to every part of the engine (the
        interaction areas and all tuning change at once; the chest's physics shape and the rig itself need a restart)."""
        new = pack.switch(pack.current().id)
        configure(new)
        self.apply_persona()                                # her own sampler settings
        if self.model.kind == 'spine':
            custom_anim.unregister(self.model.data)         # her own animations (animations/*.json)
            custom_anim.register(self.model.data, new.path('animations'))
            self.model.pat_area = self.model._pat_area()
        if hasattr(self.model, 'apply_config'):
            self.model.apply_config()                       # a Live2D rig takes its tuning live
        self.overrides_seen = self._override_stamp()
        procs = [p for p in (self.touch.ask_quit(),) if p is not None]         # its lines came from the old files
        self.touch = Touch(self.model, self.ctrl, say=self.touch_line, cancel=self.touch_cancel, pending=self._voice_holds, process=True)
        del procs
        return new

    def clip_frames(self, name):
        return (pack.current().cfg.get('clips') or {}).get(name) or []

    def region_react(self, region):
        """A click on one of the user's own areas: her face, a clip, a line, as set in the Studio."""
        emotion = region.get('emotion')
        if emotion in controller.EMOTIONS:
            self.ctrl.feel(emotion, float(region.get('intensity', 0.7)), hold=2.5)
        if region.get('clip'):
            self.ctrl.play_clip(self.clip_frames(region['clip']))
        lines = region.get('lines') or []
        if lines:
            import random
            self.touch_line(random.choice(lines))
        elif self.ui is not None and hasattr(self.ui, 'toast') and self.studio:
            self.ui.toast(f"{region.get('name', 'Area')}: touched")

    def _start_model_loading(self):
        """The opening is over (or was skipped): load the brain and the subtitle model now."""
        self._load_models_pending = False
        if self.llm.config.get('provider') == 'local' and os.path.exists(self.llm.model_path()):
            self.llm.load_async()
        translator.warm()

    def on_update(self, dt):
        self._frame_dt, self._frame_t0 = dt, time.perf_counter()
        pick.drain()
        if self._load_models_pending and not self.ctrl.intro:
            self._start_model_loading()
        self.overrides_check += dt
        if self.overrides_check > 0.6:
            self.overrides_check = 0.0
            if self._override_stamp() != self.overrides_seen:
                try:
                    self.reload_config()
                except Exception as e:                  # a half-written or invalid file: keep what plays now
                    print('override reload failed:', e)
                    self.overrides_seen = self._override_stamp()
        self.touch.update(dt)
        self.model.update(min(dt, 1 / 20))
        self._touch_line_started()
        self._llm_events()
        self._tick_unvoiced_reply()
        self._dispatch_chat_queue()
        if self.voice is not None and (self.touch.active() or self.ctrl.state == 'SPEAKING' or getattr(self.llm, 'busy', False)):
            self.voice.quiet(3.0)                    # its read-back checks and background clip encoding share the GPU: not while
                                                     # she's touched, talking or her brain writes (they slowed frames, and her replies)
        if self.audio:
            self.audio.update(dt)
        if self.ui:
            while not self.heard.empty():
                self.ui.got_transcript(self.heard.get())
            dev = 'off' if self.voice is None else (self.voice.info or {}).get('device', 'loading')
            state = 'THINKING' if (self.llm.busy or self._active_chat or self._chat_queue) and (
                self.ctrl.state != 'SPEAKING') else self.ctrl.state
            self.ui.update(dt, self.status(), state, {'voice': str(dev).upper()})

    THUMB_FRAMES = 90                                  # frames after the intro before her thumbnail is rendered (she has settled)

    def _ensure_thumb(self):
        """Her thumbnail (character.json "thumbnail"), rendered once from her own rig when her folder has none. An
        installed copy never gets the picture itself (it is her game art: not shipped, not in her download list), so
        without this the docks have no face for her and the Library shows a generated cover. Same framing as
        tools/make_thumbnail.py; the pixels are read here (GL, main thread), the crop and save run in a thread."""
        from engine import pack
        c = pack.current()
        if getattr(self, '_thumb_for', None) == c.id:
            return
        path = c.cfg.get('thumbnail')
        if not path or os.path.exists(path) or rig_family(c.cfg) != 'spine':
            self._thumb_for = c.id
            return
        if self.model.ctrl.intro:
            self._thumb_wait = 0
            return
        self._thumb_wait = getattr(self, '_thumb_wait', 0) + 1
        if self._thumb_wait < self.THUMB_FRAMES:
            return
        self._thumb_for = c.id
        size = (2560, 1440)
        zoom, focus = self.zoom, list(self.focus)
        try:
            self.zoom, self.focus = 1.0, list(self.CENTER)                # the default framing, not the user's zoom
            fbo = self.ctx.framebuffer(color_attachments=[self.ctx.texture(size, components=4)])
            with fbo.activate():
                fbo.clear(color=(255, 255, 255, 255))
                self.model.draw(self.frame_view(size))
            raw = fbo.read(components=4)
        except Exception as e:
            print('[thumbnail] not rendered: %s' % e, flush=True)
            return
        finally:
            self.zoom, self.focus = zoom, focus
        box = tuple(v * 2 for v in c.cfg.get('thumbnail_box', (230, 10, 870, 467)))

        def save():
            try:
                img = Image.frombytes('RGBA', size, raw).transpose(Image.FLIP_TOP_BOTTOM).convert('RGB').crop(box)
                img = img.resize((400, round(400 * img.height / img.width)), Image.LANCZOS)
                img.save(path + '.part', 'PNG')
                os.replace(path + '.part', path)
            except OSError as e:
                print('[thumbnail] not saved: %s' % e, flush=True)
        threading.Thread(target=save, name='thumbnail', daemon=True).start()

    def on_draw(self):
        if not getattr(self, '_first_frame', True):
            self._first_frame = True
            timeline.mark('first frame drawn')
        if not self.studio:
            self._ensure_thumb()
        self._sync_viewport()
        self.clear()
        if self.bg_tex is not None and self.model.show_bg:           # the user's own background picture (cover)
            try:
                self.default_camera.use()
                w, h = self.get_size()
                tw, th = self.bg_tex.size
                k = max(w / tw, h / th)
                arcade.draw_texture_rect(self.bg_tex, arcade.LBWH((w - tw * k) / 2, (h - th * k) / 2, tw * k, th * k))
            except Exception:
                self.bg_tex = None
        elif getattr(self, 'backdrop', None) is not None and self.backdrop.cfg and self.model.show_bg:
            self.backdrop.draw(self.get_framebuffer_size() if hasattr(self, 'get_framebuffer_size') else self.get_size())
        self.model.draw(self.frame_view())
        if self.ui:
            self.ui.draw()
        self.perf.frame(self._frame_dt, time.perf_counter() - self._frame_t0)

    def on_mouse_motion(self, x, y, dx, dy):
        if self.ui:
            self.ui.on_mouse_motion(x, y)
        self.hover(x, y)

    def on_text(self, text):
        if self.ui:
            self.ui.on_text(text)

    def on_text_motion(self, motion):
        if self.ui:
            self.ui.on_text_motion(motion)

    def on_mouse_enter(self, x, y):
        self.hover(x, y)

    def on_mouse_leave(self, x, y):
        self.touch.leave()                           # a pat pauses outside the window (ends after its grace)
        self.ctrl.cursor(None)                       # the gaze glides home, then the look ends

    def hover(self, x, y):
        """She watches the cursor while it's in the window (the controller waits out the intro)."""
        if self.ctrl.intro or (self.ui and not self.ui.settings['follow']):
            return
        self.ctrl.cursor(self.to_skeleton(x, y))

    def on_mouse_press(self, x, y, button, modifiers):
        if button != arcade.MOUSE_BUTTON_LEFT:
            return
        if self.ui and self.ui.on_mouse_press(x, y, button):
            return                                   # the UI took it: never a pat/poke through a panel
        if self.ctrl.intro or (self.ui and not self.ui.settings['touch']):
            return                                   # (the UI works during the opening; touching her waits for it to end)
        spot = self.to_skeleton(x, y)
        region = self.model.region_at(*spot)
        if region is not None:
            self.region_react(region)                # the user's own area: its own reaction, not the head / chest logic
            return
        self.touch.press(spot)

    def on_mouse_drag(self, x, y, dx, dy, buttons, modifiers):
        if self.ui and self.ui.on_mouse_drag(x, y):
            return
        if self.ctrl.intro:
            return
        if buttons & arcade.MOUSE_BUTTON_LEFT:
            self.touch.drag(self.to_skeleton(x, y))   # stroking her head
        if buttons & arcade.MOUSE_BUTTON_RIGHT:      # pan
            s = self.frame_view()[0] * self.get_size()[0] / 2
            self.focus[0] -= dx / s
            self.focus[1] -= dy / s
        self.hover(x, y)

    def on_mouse_scroll(self, x, y, scroll_x, scroll_y):
        if self.ui and self.ui.on_mouse_scroll(x, y, scroll_y):
            return
        if self.ctrl.intro:
            return
        before = self.to_skeleton(x, y)              # zoom about the cursor
        self.zoom = min(max(self.zoom * 1.1 ** scroll_y, 1.0), self.MAX_ZOOM)
        after = self.to_skeleton(x, y)
        self.focus[0] += before[0] - after[0]
        self.focus[1] += before[1] - after[1]

    def on_mouse_release(self, x, y, button, modifiers):
        if button == arcade.MOUSE_BUTTON_LEFT:
            self.touch.release()                     # always: a release over a panel left a pat held forever
        if self.ui and self.ui.on_mouse_release(x, y):
            return

    def on_key_press(self, key, modifiers):
        if self.ui and self.ui.on_key_press(key, modifiers):
            return                                   # typing / closing a panel: no shortcuts
        if key == arcade.key.ESCAPE:
            self.close()
        elif self.ctrl.intro:
            return
        elif key == arcade.key.PERIOD and modifiers & arcade.key.MOD_ACCEL:
            self.stop_speaking()
        elif key == arcade.key.B:
            if self.ui:
                self.ui.set('background', not self.model.show_bg)
            else:
                self.model.show_bg = not self.model.show_bg
        elif key == arcade.key.T and self.voice is not None:
            text, kana = TEST_LINES[self.test_line % len(TEST_LINES)]
            self.test_line += 1
            self.voice.say(text, kana=kana)            # emotion from the text's tags (untagged: neutral)

    def on_close(self):
        self._shutdown()
        super().on_close()

    def close(self):
        self._shutdown()                             # (ESC calls close() directly: on_close never ran, and the
        super().close()                              # voice server and touch worker were left to find out)

    QUIT_GRACE = 1.0                                 # s the voice server / touch worker get to exit before they're ended

    def quit_requested(self):
        """Cmd-Q, the Dock's Quit, Ctrl-C, SIGTERM / SIGHUP: close like the window's close button (True: handled).
        A second request while closing (or after) lets the quit through."""
        if getattr(self, '_shut_down', True):
            return False
        pyglet.clock.schedule_once(lambda _: self.close(), 0)
        return True

    def _shutdown(self):
        """Graceful quit, whichever way it came: the window goes and the sound stops at once, the chats are saved,
        both helper processes are told to quit together and given QUIT_GRACE to do it, then ended. (It used to wait
        on each in turn, up to 2 + 5 s, with the window frozen on screen: the voice server only read its quit after
        loading or finishing a line.)"""
        if getattr(self, '_shut_down', True):        # once (and not before __init__ finished)
            return
        self._shut_down = True
        try:
            self.set_visible(False)                  # gone at once
        except Exception:
            pass
        if self.audio:
            self.audio.close()
        procs = [p for p in (self.touch.ask_quit(), self.voice.ask_quit() if self.voice is not None else None)
                 if p is not None]
        if self.ui:
            try:
                self.ui.close()                      # (saves the chats; meanwhile the helpers are quitting)
            except Exception as e:
                print('closing the UI failed: %r' % (e,), file=sys.stderr)
        self.llm.close()
        end_processes(procs, self.QUIT_GRACE)


def end_processes(procs, grace):
    """Wait up to `grace` s (in all) for procs to exit; then SIGTERM, then SIGKILL whatever is left."""
    deadline = time.monotonic() + grace
    for p in procs:
        try:
            p.wait(timeout=max(0.0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            pass
    for stop in ('terminate', 'kill'):
        left = [p for p in procs if p.poll() is None]
        if not left:
            return
        for p in left:
            try:
                getattr(p, stop)()
            except OSError:
                pass
        for p in left:
            try:
                p.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                pass


def _quit_signals(win):
    """SIGINT (Ctrl-C), SIGTERM, SIGHUP (the terminal closed): the graceful quit; a second one ends it now.
    (pyglet's own handlers called Cocoa's terminate, which skipped all of it.)"""
    def handler(signum, frame):
        if not win.quit_requested():
            procs = [p for p in (getattr(win.touch, 'proc', None), getattr(win.voice, 'proc', None)) if p is not None]
            for p in procs:
                if p.poll() is None:
                    p.kill()
            os._exit(128 + signum)
    for sig in (signal.SIGINT, signal.SIGTERM, getattr(signal, 'SIGHUP', None)):
        if sig is not None:
            try:
                signal.signal(sig, handler)
            except (ValueError, OSError):
                pass


def shot(path, seconds, look=None, size=(1280, 720)):
    """Simulate `seconds` at 120 Hz and save one frame (offscreen) to path. look: cursor in skeleton units."""
    win = Viewer(visible=False)
    m = win.model
    m.enter_idle()
    m.ctrl.end_intro()
    if look is not None:
        m.ctrl.cursor(look)
    for _ in range(int(seconds * 120)):
        m.update(1 / 120)
    ctx = win.ctx
    fbo = ctx.framebuffer(color_attachments=[ctx.texture(size, components=4)])
    with fbo.activate():
        fbo.clear(color=(255, 255, 255, 255))
        m.draw(win.frame_view(size))
    img = Image.frombytes('RGBA', size, fbo.read(components=4)).transpose(Image.FLIP_TOP_BOTTOM)
    img.convert('RGB').save(path)
    win.close()


def main():
    args = sys.argv[1:]
    if '--shot' in args:
        path = args[args.index('--shot') + 1]
        seconds = float(args[args.index('--time') + 1]) if '--time' in args else 1.0
        look = tuple(map(float, args[args.index('--look') + 1].split(','))) if '--look' in args else None
        shot(path, seconds, look)
        return
    win = Viewer()
    tune_gc()
    platform_window.on_quit(win.quit_requested)
    _quit_signals(win)
    try:
        arcade.run()
    finally:
        win._shutdown()                              # (an error in the loop: the helpers still go)


if __name__ == '__main__':
    main()
