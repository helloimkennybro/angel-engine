"""Model downloader: the AI models a fresh install needs (her voice, her brain, the subtitle translator).

engine/model_packs.json (made by tools/make_model_packs.py) lists every file with its address at one pinned version, its size and
its sha256. This picks the packs for this computer and downloads what is missing, with the same checks as a character's files
(engine/pkgmgr/assets.py): https only, resumable, and a file is only moved into place when it is complete and its sha256 matches.
So a file that is there is a file that was checked, and looking at what is missing costs nothing. Stdlib only."""
import json
import os
import platform
import shutil
import sys
import urllib.parse

from engine import paths
from engine.pkgmgr import Cancelled, PackageError, assets, fmt_size

LIST = os.path.join(paths.ENGINE, 'model_packs.json')
CHOICES = os.path.join(paths.DATA, 'models.json')    # the user's own picks: which parts, and any Hugging Face model instead of a default
PARTS = ('voice', 'brain', 'subtitles', 'gpu')
SPARE_BYTES = 1 << 30                    # leave this much of the disk free
BUILD = os.environ.get('ANGEL_BUILD', 'cpu' if sys.platform != 'darwin' else 'mac')   # which Windows version this is (its launcher sets it)


def here():
    """This computer's name in the list's "platforms"."""
    if sys.platform == 'darwin':
        return 'macos-arm64' if platform.machine() == 'arm64' else 'macos-x86_64'
    return 'windows' if sys.platform == 'win32' else 'linux'


def accel():
    """What runs her brain here: 'metal' (Apple silicon), 'cuda' (an NVIDIA card), 'gpu' (another graphics card: Vulkan) or 'cpu'.
    ANGEL_ACCEL overrides it (tests, and a user whose card misbehaves)."""
    forced = os.environ.get('ANGEL_ACCEL', '').strip().lower()
    if forced in ('metal', 'cuda', 'gpu', 'cpu'):
        return forced
    if sys.platform == 'darwin':
        return 'metal' if platform.machine() == 'arm64' else 'cpu'
    from engine.llm import platform as hw
    return hw.accel()


def choices():
    """{'wanted': {part: bool}, 'custom': {part: pack}} from data/models.json ({} when there is none)."""
    try:
        with open(CHOICES, encoding='utf-8') as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_choices(**values):
    from engine.safe_io import write_text
    d = choices()
    d.update(values)
    write_text(CHOICES, json.dumps(d, indent=1, ensure_ascii=False))
    return d


def wanted(part):
    """Does the user want this part on this computer? Every part is, until they say otherwise (the first-run window, Settings)."""
    w = choices().get('wanted') or {}
    return bool(w.get(part, True))


def set_wanted(part, on):
    w = dict(choices().get('wanted') or {})
    w[part] = bool(on)
    save_choices(wanted=w)


def set_custom(part, pack):
    """Use this pack (hf_pick.resolve) for `part` instead of the default one; None goes back to the default. The brain's choice is also
    what the app loads (data/llm.json)."""
    c = dict(choices().get('custom') or {})
    if pack:
        c[part] = pack
    else:
        c.pop(part, None)
    save_choices(custom=c)
    if part == 'brain':
        brain = default_brain()
        if brain:
            from engine.llm.config import load_config, save_config
            cfg = load_config()
            cfg.update(provider='local', local_path='', **brain)
            save_config(cfg)


def quality(pack_id):
    """The file the user picked for a pack listed at several precisions (her voice: F16 ... Q4_K), or '' for its default."""
    return str((choices().get('quality') or {}).get(pack_id) or '')


def set_quality(pack_id, path):
    """Pick one of a pack's precisions ('' or its default: back to the default). Her brain's pick is also what the app loads
    (data/llm.json), unless the user chose another model or an API for it."""
    q = dict(choices().get('quality') or {})
    if path:
        q[pack_id] = path
    else:
        q.pop(pack_id, None)
    save_choices(quality=q)
    brain = next((p for p in packs() if p['id'] == pack_id and p['part'] == 'brain'), None)
    if brain is not None:
        from engine.llm.config import load_config, save_config
        cfg, new = load_config(), default_brain()
        base = brain.get('base_page', brain['page'])       # (a precision without a page of its own is in the pack's repository)
        repos = {_key_page(dict(v, page=v.get('page') or base)) for v in brain.get('variants') or ()}
        if new and cfg.get('provider', 'local') == 'local' and not cfg.get('local_path') and cfg.get('repo_id') in repos:
            cfg.update(provider='local', local_path='', **new)
            save_config(cfg)


def _key(v):
    """What identifies a precision in the user's choices: its 'key', else its one file's path (her voice's GGUF files)."""
    return v['key'] if 'key' in v else v['file']['path']


def _files(v, p):
    """A precision's files: its own, or (a way of running the same files, like int8) its pack's."""
    return v.get('files') or ([v['file']] if 'file' in v else p['files'])


def _here_variants(p, system=None, ram_gb=None):
    """The precisions that run on this computer: its system (speech.cpp's 6 and 4-bit voice: Windows), its hardware (int8 voice: on a
    processor only, not an NVIDIA card) and its memory (the full 16-bit brain needs 24 GB)."""
    system = system or here()
    vs = [v for v in p.get('variants') or [] if system in v.get('platforms', [system])]
    if any(v.get('accel') for v in vs):
        kind = accel()
        vs = [v for v in vs if not v.get('accel') or kind in v['accel']]
    if any(v.get('ram_gb') for v in vs):
        if ram_gb is None:
            from engine.llm.platform import total_ram_gb
            ram_gb = total_ram_gb() or 16.0
        vs = [v for v in vs if ram_gb >= (v.get('ram_gb') or 0)]
    return vs


def _default(vs):
    """A pack's default precision: the one marked so, else its first."""
    return next((v for v in vs if v.get('default')), vs[0])


def _picked(p, system=None, ram_gb=None):
    """The precision the user picked for a pack, of those that run here (an unknown or gone pick: its default), or None."""
    vs = _here_variants(p, system, ram_gb)
    if not vs:
        return None
    picked = quality(p['id'])
    return next((v for v in vs if _key(v) == picked), None) or _default(vs)


def _key_page(v):
    return str(v.get('page') or '').split('huggingface.co/', 1)[-1]


def _variant(p, system=None, ram_gb=None):
    """The pack as the precision the user picked (an unknown pick counts as the first, the default): its files, and its own folder
    and page when it is another repository (her brain's MLX 4/6/8-bit)."""
    vs = _here_variants(p, system, ram_gb)
    if len(vs) < 2:                                  # (one left on this hardware: no choice to show)
        return p
    v = _picked(p, system, ram_gb)
    out = dict(p, files=_files(v, p), quality=v['label'], folder=v.get('folder', p['folder']), page=v.get('page', p['page']),
               variants=vs, runtime=v.get('runtime', ''), base_page=p['page'])
    if v.get('engine'):                              # (a precision another engine runs: speech.cpp's 6 and 4-bit voice on Windows)
        out['engine'] = v['engine']
    return out


def qualities(part='voice'):
    """[{'path', 'label', 'size', 'here', 'picked'}] for this computer's pack of `part` that comes at several precisions, or []
    (none listed here, or the user picked their own model)."""
    main = next((p for p in packs() if p['part'] == part and p.get('quality') and not p.get('custom')), None)
    if main is None:
        return []
    out = []
    first = _default(main['variants'])
    for v in main['variants']:
        root = folder(dict(main, folder=v.get('folder', main['folder'])))
        fs = _files(v, main)
        out.append({'pack': main['id'], 'path': _key(v), 'label': v['label'], 'size': sum(f['size'] for f in fs),
                    'picked': v['label'] == main['quality'], 'runtime': v.get('runtime', ''), 'default': v is first,
                    'engine': v.get('engine', ''),
                    'here': all(os.path.isfile(os.path.join(root, *f['path'].split('/'))) for f in fs)})
    return out


def next_quality(part='voice'):
    """Switch `part` to its next precision (after the last, back to the first); returns the new one's label, or '' if it has none."""
    qs = qualities(part)
    if not qs:
        return ''
    i = next((k for k, q in enumerate(qs) if q['picked']), 0)
    q = qs[(i + 1) % len(qs)]
    set_quality(q['pack'], '' if q['default'] else q['path'])
    return q['label']


def runtime(part='voice'):
    """How the picked precision runs when it is a way of running the same files rather than other files ('int8': her voice quantized
    on a processor), or ''."""
    return next((p.get('runtime', '') for p in packs() if p['part'] == part and p.get('quality')), '')


def voice_model_file():
    """Her voice checkpoint: the default Irodori-TTS, or the Hugging Face one the user picked."""
    for p in packs():
        if p['id'] in ('voice', 'custom-voice'):
            return os.path.join(folder(p), 'model.safetensors')
    return os.path.join(paths.MODELS, 'Irodori-TTS-v4.1-Small-MF', 'model.safetensors')


def voice_engine():
    """'speechcpp' (her default voice on the Mac) or 'torch' (Windows and Linux, or a voice the user picked from Hugging Face)."""
    return 'speechcpp' if any(p['part'] == 'voice' and p.get('engine') == 'speechcpp' and p.get('quality') for p in packs()) \
        or any(p['id'] == 'voice-gguf' for p in packs()) else 'torch'


def voice_files():
    """The files her voice cannot start without, for the engine it runs on here."""
    if voice_engine() == 'torch':
        return [voice_model_file(), os.path.join(paths.MODELS, 'Semantic-DACVAE-Japanese-32dim', 'weights.pth')]
    gguf = next((os.path.join(folder(p), p['files'][0]['path']) for p in packs()
                 if p['id'] == 'voice-gguf' or (p['id'] == 'voice' and p.get('engine') == 'speechcpp')),
                os.path.join(paths.MODELS, 'Irodori-TTS-v4.1-Small-MF-GGUF', 'Irodori-TTS-866M-MF-v4.1-F16.gguf'))
    if not os.path.isfile(gguf):                     # the picked precision is not downloaded (yet): one that is here keeps her talking
        here = [q for q in qualities('voice') if q['here']]
        if here:
            gguf = os.path.join(os.path.dirname(gguf), here[0]['path'])
    return [gguf, speech_exe() or os.path.join(paths.MODELS, 'speech.cpp-0.20.3', 'bin', 'READY')]


def speech_exe():
    """speech.cpp's program as unpacked here (its zip may hold it in a subfolder), or ''."""
    base = os.path.join(paths.MODELS, 'speech.cpp-0.20.3', 'bin')
    if not os.path.isfile(os.path.join(base, 'READY')):
        return ''
    name = 'speech.exe' if os.name == 'nt' else 'speech'
    for root, _dirs, files in os.walk(base):
        if name in files:
            return os.path.join(root, name)
    return ''


def gpu_runtime_dir():
    """Where the CUDA build of torch for her voice is unpacked (the GPU version, on a PC with an NVIDIA card), or '' when it is not."""
    d = os.path.join(paths.MODELS, 'runtime', 'torch-cuda')
    return d if os.path.isfile(os.path.join(d, 'READY')) else ''


def folder(pack):
    base = paths.MODELS if pack['root'] == 'engine' else paths.LLM_MODELS
    return os.path.join(base, *pack['folder'].split('/'))


def packs(system=None, ram_gb=None):
    """The packs this computer uses."""
    system = system or here()
    if ram_gb is None:
        from engine.llm.platform import total_ram_gb
        ram_gb = total_ram_gb()
    ram_gb = ram_gb or 16.0                      # (unknown: the normal size)
    with open(LIST, encoding='utf-8') as f:
        listed = json.load(f)['packs']
    custom = (choices().get('custom') or {})
    own_voice = isinstance(custom.get('voice'), dict) and system in custom['voice'].get('platforms', ()) and custom['voice'].get('files')
    # her voice: speech.cpp where it is the default (the Mac) or where the user picked one of its precisions (6 and 4-bit on Windows),
    # else the PyTorch runtime, which also runs a voice the user picked from Hugging Face (speech.cpp reads only its own GGUF)
    torch_voice = next((p for p in listed if p['id'] == 'voice' and system in p['platforms']), None)
    picked = _picked(torch_voice, system, ram_gb) if torch_voice and torch_voice.get('variants') else None
    speech_pick = bool(picked and picked.get('engine') == 'speechcpp')
    speech = not own_voice and (speech_pick or any(p['id'] == 'voice-gguf' and system in p['platforms'] for p in listed))
    out, kind = [], None
    for p in listed:
        if p.get('engine') == ('torch' if speech else 'speechcpp') and not (speech_pick and p['id'] == 'voice'):
            continue
        low, high = p.get('ram_gb') or (0, 0)
        if system not in p['platforms'] or ram_gb < low or (high and ram_gb >= high):
            continue
        if p.get('accel'):                               # (a pack for one kind of hardware: OpenVINO on a processor, CUDA on NVIDIA)
            kind = kind or accel()
            if kind not in p['accel']:
                continue
        if p.get('build') and p['build'] != BUILD:       # (a pack only one Windows version needs: the GPU one's CUDA voice and brain)
            continue
        if p.get('module'):                              # (a runtime only one kind of model needs: OpenVINO for an OpenVINO brain)
            mine = custom.get(p['part'])
            if not (isinstance(mine, dict) and mine.get('backend') == p['backend'] and system in mine.get('platforms', ())):
                continue
            from engine.llm.platform import add_runtime, _available
            add_runtime(p['unpack'])
            if _available(p['module']) and not os.path.isfile(os.path.join(folder(p), p['unpack'], 'READY')):
                continue                                 # (this Python has it already: an installer from before it was a download)
        if p.get('bundled') and os.path.isfile(os.path.join(paths.GAME, *p['bundled'].split('/'))):
            continue                                     # (the app already carries it: 1.0's GPU installer had llama.cpp's CUDA build inside)
        if p.get('driver'):                              # (CUDA builds: the NVIDIA driver they need)
            from engine.llm.platform import nvidia_driver
            have, (lo, hi) = nvidia_driver()[1], p['driver']
            if have < lo or (hi and have >= hi):
                continue
        out.append(_variant(p, system, ram_gb) if p.get('variants') else p)
    for part, mine in custom.items():
        if isinstance(mine, dict) and system in mine.get('platforms', ()) and mine.get('files'):
            out = [p for p in out if p['part'] != part or (part == 'voice' and p['id'] != 'voice') or p.get('unpack')] + [mine]
    return out


def default_brain(system=None, ram_gb=None):
    """{'backend', 'repo_id', 'gguf_file'} of the brain a fresh install gets on this computer, or None."""
    for p in packs(system, ram_gb):
        if p['part'] == 'brain' and not p.get('unpack'):        # (not the program that runs it: llama.cpp's CUDA build)
            gguf = p.get('gguf_file') or next((f['path'] for f in p['files'] if f['path'].endswith('.gguf')), '')
            ov = any(f['path'] == 'openvino_model.xml' for f in p['files'])
            backend = p.get('backend') or ('openvino' if ov else 'llamacpp' if gguf else 'mlx')
            return {'backend': backend, 'repo_id': p['page'].split('huggingface.co/', 1)[1], 'gguf_file': gguf if backend == 'llamacpp' else ''}
    return None


def missing_files(pack):
    root = folder(pack)
    return [f for f in pack['files'] if not os.path.isfile(os.path.join(root, *f['path'].split('/')))
            and not os.path.isfile(os.path.join(root, *f['path'].split('/')) + '.unpacked')]


def _wanted(part):
    """The user's own choices count: with another model or an API chosen for the brain, the default one is not needed."""
    if not wanted(part):
        return False
    if part != 'brain':
        return True
    from engine.llm.config import load_config
    cfg, brain = load_config(), default_brain()
    return cfg.get('provider') == 'local' and not cfg.get('local_path') and bool(brain) and cfg.get('repo_id') == brain['repo_id']


def main_pack(part):
    """The pack that names the model of a part (the user's own pick, else the default): the one the window shows."""
    mine = [p for p in packs() if p['part'] == part]
    return next((p for p in mine if p.get('custom')), None) or \
        next((p for p in mine if p['id'] in ('voice-gguf', 'voice', 'gpu-voice')), None) or \
        (mine[0] if mine else None)


def needs(everything=False):
    """[(part, label, status)] of what this computer still misses; status has 'missing', 'bytes', 'hosts', 'license' like a character's,
    plus 'wanted' (the user's choice) and 'model' (the Hugging Face repo). everything=True also lists the parts the user turned off and
    the ones already complete (the first-run window shows them all, with a box to tick)."""
    out = []
    for part in PARTS:
        mine = [(p, missing_files(p)) for p in packs() if p['part'] == part]
        if not mine:
            continue
        want = _wanted(part)
        files = [f for _p, fs in mine for f in fs]
        if not everything and (not want or not files):
            continue
        main = main_pack(part)
        out.append((part, next((p['label'] for p, fs in mine if fs), main['label']), {
            'missing': len(files), 'bytes': sum(_left(p, f) for p, fs in mine for f in fs),
            'hosts': sorted({urllib.parse.urlparse(f['url']).netloc for f in files}),
            'license': ', '.join('%s (%s)' % (p['page'].split('huggingface.co/', 1)[-1], p['license']) for p, fs in mine if fs),
            'wanted': want, 'model': main['page'].split('huggingface.co/', 1)[-1] if 'huggingface.co/' in main['page'] else main['label'],
            'custom': bool(main.get('custom')), 'warn': main.get('warn', ''), 'quality': main.get('quality', '')}))
    return out


def _left(pack, f):
    part = os.path.join(folder(pack), *f['path'].split('/')) + '.part'
    try:
        return max(0, f['size'] - os.path.getsize(part))
    except OSError:
        return f['size']


def disk_problem(need_bytes):
    """A sentence when the disk cannot hold need_bytes more, else ''."""
    path = paths.MODELS
    while path and not os.path.isdir(path):
        parent = os.path.dirname(path)
        if parent == path:
            break
        path = parent
    try:
        free = shutil.disk_usage(path).free
    except OSError:
        return ''
    if free >= need_bytes + SPARE_BYTES:
        return ''
    return 'Not enough disk space: %s is needed and %s is free.' % (fmt_size(need_bytes + SPARE_BYTES), fmt_size(free))


def fetch(part, cancel=None, progress=None, timeout=40, retries=20):
    """Download one part. progress(info) and the returned report look like assets.fetch's. One file at a time: they are big."""
    report = {'ok': [], 'skipped': 0, 'failed': [], 'nolink': [], 'cancelled': False}
    todo = [(p, f) for p in packs() if p['part'] == part for f in missing_files(p)]
    state = {'done': 0, 'files': 0}
    total = sum(_left(p, f) for p, f in todo)
    opener = assets._opener()

    def say(name=None):
        if progress:
            progress({'file': name, 'files_done': state['files'], 'files_total': len(todo), 'done': max(0, state['done']), 'total': total})

    def tick(n):
        state['done'] += n
        say()

    for pack, f in todo:
        hashes = {k: f[k] for k in ('sha256', 'gitsha1') if f.get(k)}
        entry = {'path': f['path'], 'urls': [f['url']], 'size': f['size'], 'hashes': hashes, 'max': f['size'], 'resume': True}
        root = folder(pack)
        try:
            os.makedirs(root, exist_ok=True)
            assets._one(root, entry, cancel, tick, timeout, retries, opener)
            state['files'] += 1
            report['ok'].append(f['path'])
        except Cancelled:
            report['cancelled'] = True
            break
        except PackageError as err:
            report['failed'].append((pack['folder'] + '/' + f['path'], str(err)))
        except Exception as err:                         # one file must not stop the others
            report['failed'].append((pack['folder'] + '/' + f['path'], '%s: %s' % (type(err).__name__, err)))
        say(f['path'])
    if not report['failed'] and not report['cancelled']:
        for pack in {p['id']: p for p, _f in todo}.values():
            if pack.get('unpack'):
                try:
                    _unpack(pack)
                except Exception as err:
                    report['failed'].append((pack['folder'], 'could not unpack: %s: %s' % (type(err).__name__, err)))
    return report


def _unpack(pack):
    """A pack that is a program, not weights (the CUDA build of torch, a wheel = a zip): unpack it next to the download, then mark it
    READY. Only what the zip names inside its own folder is written."""
    import zipfile
    root = folder(pack)
    dest = os.path.join(root, pack['unpack'])
    if os.path.isfile(os.path.join(dest, 'READY')):
        return
    shutil.rmtree(dest, ignore_errors=True)
    for f in pack['files']:
        src = os.path.join(root, *f['path'].split('/'))
        with zipfile.ZipFile(src) as z:
            for m in z.infolist():
                target = os.path.realpath(os.path.join(dest, m.filename))
                if not target.startswith(os.path.realpath(dest) + os.sep):
                    raise PackageError('%s would unpack outside its folder' % m.filename)
            z.extractall(dest)
            for m in z.infolist():                    # (zipfile drops the permission bits: a program must stay runnable)
                mode = (m.external_attr >> 16) & 0o777
                if mode and not m.is_dir():
                    os.chmod(os.path.join(dest, m.filename), mode)
        if pack.get('drop_download', True):
            os.remove(src)
            with open(src + '.unpacked', 'w') as mark:     # (the zip is gone on purpose: it is not "missing")
                mark.write(f['sha256'])
    with open(os.path.join(dest, 'READY'), 'w') as f:
        f.write(pack['id'])
