# Phase 4 — Voice enhancement report

Goal: bring the generated voice closer to Yuuka (identity), make emotions clearly distinct (expressiveness),
and remove anything that breaks immersion (muffle, buzz, glitches). Do all of it without replacing
Irodori-TTS, blocking the render thread or changing the app's architecture.

Every number below comes from a run made in this phase on an Apple M5 (MPS). Nothing was judged by
listening yet. (The listening set was deleted afterwards to keep the folder clean; `voice_bench.py` regenerates it.)

## 1. How it was measured

Benchmark: `voice_bench.py`, kept in the session scratchpad and not part of the project. Each
configuration synthesized the same set:
- **Sentences:** 先生、今日の予定はもう決まっていますか？ and この書類、明日までに確認しておいてください。
- **Emotions:** 7 (neutral, happy, stern, embarrassed, concerned, surprised, disappointed).
- **Seeds:** 2.
- **Total:** 28 clips, and 88 for the 22-voice run.

| Measure | How |
|---|---|
| Identity | No speaker-verification model is available, so this is a proxy. Each clip becomes the mean+std of kotoba-whisper encoder layer 12, standardized against a background set, and is scored by cosine to her centroid. Validated with 0% equal error rate between her held-out clips and other voices. Her own clips score 0.01 ± 0.14 and other Irodori voices −0.48 ± 0.07. Real recordings vs TTS confound it, so it is only used to compare configurations. |
| Pronunciation | Read back with kotoba-whisper; character error rate (CER) against the text. |
| Differentiation | YIN pitch, range, motion, phrase-final slope, rate, pauses and energy. Reported as per-feature F-ratio (between / within emotions) and as how often a nearest-centroid classifier names the right emotion on the held-out seed. With 2 seeds this percentage is noisy, roughly ±10 points. |
| Artifacts | On voiced frames:<br>• `hf4` / `hf8` / `hf12`: band energy at 4–8, 8–12 and 12–16 kHz relative to 0.1–4 kHz. Lower means more muffled.<br>• `floor`: noise in pauses.<br>• `buzz`: harmonic peakiness at 4–8 kHz.<br>• `flutter`: warble at 8–12 kHz.<br>• `clip`: clipped samples. |
| Speed / memory | Generation time per sentence, RTF, MPS driver memory, process RSS. |
| Long session | 30 answers back to back through the real `voice_server.py` process, with mixed emotions. |

Heavy runs were made at low priority with rests between clips, to keep the fanless laptop from throttling.

## 2. Baseline vs each change (28 clips each)

| Configuration | Identity ↑ | CER ↓ | Pitch F | Identifiable | RTF | hf4 | hf8 | hf12 | buzz | floor |
|---|---|---|---|---|---|---|---|---|---|---|
| Her recordings (reference) | 0.01 | — | — | — | — | −24.6 | −27.8 | −33.7 | 10.3 | −34.3 |
| Phase 3 start (emotion refs padded with neutral) | −0.273 | 2.6% | 2.7 | 50% | 0.189 | −27.1 | −29.9 | −34.4 | 10.3 | −38.5 |
| Emotion's own refs only (Phase 3 end) | −0.192 | 1.7% | 7.7 | 46% | 0.135 | −25.8 | −29.4 | −33.8 | 11.0 | −36.4 |
| + codec in fp32 | −0.191 | 1.4% | 8.7 | 61% | 0.187 | −26.0 | −29.3 | −33.3 | 11.0 | −36.5 |
| + 8 MeanFlow steps | −0.184 | **0.4%** | 5.9 | 61% | 0.156 | −26.3 | −29.7 | −33.8 | 11.1 | −36.5 |
| + 8 steps + presence EQ (**adopted**) | **−0.170** | 0.4% | 5.9 | 61% | 0.156 | **−24.3** | **−27.1** | **−32.7** | 11.0 | −36.6 |

Identity on this scale went from 42% of the way from other voices to her own clips, up to 63%.

**Adopted:**
- **8 MeanFlow steps** (`tts_engine.STEPS`). Read-back errors went from 1.7% to 0.4% and identity improved
  slightly. Artifacts didn't change, and each sentence costs about 0.1 s more.
- **Presence EQ** (`voice_server.presence`). The long-term spectrum of 28 generated clips, level-matched to
  her 75 recordings at 0.3–3 kHz, was short by:

  | Band | Short by |
  |---|---|
  | 4–5 kHz | 2.0 dB |
  | 5–6.3 kHz | 2.2 dB |
  | 6.3–8 kHz | 2.9 dB |
  | 8–10 kHz | 4.1 dB |
  | 10–12.5 kHz | 3.1 dB |

  That gap is the slight muffle. A 255-tap linear-phase FIR restores 80% of it. It does nothing below 3.5 kHz
  or above 14 kHz, where her clips are lowpassed. Brightness now matches her recordings within 1 dB in every
  band. Buzz, noise floor and flutter are unchanged, and identity rose from −0.185 to −0.170.

**Tested, not adopted:**
- **Codec in fp32:** artifacts are within 0.5 dB of fp16. Its CER and identifiability are close to the 8-step
  results. It is 35% slower and uses +2 GB of MPS memory. fp16 decoding is not the cause of any audible
  artifact.
- **"Most typical clips" as the neutral reference** (12 neutral clips each way): identity −0.295 → −0.255
  mean, CER 1.4% → 0%. But it was 2.7 dB duller at 4–8 kHz, and the clips were ranked with the same identity
  proxy that scores them, so the gain is partly circular. Kept the existing neutral set.

**Artifacts that were checked and found absent:**
- **Clipping:** 0 samples in every configuration.
- **Buzz:** 10.3–11.1 against her 10.3.
- **Flutter:** 2.1–2.3 against her 2.7.
- **Noise floor:** the generated pauses are cleaner than her recordings (−36.6 vs −34.3 dB).

The remaining immersion risk is delivery, not sound quality. See section 7.

## 3. Identity: what was possible

| Option | Status |
|---|---|
| Better references | Done. Using the emotion's own clips (instead of padding them to 30 s with neutral ones) took identity from −0.273 to −0.192, with 8 steps and the EQ to −0.170. |
| LoRA adapter | Not possible without `peft`, which the project doesn't have. Irodori's loader requires it. |
| Speaker-inversion tokens (`ref_embed`) | The runtime can load them, but no training script ships with the vendored code, and this checkpoint is MeanFlow-distilled. Not attempted: writing and validating a trainer is a project of its own. |
| `speaker_kv_scale` (reference strength) | Ignored by the MeanFlow sampler. |
| Speaker latent caching | Already in place (`cond_cache`): it speeds things up but doesn't change identity. |

## 4. Expressiveness

**New voices:**

| Voice | Reference clips | Emoji | Face it shows |
|---|---|---|---|
| excited | LogIn_1, Growup_1 | 😆 | happy |
| annoyed | MemorialLobby_1_2, MemorialLobby_6_2 | 😠 | frustrated |
| reassuring | Cafe_Act_1, Season_NewYear | 😌 | warm |

The clips were chosen from transcripts and measured pitch, not by listening.

**All 22 voices** (88 clips, 4 steps + EQ):
- **Overall:** identifiable from prosody 49% of the time (chance 4.5%). Pitch F-ratio 6.9, range 4.1,
  rate 13.8, pauses 6.6.
- **Identity:** −0.217, CER 2.3%. 5 of 88 clips were above 15% CER, at 4 steps; 8 steps cut CER fourfold in
  the 28-clip set, but wasn't rerun here.

Pitch (semitones re 100 Hz), rate (mora/s) and pause (s) per voice:

| Voice | Pitch | Rate | Pause | Character |
|---|---|---|---|---|
| neutral | 19.0 | 9.7 | 0.64 | falling ends (−20 st/s) |
| happy | 24.4 | 7.0 | 0.92 | rising ends |
| excited | 23.0 | 8.3 | 1.07 | wider range (9.1) |
| amused | 21.3 | 4.7 | 2.22 | widest range (15.1), slow |
| playful | 22.2 | 8.5 | 0.78 | |
| curious | 23.2 | 6.8 | 1.32 | |
| confused | 19.4 | 6.4 | 2.25 | hesitant, falling |
| skeptical | 18.0 | 5.6 | 0.99 | range 11.1 |
| embarrassed | 24.8 | 6.1 | 1.22 | |
| shy | 18.3 | 8.3 | 1.54 | low, flat (7.0), quiet motion |
| annoyed | 20.4 | 6.8 | 0.70 | level ends (+1.8 st/s) |
| frustrated | 25.2 | 6.7 | 0.53 | range 11.3, rising ends |
| impatient | 24.0 | 7.7 | 0.25 | fewest pauses, most motion (0.35) |
| disappointed | 20.1 | 4.2 | 2.40 | slowest, longest pauses |
| concerned | 18.3 | 7.6 | 0.98 | low, flattest (6.4) |
| relieved | 22.8 | 6.5 | 1.09 | |
| surprised | 26.7 | 7.0 | 0.73 | highest pitch |
| confident | 21.4 | 6.0 | 1.21 | falling ends |
| stern | 20.4 | 6.5 | 1.43 | |
| warm | 17.5 | 9.0 | 1.01 | lowest pitch |
| reassuring | 18.7 | 8.5 | 2.15 | low, unhurried |
| concentrating | 19.5 | 9.0 | 0.76 | near neutral |

**Voices that overlap:**
- **Bright cluster:** happy, embarrassed, impatient and frustrated (24–25 st).
- **Low cluster:** warm, shy, concerned and reassuring (17.5–18.7 st).

Within each cluster they differ mainly in timing and phrase endings, which a prosody classifier only
partly captures.

**Intensity:**
- **Reference share:** unchanged from Phase 3. Intensity sets the emotion's share of the reference
  (50→100% from 0.35 to 0.75) and caption strength (少し / とても).
- **Pauses and emphasis:** the text's punctuation drives them. Sentence pauses stay 0.25 s plus the
  model's own phrasing.

## 5. Integration

- **Face mapping:** `voice_worker` maps every voice emotion to a face emotion before posting `feel`.
  Previously a voice-only emotion would have been rejected by the controller. An unmapped one now logs a
  warning instead of failing silently.
- **Render thread:** the EQ and step count live in the TTS process, so nothing new runs on the render thread.
- **Commands and API:** the command protocol and `voice.say(text, emotion, intensity, kana=...)` are
  unchanged.
- **Lip-sync on the EQ'd voice:**

  | Measure | Before EQ | After EQ |
  |---|---|---|
  | Mouth closed during loud speech | 0.5% (longest 100 ms) | 0.2% (longest 90 ms) |
  | Mouth open in silence | 4.8% | 5.6% |

- **Regression suites:**

  | Suite | Result |
  |---|---|
  | lip_test | 4/4 |
  | lip_test2 | 14/14 |
  | ctrl_test2 | 35/35 |
  | face_trans_test | 10/10 |
  | expr_test | 21/22 |

  The expr_test failure is the known one: "concentrating blinks much less than embarrassed", 10 vs 19 blinks
  per 30 s. It is unrelated to voice and unchanged from Phase 3. Controller update cost is 0.36 ms per frame.
- **Live window tests** (`live_test2`, `voice_live_test`): not run in this phase.

## 6. Performance (8 steps + EQ, through the real server, 30 answers)

| | |
|---|---|
| Load / warm-up | 6.0 s / 52.9 s (background) |
| First audio | median 0.71 s (first 5 answers 0.83 s, last 5 0.55 s) |
| RTF | 0.194 overall (first 5 0.229, last 5 0.177): no drift |
| Server memory | RSS 3.13 GB at start, max 3.25 GB, 1.32 GB at the end: no growth |
| Errors | none |

This run was made at low process priority (nice 15). Phase 3 measured 0.33–0.44 s first audio at normal
priority and 4 steps. 8 steps add about 0.1 s per sentence.

## 7. Remaining limitations

- **Not confirmed by listening.** All results are acoustic measurements. Emotion references, especially the
  three new ones, were picked from transcripts and pitch.
- **Identity is a proxy.** It is channel-confounded, so it compares configurations but is not an absolute
  similarity.
- **Slow deliveries.** amused (4.7 mora/s) and disappointed (4.2) are much slower than her recorded speech
  and may sound draggy in long answers.
- **Surprised runs high.** It comes out at 26.7 st, above her recorded clips.
- **Overlapping voices.** The bright and low clusters overlap in pitch, as listed in section 4.
- **Emotion changes switch per answer.** Within one answer there is a single emotion, so a change of mood
  mid-answer is not blended.
- **No trained adapters.** LoRA would need `peft`, and speaker-inversion training would need a trainer
  written and validated first.

## 8. Files changed in Phase 4

| File | Change |
|---|---|
| `voice/engine/tts_engine.py` | `STEPS = 8` (and `None` means the default) |
| `voice/voice_server.py` | presence EQ (`PRESENCE`, `presence()`), applied before trimming |
| `voice/voice_worker.py` | voice → face emotion mapping (`FACE`), warning on unmapped |
| `voice/config/emotions.json` | excited, annoyed, reassuring |
| `README.md`, `docs/HANDOFF.md` | documentation |

There are no model, weight or dependency changes, and the Spine runtime and controller are untouched.
