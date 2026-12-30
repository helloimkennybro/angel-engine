"""Real window, no voice: a LONG bilingual reply in a character's card; frames over time to see that the box stops under
her chin and turns pages. Usage: CHARACTER=yuuka_pajama long_card.py out.png"""
import os, sys, time
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME)
os.environ.setdefault('CHARACTER', 'yuuka_pajama'); sys.argv += ['--no-voice', '--no-llm-autoload']
from engine.app import main as M
import arcade
from PIL import Image, ImageDraw
from engine.app import ui as _ui_mod; _ui_mod.AssistantUI._save = lambda self, _n, _d: None        # nothing a test does may be written to the user's data
win = M.Viewer(visible=True)
if win.ui is not None: win.ui._save = lambda _n, _d: None        # a test never writes the user's settings or chats
def frames(n):
    for _ in range(n): win.on_update(1 / 60)
    win._sync_viewport(); win.on_draw()
win.skip_intro(); frames(90); win.ui.settings['subtitles'] = 'Both'
jp = ['[concerned 0.6] 先生、最近ちゃんと眠れていますか？夜更かしばかりしていると、体を壊してしまいますよ。 ⟨⟩ Sensei, have you been sleeping properly lately? If you keep staying up late, you will ruin your health.',
      '[stern 0.6] 睡眠は大切です。毎日同じ時間に寝て、同じ時間に起きるのが一番いいんです。 ⟨⟩ Sleep matters. Going to bed and waking up at the same time every day is the best way.',
      '[warm 0.6] もし眠れないなら、寝る前にスマホを見るのをやめて、温かい飲み物を飲んでみてください。 ⟨⟩ If you cannot sleep, stop looking at your phone before bed and try a warm drink.',
      '[embarrassed 0.6] べ、別に先生のことが心配だからじゃありません。ただ、仕事に支障が出たら困るだけです！ ⟨⟩ I-it is not that I am worried about you. I just do not want it to get in the way of work!']
win._finish_reply('\n'.join(jp))
shots = []; t = 0.0
for sec in (0.8, 4.0, 8.0, 12.0, 16.0, 22.0):
    time.sleep(sec - t); t = sec                  # the card types in WALL-CLOCK time
    frames(30)
    shots.append(arcade.get_image().convert('RGB').resize((640, 360)))
sheet = Image.new('RGB', (1280, 1080))
for k, im in enumerate(shots): sheet.paste(im, ((k % 2) * 640, (k // 2) * 360))
sheet.save(sys.argv[1]); print('saved', sys.argv[1]); win.close()
