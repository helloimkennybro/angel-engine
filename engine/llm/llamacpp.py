"""GGUF backend using llama-cpp-python or a bundled llama-server executable."""

import atexit
import os
import socket
import subprocess
import time
import urllib.request

from .base import Backend, BackendError


LOAD_TIMEOUT_S = 300                      # a 5 GB model from a slow disk takes minutes the first time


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

    def _server_binary(self):
        root = self.server_dir or os.path.abspath(
            os.path.join(os.path.dirname(__file__), '..', '..', 'runtime', 'llama.cpp'))
        names = ('llama-server.exe', 'llama-server') if os.name == 'nt' else ('llama-server',)
        candidates = [os.path.join(root, name) for name in names]
        candidates += [os.path.join(root, 'build', 'bin', name) for name in names]
        return next((p for p in candidates if os.path.isfile(p)), None)

    def _start_server(self):
        binary = self._server_binary()
        if not binary:
            raise BackendError('llama.cpp is not installed. Add llama-server to Game/runtime/llama.cpp/.')
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        # (no --n-gpu-layers: the server puts on the graphics card what fits there and runs the rest on the processor)
        args = [binary, '--model', self.model_path, '--host', '127.0.0.1', '--port', str(port), '--ctx-size', str(self.context),
                '--parallel', '1', '--threads', str(max(2, (os.cpu_count() or 4) // 2)), '--jinja', '--reasoning-budget', '0', '--no-webui']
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
                'runtime': 'llama.cpp server' if self.proc else 'llama-cpp-python'}

