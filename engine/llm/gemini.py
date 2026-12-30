"""Google Generative Language API streaming transport."""

import json

from .base import Backend, BackendError


class GeminiBackend(Backend):
    def __init__(self, api_key, model='gemini-2.0-flash', base_url='https://generativelanguage.googleapis.com'):
        super().__init__()
        self.api_key, self.model, self.base_url = api_key, model, base_url.rstrip('/')
        self.loaded = bool(api_key and model)

    def load(self):
        if not self.api_key:
            raise BackendError('Add a Google API key in Model settings.')
        self.loaded = True
        return self.status

    def stream_chat(self, messages, params):
        try:
            import requests
        except ImportError as exc:
            raise BackendError('HTTP APIs need the requests package.') from exc
        if not self.loaded:
            self.load()
        system = next((m['content'] for m in messages if m['role'] == 'system'), None)
        contents = [{'role': 'model' if m['role'] == 'assistant' else 'user',
                     'parts': [{'text': m['content']}]} for m in messages if m['role'] != 'system']
        body = {'contents': contents, 'generationConfig': {
            'temperature': float(params.get('temperature', 0.7)),
            'topP': float(params.get('top_p', 0.9)),
            'maxOutputTokens': int(params.get('max_tokens', 256))}}
        if system:
            body['systemInstruction'] = {'parts': [{'text': system}]}
        url = f'{self.base_url}/v1beta/models/{self.model}:streamGenerateContent'
        try:
            with requests.post(url, params={'alt': 'sse', 'key': self.api_key},
                               json=body, stream=True, timeout=(10, 90)) as response:
                if response.status_code >= 400:
                    raise BackendError(f'Gemini returned HTTP {response.status_code}.')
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
                    for candidate in event.get('candidates', []):
                        for part in candidate.get('content', {}).get('parts', []):
                            if part.get('text'):
                                yield part['text']
        except requests.RequestException as exc:
            raise BackendError(f'Gemini connection failed ({type(exc).__name__}).') from exc

