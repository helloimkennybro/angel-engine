"""Write engine/model_packs.json: every model file a fresh install downloads, pinned to one exact version with its size and sha256.

    python3 tools/make_model_packs.py            (needs the network; downloads only the small text files, to hash them)

Large files are not downloaded: Hugging Face publishes their sha256. The app (engine/pkgmgr/models.py) fetches them from their authors'
own pages; this project hosts none of them. Stdlib only."""
import concurrent.futures
import hashlib
import json
import os
import urllib.request

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
HF = 'https://huggingface.co'
MAC, WIN, LINUX = 'macos-arm64', 'windows', 'linux'
ALL = [MAC, WIN, LINUX]
TOKENIZER = ['added_tokens.json', 'config.json', 'merges.txt', 'special_tokens_map.json', 'tokenizer.json', 'tokenizer_config.json', 'vocab.json']
QWEN_MLX = TOKENIZER + ['model.safetensors', 'model.safetensors.index.json']
OV = TOKENIZER + ['chat_template.jinja', 'generation_config.json', 'openvino_config.json', 'openvino_model.xml', 'openvino_model.bin',
                  'openvino_tokenizer.xml', 'openvino_tokenizer.bin', 'openvino_detokenizer.xml', 'openvino_detokenizer.bin']
GPU = ['cuda', 'gpu']                     # a PC with a graphics card: llama.cpp (CUDA build on NVIDIA in the GPU version, else Vulkan)
CPU = ['cpu']                             # a PC without one: OpenVINO GenAI on the processor (int4, its own fast CPU kernels)
# Same torch as requirements.txt, CUDA builds. CUDA 13.0 (smaller) needs NVIDIA driver 580 or newer; older drivers get the CUDA 12.6 one.
TORCH_CUDA = [('gpu-voice', 'https://download.pytorch.org/whl/cu130/torch-2.12.1%2Bcu130-cp312-cp312-win_amd64.whl',
               '52c5da6a0898d5d3473c02bd304b7a3bc0b72e351c6f3bfa0783e45ef9f4cd61', 1926431198, [580, 0]),
              ('gpu-voice-cu126', 'https://download.pytorch.org/whl/cu126/torch-2.12.1%2Bcu126-cp312-cp312-win_amd64.whl',
               '71ee0eca3bde3a4067dfbc28c705b914d0773edd29ac4a634ad5e7a07f336aa1', 2620768231, [528, 580])]

# (id, part, label, root, folder, repo, revision, files, platforms, licence, (min GB of memory, max GB) or None[, extra keys])
PACKS = [
    ('voice', 'voice', 'Her voice', 'engine', 'Irodori-TTS-v4.1-Small-MF', 'Aratako/Irodori-TTS-v4.1-Small-MF',
     'ccc78f5d480b6e51b69b2d5042a14c4da04fea6e', ['model.safetensors', 'tokenizer/tokenizer.json', 'tokenizer/tokenizer_config.json', 'README.md'], ALL, 'MIT', None),
    ('voice-codec', 'voice', 'Her voice', 'engine', 'Semantic-DACVAE-Japanese-32dim', 'Aratako/Semantic-DACVAE-Japanese-32dim',
     '2ad9673b0a5e8c81a387e50fe5a83b5d9af97444', ['weights.pth', 'README.md'], ALL, 'MIT', None),
    ('voice-check', 'voice', 'Her voice', 'engine', 'asr/kotoba-whisper-v2.0', 'kotoba-tech/kotoba-whisper-v2.0',
     '7eb575277d18909a4af8a24e3ae8cce2e99794ae',
     ['model.safetensors', 'added_tokens.json', 'config.json', 'generation_config.json', 'merges.txt', 'normalizer.json', 'preprocessor_config.json',
      'special_tokens_map.json', 'tokenizer.json', 'tokenizer_config.json', 'vocab.json'], ALL, 'Apache-2.0', None),
    ('brain-mac', 'brain', 'Her brain (Qwen3 8B)', 'llm', 'repos/mlx-community--Qwen3-8B-4bit', 'mlx-community/Qwen3-8B-4bit',
     '545dc4251c05440727734bcd94334791f6ab0192', QWEN_MLX, [MAC], 'Apache-2.0', (12, 0)),
    ('brain-mac-small', 'brain', 'Her brain (Qwen3 4B, for less memory)', 'llm', 'repos/mlx-community--Qwen3-4B-4bit', 'mlx-community/Qwen3-4B-4bit',
     '4dcb3d101c2a062e5c1d4bb173588c54ea6c4d25', QWEN_MLX, [MAC], 'Apache-2.0', (0, 12)),
    ('brain-pc', 'brain', 'Her brain (Qwen3 8B)', 'llm', 'repos/Qwen--Qwen3-8B-GGUF', 'Qwen/Qwen3-8B-GGUF',
     '7c41481f57cb95916b40956ab2f0b139b296d974', ['Qwen3-8B-Q4_K_M.gguf'], [WIN, LINUX], 'Apache-2.0', (12, 0), {'accel': GPU}),
    ('brain-pc-small', 'brain', 'Her brain (Qwen3 4B, for less memory)', 'llm', 'repos/Qwen--Qwen3-4B-GGUF', 'Qwen/Qwen3-4B-GGUF',
     'bc640142c66e1fdd12af0bd68f40445458f3869b', ['Qwen3-4B-Q4_K_M.gguf'], [WIN, LINUX], 'Apache-2.0', (0, 12), {'accel': GPU}),
    ('brain-pc-cpu', 'brain', 'Her brain (Qwen3 8B, OpenVINO)', 'llm', 'repos/OpenVINO--Qwen3-8B-int4-ov', 'OpenVINO/Qwen3-8B-int4-ov',
     '5c47abf4b8e12ebe8e99745bb0c1ec17e0c0abcc', OV, [WIN, LINUX], 'Apache-2.0', (12, 0), {'accel': CPU, 'backend': 'openvino'}),
    ('brain-pc-cpu-small', 'brain', 'Her brain (Qwen3 4B, OpenVINO, for less memory)', 'llm', 'repos/OpenVINO--Qwen3-4B-int4-ov',
     'OpenVINO/Qwen3-4B-int4-ov', 'b467368d16b75df14055562fe927ae8e1f15f7ef', OV, [WIN, LINUX], 'Apache-2.0', (0, 12),
     {'accel': CPU, 'backend': 'openvino'}),
    ('subtitles', 'subtitles', 'English subtitles', 'engine', 'translate/opus-mt-ja-en', 'Helsinki-NLP/opus-mt-ja-en',
     'f274100e09b7bea805e51cb807452c2e51366f6a',
     ['pytorch_model.bin', 'config.json', 'generation_config.json', 'source.spm', 'target.spm', 'tokenizer_config.json', 'vocab.json'], ALL, 'Apache-2.0', None),
    ('subtitles-mac', 'subtitles', 'English subtitles', 'engine', 'translate/lfm2-350m-enjp-mt-mlx8', 'mlx-community/LFM2-350M-ENJP-MT-8bit',
     'd5802f006e9d235f57a99b5a554d32179ca65b07',
     ['model.safetensors', 'model.safetensors.index.json', 'chat_template.jinja', 'config.json', 'generation_config.json', 'special_tokens_map.json',
      'tokenizer.json', 'tokenizer_config.json', 'README.md'], [MAC], 'LFM Open License v1.0', None),
]


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'AngelEngine-Build/1'}), timeout=60) as r:
        return r.read()


def torch_cuda():
    """The GPU version's extra: torch's CUDA build for her voice, from PyTorch's own server (its sha256 is in their index)."""
    return [{'id': pid, 'part': 'gpu', 'label': 'Her voice on the graphics card (CUDA)', 'root': 'engine', 'folder': 'runtime',
             'page': 'https://pytorch.org', 'license': 'BSD-3-Clause (PyTorch), NVIDIA CUDA EULA', 'platforms': [WIN], 'accel': ['cuda'],
             'build': 'gpu', 'driver': driver, 'unpack': 'torch-cuda',
             'files': [{'path': url.rsplit('/', 1)[1].replace('%2B', '+'), 'url': url, 'size': size, 'sha256': sha}]}
            for pid, url, sha, size, driver in TORCH_CUDA]


def one(pack):
    pid, part, label, root, folder, repo, rev, names, platforms, licence, ram = pack[:11]
    extra = pack[11] if len(pack) > 11 else {}
    listed = {s['rfilename']: s for s in json.loads(get('%s/api/models/%s/revision/%s?blobs=true' % (HF, repo, rev)))['siblings']}
    files = []
    for name in names:
        info, url = listed[name], '%s/%s/resolve/%s/%s' % (HF, repo, rev, name)
        sha = (info.get('lfs') or {}).get('sha256')
        if not sha:
            data = get(url)
            assert len(data) == info['size'], name
            sha = hashlib.sha256(data).hexdigest()
        files.append({'path': name, 'url': url, 'size': info['size'], 'sha256': sha})
    out = {'id': pid, 'part': part, 'label': label, 'root': root, 'folder': folder, 'page': '%s/%s' % (HF, repo), 'license': licence,
           'platforms': platforms, 'files': files}
    if ram:
        out['ram_gb'] = list(ram)
    out.update(extra)
    return out


if __name__ == '__main__':
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        packs = list(pool.map(one, PACKS)) + torch_cuda()
    with open(os.path.join(ROOT, 'engine', 'model_packs.json'), 'w', encoding='utf-8') as f:
        json.dump({'version': 1, 'packs': packs}, f, indent=1)
        f.write('\n')
    for p in packs:
        print('%-16s %-10s %6.2f GB  %d files' % (p['id'], p['part'], sum(x['size'] for x in p['files']) / 1e9, len(p['files'])))
