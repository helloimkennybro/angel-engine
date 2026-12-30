"""Translator latency/quality on real reply sentences (the shipped path, MLX if usable). Runs alone, no window.
usage: translate_latency.py"""
import os, sys, time
G = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, G); os.chdir(G)
import tempfile; os.environ.setdefault('ANGEL_DATA_DIR', tempfile.mkdtemp(prefix='tl_'))
from engine.llm import translator as T
T.preimport()
tr = T.Translator(); t0 = time.perf_counter(); tr.load(); print('load %.2f s  mlx_usable=%s' % (time.perf_counter() - t0, T.mlx_usable()), flush=True)
LINES = ['……でも、あなたがいるのなら、大丈夫。…私、待ってたの。', '……おやすみなさい。…私、待ってたの。', '……私、あなたが勉強しているの、好きなんですね。…でも、勉強の時間のほうが…私、待ってたの。', '今日、楽しみにしていた。', '……でも、誰と話してたの？ちょっと心配しちゃったよ。', 'ううん、貴方の役に立てたなら、それが一番嬉しい。', 'おやすみなさい。今日も一日、お疲れさま。',
         '大丈夫？今日は、私のために何かするの？……誰が私のことを知っているのか、心で見つめていたんだよ。', 'もー、あなたったら。そんなところ、触っちゃだめでしょ。', '先生、また無駄遣いですか？ちゃんと計画的に使ってください。']
tr.translate('こんにちは。')
ts = []
for ja in LINES:
    t = time.perf_counter(); en = tr.translate(ja, {'user': 'Rover'}); dt = time.perf_counter() - t; ts.append(dt)
    print('%5.2f s  %s\n         -> %s' % (dt, ja, en), flush=True)
print('median %.2f s  worst %.2f s' % (sorted(ts)[len(ts) // 2], max(ts)))
