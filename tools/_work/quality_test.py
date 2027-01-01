"""The Quality choices (v1.1.0): her brain and her voice come at the same precisions on every system: Full (16-bit), 8, 6 and 4-bit.
Mac: MLX brain, speech.cpp voice. PC: GGUF brain; PyTorch voice in Full and int8 (processor), speech.cpp for 8-bit on an NVIDIA card
and for 6 and 4-bit. The full 16-bit brain needs 24 GB. Runs in a throw-away home: python3 tools/_work/quality_test.py"""
import os, sys, tempfile
HOME = tempfile.mkdtemp(prefix='angel-quality-')
os.environ['ANGEL_HOME'] = HOME
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from engine.pkgmgr import models
from engine.llm import platform as hw
from engine.llm.config import load_config, save_config

ok = bad = 0
def check(name, cond, got=''):
    global ok, bad
    ok, bad = ok + bool(cond), bad + (not cond)
    print(('PASS ' if cond else 'FAIL ') + name + ('' if cond else '   got: %r' % (got,)))

def as_(system, kind, ram=16.0):
    models.here = lambda: system
    models.accel = lambda: kind
    hw.total_ram_gb = lambda: ram
    models.save_choices(quality={})
    save_config({})
    cfg = load_config(); cfg.update(provider='local', local_path='', **models.default_brain()); save_config(cfg)

def bits(qs):
    """The precision of each choice, as the user reads it: Full, 8, 6 or 4(-bit)."""
    return [q['label'].split('-bit')[0].split(' ')[0] for q in qs]

real = models.here, models.accel, hw.total_ram_gb
try:
    # ---- Mac, 16 GB: the 16-bit brain does not fit; everything else matches
    as_('macos-arm64', 'metal')
    bq, vq = models.qualities('brain'), models.qualities('voice')
    check('Mac 16 GB brain: 8, 6 and 4-bit (no Full: it needs 24 GB)', bits(bq) == ['8', '6', '4'], bits(bq))
    check('Mac brain: 4-bit is the default and picked', [q['label'] for q in bq if q['picked']] == ['4-bit'] and bq[-1]['default'], bq)
    check('Mac voice: Full, 8, 6 and 4-bit', bits(vq) == ['Full', '8', '6', '4'], bits(vq))
    check('Mac voice: Full (F16) is the default and picked', vq[0]['picked'] and vq[0]['default'] and vq[0]['label'] == 'Full (F16)', vq)
    check('Mac voice: speech.cpp', models.voice_engine() == 'speechcpp' and models.runtime('voice') == '')
    models.next_quality('brain')
    check('Mac brain: after 4-bit comes 8-bit', load_config().get('repo_id') == 'mlx-community/Qwen3-8B-8bit', load_config().get('repo_id'))
    models.next_quality('brain')
    p = next(p for p in models.packs() if p['part'] == 'brain')
    check('Mac brain: 6-bit is its own folder and files', p['folder'] == 'repos/mlx-community--Qwen3-8B-6bit' and len(p['files']) == 10, p['folder'])
    models.next_quality('brain')
    check('Mac brain: back to 4-bit, stored as the default', load_config().get('repo_id') == 'mlx-community/Qwen3-8B-4bit'
          and not models.quality('brain-mac'), (load_config().get('repo_id'), models.quality('brain-mac')))
    cfg = load_config(); cfg.update(repo_id='someone/Other-Model'); save_config(cfg)
    models.next_quality('brain')
    check('Mac brain: a model the user chose is not replaced', load_config().get('repo_id') == 'someone/Other-Model', load_config().get('repo_id'))
    models.next_quality('voice')
    check('Mac voice: after Full comes 8-bit (Q8_0)', models.voice_files()[0].endswith('Irodori-TTS-866M-MF-v4.1-Q8_0.gguf'), models.voice_files())

    # ---- Mac, 32 GB: the full 16-bit brain too
    as_('macos-arm64', 'metal', 32.0)
    bq = models.qualities('brain')
    check('Mac 32 GB brain: Full, 8, 6 and 4-bit', bits(bq) == ['Full', '8', '6', '4'], bits(bq))
    models.set_quality('brain-mac', 'bf16')
    check('Mac brain: Full loads the bf16 repository', load_config().get('repo_id') == 'mlx-community/Qwen3-8B-bf16', load_config().get('repo_id'))
    p = next(p for p in models.packs() if p['part'] == 'brain')
    check('Mac brain: Full is 12 files, 16.4 GB, all with checksums', len(p['files']) == 12 and abs(sum(f['size'] for f in p['files']) / 1e9 - 16.4) < 0.1
          and all(len(f['sha256']) == 64 for f in p['files']), (len(p['files']), sum(f['size'] for f in p['files'])))

    # ---- PC, processor only
    as_('windows', 'cpu')
    bq, vq = models.qualities('brain'), models.qualities('voice')
    check('PC brain: 8, 6 and 4-bit at 16 GB', bits(bq) == ['8', '6', '4'], bits(bq))
    check('PC brain: Q4_K_M is the default', load_config().get('gguf_file') == 'Qwen3-8B-Q4_K_M.gguf', load_config().get('gguf_file'))
    models.next_quality('brain')
    check('PC brain: after 4-bit comes Q8_0', load_config().get('gguf_file') == 'Qwen3-8B-Q8_0.gguf', load_config().get('gguf_file'))
    models.set_quality('brain-pc', '')
    check('PC processor voice: Full, 8, 6 and 4-bit', bits(vq) == ['Full', '8', '6', '4'], bits(vq))
    check('PC processor voice: Full (FP32) default, int8 is its 8-bit', vq[0]['picked'] and vq[0]['default'] and vq[1]['runtime'] == 'int8', vq)
    check('PC voice: Full runs on PyTorch, nothing of speech.cpp downloaded', models.voice_engine() == 'torch'
          and not any(p['id'] == 'voice-speech-win' for p in models.packs()))
    models.next_quality('voice')
    check('PC voice: int8 picked -> runtime int8, same model file', models.runtime('voice') == 'int8'
          and models.voice_model_file().endswith(os.path.join('Irodori-TTS-v4.1-Small-MF', 'model.safetensors')))
    models.next_quality('voice')
    ps = models.packs()
    check('PC voice: 6-bit runs on speech.cpp', models.voice_engine() == 'speechcpp', models.voice_engine())
    check('PC voice: 6-bit downloads the Q6_K GGUF and speech.cpp for Windows, not PyTorch parts',
          models.voice_files()[0].endswith('Irodori-TTS-866M-MF-v4.1-Q6_K.gguf') and any(p['id'] == 'voice-speech-win' for p in ps)
          and not any(p['id'] in ('voice-codec', 'voice-speech', 'gpu-voice', 'gpu-voice-cu126') for p in ps), [p['id'] for p in ps])
    models.next_quality('voice'); models.next_quality('voice')
    check('PC voice: after 4-bit, back to Full on PyTorch', models.voice_engine() == 'torch' and not models.quality('voice'), models.quality('voice'))

    # ---- PC with an NVIDIA card: 8-bit comes from speech.cpp (PyTorch's int8 runs on a processor only)
    as_('windows', 'cuda')
    vq = models.qualities('voice')
    check('PC NVIDIA voice: Full, 8, 6 and 4-bit, no int8', bits(vq) == ['Full', '8', '6', '4'] and not any(q['runtime'] for q in vq), vq)
    check('PC NVIDIA voice: 8-bit is speech.cpp Q8_0', vq[1]['engine'] == 'speechcpp' and vq[1]['label'] == '8-bit (Q8_0)', vq[1])
    check('PC NVIDIA brain: 8, 6 and 4-bit at 16 GB', bits(models.qualities('brain')) == ['8', '6', '4'])
    as_('windows', 'cuda', 32.0)
    models.set_quality('brain-pc', 'Qwen3-8B-BF16.gguf')
    check('PC 32 GB brain: Full loads the BF16 GGUF', load_config().get('gguf_file') == 'Qwen3-8B-BF16.gguf'
          and load_config().get('repo_id') == 'ggml-org/Qwen3-8B-GGUF', (load_config().get('repo_id'), load_config().get('gguf_file')))

    # ---- the GPU version on an NVIDIA card downloads llama.cpp's CUDA build with her brain (not in the installer any more)
    real_build, real_driver = models.BUILD, hw.nvidia_driver
    try:
        hw.nvidia_driver = lambda: ('NVIDIA test', 580.0)
        models.BUILD = 'gpu'
        as_('windows', 'cuda')
        ids = [p['id'] for p in models.packs() if p['part'] == 'brain']
        check('GPU version, NVIDIA: her brain, then llama.cpp CUDA (784 MB)', ids == ['brain-pc', 'gpu-brain'], ids)
        check('GPU version, NVIDIA: the brain model is still the GGUF', models.default_brain().get('gguf_file') == 'Qwen3-8B-Q4_K_M.gguf', models.default_brain())
        row = next(st for part, _l, st in models.needs(everything=True) if part == 'brain')
        check('GPU version, NVIDIA: one brain row, model and CUDA together', abs(row['bytes'] - (5027783488 + 784519904)) < 1e6, row['bytes'])
        app_cuda = os.path.join(models.paths.GAME, 'runtime', 'llama.cpp-cuda')
        made = not os.path.isdir(app_cuda)
        os.makedirs(app_cuda, exist_ok=True); open(os.path.join(app_cuda, 'llama-server.exe'), 'w').close()
        try:
            check('an install that carries CUDA llama.cpp (1.0 GPU) does not download it', 'gpu-brain' not in [p['id'] for p in models.packs()])
        finally:
            if made:
                import shutil; shutil.rmtree(app_cuda)
        as_('windows', 'gpu')
        check('GPU version, other graphics card: no CUDA download', 'gpu-brain' not in [p['id'] for p in models.packs()])
        models.BUILD = 'cpu'
        as_('windows', 'cuda')
        check('CPU version on an NVIDIA card: no CUDA download', 'gpu-brain' not in [p['id'] for p in models.packs()])
    finally:
        models.BUILD, hw.nvidia_driver = real_build, real_driver

    # ---- an old pick that no longer exists (2.1.x's Q5 choices) falls back to the default
    as_('windows', 'cpu')
    models.save_choices(quality={'brain-pc': 'Qwen3-8B-Q5_K_M.gguf'})
    check('PC brain: an old Q5_K_M pick counts as the default 4-bit',
          next(p for p in models.packs() if p['part'] == 'brain')['files'][0]['path'] == 'Qwen3-8B-Q4_K_M.gguf')
    as_('macos-arm64', 'metal')
    models.save_choices(quality={'voice-gguf': 'Irodori-TTS-866M-MF-v4.1-Q5_K.gguf'})
    check('Mac voice: an old Q5_K pick counts as the default F16', models.voice_files()[0].endswith('-F16.gguf'), models.voice_files())
finally:
    models.here, models.accel, hw.total_ram_gb = real
print('%d passed, %d failed' % (ok, bad))
sys.exit(1 if bad else 0)
