"""A voice SERVER stand-in for tests: the real VoiceService client code runs unchanged against it (say / chunks / part_done / done),
with silent audio files and realistic delays instead of the model. install(win) puts it on a Viewer (the window must be made --no-voice)."""
import json, os, queue, re, tempfile, threading, time, wave
from engine.voice.voice_worker import VoiceService

SYNTH_S = float(os.environ.get('FAKE_SYNTH_S', '1.6'))       # seconds from a part reaching the server to its first chunk
PLAY_S = float(os.environ.get('FAKE_PLAY_S', '2.2'))          # length of each chunk's (silent) audio


class _Proc:
    def __init__(self, r): self.stdout = os.fdopen(r, 'r', encoding='utf-8'); self.returncode = None
    def poll(self): return None
    def wait(self, timeout=None): return 0
    def kill(self): pass


def _wav():
    path = os.path.join(tempfile.mkdtemp(prefix='fakevoice_'), 'silence.wav')
    with wave.open(path, 'wb') as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000); w.writeframes(b'\x00\x00' * int(24000 * PLAY_S))
    return path


def install(win):
    r, w = os.pipe()
    out = os.fdopen(w, 'w', encoding='utf-8', buffering=1)
    todo, silence, count = queue.Queue(), _wav(), {}
    svc = VoiceService.__new__(VoiceService)
    svc.ctrl, svc.ready = win.ctrl, threading.Event()
    svc.info, svc.stats, svc.parts_done, svc.audits, svc.requests = {}, {}, {}, [], {}
    svc.lock, svc.transcripts, svc.next_tx, svc.quiet_sent, svc.on_chunk_play = threading.Lock(), {}, 0, -1e9, win._on_chunk_play
    svc.proc = _Proc(r)
    svc._send = lambda msg: todo.put(msg)

    def emit(msg):
        out.write(json.dumps(msg, ensure_ascii=False) + '\n')

    def server():
        emit({'op': 'ready', 'load_s': 0.0, 'warm_s': 0.0, 'device': 'fake'})
        while True:
            msg = todo.get()
            if msg.get('op') != 'say':
                continue
            time.sleep(SYNTH_S)
            rid = msg['rid']
            lines = [re.sub(r'^\[[^\]]*\]\s*', '', l).strip() for l in msg['text'].splitlines() if l.strip()]
            for k, text in enumerate(lines):
                i = count.get(rid, 0); count[rid] = i + 1
                emit({'op': 'chunk', 'rid': rid, 'index': i, 'face_index': msg.get('face_base', 0) + k, 'path': silence, 'kana': text,
                      'text': text, 'last': bool(msg['final']) and k == len(lines) - 1})
            emit({'op': 'part_done', 'rid': rid})
            if msg['final']:
                emit({'op': 'done', 'rid': rid, 'chunks': count.get(rid, 0), 'sentences': count.get(rid, 0), 'cancelled': False,
                      'first_chunk_s': SYNTH_S, 'audio_s': PLAY_S * count.get(rid, 0), 'total_s': SYNTH_S})
    threading.Thread(target=server, daemon=True).start()
    svc.relay = threading.Thread(target=svc._relay, daemon=True)
    svc.relay.start()
    win.voice = win.ctrl.voice = svc
    return svc
