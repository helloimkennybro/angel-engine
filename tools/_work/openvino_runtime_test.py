"""OpenVINO GenAI is not in the installer any more: it downloads when the user picks an OpenVINO model for her brain. This test (the
Windows installer CI, with the installed Python) picks a stand-in OpenVINO model, fetches the brain part (only the runtime is missing),
then imports openvino_genai from where it was unpacked. python tools/_work/openvino_runtime_test.py"""
import json, os, subprocess, sys, tempfile
HOME = tempfile.mkdtemp(prefix='angel-ov-')
os.environ['ANGEL_HOME'] = HOME
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from engine import paths
from engine.pkgmgr import models

ok = bad = 0
def check(name, cond, got=''):
    global ok, bad
    ok, bad = ok + bool(cond), bad + (not cond)
    print(('PASS ' if cond else 'FAIL ') + name + ('' if cond else '   got: %r' % (got,)), flush=True)

system = models.here()
check('openvino_genai is not bundled with this Python', subprocess.run([sys.executable, '-I', '-c', 'import openvino_genai'],
      capture_output=True).returncode != 0)
check('no OpenVINO download without an OpenVINO model', not any(p['id'] == 'openvino-runtime' for p in models.packs()))
stand_in = {'id': 'custom-brain', 'part': 'brain', 'custom': True, 'backend': 'openvino', 'platforms': [system], 'root': 'llm',
            'folder': 'repos/test--ov-model', 'page': 'https://huggingface.co/test/ov-model', 'label': 'Her brain (test)',
            'license': 'test', 'files': [{'path': 'openvino_model.xml', 'url': 'https://example.invalid/x', 'size': 1, 'sha256': '0' * 64}]}
d = os.path.join(paths.LLM_MODELS, 'repos', 'test--ov-model')
os.makedirs(d, exist_ok=True)
open(os.path.join(d, 'openvino_model.xml'), 'w').write('x')
models.set_custom('brain', stand_in)
ids = [p['id'] for p in models.packs() if p['part'] == 'brain']
check('an OpenVINO model brings the OpenVINO download', ids == ['custom-brain', 'openvino-runtime'] or sorted(ids) == ['custom-brain', 'openvino-runtime'], ids)
row = next((st for part, _l, st in models.needs(everything=True) if part == 'brain'), {})
check('it is about 94 MB', 90e6 < row.get('bytes', 0) < 98e6, row.get('bytes'))
rep = models.fetch('brain')
check('downloaded and unpacked', not rep['failed'] and os.path.isfile(os.path.join(paths.MODELS, 'runtime', 'openvino', 'READY')), rep['failed'])
check('nothing left to download', not any(models.missing_files(p) for p in models.packs() if p['part'] == 'brain'))
r = subprocess.run([sys.executable, '-c', 'import sys; sys.path.insert(0, %r); from engine.llm.platform import add_runtime; add_runtime("openvino"); '
                    'import openvino_genai; print(openvino_genai.__version__)' % os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))],
                   capture_output=True, text=True, env=dict(os.environ, ANGEL_HOME=HOME))
check('openvino_genai imports from the download', r.returncode == 0 and r.stdout.strip().startswith('2026.5'), (r.stdout + r.stderr)[-400:])
print('%d passed, %d failed' % (ok, bad))
sys.exit(1 if bad else 0)
