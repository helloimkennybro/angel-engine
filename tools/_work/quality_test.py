"""The Quality choices (2.1.2): her brain at several precisions on the Mac (MLX 4/6/8-bit) and on a PC (GGUF Q4_K_M ... Q8_0),
her PyTorch voice in int8 on a PC processor (not on an NVIDIA card). Runs in a throw-away home: python3 tools/_work/quality_test.py"""
import os, sys, tempfile
HOME = tempfile.mkdtemp(prefix='angel-quality-')
os.environ['ANGEL_HOME'] = HOME
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from engine.pkgmgr import models
from engine.llm.config import load_config, save_config

ok = bad = 0
def check(name, cond, got=''):
    global ok, bad
    ok, bad = ok + bool(cond), bad + (not cond)
    print(('PASS ' if cond else 'FAIL ') + name + ('' if cond else '   got: %r' % (got,)))

def as_(system, kind):
    models.here = lambda: system
    models.accel = lambda: kind
    save_config({})
    cfg = load_config(); cfg.update(provider='local', local_path='', **models.default_brain(ram_gb=16)); save_config(cfg)

real_here, real_accel = models.here, models.accel
try:
    as_('macos-arm64', 'metal')
    qs = models.qualities('brain')
    check('Mac brain: three precisions, 4-bit picked', [q['label'] for q in qs] == ['Fast (4-bit)', 'Better (6-bit)', 'Best (8-bit)'] and qs[0]['picked'], qs)
    models.next_quality('brain')
    check('Mac brain: 6-bit loads next', load_config().get('repo_id') == 'mlx-community/Qwen3-8B-6bit', load_config().get('repo_id'))
    p = next(p for p in models.packs() if p['part'] == 'brain')
    check('Mac brain: 6-bit pack is its own folder and files', p['folder'] == 'repos/mlx-community--Qwen3-8B-6bit' and len(p['files']) == 10, p['folder'])
    models.next_quality('brain'); models.next_quality('brain')
    check('Mac brain: back to 4-bit', load_config().get('repo_id') == 'mlx-community/Qwen3-8B-4bit' and not models.quality('brain-mac'))
    cfg = load_config(); cfg.update(repo_id='someone/Other-Model'); save_config(cfg)
    models.next_quality('brain')
    check("Mac brain: a model the user chose is not replaced", load_config().get('repo_id') == 'someone/Other-Model', load_config().get('repo_id'))
    models.set_quality('brain-mac', '')
    check('Mac voice: still its five GGUF precisions', len(models.qualities('voice')) == 5)
    check('Mac voice: no int8 runtime', models.runtime('voice') == '')

    as_('windows', 'cpu')
    labels = [q['label'] for q in models.qualities('brain')]
    check('PC brain: four GGUF precisions', labels == ['Fast (Q4_K_M)', 'Good (Q5_K_M)', 'Better (Q6_K)', 'Best (Q8_0)'], labels)
    models.next_quality('brain')
    check('PC brain: Q5_K_M loads next', load_config().get('gguf_file') == 'Qwen3-8B-Q5_K_M.gguf', load_config().get('gguf_file'))
    models.set_quality('brain-pc', '')
    vq = models.qualities('voice')
    check('PC voice on a processor: FP32 and int8', [q['label'] for q in vq] == ['Full (FP32)', 'Faster (int8, not checked by ear)'] and vq[0]['picked'], vq)
    check('PC voice: int8 needs no other download', vq[1]['size'] == vq[0]['size'])
    models.next_quality('voice')
    check('PC voice: int8 picked -> runtime int8', models.runtime('voice') == 'int8', models.runtime('voice'))
    check('PC voice: same model file', models.voice_model_file().endswith(os.path.join('Irodori-TTS-v4.1-Small-MF', 'model.safetensors')))

    as_('windows', 'cuda')
    check('PC voice on an NVIDIA card: no int8 choice', models.qualities('voice') == [] and models.runtime('voice') == '', models.qualities('voice'))
    check('PC brain on an NVIDIA card: still four precisions', len(models.qualities('brain')) == 4)

    as_('windows', 'cpu')
    v = next(p for p in models.packs() if p['id'] == 'voice')
    check('PC voice with int8 picked earlier, default files unchanged', [f['path'] for f in v['files']][0] == 'model.safetensors')
finally:
    models.here, models.accel = real_here, real_accel
print('%d passed, %d failed' % (ok, bad))
sys.exit(1 if bad else 0)
