"""Paired voice samples for the ear: the same reply, same seed, rendered (A) as ONE take and (B) with the FIRST sentence as its own take (the faster start).
Writes WAVs to Game/audio_samples/first_split/ (B is its two takes joined with the app's own 0.25 s pause). Heavy: one voice server at a time, normal priority."""
import json, os, shutil, sys, time, wave
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME); os.chdir(GAME)
import numpy as np
from engine.voice.voice_worker import VoiceService
TEXTS = ['[warm 0.5] おはようございます、先生。今日もよろしくお願いします。',
         '[warm 0.5] 先生、無理しないでください。少し休憩しましょう。',
         '[concerned 0.6] 先生、お昼はちゃんと食べましたか？それとも、また忘れていたんですか？',
         '[happy 0.6] どういたしまして、先生。お役に立ててよかったです。']
OUT = os.path.join(GAME, 'audio_samples', 'first_split'); os.makedirs(OUT, exist_ok=True)
class Ctrl:
    def __init__(self): self.n = 0; self.chunks = []
    def new_response(self): self.n += 1; return self.n
    def post(self, kind, *a, **k):
        if kind == 'play_audio': self.chunks.append((k.get('rid'), a[0]))
def read(path):
    with wave.open(path) as w:
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768, w.getframerate()
def write(path, y, sr):
    with wave.open(path, 'wb') as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr); w.writeframes((np.clip(y, -1, 1) * 32767).astype(np.int16).tobytes())
for tag, flag in (('A_one_take', '0'), ('B_first_sentence_split', '1')):
    os.environ['ANGEL_FIRST_SPLIT'] = flag
    ctrl = Ctrl(); svc = VoiceService(ctrl); svc.ready.wait(300)
    for i, text in enumerate(TEXTS, 1):
        n0 = len(ctrl.chunks); rid = svc.say(text.split('] ', 1)[1], text.split(' ')[0][1:], float(text.split(' ')[1].rstrip(']')), seed=4242, audit=False)
        t = time.time()
        while rid not in svc.stats and time.time() - t < 90: time.sleep(0.1)
        mine = [p for r, p in ctrl.chunks if r == rid]
        parts = [read(p) for p in mine]; sr = parts[0][1]
        y = np.concatenate([np.concatenate([a, np.zeros(int(0.25 * sr), dtype=np.float32)]) if j < len(parts) - 1 else a for j, (a, _s) in enumerate(parts)])
        write(os.path.join(OUT, '%d_%s.wav' % (i, tag)), y, sr)
        print(tag, i, '%d take(s), first take after %.2f s' % (len(mine), svc.stats[rid]['first_chunk_s']), flush=True)
    svc.ask_quit(); time.sleep(2)
open(os.path.join(OUT, 'texts.txt'), 'w', encoding='utf-8').write('\n'.join('%d  %s' % (i, t) for i, t in enumerate(TEXTS, 1)) + '\n')
