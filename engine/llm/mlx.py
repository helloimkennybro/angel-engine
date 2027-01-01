"""MLX-LM backend for Apple Silicon."""

import os
import time

from .base import Backend, BackendError

# What a reply may contain: Japanese (kana, kanji, their punctuation, full-width forms), English, general punctuation, emoji.
# Anything else (a Korean syllable, Cyrillic, Arabic, Thai ...) is a slip of the model, never what she meant: those tokens are
# taken out of the running before each word is chosen.
ALLOWED_RANGES = ((0x0000, 0x00FF), (0x2000, 0x206F), (0x2100, 0x214F), (0x2190, 0x21FF), (0x2200, 0x22FF), (0x2460, 0x24FF),
                  (0x2500, 0x27BF), (0x2900, 0x297F), (0x3000, 0x30FF), (0x31F0, 0x31FF), (0x3200, 0x33FF), (0x3400, 0x4DBF),
                  (0x4E00, 0x9FFF), (0xF900, 0xFAFF), (0xFE00, 0xFE0F), (0xFF00, 0xFFEF), (0x1F000, 0x1FAFF), (0xFFFD, 0xFFFD))


def _allowed_char(ch):
    o = ord(ch)
    return any(lo <= o <= hi for lo, hi in ALLOWED_RANGES)


YIELD_MS = float(os.environ.get('ANGEL_LLM_YIELD_MS', '0'))        # a breath after every token: the window shares this GPU and draws its frame in it
PREFILL_STEP = int(os.environ.get('ANGEL_LLM_PREFILL', '256'))       # (data/llm.json 'yield_ms' / 'prefill_step' override both)


class MLXBackend(Backend):
    def __init__(self, model_path):
        super().__init__()
        self.model_path = model_path
        self.model = self.tokenizer = None
        self._cache, self._cached_ids = None, []

    def load(self):
        try:
            from mlx_lm import load
        except ImportError as exc:
            raise BackendError('MLX is unavailable; install mlx and mlx-lm in this environment.') from exc
        try:
            from engine.app import timeline
            timeline.mark('brain: reading the weights')
            self.model, self.tokenizer = load(self.model_path)
            timeline.mark('brain: weights read')
            import mlx.core as mx
            from .lowbit import _loose_arrays
            mx.eval(self.model.parameters(), _loose_arrays(self.model))     # nothing may stay lazy: MLX arrays belong to the thread that made them
            timeline.mark('brain: weights evaluated')
            try:
                self._script_mask(int(self.model.args.vocab_size))          # (the allowed-characters mask, built now: not on the first reply)
            except Exception:
                pass
            timeline.mark('brain: character mask ready')
        except Exception as exc:
            raise BackendError(f'MLX could not load this model: {exc}') from exc
        self.loaded = True
        self._pin()
        timeline.mark('brain: loaded (before priming)')
        return self.status

    def _pin(self):
        """Keep the brain's memory wired for as long as it is loaded. mlx-lm wires it only while a reply is written
        (generate.wired_limit) and lets go after, so between two messages macOS could compress the 4.5 GB and the next
        reply paid to bring it back: her first word came 2.7 s after a message sent 13 s after loading, 1.0 s after one
        sent 4 s after a reply, 0.6 s with no wait (2027-01-01). Wired once here, and mlx-lm's per-reply switch is made a
        no-op. ANGEL_LLM_PIN=0: the old way."""
        if os.environ.get('ANGEL_LLM_PIN', '1') == '0':
            return
        try:
            import contextlib
            import mlx.core as mx
            import mlx_lm.generate as generate
            if not mx.metal.is_available():
                return
            mx.set_wired_limit(int(mx.device_info()['max_recommended_working_set_size']))
            generate.wired_limit = lambda *_a, **_k: contextlib.nullcontext()
            self._pinned = True
        except Exception:
            pass

    def _script_mask(self, size):
        """An additive mask over the vocabulary: 0 for tokens made of allowed characters, -inf for the others. Built once per model
        (one pass over the vocabulary) and kept. A token that is only part of a character (raw bytes) decodes to U+FFFD and stays allowed."""
        import mlx.core as mx
        cached = getattr(self, '_mask', None)
        if cached is not None and cached.shape[-1] == size:
            return cached
        import numpy as np
        tok = self.tokenizer
        key = None
        try:                                                  # kept on disk, per tokenizer: the pass over 150k tokens is Python work on the load thread
            from engine.paths import LLM_MODELS
            tfile = os.path.join(self.model_path, 'tokenizer.json')
            st = os.stat(tfile)
            key = os.path.join(LLM_MODELS, 'prefix_cache', 'script-mask-%d-%d-%d.npy' % (size, st.st_size, st.st_mtime_ns // 1000))
            if os.path.isfile(key):
                bad = np.load(key)
                if bad.shape == (size,):
                    self._mask = mx.array(bad)
                    mx.eval(self._mask)
                    return self._mask
        except Exception:
            pass
        special = set(getattr(tok, 'all_special_ids', []) or [])
        eos = set(getattr(tok, 'eos_token_ids', []) or [])
        bad = np.zeros(size, dtype=np.float32)
        try:
            n = min(size, len(getattr(tok, '_tokenizer', tok)))
        except TypeError:
            n = size
        for i in range(n):
            if i in special or i in eos:
                continue
            try:
                text = tok.decode([i])
            except Exception:
                continue
            if any(not _allowed_char(c) for c in text):
                bad[i] = -1e9
        if key:
            try:
                os.makedirs(os.path.dirname(key), exist_ok=True)
                np.save(key + '.tmp.npy', bad)
                os.replace(key + '.tmp.npy', key)
            except Exception:
                pass
        self._mask = mx.array(bad)
        mx.eval(self._mask)
        return self._mask

    def _mask_processor(self):
        def proc(tokens, logits):
            return logits + self._script_mask(logits.shape[-1])
        return proc

    def _template(self, messages):
        try:
            return self.tokenizer.apply_chat_template(
                messages, tokenize=False, add_generation_prompt=True, enable_thinking=False)
        except TypeError:
            return self.tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)

    def _ids(self, text):
        return list(self.tokenizer.encode(text, add_special_tokens=False))

    def _reuse(self, ids):
        """The KV cache that already holds the longest shared start of `ids` (her persona prompt and few-shot never change,
        and neither do the earlier turns of a chat), trimmed to exactly that shared start; returns (cache, tokens still to feed)."""
        from mlx_lm.models.cache import can_trim_prompt_cache, make_prompt_cache, trim_prompt_cache
        old = self._cached_ids
        n = min(len(old), len(ids) - 1)                       # at least one token is always fed, so the model has something to read
        common = 0
        while common < n and old[common] == ids[common]:
            common += 1
        if self._cache is not None and can_trim_prompt_cache(self._cache) and common > 0:
            held = self._cache[0].offset
            if held > common:
                trim_prompt_cache(self._cache, held - common)
        else:
            self._cache, common = make_prompt_cache(self.model), 0
        return self._cache, ids[common:], common

    def _prefix_file(self, ids):
        """Where the read-in state of this exact start of the prompt is kept on disk (per model and per prompt): reading 150 MB
        takes a fraction of a second, reading the prompt in again takes seconds, and slows the voice and the window while it runs."""
        import hashlib
        import os
        from engine.paths import LLM_MODELS
        h = hashlib.sha1()
        weights = os.path.join(self.model_path, 'model.safetensors')
        try:
            st = os.stat(weights)
            h.update(('%s|%d|%d' % (os.path.basename(os.path.normpath(self.model_path)), st.st_size, st.st_mtime_ns)).encode())
        except OSError:
            h.update(self.model_path.encode())
        h.update(repr(ids).encode())
        folder = os.path.join(LLM_MODELS, 'prefix_cache')
        os.makedirs(folder, exist_ok=True)
        return os.path.join(folder, h.hexdigest()[:24] + '.safetensors'), folder

    def prime(self, messages):
        """Read her fixed prompt into the cache now (at load), so the first reply does not pay for it. Kept on disk after the first time."""
        if not self.loaded or not messages:
            return False
        import mlx.core as mx
        from mlx_lm.generate import generate_step
        from mlx_lm.models.cache import load_prompt_cache, save_prompt_cache, trim_prompt_cache
        ids = self._ids(self._template(messages))
        keep = len(ids) - 1
        path, folder = self._prefix_file(ids[:keep])
        with mx.stream(mx.gpu):
            mx.eval(self.model.parameters())
            if os.path.isfile(path):
                try:
                    cache = load_prompt_cache(path)
                    mx.eval([c.state for c in cache])
                    if cache[0].offset == keep:
                        self._cache, self._cached_ids = cache, ids[:keep]
                        os.utime(path)
                        self._warm(ids, keep)
                        return True
                except Exception:
                    pass
                try:
                    os.remove(path)                              # unreadable or from another prompt: made again below
                except OSError:
                    pass
            cache, feed, common = self._reuse(ids)
            for _ in generate_step(mx.array(feed), self.model, max_tokens=1, prompt_cache=cache):
                break
            held = cache[0].offset
            if held > keep:
                trim_prompt_cache(cache, held - keep)
            self._cached_ids = ids[:keep]
            mx.eval([c.state for c in cache])
            try:                                                 # kept for the next launch (a few of them: the oldest go)
                tmp = os.path.join(folder, 'partial-' + os.path.basename(path))      # (save_prompt_cache wants the .safetensors ending itself)
                save_prompt_cache(tmp, cache)
                os.replace(tmp, path)
                files = sorted((os.path.join(folder, n) for n in os.listdir(folder) if n.endswith('.safetensors')), key=os.path.getmtime)
                for old in files[:-4]:
                    os.remove(old)
            except Exception:
                pass
            self._cache = cache
            self._warm(ids, keep)
        return True

    def _warm(self, ids, keep):
        """Two throw-away tokens at load, the way a reply makes them (the sampler, the repetition penalty, the character mask), then
        the cache goes back to her prompt. With her prompt read from disk nothing had run the decode step yet, and her first reply
        paid for the GPU's one-time setup: her first word 3.0 s after a message sent 30 s after the intro, 1.0 s for the ones
        after (2027-01-01). ANGEL_LLM_WARM=0: no warm-up."""
        if os.environ.get('ANGEL_LLM_WARM', '1') == '0' or self._cache is None or len(ids) <= keep:
            return
        import mlx.core as mx
        from mlx_lm import stream_generate
        from mlx_lm.models.cache import trim_prompt_cache
        from mlx_lm.sample_utils import make_logits_processors, make_sampler
        cache = self._cache
        try:
            processors = list(make_logits_processors(repetition_penalty=1.05, repetition_context_size=64)) + [self._mask_processor()]
            for _ in stream_generate(self.model, self.tokenizer, mx.array(ids[keep:]), max_tokens=2,
                                     sampler=make_sampler(temp=0.7, top_p=0.9), logits_processors=processors, prompt_cache=cache):
                pass
            held = cache[0].offset
            if held > keep:
                trim_prompt_cache(cache, held - keep)
            if cache[0].offset != keep:
                raise ValueError('cache not back at the prompt')
            mx.eval([c.state for c in cache])
            self._cached_ids = ids[:keep]
        except Exception:
            self._cache, self._cached_ids = None, []              # (never answer from a cache in an unknown state)

    def stream_chat(self, messages, params):
        if not self.loaded:
            raise BackendError('Load a local model before chatting.')
        from mlx_lm import stream_generate
        from mlx_lm.sample_utils import make_logits_processors, make_sampler
        ids = self._ids(self._template(messages))
        processors = make_logits_processors(
            repetition_penalty=float(params.get('repetition_penalty', 1.0)),
            repetition_context_size=int(params.get('repetition_context_size', 64)))
        if params.get('script_filter', True):
            processors = list(processors) + [self._mask_processor()]
        import mlx.core as mx
        pause = float(params.get('yield_ms', YIELD_MS)) / 1000.0
        with mx.stream(mx.gpu):
            mx.eval(self.model.parameters())
            try:
                cache, feed, common = self._reuse(ids)
            except Exception:
                self._cache, self._cached_ids = None, []      # whatever went wrong with the cache: start clean, never answer from a bad one
                cache, feed, common = self._reuse(ids)
            self._cached_ids = ids[:common]                  # (while it generates the cache is not a clean prefix of anything)
            from engine.app import timeline
            timeline.mark('brain: %d tokens, %d reused, %d to read' % (len(ids), common, len(feed)))
            try:
                for response in stream_generate(
                    self.model, self.tokenizer, mx.array(feed),
                    max_tokens=int(params.get('max_tokens', 120)),
                    sampler=make_sampler(temp=float(params.get('temperature', 0.7)),
                                         top_p=float(params.get('top_p', 0.9))),
                    logits_processors=processors, prompt_cache=cache,
                    prefill_step_size=int(params.get('prefill_step', PREFILL_STEP))):
                    piece = getattr(response, 'text', None)
                    if piece:
                        yield piece
                    if pause:
                        time.sleep(pause)
            finally:
                from mlx_lm.models.cache import trim_prompt_cache
                keep = len(ids) - 1                           # keep the prompt (not her reply): the next turn starts from the same prompt
                held = cache[0].offset
                if held >= keep:
                    if held > keep:
                        trim_prompt_cache(cache, held - keep)
                    self._cached_ids = ids[:keep]
                else:
                    self._cache, self._cached_ids = None, []
                if self._cache is not None:
                    mx.eval([c.state for c in self._cache])          # (so the next reply, on another thread, finds nothing lazy)

    def unload(self):
        if getattr(self, '_pinned', False):
            try:
                import mlx.core as mx
                mx.set_wired_limit(0)
            except Exception:
                pass
            self._pinned = False
        self.model = self.tokenizer = None
        self._cache, self._cached_ids = None, []
        self.loaded = False
        try:
            import mlx.core as mx
            mx.clear_cache()
        except ImportError:
            pass

