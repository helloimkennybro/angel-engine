# Live2D (Cubism) characters

A character whose `character.json` has `"rig": {"format": "cubism", ...}` is a Live2D model. Everything else (chat, voice,
brain, Library, touch lines, the speech card, Settings) works the same as for a Spine character. What differs is the
actor: `engine/rig/vtuber.py` (`VTuberModel` + `VTuberController`) instead of the Spine `Model` + `AnimationController`.

## What is in the engine
| file | what |
|---|---|
| `engine/rig/moc3.py` | reader for `.moc3` (v5 layout from OpenL2D/moc3ingbird, Free Development Public License 1.0-US) |
| `engine/rig/cubism.py` | evaluator: parameters -> keyform blend -> warp / rotation deformers -> mesh points, opacity, draw order, colours. Only deformers and meshes whose inputs changed are recomputed each frame |
| `engine/rig/cubism_gl.py` | OpenGL renderer: batches, blend modes, clip masks (a 2048 mask atlas), multiply / screen colours |
| `engine/rig/cubism_physics.py` | `.physics3.json` pendulum chains, as Cubism's own framework runs them |
| `engine/rig/cubism_anim.py` | `.motion3.json` playback, `.exp3.json` expressions, blink, breath |
| `engine/rig/vtuber.py` | the actor: gaze, emotions -> parameters / expressions, lip-sync, touch hull, the same command surface as Yuuka's controller |
| `engine/rig/vtuber_presence.py` | the VTuber-only "someone is there" layer (below) |

References: the behaviour follows Live2D's Cubism Web Framework (Live2D Open Software License; the Cubism SDK Release
License also applies to businesses with more than 10M JPY yearly revenue). No Live2D code is copied; the maths is
reimplemented in Python.

## character.json
`rig` (model, physics, expressions folder, motions), `vtuber` (below), `stage` (`START_ZOOM`, `BACKGROUND`, room),
`touch.PLACES: ["head"]`, `expression.EMOTIONS` (names the brain may use), `lines.json`, `card`, `persona`, `brain`.
No `music`, `voice` or Spine sections are needed. `vtuber` keys: `world_scale`, `look_reach`, `look_omega`,
`look` (degrees of head / eye / body per full look), `think`, `head_parts` / `body_parts` (part ids whose meshes make the
touch hulls), `breath`, `params` (override the standard parameter ids), `emotions` (emotion -> parameter offsets and
expression files), `draw_after` ({mesh: reference}: a draw-order fix for a part the file buries), `presence` (below).

## Presence (the state machine that makes her feel there)
Eyes lead and the head follows past a dead zone; micro-saccades; four attention modes from how long the cursor has been
still (`track` -> `attend` -> `drift` -> `away`: her gaze wanders between points of interest and returns to you, then
relaxes); a blink on a big gaze shift; a lean into a turn and a slow sway on the head-roll input; a thinking tilt toward
the glance. All numbers are in `vtuber.presence` (see `Presence.DEFAULTS`). Headless tests: `tools/_work/presence_test.py`.

## Lessons from the format (so nobody re-learns them)
* UVs are already in image-row order: do not flip v.
* All draw-order values are 500: the real order is the sequence in the draw-order group list.
* A rotation deformer under a warp takes the warp's turn from the warp's UP axis, not its x axis: under a mirrored warp
  the x axis reads as a 180 degree turn and hangs a hand upside down.
* Clip masks matter (the face contour mesh is a mask source; unmasked it shows as a beige outline).
* `ParamAngleZ` often has no mesh bindings: the model's physics turn it into `ParamBodyAngleZ`. Drive the input.
* A physics output overwrites its parameter every frame; never write a parameter that physics outputs.

## Testing
`tools/_work/cubism_raster.py` (CPU reference render), `vtuber_shot.py`, `vtuber_look.py`, `vtuber_behavior.py`,
`vtuber_reply.py`, `vtuber_switch.py`, `vtuber_perf.py` (all in the real window; run through `run1.sh`).

## Not yet
Glue, blend shapes, the Studio for Live2D (it declines politely), Live2D editing in the Library.
