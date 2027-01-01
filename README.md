# Angel Engine

> **v1.1.1, a fan project made for fun.** Builds for macOS (Apple silicon) and Windows are on the
> [Releases](../../releases) page; known problems are listed in `docs/RELEASE_NOTES.md`.

**Made for Blue Archive fans first.** Angel Engine starts with Hayase Yuuka (both her outfits ship with the app) and Blue Archive's
Constant Moderato and Aoharu as its menu music. It will expand to characters from other games and creators later: the Library
(the CPM catalog) already has Camellia from Wuthering Waves, whose model you get yourself from her creator's BOOTH page.

![Yuuka in Angel Engine](docs/screenshots/01_yuuka.jpg)

| | |
|---|---|
| ![MomoTalk: text her, she texts back](docs/screenshots/02_momotalk.jpg) | ![The Seminar Ledger: she comments on your spending](docs/screenshots/03_seminar_ledger.jpg) |
| **MomoTalk.** Text her; she texts back without speaking. | **Seminar Ledger.** Log what you spend; she has opinions. |
| ![Pajama Yuuka with her violet colours](docs/screenshots/04_pajama_momotalk.jpg) | ![The Library, sorted by category](docs/screenshots/05_library_categories.jpg) |
| **Her colours.** The app follows whoever is on screen. | **The Library.** Characters sorted by where they're from. |

**Install:** Mac with Apple silicon, macOS 14+: open `AngelEngine-macos-arm64.dmg` and drag the app to Applications. Windows 10/11: run
`AngelEngine-windows-x64-GPU-Setup.exe` on a PC with an NVIDIA graphics card, else `AngelEngine-windows-x64-CPU-Setup.exe`. The first start shows one window that downloads her files, voice, brain and subtitles (about 10 GB).

An embodied AI character companion for the desktop: an animated, voiced 2D character you chat with, roleplay with and study with.
The same character talks, remembers, reacts to touch, speaks aloud in a cloned voice and tutors, in one window.

- **Characters are packages.** Spine 3.8/4.2 and Live2D Cubism (moc3 v5) rigs load through one interface; each character has its own
  personality, touch map, reactions, lines, voice and memory. Install more from a CPM catalog (Settings > Library), sorted by
  the game or series they are from.
- **Docks and colours per character.** Each character can bring small apps of her own (Yuuka: MomoTalk to text her, and the Seminar
  Ledger for your spending) and her own accent colour. The engine ships the dock types; a package fills them in with JSON only.
- **Nothing protected ships in this repository.** Art, rigs, voices and music are fetched by the asset downloader from the links
  in each character's `assets.json`, or imported from an archive you got from the creator's shop. See `docs/PACKAGES.md`.
- **Local by default.** The brain (a small local model), the voice and the chats all run and stay on your computer.

## How it was made

AI is involved heavily with the coding process. This started as a joke for a birthday present for my friend. And I wanna prototype it fast, so this is how I made Angel Engine. All progress are supervised (By me) and checked and verified before sent to release.

## Quick start

1. `pip install -r requirements.txt` (Python 3.12; Windows with an NVIDIA GPU: install torch's CUDA build first, see the file).
2. `python3 run.py` (`py run.py` on Windows). First run: a window asks before it downloads Yuuka's files and the AI models.
   Add `--no-voice` to skip the voice, `--character <id>` to open another character.
3. `docs/MANUAL.md` is the user guide; Settings > Library installs more characters.

Where your data lives: `data/` (chats, settings) and `characters/`. `ANGEL_DATA_DIR` and `ANGEL_CHARACTERS_DIR` move them.

## Credits and licences

Angel Engine's own code, and its own logo and icons (`assets/brand/`), are under the MIT licence (`LICENSE`).
It does not cover anything listed below, which keeps its owners' terms.

Yuuka (Blue Archive) belongs to Nexon Games / Yostar; this is a fan project and her files are never redistributed here.
Camellia (椿) is by shibutani (渋谷芒): free on BOOTH, no streaming, monetization or resale, never mirrored by this project.
Voice synthesis builds on Irodori-TTS and Semantic-DACVAE (their licences are in `engine/voice/vendor/`); the font is M PLUS Rounded 1c (OFL).
The apps include an `ffmpeg` program (GPL; licence texts, build details and source links in `docs/third_party/ffmpeg/`).

---

## Developer notes

Run: `python3 run.py` on macOS, `py run.py` on Windows (add `--no-voice` to skip loading the TTS,
`--character <id>` to play another character folder; default `yuuka`).
Install: `pip install -r requirements.txt` (Windows + NVIDIA: torch's CUDA build first, see the file).
OS-specific window code (title bar, 16:9 resize lock) lives in `engine/app/platform_window.py`: macOS, Windows, fallback.

UI (`engine/app/ui.py`): ☰ chats drawer (new chat, search, history), ⚙ settings (General, Appearance, Voice & Mic,
Character, About), a speech card above the chat bar, and the chat bar (Enter sends; the mic records, and the voice
process transcribes it into the box). Until the LLM brain exists she speaks what you type. Chats and settings are
saved in `data/` (JSON).

Further reading:
- `docs/HANDOFF.md`: architecture
- `docs/PHASE4_REPORT.md`: voice enhancement
- `docs/VOICE_HANDOFF.md`: voice history and design notes

## Progress

| Phase | What | Status |
|---|---|---|
| 1 | Version-dispatched Spine 3.8/4.2 runtime in pure Python + numpy, arcade/pyglet viewer at a steady 100 fps, zoom/pan, opening cutscene | done |
| 2 | Animation controller: behavior states (idle, reacting, listening, talking…), gaze that follows the cursor, blinking, head pat reactions (chest touch and chest physics only for characters marked as adults), emotions with intensity on the face; thread-safe command queue for background workers | done |
| 3 | Voice: Japanese TTS (Irodori-TTS) cloned zero-shot from her game clips, 19 emotions, sentence streaming in a separate process; Japanese lip-sync from loudness + kana | done |
| 3.5 | Smoothness pass: spring-damped gaze, transitions matched to the original animations' motion, lip-sync closures placed on the actual pauses (っ) | done |
| 4 | Voice enhancement: 22 voices, closer identity, clearer emotional differences, muffle removed, long-session stability measured | done ([report](docs/PHASE4_REPORT.md)) |
| 4.1 | Pronunciation accuracy: each sentence is read back by ASR; a mismatch is recorded (and regenerated only for silence). 89.2% → 99.2% exact on the 130-sentence set | done (see `docs/VOICE_HANDOFF.md`); held-out set next |
| 5 | Brain: an LLM in a background worker that answers, picks emotion + intensity, and supplies the kana reading for exact lip-sync | next |
| 6 | English subtitles over the scene | planned |
| later | Voice listening review of every emotion, mid-answer emotion blending, a trained speaker / emotion adapter if the tooling becomes available | planned |

## Layout

The engine holds no character; each character is a folder it plays.

```
run.py                  starts the app (python3 run.py [--character <id>] [--no-voice])
engine/                 the engine: runs any character folder, contains none
  app/                  window + render loop (main.py), UI, music, OS window code
  rig/                  Spine 3.8/4.2 runtime, chest physics (adult characters only)
  behavior/             animation controller, expression, eyes, lip-sync, touch (+ its worker process)
  voice/                voice service (voice_worker.py), TTS process (voice_server.py), tts/ engine, vendor/
  models/               the voice models, shared by every character (local, 4.7 GB)
  pack.py               loads characters/<id>/ and hands each module its values (configure)
characters/
  yuuka/                one character, everything that makes her her:
    character.json      rig files and joints (bones, slots, drawings, animations the engine drives), faces,
                        emotions, blink shapes, gaze, framing, touch tuning, UI text, voice
    lines.json          touch lines (300) and spam lines (200)
    rig/                Spine skeleton, atlas, pages
    voices/             her recordings (zero-shot references), voice.json (emotion presets), breath.json,
                        ref_latents.safetensors, clip_metadata/
    music/              menu.mp3
    reference/          reference art
data/                   saved chats and settings; voice/ (generated speech, audit) (created at runtime)
docs/                   handoff and phase reports
images/                 numbered renders and comparison figures
```

A new character: copy `characters/yuuka/` to `characters/<id>/`, swap the rig, recordings, lines and music, and
edit `character.json` to the new rig's names (`joints`, `animations`, faces) and tuning. A misspelled
setting fails loudly at start. The engine understands Spine 3.8 and 4.2 rigs; a Live2D rig would need its runtime added
under `engine/rig/`.

## Principles

- The render loop stays at 100 fps. Anything heavy (TTS, analysis, future LLM calls) runs off the main
  thread and talks to the controller only through rid-tagged commands.
- The original Spine animations define how she moves; code blends and drives them rather than inventing motion.
- No new dependencies without a reason; the installed stack (torch on MPS, transformers, scipy, arcade) does the work.
- Changes are measured before and after; results are reported as measured, including failures.

## Note on the voice

The voice is cloned from a real voice actress's recordings. Generated audio is for private use only, per the
model's ethical terms. It carries no SilentCipher watermark, because that package isn't part of the project.

---

# The voice (`engine/voice/`)

Japanese TTS with zero-shot cloning from her game clips and emotion control. It runs in its own process and
streams same-emotion runs of sentences into the controller / audio / lip-sync path (a short answer is usually
one take), so it never blocks the render loop.
- **Phase 3** built it.
- **Phase 4** tuned identity, expressiveness and sound quality.
- **Step 1** added the read-back check.

## Models (local, `engine/models/`, shared by every character)

| What | Files | License |
|---|---|---|
| Irodori-TTS v4.1-Small-MF (0.77 B, MeanFlow DiT, 48 kHz) | `Irodori-TTS-v4.1-Small-MF/` (3.1 GB) | MIT + ethical terms: no impersonation without consent |
| Semantic-DACVAE-Japanese-32dim (audio VAE codec) | `Semantic-DACVAE-Japanese-32dim/` (430 MB) | MIT |
| kotoba-whisper v2.0 (ASR: dataset tools and the read-back check) | `asr/` (1.4 GB) | Apache-2.0 |

Each model folder keeps its own model card (`README.md`) with the full license and usage terms.

**Vendored inference code** (`vendor/`, each with its LICENSE file):
- **Irodori-TTS** (MIT) and **DACVAE** (Apache-2.0).
- **`vendor/compat.py`** stands in, using ffmpeg, scipy and torch, for packages the code expects but the
  project doesn't have: torchaudio, audiotools, einops, dacvae.
- **Changes to the vendored files:** imports patched; fp16/bf16 allowed on MPS.
- **Unused:** Irodori's LoRA path, because it needs `peft`, which isn't part of the project.

## Files

See `engine/voice/README.md` for the full layout. Runtime entry points:

```
engine/voice/voice_worker.py   in-app VoiceService: starts the server, relays chunks as controller commands (rid-tagged)
engine/voice/voice_server.py   the TTS process (JSON lines on stdin/stdout): sentence streaming, cancel, presence EQ, audit
engine/voice/tts/              TTSEngine, EmotionVoice, read-back verifier, audio/runtime helpers;
                               character_files.py finds the playing character's voice files
engine/voice/vendor/           patched Irodori/DACVAE inference code + compat shims
engine/models/                 Irodori-TTS, Semantic-DACVAE codec, kotoba-whisper (shared)
characters/<id>/voices/        the character's recordings, voice.json (22 voices), breath.json, ref latents
data/voice/                    playback chunks and audit WAVs (created and cleaned at runtime)
```

## Emotions

neutral, happy, excited, amused, playful, curious, confused, skeptical, embarrassed, shy, annoyed,
frustrated, impatient, disappointed, concerned, relieved, surprised, confident, stern, warm, reassuring,
concentrating.

Each has three parts in `characters/yuuka/voices/voice.json`:
- **refs:** her clips that carry the emotion. Picked from transcripts and measured pitch / energy, not yet
  confirmed by listening (excited, annoyed and reassuring were added in Phase 4 the same way).
- **caption:** a Japanese description of the delivery only (for example 苛立った様子で、不満げに話している。).
  The model card warns that a caption contradicting the voice destabilizes the audio.
- **emoji:** Irodori's style emoji (😠 🫣 😊 …), placed at the start of each sentence.

**Intensity:**
- **Above 0.75:** the emotion's clips are the whole reference, with とても and a doubled emoji.
- **0.35 to 0.75:** neutral clips top up the emotion's clips, so the emotion's share of the reference rises
  from 50% to 100%.
- **Below 0.35:** the reference is the neutral set (~30 s), and the caption is softened with 少し.

Unknown emotions fall back to neutral and out-of-range intensities are clamped, both with a logged warning.

**Face:** voice emotions without a face of their own show the nearest one: excited → happy,
annoyed → frustrated, reassuring → warm (`voice_worker.FACE`). Every voice emotion maps to a face emotion,
so a `feel` command from the voice can't be rejected.

**What moves the delivery.** CFG is distilled into this MeanFlow checkpoint and its sampler ignores
`speaker_kv_scale`. The working levers are:
- **Reference:** sets pitch and intonation. It is the strongest lever.
- **Caption + emoji:** mostly tempo and pauses.
- **Text and duration.**

Caption and emoji alone made emotions identifiable from prosody 24% of the time (chance 14%). Using the
emotion's own clips as the whole reference raised pitch separation between emotions from 2.7 to 7.7
(F-ratio). Emotional deliveries are slower than neutral: 4–9 mora/s against 9.7.

## Per sentence (voice_server)

All runs of an answer share one seed. Consecutive sentences with the same emotion are generated together as
one run (one continuous take), so a short untagged answer is usually a single WAV; only an emotion change starts
a new run. Each run goes through these steps:
1. **Generate** with the answer's seed.
2. **Presence EQ:** linear phase, +1.6 to +3.3 dB between 4 and 12.5 kHz. The codec's output was 2–4 dB
   short of her recordings there, which made it sound slightly muffled.
3. **Trim** to its voice, so runs join evenly.
4. **Level:** kept at −16 LUFS, with peaks ≤ 0.98.
5. **Pause:** 0.25 s after it, only when another run follows (an emotion change).
6. **Read-back check:** after playback, the finished WAV is transcribed and compared with the text.
   - **The comparison ignores:** punctuation and long-vowel marks; katakana counts as hiragana, digits as
     kanji, and laughs (ふふっ, えへへ, …) are dropped.
   - **On a mismatch:** it is recorded and the WAV kept for inspection; playback never waits for the check and
     the take is not regenerated.

## Use

```python
rid = app.voice.say('先生、また無駄遣いですか？', 'stern', 0.8, kana='せんせい、またむだづかいですか？')
```

`kana` is optional and only improves lip-sync; without it the mouth follows loudness alone. In the app,
**T** plays four test lines and `--no-voice` skips loading the voice.

## Measured (Apple M5, MPS)

| | |
|---|---|
| Model load / warm-up (background, neutral only) | 6 s + 1.5 s; other emotions encode on first use (~0.2–0.4 s); the window stays at 100 fps |
| First audio after `say()`, async read-back check | ~0.7 s (the check no longer sits on the critical path) |
| Pauses mid-answer | 0.25 s only at an emotion change; same-emotion sentences are one take |
| Read-back check per take | 1.14 s → 0.55 s with eager attention in the ASR (MPS's fused attention is ~3x slower in fp16); identical read-back on all 147 Step 1 takes |
| Real server, 16 answers after idle gaps, before → after that fix | first audio mean 1.98 → 1.59 s (worst 2.66 → 2.20); stalls 5 → 2 of 10 joins; exact 25/26 both |
| Generation speed (RTF) | 0.18–0.23 over that session, with no drift |
| Memory | DiT + codec ~5.8 GB MPS; server RSS 3.1 GB, no growth over 30 answers |
| Exact pronunciation, 130 sentences (16 lines × 5 emotions) | 89.2% without the check, 99.2% with it |
| Brightness 4–8 / 8–12 kHz vs her clips | −24.3 / −27.1 dB vs −24.6 / −27.8: matched within 1 dB |

The 99.2% applies only to the 130-sentence set. The held-out set hasn't been run yet, so 95% overall isn't
claimed.
