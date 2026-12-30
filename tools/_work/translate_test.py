"""Subtitle guarantee test (isolated; text only, no voice/brain). Run via run1.sh with the app's Python (-I)."""
import json, os, sys, threading, time
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME)
from engine.llm import translator, service
ok = fail = 0
def check(name, cond, extra=''):
    global ok, fail
    if cond: ok += 1
    else: fail += 1
    print(('PASS ' if cond else 'FAIL ') + name + (('  ' + str(extra)) if extra else ''))

check('translator installed', translator.installed())
check('available by default', translator.available())
os.environ['ANGEL_SUBTITLES'] = 'brain'; check('ANGEL_SUBTITLES=brain turns it off', not translator.available()); del os.environ['ANGEL_SUBTITLES']

# prompts: Japanese only
for cid in ('yuuka', 'yuuka_pajama', 'camellia'):
    from engine import pack
    c = pack.load_config(cid) if hasattr(pack, 'load_config') else json.load(open(os.path.join(GAME, 'characters', cid, 'character.json'), encoding='utf-8'))
    t = service.persona_prompt(c)
    check(cid + ': prompt asks for Japanese only', '⟨⟩' not in t and 'subtitle' not in t.lower())
    check(cid + ': few-shot has no English half', not any('⟨⟩' in m['content'] for m in service.few_shot(c)))

# every line of every character gets a subtitle, with the right address word
CASES = []
for cid, names in (('yuuka', {'先生': 'Sensei'}), ('camellia', {'貴方': 'Rover'})):
    for jp in json.load(open(os.path.join(GAME, 'characters', cid, 'lines_en.json'), encoding='utf-8')):
        CASES.append((cid, jp, names))
CASES += [('yuuka', 'まあ、いいでしょう。今回だけですよ、先生。', {'先生': 'Sensei'}), ('camellia', 'こんにちは、貴方。帰ってよかったね。', {'貴方': 'Rover'}),
          ('camellia', '貴方の手、あったかいね。', {'貴方': 'Rover'}), ('yuuka', 'はい、もちろん！2x + 6 = 20 を解きます。', {'先生': 'Sensei'})]
done = {}
ev = threading.Event()
def cb(ja, en):
    done.setdefault(ja, en)
    if len(done) >= len({c[1] for c in CASES}): ev.set()
t0 = time.time()
for cid, jp, names in CASES: translator.submit(jp, names, cb)
check('all lines translated within 120 s', ev.wait(120), '%d/%d in %.0f s' % (len(done), len({c[1] for c in CASES}), time.time() - t0))
empty = [jp for _c, jp, _n in CASES if not done.get(jp)]
check('no line without a subtitle', not empty, empty)
check('no line still in Japanese', not [jp for jp, en in done.items() if translator.CJK.search(en)])
for cid, jp, names in CASES:
    en = done.get(jp, '')
    for w, shown in names.items():
        if w in jp: check('%s: "%s" printed as %s' % (cid, w, shown), shown.lower() in en.lower(), en)
check('no "teacher/doctor/professor" left where she says 先生', not [e for j, e in done.items() if '先生' in j and translator.TITLES.search(e)])
check('2x + 6 = 20 kept', '2x + 6 = 20' in done.get('はい、もちろん！2x + 6 = 20 を解きます。', ''), done.get('はい、もちろん！2x + 6 = 20 を解きます。'))
check('capital first letter and "I"', all(e.lstrip('.…- ')[:1].isupper() for e in done.values() if e) and not any(' i ' in ' ' + e + ' ' for e in done.values()))
for jp, en in done.items(): print('   ', jp, '->', en)
# degenerate output detection
check('loop detection', translator.degenerate('sniff sniff sniff sniff sniff', 'x') and translator.degenerate('', 'x') and translator.degenerate('私は', 'x'))
check('normal sentence not flagged', not translator.degenerate('Sensei, are you tired?', '先生、疲れてるんですか？'))
# cache
t1 = time.time(); again = translator.translate(CASES[0][1], CASES[0][2]); check('cached answer is instant', time.time() - t1 < 0.05 and again == done[CASES[0][1]])
# unavailable -> old behaviour
os.environ['ANGEL_SUBTITLES'] = 'brain'
c = json.load(open(os.path.join(GAME, 'characters', 'yuuka', 'character.json'), encoding='utf-8'))
check('with the translator off the bilingual prompt returns', '⟨⟩' in service.persona_prompt(c))
print('\n%d passed, %d failed' % (ok, fail)); sys.exit(1 if fail else 0)
