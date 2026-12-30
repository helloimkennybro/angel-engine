# Voice

The production TTS for the desktop companion. It runs as its own process and streams WAVs to the app, one per
same-emotion run of sentences (a short untagged answer is usually a single take), so the 100 fps render loop
never waits on it.

The code here belongs to the engine and holds no character. It voices whichever character the app plays (the
`CHARACTER` environment variable the app sets, default `yuuka`), reading that character's voice files from
`characters/<id>/` through its `character.json` "voice" section. The models are shared, in `engine/models/`.

## Run

The app starts it automatically (`python3 run.py`). To exercise the voice process alone:

```bash
CHARACTER=yuuka python3 engine/voice/voice_server.py   # JSON lines on stdin/stdout; "ready" when the model is warm
```

The app side is `voice_worker.VoiceService` (in-process), which spawns `voice_server.py`.
Use `--no-voice` on `run.py` to skip loading it.

## Layout

```
voice_worker.py       in-app service: spawns the server, relays chunks as controller commands
voice_server.py       the TTS process: sentence split into same-emotion runs, emotion tags, presence EQ, level, audit
tts/
  character_files.py  where things are: engine/models, the character's voice files, data/voice
  tts_engine.py       TTSEngine: load, synthesize(text, refs, caption) -> 48 kHz audio (PyTorch; Windows, Linux, a picked voice)
  speechcpp_engine.py SpeechCppEngine: the same model through speech.cpp (C++/ggml, Metal); the Mac's voice.
                      ~3-4x faster per sentence than PyTorch on the M5, blind A/B indistinguishable (2026-12-30);
                      slower than PyTorch on a Windows processor (bench-voice), so the Mac only for now.
                      ANGEL_VOICE_ENGINE=torch|speechcpp overrides; if speech.cpp fails, PyTorch takes over.
  emotion.py          EmotionVoice: (emotion, intensity) -> reference clips + caption + emoji
  verify.py           read-back audit (kotoba-whisper), runs after playback
                      (not for say(..., audit=False), e.g. touch lines; held while the app sends `quiet`)
  transcription.py    kotoba-whisper wrapper
  runtime/            audio I/O, breath restoration, caches, codec op, student encoder, ref latents
vendor/               patched Irodori/DACVAE inference code + compat shims
```

Elsewhere:

```
engine/models/                    Irodori-TTS, Semantic-DACVAE codec, kotoba-whisper ASR (shared)
  speech.cpp-0.20.3/bin/          speech.cpp's program (its pack unpacks it)
  Irodori-TTS-v4.1-Small-MF-GGUF/ the model + codec as one GGUF; voices/ = her clips as speech.cpp voice files
                                  (clips/ one per clip, encoded once in the background; sets/ joined per emotion)
characters/<id>/voices/           the character's recordings (zero-shot references)
  voice.json                      neutral + 21 emotions: refs, caption, emoji; _clip_name (ref -> file), _warmup line
  breath.json                     breath-restoration bands / gains, measured from the recordings
  ref_latents.safetensors         precomputed reference latents (keyed by file name + sha256)
  clip_metadata/                  clip manifest used to pick reference clips
data/voice/                       generated chunks and audit WAVs (created and cleaned at runtime)
```
