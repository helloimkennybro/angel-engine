"""Prepare her voice once, right after a fresh install (the first-run window starts this while the rest downloads): every clip of the
character's voice is encoded by speech.cpp into its one-clip voice file (speechcpp_engine.Voices), the most used emotions first, so
her first replies never wait for one. Without this a reply in an emotion whose clips were not encoded yet waited up to ~20 s.

    python engine/voice/prepare_voice.py            (CHARACTER, ANGEL_HOME, ANGEL_VOICE_GGUF, ANGEL_SPEECH_EXE as the app sets them)

One clip at a time, at the lowest priority (macOS: background QoS, the efficiency cores; Windows: idle priority), two threads.
Prints one JSON line per clip: {"done": i, "total": n, "core": k, "core_done": j} (core: the clips of her common emotions, first). Stopping it at any point is safe: a clip half encoded is a .part file,
and whatever is not prepared here is prepared by the voice server in the background, or when a sentence needs it.
Nothing is sent anywhere; her decoded audio is deleted after each clip.
"""
import json
import os
import signal
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, 'tts'))


def main():
    import speechcpp_engine as sc
    from emotion import EmotionVoice
    if not sc.available():
        print(json.dumps({'skipped': 'speech.cpp or its model is not here'}), flush=True)
        return 0
    stop = threading.Event()                         # Skip / closing the window (SIGTERM): the clip's encoder is stopped too
    if hasattr(signal, 'SIGTERM'):
        signal.signal(signal.SIGTERM, lambda *_: stop.set())
    voice = EmotionVoice(None)
    voices = sc.Voices()
    clips = sc.clip_order(voice)
    core = len(sc.clip_order(voice, common_only=True))   # the clips of her common replies come first; the window waits for those
    left = voices.missing(clips)
    total, done = len(clips), len(clips) - len(left)
    core_left = len(voices.missing(clips[:core]))
    print(json.dumps({'done': done, 'total': total, 'core': core, 'core_done': core - core_left}), flush=True)
    for clip in left:
        if stop.is_set():
            return 0
        try:
            if voices.clip(clip, threads=2, background=True, give_way=stop.is_set) is None:
                return 0
        except Exception as ex:                      # (that clip is encoded on first use instead)
            print(json.dumps({'failed': os.path.basename(clip), 'why': str(ex)[-200:]}), flush=True)
        done += 1
        core_left = max(0, core_left - (clip in clips[:core]))
        print(json.dumps({'done': done, 'total': total, 'core': core, 'core_done': core - core_left}), flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
