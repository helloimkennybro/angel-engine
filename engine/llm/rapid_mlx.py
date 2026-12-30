"""Rapid-MLX backend (optional, Mac): her brain served by `rapid-mlx serve` (pip install rapid-mlx), spoken to over its OpenAI-compatible API.

Measured 2026-12-30 on an M5 Air, Qwen3-8B-4bit, her real prompt (1039 tokens), one reply each (engine/llm/mlx.py = the in-process default):
                        first word, 1st message   first word, next message   writing speed
    in-process MLX      2.03 s                     0.22 s                     25.0-25.7 tokens/s
    Rapid-MLX 1.2.7     2.51 s                     0.22 s                     27.0 tokens/s
So it writes ~6% faster but starts later, and as a separate process it cannot apply the app's character filter (engine/llm/mlx.py
_script_mask) nor pause while her voice has the GPU (lecture mode's gate only stops reading). Not the default: chosen in data/llm.json
with "backend": "rapidmlx" when the package is installed."""
import atexit
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request

from .base import Backend, BackendError

LOAD_TIMEOUT_S = 300


class RapidMLXBackend(Backend):
    def __init__(self, model_path):
        super().__init__()
        self.model_path = model_path
        self.proc = self.base_url = None

    def _command(self):
        exe = shutil.which('rapid-mlx')
        if exe:
            return [exe]
        try:
            import importlib.util
            if importlib.util.find_spec('rapid_mlx'):
                return [sys.executable, '-m', 'rapid_mlx']
        except (ImportError, ValueError):
            pass
        raise BackendError('Rapid-MLX is not installed (pip install rapid-mlx).')

    def load(self):
        if not os.path.isdir(self.model_path):
            raise BackendError(f'MLX model folder is missing: {self.model_path}')
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        args = self._command() + ['serve', self.model_path, '--host', '127.0.0.1', '--port', str(port), '--max-num-seqs', '1',
                                  '--enable-prefix-cache', '--disable-model-downloads', '--yes']
        env = dict(os.environ, HF_HUB_OFFLINE='1')
        self.proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env,
                                     preexec_fn=lambda: os.nice(10))
        self.base_url = f'http://127.0.0.1:{port}/v1'
        atexit.register(self.unload)
        end = time.monotonic() + LOAD_TIMEOUT_S
        while time.monotonic() < end:
            if self.proc.poll() is not None:
                raise BackendError('rapid-mlx exited while starting (code %s).' % self.proc.returncode)
            try:                                         # /v1/models says "model loading" until the weights are in
                with urllib.request.urlopen(self.base_url + '/models', timeout=2) as r:
                    if b'"data"' in r.read():
                        self.loaded = True
                        return self.status
            except OSError:
                pass
            time.sleep(0.3)
        self.unload()
        raise BackendError('rapid-mlx did not become ready in time.')

    def stream_chat(self, messages, params):
        if not self.base_url:
            raise BackendError('Rapid-MLX is not loaded.')
        from .openai_compat import stream_completion
        yield from stream_completion(self.base_url, '', messages, dict(params, model=self.model_path), timeout=(10, 600), extra={
            'repetition_penalty': float(params.get('repetition_penalty', 1.08)),
            'chat_template_kwargs': {'enable_thinking': False}})

    def unload(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = self.base_url = None
        self.loaded = False

    @property
    def status(self):
        return {'loaded': self.loaded, 'error': self.error, 'runtime': 'Rapid-MLX server'}
