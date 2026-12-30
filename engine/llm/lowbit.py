"""Custom low-bit runtime for verified Bonsai affine 1-bit/ternary weights."""

import copy
import json
import os
import time
import queue
import threading

from .base import Backend, BackendError
from . import LLM_DIR

PREBUILT = {}                      # repacked folder -> (model, tokenizer) built before the window exists (see prebuild)
PREFIX_KEEP = 3                    # saved prompt caches kept on disk (one per persona/model; the oldest are removed)


def prebuild(model_path):
    """Build the brain's model object (lazy: weights are only mapped, not read) and its tokenizer on the calling thread. The app calls this
    before its window exists: the tokenizer and the model's Python are the parts of loading that hold the interpreter, and done later on a
    loader thread they froze the opening cutscene for up to 0.7 s at a time. Does nothing if the model still has to be repacked."""
    try:
        from pathlib import Path
        import mlx.core as mx
        from mlx_lm import utils
        from .repack import source_fingerprint
        fingerprint = source_fingerprint(model_path)
        repo_name = os.path.basename(os.path.normpath(model_path))
        root = os.path.join(LLM_DIR, 'repacked')
        cache_dir = None
        for name in sorted(os.listdir(root)) if os.path.isdir(root) else []:   # the repacked folder this model already has (what repack_cache finds)
            marker = os.path.join(root, name, 'repack.json')
            try:
                with open(marker, encoding='utf-8') as f:
                    state = json.load(f)
            except (OSError, ValueError):
                continue
            legacy = (not state.get('source_fingerprint') and state.get('source_sha256')
                      and name == f"{repo_name}-{state['source_sha256'][:12]}-v2")
            if state.get('source_fingerprint') == fingerprint or legacy:
                cache_dir = os.path.normpath(os.path.join(root, name))
                break
        if cache_dir is None or not (os.path.isfile(os.path.join(cache_dir, 'config.json'))
                                     and os.path.isfile(os.path.join(cache_dir, 'tokenizer.json'))):
            return False
        if not any(f.endswith('.safetensors') for f in os.listdir(cache_dir)):
            return False
        model, config = utils.load_model(Path(cache_dir), lazy=True)
        tokenizer = utils.load_tokenizer(Path(cache_dir), eos_token_ids=config.get('eos_token_id'))
        mx.eval(model.parameters(), _loose_arrays(model))   # (MLX streams belong to a thread: anything still lazy here could not be evaluated on the loader's:
                                                            # the weights AND the arrays a layer builds for itself, such as the rotary frequencies)
        PREBUILT[cache_dir] = (model, tokenizer)
        return True
    except Exception:
        return False



# The reply shares the GPU with the window (the character's frames): a short pause per token and small prefill chunks keep the frames even.
# (character.json / data/llm.json 'yield_ms' and 'prefill_step' override these per run.)
YIELD_MS = float(os.environ.get('ANGEL_LLM_YIELD_MS', '4'))
PREFILL_STEP = int(os.environ.get('ANGEL_LLM_PREFILL_STEP', '256'))


def _loose_arrays(model):
    """Every mx.array a module holds outside parameters() (the private rotary frequencies and the like): they stay lazy, tied to the thread that built
    the model, until something evaluates them, and evaluating one on another thread fails with "There is no Stream(gpu, N) in current thread"."""
    import mlx.core as mx
    found = []
    for module in model.modules():
        for value in list(vars(module).values()) + list(dict.values(module)):     # (an mlx Module keeps its arrays as dict items; the private ones, _freqs ..., are not parameters())
            if isinstance(value, mx.array):
                found.append(value)
            elif isinstance(value, (list, tuple)):
                found += [v for v in value if isinstance(v, mx.array)]
    return found

def _prefix_cache_file(cache_dir, prefix_ids):
    """Where the read-in persona prompt is kept: its name is a hash of the model's folder and the exact token ids, so any change to the persona,
    the examples, the tokenizer or the model makes a new file and the old one is simply never matched."""
    import hashlib
    h = hashlib.sha256()
    h.update(os.path.basename(os.path.normpath(cache_dir)).encode())
    h.update(json.dumps(list(map(int, prefix_ids))).encode())
    return os.path.join(LLM_DIR, 'prefix_cache', h.hexdigest()[:24] + '.safetensors')


def _load_prefix_cache(cache_dir, prefix_ids):
    path = _prefix_cache_file(cache_dir, prefix_ids)
    if not os.path.isfile(path):
        return None
    try:
        from mlx_lm.models.cache import load_prompt_cache
        cache, meta = load_prompt_cache(path, return_metadata=True)
        if meta.get('tokens') != str(len(prefix_ids)):
            return None
        os.utime(path, None)
        return cache
    except Exception:
        return None


def _save_prefix_cache(cache_dir, prefix_ids, cache):
    try:
        from mlx_lm.models.cache import save_prompt_cache
        path = _prefix_cache_file(cache_dir, prefix_ids)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + '.part'
        save_prompt_cache(tmp, cache, {'tokens': str(len(prefix_ids))})
        os.replace(tmp if os.path.exists(tmp) else tmp + '.safetensors', path)
        files = sorted((os.path.join(os.path.dirname(path), f) for f in os.listdir(os.path.dirname(path)) if f.endswith('.safetensors')),
                       key=os.path.getmtime, reverse=True)
        for old in files[PREFIX_KEEP:]:
            os.remove(old)
    except Exception:
        pass


PREFILL_STEP = 96                  # tokens per GPU step when the persona prompt is read in at start (was 2048: one step held the GPU ~0.5 s)


def _few_shot_examples():
    try:
        from engine import pack
        from .service import few_shot
        return few_shot(pack.current().cfg)
    except Exception:
        return []


def _prefix_messages_for(messages):
    """Leading system message + character few-shot pairs, the part shared by every turn."""
    if not messages or messages[0].get('role') != 'system':
        return []
    prefix = [messages[0]]
    for index, example in enumerate(_few_shot_examples(), 1):
        if index >= len(messages):
            break
        message = messages[index]
        if (message.get('role') != example.get('role')
                or message.get('content') != example.get('content')):
            break
        prefix.append(message)
    return prefix


def _render_chat_prompt(tokenizer, messages, add_generation_prompt=True):
    try:
        return tokenizer.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=add_generation_prompt,
            enable_thinking=False)
    except TypeError:
        return tokenizer.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=add_generation_prompt)


def _tokenize_prompt(tokenizer, text):
    add_special_tokens = tokenizer.bos_token is None or not text.startswith(tokenizer.bos_token)
    return list(tokenizer.encode(text, add_special_tokens=add_special_tokens))


def _prefix_prompt_text(tokenizer, prefix_messages):
    # Render prefix + dummy user so the template's last-message/thinking rules match the full render.
    sentinel = '\x00ANGEL_PREFIX_BOUNDARY\x00'
    rendered = _render_chat_prompt(
        tokenizer,
        list(prefix_messages) + [{'role': 'user', 'content': sentinel}],
        add_generation_prompt=False,
    )
    marker = f'<|im_start|>user\n{sentinel}'
    index = rendered.find(marker)
    if index < 0:
        return None
    return rendered[:index]


class LowBitBackend(Backend):
    def __init__(self, model_path):
        super().__init__()
        self.model_path = os.path.abspath(model_path)
        self.model = self.tokenizer = None
        self.repack_state = None
        self.load_seconds = None
        self.repack_progress = {'done': 0, 'total': 0, 'message': ''}
        self.jobs = None
        self.ready = threading.Event()
        self.worker = None

    def load(self, prefix_messages=None):
        started = time.monotonic()
        self._wait_for_memory()
        self.jobs = queue.Queue()

        def worker():
            try:
                import mlx_lm
                import mlx.core as mx
                from .repack import repack_cache, source_fingerprint
                fingerprint = source_fingerprint(self.model_path)
                repo_name = os.path.basename(os.path.normpath(self.model_path))
                cache_dir = os.path.normpath(os.path.join(
                    LLM_DIR, 'repacked', f'{repo_name}-{fingerprint[:12]}-v2'))
                config_path = os.path.join(self.model_path, 'config.json')
                with open(config_path, encoding='utf-8') as f:
                    config = json.load(f)
                quant = config.get('quantization', {})
                bits = int(quant.get('bits', 0))
                group_size = int(quant.get('group_size', 128))
                if bits not in (1, 2) or group_size != 128:
                    raise BackendError(
                        f'Unsupported Bonsai quantization: bits={bits}, group_size={group_size}.')

                def progress(done, total):
                    self.repack_progress.update(done=done, total=total,
                                                message=f'Preparing the brain — {done}/{total} tensors')

                marker, _ = repack_cache(self.model_path, cache_dir, group_size,
                                         progress=progress, fingerprint=fingerprint)
                cache_dir = os.path.dirname(marker)
                repacked_config = dict(config)
                repacked_config['quantization'] = {'bits': 2, 'group_size': group_size}
                os.makedirs(cache_dir, exist_ok=True)
                with open(os.path.join(cache_dir, 'config.json'), 'w', encoding='utf-8') as f:
                    json.dump(repacked_config, f, ensure_ascii=False, indent=2)
                for name in ('tokenizer.json', 'tokenizer_config.json', 'special_tokens_map.json',
                             'added_tokens.json', 'merges.txt', 'vocab.json', 'chat_template.jinja',
                             'generation_config.json'):
                    source = os.path.join(self.model_path, name)
                    if os.path.isfile(source) and not os.path.exists(os.path.join(cache_dir, name)):
                        import shutil
                        shutil.copy2(source, os.path.join(cache_dir, name))
                try:
                    mx.set_cache_limit(256 * 1024 ** 2)        # keep freed GPU buffers from piling up as RAM
                except Exception:
                    pass
                pre = PREBUILT.pop(os.path.normpath(cache_dir), None)
                self.model, self.tokenizer = pre if pre else mlx_lm.load(cache_dir)
                with mx.stream(mx.gpu):
                    # (the weights are made real a few arrays at a time with a breath between: one big eval held the GPU for ~0.3 s and
                    # the window, which shares it, dropped frames while the opening played)
                    from mlx.utils import tree_flatten
                    flat = [v for _k, v in tree_flatten(self.model.parameters())]
                    for i in range(0, len(flat), 6):
                        mx.eval(flat[i:i + 6])
                        time.sleep(0.003)
                    try:
                        # Warm Metal kernels once so the first chat reply is not slow.
                        from mlx_lm import stream_generate
                        from mlx_lm.sample_utils import make_sampler
                        for _ in stream_generate(self.model, self.tokenizer, 'Hello',
                                                 max_tokens=1,
                                                 sampler=make_sampler(temp=0.0)):
                            break
                    except Exception:
                        pass

                prompt_cache = None
                cached_prefix_ids = None

                def build_prefix_cache(prefix_ids):
                    nonlocal prompt_cache, cached_prefix_ids
                    from mlx_lm.models.cache import make_prompt_cache
                    cached = _load_prefix_cache(cache_dir, prefix_ids)       # the persona prompt read in once, kept on disk
                    if cached is not None:
                        prompt_cache, cached_prefix_ids = cached, list(prefix_ids)
                        return
                    cache = make_prompt_cache(self.model)
                    with mx.stream(mx.gpu):
                        tokens = mx.array(prefix_ids)
                        for start in range(0, len(prefix_ids), PREFILL_STEP):
                            self.model(tokens[start:start + PREFILL_STEP][None], cache=cache)
                            mx.eval([c.state for c in cache])
                            time.sleep(0.004)            # the window shares this GPU: let it draw between the steps
                    prompt_cache = cache
                    cached_prefix_ids = list(prefix_ids)
                    _save_prefix_cache(cache_dir, prefix_ids, cache)

                def prime_messages(messages):
                    prefix_messages = _prefix_messages_for(messages)
                    if not prefix_messages:
                        return False
                    prefix_text = _prefix_prompt_text(self.tokenizer, prefix_messages)
                    if prefix_text is None:
                        return False
                    prefix_ids = _tokenize_prompt(self.tokenizer, prefix_text)
                    if not prefix_ids:
                        return False
                    build_prefix_cache(prefix_ids)
                    return True

                try:
                    init_messages = prefix_messages
                    if init_messages is None:
                        try:
                            from engine import pack
                            from .service import few_shot, persona_prompt
                            cfg = pack.current().cfg
                            init_messages = [
                                {'role': 'system', 'content': persona_prompt(cfg)}
                            ] + few_shot(cfg)
                        except Exception:
                            init_messages = None
                    if init_messages:
                        prime_messages(init_messages)
                except Exception:
                    pass

                self.loaded = True
                self.load_seconds = round(time.monotonic() - started, 3)
                self.ready.set()
                while True:
                    job = self.jobs.get()
                    if job is None:
                        break
                    kind, payload = job
                    if kind == 'chat':
                        messages, params, output = payload
                        try:
                            from mlx_lm import stream_generate
                            from mlx_lm.sample_utils import make_logits_processors, make_sampler
                            prompt = _render_chat_prompt(self.tokenizer, messages)
                            prompt_ids = _tokenize_prompt(self.tokenizer, prompt)
                            prompt_input = prompt
                            cache = None
                            turn_prefix_messages = (
                                [] if params.get('_disable_prompt_cache')
                                else _prefix_messages_for(messages))
                            if turn_prefix_messages:
                                prefix_text = _prefix_prompt_text(self.tokenizer, turn_prefix_messages)
                                if prefix_text is not None:
                                    prefix_ids = _tokenize_prompt(self.tokenizer, prefix_text)
                                    if prefix_ids and prompt_ids[:len(prefix_ids)] == prefix_ids:
                                        try:
                                            if prompt_cache is None or cached_prefix_ids != prefix_ids:
                                                build_prefix_cache(prefix_ids)
                                            # stream_generate mutates the cache in place; keep the stored prefix pristine.
                                            cache = copy.deepcopy(prompt_cache)
                                            prompt_input = mx.array(prompt_ids[len(prefix_ids):])
                                        except Exception:
                                            cache = None
                                            prompt_input = prompt
                            processors = make_logits_processors(
                                repetition_penalty=float(params.get('repetition_penalty', 1.08)),
                                repetition_context_size=int(params.get('repetition_context_size', 64)))
                            gen_kwargs = dict(
                                max_tokens=int(params.get('max_tokens', 120)),
                                sampler=make_sampler(
                                    temp=float(params.get('temperature', 0.7)),
                                    top_p=float(params.get('top_p', 0.9))),
                                logits_processors=processors)
                            if cache is not None:
                                gen_kwargs['prompt_cache'] = cache
                            gen_kwargs['prefill_step_size'] = int(params.get('prefill_step', PREFILL_STEP))   # small chunks: the window draws between them
                            pause = float(params.get('yield_ms', YIELD_MS)) / 1000.0
                            with mx.stream(mx.gpu):
                                mx.eval(self.model.parameters())
                                for response in stream_generate(
                                        self.model, self.tokenizer, prompt_input,
                                        **gen_kwargs):
                                    piece = getattr(response, 'text', None)
                                    if piece:
                                        output.put(('token', piece))
                                    if pause:
                                        time.sleep(pause)      # the window shares this GPU: a breath per token lets its frames through
                            output.put(('done', None))
                        except Exception as exc:
                            import traceback
                            traceback.print_exc()                          # (the reply fails with only the message otherwise)
                            output.put(('error', str(exc)))
            except Exception as exc:
                self.error = str(exc)
                self.ready.set()

        self.worker = threading.Thread(target=worker, name='llm-lowbit-worker', daemon=True)
        self.worker.start()
        if not self.ready.wait(timeout=600):
            raise BackendError('Bonsai model preparation timed out.')
        if self.error:
            raise BackendError(self.error)
        if not self.loaded:
            raise BackendError('Custom Bonsai runtime could not start.')
        return self.status

    def stream_chat(self, messages, params):
        if not self.loaded:
            raise BackendError('Load the Bonsai model before chatting.')
        output = queue.Queue()
        self.jobs.put(('chat', (messages, params, output)))
        while True:
            kind, value = output.get()
            if kind == 'token':
                yield value
            elif kind == 'error':
                raise BackendError(value)
            else:
                break

    def _wait_for_memory(self):
        """Memory check before the load. The brain needs its repacked weights (about 2.2 GB) plus working room; the
        voice model may still be loading beside it, so give that a moment to settle, and refuse only when the
        system itself is out of room (see llm/memory.py)."""
        from . import memory
        need = self._need_gb()

        def waiting(free):
            self.repack_progress['message'] = f'Waiting for memory ({free:.1f} of {need:.1f} GB free)...'
        if memory.wait_for(need, timeout=30.0, on_wait=waiting):
            return
        free = memory.reclaimable_gb()
        if memory.roomy_enough(need, free):
            return                                   # a little short, but the system is not under pressure: go on
        raise BackendError(f'Not enough memory for the brain: {free:.1f} GB can be freed, about {need:.1f} GB needed. '
                           'Close a heavy app, or use an API model.')

    def _need_gb(self):
        """GB the loaded brain takes: the repacked cache once it exists, else twice the 1-bit source; + working room."""
        size = 0
        try:
            from .repack import source_fingerprint
            repo = os.path.basename(os.path.normpath(self.model_path))
            cache = os.path.join(LLM_DIR, 'repacked', f'{repo}-{source_fingerprint(self.model_path)[:12]}-v2')
            for root in ((cache,) if os.path.isdir(cache) else (self.model_path,)):
                size = sum(os.path.getsize(os.path.join(d, f)) for d, _s, fs in os.walk(root) for f in fs)
                if root == self.model_path:
                    size *= 2
        except Exception:
            size = 2.5 * 1024 ** 3
        return size / 1024 ** 3 + 0.6

    def unload(self):
        if self.jobs:
            self.jobs.put(None)
        self.model = self.tokenizer = None
        self.loaded = False
        try:
            import mlx.core as mx
            mx.clear_cache()
        except ImportError:
            pass

    @property
    def status(self):
        return {'loaded': self.loaded, 'error': self.error,
                'runtime': 'custom lowbit/ternary 2-bit affine',
                'repack': self.repack_state}
