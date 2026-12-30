"""Low-impact local tests for LLM API transports and catalog metadata."""

import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))

import requests

from engine.llm.catalog import models
from engine.llm.config import SECRETS_PATH, save_secrets
from engine.llm.anthropic import AnthropicBackend
from engine.llm.gemini import GeminiBackend
from engine.llm.openai_compat import OpenAICompatBackend
from engine.llm.platform import detect, summary
from engine.app.ui import TAG, strip_tags
from engine import pack


received = []


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_POST(self):
        size = int(self.headers.get('Content-Length', '0'))
        body = json.loads(self.rfile.read(size))
        received.append((self.path, body, dict(self.headers)))
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.end_headers()
        if self.path.startswith('/v1/chat/completions'):
            frames = [
                'data: {"choices":[{"delta":{"content":"[happy 0.6]"}}]}\n\n',
                'data: {"choices":[{"delta":{"content":"こんにちは。"}}]}\n\n',
                'data: [DONE]\n\n',
            ]
        elif self.path == '/v1/messages':
            frames = [
                'event: content_block_delta\n'
                'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"[happy 0.6]"}}\n\n',
                'event: content_block_delta\n'
                'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"こんにちは。"}}\n\n',
            ]
        else:
            frames = [
                'data: {"candidates":[{"content":{"parts":[{"text":"[happy 0.6]"}]}}]}\n\n',
                'data: {"candidates":[{"content":{"parts":[{"text":"こんにちは。"}]}}]}\n\n',
            ]
        for frame in frames:
            self.wfile.write(frame.encode('utf-8'))
            self.wfile.flush()


def check(condition, message):
    if not condition:
        raise AssertionError(message)
    print('PASS', message)


def run():
    info = detect()
    print('Platform:', summary(info))
    print(f"RAM model budget: {info['model_budget_gb']:.1f} GB; recommend {info['recommended_model_size']}")

    catalog = models()
    for entry in catalog:
        response = requests.get('https://huggingface.co/api/models/' + entry['repo_id'], timeout=8)
        check(response.status_code == 200, 'HF repo verified: ' + entry['repo_id'])

    cue = TAG.match('[happy 0.6]こんにちは。')
    valid_emotions = pack.current().cfg.get('expression', {}).get('EMOTIONS', {})
    check(cue is not None and cue.group(1) in valid_emotions
          and 0.0 <= float(cue.group(2)) <= 1.0
          and strip_tags('[happy 0.6]こんにちは。') == 'こんにちは。',
          'emotion tag matches this character expression config')

    save_secrets({})
    mode = Path(SECRETS_PATH).stat().st_mode & 0o777
    check(mode == 0o600, f'secrets file mode is {mode:04o}')

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f'http://127.0.0.1:{server.server_port}'
    try:
        messages = [{'role': 'system', 'content': 'Be brief.'},
                    {'role': 'user', 'content': 'Say hello.'}]
        openai = OpenAICompatBackend(base + '/v1', 'fake-key', 'fake-model')
        result = ''.join(openai.stream_chat(messages, {'temperature': 0.2, 'max_tokens': 12}))
        check(result == '[happy 0.6]こんにちは。',
              f'OpenAI-compatible SSE and request payload (received {result!r})')
        path, body, headers = received[-1]
        check(urlparse(path).path == '/v1/chat/completions' and body['model'] == 'fake-model'
              and body['max_tokens'] == 12 and headers['Authorization'] == 'Bearer fake-key',
              'OpenAI-compatible URL, parameters, and authorization')

        anthropic = AnthropicBackend('fake-key', 'fake-claude', base)
        result = ''.join(anthropic.stream_chat(messages, {'temperature': 0.3, 'max_tokens': 9}))
        check(result == '[happy 0.6]こんにちは。', 'Anthropic Messages SSE and request payload')
        path, body, headers = received[-1]
        check(urlparse(path).path == '/v1/messages' and body['system'] == 'Be brief.'
              and body['max_tokens'] == 9 and headers['x-api-key'] == 'fake-key',
              'Anthropic system message and headers')

        gemini = GeminiBackend('fake-key', 'fake-gemini', base)
        result = ''.join(gemini.stream_chat(messages, {'temperature': 0.4, 'max_tokens': 7}))
        check(result == '[happy 0.6]こんにちは。', 'Gemini streaming SSE and request payload')
        path, body, _headers = received[-1]
        check(urlparse(path).path == '/v1beta/models/fake-gemini:streamGenerateContent'
              and body['systemInstruction']['parts'][0]['text'] == 'Be brief.'
              and body['generationConfig']['maxOutputTokens'] == 7,
              'Gemini request mapping')
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=1)


if __name__ == '__main__':
    run()
