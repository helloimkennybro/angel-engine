"""Publication scan: what would go into the Angel Engine repository, and does it pass the hygiene rules?

    python3 tools/publish_scan.py [--list out.txt] [--cpm cpm_repo]

Builds the file list (everything except the exclusions below), then scans it for secrets, personal e-mail addresses, absolute
personal paths, restricted media (a character's art / rig / voice / music), model weights, user data and oversized files.
Prints only file:line and the kind of finding, never the secret itself. Exit status 1 when anything is found.
Stdlib only; works on Windows, macOS and Linux."""
import os, re, sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
EXCLUDE_DIRS = {'data', 'models', 'backups', 'dist', 'audio_samples', 'images', 'sdk', 'graphify-out', '__pycache__', '.git',
                'publish', 'cpm_repo', '_resume', '.venv', 'venv', 'node_modules', 'engine/voice/data', '_work_out'}
WEIGHTS_EXT = {'.safetensors', '.pt', '.pth', '.npz', '.gguf', '.bin', '.ckpt', '.onnx'}
EXCLUDE_FILES = {'HANDOFF.md', 'VOICE_HANDOFF.md', 'ADVISOR_BRIEF.md', 'RESUME.md',      # internal work logs (RESUME.md: the private snapshot's guide)
                 'M_PLUS_Rounded_1c.zip', '.DS_Store',            # one-off experiments that need this machine's backups / downloads:
                 'voice_layer_check.py', 'build_kaggle_calib.py', 'prompt_same.py', 'cubism_gl_shot.py', 'cubism_gl_sheet.py', 'ram_ui.py'}
RESTRICTED_EXT = {'.png', '.jpg', '.jpeg', '.webp', '.mp3', '.ogg', '.wav', '.flac', '.m4a', '.skel', '.atlas', '.moc3', '.safetensors',
                  '.gguf', '.bin', '.pt', '.npz', '.zip'}
TEXT_EXT = {'.py', '.json', '.md', '.txt', '.yml', '.yaml', '.toml', '.cfg', '.ini', '.sh', '.bat', '.csv', '.html', '.js'}
SECRET = [(re.compile(r'sk-[A-Za-z0-9]{20,}'), 'api key'), (re.compile(r'gh[pousr]_[A-Za-z0-9]{30,}'), 'github token'),
          (re.compile(r'hf_[A-Za-z0-9]{30,}'), 'huggingface token'), (re.compile(r'AIza[0-9A-Za-z_\-]{30,}'), 'google key'),
          (re.compile(r'(?i)(password|passwd|secret|api_?key|token)\s*[:=]\s*[\'"][^\'"\s]{8,}[\'"]'), 'credential assignment'),
          (re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY-----'), 'private key')]
EMAIL = re.compile(r'[A-Za-z0-9._%+-]+@(?!example\.|users\.noreply)[A-Za-z0-9-]+\.[A-Za-z]{2,}')
PERSONAL_PATH = re.compile(r'/Users/[A-Za-z0-9._-]+/|/pri' + r'vate/tmp/|/home/[a-z0-9_-]+/|[A-Za-z]:\\Users\\[A-Za-z0-9._-]+')
MAX_FILE = 5 << 20


def _shipped_characters():
    """The characters that ship with the app: the "bundled" entries of the engine's own catalog. Every other character (Camellia ...)
    is a CPM package installed from the Library, so its folder is never published or put in the app, even when this machine has it."""
    import json
    try:
        with open(os.path.join(ROOT, 'engine', 'pkgmgr', 'catalog.json'), encoding='utf-8') as f:
            return {str(e['id']) for e in json.load(f).get('packages', []) if isinstance(e, dict) and e.get('bundled') and e.get('id')}
    except (OSError, ValueError, KeyError):
        return set()


SHIPPED_CHARACTERS = _shipped_characters()


def rel(p):
    return os.path.relpath(p, ROOT).replace(os.sep, '/')


def excluded(r):
    parts = r.split('/')
    if any(x in EXCLUDE_DIRS for x in parts[:-1]) or any(r.startswith(d + '/') for d in EXCLUDE_DIRS if '/' in d):
        return True
    if parts[-1] in EXCLUDE_FILES:
        return True
    if parts[0] == 'characters' and len(parts) >= 3 and parts[1] not in SHIPPED_CHARACTERS:
        return True                                       # a CPM character (installed from the Library), not one the app ships
    if parts[:2] == ['tools', '_work'] and parts[-1].endswith('_profile.json') or (parts[:2] == ['tools', '_work'] and '_profile_' in parts[-1] and parts[-1].endswith('.json')):
        return True                                       # profiler outputs
    if len(parts) >= 4 and parts[:2] == ['tools', '_work']:
        return True                                       # scratch data folders of the test scripts (rig copies, renders); the scripts themselves are kept
    if os.path.splitext(parts[-1])[1].lower() in WEIGHTS_EXT or 'lab_stream/model' in r:
        return True                                       # model weights and experiment checkpoints are downloaded by the setup, never published
    if len(parts) >= 4 and parts[0] == 'characters' and parts[2] == 'voices' and '/'.join(parts[2:]) in VOICE_JSON:
        return False                                      # her voice setup (emotion picks, measured gains, clip measurements): data, not audio
    if len(parts) >= 3 and parts[0] == 'characters' and parts[2] in ('rig', 'voices', 'music', 'reference', 'animations', 'clips'):
        return True                                       # a character's art, rig, voice and music are never published
    if len(parts) == 3 and parts[0] == 'characters' and parts[2] in ('thumb.png',):
        return True
    return False


VOICE_JSON = ('voices/voice.json', 'voices/breath.json', 'voices/clip_metadata/manifest.json')


def keep_dir(r):
    """A character's voices folder (and its clip_metadata) is walked even though its audio is never published: only the whitelisted
    voice JSON files inside survive the per-file rule."""
    p = r.split('/')
    return p[0] == 'characters' and len(p) >= 2 and p[1] in SHIPPED_CHARACTERS and ((len(p) == 3 and p[2] == 'voices') or (len(p) == 4 and p[2] == 'voices' and p[3] == 'clip_metadata'))


def file_list():
    out = []
    for dp, dns, fns in os.walk(ROOT):
        dns[:] = [d for d in dns if keep_dir(rel(os.path.join(dp, d))) or not excluded(rel(os.path.join(dp, d)) + '/x')]
        for f in fns:
            r = rel(os.path.join(dp, f))
            if not excluded(r):
                out.append(r)
    return sorted(out)


def scan(files, base=ROOT):
    found = []
    for r in files:
        p = os.path.join(base, r)
        ext = os.path.splitext(r)[1].lower()
        try:
            size = os.path.getsize(p)
        except OSError:
            continue
        if size > MAX_FILE:
            found.append((r, 0, 'file over 5 MB'))
        if ext in RESTRICTED_EXT and not r.startswith(('docs/', 'assets/', '.github/')):
            found.append((r, 0, 'media / weights / archive (restricted unless it is the project\'s own)'))
        if ext not in TEXT_EXT or size > 2 << 20:
            continue
        try:
            if r == 'tools/publish_scan.py':
                continue                                       # (this file spells out the patterns it looks for)
            with open(p, encoding='utf-8', errors='replace') as f:
                for n, line in enumerate(f, 1):
                    for rx, kind in SECRET:
                        if rx.search(line):
                            found.append((r, n, kind))
                    if EMAIL.search(line):
                        found.append((r, n, 'e-mail address'))
                    if PERSONAL_PATH.search(line):
                        found.append((r, n, 'absolute personal path'))
        except OSError:
            pass
    return found


def main(argv):
    base = ROOT
    if '--cpm' in argv:
        base = os.path.abspath(argv[argv.index('--cpm') + 1])
        files = sorted(rel_ for rel_ in (os.path.relpath(os.path.join(dp, f), base).replace(os.sep, '/')
                                         for dp, _d, fs in os.walk(base) for f in fs) if '.git/' not in rel_ and '__pycache__' not in rel_ and not rel_.endswith('.pyc') and not rel_.endswith('.DS_Store'))
    else:
        files = file_list()
    if '--list' in argv:
        with open(argv[argv.index('--list') + 1], 'w', encoding='utf-8') as f:
            f.write('\n'.join(files) + '\n')
    found = scan(files, base)
    by = {}
    for r, n, k in found:
        by.setdefault(k, []).append('%s:%d' % (r, n) if n else r)
    print('%d files to publish from %s' % (len(files), base))
    for k, v in sorted(by.items()):
        print('  FOUND %-60s %d' % (k, len(v)))
        for x in v[:6]:
            print('      ', x)
        if len(v) > 6:
            print('       ... %d more' % (len(v) - 6))
    print('PASS: nothing found' if not found else 'FAIL: %d findings' % len(found))
    return 1 if found else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
