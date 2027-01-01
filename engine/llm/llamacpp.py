"""GGUF backend using llama-cpp-python or a bundled llama-server executable."""

import atexit
import hashlib
import json
import os
import socket
import subprocess
import time
import urllib.request

from .base import Backend, BackendError


LOAD_TIMEOUT_S = 300                      # a 5 GB model from a slow disk takes minutes the first time


def _slot_dir():
    """Where llama-server keeps her read-in prompt between launches (models/llm/prefix_cache/llamacpp)."""
    from . import LLM_DIR
    d = os.path.join(LLM_DIR, 'prefix_cache', 'llamacpp')
    os.makedirs(d, exist_ok=True)
    return d


def _threads():
    """Half the processor's threads (her voice and the window need the rest, and it runs cooler); ANGEL_LLAMA_THREADS overrides it."""
    try:
        return max(1, int(os.environ['ANGEL_LLAMA_THREADS']))
    except (KeyError, ValueError):
        return max(2, (os.cpu_count() or 4) // 2)


class LlamaCppBackend(Backend):
    def __init__(self, model_path, context=4096, server_dir=None):
        super().__init__()
        self.model_path, self.context = model_path, int(context)
        self.server_dir = server_dir
        self.model, self.proc, self.base_url = None, None, None

    def load(self):
        if not os.path.isfile(self.model_path):
            raise BackendError(f'GGUF model file is missing: {self.model_path}')
        try:
            from llama_cpp import Llama
        except ImportError:
            return self._start_server()
        try:
            from .platform import detect
            gpu = detect()['gpu_kind'] in ('metal', 'cuda')
            self.model = Llama(model_path=self.model_path, n_ctx=self.context,
                               n_gpu_layers=99 if gpu else 0, verbose=False)
            self.loaded = True
            return self.status
        except Exception as exc:
            raise BackendError(f'llama-cpp-python could not load this GGUF: {exc}') from exc

    def _server_binaries(self):
        """llama-server programs to try, best first: the CUDA build (the GPU version, on an NVIDIA card), then the Vulkan one (any
        graphics card, and the processor)."""
        base = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', 'runtime'))
        roots = [self.server_dir] if self.server_dir else []
        try:
            from .platform import accel
            if accel() == 'cuda':                    # (the GPU version downloads it at first start: engine/model_packs.json "gpu-brain")
                from engine import paths
                got = os.path.join(paths.MODELS, 'runtime', 'llama.cpp-cuda')
                if os.path.isfile(os.path.join(got, 'READY')):     # (written once both zips are fully unpacked)
                    roots.append(got)
                roots.append(os.path.join(base, 'llama.cpp-cuda'))
        except Exception:
            pass
        roots.append(os.path.join(base, 'llama.cpp'))
        names = ('llama-server.exe', 'llama-server') if os.name == 'nt' else ('llama-server',)
        found = []
        for root in roots:
            for p in [os.path.join(root, n) for n in names] + [os.path.join(root, 'build', 'bin', n) for n in names]:
                if os.path.isfile(p) and p not in found:
                    found.append(p)
                    break
        return found

    def _server_binary(self):
        found = self._server_binaries()
        return found[0] if found else None

    def _start_server(self):
        found = self._server_binaries()
        if not found:
            raise BackendError('llama.cpp is not installed. Add llama-server to Game/runtime/llama.cpp/.')
        last = None
        for binary in found:                                 # (a CUDA build that cannot start, e.g. an old driver: the next one)
            try:
                return self._start_one(binary)
            except BackendError as exc:
                last = exc
                self.runtime = None
        raise last

    def _start_one(self, binary):
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        # (no --n-gpu-layers: the server puts on the graphics card what fits there and runs the rest on the processor)
        args = [binary, '--model', self.model_path, '--host', '127.0.0.1', '--port', str(port), '--ctx-size', str(self.context),
                '--parallel', '1', '--threads', str(_threads()), '--jinja', '--reasoning-budget', '0', '--no-webui',
                '--cache-reuse', '256', '--slot-save-path', _slot_dir()]   # (her prompt and the earlier turns are not read in again)
        if os.name == 'nt':
            kwargs = {'creationflags': getattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS', 0) | getattr(subprocess, 'CREATE_NO_WINDOW', 0)}
        else:
            kwargs = {'preexec_fn': lambda: os.nice(10)}
        self.proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kwargs)
        self.base_url = f'http://127.0.0.1:{port}/v1'
        atexit.register(self.unload)                         # never leave the server running after the app
        end = time.monotonic() + LOAD_TIMEOUT_S
        while time.monotonic() < end:
            if self.proc.poll() is not None:
                raise BackendError('llama-server exited while starting (code %s); check its build and model format.' % self.proc.returncode)
            try:                                             # /health answers 503 while the model is still being read
                urllib.request.urlopen(f'http://127.0.0.1:{port}/health', timeout=2).close()
                self.loaded = True
                self.runtime = os.path.basename(os.path.dirname(binary))
                return self.status
            except OSError:
                time.sleep(0.2)
        self.unload()
        raise BackendError('llama-server did not become ready in time.')

    def stream_chat(self, messages, params):
        if self.model is not None:
            result = self.model.create_chat_completion(
                messages=messages, temperature=float(params.get('temperature', 0.7)),
                top_p=float(params.get('top_p', 0.9)),
                repeat_penalty=float(params.get('repetition_penalty', 1.08)),
                stop=params.get('stop') or None,
                max_tokens=int(params.get('max_tokens', 120)), stream=True)
            for item in result:
                piece = item.get('choices', [{}])[0].get('delta', {}).get('content')
                if piece:
                    yield piece
            return
        if self.base_url:
            from .openai_compat import stream_completion
            yield from stream_completion(self.base_url, '', messages, params, timeout=(10, 600), extra={
                'repeat_penalty': float(params.get('repetition_penalty', 1.08)), 'cache_prompt': True,
                'chat_template_kwargs': {'enable_thinking': False}})
            return
        raise BackendError('llama.cpp is not loaded.')

    def prime(self, messages):
        """Her fixed prompt in the server's slot before the first message, so the first reply only reads what is new (cache_prompt), like
        the Mac's primed KV cache. Read in once (on a 4-thread processor that is ~100 s) and saved to disk: the next launches load the file
        instead (the same model file, build and prompt only, by its name). Returns 'restored', 'read' or False."""
        if not self.loaded:
            return False
        name = self._slot_file(messages)
        if name and os.path.isfile(os.path.join(_slot_dir(), name)):
            if self._slot('restore', name):
                return 'restored'
        for _piece in self.stream_chat(messages, {'max_tokens': 1, 'temperature': 0.0}):
            pass
        if name and self._slot('save', name):
            for old in os.listdir(_slot_dir()):              # (one saved prompt per model is enough: an older persona's file goes)
                if old != name and old.startswith(name.split('-')[0] + '-'):
                    try:
                        os.remove(os.path.join(_slot_dir(), old))
                    except OSError:
                        pass
        return 'read'

    def _slot_file(self, messages):
        """'<model>-<prompt>.bin': which model file (path, size, date), which server build, which context size and which prompt."""
        if self.base_url is None:
            return None
        try:
            st = os.stat(self.model_path)
        except OSError:
            return None
        model = hashlib.sha256(('%s|%d|%d|%s|%d' % (os.path.abspath(self.model_path), st.st_size, int(st.st_mtime), self.runtime,
                                                   self.context)).encode('utf-8')).hexdigest()[:16]
        prompt = hashlib.sha256(json.dumps(messages, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()[:16]
        return '%s-%s.bin' % (model, prompt)

    def _slot(self, action, name):
        """Save or restore slot 0 to or from the file `name` (llama-server's /slots API). True when it worked."""
        root = self.base_url[:-3] if self.base_url.endswith('/v1') else self.base_url
        req = urllib.request.Request('%s/slots/0?action=%s' % (root, action), data=json.dumps({'filename': name}).encode('utf-8'),
                                     headers={'Content-Type': 'application/json'}, method='POST')
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                out = json.loads(r.read().decode('utf-8') or '{}')
            return bool(out.get('n_saved') or out.get('n_restored'))
        except (OSError, ValueError):
            return False

    def unload(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=1)
        self.proc = self.model = None
        self.base_url = None
        self.loaded = False

    @property
    def status(self):
        return {'loaded': self.loaded, 'error': self.error,
                'runtime': ('llama.cpp server (%s)' % ('CUDA' if getattr(self, 'runtime', '') == 'llama.cpp-cuda' else 'Vulkan/CPU'))
                if self.proc else 'llama-cpp-python'}

