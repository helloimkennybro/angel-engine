"""MLX stream-per-thread repro: mlx_lm imported + model built on the MAIN thread, then a worker thread builds a prompt cache and generates from a copy of it.
python3 -I tools/_work/mlx_thread_repro.py [copy] [loadw] [noeval]"""
import copy, os, sys, threading, traceback
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')); sys.path.insert(0, GAME)
import mlx.core as mx
from mlx_lm import load, stream_generate
from mlx_lm.models.cache import make_prompt_cache
from mlx_lm.sample_utils import make_sampler
folder = os.path.join(GAME, 'models', 'llm', 'repacked', 'prism-ml--Bonsai-8B-mlx-1bit-9a7ad8f614ec-v2')
LOADW = 'loadw' in sys.argv
NOEVAL = 'noeval' in sys.argv
if not LOADW:
    model, tok = load(folder)
    if not NOEVAL:
        from engine.llm.lowbit import _loose_arrays
        mx.eval(model.parameters(), _loose_arrays(model))
COPY = 'copy' in sys.argv
def work():
    global model, tok
    try:
        if LOADW:
            model, tok = load(folder); mx.eval(model.parameters())
        ids = tok.encode('あなたは優しい先輩です。' * 30)[:200]
        cache = make_prompt_cache(model)
        with mx.stream(mx.gpu):
            model(mx.array(ids)[None], cache=cache); mx.eval([c.state for c in cache])
        use = copy.deepcopy(cache) if COPY else cache
        with mx.stream(mx.gpu):
            out = ''.join(r.text for r in stream_generate(model, tok, mx.array(tok.encode('一言。')), prompt_cache=use, max_tokens=12, sampler=make_sampler(temp=0.0)))
        print('OK', repr(out))
    except Exception:
        traceback.print_exc()
t = threading.Thread(target=work); t.start(); t.join()
