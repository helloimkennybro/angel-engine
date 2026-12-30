"""Real window, no voice: a long bilingual reply in the card at the default zoom and at 1.8x it; a sheet per character. usage: card_faces.py <character> <out.png>"""
import os, sys, time
G = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, G); os.chdir(G)
sys.path.insert(0, os.path.join(G, 'tools', '_work'))
character, out = sys.argv[1], sys.argv[2]
import iso_env; iso_env.isolate(character, characters=False)
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload']
import arcade
from PIL import Image
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
from engine.app import main as M
win = M.Viewer(); win.ui._save = lambda *_: None
if win.ctrl.intro: win.skip_intro()
def frames(n):
    for _ in range(n): win.on_update(1 / 60); win.on_draw()
frames(90)
win.ui.settings['subtitles'] = 'Both'
jp = ['[concerned 0.6] 最近ちゃんと眠れていますか？夜更かしばかりしていると、体を壊してしまいますよ。 ⟨⟩ Have you been sleeping properly lately? If you keep staying up late, you will ruin your health.',
      '[stern 0.6] 睡眠は大切です。毎日同じ時間に寝て、同じ時間に起きるのが一番いいんです。 ⟨⟩ Sleep matters. Going to bed and waking up at the same time every day is the best way.',
      '[warm 0.6] もし眠れないなら、寝る前にスマホを見るのをやめて、温かい飲み物を飲んでみてください。 ⟨⟩ If you cannot sleep, stop looking at your phone before bed and try a warm drink.',
      '[embarrassed 0.6] べ、別に心配だからじゃありません。ただ、仕事に支障が出たら困るだけです！ ⟨⟩ I-it is not that I am worried about you. I just do not want it to get in the way of work!']
base = win.zoom; shots = []
for k in (1.0, 1.8):
    win.zoom = min(base * k, win.MAX_ZOOM); frames(20)
    win._finish_reply('\n'.join(jp)); win.ui.card_t0 = time.perf_counter() - 3.0
    time.sleep(0.5); frames(40)
    im = arcade.get_image().convert('RGB'); shots.append(im.resize((900, int(900 * im.size[1] / im.size[0]))))
    win.ui.card_until = 0; frames(60)
w, h = shots[0].size; sheet = Image.new('RGB', (w * 2, h))
for i, im in enumerate(shots): sheet.paste(im, (i * w, 0))
sheet.save(out); print('saved', out)
