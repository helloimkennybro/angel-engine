"""OpenAI-compatible HTTP and Server-Sent Events transport."""

import json

from .base import Backend, BackendError


def _url(base_url):
    base = base_url.rstrip('/')
    return base if base.endswith('/chat/completions') else base + '/chat/completions'


def _sse_data(response):
    for raw in response.iter_lines(decode_unicode=True):
        if not raw:
            continue
        line = raw.decode('utf-8', 'replace') if isinstance(raw, bytes) else raw
        if not line.startswith('data:'):
            continue
        data = line[5:].strip()
        if data == '[DONE]':
            break
        try:
            yield json.loads(data)
        except json.JSONDecodeError:
            continue


def stream_completion(base_url, api_key, messages, params, timeout=(10, 90), extra=None):
    try:
        import requests
    except ImportError as exc:
        raise BackendError('HTTP APIs need the requests package.') from exc
    headers = {'Content-Type': 'application/json'}
    if api_key:
        headers['Authorization'] = f'Bearer {api_key}'
    body = {'model': params.get('model', ''), 'messages': messages, 'stream': True,
            'temperature': float(params.get('temperature', 0.7)),
            'top_p': float(params.get('top_p', 0.9)),
            'stop': params.get('stop') or None,
            'max_tokens': int(params.get('max_tokens', 120)), **(extra or {})}
    try:
        with requests.post(_url(base_url), headers=headers, json=body, stream=True,
                           timeout=timeout) as response:
            if response.status_code >= 400:
                raise BackendError(f'API returned HTTP {response.status_code}.')
            response.encoding = 'utf-8'
            for item in _sse_data(response):
                choices = item.get('choices', [])
                if choices:
                    delta = choices[0].get('delta', {})
                    piece = delta.get('content')
                    if isinstance(piece, str) and piece:
                        yield piece
    except requests.RequestException as exc:
        raise BackendError(f'API connection failed ({type(exc).__name__}).') from exc


class OpenAICompatBackend(Backend):
    def __init__(self, base_url, api_key='', model=''):
        super().__init__()
        self.base_url, self.api_key, self.model = base_url, api_key, model
        self.loaded = bool(base_url and model)

    def load(self):
        if not self.base_url or not self.model:
            raise BackendError('Set an API base URL and model name first.')
        self.loaded = True
        return self.status

    def stream_chat(self, messages, params):
        if not self.loaded:
            self.load()
        yield from stream_completion(self.base_url, self.api_key, messages,
                                     dict(params, model=self.model))


