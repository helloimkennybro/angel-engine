"""The TTS process. Speaks JSON lines: requests on stdin, results on stdout (logs go to stderr).

Run by voice_worker.VoiceService (python3 voice_server.py). A separate process, not a thread: the model is
thousands of small Python-level torch ops, and in a thread they would compete with the 100 fps render loop
for the GIL.

  in   {"op": "say", "rid": 3, "text": "<Japanese>", "kana": "<optional reading, for lip-sync>", "audit": true,
        "emotion": "happy", "intensity": 0.8, "seed": null}
       Emotion tags in the text set each sentence's emotion: "[happy 0.8]やった！[neutral]じゃあ次へ。" - a tag
       ([name], [name 0.7] or [name:0.7]) holds until the next one; sentences before the first tag use the
       request's emotion/intensity (default neutral). Tags are never spoken; kana may repeat them or leave them out.
       {"op": "cancel", "rid": 3}          {"op": "quit"}
       {"op": "transcribe", "id": 1, "path": "/abs/mic.wav"}   (microphone speech -> text)
       {"op": "quiet", "seconds": 3.0}     (no read-back checks meanwhile: the app is being touched / talking)
  out  {"op": "ready", "device": "mps", "load_s": .., "warm_s": ..}
       {"op": "chunk", "rid": 3, "index": 0, "last": false, "path": "/abs/3_0.wav", "kana": "..",
        "emotion": "happy", "intensity": 0.8, "timings": {..}}
       {"op": "done", "rid": 3, "chunks": 2, "sentences": 2, "cancelled": false, "first_chunk_s": .., ..}
       {"op": "audit", "rid": 3, "index": 0, "exact": true, "cer": 0.0, "heard": "..", "check": "fast", ..}
       {"op": "error", "rid": 3, "message": ".."}
       {"op": "transcript", "id": 1, "text": ".." or null}
A request is checked whole (text present) before anything is spoken. Consecutive sentences that share an
emotion are synthesized as one run and sent as it finishes, so a run keeps one continuous prosody (no seam,
timbre jump or join gap mid-thought); an emotion change starts a new run. Playback starts after the first run.
A cancel stops a request between runs. Each run is played as soon as it is synthesized (one take, no
read-back on the way): the read-back check runs afterwards, while the server is idle, and its verdict is logged
(data/voice/audit/audit.jsonl, mismatched takes kept as WAVs there) and sent as an "audit" message. All runs of a
response share one seed (one consistent delivery), and each is trimmed to its voice and brought to the same
loudness (finish), so the runs join evenly.
"""
import json
import logging
import os
import queue
import random
import re
import shutil
import sys
import threading
import wave
import time
import warnings

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, 'tts'))        # tts_engine, emotion, verify, runtime/ ...
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))   # engine/app/timeline.py (the launch timeline)
from character_files import MODELS, OUTPUT, voice_file  # noqa: E402
from engine.app import timeline  # noqa: E402
WARMUP = json.load(open(voice_file('config'), encoding='utf-8'))['_warmup']   # the character's first line
OUT_DIR = os.path.join(OUTPUT, 'tts')
KEEP_RESPONSES = 6                     # generated WAVs of older responses are deleted
PAUSE = 0.25                           # silence after every sentence but the last (s): with EDGE, a ~0.31 s gap
                                       # (the old average; the model's own tails varied 0.13-0.32 s)
RUN_MAX_CHARS = 100                    # same-emotion sentences merge into one take up to this many characters
                                       # (one continuous prosody; stays well under the text tokenizer's limit)
LOUDNESS = -16.0                       # every sentence at this loudness (LUFS; the codec's own level, ~-15.6)
FIRST_SPLIT = os.environ.get('ANGEL_FIRST_SPLIT', '1') != '0'    # her FIRST sentence is its own take, so her voice starts when it is ready
FIRST_MIN_CHARS = 8                    # (not when it is a few words only: those are rendered together with the next one, it sounds better)
# "Start on her first phrase" (off unless the user turns it on, after listening): the first sentence of a reply is cut at its first
# 、 when the words before it are PHRASE_MIN_CHARS or more and PHRASE_REST_CHARS or more follow, and that phrase is its own take,
# so her voice starts sooner. A take ending in 、 is followed by PHRASE_PAUSE, not PAUSE. The same cut whether the reply comes
# whole or streamed (engine/app/lecture.py FirstSentence cuts it the same way), so the takes are the same either way.
FIRST_PHRASE = os.environ.get('ANGEL_FIRST_PHRASE', '0') == '1'
PHRASE_MIN_CHARS = 6
PHRASE_REST_CHARS = 4
PHRASE_PAUSE = 0.10
                                       # instead of when the whole reply is rendered; the rest still merges into one take (continuous prosody)
EDGE = (0.02, 0.06)                    # silence kept before / after the voice of each sentence (s)
log = logging.getLogger('voice_server')
# Read-back check (verify.py), asynchronous: playback never waits for it. Every played sentence is queued and
# checked when no request is waiting and the server has been idle for AUDIT_IDLE s, on this same thread, so a
# check never runs at the same time as generation (no GPU / GIL contention). A request that arrives during a check
# waits for that one check at most; that wait is logged. Takes are no longer regenerated on a mismatch (that would
# hold playback): the mismatch is recorded instead. Before: up to 2 retries, best take played (backup:
# experiments/07_streaming_probe/backup/voice_server.py).
AUDIT_DIR = os.path.join(OUTPUT, 'audit')
# The read-back check (kotoba-whisper re-hearing each played sentence, logged for later) is off: on a 16 GB Mac loading and running it
# slowed her next reply by 5-6 s, and it never changed what she said (the user's call, 12-31). ANGEL_READ_BACK=1 turns it on for testing.
# The microphone still uses the same recognizer, read in when it is first used.
READ_BACK = os.environ.get('ANGEL_READ_BACK') == '1'
AUDIT_LOG = os.path.join(AUDIT_DIR, 'audit.jsonl')
AUDIT_IDLE = 0.3
SILENT_RETRIES = 2                     # a take that comes out silent is never played: another seed, up to this often
# Step 2 fast check (verify.FastVerifier): the student encoder replaces kotoba's 30 s encoder on the critical path.
# A take is accepted on it only when its read-back is exact AND every token's probability >= its tau; an exact
# but less confident read-back goes to the full kotoba check. Without the checkpoint the full check is used.
STUDENT = os.path.join(MODELS, 'student', 'student.pt')
STUDENT_TAIL = os.path.join(MODELS, 'student', 'tail.pt')
# Presence EQ: the codec's output is 2-4 dB short of her recordings at 4-12.5 kHz (long-term spectrum of voiced
# frames, 75 clips vs 28 generated, level-matched at 0.3-3 kHz): the voice sounded slightly muffled. Restores 80%
# of that gap, zero phase, nothing below 3.5 kHz or above 14 kHz (her clips are lowpassed there).
PRESENCE = ((0, 0.0), (3500, 0.0), (4000, 1.6), (5000, 1.8), (6300, 2.3), (8000, 3.3), (10000, 2.5),
            (12500, 1.4), (14000, 0.0), (24000, 0.0))
_eq = {}


def presence(y, sr):
    """The presence EQ (linear-phase FIR, applied centred so nothing shifts in time)."""
    if sr not in _eq:
        from scipy.signal import firwin2
        f, g = zip(*PRESENCE)
        _eq[sr] = firwin2(255, [min(x / (sr / 2), 1.0) for x in f[:-1]] + [1.0], [10 ** (d / 20) for d in g])
    return np.convolve(y, _eq[sr], mode='same').astype(np.float32)


PROTOCOL = sys.stdout                  # the JSON channel; library prints are sent to stderr (see main)


def send(msg):
    try:
        PROTOCOL.write(json.dumps(msg, ensure_ascii=False) + '\n')
        PROTOCOL.flush()
    except BrokenPipeError:                          # the app is gone (closed mid-check): nothing left to tell
        os._exit(0)


def split_sentences(text):
    """Japanese text -> sentences, each keeping its closing punctuation."""
    parts = re.findall(r'[^。！？!?…]+[。！？!?…]*', text)
    return [p.strip() for p in parts if p.strip()]


TAG = re.compile(r'\[\s*([A-Za-z_]+)(?:\s*[:\s]\s*([0-9]*\.?[0-9]+))?\s*\]')


SPEAK_READINGS = os.environ.get('ANGEL_SPEAK_READINGS', '1') != '0'   # kanji → dictionary hiragana before synthesis (the user's pick, 2026-12-15; =0 turns it off)


def _speakable(text):
    if not SPEAK_READINGS:
        return text
    try:
        import readings
        return readings.to_hiragana(text)
    except Exception as e:                               # never let the dictionary block speech
        log.warning('readings unavailable (%s): speaking the text as written', e)
        return text


def _lipsync(text):
    try:
        import readings
        return readings.lipsync_kana(text)
    except Exception:
        return text


def first_phrase(sentence):
    """The length of the first phrase of `sentence` (through its first 、) when it may be its own take, else 0."""
    i = sentence.find('、')
    if i < 0 or i + 1 < PHRASE_MIN_CHARS or len(sentence) - (i + 1) < PHRASE_REST_CHARS:
        return 0
    return i + 1


def split_tagged(text, emotion='neutral', intensity=0.6):
    """Text with [emotion] / [emotion 0.7] tags -> [(sentence, emotion, intensity), ...]. A tag holds until the next
    one; a tag without a number keeps the request's intensity; intensities are clamped to 0..1."""
    out, pos, cur = [], 0, (emotion or 'neutral', float(intensity))
    for m in list(TAG.finditer(text)) + [None]:
        seg = text[pos:m.start()] if m else text[pos:]
        out += [(s, *cur) for s in split_sentences(seg)]
        if m:
            k = float(m.group(2)) if m.group(2) else float(intensity)
            cur, pos = (m.group(1).lower(), min(1.0, max(0.0, k))), m.end()
    return out


def tag_of_sentence(text):
    """For each sentence split_tagged(text) returns: the index of the tag it falls under (-1 before the first tag).
    Face cues come one per tagged LINE, and a line can hold several sentences."""
    out, pos, cur = [], 0, -1
    for n, m in enumerate(list(TAG.finditer(text)) + [None]):
        seg = text[pos:m.start()] if m else text[pos:]
        out += [cur] * len(split_sentences(seg))
        if m:
            cur, pos = n, m.end()
    return out


def voiced_range(y, sr, top_db=40.0):
    """(start, end) samples of the voice: frames within top_db of the loudest (10 ms frames, 40 ms RMS window)."""
    hop, win = int(0.01 * sr), int(0.04 * sr)
    if len(y) < win:
        return 0, len(y)
    n = 1 + (len(y) - win) // hop
    rms = np.sqrt(np.array([np.mean(y[k * hop:k * hop + win] ** 2) for k in range(n)]))
    loud = np.flatnonzero(rms > rms.max() * 10 ** (-top_db / 20))
    if rms.max() <= 0 or not len(loud):
        return 0, 0
    return loud[0] * hop, min(len(y), loud[-1] * hop + win)


def finish(audio, sr, last, pause=None):
    """One synthesized sentence -> what is played: presence EQ, trimmed to its voice (+EDGE), at LOUDNESS, peaks <= 0.98,
    then the pause before the next sentence (PAUSE, or `pause`)."""
    from runtime import audio_io
    a, b = voiced_range(audio, sr)
    if b <= a:
        raise RuntimeError('synthesis produced silence')
    y = presence(audio, sr)[max(a - int(EDGE[0] * sr), 0):min(b + int(EDGE[1] * sr), len(audio))]
    if len(y) >= int(0.4 * sr):                      # BS.1770 needs a 400 ms block
        y = audio_io.normalize(y, sr, LOUDNESS)
    peak = float(np.abs(y).max())
    if peak > 0.98:                                  # keep headroom: never write clipped samples
        y = y * (0.98 / peak)
    pause = 0.0 if last else PAUSE if pause is None else pause
    return np.concatenate([y, np.zeros(int(pause * sr), np.float32)]).astype(np.float32)


def cleanup(keep_rids):
    for f in os.listdir(OUT_DIR):
        rid = f.split('_')[0]
        if f.endswith('.wav') and rid not in keep_rids:
            os.remove(os.path.join(OUT_DIR, f))


def _background(on):
    """macOS background state for this whole process (PRIO_DARWIN_BG): CPU, disk and GPU work yield to the window.
    os.nice alone doesn't reach the disk or the GPU."""
    if sys.platform == 'darwin':
        try:
            os.setpriority(4, 0, 0x1000 if on else 0)            # PRIO_DARWIN_PROCESS, PRIO_DARWIN_BG
        except OSError:
            pass


def main():
    timeline.mark('voice_server process start')
    # The protocol is UTF-8 JSON (voice_worker reads and writes UTF-8). Pipes default to the locale's encoding:
    # UTF-8 on macOS, cp1252 / cp932 on Windows, where the first Japanese line would fail to encode.
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        stream.reconfigure(encoding='utf-8', errors='replace' if stream is sys.stderr else 'strict')
    sys.stdout = sys.stderr                          # vendored code print()s; keep it out of the protocol
    if hasattr(os, 'nice'):                          # the window and the touch process come first: loading the models
        try:                                         # (and making lines) at their priority took the CPU from them, and
            os.nice(10)                              # clicks lagged while she was waking up (2026-12-10)
        except OSError:
            pass
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format='voice_server %(levelname)s: %(message)s')
    import faulthandler
    faulthandler.enable(file=sys.stderr)             # a crash (Windows 0xC0000005 once in CI) writes where it happened to the voice log
    if os.environ.get('ANGEL_VOICE_STACKS'):          # diagnosis: every thread's stack every N s (a hang shows where it is)
        faulthandler.dump_traceback_later(float(os.environ['ANGEL_VOICE_STACKS']), repeat=True, file=sys.stderr)
    warnings.filterwarnings('ignore', message='.*stft.*')
    warnings.filterwarnings('ignore', message='.*istft.*')
    if os.name == 'nt':
        # Load the compiled maths libraries before the stdin reader thread below starts. Their start-up (OpenBLAS's Fortran
        # runtime) queries the standard handles, and on Windows that waits forever behind the reader's pending read on the
        # stdin pipe: her voice hung in "import scipy.linalg" for 40 min (2026-12-30) once the PyTorch voice was imported
        # after the reader started instead of before it.
        import scipy.linalg  # noqa: F401
        import scipy.signal  # noqa: F401
        if os.environ.get('ANGEL_VOICE_ENGINE', 'auto').lower() != 'speechcpp':
            import tts_engine  # noqa: F401  (torch and its libraries, as before speech.cpp came)
    from emotion import EmotionVoice
    from runtime import audio_io

    def make_engine():
        """speech.cpp when its program and model are installed (tts/speechcpp_engine.py: the same model, ~3-4x faster
        per sentence on the Mac, the blind A/B indistinguishable), else the PyTorch runtime; ANGEL_VOICE_ENGINE=torch or
        =speechcpp picks one. If speech.cpp fails to start, the PyTorch runtime takes over and the reason is logged."""
        want = os.environ.get('ANGEL_VOICE_ENGINE', 'auto').lower()
        if want != 'torch':
            import speechcpp_engine
            if speechcpp_engine.available():
                try:
                    return speechcpp_engine.SpeechCppEngine()
                except Exception:
                    log.exception('speech.cpp did not start: using the PyTorch voice instead')
            elif want == 'speechcpp':
                log.warning('ANGEL_VOICE_ENGINE=speechcpp but %s or %s is missing: using the PyTorch voice',
                            speechcpp_engine.EXE, speechcpp_engine.GGUF)
        from tts_engine import TTSEngine
        return TTSEngine()

    os.makedirs(OUT_DIR, exist_ok=True)
    requests, cancelled = queue.Queue(), set()
    quiet_until = [0.0]                              # no read-back checks before this (perf_counter): the app is busy

    def reader():                                    # stdin on its own thread, so a cancel lands mid-request
        for line in sys.stdin:
            try:
                msg = json.loads(line)
            except json.JSONDecodeError as e:
                log.error('bad request line %r: %s', line[:80], e)
                continue
            if msg.get('op') == 'quit':              # the app is closing: go now, even mid-load or mid-line
                os._exit(0)                          # (a queued quit waited for both, and the app froze for 5 s)
            if msg.get('op') == 'cancel':
                cancelled.add(msg.get('rid'))
            elif msg.get('op') == 'quiet':           # she's being touched / talking: checks wait (they share the GPU)
                quiet_until[0] = max(quiet_until[0], time.perf_counter() + float(msg.get('seconds', 0.0)))
            else:
                msg['_arrived'] = time.perf_counter()
                requests.put(msg)
        os._exit(0)                                  # stdin closed: the app is gone (crashed or killed); no orphan

    threading.Thread(target=reader, daemon=True).start()
    # TTS loading shares the app's GPU; lower priority while busy and pause before/after warm-up synthesis.
    waking = threading.Event()

    def yielder():
        bg = False
        while not waking.is_set():
            want = time.perf_counter() < quiet_until[0]
            if want != bg:
                _background(want)
                bg = want
            time.sleep(0.05)
        _background(False)                           # ready: lines are made at full speed

    threading.Thread(target=yielder, daemon=True).start()
    patience = [30.0]                                # total s of warm-up waiting (she still wakes under endless pats)

    def calm(label):
        timeline.mark('calm start (%s)' % label)
        waited = time.perf_counter()
        while time.perf_counter() < quiet_until[0] and patience[0] > 0:
            time.sleep(0.1)
            patience[0] -= 0.1
        timeline.mark('calm end (%s, waited %.2f s)' % (label, time.perf_counter() - waited))

    engine = make_engine()
    voice = EmotionVoice(engine)
    timeline.mark('voice engine loaded (%.2f s)' % engine.load_seconds)
    # ASR is only needed for transcripts and audits; defer its large model load until then.
    verifier = fast = None

    checker_lock = threading.RLock()

    def checkers():
        nonlocal verifier, fast
        with checker_lock:
            if verifier is None:
                from verify import FastVerifier, Verifier
                verifier = Verifier()
                if os.path.exists(STUDENT) and os.path.exists(STUDENT_TAIL):
                    fast = FastVerifier(verifier.asr, STUDENT, STUDENT_TAIL, tau=None)
                    log.info('fast check: student %s, tau %.2f', os.path.basename(STUDENT), fast.tau)
                else:
                    log.warning('no student checkpoint at %s: every take uses the full kotoba check (~0.55 s)',
                                STUDENT)
        return verifier, fast

    def drop_checkers():
        """Free the checker (1.2 GB) when its checks are done, on a computer under 24 GB: kept, it pushed her brain's memory out and her
        next reply waited 5-6 s for it (tested 12-31). It is read in again at the next check, while she is quiet."""
        nonlocal verifier, fast
        with checker_lock:
            verifier = fast = None
        _release_memory()

    def preload_checkers():
        """Read the checker's model in right after 'ready', in the background: its first use used to land in the middle of a conversation,
        and the next message waited for it (2.6 s). A short silent clip is run once so its kernels are compiled too."""
        try:
            v, _ = checkers()
            import numpy as np
            tmp = os.path.join(OUT_DIR, '_preload.wav')
            os.makedirs(OUT_DIR, exist_ok=True)
            audio_io.write_wav(tmp, np.zeros(16000, dtype=np.float32), 16000)
            with checker_lock:
                v.asr(tmp)
            os.remove(tmp)
            timeline.mark('read-back checker preloaded')
        except Exception:
            log.exception('preloading the read-back checker failed (it loads on first use instead)')

    t = time.perf_counter()
    calm('before warm-up')
    timeline.mark('warm-up synthesis start')
    voice.say(WARMUP, 'neutral', 0.0, seed=0)       # MPS compiles its kernels on first use
    timeline.mark('warm-up synthesis end')
    calm('after warm-up')
    waking.set()
    # Other emotions are encoded on first use (~0.2-0.4 s) instead of all 21 x 3 bands here: that warm-up
    # delayed "ready" by ~25 s, so a T press just after launch waited that long. Neutral is already warm.
    ready_at = time.perf_counter()
    send({'op': 'ready', 'device': engine.device, 'load_s': round(engine.load_seconds, 2),
          'warm_s': round(ready_at - t, 2)})
    timeline.mark('voice ready sent (warm %.2f s)' % (ready_at - t))
    if hasattr(engine, 'prepare'):                   # speech.cpp: her other clips encoded once, in the background, at the
        def prepare():                               # lowest priority, one at a time, never while she speaks or is busy
            from speechcpp_engine import clip_order
            clips = clip_order(voice)
            n = engine.prepare(clips, idle=lambda: time.perf_counter() >= quiet_until[0] and requests.empty())
            if n:
                timeline.mark('voice: %d clips prepared in the background' % n)
        threading.Thread(target=prepare, name='voice-prepare', daemon=True).start()
    os.makedirs(AUDIT_DIR, exist_ok=True)
    small_memory = False
    try:
        from engine import eco
        small_memory = eco.profile()['ram'] < 24
        budget = (bool(eco.budget_reasons()) or os.environ.get('ANGEL_ECO', '') == '1' or os.environ.get('ANGEL_PRELOAD_CHECKER') == '0'
                  or small_memory)          # (16 GB: held from the start, it pushed the brain's memory out; her first
                                                         # reply waited 5-10 s for it to come back instead of 0.9 s. Tested 12-31)
    except Exception:
        budget = False
    if READ_BACK and not budget:                     # (under 24 GB, or short of memory: loaded at its first use instead, while she is quiet: 1.2 GB)
        threading.Thread(target=preload_checkers, name='checker-preload', daemon=True).start()
    audits = []                                      # (rid, index, text, path, audio, sr, meta) played, not yet checked

    def audit(rid, i, s, path, audio, sr, meta):
        """The read-back check that used to gate playback, same logic (fast check; full kotoba when the fast one
        is exact but not confident, or when there is no student), now after the fact."""
        t = time.perf_counter()
        if not os.path.exists(path):
            log.error('audit of response %s sentence %d skipped: %s is gone', rid, i, path)
            return
        verifier, fast = checkers()
        how, conf = 'full', None
        if fast:
            exact, err, heard, conf = fast.check(audio, sr, s)
            how = 'fast'
            if exact and conf < fast.tau:
                exact, err, heard = verifier.check_file(path, s)
                how = 'full'
        else:
            exact, err, heard = verifier.check_file(path, s)
        rec = dict(meta, rid=rid, index=i, text=s, heard=heard, exact=exact, cer=round(err, 3), check=how,
                   conf=None if conf is None else round(conf, 3), check_s=round(time.perf_counter() - t, 3),
                   time=time.strftime('%Y-%m-%d %H:%M:%S'))
        if not exact:
            keep = os.path.join(AUDIT_DIR, f'{time.strftime("%Y%m%d_%H%M%S")}_{rid}_{i}.wav')
            shutil.copyfile(path, keep)
            rec['wav'] = keep
            log.warning('audit: response %s sentence %d reads back %r for %r (CER %.0f%%, %s check); kept %s',
                        rid, i, heard, s, 100 * err, how, keep)
        with open(AUDIT_LOG, 'a', encoding='utf-8') as f:
            f.write(json.dumps(rec, ensure_ascii=False) + '\n')
        send({'op': 'audit', **{k: v for k, v in rec.items() if k not in ('time',)}})

    recent, audit_span = [], [0.0, 0.0]
    streams = {}                                     # rid -> state of a reply sent in parts (lecture mode): chunk numbering, totals
    while True:
        if audits:
            try:
                msg = requests.get(timeout=max(AUDIT_IDLE, quiet_until[0] - time.perf_counter()))
            except queue.Empty:
                if time.perf_counter() < quiet_until[0]:
                    continue                         # (quiet was extended meanwhile)
                item = audits.pop(0)
                audit_span[0] = time.perf_counter()
                timeline.mark('voice: read-back check start')
                try:
                    audit(*item)
                except Exception:                    # a broken check is reported, never takes the voice down
                    log.exception('audit of response %s sentence %d failed', item[0], item[1])
                audit_span[1] = time.perf_counter()
                timeline.mark('voice: read-back check end (%.2f s)' % (audit_span[1] - audit_span[0]))
                if not audits:
                    if small_memory:
                        drop_checkers()
                    else:
                        _release_memory()            # (the checker's scratch buffers too)
                continue
        else:
            msg = requests.get()
        arrived = msg.get('_arrived')
        if arrived is not None and audit_span[0] <= arrived < audit_span[1]:    # it came in while a check ran
            log.warning('request %s waited %.0f ms for a running audit', msg.get('rid'),
                        1000 * (audit_span[1] - arrived))
        if arrived is not None and arrived < ready_at:                          # pressed while the model loaded
            log.info('request %s waited %.1f s for model load/warm-up', msg.get('rid'), ready_at - arrived)
        if msg.get('op') == 'quit':
            return
        if msg.get('op') == 'transcribe':            # microphone -> text (the UI puts it in the chat box)
            try:
                verifier, _ = checkers()
                text = verifier.asr(msg['path'])['text'].strip()
            except Exception as e:
                log.error('transcribe %s failed: %s', msg.get('path'), e)
                text = None
            send({'op': 'transcript', 'id': msg.get('id'), 'text': text})
            continue
        if msg.get('op') != 'say':
            log.error('unknown op %r', msg.get('op'))
            continue
        rid = msg['rid']
        if rid in cancelled:
            streams.pop(rid, None)
            continue
        part, final = int(msg.get('part', 0)), bool(msg.get('final', True))     # a reply may come in parts (lecture mode)
        st = streams.get(rid)
        if st is None:
            st = streams[rid] = {'next': 0, 'sent': 0, 'audio_s': 0.0, 'sentences': 0, 't0': time.perf_counter(),
                                 'first': None, 'seed': msg.get('seed'), 'failed': False, 'sr': 48000, 'runs': 0}
        if st['failed']:                             # an earlier part of this reply failed: the app has been told
            if final:
                streams.pop(rid, None)
            continue
        face_base = int(msg.get('face_base', 0))
        t0 = time.perf_counter()
        try:
            if not msg.get('text', '').strip() and final and st['sent'] > 0:
                items = []                           # the model's last line was dropped: end the speech with a short silence
            else:
                items = split_tagged(msg['text'], msg.get('emotion') or 'neutral', float(msg.get('intensity', 0.6)))
            phrased = False
            if msg.get('phrase', FIRST_PHRASE) and part == 0 and items:
                n = first_phrase(items[0][0])
                if n:                                # the first phrase goes alone (streamed, it already came alone)
                    s0, e0, k0 = items[0]
                    items = [(s0[:n], e0, k0), (s0[n:], e0, k0)] + items[1:]
                phrased = bool(n) or items[0][0].rstrip().endswith('、')
            sentences = [x[0] for x in items]
            if not sentences and not (final and st['sent'] > 0):
                raise ValueError('nothing to say')
            unknown = sorted({x[1] for x in items} - set(voice.names()))
            if unknown:
                log.warning('response %s: unknown emotion tag(s) %s: spoken as neutral (have: %s)',
                            rid, unknown, ', '.join(voice.names()))
                items = [(t, 'neutral' if e in unknown else e, k) for t, e, k in items]
            kana = [x[0] for x in split_tagged(msg.get('kana') or '')]
            if phrased and len(kana) != len(sentences):
                kana = []                            # (the reply's readings are per sentence: the cut phrase uses dictionary ones)
            elif msg.get('kana') and len(kana) != len(sentences):
                log.warning('response %s: kana has %d sentences, text %d; lip-sync falls back to the text',
                            rid, len(kana), len(sentences))
            if len(kana) != len(sentences):
                kana = [_lipsync(x) for x in sentences]      # dictionary readings (きょーわ) beat stand-in mouth shapes
        except (ValueError, KeyError) as e:
            send({'op': 'error', 'rid': rid, 'message': str(e)})
            streams.pop(rid, None)
            continue
        if part == 0:
            recent = (recent + [str(rid)])[-KEEP_RESPONSES:]
            cleanup(set(recent))
        # Consecutive sentences with the same voice and face cues become one synthesis run. Keep the run's first
        # line index so the app can apply its original, unremapped face emotion at the right boundary.
        runs = []
        face_lines = msg.get('face') or ()
        line_of = tag_of_sentence(msg['text'])           # face cues are per tagged line, not per sentence
        if phrased and len(line_of) == len(items) - 1:
            line_of = line_of[:1] + line_of                # (the cut phrase and the rest of its sentence share its line)
        for sentence_index, ((s, emo, k), kn) in enumerate(zip(items, kana)):
            face_key = None
            line = line_of[sentence_index] if sentence_index < len(line_of) else -1
            if 0 <= line < len(face_lines):
                cue = face_lines[line]
                if isinstance(cue, (list, tuple)) and len(cue) == 2:
                    try:
                        face_key = (str(cue[0]), float(cue[1]))
                    except (TypeError, ValueError):
                        face_key = None
            alone = (FIRST_SPLIT and part == 0 and len(runs) == 1 and len(runs[0][0]) == 1
                     and (len(runs[0][0][0]) >= FIRST_MIN_CHARS or phrased) and runs[0][1] == emo)
            if (runs and not alone and runs[-1][1] == emo and runs[-1][2] == k
                    and runs[-1][4] == face_key
                    and sum(len(x) for x in runs[-1][0]) + len(s) <= RUN_MAX_CHARS):
                runs[-1][0].append(s)
                runs[-1][3].append(kn)
            else:
                runs.append([[s], emo, k, [kn], face_key, line])   # line: index into the face cues
        runs = [(''.join(t), emo, k, ''.join(kn), face_index) for t, emo, k, kn, _face, face_index in runs]
        sent = 0
        seed = st['seed']
        if seed is None:                             # one seed for the whole response (all its parts): a consistent delivery
            seed = st['seed'] = random.randrange(1 << 31)
        if not runs:                                 # an empty last part: a short silence carries the "last" flag
            import numpy as np
            tail = np.zeros(int(0.12 * st['sr']), dtype=np.float32)
            idx = st['next']
            path = os.path.join(OUT_DIR, f'{rid}_{idx}.wav')
            tmp = path + '.part.wav'
            audio_io.write_wav(tmp, tail, st['sr'])
            os.replace(tmp, path)
            st['next'] += 1
            send({'op': 'chunk', 'rid': rid, 'index': idx, 'last': True, 'path': path, 'kana': '', 'emotion': 'neutral',
                  'intensity': 0.0, 'face_index': -1, 'takes': 1, 'check': 'async', 'text': '', 'timings': {}})
        for i, (s, emotion, intensity, run_kana, face_index) in enumerate(runs):
            if rid in cancelled:
                log.info('response %s cancelled after %d of %d runs', rid, i, len(runs))
                break
            last = final and i == len(runs) - 1
            idx = st['next'] + i
            r = audio = None
            failed = False
            for attempt in range(SILENT_RETRIES + 1):  # take 0 uses the response's seed
                if attempt and rid in cancelled:
                    break
                try:
                    r = voice.say(_speakable(s), emotion, intensity, seed=(seed + 7919 * attempt) % (1 << 31))
                    audio = finish(r.audio, r.sample_rate, last, PHRASE_PAUSE if s.rstrip().endswith('、') else None)
                    break
                except RuntimeError as e:            # silence etc.: try another take, report if none works
                    log.warning('response %s run %d take %d: %s', rid, i, attempt, e)
                    r = audio = None
                except Exception as e:               # report it: the app must leave THINKING/SPEAKING
                    log.exception('response %s run %d failed', rid, i)
                    send({'op': 'error', 'rid': rid, 'message': f'{type(e).__name__}: {e}'})
                    failed = True
                    break
            if failed:
                st['failed'] = True
                break
            if audio is None:
                log.error('response %s run %d: no usable take', rid, i)
                send({'op': 'error', 'rid': rid, 'message': 'synthesis produced silence'})
                st['failed'] = True
                break
            path = os.path.join(OUT_DIR, f'{rid}_{idx}.wav')
            tmp = path + '.part.wav'
            audio_io.write_wav(tmp, audio, r.sample_rate)  # the audio checked later is exactly what is played
            os.replace(tmp, path)
            st['audio_s'] += len(audio) / r.sample_rate
            st['sr'] = r.sample_rate
            sent += 1
            if st['first'] is None:
                st['first'] = time.perf_counter() - st['t0']
            send({'op': 'chunk', 'rid': rid, 'index': idx, 'last': last, 'path': path,
                  'kana': run_kana, 'emotion': r.condition['emotion'], 'intensity': intensity,
                  'face_index': face_index + face_base if face_index >= 0 else face_index, 'text': s,
                  'takes': attempt + 1, 'check': 'async',
                  'timings': {k: round(v, 3) for k, v in r.timings.items() if isinstance(v, float)}})
            if READ_BACK and msg.get('audit', True):  # (touch reactions skip it: canned lines, and the check
                audits.append((rid, idx, s, path, audio, r.sample_rate,   # shares the GPU with the window)
                               dict(emotion=r.condition['emotion'], intensity=intensity,
                                    seed=r.seed, takes=attempt + 1)))
        send({'op': 'part_done', 'rid': rid, 'part': part})     # (the app holds the model back while a part is being voiced)
        st['next'] += sent
        st['sent'] += sent
        st['sentences'] += len(sentences)
        st['runs'] += len(runs)
        if final or st['failed']:
            if final and not st['failed']:
                send({'op': 'done', 'rid': rid, 'chunks': st['sent'], 'sentences': st['sentences'],
                      'cancelled': st['sent'] < st['runs'], 'first_chunk_s': round(st['first'] or 0.0, 3),
                      'total_s': round(time.perf_counter() - st['t0'], 3), 'audio_s': round(st['audio_s'], 2)})
            streams.pop(rid, None)
            _release_memory()


def _release_memory():
    """Hand the GPU allocator's idle buffers back after each reply, so the voice process does not keep a high-water mark."""
    try:
        import gc
        gc.collect()
        torch = sys.modules.get('torch')              # (not loaded at all with speech.cpp unless the checker is)
        if torch is not None and hasattr(torch, 'mps') and torch.backends.mps.is_available():
            torch.mps.empty_cache()
    except Exception:
        pass


if __name__ == '__main__':
    main()
