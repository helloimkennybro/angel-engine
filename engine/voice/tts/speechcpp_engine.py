"""Her voice through speech.cpp (nyosegawa/speech.cpp, MIT; C++ on ggml): the same model as tts_engine.py,
Irodori-TTS v4.1-Small-MF with its Semantic-DACVAE codec, in one GGUF (sakasegawa/Irodori-TTS-v4.1-Small-MF-GGUF, F16).

    engine = SpeechCppEngine()                     # starts `speech worker` once (~2 s); reuse it
    r = engine.synthesize('先生、この領収書は何ですか？', refs=[clip, ...], caption='怒った様子で話している。')
    r.audio (float32, 48 kHz), r.timings

A drop-in for TTSEngine (same synthesize(), same Result, the same breath step), so the emotion layer and the server
are unchanged. On this Mac (Metal) a sentence of 3.6-6.8 s of speech took 0.53-0.93 s against 1.8-2.3 s for the
PyTorch path, first audio 0.23-0.32 s (2026-12-30, tools/speechcpp_ab.py), and the blind A/B was indistinguishable
to the user. Windows runs the same worker on Vulkan or the CPU.

References: each of her clips is decoded the way the app decodes it (runtime/audio_io), encoded once by speech.cpp's
CPU encoder (the official encoder to 99 dB) into a one-clip voice file, and a set of clips is joined from those
(runtime/speech_voice.py) without encoding again. Both are cached by content under VOICES.
Blocking; call it from the voice process, never the render thread.
"""
import base64
import hashlib
import json
import logging
import os
import random
import struct
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field

import numpy as np

from character_files import MODELS
from runtime import audio_io, breath, speech_voice

log = logging.getLogger('speechcpp')
SR = 48000
STEPS = 8                                           # as tts_engine.STEPS (the Phase 4 choice)
VERSION = '0.20.3'


def _find_exe():
    """speech.cpp's program: ANGEL_SPEECH_EXE (the app sets it), else where its pack unpacks it (MODELS/speech.cpp-<v>/bin)."""
    if os.environ.get('ANGEL_SPEECH_EXE'):
        return os.environ['ANGEL_SPEECH_EXE']
    name = 'speech.exe' if os.name == 'nt' else 'speech'
    base = os.path.join(MODELS, f'speech.cpp-{VERSION}', 'bin')
    for root, _dirs, files in os.walk(base):
        if name in files:
            return os.path.join(root, name)
    return os.path.join(base, name)


EXE = _find_exe()
GGUF_DIR = os.path.join(MODELS, 'Irodori-TTS-v4.1-Small-MF-GGUF')
GGUF = os.environ.get('ANGEL_VOICE_GGUF') or os.path.join(GGUF_DIR, 'Irodori-TTS-866M-MF-v4.1-F16.gguf')
# Her clips' voice files are made by this model's own encoder, so each precision keeps its own (F16, the default, keeps 'voices').
_Q = os.path.splitext(os.path.basename(GGUF))[0].rsplit('-', 1)[-1]
VOICES = os.path.join(GGUF_DIR, 'voices' if _Q.upper() == 'F16' else 'voices-' + _Q)
ENV = dict(os.environ, SPEECH_NO_UPDATE_CHECK='1')
NO_WINDOW = 0x08000000 if os.name == 'nt' else 0       # CREATE_NO_WINDOW: no console flashing up on Windows


def available():
    return os.path.isfile(EXE) and os.path.isfile(GGUF)


@dataclass
class Result:
    audio: np.ndarray
    sample_rate: int
    seed: int
    timings: dict = field(default_factory=dict)

    @property
    def duration(self):
        return len(self.audio) / self.sample_rate


def _sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def as_wav(clip, folder):
    """A clip (her Ogg) decoded as the app decodes it (ffmpeg, 48 kHz mono float32), as a 32-bit float WAVE."""
    os.makedirs(folder, exist_ok=True)
    out = os.path.join(folder, os.path.splitext(os.path.basename(clip))[0] + '.wav')
    y = audio_io.load(clip, SR).astype('<f4')
    data = y.tobytes()
    head = (b'RIFF' + struct.pack('<I', 36 + len(data)) + b'WAVEfmt '
            + struct.pack('<IHHIIHH', 16, 3, 1, SR, SR * 4, 4, 32) + b'data' + struct.pack('<I', len(data)))
    with open(out, 'wb') as f:
        f.write(head + data)
    return out


class Voices:
    """Her clips -> speech.cpp voice files, cached by content: one file per clip, one per set of clips."""

    def __init__(self, folder=VOICES):
        self.folder = folder
        self.lock = threading.Lock()
        self._sha = {}
        os.makedirs(os.path.join(folder, 'clips'), exist_ok=True)
        os.makedirs(os.path.join(folder, 'sets'), exist_ok=True)

    def _key(self, clip):
        st = os.stat(clip)
        k = (clip, st.st_size, st.st_mtime)
        if k not in self._sha:
            self._sha[k] = _sha(clip)[:24]
        return self._sha[k]

    def clip(self, clip, threads=None, background=False, give_way=None):
        """The one-clip voice file of `clip`, encoded now if it is not cached yet. background: lowest priority
        (macOS: background QoS, the efficiency cores; Windows: idle priority), for the one-off preparation.
        give_way(): polled while encoding; when it says so, the encoder is stopped and None returned (tried again later)."""
        out = os.path.join(self.folder, 'clips', self._key(clip) + '.voice.gguf')
        if os.path.exists(out):
            return out
        t = time.perf_counter()
        tmp = os.path.join(self.folder, 'tmp')
        wav = as_wav(clip, tmp)
        part = out + f'.{os.getpid()}.{threading.get_ident()}.part'
        cmd = [EXE, 'voice', GGUF, wav, part, '--device', 'cpu']
        flags = NO_WINDOW
        if background and sys.platform == 'darwin':
            cmd = ['/usr/sbin/taskpolicy', '-b'] + cmd
        elif background and os.name == 'nt':
            flags |= 0x00000040                      # IDLE_PRIORITY_CLASS
        if threads:
            cmd += ['--threads', str(threads)]
        try:
            p = subprocess.Popen(cmd, env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
                                 encoding='utf-8', errors='replace', creationflags=flags)
            while give_way is not None and p.poll() is None:
                if give_way():
                    p.kill()
                    p.wait()
                    for f in (part,):
                        try:
                            os.remove(f)
                        except OSError:
                            pass
                    return None
                time.sleep(0.05)
            err = p.communicate()[1] or ''
        finally:
            try:
                os.remove(wav)                       # her decoded audio is not kept around
            except OSError:
                pass
        if p.returncode or not os.path.exists(part):
            raise RuntimeError(f'speech.cpp could not encode {os.path.basename(clip)}: {err.strip()[-400:]}')
        os.replace(part, out)
        log.info('encoded %s in %.1f s', os.path.basename(clip), time.perf_counter() - t)
        return out

    def set(self, refs):
        """The voice file of a set of clips in order (joined from the one-clip files)."""
        with self.lock:
            keys = [self._key(r) for r in refs]
            name = hashlib.sha256('|'.join(keys).encode()).hexdigest()[:24]
            out = os.path.join(self.folder, 'sets', name + '.voice.gguf')
            if not os.path.exists(out):
                parts = [self.clip(r) for r in refs]
                speech_voice.join(parts, out + '.part')
                os.replace(out + '.part', out)
            return name, out

    def missing(self, clips):
        return [c for c in clips if not os.path.exists(os.path.join(self.folder, 'clips', self._key(c) + '.voice.gguf'))]


# the emotions she uses most (counted in her read-back log, 2026-12: neutral 31, warm 24, embarrassed 22, concerned 14, concentrating 12,
# stern 10, curious 10, confident 5, playful 4): their clips are prepared first
COMMON = ('neutral', 'warm', 'embarrassed', 'concerned', 'concentrating', 'stern', 'curious', 'confident', 'playful', 'happy')


def clip_order(voice, common_only=False):
    """Every clip the emotion layer (emotion.EmotionVoice) can use, in the order to prepare them: the clips of each emotion's own
    reference set (at a medium and a high intensity), the most used emotions first, then the rest of her clips. So the sets of
    her common replies are complete after a few clips, not after all of them. common_only: just the sets of COMMON."""
    out = []
    names = sorted(voice.presets, key=lambda n: (COMMON.index(n) if n in COMMON else len(COMMON), n))
    for name in (n for n in names if n in COMMON or not common_only):
        for intensity in (0.5, 1.0):
            try:
                out += voice.resolve(name, intensity)['refs']
            except Exception:
                pass
    if common_only:                                  # (a prefix of the full order: the sets of her common replies)
        return list(dict.fromkeys(c for c in out if os.path.exists(c)))
    out += [voice._path(b) for b in voice.base]
    for name in names:
        out += [voice._path(voice._name(r)) for r in voice.presets[name].get('refs', [])]
    return list(dict.fromkeys(c for c in out if os.path.exists(c)))


class Worker:
    """`speech worker`: one JSON object per line on stdin and stdout (speech.cpp docs/worker.md, protocol 4)."""

    def __init__(self, steps=STEPS, threads=None, device=None):
        cmd = [EXE, 'worker', GGUF, '--steps', str(steps)]
        if threads:
            cmd += ['--threads', str(threads)]
        if device:
            cmd += ['--device', device]
        t = time.perf_counter()
        self.p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  text=True, encoding='utf-8', bufsize=1, env=ENV, creationflags=NO_WINDOW)
        self.errors = []
        threading.Thread(target=self._stderr, daemon=True).start()
        m = self._until(None, ('ready',))
        self.load_s = time.perf_counter() - t
        self.info = m.get('model') or {}
        self.n = 0

    def _stderr(self):
        for line in self.p.stderr:
            line = line.rstrip()
            if line:
                self.errors = (self.errors + [line])[-40:]
                log.debug('speech: %s', line)

    def _read(self):
        line = self.p.stdout.readline()
        if not line:
            raise RuntimeError('speech.cpp worker exited (%s): %s' % (self.p.poll(), ' | '.join(self.errors[-5:])))
        return json.loads(line)

    def _until(self, rid, kinds):
        while True:
            m = self._read()
            if m.get('type') == 'fatal' or (m.get('type') == 'error' and (rid is None or m.get('id') == rid)):
                raise RuntimeError(f'speech.cpp: {m.get("error") or m}')
            if m.get('type') in kinds and (rid is None or m.get('id') == rid):
                return m

    def _send(self, msg):
        self.p.stdin.write(json.dumps(msg, ensure_ascii=False) + '\n')
        self.p.stdin.flush()

    def add_voice(self, name, path):
        self.n += 1
        rid = f'v{self.n}'
        self._send({'type': 'add_voice', 'id': rid, 'name': name, 'path': path})
        while True:                                  # its answer carries the request's id
            m = self._read()
            if m.get('type') == 'fatal' or (m.get('id') == rid and m.get('type') == 'error'):
                raise RuntimeError(f'speech.cpp could not add voice {name}: {m.get("error") or m}')
            if m.get('id') == rid:
                log.debug('add_voice -> %s', m)
                return m

    def synthesize(self, text, voice, seed, **options):
        self.n += 1
        rid = str(self.n)
        req = {'type': 'synthesize', 'id': rid, 'text': text, 'voice': voice, 'seed': int(seed)}
        req.update({k: v for k, v in options.items() if v is not None})
        t = time.perf_counter()
        self._send(req)
        pcm, first = [], None
        while True:
            m = self._read()
            kind = m.get('type')
            if kind == 'chunk' and m.get('id') == rid:
                if first is None:
                    first = time.perf_counter() - t
                pcm.append(np.frombuffer(base64.b64decode(m['pcm']), '<i2'))
            elif kind == 'end' and m.get('id') == rid:
                break
            elif kind == 'fatal' or (kind == 'error' and m.get('id') == rid):
                raise RuntimeError(f'speech.cpp: {m.get("error") or m}')
        audio = np.concatenate(pcm).astype(np.float32) / 32768 if pcm else np.zeros(0, np.float32)
        return audio, m, first, time.perf_counter() - t

    def close(self):
        try:
            self.p.stdin.close()
            self.p.wait(5)
        except Exception:
            self.p.kill()


class SpeechCppEngine:
    def __init__(self, steps=STEPS, threads=None, device=None):
        if not available():
            raise FileNotFoundError(f'speech.cpp or its model is missing ({EXE}, {GGUF})')
        t0 = time.perf_counter()
        env_threads = os.environ.get('ANGEL_VOICE_THREADS')
        self.worker = Worker(steps, threads or (int(env_threads) if env_threads else None),
                             device or os.environ.get('ANGEL_VOICE_DEVICE') or None)
        self.device = str(self.worker.info.get('device') or 'speech.cpp')
        self.pid = self.worker.p.pid
        self.voices = Voices()
        self.added = set()
        self.breath = breath.Breath()
        self.busy = threading.Lock()                 # one inference at a time: a sentence, or one clip being prepared
        self.wanted = threading.Event()              # a sentence is waiting: the clip being prepared gives way at once
        self.last_done = 0.0                         # perf_counter() at the end of the last sentence
        self.load_seconds = time.perf_counter() - t0
        self.yield_hooks = 0
        self.ref_clips = 0
        log.info('speech.cpp %s ready on %s in %.1f s', VERSION, self.device, self.load_seconds)

    def _voice(self, refs):
        name, path = self.voices.set(refs)
        if name not in self.added:
            self.worker.add_voice(name, path)
            self.added.add(name)
        return name

    def prepare(self, clips, threads=1, stop=None, idle=None, rest=3.0):
        """Encode the clips that have no voice file yet, one at a time at the lowest priority, only while the voice is
        idle: not making a sentence, none waiting, `rest` s after the last one, and idle() (the app is quiet). A
        sentence that comes in stops the clip being encoded at once; it is encoded again later. For a background
        thread; returns the number encoded."""
        def quiet():
            return (not self.wanted.is_set() and time.perf_counter() - self.last_done >= rest
                    and (idle is None or idle()))
        n = 0
        while True:
            left = self.voices.missing(clips)
            if not left or (stop is not None and stop.is_set()):
                return n
            while not quiet():
                if stop is not None and stop.is_set():
                    return n
                time.sleep(0.5)
            with self.busy:
                c = left[0]
                try:
                    if self.voices.clip(c, threads=threads, background=True, give_way=lambda: not quiet()):
                        n += 1
                    else:
                        log.info('preparing %s gave way to a sentence; it is encoded later', os.path.basename(c))
                except Exception:
                    log.exception('preparing %s failed (it is encoded on first use instead)', c)
                    clips = [x for x in clips if x != c]

    def synthesize(self, text, refs=None, caption=None, *, seed=None, num_steps=STEPS, duration_scale=1.0,
                   ref_embed=None):
        if not text or not text.strip():
            raise ValueError('nothing to say')
        if ref_embed is not None:
            raise ValueError('speech.cpp takes reference clips, not a learned embedding')
        if refs:
            missing = [r for r in refs if not os.path.exists(r)]
            if missing:
                raise FileNotFoundError(f'missing reference clips {missing}')
        self.wanted.set()
        try:
            with self.busy:
                self.wanted.clear()
                return self._synthesize(text, refs, caption, seed, num_steps, duration_scale)
        finally:
            self.wanted.clear()
            self.last_done = time.perf_counter()

    def _synthesize(self, text, refs, caption, seed, num_steps, duration_scale):
        t0 = time.perf_counter()
        voice = self._voice(list(refs)) if refs else 'none'
        tv = time.perf_counter() - t0
        seed = random.randrange(1 << 31) if seed is None else int(seed)
        audio, end, first, total = self.worker.synthesize(
            text, voice, seed, instructions=caption or None, steps=num_steps,
            duration_scale=None if duration_scale in (None, 1.0) else float(duration_scale))
        used = int(end.get('seed', seed))
        tb = time.perf_counter()
        audio = self.breath(audio, SR, seed=used)
        timings = {'voice_file': tv, 'first_audio': first or total, 'synthesis': total,
                   'breath': time.perf_counter() - tb, 'total': time.perf_counter() - t0}
        timings['rtf'] = timings['total'] / max(len(audio) / SR, 1e-6)
        if not np.isfinite(audio).all():
            raise RuntimeError('synthesis produced non-finite samples')
        return Result(audio, SR, used, timings)

    def close(self):
        self.worker.close()


if __name__ == '__main__':
    sys.exit('import this module; see the docstring')
