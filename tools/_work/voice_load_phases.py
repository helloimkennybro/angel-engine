"""One-shot: phase timing of TTSEngine.__init__ (no audio). Run via run1.sh only."""
import os, sys, time, cProfile, pstats
GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.join(GAME, 'engine', 'voice')); sys.path.insert(0, os.path.join(GAME, 'engine', 'voice', 'tts'))
os.chdir(GAME); os.environ.setdefault('CHARACTER', 'yuuka')
t = time.perf_counter()
import torch                                   # noqa
print('import torch %.1fs' % (time.perf_counter() - t)); t = time.perf_counter()
import tts_engine                              # noqa
print('import tts_engine %.1fs' % (time.perf_counter() - t))
pr = cProfile.Profile(); pr.enable()
eng = tts_engine.TTSEngine()
pr.disable()
print('TTSEngine total %.1fs' % eng.load_seconds)
st = pstats.Stats(pr); st.sort_stats('cumulative').print_stats(18)
