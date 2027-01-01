# Angel Engine: manual

## In the main window
| Do this | What happens |
|---|---|
| Drag the mouse over her head | Headpat (hold and stroke) |
| Click her head | A pat; keep clicking and she reacts, then complains (chest touch exists only on characters marked as adults, like Camellia) |
| Move the cursor | Her eyes follow it (Settings > Character turns this off) |
| Scroll / right-drag | Zoom / move the view (Settings > Appearance > Reset view) |
| Type in the bar, Enter | Chat (needs a brain: Settings > Model) |
| `B` | Room background on / off |
| `Esc` | Leave the text box, close a panel, quit |

The top-left button opens your conversations. The cog at the top right opens Settings.

## Settings
- **General**: speech card, keep chats, subtitles (English / Japanese / Both / Off).
- **Appearance**: room background, fullscreen, camera reset, accent colour.
- **Scene**: your own background picture, your own music (loops under everything), music volume.
  Pictures: png, jpg, webp. Music: mp3, ogg, wav, flac, m4a. "Use room" / "Use default" go back to hers.
- **Voice & Mic**: speak replies, volumes, microphone, **Voice quality**: Full (the default and the one checked by ear), 8-bit,
  6-bit or 4-bit, the same four as her brain. Mac: F16, Q8_0, Q6_K, Q4_K on speech.cpp. PC: Full FP32 on PyTorch; 8-bit is int8 on
  PyTorch on a processor, or Q8_0 on speech.cpp with an NVIDIA card; 6 and 4-bit are Q6_K and Q4_K on speech.cpp (a 21 MB download).
  Only Full is checked by ear.
- **Character**: eye follow, touch reactions, **Open Studio**. (Outfits are picked in the Library.)
- **Model**: choose the brain (local model or an API).
- **Advanced**: **Brain quality** (her default brain at Full (16-bit), 8-bit, 6-bit or 4-bit, the default; bigger is a little
  smarter, but slower and it needs more memory and a download; Full needs 24 GB of memory and is hidden below that. Mac: MLX bf16,
  8, 6, 4-bit; PC: GGUF BF16, Q8_0, Q6_K, Q4_K_M; hidden when she runs another model or an API), interface size and text size, glass effects on/off, smooth edges (restart), frame rate (30-120), skip the opening, speech-card
  typing speed and how long it stays, zoom limit. All apply at once except smooth edges.

## Studio (Settings > Character > Open Studio)
The editor opens inside the app window (press **Back to chat**, top left, to return). Everything you change is saved to
`data/overrides/<character>.json` and applies at once. "Reset" next to any value (the orange dot) or "Reset every area"
puts the shipped value back. The shipped `character.json` is never touched unless you edit it on the JSON tab
(a `.bak` copy is made first).

Tabs, like a browser's (ten of them). At the right end of the tab strip: **Undo**, **Redo** and a red **Reset all** (see
"Undo, redo and the red button" below).

1. **Visual / Areas**: the rig's bones are drawn like Blender's. *Edit areas*: (adult characters) drag a chest circle to move where she
   can be poked, drag the white handle to resize it, `+ New area` adds a poke area on any bone (pick its bone,
   face, intensity, an animation clip and its own lines). *Test touches*: click her to try the real reactions.
   The head pat area has margin sliders. Bones / Labels toggles are at the top left of the picture.
2. **Reactions / Lines**: the lines she says per place (head, your own areas; chest on adult characters) and how often she was touched
   (tier). Add, delete, or "Try it" (the line plays and her face reacts). `[emotion 0.6]` at the start of a line
   sets her face and voice tone.
3. **Animations / Clips**: every animation in the rig with play and add buttons; build a clip (animations played in
   order), save it, attach it to an area on the Visual tab.
4. **Pose / Keyframes**: move the rig yourself, like Blender, and save it as an animation. Click a bone (in the picture
   or the bone list), pick Rotate / Move / Scale (`R`, `G`, `S`) and drag: a key is written at the playhead (auto-key).
   The timeline at the bottom shows the keys: drag the ruler to scrub, drag a diamond to retime it, click one to pick it.
   Every key says how it eases into the next: Linear, Constant (hold), Bezier, Sine / Quad / Cubic / Expo / Back, or
   *Custom bezier* with your own handles. `Space` plays, `Cmd+Z` undoes, `Backspace` deletes the picked key, `I` keys every
   channel of the bone. Name it and press Save: it becomes a file in `characters/<id>/animations/<name>.json` and shows up
   in Animations, clips and touch areas like any shipped animation. *Play on her* shows it with her own face and gaze.
   The bottom of the panel also holds **her animation roles**: which animation plays for intro, idle, look, pat and so on.
   **Shipped animations**: the list below the roles. Click one ("Open") and every bone track of her own motion becomes keys
   you can move, retime and ease; her face, eyes and slots keep playing from the shipped one. With *Open them in place* off
   you get a copy (`Idle_01_copy`); on, saving **replaces the shipped animation everywhere she plays it**, and deleting the
   saved file (Delete, or Undo) brings the shipped one back. Face-only animations (the `_A` ones) have no bones to edit.
5. **States / Behavior**: her animation controller's state machine as data. A 6 x 6 grid of ticks says which state may
   go to which (idle, listening, thinking, speaking, reacting, interrupted); below it, where she goes after speaking,
   after a touch reaction (back to what she was doing, or a fixed state) and after an interruption, how long she keeps
   listening before returning to idle (0 = for ever), and per state how often she blinks and what her eyelids and
   brows do. Her own exits can never be blocked: if a table forbids a way out she falls back to idle. A button puts every
   shipped value back.
6. **Mind / Persona**: who she is, how she speaks, the language rule, her fixed rules, her sampler settings (randomness,
   top p, longest reply...), the example replies she imitates, and the words the app shows. A sampler value set here wins
   over Settings > Model for her. Click away or press Enter to keep an edit; the orange dot gives the shipped text back.
7. **Voice / Datasets**: the voice cloner. *How she sounds*: quality steps, speaking pace, reference length, warm-up line.
   *Emotion*: each emotion's delivery caption, style emoji and reference clips (add from the library with "+ ref", ✕ to drop,
   ▶ to hear a clip). *Clip library*: her recordings and yours. *Your datasets*: add audio files (a second or longer, one
   speaker) under a dataset name; a dataset that is switched on adds its clips to the pool every reference is topped up from,
   which is how you blend in another voice or give her more of her own. Everything is saved to `voices/voice.user.json` (the
   shipped `voice.json` is never edited) and applies from her next sentence, no restart.
8. **Tuning / Numbers**: every number the animation controller, touch, expressions, eyes, lip-sync, chest (adult characters) and camera
   use, as sliders with notes. Changes apply live. Items marked "(restart)" change the jiggle mesh and need a
   restart of the main window.
9. **App / Interface**: how the interface looks and moves, as multipliers of the shipped look (glass refraction, bevel,
   colour fringe, frost, tint, highlights, rim, shadow; panel and speech-card speed), plus **Interface size** and **Text
   size** (0.8 to 1.6 times; the first scales panels, buttons and words together, the second only the words). Saved to
   `data/ui_params.json`, live in the app window. The Studio window itself is not scaled.
10. **JSON / Text**: edit the raw data. *My tweaks* is only what you changed; *character.json* is the whole file.
   `Cmd+S` applies.

### Undo, redo and the red button
`Cmd+Z` / `Cmd+Shift+Z` (or the two round arrows at the top right) undo and redo any edit in any tab: overrides, the interface
look, the voice layer, animation files, added or removed voice clips (a removed clip is kept in `characters/<id>/.trash/`
until the next Studio start, so Undo brings the audio back) and the raw JSON. Edits made within about a second of each other
on the same thing are one step. In the Pose tab `Cmd+Z` first undoes the keys of the animation you are editing.
**Reset all** (red) asks twice: the first click arms it for four seconds, the second puts everything back to what ships. A
copy of your tweaks is written to `data/backups/<character>-<time>.json` first, and the reset itself can be undone. It does
not delete audio files you added, and it never touches `character.json`. History lasts as long as the Studio is open.

**The rule of the editors:** they change data, never the program. Every write goes through `engine/safe_io.py`, which
only accepts data files (json, text, audio, images) inside `characters/` and `data/`; a `.py` file or a path in `engine/`
is refused. Deleting a tweak (the orange dot, or "Reset") always returns to what ships.

### Custom animation files
`characters/<id>/animations/<name>.json`, written by the Pose tab and readable by hand:
`{"format": 1, "name": "wave", "duration": 2.0, "loop": false, "bones": {"L_Arm": {"rotate": [{"t": 0, "v": 0, "i": "linear"},
{"t": 0.5, "v": -35, "i": "sine_out"}], "translate": [{"t": 0, "x": 0, "y": 0}], "scale": [{"t": 0, "x": 1, "y": 1}]}}}`.
Values are relative to the bone's setup pose; `i` is the easing into the next key (`linear`, `constant`, `bezier`,
`sine_in` ... `back_in_out`, or `custom` with `"h": [x1, y1, x2, y2]`). A file with the name of a shipped animation is
skipped unless it says `"replace": true`. A file may also say `"base": "<shipped animation>"`: its bones then come only from
the file and everything else the shipped animation does (face, slots, constraints, events) is kept from it.

## Adding another character
Copy `characters/yuuka/` to `characters/<name>/`, replace the rig files, and edit `character.json` (joints,
animations, touch areas). The Studio edits it from there. See `docs/HANDOFF.md` ("Modular rehaul").

## Library: install and remove characters

Settings > Library shows every character as a card with her picture. Search by name, filter by All / Installed / Available.
- **Use**: switch to an installed character (the app reloads her rig, voice and touch map).
- **Install**: download a character from the catalog (progress on the card, **Cancel** stops and keeps what was downloaded).
- **Remove**: deletes the character. Press once to arm it ("Sure?"), again to confirm. The character in use and the built-in ones cannot be removed.
- **Add file**: install a package zip you already have.
How packages work and how to make one: `docs/PACKAGES.md`.

## Model list

Settings > Model shows each language model as a card: a cover, its size and runtime, a bar for how much of your memory it needs, and a
check when it is installed. Click a card to select it, then Download and Load.

## Lecture mode

Settings > Voice & Mic > **Lecture mode** (off by default; it needs "Speak replies" and a loaded voice). She talks at length, in her own
voice and personality, about whatever you said: a natural ramble (opinions, reactions, tangents), **not a lesson**: no math, science or
step-by-step teaching unless you explicitly ask her to teach or explain something. The lines are in the usual `[emotion level] 日本語 ⟨⟩ English` lines, and **starts speaking after the first line or two,
while the model is still writing the rest**. Her face follows each line, and the card shows the line she is saying with its subtitle.

- **Stop her:** Cmd+. (Ctrl+. on Windows/Linux). The model stops writing, the voice stops, she goes back to listening.
- **How it stays smooth:** the model and the voice share the GPU, so the model is held back while a line is being voiced and while she
  is three lines ahead of her own voice (`LEAD_LINES` in `engine/app/main.py`).
- **Loops:** small models start repeating in long answers. A line that is mostly something she already said is not said again, and
  after two such lines in a row the model is stopped and the lecture ends there (`engine/app/lecture.py`).
- **Subtitles while she writes:** the English comes from a small translator that never competes with the model for the GPU: LFM2-350M
  (MLX, Apple silicon) when the model is idle, and opus-mt-ja-en on two CPU threads while it writes (loaded shortly after start, never
  in the middle of a reply). `ANGEL_SUBTITLES=brain` turns the translator off (the model then writes both halves).
- **Thinking:** while a reply is being written she keeps following the pointer and plays her usual look animation; a pat during it is
  taken (hand, face) but she says no pat line, and none is kept for later.
- **Length:** up to about 1,500 tokens (`LECTURE_TOKENS`); the instruction to explain at length goes with your question, not into her
  persona, so the model's cached prompt is untouched.

## How she moves while she talks

Two styles, chosen per character in `character.json` > `controller_tuning` (Studio > Animation timing shows the switch and the numbers):

- **Gestures** (`"POSTURE_SPEECH": false`, the default): the rig's `Talk_0N` animations one after another, body and face (their face
  parts close her eyes, move her brows and change the mouth drawing, and the gestures drift her gaze). Always moving.
- **Posture** (`"POSTURE_SPEECH": true`; both Yuuka outfits): no talk animations. Her face stays on the user, and now and then her
  body does one passage of the SAME body motion as those gestures, without the face. The first comes `POSTURE_FIRST` seconds after she
  starts speaking, then one every `POSTURE_GAP` seconds (counted from the end of the last; a passage is 5-8 s, so she moves roughly
  a third of the time). `"SPEAK_GLANCES": false` keeps her eyes on you the whole time (no look-aside, not even the emotion's own).
  The lipsync mouth and her natural blinks are unchanged.

The passages are animation files in the character's **`clips/`** folder, cut out of her `Talk_0N_M` gestures by
`python3 tools/make_posture_clips.py <character id>`: the same bone motion, minus the bones of her face (eyes, brows, mouth, lashes,
lids, blush, sweat; `--skip` changes that, e.g. add `|head|neck` to keep the head still). The tool picks passages where the body moves
most and starts and ends slowly, and replaces the `clips/posture_*.json` files each time you run it. Open any clip in the Studio's
Pose tab under *Shipped animations* (a copy, or in place; deleting your edit brings the original back), or write your own and add its
name to `POSTURE_CLIPS`. "Reset all" leaves the shipped clips alone. The clips load when the app starts.
