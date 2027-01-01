"""OpenVINO GenAI backend: her brain on a PC without a graphics card (the Windows CPU version).

OpenVINO runs int4 models with its own CPU kernels (oneDNN: AVX2 / AVX-512 / AMX), much faster than llama.cpp on the same processor for
reading in her long persona prompt. The model is an OpenVINO IR folder (openvino_model.xml/.bin + its tokenizer as openvino_tokenizer.xml),
e.g. OpenVINO/Qwen3-8B-int4-ov from engine/model_packs.json.

  * The prompt is built with the model's own chat template by `tokenizers`/`transformers` (exactly as on the Mac, thinking off), and sent
    with apply_chat_template=False, so nothing is templated twice.
  * Prefix caching (the continuous-batching scheduler): her persona prompt and the earlier turns are read in once; a new message only
    reads what is new, like the Mac's KV-cache reuse.
  * Generation pauses inside OpenVINO while the app does not take the next word (a queue of one): lecture mode's gate really frees the
    processor for her voice, instead of the brain running on and fighting it.
"""
import os
import queue
import threading

from .base import Backend, BackendError

CACHE_GB = 1                                 # the KV cache for prefix caching: her prompt + a long chat fit in far less


class OpenVINOBackend(Backend):
    def __init__(self, model_path, device='CPU', context=4096):
        super().__init__()
        self.model_path, self.device, self.context = model_path, device, int(context)
        self.pipe = self.template = None
        self._lock = threading.Lock()

    def load(self):
        if not os.path.isfile(os.path.join(self.model_path, 'openvino_model.xml')):
            raise BackendError(f'OpenVINO model is missing: {self.model_path}')
        try:
            from .platform import add_runtime
            add_runtime('openvino')     # (downloaded with an OpenVINO model: engine/model_packs.json "openvino-runtime")
            import openvino_genai as ov_genai
        except ImportError as exc:
            raise BackendError('OpenVINO GenAI is not installed in this build.') from exc
        props = {'PERFORMANCE_HINT': 'LATENCY'}
        try:
            from engine.paths import LLM_MODELS
            cache = os.path.join(LLM_MODELS, 'openvino_cache')         # compiled model blobs: the second start skips compiling
            os.makedirs(cache, exist_ok=True)
            props['CACHE_DIR'] = cache
        except OSError:
            pass
        try:
            sched = ov_genai.SchedulerConfig()
            sched.enable_prefix_caching = True
            sched.cache_size = CACHE_GB
            sched.max_num_seqs = 1
            self.pipe = ov_genai.LLMPipeline(self.model_path, self.device, scheduler_config=sched, **props)
        except Exception:
            try:                                             # (an older OpenVINO: the stateful pipeline, no prefix cache)
                self.pipe = ov_genai.LLMPipeline(self.model_path, self.device, **props)
            except Exception as exc:
                raise BackendError(f'OpenVINO could not load this model: {exc}') from exc
        self.template = self._make_template()
        self.loaded = True
        return self.status

    def _make_template(self):
        """messages -> prompt text, with the model's chat template (thinking off). transformers first (what the Mac uses); OpenVINO's own
        tokenizer when it is not there."""
        try:
            from transformers import AutoTokenizer
            tok = AutoTokenizer.from_pretrained(self.model_path, local_files_only=True)

            def apply(messages):
                try:
                    return tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=True, enable_thinking=False)
                except TypeError:
                    return tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
            return apply
        except Exception:
            tok = self.pipe.get_tokenizer()

            def apply(messages):
                try:
                    return tok.apply_chat_template(messages, add_generation_prompt=True, extra_context={'enable_thinking': False})
                except TypeError:
                    return tok.apply_chat_template(messages, add_generation_prompt=True)
            return apply

    def stream_chat(self, messages, params):
        if self.pipe is None:
            raise BackendError('OpenVINO is not loaded.')
        from .platform import add_runtime
        add_runtime('openvino')
        import openvino_genai as ov_genai
        prompt = self.template(messages)
        cfg = ov_genai.GenerationConfig()
        cfg.max_new_tokens = int(params.get('max_tokens', 120))
        temp = float(params.get('temperature', 0.7))
        cfg.do_sample = temp > 0
        if temp > 0:
            cfg.temperature, cfg.top_p = temp, float(params.get('top_p', 0.9))
        cfg.repetition_penalty = float(params.get('repetition_penalty', 1.08))
        stops = [s for s in params.get('stop') or () if s]
        if stops:
            cfg.stop_strings = set(stops)
        try:
            cfg.apply_chat_template = False                  # (the prompt above already is the template's output)
        except AttributeError:
            pass
        out, stop = queue.Queue(maxsize=1), threading.Event()
        done = object()

        def streamer(piece):
            while not stop.is_set():                         # blocks while the app is not taking words: generation pauses here
                try:
                    out.put(piece, timeout=0.2)
                    break
                except queue.Full:
                    continue
            return stop.is_set()                             # True = stop generating

        def run():
            try:
                with self._lock:
                    self.pipe.generate(prompt, cfg, streamer)
            except Exception as exc:                         # the consumer sees it
                self._put(out, stop, exc)
            finally:
                self._put(out, stop, done)

        worker = threading.Thread(target=run, name='openvino-generate', daemon=True)
        worker.start()
        try:
            while True:
                item = out.get()
                if item is done:
                    return
                if isinstance(item, Exception):
                    raise BackendError(f'OpenVINO generation failed: {item}') from item
                if item:
                    yield item
        finally:
            stop.set()                                       # the reader left (stopped, or the reply is complete): end generation
            worker.join(timeout=30)

    @staticmethod
    def _put(out, stop, item):
        while True:
            try:
                out.put(item, timeout=0.2)
                return
            except queue.Full:
                if stop.is_set():
                    return

    def prime(self, messages):
        """Read her fixed prompt in at load: with prefix caching its KV blocks stay, so the first reply only reads what is new."""
        if self.pipe is None:
            return False
        for _piece in self.stream_chat(messages, {'max_tokens': 1, 'temperature': 0.0}):
            pass
        return True

    def unload(self):
        self.pipe = self.template = None
        self.loaded = False

    @property
    def status(self):
        return {'loaded': self.loaded, 'error': self.error, 'runtime': 'OpenVINO GenAI (%s)' % self.device}
