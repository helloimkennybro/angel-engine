"""LFM2-350M-ENJP-MT on this project's lines (text only; run via run1.sh): plain, and with the address word swapped for the subtitle name."""
import json, os, sys, time
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
import torch
from transformers import AutoModelForCausalLM, AutoTokenizer
torch.set_num_threads(2)
path = os.path.join(GAME, 'engine', 'models', 'translate', 'lfm2-350m-enjp-mt')
dev = os.environ.get('DEV', 'cpu')
tok = AutoTokenizer.from_pretrained(path)
t0 = time.time(); m = AutoModelForCausalLM.from_pretrained(path, dtype=torch.bfloat16 if dev == 'mps' else torch.float32).to(dev).eval(); print('load %.1f s on %s' % (time.time() - t0, dev))
CASES = []
for cid, ja, en in (('yuuka', '先生', 'Sensei'), ('camellia', '貴方', 'Rover')):
    for jp, ref in list(json.load(open(os.path.join(GAME, 'characters', cid, 'lines_en.json'), encoding='utf-8')).items())[:8]:
        CASES.append((jp, ref, ja, en))
CASES += [('こんにちは、貴方。帰ってよかったね。', '', '貴方', 'Rover'), ('もう、Alexと話してたの？ふふ、そんなことないでね。', '', '貴方', 'Rover'),
          ('はい、もちろん！2x + 6 = 20 を解きます。', '', '貴方', 'Rover'), ('先生、無理しすぎます。少しずつ休んでください。', '', '先生', 'Sensei'),
          ('そんなに連打して、私に会いたかったの？', '', '貴方', 'Rover'), ('まあ、いいでしょう。今回だけですよ、先生。', '', '先生', 'Sensei')]
def tr(text):
    ids = tok.apply_chat_template([{'role': 'system', 'content': 'Translate to English.'}, {'role': 'user', 'content': text}], add_generation_prompt=True, return_tensors='pt', return_dict=True).to(dev)
    with torch.no_grad():
        out = m.generate(**ids, do_sample=False, repetition_penalty=1.05, max_new_tokens=80)
    return tok.decode(out[0][ids['input_ids'].shape[1]:], skip_special_tokens=True).strip()
t1 = time.time(); rows = []
for jp, ref, ja, en in CASES:
    rows.append((jp, ref, tr(jp), tr(jp.replace(ja, en))))
print('%.0f ms per translation' % (1000 * (time.time() - t1) / (2 * len(CASES))))
for jp, ref, a, b in rows: print('\nJP : %s\nREF: %s\nPLAIN: %s\nSWAP : %s' % (jp, ref or '-', a, b))
