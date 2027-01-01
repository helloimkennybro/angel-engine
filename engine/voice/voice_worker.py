"""In-app side of the voice: starts voice_server.py and turns its results into controller commands.

    voice = VoiceService(ctrl)                       # returns at once; the model loads in the other process
    rid = voice.say('先生、また無駄遣いですか？', 'stern', 0.8)          # kana='せんせい、また…' optional
    voice.cancel(rid)                                # e.g. after ctrl.interrupt()

Thread rules (as for every worker): this object never touches the skeleton, arcade or audio. It only calls
ctrl.new_response() and ctrl.post(...), from the caller's thread or its relay thread. Every command carries
the response id, so the controller drops what an interruption or a newer response made stale.

Per response the controller receives, in order:
  think                         at once (she looks away to think while the voice is generated)
  feel(emotion, intensity)      with the first sentence (brain face emotion; voice delivery remains independent)
  speak_begin                   with the first sentence
  play_audio(wav, kana, queued=True, last=.., feel=(emotion, k) or None)   one per same-voice/face run (usually
                                one per answer); the face takes its brain emotion as it starts playing; after
                                the last one the controller runs phrase_end + speak_end by itself (the emotion
                                then fades)
Emotion tags in `text` control voice delivery. Optional `face=[(emotion, intensity), ...]` carries the
unremapped per-sentence brain emotions to the matching `face_index` chunks. See voice_server.py.
On a bad request (e.g. empty text) or a synthesis failure she goes back to LISTENING and the error is logged.
Lip-sync reads vowels from `kana` when given, else from the text (kanji then get stand-in mouth shapes).
"""
import json
import logging
import os
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
log = logging.getLogger('yuuka.voice')

from engine import pack  # noqa: E402
from engine.behavior import expression, touch  # noqa: E402  (this module runs inside the app)


def face_emotions():
    """The names of the character's face emotions: the expression module's (a Spine rig) or, for a Live2D character, whose rig
    drives its own face, the list its character.json names."""
    names = expression.EMOTIONS
    if names is None:
        names = (pack.current().cfg.get('expression') or {}).get('EMOTIONS') or {}
    return names
# the app's face emotions (expression.EMOTIONS) and, for voice emotions without a face of their own, the nearest
# face emotion (touch.VOICE_FACE; the rest share their name): both from the character's character.json


class VoiceService:
    def __init__(self, ctrl, python=sys.executable):
        self.ctrl = ctrl
        self.ready = threading.Event()
        self.info, self.stats = {}, {}               # ready message; per-response 'done' messages
        self.parts_done = {}                         # rid -> how many parts of a streamed reply have been voiced
        self.audits = []                              # 'audit' messages: read-back verdicts of played sentences
        self.requests = {}                           # rid -> (voice emotion, intensity, per-sentence face cues)
        self.lock = threading.Lock()
        self.transcripts = {}                        # id -> callback(text or None): microphone speech to text
        self.next_tx = 0
        self.quiet_sent = -1e9
        self.on_chunk_play = None                    # callback(rid, text) when a chunk's audio starts (the app's subtitle card)
        env = dict(os.environ)
        try:
            from engine.pkgmgr import models
            env['ANGEL_VOICE_MODEL'] = models.voice_model_file()          # (the default voice, or the Hugging Face one the user picked)
            engine = models.voice_engine()                                # speech.cpp, or PyTorch for a picked voice
            env.setdefault('ANGEL_VOICE_ENGINE', engine)
            if engine == 'speechcpp':
                env['ANGEL_VOICE_GGUF'], exe = models.voice_files()
                if os.path.isfile(exe):
                    env['ANGEL_SPEECH_EXE'] = exe
            if engine == 'torch':
                env['ANGEL_VOICE_RUNTIME'] = models.runtime('voice')          # 'int8': the user's faster processor pick, else ''
            cuda = models.gpu_runtime_dir() if engine == 'torch' else ''  # the GPU version on an NVIDIA PC: torch's CUDA build, for this
            if cuda:                                                      # process only (the app itself keeps the bundled torch)
                env['PYTHONPATH'] = cuda + (os.pathsep + env['PYTHONPATH'] if env.get('PYTHONPATH') else '')
        except Exception:
            pass
        kw = {}
        if os.name == 'nt':                          # no console window flashes up; its messages go to data/voice/voice_server.log
            kw['creationflags'] = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
            try:
                from engine import paths
                os.makedirs(os.path.join(paths.DATA, 'voice'), exist_ok=True)
                kw['stderr'] = open(os.path.join(paths.DATA, 'voice', 'voice_server.log'), 'w', encoding='utf-8', errors='replace')
            except OSError:
                pass
        self.proc = subprocess.Popen([python, os.path.join(HERE, 'voice_server.py')], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, text=True, encoding='utf-8', bufsize=1, env=env, **kw)
        self.relay = threading.Thread(target=self._relay, name='voice-relay', daemon=True)
        self.relay.start()

    def _send(self, msg):
        if self.proc.poll() is not None:
            raise RuntimeError(f'voice server exited with code {self.proc.returncode}')
        with self.lock:
            self.proc.stdin.write(json.dumps(msg, ensure_ascii=False) + '\n')
            self.proc.stdin.flush()

    def say(self, text, emotion='neutral', intensity=0.6, rid=None, seed=None, kana=None, think=True, audit=True,
            face=None, part=0, final=True, phrase=False):
        """Queue speech (Japanese text; kana = its reading, optional, for lip-sync). Returns the response id.
        think=False: a reaction, not an answer: she doesn't look away to think while it's generated.
        audit=False: no read-back check of it afterwards (it shares the GPU with the window).
        A reply can be sent in parts (lecture mode, while the model is still writing): part 0 first (it returns the response
        id), then more parts with rid=<that id> and part=1, 2 ...; the one with final=True ends the reply. `face` of a part
        lists that part's own cues; the chunks come back numbered across the whole reply. phrase=True: her first phrase (through its
        first 、) is its own take, so she starts sooner (the "Start on her first phrase" setting; voice_server.first_phrase)."""
        face = tuple((str(name), float(level)) for name, level in (face or ()))
        base = 0
        if part == 0:
            rid = self.ctrl.new_response() if rid is None else rid
            self.requests[rid] = (emotion, intensity, face)
            if think:
                self.ctrl.post('think', rid=rid)
        else:
            if rid not in self.requests:             # the reply failed or was cancelled meanwhile: drop the rest
                return rid
            e, k, old = self.requests[rid]
            base = len(old)
            self.requests[rid] = (e, k, old + face)
        self._send({'op': 'say', 'rid': rid, 'text': text, 'kana': kana, 'emotion': emotion, 'intensity': intensity,
                    'seed': seed, 'audit': bool(audit), 'face': face, 'part': part, 'final': bool(final), 'face_base': base,
                    'phrase': bool(phrase)})
        return rid

    def cancel(self, rid):
        self._send({'op': 'cancel', 'rid': rid})

    def quiet(self, seconds):
        """No read-back checks for the next `seconds` (they share the GPU with the window: frames slowed while one
        ran). Cheap to call every frame: sent at most every 0.5 s."""
        now = time.monotonic()
        if now - self.quiet_sent < 0.5:
            return
        self.quiet_sent = now
        try:
            self._send({'op': 'quiet', 'seconds': float(seconds)})
        except (RuntimeError, OSError, ValueError):
            pass

    def transcribe(self, audio16k, callback):
        """Microphone audio (float32, 16 kHz) -> callback(text or None), called on the relay thread. The voice
        server's Japanese recognizer (kotoba-whisper, already loaded for its read-back check) does the work."""
        import wave
        import numpy as np
        out = os.path.join(os.environ.get('ANGEL_DATA_DIR') or (os.path.join(os.environ['ANGEL_HOME'], 'data') if os.environ.get('ANGEL_HOME')
                           else os.path.join(os.path.dirname(os.path.dirname(HERE)), 'data')), 'voice')
        os.makedirs(out, exist_ok=True)
        path = os.path.join(out, 'mic.wav')
        pcm = (np.clip(np.asarray(audio16k, np.float32), -1, 1) * 32767).astype('<i2')
        with wave.open(path, 'wb') as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(pcm.tobytes())
        self.next_tx += 1
        self.transcripts[self.next_tx] = callback
        try:
            self._send({'op': 'transcribe', 'id': self.next_tx, 'path': path})
        except RuntimeError:
            self.transcripts.pop(self.next_tx, None)
            callback(None)

    def ask_quit(self):
        """Tell the server to quit (it exits at once, even mid-load); returns its process to wait for, or None."""
        if self.proc.poll() is not None:
            return None
        try:
            self._send({'op': 'quit'})
        except (RuntimeError, OSError, ValueError):
            pass
        return self.proc

    def close(self):
        if self.proc.poll() is None:
            try:
                self._send({'op': 'quit'})
                self.proc.wait(timeout=5)
            except (RuntimeError, BrokenPipeError, subprocess.TimeoutExpired):
                self.proc.kill()

    def _relay(self):
        for line in self.proc.stdout:
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                log.error('voice server sent a bad line: %r', line[:120])
                continue
            op, rid = msg.get('op'), msg.get('rid')
            if op == 'transcript':
                cb = self.transcripts.pop(msg.get('id'), None)
                if cb is not None:
                    cb(msg.get('text'))
                continue
            if op == 'ready':
                self.info = msg
                self.ready.set()
                from engine.app import timeline
                timeline.mark('voice ready (load %.1f s, warm-up %.1f s)' % (msg['load_s'], msg['warm_s']))
                log.info('voice ready on %s (load %.1f s, warm-up %.1f s)', msg['device'], msg['load_s'], msg['warm_s'])
            elif op == 'part_done':
                self.parts_done[msg['rid']] = self.parts_done.get(msg['rid'], 0) + 1
            elif op == 'chunk':
                request = self.requests.get(rid, ('neutral', 0.6, ()))
                voice_emotion = msg.get('emotion') or request[0]
                voice_intensity = float(msg.get('intensity', request[1]))
                face_lines = request[2] if len(request) > 2 else ()
                face_index = int(msg.get('face_index', msg.get('index', 0)))
                if 0 <= face_index < len(face_lines):
                    emotion, intensity = face_lines[face_index]
                else:
                    emotion, intensity = voice_emotion, voice_intensity
                face_emotion = touch.VOICE_FACE.get(emotion, emotion)
                feel = ((face_emotion, intensity) if face_emotion in face_emotions() and intensity > 0
                        else None)                       # None: a relaxed face
                if feel is None and emotion != 'neutral':
                    log.warning('brain face emotion %r has no face emotion: the face relaxes', emotion)
                if msg['index'] == 0:
                    if feel is not None:                 # before speak_begin: the gesture follows its energy
                        self.ctrl.post('feel', *feel, rid=rid)
                    self.ctrl.post('speak_begin', rid=rid)
                heard = self.on_chunk_play
                self.ctrl.post('play_audio', msg['path'], msg['kana'], queued=True, last=msg['last'], feel=feel,
                               on_start=(lambda t=msg.get('text', ''), r=rid: heard(r, t)) if heard else None, rid=rid)
            elif op == 'done':
                self.stats[rid] = msg
                self.requests.pop(rid, None)
                log.info('response %s: %d/%d sentences%s, first audio after %.2f s, %.2f s of speech in %.2f s',
                         rid, msg['chunks'], msg['sentences'], ' (cancelled)' if msg['cancelled'] else '',
                         msg['first_chunk_s'], msg['audio_s'], msg['total_s'])
            elif op == 'audit':                    # the after-the-fact read-back check of a played sentence
                self.audits.append(msg)
                if not msg['exact']:
                    log.warning('audit: response %s sentence %d read back %r for %r (CER %.0f%%); kept %s',
                                rid, msg['index'], msg['heard'], msg['text'], 100 * msg['cer'], msg.get('wav'))
            elif op == 'error':
                self.stats[rid] = msg
                self.requests.pop(rid, None)
                log.error('voice request %s failed: %s', rid, msg['message'])
                self.ctrl.post('enter', 'LISTENING', rid=rid)
            else:
                log.error('voice server sent an unknown op %r', op)
        code = self.proc.wait()
        if code:
            log.error('voice server exited with code %d', code)
