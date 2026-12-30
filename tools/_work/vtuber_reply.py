"""Real window, Camellia, no voice: a bilingual model reply goes through the app's own reply path (card, history, faces,
talk) and a contact sheet of her face + the card is saved. Usage: vtuber_reply.py out.png"""
import os, sys, time
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME)
os.environ['CHARACTER'] = 'camellia'; sys.argv += ['--no-voice', '--no-llm-autoload']
from engine.app import main as M
import arcade
from PIL import Image, ImageDraw
from engine.app import ui as _ui_mod; _ui_mod.AssistantUI._save = lambda self, _n, _d: None        # nothing a test does may be written to the user's data
win = M.Viewer(visible=True)
if win.ui is not None: win.ui._save = lambda _n, _d: None        # a test never writes the user's settings or chats
if win.ui is not None and win.ui.settings.get('skip_intro') is False: pass
def frames(n):
    for _ in range(n): win.on_update(1 / 60)
    win._sync_viewport(); win.on_draw()
def snap(label):
    im = arcade.get_image().convert('RGB').resize((640, 360)); ImageDraw.Draw(im).text((6, 5), label, fill=(200, 0, 0)); return im
frames(60); win.ui.settings['subtitles'] = True
text = ('[happy 0.7] こんにちは！今日も会えて嬉しいです。 ⟨⟩ Hello! I am happy to see you today.\n'
        '[embarrassed 0.7] そ、そんなに見つめないでください……。 ⟨⟩ P-please do not stare at me like that...\n'
        '[curious 0.6] ところで、今日は何をしていたんですか？ ⟨⟩ By the way, what were you doing today?')
win._finish_reply(text)
shots = []
for k, sec in enumerate((0.4, 2.6, 5.0, 7.5)):
    frames(int(sec * 60) if k == 0 else int((sec - (0.4, 2.6, 5.0, 7.5)[k - 1]) * 60)); shots.append(snap('t=%.1fs state %s' % (sec, win.ctrl.state)))
print('state at end:', win.ctrl.state, '| messages:', len(win.ui.cur['messages']) if win.ui.cur else None)
sheet = Image.new('RGB', (1280, 720))
for k, im in enumerate(shots): sheet.paste(im, ((k % 2) * 640, (k // 2) * 360))
sheet.save(sys.argv[1]); print('saved', sys.argv[1]); win.close()
