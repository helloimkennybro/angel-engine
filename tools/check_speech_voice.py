"""Checks runtime/speech_voice.join: her clips encoded one at a time and joined must give the same bytes as speech.cpp
making the voice file from all of them at once (CPU encoder). Uses the happy set (3 clips); one short run.

    python3 tools/check_speech_voice.py
"""
import hashlib
import os
import subprocess
import sys
import tempfile

GAME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(GAME, 'engine', 'voice', 'tts'), os.path.join(GAME, 'engine', 'voice')]
from runtime import speech_voice  # noqa: E402
import speechcpp_engine as sc  # noqa: E402


def main():
    from emotion import EmotionVoice
    refs = EmotionVoice(None).resolve('happy', 0.6)['refs']
    tmp = tempfile.mkdtemp()
    wavs = [sc.as_wav(r, os.path.join(tmp, 'wav')) for r in refs]
    whole = os.path.join(tmp, 'whole.voice.gguf')
    subprocess.run([sc.EXE, 'voice', sc.GGUF, *wavs, whole], check=True, env=sc.ENV, capture_output=True)
    ones = []
    for i, w in enumerate(wavs):
        p = os.path.join(tmp, f'one{i}.voice.gguf')
        subprocess.run([sc.EXE, 'voice', sc.GGUF, w, p], check=True, env=sc.ENV, capture_output=True)
        ones.append(p)
    joined = os.path.join(tmp, 'joined.voice.gguf')
    speech_voice.join(ones, joined)
    h = [hashlib.sha256(open(p, 'rb').read()).hexdigest() for p in (whole, joined)]
    print('whole ', h[0], os.path.getsize(whole))
    print('joined', h[1], os.path.getsize(joined))
    print('SAME BYTES' if h[0] == h[1] else 'DIFFERENT')
    return 0 if h[0] == h[1] else 1


if __name__ == '__main__':
    sys.exit(main())
