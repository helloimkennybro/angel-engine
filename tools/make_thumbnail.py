"""Render a character's menu thumbnail (characters/<id>/thumb.png): her face, from her idle pose.

    python3 tools/make_thumbnail.py <id> [--box x0,y0,x1,y1]

The box is the crop in a 1280x720 frame (default: the character.json "thumbnail_box", else Yuuka's face). The
menu cuts the image to its slanted card itself, so this is a plain crop (aspect about 1.4).
"""
import os
import sys

GAME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, GAME)


def main():
    cid = sys.argv[1]
    os.environ['CHARACTER'] = cid
    from PIL import Image
    from engine import pack
    from engine.app import main as M
    c = pack.current()
    box = c.cfg.get('thumbnail_box', (230, 10, 870, 467))
    if '--box' in sys.argv:
        box = tuple(int(v) for v in sys.argv[sys.argv.index('--box') + 1].split(','))
    full = os.path.join(GAME, 'images', f'thumb_src_{cid}.png')
    if M.rig_family(c.cfg) != 'spine':                 # a Live2D character: the real window (its backdrop and framing), no buttons in the crop
        import tempfile, arcade
        os.environ.setdefault('ANGEL_DATA_DIR', tempfile.mkdtemp(prefix='thumb_data_'))
        sys.argv = ['run.py', '--no-voice', '--no-llm-autoload']
        win = M.Viewer()
        win.ui._save = lambda *_: None
        if win.ctrl.intro:
            win.skip_intro()
        for _ in range(240):
            win.on_update(1 / 60)
        win.on_draw()
        im = arcade.get_image().convert('RGB')
        k = im.width / win.width
        im.save(full)
        win.close()
        box = c.cfg.get('thumbnail_box') or (390, 40, 890, 397)           # window points: her head and a little shoulder (aspect 1.4)
        img = im.crop(tuple(int(v * k) for v in box))
    else:
        M.shot(full, 2.0, size=(2560, 1440))
        img = Image.open(full).crop(tuple(v * 2 for v in box))
    w = 400
    img = img.resize((w, round(w * img.height / img.width)), Image.LANCZOS)
    out = os.path.join(c.dir, 'thumb.png')
    img.save(out)
    print('saved', out, img.size)


if __name__ == '__main__':
    main()
