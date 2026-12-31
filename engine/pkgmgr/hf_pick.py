"""Any Hugging Face model as a model pack: the first-run window (and Settings) let the user name a repo for her brain or her voice instead
of the default one. This turns "owner/name" (or its huggingface.co link, optionally ":file.gguf") into the same kind of entry as
engine/model_packs.json: every file at one pinned commit, with its size and checksum (sha256 for LFS files, git's blob id for the small
ones), so engine/pkgmgr/models.py downloads it with the same checks as the shipped packs. Stdlib only; one API call per lookup.

What a repo has to contain:
  brain, Mac:              MLX weights (*.safetensors + config.json): run by MLX
  brain, Windows / Linux:  an OpenVINO IR (openvino_model.xml/.bin, run by OpenVINO GenAI) or a .gguf (run by llama.cpp)
  voice:                   an Irodori-TTS checkpoint (model.safetensors + tokenizer/): her voice clips are cloned with it
"""
import json
import re
import urllib.parse
import urllib.request

from engine.pkgmgr import PackageError, assets

API = 'https://huggingface.co/api/models/%s/revision/%s?blobs=true'
GGUF_PREFERENCE = ('Q4_K_M', 'Q4_K_S', 'IQ4_XS', 'Q4_0', 'Q5_K_M', 'Q5_K_S', 'Q6_K', 'Q8_0')
SKIP = re.compile(r'(^|/)(\.gitattributes|.*\.(png|jpe?g|gif|webp|mp4|pdf|onnx(_data)?|h5|msgpack|ot|pt|pth|ckpt))$', re.I)
REPO = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$')


def parse(text):
    """'owner/name', 'owner/name:file.gguf', 'https://huggingface.co/owner/name[/blob/<rev>/file.gguf]' -> (repo, file or '')."""
    text = (text or '').strip().strip('"\'')
    if text.startswith(('http://', 'https://')):
        u = urllib.parse.urlparse(text)
        if u.netloc not in ('huggingface.co', 'www.huggingface.co'):
            raise PackageError('Only huggingface.co links work here.')
        bits = [urllib.parse.unquote(b) for b in u.path.strip('/').split('/')]
        if len(bits) < 2:
            raise PackageError('That link does not name a model (huggingface.co/<owner>/<name>).')
        repo, rest = '/'.join(bits[:2]), bits[2:]
        file = '/'.join(rest[2:]) if len(rest) >= 3 and rest[0] in ('blob', 'resolve', 'tree') else ''
    else:
        repo, _, file = text.partition(':')
    repo, file = repo.strip().strip('/'), file.strip().strip('/')
    if not REPO.match(repo) or '..' in repo:
        raise PackageError('Type a Hugging Face model as owner/name, e.g. Qwen/Qwen3-4B-GGUF.')
    if file and ('..' in file.split('/') or file.startswith('/')):
        raise PackageError('That file name is not allowed.')
    return repo, file


def _lookup(repo, timeout=20):
    url = API % (urllib.parse.quote(repo, safe='/'), 'main')
    req = urllib.request.Request(url, headers={'User-Agent': assets.UA, 'Accept': 'application/json'})
    try:
        with assets._opener().open(req, timeout=timeout) as r:
            return json.loads(r.read().decode('utf-8'))
    except urllib.error.HTTPError as err:
        if err.code in (401, 403):
            raise PackageError('%s is private or gated (it needs an account): pick another, or use Settings > Model with a token.' % repo)
        if err.code == 404:
            raise PackageError('Hugging Face has no model called %s.' % repo)
        raise PackageError('Hugging Face answered HTTP %d for %s.' % (err.code, repo))
    except (urllib.error.URLError, OSError, ValueError) as err:
        raise PackageError('Could not reach Hugging Face: %s' % getattr(err, 'reason', err))


def _entry(repo, sha, s):
    path = s['rfilename']
    lfs = s.get('lfs') or {}
    f = {'path': path, 'url': 'https://huggingface.co/%s/resolve/%s/%s' % (repo, sha, urllib.parse.quote(path)),
         'size': int(lfs.get('size') or s.get('size') or 0)}
    if lfs.get('sha256'):
        f['sha256'] = lfs['sha256']
    elif s.get('blobId'):
        f['gitsha1'] = s['blobId']
    else:
        raise PackageError('Hugging Face gave no checksum for %s.' % path)
    return f


def _gguf(names, wanted):
    """The .gguf to run: the one asked for, else the usual 4-bit (Q4_K_M first); a split model brings all its parts."""
    ggufs = [n for n in names if n.lower().endswith('.gguf') and 'mmproj' not in n.lower()]
    if wanted:
        if wanted not in ggufs:
            raise PackageError('%s is not a .gguf in that repo.' % wanted)
        pick = wanted
    else:
        if not ggufs:
            return []
        rank = lambda n: next((i for i, q in enumerate(GGUF_PREFERENCE) if q.lower() in n.lower()), len(GGUF_PREFERENCE))
        pick = min(ggufs, key=lambda n: (rank(n), len(n)))
    m = re.match(r'(.*)-\d{5}-of-(\d{5})\.gguf$', pick)
    if m:
        return sorted(n for n in ggufs if n.startswith(m.group(1) + '-') and n.endswith('-of-%s.gguf' % m.group(2)))
    return [pick]


def resolve(text, part, system, ram_gb=0):
    """A pack dict for `part` ('brain' | 'voice') from what the user typed, for this computer (`system` as models.here()). Raises
    PackageError with a sentence the window can show."""
    repo, wanted = parse(text)
    info = _lookup(repo)
    if info.get('private') or info.get('gated') not in (None, False):
        raise PackageError('%s is gated (it needs an account and accepting its terms): pick another model.' % repo)
    sha = info.get('sha')
    if not sha or not re.match(r'^[0-9a-f]{40}$', sha):
        raise PackageError('Hugging Face gave no version for %s.' % repo)
    sib = {s['rfilename']: s for s in info.get('siblings') or [] if s.get('rfilename')}
    names = sorted(sib)
    root = [n for n in names if '/' not in n and not SKIP.search(n)]
    pack = {'id': 'custom-' + part, 'part': part, 'root': 'llm' if part == 'brain' else 'engine', 'page': 'https://huggingface.co/' + repo,
            'license': ((info.get('cardData') or {}).get('license') or 'see its page'), 'platforms': [system], 'revision': sha,
            'custom': True}
    if isinstance(pack['license'], list):
        pack['license'] = ', '.join(map(str, pack['license']))
    name = repo.split('/', 1)[1]
    if part == 'voice':
        if 'model.safetensors' not in sib or 'tokenizer/tokenizer_config.json' not in sib:
            if any(n.lower().endswith('.gguf') for n in names):
                raise PackageError('%s is a .gguf voice: here a voice is picked as an Irodori-TTS checkpoint (model.safetensors + '
                                   'tokenizer/). Her own voice model in other sizes is under Quality.' % repo)
            raise PackageError('%s is not an Irodori-TTS voice model (it needs model.safetensors and tokenizer/).' % repo)
        keep = ['model.safetensors'] + [n for n in names if n.startswith('tokenizer/')] + [n for n in ('config.json', 'README.md') if n in sib]
        pack.update(label='Her voice (%s)' % name, folder='voice-models/' + repo.replace('/', '--'))
    else:
        pc = system != 'macos-arm64'
        gguf = _gguf(names, wanted)
        if pc and 'openvino_model.xml' in sib and not wanted:
            keep = [n for n in root if not n.lower().endswith('.gguf')]
            pack['backend'] = 'openvino'
        elif pc and gguf:
            keep = gguf
            pack['backend'], pack['gguf_file'] = 'llamacpp', gguf[0]
        elif not pc and any(n.endswith('.safetensors') for n in root) and 'config.json' in sib:
            keep = [n for n in root if not n.lower().endswith(('.gguf', '.bin'))]
            pack['backend'] = 'mlx'
        elif pc:
            raise PackageError('On this PC her brain needs a .gguf (llama.cpp) or an OpenVINO model (openvino_model.xml) - %s has neither.' % repo)
        elif gguf:
            raise PackageError('%s is a .gguf model; on a Mac her brain runs MLX models: try the mlx-community version.' % repo)
        else:
            raise PackageError('%s has no MLX weights (*.safetensors + config.json).' % repo)
        pack.update(label='Her brain (%s)' % name, folder='repos/' + repo.replace('/', '--'))
    pack['files'] = [_entry(repo, sha, sib[n]) for n in keep]
    total = sum(f['size'] for f in pack['files'])
    pack['bytes'] = total
    if part == 'brain' and ram_gb and total > ram_gb * 0.6 * 1e9:
        pack['warn'] = 'Big for this computer (%.1f GB of weights, %.0f GB of memory): she may be slow.' % (total / 1e9, ram_gb)
    return pack
