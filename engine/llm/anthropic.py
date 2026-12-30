"""Anthropic Messages API over requests and SSE."""

import json

from .base import Backend, BackendError


class AnthropicBackend(Backend):
    def __init__(self, api_key, model='claude-3-5-haiku-latest', base_url='https://api.anthropic.com'):
        super().__init__()
        self.api_key, self.model, self.base_url = api_key, model, base_url.rstrip('/')
        self.loaded = bool(api_key and model)

    def load(self):
        if not self.api_key:
            raise BackendError('Add an Anthropic API key in Model settings.')
        self.loaded = True
        return self.status

    def stream_chat(self, messages, params):
        try:
            import requests
        except ImportError as exc:
            raise BackendError('HTTP APIs need the requests package.') from exc
        if not self.loaded:
            self.load()
        system = '\n'.join(m['content'] for m in messages if m['role'] == 'system')
        body = {'model': self.model, 'max_tokens': int(params.get('max_tokens', 256)),
                'temperature': float(params.get('temperature', 0.7)),
                'top_p': float(params.get('top_p', 0.9)),
                'messages': [m for m in messages if m['role'] != 'system'], 'stream': True}
        if system:
            body['system'] = system
        headers = {'x-api-key': self.api_key, 'anthropic-version': '2023-06-01',
                   'content-type': 'application/json'}
        try:
            with requests.post(self.base_url + '/v1/messages', headers=headers, json=body,
                               stream=True, timeout=(10, 90)) as response:
                if response.status_code >= 400:
                    raise BackendError(f'Anthropic returned HTTP {response.status_code}.')
                response.encoding = 'utf-8'
                for raw in response.iter_lines(decode_unicode=True):
                    if not raw:
                        continue
                    line = raw.decode('utf-8', 'replace') if isinstance(raw, bytes) else raw
                    if not line.startswith('data:'):
                        continue
                    try:
                        event = json.loads(line[5:].strip())
                    except json.JSONDecodeError:
                        continue
                    if event.get('type') == 'content_block_delta':
                        text = event.get('delta', {}).get('text')
                        if text:
                            yield text
        except requests.RequestException as exc:
            raise BackendError(f'Anthropic connection failed ({type(exc).__name__}).') from exc

