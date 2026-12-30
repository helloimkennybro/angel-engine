import sys, time, json, os
os.environ['TOKENIZERS_PARALLELISM'] = 'false'
import torch
torch.set_num_threads(2)
from transformers import MarianMTModel, MarianTokenizer, AutoTokenizer
G = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
lines = [
 'えへへ、先生、今日もお疲れ様です。', 'もう、そんなに撫でられたら恥ずかしいじゃないですか。', 'ちょっと待ってください、今計算しているところなんです。',
 '私は貴方のことをずっと見ていましたよ。逃がしませんから。', 'ふふ、今日はいい天気ですね。一緒にお散歩しませんか？', 'ええっ！？そ、そこはダメですってば！',
 '昨日は遅くまで書類の整理をしていて、少し寝不足なんです。', '分かりました。では、まずは基本から一緒に勉強しましょう。', 'ミレニアムの予算は、私がしっかり管理していますからね。',
 '貴方の声を聞くと、なんだか胸がざわざわして落ち着かなくなるんです。']
for repo in ('staka/fugumt-ja-en', 'Helsinki-NLP/opus-mt-ja-en'):
    t0 = time.time()
    tok = AutoTokenizer.from_pretrained(repo); m = MarianMTModel.from_pretrained(repo).eval()
    print('== %s  load %.1f s  params %.0fM' % (repo, time.time() - t0, sum(p.numel() for p in m.parameters()) / 1e6))
    tt = []
    for ja in lines:
        t = time.time()
        with torch.inference_mode():
            enc = tok([ja], return_tensors='pt'); out = m.generate(**enc, num_beams=4, max_new_tokens=96)
        tt.append(time.time() - t); print('  %.2fs %s -> %s' % (tt[-1], ja, tok.decode(out[0], skip_special_tokens=True)))
    print('  median %.2f s' % sorted(tt)[len(tt) // 2])
