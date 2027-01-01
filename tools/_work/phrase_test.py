"""'Start on her first phrase': the app's streamed cut (lecture.FirstSentence(phrase=True), fed a few characters at a time) gives the
voice server the same sentences as the server's own cut of the whole reply (voice_server.first_phrase). Without the setting, nothing
changes. python3 tools/_work/phrase_test.py"""
import os, sys
G = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path[:0] = [G, os.path.join(G, 'engine', 'voice'), os.path.join(G, 'engine', 'voice', 'tts')]
from engine.app.lecture import FirstSentence
import voice_server as vs

REPLIES = [
    '[neutral 0.6] 二次方程式は、まず式を整理して、それから解の公式に当てはめれば解けます。',
    '[stern 0.6] 先生、また無駄遣いしましたね？領収書、ちゃんと見せてください。',       # 先生、 is too short: the sentence decides
    '[happy 0.6] その書類なら、もう机の上に置いておきました。',
    '[neutral 0.5] わかりました。それでは、明日の朝九時に確認しましょう。',             # no 、 in the first sentence
    '[embarrassed 0.7] べ、別に先生のために作ったわけじゃありません。',                 # べ、 is too short
    '[confident 0.5] 今月の予算は、あと少し。',                                         # only 3 after the 、: no cut
    '[neutral 0.6] 今日の予定を確認しますね、先生。\n[happy 0.5] 会議は三時からです。',
]

def server_items(text, phrase):
    items = vs.split_tagged(text)
    if phrase and items:
        n = vs.first_phrase(items[0][0])
        if n:
            s0, e0, k0 = items[0]
            items = [(s0[:n], e0, k0), (s0[n:], e0, k0)] + items[1:]
    return [(s, e) for s, e, _k in items]

ok = bad = 0
for phrase in (False, True):
    for text in REPLIES:
        fs, parts = FirstSentence(phrase), []
        for i in range(0, len(text), 3):
            parts += fs.feed(text[i:i + 3])
        parts += fs.feed('', final=True)
        streamed = []
        for k, p in enumerate(parts):
            streamed += server_items(p, phrase and k == 0)
        whole = server_items(text, phrase)
        same = streamed == whole
        ok, bad = ok + same, bad + (not same)
        early = parts[0] if len(parts) > 1 else '(nothing early)'
        print(('PASS' if same else 'FAIL'), 'phrase' if phrase else 'sentence', '| first part:', early, '' if same else '\n   streamed %r\n   whole    %r' % (streamed, whole))
print('%d passed, %d failed' % (ok, bad))
sys.exit(1 if bad else 0)
