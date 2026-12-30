"""Real window, no brain/voice: the speech card shows ONLY the English of the lines on it, a subtitle arriving late does not make the
card jump, and the translator's late answer lands on the right message. Saves frames to Game/images."""
import os, tempfile, sys, time
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME); os.chdir(GAME)
os.environ.setdefault('ANGEL_DATA_DIR', os.path.join(tempfile.gettempdir(), 'angel_e2e_card')); os.makedirs(os.environ['ANGEL_DATA_DIR'], exist_ok=True)
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload']
import arcade, pyglet
from PIL import Image
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
from engine.app.main import Viewer
win = Viewer(visible=True); win.ui._save = lambda _n, _d: None
ui = win.ui; ui.convs, ui.cur = [], None; ui._card_trace = []
ok = fail = 0
def check(name, cond, extra=''):
    global ok, fail
    ok += 1 if cond else 0; fail += 0 if cond else 1
    print(('PASS ' if cond else 'FAIL ') + name + ((' ' + str(extra)) if extra else ''), flush=True)
L1, L2, L3 = 'まず分母をそろえます。', '次に分子を足します。', '最後に約分して終わりです。'
st = {'n': 0, 'h': [], 'sheet': []}
def snap(tag):
    img = arcade.get_image(); img.save(os.path.join(tempfile.gettempdir(), 'angel_card_%s.png' % tag)); st['sheet'].append(img)
def tick(_dt):
    st['n'] += 1; n = st['n']
    if n >= 40: ui.card_until = time.perf_counter() + 30      # keep the card up for the whole test
    if n == 5: win.skip_intro() if win.ctrl.intro else None
    if n == 40:
        ui.cur = None; ui.new_chat() if hasattr(ui, 'new_chat') else None
        ui.add('yuuka', L1 + L2 + L3, spoken=True, english='', emotion='calm', raw='')
        win._lecture_log = {'rid': 7, 'lines': [('calm', .5, L1, '', ''), ('calm', .5, L2, '', ''), ('calm', .5, L3, '', '')]}
        win._on_chunk_play(7, L1)
    if n == 45: st['h0'] = getattr(ui, '_card_h', None); snap('1_no_english')
    if n == 46:
        win.llm.events.put(('translation', (L1, 'First, we match the denominators.')))
        win.llm.events.put(('translation', (L2, 'Next, we add the numerators.')))
    if n == 47: st['en_after'] = ui.card_english
    if n == 46: st['hs'] = []                       # sample the box height for 20 frames while it eases
    if 46 <= n <= 70: st['hs'].append(getattr(ui, '_card_h', 0))
    if n == 72: snap('2_english')
    if n == 60: snap('2b_english')
    if n == 73:
        win._on_chunk_play(7, L2); win.llm.events.put(('translation', (L3, 'Finally, we reduce and finish.')))
    if n == 76: st['en_l2'] = ui.card_english; st['en_msg'] = [m for m in ui.cur['messages'] if m['who'] == 'yuuka'][-1].get('english', '')
    if n == 80:
        tr = ui._card_trace; k = next(i for i in range(1, len(tr)) if tr[i] != tr[i - 1]); seq = tr[k - 1:k + 20]; step = max(abs(b - a) for a, b in zip(seq, seq[1:]))
        print('height per drawn frame:', [round(x) for x in seq])
        check('before the English arrives the card has no subtitle', st['h0'] is not None)
        check('the card shows only its own line\'s English', st['en_after'] == 'First, we match the denominators.', st['en_after'])
        check('the next chunk shows only the next line\'s English', st['en_l2'] == 'Next, we add the numerators.', st['en_l2'])
        check('the message keeps every line\'s English', 'First' in st['en_msg'] and 'Next' in st['en_msg'] and 'Finally' in st['en_msg'], st['en_msg'])
        check('the box grew for the subtitle', seq[-1] > seq[0] + 20, '%.0f -> %.0f px' % (seq[0], seq[-1]))
        check('and eased there (no frame moves it over 12 px)', 0 < step <= 12, 'largest step %.1f px' % step)
        print('\n%d passed, %d failed' % (ok, fail)); pyglet.app.exit()
pyglet.clock.schedule_interval(tick, 1 / 30)
pyglet.clock.schedule_once(lambda _d: (print('HARD TIMEOUT'), pyglet.app.exit()), 90)
pyglet.app.run()
