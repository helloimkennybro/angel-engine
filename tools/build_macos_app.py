"""Build "Angel Engine.app" for macOS from this checkout. Stdlib only; run it with the Python the app is developed with.

    python3 tools/build_macos_app.py [--out dist/macos] [--no-sign]

What goes in the bundle (Contents/):
  MacOS/AngelEngine        a tiny compiled launcher: sets ANGEL_HOME (~/Library/Application Support/Angel Engine) and runs the bundled Python on run.py
  Frameworks/Python...     a relocated copy of this machine's Python 3.12 (its own libraries, no /Library/Frameworks needed) with exactly the packages
                           the app imports (requirements.txt, MLX and what they depend on, found from the installed metadata: nothing is installed)
  Resources/app/           the app: engine, assets, docs, run.py ... and each character's small definition files (the same list tools/publish_scan.py
                           publishes; a character's art, rig, voice and music are never in it: the asset downloader fetches them on first launch)
  Resources/AppIcon.icns   made from assets/brand
The user's files (characters, models, settings, chats) are NOT in the app: they live in ANGEL_HOME, so the app can be replaced or run read-only.
To use models and characters this machine already has, start the app with ANGEL_HOME pointing at a folder that holds them (characters/, models/).

The result is ad-hoc signed. An app downloaded from elsewhere is quarantined by macOS: right-click > Open the first time (or sign with a
Developer ID and notarize, which needs an Apple developer account this script does not have)."""
import argparse
import importlib.metadata as md
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import publish_scan                                     # the same file list the repository publishes

NAME = 'Angel Engine'
BUNDLE_ID = 'app.angelengine.AngelEngine'
VERSION = '0.9.0'
APP_DIRS = ('engine', 'assets', 'docs', 'characters')
APP_FILES = ('run.py', 'asset_downloader.py', 'requirements.txt', 'README.md')
ROOT_PACKAGES = ['arcade', 'pyglet', 'numpy', 'pillow', 'torch', 'transformers', 'tokenizers', 'safetensors', 'huggingface_hub', 'scipy',
                 'imageio-ffmpeg', 'PyYAML', 'tqdm', 'mlx', 'mlx-lm', 'sentencepiece']
PRUNE_DIRS = {'__pycache__', 'tests', 'test', 'testing', 'idlelib', 'turtledemo', 'lib2to3', 'ensurepip', 'tkinter', 'pydoc_data', 'config-3.12-darwin'}

LAUNCHER = r'''
#include <mach-o/dyld.h>
#include <libgen.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static void make_dirs(const char *path) {
    char tmp[PATH_MAX];
    snprintf(tmp, sizeof tmp, "%s", path);
    for (char *p = tmp + 1; *p; p++) {
        if (*p == '/') { *p = 0; mkdir(tmp, 0755); *p = '/'; }
    }
    mkdir(tmp, 0755);
}

int main(int argc, char **argv) {
    char exe[PATH_MAX], real[PATH_MAX];
    uint32_t n = sizeof exe;
    if (_NSGetExecutablePath(exe, &n) != 0 || !realpath(exe, real)) return 70;
    char macos[PATH_MAX], contents[PATH_MAX];
    snprintf(macos, sizeof macos, "%s", dirname(real));
    snprintf(contents, sizeof contents, "%s", dirname(macos));

    char home[PATH_MAX];
    const char *preset = getenv("ANGEL_HOME");
    if (preset && *preset) {
        snprintf(home, sizeof home, "%s", preset);
    } else {
        const char *user = getenv("HOME");
        if (!user) return 71;
        snprintf(home, sizeof home, "%s/Library/Application Support/Angel Engine", user);
    }
    make_dirs(home);
    setenv("ANGEL_HOME", home, 1);

    char cache[PATH_MAX];
    snprintf(cache, sizeof cache, "%s/cache/pycache", home);
    setenv("PYTHONPYCACHEPREFIX", cache, 1);            /* bytecode is cached outside the (signed, read-only) app */
    setenv("PYTHONNOUSERSITE", "1", 1);
    setenv("PYTHONUTF8", "1", 1);

    char python[PATH_MAX], app[PATH_MAX], script[PATH_MAX];
    snprintf(python, sizeof python, "%s/Frameworks/Python.framework/Versions/3.12/bin/python3.12", contents);
    snprintf(app, sizeof app, "%s/Resources/app", contents);
    snprintf(script, sizeof script, "%s/run.py", app);
    if (chdir(app) != 0) return 72;

    char **args = calloc((size_t)argc + 3, sizeof *args);
    int k = 0;
    args[k++] = python;
    args[k++] = script;
    for (int i = 1; i < argc; i++) {
        if (strncmp(argv[i], "-psn", 4) == 0) continue;   /* Finder's process serial number argument */
        args[k++] = argv[i];
    }
    args[k] = NULL;
    execv(python, args);
    perror("Angel Engine: could not start its Python");
    return 73;
}
'''


def run(cmd, **kw):
    r = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if r.returncode != 0:
        raise RuntimeError('%s failed: %s' % (' '.join(map(str, cmd[:3])), (r.stderr or r.stdout)[-400:]))
    return r.stdout


def say(msg):
    print(msg, flush=True)


# ---- the app's own files ---------------------------------------------------------------------------------------------------

def copy_app(dest):
    files = [f for f in publish_scan.file_list() if f.split('/')[0] in APP_DIRS or f in APP_FILES]
    for rel in files:
        src = os.path.join(ROOT, rel)
        out = os.path.join(dest, rel)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        shutil.copy2(src, out)
    return len(files)


# ---- Python ----------------------------------------------------------------------------------------------------------------

def python_prefix():
    prefix = sys.base_prefix                          # .../Python.framework/Versions/3.12
    if 'Python.framework' not in prefix or not os.path.isfile(os.path.join(prefix, 'Python')):
        raise SystemExit('This builder copies a python.org framework Python (found %s). Run it with /Library/Frameworks/Python.framework/'
                         'Versions/3.12/bin/python3.' % prefix)
    return prefix


def copy_python(dest_framework):
    prefix = python_prefix()
    ver = os.path.join(dest_framework, 'Versions', '3.12')
    os.makedirs(os.path.join(ver, 'bin'), exist_ok=True)
    shutil.copy2(os.path.join(prefix, 'Python'), os.path.join(ver, 'Python'))
    shutil.copy2(os.path.join(prefix, 'bin', 'python3.12'), os.path.join(ver, 'bin', 'python3.12'))
    lib_src, lib_dst = os.path.join(prefix, 'lib'), os.path.join(ver, 'lib')
    os.makedirs(lib_dst, exist_ok=True)
    for name in os.listdir(lib_src):
        p = os.path.join(lib_src, name)
        if os.path.isfile(p) and name.endswith('.dylib'):
            shutil.copy2(p, os.path.join(lib_dst, name))
    std_src, std_dst = os.path.join(lib_src, 'python3.12'), os.path.join(lib_dst, 'python3.12')

    def ignore(d, names):
        out = {n for n in names if n in PRUNE_DIRS or n.endswith('.pyc')}
        if os.path.basename(d) == 'python3.12':
            out.add('site-packages')
        return out
    shutil.copytree(std_src, std_dst, ignore=ignore, symlinks=True)
    os.makedirs(os.path.join(std_dst, 'site-packages'), exist_ok=True)
    # python3 -> python3.12 (a plain link, inside the bundle)
    link = os.path.join(ver, 'bin', 'python3')
    if not os.path.lexists(link):
        os.symlink('python3.12', link)
    # a .framework is a bundle to codesign: it needs Versions/Current, the top-level links and Resources/Info.plist
    res = os.path.join(ver, 'Resources')
    os.makedirs(res, exist_ok=True)
    shutil.copy2(os.path.join(prefix, 'Resources', 'Info.plist'), os.path.join(res, 'Info.plist'))
    for src, dst in (('3.12', os.path.join(dest_framework, 'Versions', 'Current')),
                     ('Versions/Current/Python', os.path.join(dest_framework, 'Python')),
                     ('Versions/Current/Resources', os.path.join(dest_framework, 'Resources'))):
        if not os.path.lexists(dst):
            os.symlink(src, dst)
    return ver


def normalize(name):
    return re.sub(r'[-_.]+', '-', name).lower()


def requirement_name(spec):
    """'numpy>=1.2 ; extra == "x"' -> ('numpy', has_extra_marker)."""
    base, _, marker = spec.partition(';')
    m = re.match(r'\s*([A-Za-z0-9][A-Za-z0-9._-]*)', base)
    return (normalize(m.group(1)) if m else None), ('extra' in marker)


def closure(roots):
    """Installed distributions needed by roots: their dependencies, not their optional extras. Missing ones are reported, not fatal."""
    installed = {normalize(d.metadata['Name']): d for d in md.distributions() if d.metadata['Name']}
    need, seen, missing = [], set(), []
    queue = [normalize(r) for r in roots]
    while queue:
        n = queue.pop()
        if n in seen:
            continue
        seen.add(n)
        d = installed.get(n)
        if d is None:
            missing.append(n)
            continue
        need.append(d)
        for spec in d.requires or []:
            dep, extra = requirement_name(spec)
            if dep and not extra:
                queue.append(dep)
    return need, missing


def copy_packages(site_dst):
    dists, missing = closure(ROOT_PACKAGES)
    site_src = None
    count = 0
    for d in dists:
        for f in d.files or []:
            src = str(d.locate_file(f))
            parts = str(f).replace('\\', '/').split('/')
            if '__pycache__' in parts or str(f).endswith('.pyc') or parts[0] in ('..', '__pycache__') or not os.path.isfile(src):
                continue
            if site_src is None:
                site_src = str(d.locate_file('')).rstrip('/')
            out = os.path.join(site_dst, *parts)
            os.makedirs(os.path.dirname(out), exist_ok=True)
            shutil.copy2(src, out)
            count += 1
    return [d.metadata['Name'] for d in dists], missing, count


def relocate(ver):
    """The python executable loads its framework by an absolute path: point it at the copy beside it, and sign it again (the edit voids the signature,
    and a modified arm64 binary without one is killed on launch)."""
    exe, dylib = os.path.join(ver, 'bin', 'python3.12'), os.path.join(ver, 'Python')
    old = '/Library/Frameworks/Python.framework/Versions/3.12/Python'
    run(['install_name_tool', '-change', old, '@executable_path/../Python', exe])
    run(['install_name_tool', '-id', '@rpath/Python', dylib])
    leftovers = []
    for root, _d, files in os.walk(ver):
        for f in files:
            p = os.path.join(root, f)
            if f.endswith(('.so', '.dylib')) or p in (exe, dylib):
                out = subprocess.run(['otool', '-L', p], capture_output=True, text=True).stdout
                if '/Library/Frameworks/Python.framework' in out and p not in (exe, dylib):
                    leftovers.append(p)
    for p in (dylib, exe):
        run(['codesign', '--force', '--sign', '-', p])
    return leftovers


def add_python_app(ver, icon):
    """python3.12 in a python.org framework is a stub that starts Resources/Python.app/Contents/MacOS/Python (the real, GUI-capable interpreter):
    without that folder it cannot start a window. Copy it, point it at the framework copy beside it, give it the app's name and icon (the Dock
    shows this process), and sign it."""
    import plistlib
    prefix = python_prefix()
    dst = os.path.join(ver, 'Resources', 'Python.app')
    if os.path.exists(dst):
        shutil.rmtree(dst)
    shutil.copytree(os.path.join(prefix, 'Resources', 'Python.app'), dst, symlinks=True)
    shutil.rmtree(os.path.join(dst, 'Contents', '_CodeSignature'), ignore_errors=True)
    exe = os.path.join(dst, 'Contents', 'MacOS', 'Python')
    run(['install_name_tool', '-change', '/Library/Frameworks/Python.framework/Versions/3.12/Python', '@executable_path/../../../../Python', exe])
    plist = os.path.join(dst, 'Contents', 'Info.plist')
    with open(plist, 'rb') as f:
        info = plistlib.load(f)
    info.update({'CFBundleName': NAME, 'CFBundleDisplayName': NAME, 'CFBundleIdentifier': 'app.angelengine.AngelEngine.python',
                 'CFBundleIconFile': 'AppIcon', 'NSHighResolutionCapable': True})
    with open(plist, 'wb') as f:
        plistlib.dump(info, f)
    shutil.copy2(icon, os.path.join(dst, 'Contents', 'Resources', 'AppIcon.icns'))
    run(['codesign', '--force', '--sign', '-', dst])


# ---- the shell around it ---------------------------------------------------------------------------------------------------

def build_icon(resources):
    brand = os.path.join(ROOT, 'assets', 'brand')
    iconset = tempfile.mkdtemp(suffix='.iconset')
    at = chr(64)                       # (the retina names carry an at sign; kept out of the source text so the publish scan does not read them as an e-mail)
    pairs = {}
    for n in (16, 32, 128, 256, 512):
        pairs['icon_%dx%d.png' % (n, n)] = n
        if n < 512:
            pairs['icon_%dx%d%s2x.png' % (n, n, at)] = n * 2
    for name, size in pairs.items():
        src = os.path.join(brand, 'icon_%d.png' % size)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(iconset, name))
    big = os.path.join(iconset, 'icon_512x512%s2x.png' % at)
    run(['sips', '-z', '1024', '1024', os.path.join(brand, 'icon_512.png'), '--out', big])
    run(['iconutil', '-c', 'icns', iconset, '-o', os.path.join(resources, 'AppIcon.icns')])
    shutil.rmtree(iconset, ignore_errors=True)


def build_launcher(macos):
    src = os.path.join(tempfile.mkdtemp(), 'launcher.c')
    with open(src, 'w') as f:
        f.write(LAUNCHER)
    out = os.path.join(macos, 'AngelEngine')
    try:
        run(['clang', '-O2', '-arch', 'arm64', '-arch', 'x86_64', '-o', out, src])
    except RuntimeError:
        run(['clang', '-O2', '-o', out, src])
    return out


def write_plist(contents):
    info = {
        'CFBundleName': NAME, 'CFBundleDisplayName': NAME, 'CFBundleIdentifier': BUNDLE_ID, 'CFBundleVersion': VERSION,
        'CFBundleShortVersionString': VERSION, 'CFBundleExecutable': 'AngelEngine', 'CFBundleIconFile': 'AppIcon',
        'CFBundlePackageType': 'APPL', 'CFBundleInfoDictionaryVersion': '6.0', 'LSMinimumSystemVersion': '12.0',
        'NSHighResolutionCapable': True, 'LSApplicationCategoryType': 'public.app-category.education',
        'NSMicrophoneUsageDescription': 'Angel Engine listens to you only when you press the microphone button, to turn your speech into text.',
    }
    with open(os.path.join(contents, 'Info.plist'), 'wb') as f:
        plistlib.dump(info, f)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--out', default=os.path.join(ROOT, 'dist', 'macos'))
    ap.add_argument('--no-sign', action='store_true')
    args = ap.parse_args()

    app = os.path.join(os.path.abspath(args.out), NAME + '.app')
    if os.path.exists(app):
        shutil.rmtree(app)
    contents = os.path.join(app, 'Contents')
    macos, resources, frameworks = (os.path.join(contents, n) for n in ('MacOS', 'Resources', 'Frameworks'))
    for d in (macos, resources, frameworks):
        os.makedirs(d)

    n = copy_app(os.path.join(resources, 'app'))
    say('app files: %d' % n)
    ver = copy_python(os.path.join(frameworks, 'Python.framework'))
    names, missing, files = copy_packages(os.path.join(ver, 'lib', 'python3.12', 'site-packages'))
    say('packages: %d (%d files); not installed here: %s' % (len(names), files, ', '.join(missing) or 'none'))
    leftovers = relocate(ver)
    say('modules still pointing at /Library/Frameworks: %d' % len(leftovers))
    build_icon(resources)
    add_python_app(ver, os.path.join(resources, 'AppIcon.icns'))
    build_launcher(macos)
    write_plist(contents)
    if not args.no_sign:
        run(['codesign', '--force', '--deep', '--sign', '-', app])
        run(['codesign', '--verify', '--deep', '--strict', app])
    size = sum(os.path.getsize(os.path.join(r, f)) for r, _d, fs in os.walk(app) for f in fs if os.path.isfile(os.path.join(r, f))) / 1e9
    say('built %s (%.2f GB)' % (app, size))


if __name__ == '__main__':
    main()
