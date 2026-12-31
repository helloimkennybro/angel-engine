"""Subtitle translator: every spoken Japanese line gets its English subtitle from a small translation model, not from the chat brain.

The brain only writes the Japanese she speaks ("[emotion level] 日本語。"); this module turns each finished line into English. Two engines, one per situation:
  - LFM2-350M-ENJP-MT (Liquid AI, LFM Open License v1.0) as the 8-bit MLX build on Apple silicon (364 MB, 0.1 s a line): used while the GPU is
    free (the brain is idle), the better translations;
  - opus-mt-ja-en (Helsinki-NLP, CC-BY-4.0, 76 M parameters) on two CPU threads (310 MB, 0.2 s a line): used whenever the brain is writing
    (it never touches the GPU, so the window does not stutter), and on every machine without MLX. It is loaded right after start, never mid-reply. One worker thread does all the model work, so a
subtitle neither waits for the brain nor competes with the voice for the GPU, and one always arrives: a bad or empty output is retried
with a stronger repetition penalty, and if the model is not installed the app falls back to the old way (the brain writes both halves).

    translator.available()                        True when the model is installed (and ANGEL_SUBTITLES is not "brain")
    translator.submit(ja, names, callback)        queue a line; callback(ja, english) runs on the worker thread
    translator.translate(ja, names)               blocking (tests, tools)
    translator.ensure(progress)                   download the model into engine/models/translate/ (needs the network)

`names` is {japanese word: the name the subtitle should print}, from the character's persona.subtitle_names (Yuuka: {"先生": "Sensei"}):
the word goes into the model as the name, and if the model still printed "teacher / doctor / professor" the name is put back.
Output is deterministic (greedy), cleaned (capitals, "I"), and cached."""
import collections
import os
import queue
import re
import sys
import threading
import time

from engine import paths

NAME = 'opus-mt-ja-en'                           # the CPU engine (any machine): Marian, PyTorch weights
REPO = 'Helsinki-NLP/opus-mt-ja-en'
WEIGHTS = 'pytorch_model.bin'
MLX_NAME = 'lfm2-350m-enjp-mt-mlx8'              # the same model, 8-bit, for Apple silicon (0.2 s a line instead of 1.7 s)
MLX_REPO = 'mlx-community/LFM2-350M-ENJP-MT-8bit'
SIZE_MB = 310
IDLE_UNLOAD_S = 900                     # the MLX weights (0.4 GB) are let go after 15 minutes without a subtitle
CJK = re.compile(r'[\u3040-\u30ff\u3400-\u9fff\uff66-\uff9f]')
TITLES = re.compile(r'\b(teacher|doctor|professor|dr\.?|instructor|master|sir|mister)\b', re.I)


def folder():
    return os.path.join(paths.MODELS, 'translate', NAME)


def mlx_folder():
    return os.path.join(paths.MODELS, 'translate', MLX_NAME)


def _have(f, weights='model.safetensors'):
    return os.path.isfile(os.path.join(f, 'config.json')) and os.path.isfile(os.path.join(f, weights))


def mlx_usable():
    """The MLX build is installed and mlx_lm is importable (Apple silicon)."""
    if not _have(mlx_folder()) or os.environ.get('ANGEL_SUBTITLES_BACKEND', '') in ('marian', 'torch'):
        return False
    try:
        import importlib.util
        return importlib.util.find_spec('mlx_lm') is not None
    except Exception:
        return False


def marian_usable():
    return _have(folder(), WEIGHTS) and os.environ.get('ANGEL_SUBTITLES_BACKEND', '') != 'mlx'


def installed():
    return mlx_usable() or marian_usable()


def available():
    return installed() and os.environ.get('ANGEL_SUBTITLES', '') != 'brain'


def ensure(progress=None):
    """Download what is missing: the Marian weights (310 MB, every machine; the CPU engine that translates while the brain writes) and, on an
    Apple-silicon Mac with mlx_lm, the 8-bit MLX build (364 MB, 0.1 s a line while the brain is idle). progress(text) gets short messages."""
    from huggingface_hub import snapshot_download
    todo = []
    if not _have(folder(), WEIGHTS):
        todo.append((REPO, folder(), SIZE_MB))
    try:
        import importlib.util
        mac = importlib.util.find_spec('mlx_lm') is not None
    except Exception:
        mac = False
    if mac and not _have(mlx_folder()):
        todo.append((MLX_REPO, mlx_folder(), 364))
    for repo, dest, mb in todo:
        if progress:
            progress('Downloading the subtitle translator (%d MB)...' % mb)
        os.makedirs(dest, exist_ok=True)
        patterns = ['*.json', '*.spm', WEIGHTS, 'LICENSE', 'README.md'] if repo == REPO else ['*.json', '*.jinja', '*.safetensors', 'LICENSE', 'README.md']
        snapshot_download(repo, local_dir=dest, allow_patterns=patterns)
    if not installed():
        raise RuntimeError('the translator download is incomplete')
    return folder()


# ---- cleaning ----------------------------------------------------------------------------------------------------------

def polish(en, ja='', names=None):
    """Capitals and "I" (the model sometimes writes lower case), the character's name for the user, one tidy line."""
    en = re.sub(r'\s+', ' ', (en or '')).strip().strip('"“”')
    for jp_word, shown in (names or {}).items():
        if jp_word in ja and shown.lower() not in en.lower():
            en = TITLES.sub(shown, en, count=1)
    en = re.sub(r'\bi\b', 'I', en)
    en = re.sub(r'(^[^A-Za-z0-9]*|(?<![.…])[.!?]\s+)([a-z])', lambda m: m.group(1) + m.group(2).upper(), en)   # (not after an ellipsis: "now... right?")
    for shown in (names or {}).values():
        en = re.sub(r'\b(?:Mr|Mrs|Ms|Miss|Dr|Mx)\.?\s+' + re.escape(shown), shown, en, flags=re.I)   # "Mr. Sensei" -> "Sensei"
        en = re.sub(re.escape(shown), shown, en, flags=re.I)
    return en


def degenerate(en, ja):
    """An output that is not a translation: empty, still Japanese, absurdly long for its source, or stuck in a loop."""
    if not en or CJK.search(en):
        return True
    if len(en) > 14 * len(ja) + 60:
        return True
    return bool(re.search(r'(\b\w+\b)(?:\W+\1\b){3,}', en, re.I)) or bool(re.search(r'(.{3,12}?)\1{4,}', en))


BRAIN_BUSY = None                      # set by the app: a function that says whether the brain is writing a reply right now
PREBUILT = {}                           # 'mlx' -> (model, tokenizer) built before the window (see preimport)
MLX_WHILE_BUSY = False                # NEVER translate on MLX while the brain writes: even taking turns on GPU_LOCK the brain's text came out as 'ききき…' (tested 12-27)
DEFER_S = 2.5                         # a line waits this long for the brain to finish its reply (then the quick MLX build runs, 0.15 s a line); only a longer reply (a lecture) uses the CPU build
GPU_LOCK = threading.Lock()           # held by whoever runs MLX right now (the translator for a line, the brain for a token)
_IMPORT_LOCK = threading.Lock()


def _import_transformers():
    """transformers imports its submodules lazily, and two threads doing it at once (this one and the brain's loader) can see a half-built
    module ("cannot import name"): one at a time, and a short retry if it still trips."""
    with _IMPORT_LOCK:
        for attempt in range(4):
            try:
                from transformers import AutoTokenizer, MarianMTModel
                return MarianMTModel, AutoTokenizer
            except (ImportError, RuntimeError):      # (also torch's "operator ... does not exist", from a half-finished import on another thread)
                if attempt == 3:
                    raise
                for name in [m for m in sys.modules if m.startswith('transformers.models.auto')]:
                    sys.modules.pop(name, None)
                time.sleep(0.5 * (attempt + 1))


def preimport():
    """Import every heavy library the brain and the translator will need (MLX, mlx_lm, transformers), on the calling thread. The app does
    this once BEFORE its window exists: imported later, on a loader thread, they held the interpreter for up to 0.75 s at a time and the
    opening cutscene hitched."""
    for name in ('mlx.core', 'mlx.nn', 'mlx_lm', 'mlx_lm.models.cache', 'mlx_lm.sample_utils'):
        try:
            __import__(name)
        except Exception:
            break
    import_libs()
    if mlx_usable():                                 # the model object and tokenizer too (Python-heavy): built here, before the window
        try:
            from pathlib import Path
            from mlx_lm import utils
            import mlx.core as mx
            from .lowbit import _loose_arrays                 # (private arrays such as rotary frequencies too: lazy ones are tied to this thread)
            model, config = utils.load_model(Path(mlx_folder()), lazy=True)
            mx.eval(model.parameters(), _loose_arrays(model))
            PREBUILT['mlx'] = (model, utils.load_tokenizer(Path(mlx_folder()), eos_token_ids=config.get('eos_token_id')))
        except Exception:
            PREBUILT.pop('mlx', None)


def import_libs():
    """Import transformers now, on the calling thread (the app does this once at start, before any loader thread runs)."""
    if marian_usable():
        try:
            _import_transformers()
        except Exception:
            pass


class Translator:
    """All model work (load, generate, unload) happens on ONE worker thread: MLX keeps its GPU stream per thread, and one thread also means
    one generation at a time. translate() from any thread hands its job to the worker and waits."""

    def __init__(self):
        self.engines = {}                            # 'mlx' / 'marian' -> (model, tokenizer), loaded when first used
        self.cache = collections.OrderedDict()
        self.q = queue.Queue()
        self.worker = None
        self.lock = threading.Lock()
        self.error = ''

    # -- the worker thread -------------------------------------------------------------------------------------------
    def _start(self):
        with self.lock:
            if self.worker is None or not self.worker.is_alive():
                self.worker = threading.Thread(target=self._loop, name='subtitle-translator', daemon=True)
                self.worker.start()

    def _loop(self):
        while True:
            try:
                job = self.q.get(timeout=IDLE_UNLOAD_S)
            except queue.Empty:                      # fifteen quiet minutes: the big weights go (the 0.3 GB CPU engine stays: it must never load mid-reply)
                self.engines = {k: v for k, v in self.engines.items() if k == 'marian'}
                continue
            kind = job[0]
            try:
                if kind == 'load':
                    from engine.app import timeline
                    timeline.mark('translator: loading %s' % (job[1] if len(job) > 1 else 'mlx'))
                    self._load(job[1] if len(job) > 1 else None)
                    timeline.mark('translator: loaded %s' % (job[1] if len(job) > 1 else 'mlx'))
                elif kind == 'unload':
                    self.engines = {}
                elif kind == 'line':
                    _k, ja, names, done = job
                    t0 = time.monotonic()
                    en = self._translate(ja, names)
                    if os.environ.get('ANGEL_TRANSLATE_LOG'):
                        print('translate %.2fs [%s] %s -> %s' % (time.monotonic() - t0, 'busy' if (BRAIN_BUSY and BRAIN_BUSY()) else 'idle', ja[:50], en[:70]), flush=True)
                    done(en)
            except Exception as exc:                 # the model could not run: the caller falls back to the brain
                self.error = str(exc)
                import traceback
                traceback.print_exc()
                if kind == 'line':
                    try:
                        job[3]('')
                    except Exception:
                        pass

    def _settle(self):
        """Wait up to DEFER_S for the brain to stop writing: most chat replies end within that, and then every line of them is translated by
        the fast MLX build with nothing else on the GPU. A lecture does not end in time: its lines go to the CPU build while it writes."""
        if not BRAIN_BUSY or MLX_WHILE_BUSY or not mlx_usable():
            return
        end = time.monotonic() + DEFER_S
        while time.monotonic() < end and BRAIN_BUSY():
            time.sleep(0.04)

    ECO = False                                       # eco mode: the small CPU translator only (the MLX one keeps ~380 MB resident)

    def _pick(self):
        """Which build translates this line: MLX (0.15 s) unless the brain is still writing after _settle (then the CPU build, 1.7 s a line,
        which never touches the GPU; two MLX jobs at once corrupted the brain's text)."""
        busy = bool(BRAIN_BUSY()) if BRAIN_BUSY else False
        if _T.ECO and marian_usable():
            return 'marian'
        if mlx_usable() and not (busy and not MLX_WHILE_BUSY and marian_usable()):
            return 'mlx'
        return 'marian' if marian_usable() else 'mlx'

    def _load(self, kind=None):
        kind = kind or self._pick()
        if kind in self.engines:
            return kind
        if kind == 'mlx':
            pre = PREBUILT.pop('mlx', None)
            if pre:                                  # (already evaluated before the window)
                self.engines['mlx'] = pre
                return kind
            from mlx_lm import load
            with GPU_LOCK:
                self.engines['mlx'] = load(mlx_folder())
            return kind
        MarianMTModel, AutoTokenizer = _import_transformers()
        import torch
        try:
            torch.set_num_threads(2)                 # a subtitle is short, and the window and the brain need the other cores
        except RuntimeError:
            pass
        tok = AutoTokenizer.from_pretrained(folder())
        fast = os.path.join(folder(), 'model.safetensors')
        model = MarianMTModel.from_pretrained(folder()).eval()
        if not os.path.isfile(fast):
            # The download is an old-format .bin: reading it holds the interpreter lock for ~1 s and the window freezes with it. Once
            # converted to safetensors (memory-mapped) the next loads are a fraction of that and do not stall anything.
            try:
                model.save_pretrained(folder(), safe_serialization=True)
            except Exception:
                pass
        self.engines['marian'] = (model, tok)
        return kind

    def _generate(self, kind, text, penalty):
        model, tok = self.engines[kind]
        msgs = [{'role': 'system', 'content': 'Translate to English.'}, {'role': 'user', 'content': text}]
        if kind == 'mlx':
            from mlx_lm import generate
            from mlx_lm.sample_utils import make_logits_processors, make_sampler
            prompt = tok.apply_chat_template(msgs, add_generation_prompt=True, tokenize=False)
            with GPU_LOCK:
                return generate(model, tok, prompt=prompt, max_tokens=int(24 + 3 * len(text)), sampler=make_sampler(temp=0.0),
                                logits_processors=make_logits_processors(repetition_penalty=penalty))
        import torch
        enc = tok([text], return_tensors='pt', truncation=True, max_length=256)
        extra = {} if penalty <= 1.06 else {'no_repeat_ngram_size': 3, 'repetition_penalty': penalty}   # (a retry: the first try was empty or looped)
        with torch.inference_mode():
            out = model.generate(**enc, num_beams=4, max_new_tokens=int(24 + 3 * len(text)), **extra)
        return tok.decode(out[0], skip_special_tokens=True)

    def _translate(self, ja, names):
        ja = (ja or '').strip()
        if not ja:
            return ''
        key = (ja, tuple(sorted((names or {}).items())))
        if key in self.cache:
            self.cache.move_to_end(key)
            return self.cache[key]
        self._settle()
        kind = self._load()
        src = ja
        if kind == 'mlx':                            # (LFM2 takes the name inside the line; Marian is given the Japanese and polish() puts the name back)
            for jp_word, shown in (names or {}).items():
                src = src.replace(jp_word, shown)
        result = ''
        for penalty in (1.05, 1.2, 1.35):            # a looping or empty answer is retried with a stronger repetition penalty
            en = polish(self._generate(kind, src, penalty), ja, names)
            if not degenerate(en, ja):
                result = en
                break
        if result:
            self.cache[key] = result
            while len(self.cache) > 512:
                self.cache.popitem(last=False)
        return result

    # -- public -----------------------------------------------------------------------------------------------------
    def load(self):
        self._start()
        self.q.put(('load',))

    def unload(self):
        self._start()
        self.q.put(('unload',))

    def submit(self, ja, names, callback):
        self._start()
        self.q.put(('line', ja, names, lambda en: callback(ja, en)))

    def translate(self, ja, names=None):
        """Blocking: the English subtitle of one Japanese line ('' only if the model failed three times)."""
        box, ev = [], threading.Event()
        self._start()
        self.q.put(('line', ja, names, lambda en: (box.append(en), ev.set())))
        ev.wait(180)
        return box[0] if box else ''


_T = Translator()


def submit(ja, names, callback):
    _T.submit(ja, names, callback)


def translate(ja, names=None):
    return _T.translate(ja, names)


def prepare_for_reply():
    """The brain is about to write: the CPU engine is normally loaded already (warm()); if it is not, it is queued now."""
    if available() and mlx_usable() and marian_usable() and 'marian' not in _T.engines:
        _T._start()
        _T.q.put(('load', 'marian'))


def set_busy_probe(fn):
    global BRAIN_BUSY
    BRAIN_BUSY = fn


def warm():
    """Load the weights in the background so the first reply's subtitles do not wait for them."""
    if available():
        if _T.ECO and marian_usable():
            _T._start()
            _T.q.put(('load', 'marian'))
            return
        _T.load()
        if mlx_usable() and marian_usable():         # the CPU engine too, but a little later: it must not load while the window opens
            t = threading.Timer(12.0, lambda: (_T._start(), _T.q.put(('load', 'marian'))))
            t.daemon = True
            t.start()


def unload():
    _T.unload()
