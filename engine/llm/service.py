"""Non-blocking coordinator for model loading, downloads, tests, and chat streams."""

import os
import queue
import threading
import time

from . import LLM_DIR
from .anthropic import AnthropicBackend
from .config import load_config, load_secrets, save_config, save_secrets
from .gemini import GeminiBackend
from .hub import DownloadCancelled, download_repo, local_repo_path, repo_files, search_models
from .llamacpp import LlamaCppBackend
from .mlx import MLXBackend
from .openai_compat import OpenAICompatBackend
from .platform import detect
from .transformers import TransformersBackend
from .lowbit import LowBitBackend
from . import translator

API_PRESETS = {
    'openai': ('https://api.openai.com/v1', 'gpt-4o-mini', 'openai'),
    'openrouter': ('https://openrouter.ai/api/v1', '', 'openrouter'),
    'deepseek': ('https://api.deepseek.com/v1', 'deepseek-chat', 'deepseek'),
    'groq': ('https://api.groq.com/openai/v1', '', 'groq'),
    'together': ('https://api.together.xyz/v1', '', 'together'),
    'ollama': ('http://localhost:11434/v1', 'qwen3:0.6b', ''),
    'lmstudio': ('http://localhost:1234/v1', '', ''),
    'custom': ('', '', 'custom'),
    'anthropic': ('https://api.anthropic.com', 'claude-3-5-haiku-latest', 'anthropic'),
    'gemini': ('https://generativelanguage.googleapis.com', 'gemini-2.0-flash', 'gemini'),
}


class ReplyFilter:
    """Remove hidden reasoning and stop at configured chat-template markers while streaming."""

    def __init__(self, stop_sequences=()):
        self.stop_sequences = tuple(s for s in stop_sequences if isinstance(s, str) and s)
        self.buffer = ''
        self.ready = ''
        self.in_think = False
        self.stopped = False

    def feed(self, piece, final=False):
        if self.stopped:
            return ''
        self.buffer += piece
        visible = ''
        while True:
            marker = '</think>' if self.in_think else '<think>'
            index = self.buffer.find(marker)
            if index >= 0:
                if not self.in_think:
                    visible += self.buffer[:index]
                self.buffer = self.buffer[index + len(marker):]
                self.in_think = not self.in_think
                continue
            if final:
                if not self.in_think:
                    visible += self.buffer
                self.buffer = ''
            else:
                hold = len(marker) - 1
                if not self.in_think and len(self.buffer) > hold:
                    visible += self.buffer[:-hold]
                    self.buffer = self.buffer[-hold:]
                elif self.in_think:
                    self.buffer = self.buffer[-hold:]
            break

        self.ready += visible
        for stop in self.stop_sequences:
            index = self.ready.find(stop)
            if index >= 0:
                self.ready = self.ready[:index]
                self.stopped = True
                break
        if final or self.stopped:
            result, self.ready = self.ready, ''
            return result
        hold = max((len(stop) for stop in self.stop_sequences), default=1) - 1
        if len(self.ready) <= hold:
            return ''
        result, self.ready = self.ready[:-hold] if hold else self.ready, (
            self.ready[-hold:] if hold else '')
        return result


def remove_repeated_tail(text):
    """Trim the third copy of a short repeated phrase when a model starts looping."""
    for size in range(min(80, len(text) // 3), 7, -1):
        repeated = text[-size:]
        if text.endswith(repeated * 3):
            return text[:-size].rstrip()
    return text


def sanitize_emotion_tags(text, allowed):
    import re
    allowed = set(allowed)
    mapping = {
        'warm': 'warm', 'playful': 'playful', 'concentrating': 'concentrating',
        'thinking': 'concentrating', 'serious': 'stern', 'stern': 'stern',
        'annoyed': 'annoyed' if 'annoyed' in allowed else 'frustrated',
        'frustrated': 'frustrated', 'worried': 'concerned',
        'concerned': 'concerned', 'happy': 'happy', 'sad': 'disappointed',
        'neutral': 'curious' if 'curious' in allowed else 'warm',
    }
    default = 'warm' if 'warm' in allowed else (next(iter(sorted(allowed))) if allowed else None)
    if not default:
        return re.sub(r'\[[^\]]+\]', '', text).strip()
    lines = []
    for line in text.replace('\r', '\n').splitlines():
        line = line.strip()
        if not line:
            continue
        line = re.sub(r'</?think>', '', line, flags=re.I).strip()
        match = re.match(r'\[([A-Za-z_]+)\s+([0-9]*\.?[0-9]+)\]', line)
        if match:
            emotion, intensity = match.group(1).lower(), float(match.group(2))
            mapped = mapping.get(emotion, emotion if emotion in allowed else default)
            if mapped not in allowed:
                mapped = default
            if not 0 <= intensity <= 1:
                intensity = 0.6
            line = re.sub(r'^\[[^\]]+\]\s*', f'[{mapped} {intensity:.1f}] ', line)
        else:
            match = re.match(r'\[([A-Za-z_]+)\]', line)
            if match:
                line = re.sub(r'^\[[^\]]+\]\s*', '', line)
        if not re.match(r'\[[A-Za-z_]+\s+[0-9]*\.?[0-9]+\]', line):
            line = re.sub(r'^\s*\[\S+\]\s*', '', line)
        if not match:
            line = f'[{default} 0.4] {line}'
        lines.append(line)
    return '\n'.join(lines)


def parse_bilingual_line(line, allowed):
    """Parse [emotion level] Japanese ⟨⟩ English; malformed halves remain recoverable."""
    import re
    line = line.strip()
    match = re.match(r'\[([A-Za-z_]+)\s+([0-9]*\.?[0-9]+)\]\s*(.*)', line)
    if not match:
        match = re.match(r'\[([A-Za-z_]+)\]\s*(.*)', line)
        emotion, intensity, rest = (match.group(1) if match else 'happy',
                                    '0.6', match.group(2) if match else line)
    else:
        emotion, intensity, rest = match.group(1), match.group(2), match.group(3)
    mapping = {
        'warm': 'warm', 'playful': 'playful', 'concentrating': 'concentrating',
        'thinking': 'concentrating', 'serious': 'stern', 'stern': 'stern',
        'annoyed': 'annoyed', 'frustrated': 'frustrated', 'worried': 'concerned',
        'concerned': 'concerned', 'happy': 'happy', 'sad': 'disappointed',
        'neutral': 'curious', 'emotion': 'curious',
    }
    emotion = mapping.get(emotion.lower(), emotion.lower())
    if emotion not in allowed:                           # "blushing" -> blush, "embarrassed" -> embarrassed: a word that starts one
        near = [x for x in sorted(allowed, key=len, reverse=True)
                if len(x) >= 4 and (emotion.startswith(x) or (len(emotion) >= 4 and x.startswith(emotion)))]
        if near:
            emotion = near[0]
    if emotion not in allowed:
        emotion = 'happy' if 'happy' in allowed else next(iter(sorted(allowed)))
    try:
        level = min(1.0, max(0.0, float(intensity)))
    except ValueError:
        level = 0.6
    if '⟨⟩' in rest:
        japanese, english = rest.split('⟨⟩', 1)
    else:
        japanese, english = rest, ''
    japanese = japanese.strip()
    english = english.strip()
    if not english:
        for marker in (' || ', ' / EN: '):
            if marker in rest:
                japanese, english = rest.split(marker, 1)
                japanese, english = japanese.strip(), english.strip()
                break
    # Small models bend the format (⟨English⟩, ＜English＞, (English), English after the Japanese): anything
    # Latin-script is subtitle, never voice. Her voice only ever gets the Japanese.
    found = re.findall(r'[⟨＜<（(]\s*([^⟨⟩＜＞<>（）()]*[A-Za-z]{2}[^⟨⟩＜＞<>（）()]*)\s*[⟩＞>）)]', japanese)
    if found:
        english = (english + ' ' + ' '.join(found)).strip()
        japanese = re.sub(r'[⟨＜<（(]\s*[^⟨⟩＜＞<>（）()]*[A-Za-z]{2}[^⟨⟩＜＞<>（）()]*\s*[⟩＞>）)]', '', japanese)
    tail = re.search(r'[A-Za-z][A-Za-z0-9 ,.\'"!?;:\-…]*$', japanese)
    if tail and len(tail.group(0)) >= 6:
        english = (english + ' ' + tail.group(0)).strip()
        japanese = japanese[:tail.start()]
    # a bracketed part with no English in it is a garbled second copy: dropped (never spoken twice)
    japanese = re.sub(r'[⟨＜<]\s*[^⟨⟩＜＞<>A-Za-z]*\s*[⟩＞>]', '', japanese)
    japanese = re.split(r'[⟨＜<]', japanese)[0]          # an unclosed bracket: what follows is not her line
    japanese = re.sub(r'[⟨⟩＜＞<>]', '', japanese).strip()
    english = re.sub(r'^[⟨⟩＜＞<>\s]+|[⟨⟩＜＞<>\s]+$', '', english)
    if re.search(r'[\u3040-\u30ff\u4e00-\u9fff]', english):   # a "subtitle" in Japanese: re-translated later
        english = ''
    if japanese and not re.search(r'[\u3040-\u30ff\u4e00-\u9fff]', japanese):   # no Japanese at all
        english, japanese = (english + ' ' + japanese).strip(), ''
    return {'emotion': emotion, 'level': level,
            'japanese': japanese, 'english': english}


def character_reply_guard(prompt, text, character):
    """Final pass over a finished reply: emotion tags limited to this character's face emotions."""
    expression = character.get('expression', {}).get('EMOTIONS', {})
    return sanitize_emotion_tags(text, expression)


def prebuild():
    """Before the window exists: build the local brain's model object and tokenizer (the parts of loading that hold the interpreter), so
    the loader thread that starts with the opening only has to map and warm the weights."""
    try:
        config = load_config()
        if config.get('provider') != 'local':
            return False
        path = config.get('local_path') if config.get('local_path') and os.path.exists(config.get('local_path')) else ''
        if not path and config.get('repo_id'):
            path = local_repo_path(config['repo_id'])
        if not path or not os.path.exists(path):
            return False
        from . import lowbit
        return lowbit.prebuild(path)
    except Exception:
        return False


class LLMService:
    def __init__(self, auto_load=True):
        self.config = load_config()
        self.secrets = load_secrets()
        self.hardware = detect()
        self.backend = None
        self.events = queue.Queue()
        self.busy = False
        self._late_translations = []
        self.loading = False
        self.api_verified = False
        self.eco = False                             # set by the window from Settings > Advanced > Eco mode
        self.error = ''
        self.download_status = {'state': 'idle', 'progress': 0.0, 'message': ''}
        self._download_cancel = None
        self._lock = threading.Lock()
        self._worker = None
        self._stop = threading.Event()
        self.gate = None                             # callable -> bool: False holds the model back (lecture mode: she is ahead of the audio)
        if auto_load and self.config['provider'] == 'local':
            model_path = self.model_path()
            if os.path.exists(model_path):
                self.load_async()

    @property
    def connected(self):
        if self.config.get('provider') == 'local':
            return bool(self.backend and self.backend.loaded)
        name = self.config.get('api_provider', 'openai')
        base, model = self.config.get('base_url', ''), self.config.get('api_model', '')
        secret_name = self.config.get('secret_name') or API_PRESETS.get(name, ('', '', ''))[2]
        key_ok = bool(self.secrets.get(secret_name)) if secret_name else True
        return bool(self.api_verified and base and model and key_ok)

    @property
    def status(self):
        if self.loading:
            return 'Loading model'
        if self.busy:
            return 'Thinking'
        if self.error:
            return self.error
        if self.connected:
            return 'Ready'
        if self.config.get('provider') == 'local':
            return 'Model not loaded'
        return 'Configure API'

    def model_path(self):
        configured = self.config.get('local_path')
        if configured and os.path.exists(configured):
            return configured
        repo_id = self.config.get('repo_id', '')
        return local_repo_path(repo_id) if repo_id else ''

    character_params = {}                            # the character's own sampler settings (character.json persona.generation)

    def sampler(self, **extra):
        """The sampler settings for a request: Settings > Model, then the character's own on top, then `extra`."""
        merged = {**self.config.get('params', {}), **self.character_params, **extra}
        if self.eco:                                 # eco mode: a smaller window and shorter prefill chunks
            from engine import eco
            merged['context'] = min(int(merged.get('context', 4096)), eco.ECO_CONTEXT)
            merged['prefill_step'] = eco.ECO_PREFILL_STEP
        return merged

    def update_config(self, **values):
        self.config.update(values)
        if 'params' in values and isinstance(values['params'], dict):
            params = load_config()['params']
            params.update(values['params'])
            self.config['params'] = params
        save_config(self.config)
        if any(k in values for k in ('provider', 'api_provider', 'base_url', 'api_model', 'secret_name')):
            self.api_verified = False

    def update_api_key(self, name, value):
        if not name:
            return
        if value:
            self.secrets[name] = value
        else:
            self.secrets.pop(name, None)
        save_secrets(self.secrets)

    def _make_backend(self, config=None):
        config = config or self.config
        provider = config.get('provider', 'local')
        if provider == 'local':
            backend = config.get('backend', 'mlx')
            path = self.model_path() if config is self.config else config.get('local_path') or local_repo_path(
                config.get('repo_id', ''))
            if backend == 'mlx':
                return MLXBackend(path)
            if backend == 'llamacpp':
                file_path = config.get('gguf_file', '')
                if os.path.isdir(path) and file_path:
                    path = os.path.join(path, file_path)
                return LlamaCppBackend(path, config.get('params', {}).get('context', 4096))
            if backend == 'openvino':
                from .openvino import OpenVINOBackend
                return OpenVINOBackend(path, 'CPU', config.get('params', {}).get('context', 4096))
            if backend == 'rapidmlx':
                from .rapid_mlx import RapidMLXBackend
                return RapidMLXBackend(path)
            if backend == 'transformers':
                return TransformersBackend(path)
            if backend == 'lowbit':
                return LowBitBackend(path)
            raise RuntimeError(f'Unknown local backend: {backend}')

        name = config.get('api_provider', 'openai')
        preset = API_PRESETS.get(name, API_PRESETS['custom'])
        base_url = config.get('base_url') or preset[0]
        model = config.get('api_model') or preset[1]
        secret_name = config.get('secret_name') or preset[2]
        key = self.secrets.get(secret_name, '') if secret_name else ''
        if name == 'anthropic':
            return AnthropicBackend(key, model, base_url)
        if name == 'gemini':
            return GeminiBackend(key, model, base_url)
        return OpenAICompatBackend(base_url, key, model)

    def load_async(self):
        translator.set_busy_probe(lambda: self.busy)
        if self.loading:
            return
        self.error = ''
        self.loading = True

        def load():
            try:
                from engine.app import timeline
                timeline.mark('llm load start')
                old, self.backend = self.backend, None
                if old:
                    old.unload()
                backend = self._make_backend()
                backend.load()
                if hasattr(backend, 'prime'):            # read her fixed prompt into the cache now, not on the first reply
                    try:
                        from engine import pack
                        cfg = pack.current().cfg
                        backend.prime([{'role': 'system', 'content': persona_prompt(cfg)}] + few_shot(cfg)
                                      + [{'role': 'user', 'content': 'x'}])
                    except Exception:
                        pass
                    timeline.mark('brain: persona prompt primed')
                timeline.mark('llm loaded')
                with self._lock:
                    self.backend = backend
                self.events.put(('loaded', backend.status))
            except Exception as exc:
                self.backend = None
                self.error = str(exc)
                self.events.put(('error', str(exc)))
            finally:
                self.loading = False
        self._worker = threading.Thread(target=load, name='llm-load', daemon=True)
        self._worker.start()

    def unload(self):
        backend, self.backend = self.backend, None
        if backend:
            backend.unload()

    def submit(self, messages, extra=None):
        """Start a reply. extra: sampler settings for this reply only (lecture mode asks for a longer one)."""
        if self.busy:
            return False
        if self.config.get('provider') == 'local':
            backend = self.backend
            if not backend or not backend.loaded:
                self.error = 'Load a local model first.'
                self.events.put(('error', self.error))
                return False
        else:
            try:
                backend = self._make_backend()
                backend.load()
            except Exception as exc:
                self.error = str(exc)
                self.events.put(('error', self.error))
                return False
        self.busy, self.error = True, ''
        translator.set_busy_probe(lambda: self.busy)
        translator.prepare_for_reply()
        self._stop.clear()
        params = self.sampler(**(extra or {}))
        max_context = max(int(params.get('context', 4096)), 512)
        system = messages[:1] if messages and messages[0]['role'] == 'system' else []
        rest = messages[len(system):]
        char_limit = max_context * 3
        kept, used = [], 0
        for item in reversed(rest):
            cost = len(item.get('content', ''))
            if kept and used + cost > char_limit:
                break
            kept.append(item)
            used += cost
        limited = system + list(reversed(kept))

        def stream():
            from engine.app import timeline
            timeline.mark('brain: reply started')
            answer = ''
            first = [True]
            output_filter = ReplyFilter(params.get('stop', ()))
            def pieces():
                """The brain's tokens, each one computed while holding the GPU lock the MLX subtitle translator also takes: two threads
                must never run MLX at the same moment (a lecture produced gibberish when they did)."""
                it = iter(backend.stream_chat(limited, params))
                waited = [time.perf_counter(), None]
                while True:
                    with translator.GPU_LOCK:
                        if waited[1] is None:
                            waited[1] = time.perf_counter()
                            timeline.mark('brain: GPU lock after %.2f s' % (waited[1] - waited[0]))
                        piece = next(it, None)
                    if piece is None:
                        return
                    yield piece
            try:
                for piece in pieces():
                    if first[0]:
                        first[0] = False
                        timeline.mark('brain: first token')
                    if self._stop.is_set():
                        self.events.put(('stopped', answer))
                        return
                    visible = output_filter.feed(piece)
                    if visible:
                        answer += visible
                        self.events.put(('token', visible))
                    if output_filter.stopped:
                        break
                    while self.gate is not None and not self._stop.is_set() and not self.gate():
                        time.sleep(0.05)                 # the voice gets the GPU while she is far enough ahead
                visible = output_filter.feed('', final=True)
                if visible:
                    answer += visible
                    self.events.put(('token', visible))
                answer = remove_repeated_tail(answer)
                timeline.mark('brain: reply done (%d chars)' % len(answer))
                self.events.put(('done', answer))
            except Exception as exc:
                self.error = str(exc)
                self.events.put(('error', str(exc)))
            finally:
                self.busy = False
                if self.config.get('provider') != 'local':
                    backend.unload()
        self._worker = threading.Thread(target=stream, name='llm-chat', daemon=True)
        self._worker.start()
        return True

    def stop(self):
        """Stop the reply being written (it ends with a 'stopped' event, not 'done')."""
        self._stop.set()

    def test_async(self):
        if self.busy or self.loading:
            return False
        self.busy, self.error = True, ''

        def test():
            backend = None
            try:
                backend = self._make_backend()
                backend.load()
                text = ''.join(backend.stream_chat(
                    [{'role': 'user', 'content': 'Reply with OK.'}],
                    self.sampler(max_tokens=8)))
                if not text.strip():
                    raise RuntimeError('The model returned an empty reply.')
                if self.config.get('provider') != 'local':
                    self.api_verified = True
                self.events.put(('tested', text[:80]))
            except Exception as exc:
                self.error = str(exc)
                self.events.put(('error', str(exc)))
            finally:
                if backend:
                    backend.unload()
                self.busy = False
        self._worker = threading.Thread(target=test, name='llm-test', daemon=True)
        self._worker.start()
        return True

    def start_download(self, repo_id, token=None, allow_patterns=None):
        if self.download_status['state'] == 'downloading':
            return False
        cancel = threading.Event()
        self._download_cancel = cancel
        self.download_status = {'state': 'downloading', 'progress': 0.0,
                                'message': 'Connecting to Hugging Face'}

        def progress(current, total):
            pct = 100.0 * current / total if total else 0.0
            self.download_status.update(progress=pct, message=f'Downloading · {pct:.0f}%')

        def download():
            try:
                path = download_repo(repo_id, token, cancel, progress, allow_patterns)
                self.config.update(repo_id=repo_id, local_path=path)
                save_config(self.config)
                self.download_status = {'state': 'done', 'progress': 100.0,
                                        'message': 'Download complete'}
                self.events.put(('downloaded', path))
            except DownloadCancelled as exc:
                self.download_status = {'state': 'cancelled', 'progress': 0.0, 'message': str(exc)}
                self.events.put(('download-cancelled', str(exc)))
            except Exception as exc:
                self.download_status = {'state': 'error', 'progress': 0.0,
                                        'message': 'Download failed'}
                self.events.put(('error', f'Hugging Face download failed: {exc}'))
        self._worker = threading.Thread(target=download, name='llm-download', daemon=True)
        self._worker.start()
        return True

    def browse_async(self, query):
        if self.busy or self.loading:
            return False
        query = query.strip()

        def browse():
            try:
                token = self.secrets.get('hf_token')
                if '/' in query:
                    result = {'kind': 'files', 'repo_id': query,
                              'items': repo_files(query, token)}
                else:
                    result = {'kind': 'models', 'items': search_models(query, token, limit=8)}
                self.events.put(('browse', result))
            except Exception:
                self.events.put(('error', 'Hugging Face browse failed. Check the repo ID or connection.'))
        self._worker = threading.Thread(target=browse, name='llm-hf-browse', daemon=True)
        self._worker.start()
        return True

    def cancel_download(self):
        if self._download_cancel:
            self._download_cancel.set()

    def translate_async(self, text, japanese=True, names=None):
        """The English subtitle of one Japanese line, in the background. With the translator installed it goes to the translator's own
        worker (it neither waits for the brain nor uses the GPU); if that fails, or there is no translator, the brain does it."""
        if japanese and translator.available():
            def done(ja, en):
                if en:
                    self.events.put(('translation', (ja, en)))
                else:
                    self._translate_with_brain(ja, True)
            translator.submit(text, names, done)
            return True
        return self._translate_with_brain(text, japanese)

    def _translate_with_brain(self, text, japanese=True):
        """Tiny background follow-up for a missing half of a bilingual sentence (the old way; also the fallback)."""
        if not self.backend:
            return False
        if self.busy:                                # (the reply that asked for it is still finishing): ask again when idle
            if (text, japanese) not in self._late_translations:
                self._late_translations.append((text, japanese))
            return True

        def work():
            try:
                prompt = ('Translate the Japanese faithfully into natural English for a character subtitle: ' + text
                          if japanese else
                          'Translate the English faithfully into natural Japanese for Japanese voice: ' + text)
                result = ''.join(self.backend.stream_chat(
                    [{'role': 'system', 'content': 'Return only the translation, no tags or markdown.'},
                     {'role': 'user', 'content': prompt}],
                    self.sampler(max_tokens=40)))
                self.events.put(('translation', (text, result.strip())))
            except Exception as exc:
                self.events.put(('error', 'Subtitle translation unavailable: ' + str(exc)))
        threading.Thread(target=work, name='llm-translate', daemon=True).start()
        return True

    def flush_translations(self):
        """Called every frame: runs one translation that had to wait for the model to be free."""
        if self._late_translations and not self.busy and self.backend:
            text, japanese = self._late_translations.pop(0)
            self.translate_async(text, japanese)

    def close(self):
        self.cancel_download()
        if not self.busy:
            self.unload()

    def poll(self):
        events = []
        while True:
            try:
                events.append(self.events.get_nowait())
            except queue.Empty:
                return events


def few_shot(character):
    """The character's example exchanges (character.json brain.examples) as chat turns: small models follow a
    reply format far better from earlier turns than from instructions."""
    out = []
    for item in character.get('brain', {}).get('examples', []):
        if isinstance(item, (list, tuple)) and len(item) == 2:
            reply = item[1]
            if translator.available():               # Japanese only: "[emotion 0.6] 日本語 ⟨⟩ English" -> "[emotion 0.6] 日本語"
                reply = '\n'.join(line.split('⟨⟩', 1)[0].rstrip() for line in str(reply).split('\n'))
            out += [{'role': 'user', 'content': item[0]}, {'role': 'assistant', 'content': reply}]
    return out


DEFAULT_LANGUAGE = ('Always speak Japanese (it is what your voice says), whatever language the user writes in; '
                    'the English half of each line is only the subtitle.')
# With the subtitle translator installed the brain writes Japanese only: the English is made from each finished line (engine/llm/translator.py)
JP_LANGUAGE = 'Always speak Japanese (it is what your voice says), whatever language the user writes in. Write Japanese only.'
JP_FORMAT_RULE = ('Every reply: exactly one line per spoken sentence in the format “[emotion level] 日本語。” Japanese only: no English, '
                  'no translation, no brackets or other symbols besides the tag.')
# What a character without its own "rules" is told (a character.json persona.rules replaces these, one line each).
DEFAULT_RULES = (
    'Choose an emotion tag for each sentence that fits its meaning and tone; do not repeat one default emotion across every reply.',
    'Every reply: exactly one line per spoken sentence in the format “[emotion level] 日本語。 ⟨⟩ English subtitle.” '
    'Use ⟨⟩ only as the delimiter. Japanese is spoken text and English is the subtitle.',
    'Return spoken dialogue only. Put each sentence on its own line, retain valid emotion tags, and do not use markdown.',
)


DEFAULT_TUTORING = (
    'Tutoring: when the user asks a school or study question (maths, science, languages, history, programming), answer it correctly '
    'in your own voice, as a capable friend helping with homework. Helping with a question does not make you a teacher or an AI; stay in '
    'character. Never say you are bad at the subject, and never refuse. Give the exact answer first, then the short working or reason in the '
    'English subtitle. If you are not sure of a fact, say so plainly instead of guessing, and never invent names, dates or numbers. '
    'Mathematics must be exact: check the arithmetic before you answer.')
DEFAULT_TUTORING_JP = DEFAULT_TUTORING.replace('then the short working or reason in the English subtitle', 'then the short working or reason, in the Japanese you speak')


def tutoring_rules(character):
    """The tutoring block of the system prompt: a character's own `persona.tutoring` text, False to leave it out, else the default."""
    persona = character.get('persona', {})
    if not isinstance(persona, dict):
        return ''
    t = persona.get('tutoring', True)
    if t is False:
        return ''
    if isinstance(t, str) and t.strip():
        return t
    return DEFAULT_TUTORING_JP if translator.available() else DEFAULT_TUTORING


def address_rule(persona):
    """How this character addresses the user (persona.address: {"ja": ..., "en": ...}). Each character names the user the way their own
    story does (Yuuka: 先生 / Sensei, Camellia: 貴方 / Rover); a persona that already says it in its own text leaves this out."""
    a = persona.get('address') if isinstance(persona, dict) else None
    if not isinstance(a, dict) or not (a.get('ja') or a.get('en')):
        return ''
    ja, en = a.get('ja') or a.get('en'), a.get('en') or a.get('ja')
    if translator.available():                      # the subtitle's wording is the translator's: persona.subtitle_names
        return f'You address the user as {ja} in the Japanese you speak. Never call them by any other title or name.'
    return (f'You address the user as {ja} in the Japanese you speak and as {en} in the English subtitle. '
            'Never call them by any other title or name.')


def persona_prompt(character):
    persona = character.get('persona', {})
    if isinstance(persona, str):
        return persona
    expression_config = character.get('expression', {})
    expressions = expression_config.get('EMOTIONS', expression_config) if isinstance(
        expression_config, dict) else {}
    emotions = sorted(expressions.keys()) if isinstance(expressions, dict) else []
    who = persona.get('who', 'You are the character shown in Angel Engine.')
    style = persona.get('speaking_style', 'Speak naturally and warmly, in short conversational replies.')
    jp_only = translator.available()
    language = JP_LANGUAGE if jp_only else (persona.get('language') or DEFAULT_LANGUAGE)
    counts = persona.get('example_counts') or {}
    protocol = persona.get('emotion_tag_protocol',
                           'Prefix each spoken sentence with [emotion 0.0-1.0] when an expression is appropriate.')
    allowed = ', '.join(emotions)
    examples = []
    line_paths = []
    all_pool, all_tags = [], []
    lines_path = character.get('lines')
    if isinstance(lines_path, str) and os.path.isfile(lines_path):
        line_paths.append(lines_path)
    if isinstance(lines_path, str):
        parent = character.get('extends')                 # an outfit also learns from the character it extends; no other character's lines ever leak in
        if isinstance(parent, str) and parent and os.sep not in parent and '/' not in parent:
            parent_path = os.path.join(os.path.dirname(os.path.dirname(lines_path)), parent, 'lines.json')
            if os.path.isfile(parent_path) and os.path.normpath(parent_path) != os.path.normpath(lines_path):
                line_paths.append(parent_path)
    for lines_path in line_paths:
        if not os.path.isfile(lines_path):
            continue
        try:
            import json
            import random
            import re
            with open(lines_path, encoding='utf-8') as f:
                raw = json.load(f)
            pool = []
            for spam in raw.get('SPAM', {}).values():
                if isinstance(spam, list):
                    all_tags.extend(x for x in spam if isinstance(x, str))
            for place in raw.get('LINES', {}).values():
                if isinstance(place, dict):
                    for tier in place.values():
                        if isinstance(tier, list):
                            pool.extend(tier)
            all_pool.extend(pool)
        except (OSError, ValueError, TypeError):
            continue
    import random
    import re
    def norm(line):                                  # compare lines without tags, ellipses or spaces
        return re.sub(r'[\s…。、・]+', '', re.sub(r'\[[^\]]+\]', '', line))
    cleaned, tag_of = [], {}
    for line in all_pool + all_tags:
        if isinstance(line, str):
            m = re.match(r'\s*\[([a-z_]+)\s+([0-9.]+)\]', line)
            if m:
                tag_of.setdefault(norm(line), f'[{m.group(1)} {m.group(2)}]')
    for line in all_pool:
        if isinstance(line, str):
            spoken = re.sub(r'\[[^\]]+\]\s*', '', line).strip()
            if 8 <= len(spoken) <= 90:
                cleaned.append(spoken)
    cleaned = list(dict.fromkeys(cleaned))
    if cleaned:
        # Stable per character: the system prompt is the KV prefix cached across turns.
        rng = random.Random(str(character.get('id', 'yuuka')))
        examples = rng.sample(cleaned, min(int(counts.get('voice', 16)), len(cleaned)))
    bilingual_examples = []
    cid = character.get('id', 'yuuka')
    en_path = os.path.normpath(os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        'characters', cid, 'lines_en.json'))
    if os.path.isfile(en_path):
        try:
            import json
            import random
            with open(en_path, encoding='utf-8') as f:
                translations = json.load(f)
            paired = [(jp, en) for jp, en in translations.items()   # only lines this outfit can actually say
                      if jp and en and (norm(jp) in tag_of or not tag_of)]
            rng = random.Random(str(cid))
            bilingual_examples = rng.sample(paired, min(int(counts.get('bilingual', 8)), len(paired)))
        except (OSError, ValueError, TypeError):
            pass
    rules = persona.get('rules')
    rules = [str(x) for x in rules] if isinstance(rules, (list, tuple)) else list(DEFAULT_RULES)
    if jp_only:                                      # the rules that ask for an English half are replaced by the Japanese-only format
        kept, placed = [], False
        for r in rules:
            if '⟨⟩' in r or 'subtitle' in r.lower():
                if not placed:
                    kept.append(JP_FORMAT_RULE)
                    placed = True
                continue
            kept.append(r)
        rules = kept if placed else kept + [JP_FORMAT_RULE]
        bilingual_examples = []
    return '\n'.join((who, address_rule(persona), style, language, protocol,
                      f'Valid emotion names for this character are exactly: {allowed}. Use only these names; omit a tag when unsure.',
                      ('Voice examples sampled from this character\'s own lines (match the tone and way of speaking, not the situation verbatim):\n- ' +
                       '\n- '.join(examples)) if examples else '',
                      ('Bilingual examples (use ⟨⟩ exactly between Japanese and English):\n- ' +
                       '\n- '.join(f'{tag_of.get(norm(jp), "[warm 0.4]")} '
                                    f'{re.sub(r"\[[^\]]+\]\s*", "", jp).strip()} ⟨⟩ {en}'
                                    for jp, en in bilingual_examples))
                      if bilingual_examples else '',
                      *rules, tutoring_rules(character)))

