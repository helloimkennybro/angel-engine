"""Build a self-contained Angel Engine for macOS (Apple silicon) or Windows (64-bit) from this checkout. Stdlib only; needs network
access. The macOS app is built on a Mac, the Windows one by .github/workflows/windows-installer.yml:

    python tools/build_portable.py --target macos-arm64|windows-x64 [--variant cpu|gpu] [--out dist] [--version 1.0.0] [--dmg]

Windows comes in two versions (--variant), both tuned for her brain's speed on that hardware:
  cpu   for any PC: her brain runs on llama.cpp's Vulkan build (a graphics card, else the processor); her voice on the processor.
        OpenVINO GenAI comes as a download when the user picks an OpenVINO model.
  gpu   the same files; on a PC with an NVIDIA card its first start also downloads llama.cpp's CUDA build for her brain
        (engine/model_packs.json "gpu-brain", 784 MB; Vulkan until it is here) and torch's CUDA build for her voice ("gpu-voice"). Both
        are too big to put in an installer every PC downloads.

--dmg (on a Mac) also packs the app into AngelEngine-macos-arm64.dmg. The Windows Setup.exe is made from this folder by Inno Setup
(tools/installer_windows.iss). Windows also gets llama.cpp's official server program: it runs her brain there (MLX is Apple-only).

The result is a relocatable CPython (python-build-standalone, pinned below) with exactly requirements.txt installed into it, the app's
files (the same list the repository publishes: code, docs, small character definitions; never a character's art, rig, voice or music),
and a small launcher:
  macos-arm64   "Angel Engine.app"   (Contents/MacOS/Angel Engine: a small compiled launcher that runs the Python in Contents/Resources/python inside itself)
  windows-x64   "Angel Engine/"      (AngelEngine.exe, compiled from launcher_windows.c when MSVC's cl is on PATH, else AngelEngine.bat)
The user's files (characters, models, settings, chats) live in ANGEL_HOME (macOS: ~/Library/Application Support/Angel Engine,
Windows: %LOCALAPPDATA%\\Angel Engine), never inside the program, so it can be replaced or run from a read-only place.
"""
import argparse
import hashlib
import mmap
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import publish_scan                                          # the same file list the repository publishes

NAME = 'Angel Engine'
BUNDLE_ID = 'app.angelengine.AngelEngine'
PBS_TAG = '20261215'                                          # python-build-standalone release (https://github.com/astral-sh/python-build-standalone)
PBS_PYTHON = '3.12.16'
PBS_FILES = {
    'macos-arm64': 'cpython-%s+%s-aarch64-apple-darwin-install_only.tar.gz' % (PBS_PYTHON, PBS_TAG),
    'windows-x64': 'cpython-%s+%s-x86_64-pc-windows-msvc-install_only.tar.gz' % (PBS_PYTHON, PBS_TAG),
}
PBS_SHA256 = {
    'macos-arm64': '8f49cf65aeaf5f9e412ba809c8fd298bdd062e51995dcbe68fc566d70495ead4',
    'windows-x64': 'b5bd28026facbca690b9bd546d98e638a1fa9351298de0896f0d31073c4e7a81',
}
LLAMA_URL = 'https://github.com/ggml-org/llama.cpp/releases/download/b13810/llama-b13810-bin-win-vulkan-x64.zip'     # (MIT)
LLAMA_SHA256 = '7850b6925a12084c97f459ef95c710d979319f3fa1975d5f10f797418b9eb87a'
WIN_EXTRA = []   # (OpenVINO GenAI is downloaded when the user picks an OpenVINO model: engine/model_packs.json "openvino-runtime")
READINGS = ('readings.db', 'matrix.npy', 'readings_overrides.json', 'IPADIC_LICENSE.txt')     # how kanji are read (engine/voice/readings.py)
APP_DIRS = ('engine', 'assets', 'docs', 'characters')
APP_FILES = ('run.py', 'asset_downloader.py', 'requirements.txt', 'README.md', 'LICENSE', 'CHANGELOG.md')
MAC_EXTRA = ['mlx==0.32.0', 'mlx-lm==0.31.3']                # Apple's GPU brain (not published for Windows)
COMMON_EXTRA = ['sentencepiece==0.2.2']                              # the subtitle translator's tokenizer
SKIP_PIP = False
PRUNE = {'__pycache__', 'tests', 'test', 'idlelib', 'turtledemo', 'lib2to3', 'ensurepip', 'tkinter', 'pydoc_data'}

MAC_LAUNCHER_C = r"""
/* Angel Engine for macOS: runs the bundled Python INSIDE this program, so the menu bar, the Dock and Activity Monitor
   say "Angel Engine" (a launcher that starts a separate python3 makes them say Python). With no arguments it runs the app
   (Resources/app/run.py); given a script or a Python option (how the app starts its voice, touch and setup helpers, as
   sys.executable) it is that Python. The user's files live outside the app (ANGEL_HOME). */
#include <limits.h>
#include <mach-o/dyld.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
extern int Py_BytesMain(int argc, char **argv);

static int python_mode(const char *a) {
    size_t n = strlen(a);
    if (n > 3 && strcmp(a + n - 3, ".py") == 0) return 1;              /* a script */
    return a[0] == '-' && a[1] && a[1] != '-' && strncmp(a, "-psn", 4) != 0;   /* -c -m -I ... (the app's own are --name) */
}

int main(int argc, char **argv) {
    char exe[PATH_MAX], real[PATH_MAX], contents[PATH_MAX], path[PATH_MAX], home[PATH_MAX];
    uint32_t size = sizeof exe;
    if (_NSGetExecutablePath(exe, &size) != 0 || !realpath(exe, real)) return 70;
    strcpy(contents, real);
    for (int i = 0; i < 2; i++) { char *s = strrchr(contents, '/'); if (!s) return 70; *s = 0; }   /* .../Contents */
    snprintf(path, sizeof path, "%s/Resources/python", contents);
    setenv("PYTHONHOME", path, 1);
    const char *h = getenv("ANGEL_HOME");
    if (h && *h) snprintf(home, sizeof home, "%s", h);
    else snprintf(home, sizeof home, "%s/Library/Application Support/Angel Engine", getenv("HOME") ? getenv("HOME") : "/tmp");
    setenv("ANGEL_HOME", home, 1);
    mkdir(home, 0755);
    snprintf(path, sizeof path, "%s/cache", home); mkdir(path, 0755);
    snprintf(path, sizeof path, "%s/cache/pycache", home); mkdir(path, 0755);
    setenv("PYTHONPYCACHEPREFIX", path, 1);
    setenv("PYTHONNOUSERSITE", "1", 1);
    setenv("PYTHONUTF8", "1", 1);
    if (argc > 1 && python_mode(argv[1])) return Py_BytesMain(argc, argv);
    snprintf(path, sizeof path, "%s/Resources/app", contents);
    if (chdir(path) != 0) return 72;
    char **args = calloc((size_t)argc + 2, sizeof *args);
    int n = 0;
    args[n++] = argv[0];
    args[n++] = "run.py";
    for (int i = 1; i < argc; i++) if (strncmp(argv[i], "-psn", 4) != 0) args[n++] = argv[i];   /* (Finder's old process id) */
    return Py_BytesMain(n, args);
}
"""

MAC_LAUNCHER = '''#!/bin/bash
# (used only when the compiled launcher could not be built)
# Angel Engine launcher: the user's files live outside the app.
CONTENTS="$(cd "$(dirname "$0")/.." && pwd)"
export ANGEL_HOME="${ANGEL_HOME:-$HOME/Library/Application Support/Angel Engine}"
mkdir -p "$ANGEL_HOME/cache/pycache"
export PYTHONPYCACHEPREFIX="$ANGEL_HOME/cache/pycache" PYTHONNOUSERSITE=1 PYTHONUTF8=1
cd "$CONTENTS/Resources/app" || exit 72
args=()
for a in "$@"; do case "$a" in -psn*) ;; *) args+=("$a");; esac; done
exec "$CONTENTS/Resources/python/bin/python3" run.py "${args[@]}"
'''

WIN_LAUNCHER_C = r'''
/* Angel Engine for Windows: loads the bundled Python (python\python312.dll) INTO this program, so Task Manager and the
   taskbar say Angel Engine, not Python. With no arguments it runs the app (app\run.py); given a script or a Python option
   (how the app starts its voice, touch and setup helpers, as sys.executable) it is that Python. The user's files live in
   ANGEL_HOME (%LOCALAPPDATA%\Angel Engine). */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <shellapi.h>
#include <io.h>
#include <stdio.h>
#include <stdlib.h>
#include <wchar.h>
typedef int (*py_main_t)(int, wchar_t **);

static void set_env(const wchar_t *name, const wchar_t *value) {
    /* Both copies of the environment: Windows' own (for the helpers this program starts) and the C runtime's, which Python
       reads for os.environ. This program shares that runtime with Python (/MD), and the runtime copied the environment when
       the program started: SetEnvironmentVariableW alone would leave Python without ANGEL_HOME (it then looked for her
       files in the wrong place). */
    SetEnvironmentVariableW(name, value);
    _wputenv_s(name, value);
}

static void set_default(const wchar_t *name, const wchar_t *value) {
    wchar_t tmp[8];
    if (!GetEnvironmentVariableW(name, tmp, 8)) set_env(name, value);
}

static int python_mode(const wchar_t *a) {
    size_t n = wcslen(a);
    if (n > 3 && _wcsicmp(a + n - 3, L".py") == 0) return 1;
    return a[0] == L'-' && a[1] && a[1] != L'-';
}

static void give_std_handle(DWORD which, DWORD access) {
    /* A windowed program starts with no standard input/output. Give it (and so every helper it starts) the null device,
       as the old console-less python.exe had: writing a log line then goes nowhere instead of failing. */
    HANDLE cur = GetStdHandle(which);
    if (cur != NULL && cur != INVALID_HANDLE_VALUE) return;
    SECURITY_ATTRIBUTES sa = {sizeof sa, NULL, TRUE};
    HANDLE nul = CreateFileW(L"NUL", access, FILE_SHARE_READ | FILE_SHARE_WRITE, &sa, OPEN_EXISTING, 0, NULL);
    if (nul != INVALID_HANDLE_VALUE) SetStdHandle(which, nul);
}

static void give_std_stream(FILE *f, const wchar_t *mode) {
    /* The C runtime read its standard streams when the program started, before give_std_handle: reopen a missing one on the
       null device, so Python (which shares this runtime, ucrtbase: this program is built with /MD) finds sys.stdin/stdout/stderr
       instead of None, as under the console python.exe. */
    if (_fileno(f) < 0) _wfreopen(L"NUL", mode, f);       /* (-2: no stream, in a windowed program) */
}

int WINAPI wWinMain(HINSTANCE h, HINSTANCE p, PWSTR cmdline, int show) {
    wchar_t exe[MAX_PATH], dir[MAX_PATH], home[MAX_PATH], cache[MAX_PATH], app[MAX_PATH], dll[MAX_PATH], py[MAX_PATH], run[MAX_PATH];
    GetModuleFileNameW(NULL, exe, MAX_PATH);
    wcscpy_s(dir, MAX_PATH, exe);
    wchar_t *slash = wcsrchr(dir, L'\\');
    if (slash) *slash = 0;
    if (!GetEnvironmentVariableW(L"ANGEL_HOME", home, MAX_PATH)) {
        if (!GetEnvironmentVariableW(L"LOCALAPPDATA", home, MAX_PATH)) wcscpy_s(home, MAX_PATH, dir);
        wcscat_s(home, MAX_PATH, L"\\Angel Engine");
    }
    CreateDirectoryW(home, NULL);
    swprintf_s(cache, MAX_PATH, L"%s\\cache", home);
    CreateDirectoryW(cache, NULL);
    swprintf_s(cache, MAX_PATH, L"%s\\cache\\pycache", home);
    swprintf_s(py, MAX_PATH, L"%s\\python", dir);
    set_env(L"ANGEL_HOME", home);
    set_env(L"PYTHONHOME", py);
    set_env(L"PYTHONPYCACHEPREFIX", cache);
    set_env(L"PYTHONNOUSERSITE", L"1");
    set_env(L"PYTHONUTF8", L"1");
    set_default(L"ANGEL_BUILD", L"@VARIANT@");
    give_std_handle(STD_INPUT_HANDLE, GENERIC_READ);
    give_std_handle(STD_OUTPUT_HANDLE, GENERIC_WRITE);
    give_std_handle(STD_ERROR_HANDLE, GENERIC_WRITE);
    give_std_stream(stdin, L"r");
    give_std_stream(stdout, L"w");
    give_std_stream(stderr, L"w");
    swprintf_s(dll, MAX_PATH, L"%s\\python312.dll", py);
    HMODULE m = LoadLibraryExW(dll, NULL, LOAD_WITH_ALTERED_SEARCH_PATH);
    py_main_t py_main = m ? (py_main_t)GetProcAddress(m, "Py_Main") : NULL;
    if (!py_main) {
        MessageBoxW(NULL, L"Angel Engine could not load its Python (is the folder complete?).", L"Angel Engine", MB_ICONERROR);
        return 1;
    }
    int argc = 0;
    wchar_t **argv = CommandLineToArgvW(GetCommandLineW(), &argc);
    if (argc > 1 && python_mode(argv[1])) return py_main(argc, argv);
    swprintf_s(app, MAX_PATH, L"%s\\app", dir);
    swprintf_s(run, MAX_PATH, L"%s\\run.py", app);
    SetCurrentDirectoryW(app);
    wchar_t **args = (wchar_t **)calloc((size_t)argc + 2, sizeof *args);
    int n = 0;
    args[n++] = argv[0];
    args[n++] = run;
    for (int i = 1; i < argc; i++) args[n++] = argv[i];
    return py_main(n, args);
}
'''

WIN_LAUNCHER_RC = '''
1 ICON "app.ico"
1 VERSIONINFO
FILEVERSION @V4@
PRODUCTVERSION @V4@
BEGIN
  BLOCK "StringFileInfo"
  BEGIN
    BLOCK "040904b0"
    BEGIN
      VALUE "CompanyName", "Angel Engine"
      VALUE "FileDescription", "Angel Engine"
      VALUE "ProductName", "Angel Engine"
      VALUE "InternalName", "AngelEngine"
      VALUE "OriginalFilename", "AngelEngine.exe"
      VALUE "FileVersion", "@VERSION@"
      VALUE "ProductVersion", "@VERSION@"
    END
  END
  BLOCK "VarFileInfo"
  BEGIN
    VALUE "Translation", 0x409, 1200
  END
END
'''

WIN_LAUNCHER_BAT = '''@echo off
rem Angel Engine launcher (used when the compiled AngelEngine.exe could not be built).
setlocal
if "%ANGEL_HOME%"=="" set "ANGEL_HOME=%LOCALAPPDATA%\\Angel Engine"
if not exist "%ANGEL_HOME%\\cache\\pycache" mkdir "%ANGEL_HOME%\\cache\\pycache"
set "PYTHONPYCACHEPREFIX=%ANGEL_HOME%\\cache\\pycache"
set PYTHONNOUSERSITE=1
set PYTHONUTF8=1
if "%ANGEL_BUILD%"=="" set ANGEL_BUILD=@VARIANT@
cd /d "%~dp0app"
start "" "%~dp0python\\pythonw.exe" run.py %*
'''


def say(msg):
    print(msg, flush=True)


def run(cmd, **kw):
    """Run a command, echo its output, and on failure raise with the tail of that output (CI shows it as an annotation)."""
    say('$ ' + ' '.join(str(c) for c in cmd))
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors='replace', **kw)
    print(r.stdout, flush=True)
    if r.returncode != 0:
        raise RuntimeError('%s exited with %d:\n%s' % (' '.join(str(c) for c in cmd[:4]), r.returncode, (r.stdout or '')[-1500:]))


def copy_app(dest):
    files = [f for f in publish_scan.file_list() if (f.split('/')[0] in APP_DIRS or f in APP_FILES) and not f.startswith('docs/screenshots/')]   # (README pictures stay out of the app)
    for rel in files:
        out = os.path.join(dest, rel)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        shutil.copy2(os.path.join(ROOT, rel), out)
    return len(files)


def download(url, sha256):
    """Fetch url into a new temporary folder, check it, return the file's path."""
    tmp = os.path.join(tempfile.mkdtemp(), url.rsplit('/', 1)[1].replace('%2B', '+'))
    say('downloading ' + url)
    with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'AngelEngine-Build/1'}), timeout=120) as r, open(tmp, 'wb') as f:
        shutil.copyfileobj(r, f)
    with open(tmp, 'rb') as f:
        got = hashlib.file_digest(f, 'sha256').hexdigest()
    say('  %.1f MB, sha256 %s' % (os.path.getsize(tmp) / 1e6, got))
    if got != sha256:
        raise RuntimeError('%s is not the pinned file (sha256 %s, expected %s)' % (url, got, sha256))
    return tmp


def add_readings(pyhome, target, app):
    """The dictionary of kanji readings is built from the free IPAdic sources (tools/build_readings.py), not kept in the repository."""
    data = os.path.join(ROOT, 'engine', 'voice', 'data')
    if not all(os.path.isfile(os.path.join(data, n)) for n in READINGS):
        run([python_exe(pyhome, target), os.path.join(HERE, 'build_readings.py')])
    dest = os.path.join(app, 'engine', 'voice', 'data')
    os.makedirs(dest, exist_ok=True)
    for n in READINGS:
        shutil.copy2(os.path.join(data, n), os.path.join(dest, n))


def add_llama(app):
    """llama.cpp's own Windows build (Vulkan for any graphics card, and the processor): the server, its libraries and its licence."""
    dest = os.path.join(app, 'runtime', 'llama.cpp')
    os.makedirs(dest)
    with zipfile.ZipFile(download(LLAMA_URL, LLAMA_SHA256)) as z:
        for info in z.infolist():
            name = os.path.basename(info.filename)
            if name == 'llama-server.exe' or name.lower().endswith('.dll') or name.upper().startswith('LICENSE'):
                with z.open(info) as src, open(os.path.join(dest, name), 'wb') as out:
                    shutil.copyfileobj(src, out)
    if not os.path.isfile(os.path.join(dest, 'llama-server.exe')):
        raise RuntimeError('llama-server.exe is not in the llama.cpp archive')
    say('llama.cpp: %d files' % len(os.listdir(dest)))


def fetch_python(target, dest):
    """Unpack the pinned standalone Python so that dest/python exists."""
    name = PBS_FILES[target]
    url = 'https://github.com/astral-sh/python-build-standalone/releases/download/%s/%s' % (PBS_TAG, name.replace('+', '%2B'))
    tmp = download(url, PBS_SHA256[target])
    with tarfile.open(tmp) as t:
        t.extractall(dest, filter='data')                       # (the archive's top folder is "python")
    os.remove(tmp)
    return os.path.join(dest, 'python')


def python_exe(pyhome, target):
    return os.path.join(pyhome, 'python.exe') if target.startswith('windows') else os.path.join(pyhome, 'bin', 'python3')


def install_packages(pyhome, target):
    if SKIP_PIP:
        say('(--skip-pip: packages not installed)')
        return
    exe = python_exe(pyhome, target)
    reqs = os.path.join(ROOT, 'requirements.txt')
    extra = COMMON_EXTRA + (MAC_EXTRA if target.startswith('macos') else WIN_EXTRA)
    run([exe, '-m', 'pip', 'install', '--no-warn-script-location', '--disable-pip-version-check', '--no-cache-dir', '-r', reqs] + extra)


def macos_14_only(pyhome):
    """pip picks the build made for the macOS it runs on: MLX has separate ones for 14, 15 and 26, and the newest does not start on an
    older Mac. Take the macOS 14 build (it runs on all of them), then make sure nothing in the app asks for more."""
    site = os.path.join(pyhome, 'lib', 'python3.12', 'site-packages')
    names = ('mlx', 'mlx_metal')
    for d in os.listdir(site):
        if d in names or d.startswith(tuple(n + '-' for n in names)):
            shutil.rmtree(os.path.join(site, d))
    pins = [MAC_EXTRA[0], MAC_EXTRA[0].replace('mlx==', 'mlx-metal==')]
    run([python_exe(pyhome, 'macos-arm64'), '-m', 'pip', 'install', '--disable-pip-version-check', '--no-cache-dir', '--no-deps', '--upgrade', '--target', site,
         '--platform', 'macosx_14_0_arm64', '--python-version', '3.12', '--only-binary=:all:'] + pins)
    shutil.rmtree(os.path.join(site, 'bin'), ignore_errors=True)      # (--target puts their command-line scripts here)
    for d in sorted(os.listdir(site)):
        wheel = os.path.join(site, d, 'WHEEL')
        if os.path.isfile(wheel):
            with open(wheel, encoding='utf-8') as f:
                tags = [int(m) for m in re.findall(r'macosx_(\d+)_', f.read())]
            if tags and min(tags) > 14:
                raise RuntimeError('%s needs macOS %d' % (d, min(tags)))


def prune(root, keep=()):
    """Drop the Python's own test suites and unused GUI libraries (never anything inside site-packages)."""
    removed = 0
    for r, dirs, _files in os.walk(root):
        if os.path.basename(r) == 'site-packages':
            dirs[:] = []
            continue
        for d in list(dirs):
            if d in PRUNE and d not in keep:
                shutil.rmtree(os.path.join(r, d), ignore_errors=True)
                dirs.remove(d)
                removed += 1
    return removed


def leave_no_trace(pyhome, contents):
    """This app is built on somebody's own Mac: drop the packages' command-line scripts (they name the folder they were installed in, and the
    app never runs them) and the compiled caches (never read: the launcher keeps its own), then make sure that folder's name is nowhere."""
    bin_dir = os.path.join(pyhome, 'bin')
    for n in os.listdir(bin_dir):
        if not n.startswith('python'):
            os.remove(os.path.join(bin_dir, n))
    for r, dirs, _files in os.walk(contents):
        if '__pycache__' in dirs:
            shutil.rmtree(os.path.join(r, '__pycache__'))
            dirs.remove('__pycache__')
    marks = [m.encode() for m in {ROOT, os.path.expanduser('~')}]
    for r, _dirs, files in os.walk(contents):
        for n in files:
            p = os.path.join(r, n)
            if os.path.islink(p) or not os.path.getsize(p):
                continue
            with open(p, 'rb') as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
                if any(data.find(m) >= 0 for m in marks):
                    raise RuntimeError('%s contains the path of the folder it was built in' % os.path.relpath(p, contents))


def build_icon_icns(resources):
    brand = os.path.join(ROOT, 'assets', 'brand')
    iconset = tempfile.mkdtemp(suffix='.iconset')
    at = chr(64)
    for n in (16, 32, 128, 256, 512):
        for scale, size in ((1, n), (2, n * 2)):
            src = os.path.join(brand, 'icon_%d.png' % size)
            if os.path.isfile(src):
                shutil.copy2(src, os.path.join(iconset, 'icon_%dx%d%s.png' % (n, n, '' if scale == 1 else at + '2x')))
    subprocess.run(['sips', '-z', '1024', '1024', os.path.join(brand, 'icon_512.png'), '--out', os.path.join(iconset, 'icon_512x512%s2x.png' % at)], check=False)
    subprocess.run(['iconutil', '-c', 'icns', iconset, '-o', os.path.join(resources, 'AppIcon.icns')], check=False)
    shutil.rmtree(iconset, ignore_errors=True)


def build_macos(out, version):
    app = os.path.join(out, NAME + '.app')
    shutil.rmtree(app, ignore_errors=True)
    contents = os.path.join(app, 'Contents')
    macos, resources = os.path.join(contents, 'MacOS'), os.path.join(contents, 'Resources')
    os.makedirs(macos), os.makedirs(resources)
    say('app files: %d' % copy_app(os.path.join(resources, 'app')))
    pyhome = fetch_python('macos-arm64', resources)
    install_packages(pyhome, 'macos-arm64')
    if not SKIP_PIP:
        macos_14_only(pyhome)
    add_readings(pyhome, 'macos-arm64', os.path.join(resources, 'app'))
    say('pruned folders: %d' % prune(pyhome))
    leave_no_trace(pyhome, contents)
    build_icon_icns(resources)
    launcher = os.path.join(macos, MAC_EXE)
    if not build_mac_launcher(launcher, pyhome):
        say('the compiled launcher could not be built here; using the shell script (the menu bar will say Python)')
        with open(launcher, 'w') as f:
            f.write(MAC_LAUNCHER)
    os.chmod(launcher, 0o755)
    info = {'CFBundleName': NAME, 'CFBundleDisplayName': NAME, 'CFBundleIdentifier': BUNDLE_ID, 'CFBundleVersion': version,
            'CFBundleShortVersionString': version, 'CFBundleExecutable': MAC_EXE, 'CFBundleIconFile': 'AppIcon',
            'CFBundlePackageType': 'APPL', 'CFBundleInfoDictionaryVersion': '6.0', 'LSMinimumSystemVersion': '14.0',
            'NSHighResolutionCapable': True, 'LSApplicationCategoryType': 'public.app-category.education',
            'NSMicrophoneUsageDescription': 'Angel Engine listens to you only when you press the microphone button, to turn your speech into text.'}
    with open(os.path.join(contents, 'Info.plist'), 'wb') as f:
        plistlib.dump(info, f)
    run(['codesign', '--force', '--deep', '--sign', '-', app])         # ad hoc: the first start needs System Settings > Open Anyway
    return app


MAC_EXE = NAME                           # Contents/MacOS/Angel Engine: the name Activity Monitor shows for her helpers too


def build_mac_launcher(out, pyhome):
    """Compile MAC_LAUNCHER_C against the bundled libpython (clang, from the Xcode command line tools)."""
    lib = os.path.join(pyhome, 'lib')
    if not shutil.which('clang') or not os.path.isfile(os.path.join(lib, 'libpython3.12.dylib')):
        return False
    src = os.path.join(tempfile.mkdtemp(), 'launcher_macos.c')
    with open(src, 'w') as f:
        f.write(MAC_LAUNCHER_C)
    try:
        run(['clang', '-O2', '-mmacosx-version-min=14.0', '-arch', 'arm64', src, '-o', out, '-L' + lib, '-lpython3.12',
             '-Wl,-rpath,@executable_path/../Resources/python/lib'])
    except RuntimeError:
        return False
    return os.path.isfile(out)


def build_dmg(app, out):
    """The disk image people download: the app next to a shortcut to Applications."""
    stage, dmg = tempfile.mkdtemp(), os.path.join(out, 'AngelEngine-macos-arm64.dmg')
    run(['cp', '-Rc', app, stage])                              # (APFS clone: instant, no second gigabyte)
    os.symlink('/Applications', os.path.join(stage, 'Applications'))
    run(['hdiutil', 'create', '-volname', NAME, '-srcfolder', stage, '-fs', 'HFS+', '-format', 'ULMO', '-ov', dmg])
    shutil.rmtree(stage, ignore_errors=True)
    say('%s: %.0f MB' % (dmg, os.path.getsize(dmg) / 1e6))


def build_windows(out, version, variant='cpu'):
    folder = os.path.join(out, NAME)
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder)
    say('app files: %d' % copy_app(os.path.join(folder, 'app')))
    pyhome = fetch_python('windows-x64', folder)
    install_packages(pyhome, 'windows-x64')
    add_readings(pyhome, 'windows-x64', os.path.join(folder, 'app'))
    add_llama(os.path.join(folder, 'app'))
    say('pruned folders: %d' % prune(pyhome, keep=('tkinter',)))      # (the file picker on Windows: engine/app/pick.py)
    src = os.path.join(tempfile.mkdtemp(), 'launcher_windows.c')
    with open(src, 'w') as f:
        f.write(WIN_LAUNCHER_C.replace('@VARIANT@', variant))
    built = False
    res = []                                  # its name in Task Manager (FileDescription) and its icon, when rc is there
    if shutil.which('rc'):
        rc = WIN_LAUNCHER_RC
        try:
            from PIL import Image
            Image.open(os.path.join(ROOT, 'assets', 'brand', 'icon_256.png')).convert('RGBA').save(
                os.path.join(os.path.dirname(src), 'app.ico'), sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128, 256)], bitmap_format='bmp')
        except Exception:
            rc = rc.replace('1 ICON "app.ico"\n', '')
        v = (version.split('-')[0].split('.') + ['0'] * 4)[:4]
        with open(os.path.join(os.path.dirname(src), 'launcher.rc'), 'w') as f:
            f.write(rc.replace('@V4@', ','.join(x if x.isdigit() else '0' for x in v)).replace('@VERSION@', version or '0'))
        try:
            run(['rc', '/nologo', 'launcher.rc'], cwd=os.path.dirname(src))
            res = ['launcher.res']
        except RuntimeError:
            res = []
    if shutil.which('cl'):
        try:
            run(['cl', '/nologo', '/O2', '/MD', '/DUNICODE', '/D_UNICODE', src, *res, '/Fe:' + os.path.join(folder, 'AngelEngine.exe'), '/link', '/SUBSYSTEM:WINDOWS', 'user32.lib', 'shell32.lib'],
                cwd=os.path.dirname(src))
            built = os.path.isfile(os.path.join(folder, 'AngelEngine.exe'))
        except RuntimeError:
            built = False
    if not built:
        say('AngelEngine.exe could not be compiled here; writing AngelEngine.bat instead')
        with open(os.path.join(folder, 'AngelEngine.bat'), 'w') as f:
            f.write(WIN_LAUNCHER_BAT.replace('@VARIANT@', variant))
    with open(os.path.join(folder, 'README.txt'), 'w') as f:
        f.write(('Angel Engine %s (' + variant.upper() + ' version)\n\nRun AngelEngine.exe (or AngelEngine.bat).\nYour characters, models, settings and chats are kept in %%LOCALAPPDATA%%\\Angel Engine.\n'
                'Windows SmartScreen may warn about an unsigned app: More info > Run anyway.\n') % version)
    return folder


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--target', required=True, choices=sorted(PBS_FILES))
    ap.add_argument('--out', default=os.path.join(ROOT, 'dist'))
    ap.add_argument('--version', default='')
    ap.add_argument('--skip-pip', action='store_true', help='structure test only: do not install the packages')
    ap.add_argument('--dmg', action='store_true', help='macOS: also make the disk image')
    ap.add_argument('--variant', choices=('cpu', 'gpu'), default='cpu', help='Windows: the CPU or the GPU (NVIDIA CUDA) version')
    args = ap.parse_args()
    global SKIP_PIP
    SKIP_PIP = args.skip_pip
    version = args.version
    if not version:
        sys.path.insert(0, ROOT)
        from engine.version import VERSION as version
    out = os.path.abspath(os.path.join(args.out, args.target + ('' if args.target.startswith('macos') else '-' + args.variant)))
    os.makedirs(out, exist_ok=True)
    result = build_macos(out, version) if args.target.startswith('macos') else build_windows(out, version, args.variant)
    if args.dmg:
        build_dmg(result, out)
    size = sum(os.path.getsize(os.path.join(r, f)) for r, _d, fs in os.walk(result) for f in fs if os.path.isfile(os.path.join(r, f))) / 1e9
    say('built %s (%.2f GB)' % (result, size))


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:                                 # on GitHub Actions the reason becomes a public annotation of the run
        import traceback
        text = '%s: %s' % (type(exc).__name__, exc)
        traceback.print_exc()
        if os.environ.get('GITHUB_ACTIONS'):
            print('::error title=build_portable failed::' + text[-1800:].replace('%', '%25').replace('\r', '').replace('\n', '%0A'))
        sys.exit(1)
