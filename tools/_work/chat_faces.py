"""Real window, no voice: a reply of six sentences with different emotions plays through the app's own unvoiced-reply path
(the same per-sentence face the voiced path uses); one face crop is taken in the middle of each sentence and stitched into a sheet.
   CHARACTER=yuuka python3 tools/_work/chat_faces.py <tag>      (run via run1.sh; caffeinate -u -t 5 first)"""
import os, sys, time
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, GAME); os.chdir(GAME)
TAG = sys.argv[1] if len(sys.argv) > 1 else 'x'
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload', '--no-assets']
from PIL import Image, ImageDraw
import pyglet
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
from engine.app.main import Viewer
win = Viewer(visible=True); win.FPS = 30
win.ui._save = lambda _n, _d: None
cid = os.environ.get('CHARACTER', 'yuuka')
SEQ = [('happy', .8), ('embarrassed', .9), ('stern', .8), ('surprised', .9), ('playful', .8), ('concerned', .8)]
if cid == 'camellia':
    SEQ = [('warm', .7), ('playful', .8), ('yandere', .9), ('sad', .8), ('amused', .8), ('yandere', 1.0)]
TEXT = ['はい、先生。', '……そんなに見ないでください。', 'また無駄遣いですか？', 'えっ、本当ですか！', 'ふふ、冗談ですよ。', '無理しないでくださいね。']
if cid == 'camellia':
    TEXT = ['おかえり、貴方。', 'ねえ、今日は誰と話してたの？', 'ふふ、全部教えてね。ちゃんと覚えておくから。', 'そっか……少し寂しかったな。', 'なんてね、冗談だよ。', 'もう、どこにも逃がさないよ？']
frames, st = [], {'go': False}
CROP = (.33, .06, .65, .46) if cid == 'camellia' else (.16, .02, .66, .62)

def grab():
    win.switch_to(); win.on_draw()
    w, h = win.get_framebuffer_size()
    return Image.frombytes('RGBA', (w, h), win.ctx.screen.read(components=4)).transpose(Image.Transpose.FLIP_TOP_BOTTOM).convert('RGB')

def snap(i):
    im = grab(); w, h = im.size
    f = im.crop((int(w * CROP[0]), int(h * CROP[1]), int(w * CROP[2]), int(h * CROP[3]))); f = f.resize((480, int(480 * f.size[1] / f.size[0])))
    frames.append((SEQ[i][0], f))

def done(_dt):
    cols = 3; rows = (len(frames) + cols - 1) // cols; fh = max(f.size[1] for _, f in frames)
    sheet = Image.new('RGB', (480 * cols, fh * rows)); d = ImageDraw.Draw(sheet)
    for i, (n, f) in enumerate(frames):
        sheet.paste(f, ((i % cols) * 480, (i // cols) * fh)); d.text(((i % cols) * 480 + 8, (i // cols) * fh + 6), '%d %s' % (i + 1, n), fill=(255, 40, 40))
    out = os.path.join(GAME, 'images', '191_chat_faces_%s_%s.png' % (cid, TAG)); sheet.save(out); print('saved', out); pyglet.app.exit()

def go(_dt):
    lines = [(e, l, TEXT[i], '', '') for i, (e, l) in enumerate(SEQ)]
    face_lines = [(e, l) for e, l in SEQ]
    cfg = {'characters_per_second': 8.0, 'sentence_pause': 0.2}
    win._start_unvoiced_reply(lines, face_lines, cfg)
    t = 0.0
    for i, (e, l) in enumerate(SEQ):
        dur = max(0.65, len(TEXT[i]) / 8.0) + 0.2
        pyglet.clock.schedule_once(lambda _d, i=i: snap(i), t + dur * 0.7); t += dur
    pyglet.clock.schedule_once(done, t + 0.8)

def watch(_dt):
    if not st['go'] and not win.ctrl.intro:
        st['go'] = True; pyglet.clock.schedule_once(go, 0.5)
pyglet.clock.schedule_interval(watch, 0.1)
pyglet.app.run()
