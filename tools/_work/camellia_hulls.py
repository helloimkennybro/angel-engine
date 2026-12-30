"""Real window, Camellia: head / body hull extents in world units + a screenshot with them drawn (to place the chest circle). out.png"""
import os, sys
G = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, G); os.chdir(G)
sys.path.insert(0, os.path.join(G, 'tools', '_work'))
import iso_env; iso_env.isolate('camellia', characters=False)
sys.argv = ['run.py', '--no-voice', '--no-llm-autoload']
import arcade, numpy as np
from engine.app.audio import Audio
Audio.VOICE_VOLUME = 0.0; Audio.MUSIC_VOLUME = 0.0
from engine.app import main as M
win = M.Viewer(); m = win.model
win.ui._save = lambda *_: None
for _ in range(120): win.on_update(1 / 60)
win.on_draw()
h, b = m._hulls['head'], m._hulls['body']
print('head hull x %.0f..%.0f y %.0f..%.0f centre %.0f %.0f' % (h[:, 0].min(), h[:, 0].max(), h[:, 1].min(), h[:, 1].max(), m.head.cx, m.head.cy))
print('body hull x %.0f..%.0f y %.0f..%.0f' % (b[:, 0].min(), b[:, 0].max(), b[:, 1].min(), b[:, 1].max()))
print('view', getattr(win, 'zoom', None), win.width, win.height)
arcade.get_image().save(sys.argv[0] if False else os.path.join(G, 'images', '251_camellia_view.png'))
