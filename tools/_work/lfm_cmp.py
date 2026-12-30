import os, sys, time
G = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, G)
from engine.llm import translator as T
exec(open(os.path.join(G, 'tools', '_work', 'marian_cmp.py')).read().split('for repo in')[0].split('lines = ')[1].join(['lines = ', '']) if False else '')
lines = [
 'えへへ、先生、今日もお疲れ様です。', 'もう、そんなに撫でられたら恥ずかしいじゃないですか。', 'ちょっと待ってください、今計算しているところなんです。',
 '私は貴方のことをずっと見ていましたよ。逃がしませんから。', 'ふふ、今日はいい天気ですね。一緒にお散歩しませんか？', 'ええっ！？そ、そこはダメですってば！',
 '昨日は遅くまで書類の整理をしていて、少し寝不足なんです。', '分かりました。では、まずは基本から一緒に勉強しましょう。', 'ミレニアムの予算は、私がしっかり管理していますからね。',
 '貴方の声を聞くと、なんだか胸がざわざわして落ち着かなくなるんです。']
names = {'先生': 'Sensei'}
tt = []
for ja in lines:
    t = time.time(); en = T.translate(ja, names); tt.append(time.time() - t); print('  %.2fs %s' % (tt[-1], en))
print('median %.2f s' % sorted(tt)[len(tt) // 2])
