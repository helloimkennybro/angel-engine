"""Compare ja->en models on this project's own lines (text only; run via run1.sh). The reader judges; reference = the lines_en.json translation."""
import json, os, re, sys, time
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
import torch
from transformers import MarianMTModel, MarianTokenizer
torch.set_num_threads(1)
CASES = []
for cid, ja_addr, en_addr in (('yuuka', '先生', 'Sensei'), ('camellia', '貴方', 'Rover')):
    for jp, en in list(json.load(open(os.path.join(GAME, 'characters', cid, 'lines_en.json'), encoding='utf-8')).items())[:8]:
        CASES.append((jp, en, ja_addr, en_addr))
EXTRA = [('こんにちは、貴方。帰ってよかったね。', '', '貴方', 'Rover'), ('もう、Alexと話してたの？ふふ、そんなことないでね。', '', '貴方', 'Rover'),
         ('はい、もちろん！2x + 6 = 20 を解きます。', '', '貴方', 'Rover'), ('先生、無理しすぎます。少しずつ休んでください。', '', '先生', 'Sensei'),
         ('そんなに連打して、私に会いたかったの？', '', '貴方', 'Rover'), ('まあ、いいでしょう。今回だけですよ、先生。', '', '先生', 'Sensei')]
CASES += EXTRA
res = {}
for name in ('opus-mt-ja-en', 'fugumt-ja-en'):
    path = os.path.join(GAME, 'engine', 'models', 'translate', name)
    t0 = time.time(); tok = MarianTokenizer.from_pretrained(path); m = MarianMTModel.from_pretrained(path).eval(); load = time.time() - t0
    out, t1 = [], time.time()
    for jp, _en, ja, en in CASES:
        src = jp.replace(ja, en)                      # the address word goes in as the name the subtitle should use
        with torch.no_grad():
            ids = m.generate(**tok([src], return_tensors='pt', truncation=True, max_length=128), num_beams=4, max_new_tokens=80)
        out.append(tok.decode(ids[0], skip_special_tokens=True))
    res[name] = out; print('%s: load %.1f s, %.0f ms per line' % (name, load, 1000 * (time.time() - t1) / len(CASES)))
for i, (jp, en, ja, addr) in enumerate(CASES):
    print('\nJP : %s\nREF: %s\nOPUS   : %s\nFUGUMT : %s' % (jp, en or '-', res['opus-mt-ja-en'][i], res['fugumt-ja-en'][i]))
