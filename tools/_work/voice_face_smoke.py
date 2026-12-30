"""Verify brain face cues stay distinct from calm voice tags without starting the voice server."""

import io
import json
import os
import sys

GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME)
os.chdir(GAME)

from engine import pack
from engine.app.main import configure
from engine.voice.voice_worker import VoiceService

configure(pack.current())


class Controller:
    def __init__(self):
        self.commands = []
        self.next_rid = 41

    def new_response(self):
        return self.next_rid

    def post(self, cmd, *args, **kwargs):
        self.commands.append((cmd, args, kwargs))


class Process:
    def __init__(self, messages):
        self.stdout = io.StringIO('\n'.join(json.dumps(message) for message in messages) + '\n')

    def wait(self):
        return 0


ctrl = Controller()
service = VoiceService.__new__(VoiceService)
service.ctrl = ctrl
service.requests = {}
service.lock = None
service.stats = {}
service.audits = []
service.transcripts = {}
sent = []
service._send = lambda msg: sent.append(msg)

text = '[warm 0.40] 予算を確認します。\n[warm 0.40] 無理はしないでください。'
face = [('stern', 0.82), ('concerned', 0.68)]
rid = service.say(text, emotion='warm', intensity=0.4, face=face)
assert rid == 41
assert sent[0]['text'] == text
assert sent[0]['face'] == tuple(face)
service.proc = Process([
    {'op': 'chunk', 'rid': rid, 'index': 0, 'face_index': 0, 'last': False,
     'path': 'chunk0.wav', 'kana': 'よさん', 'emotion': 'warm', 'intensity': 0.4},
    {'op': 'chunk', 'rid': rid, 'index': 1, 'face_index': 1, 'last': True,
     'path': 'chunk1.wav', 'kana': 'むり', 'emotion': 'warm', 'intensity': 0.4},
    {'op': 'done', 'rid': rid, 'chunks': 2, 'sentences': 2, 'cancelled': False,
     'first_chunk_s': 0.1, 'audio_s': 2.0, 'total_s': 1.0},
])
service._relay()

chunks = [kwargs['feel'] for cmd, _args, kwargs in ctrl.commands if cmd == 'play_audio']
assert chunks == face, chunks
first_feel = next(args for cmd, args, _kwargs in ctrl.commands if cmd == 'feel')
assert first_feel == face[0], first_feel
assert all(message['emotion'] == 'warm' for message in sent)
print('PASS voice worker: calm voice tags unchanged; chunk faces=', chunks)
