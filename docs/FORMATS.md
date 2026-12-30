# Rig formats

Angel Engine runs two families of 2D rig. A character's `character.json` says which one in its `rig` section; the registry in
`engine/rig/formats.py` maps that to the code that runs it, and the same registry is what the package manager asks before it installs a
character ("is this a rig the engine can run?").

| Format | Family | Status | Notes |
| --- | --- | --- | --- |
| Spine 3.6, 3.7, 3.8 (`.skel` / `.json`) | spine | built | binary and JSON both; each version's binary is compared against its own JSON export (26 checks each, 0 failures) |
| Spine 4.0, 4.1, 4.2 (`.skel` / `.json`) | spine | built | same comparison (28 checks each, 0 failures); 4.2 includes physics constraints |
| DragonBones 5.x (`_ske.json` + `_tex.json` + texture page) | spine | built | converted into a Spine 3.x skeleton when loaded (`engine/rig/dragonbones.py`) |
| Live2D Cubism 3 / 4 / 5 (`.moc3` + `.model3.json`) | cubism | built | moc3 versions 1-5, physics, expressions, motions, clipping masks |
| DragonBones binary (`.dbbin`) | - | recognised, not read | re-export as JSON from DragonBones Pro |
| Live2D Cubism 2 (`.moc`) | - | recognised, not read | the file layout is not publicly documented; re-export from Cubism Editor 3 or newer |
| Spriter, Inochi2D, Rive | - | recognised, not read | a plain "not supported yet" message, never a crash |

Pass `python3 -c "from engine.rig import formats; print(formats.support_table())"` for the live table.

## What "the spine family" means

Everything that is not Cubism is run by the Spine runtime (`engine/rig/spine*.py`): the controller, touch regions, the Studio and the state
machine all talk to its skeleton. A format joins the family by being **converted to that skeleton when it loads**, so a new format needs a
reader, not a new engine. DragonBones does exactly that.

### DragonBones conversion

`engine/rig/dragonbones.py` turns the skeleton into a Spine 3.x JSON document in memory and hands it to `spine38_json.from_document`:

* bones with their inherit flags; slots with colour, blend mode and the shown display
* image displays and meshes, plain and weighted (the per-bone bind matrices are derived from `slotPose` / `bonePose`)
* IK constraints
* bone animation (translate, rotate, skew, scale) with stepped, linear and bezier curves; slot animation (display switch, colour);
  mesh deform (`ffd`, plain and weighted); z-order animation
* the atlas: `_tex.json` becomes a Spine atlas, including rotated and trimmed parts

DragonBones is y-down with clockwise-positive angles, Spine is y-up with counter-clockwise ones, so every local transform is conjugated by
`diag(1, -1)`.

Not carried over: skew on image displays (a Spine region has no shear), IK animation, events, sub-armatures and animation blending actions.
A numeric `tweenEasing` other than 0 becomes an approximate ease curve. Anything skipped is reported by
`dragonbones.convert(path)` (its second return value) rather than dropped silently.

In a character package:

```json
"rig": {"format": "dragonbones", "skeleton": "rig/body_ske.json", "atlas": "rig/body_tex.json"}
```

## Region-only rigs

A rig whose attachments are all images (regions) rather than meshes, which is common for DragonBones and older Spine exports, used to
draw nothing: the draw loop only accepted meshes. It draws regions now.

## Verified with

* `tools/_work/spine_json_test.py <dir>`: JSON against binary for a Spine version's example export.
* `tools/_work/dragonbones_test.py <dir>`: four official DragonBones samples (a weighted body with deform animation, IK mechas): detection,
  atlas, every animation poses to finite vertices and actually moves the rig, weighted meshes, deform timelines and IK came through.
* `tools/_work/dragonbones_render.py <name_ske.json> <out.png>`: a CPU render of each animation at four times (contact sheets
  `images/240_dragonbones_body.png`, `images/241_dragonbones_mecha.png`).

The sample files are Esoteric Software's and the DragonBones team's own example data, kept in a scratch directory and **not** shipped with
the engine.
