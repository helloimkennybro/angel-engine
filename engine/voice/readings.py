"""Japanese readings from the bundled IPAdic dictionary (engine/voice/data, built by tools/build_readings.py).

    to_hiragana(text)  kanji replaced by their dictionary reading, everything else untouched (what the voice speaks)
    lipsync_kana(text) the whole text as hiragana pronunciation (は→わ, ー kept) for lip-sync

Segmentation is a Viterbi search over word costs + connection costs (the MeCab model), pure stdlib + numpy.
"""
import json
import os
import sqlite3
import threading

import numpy as np

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data')
_lock = threading.Lock()
_state = {}


def _load():
    with _lock:
        if not _state:
            db_path, m_path = os.path.join(DATA, 'readings.db'), os.path.join(DATA, 'matrix.npy')
            if not (os.path.exists(db_path) and os.path.exists(m_path)):
                raise FileNotFoundError('reading dictionary missing: run tools/build_readings.py')
            db = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True, check_same_thread=False)
            _state['db'] = db
            _state['m'] = np.load(m_path, mmap_mode='r')
            _state['maxlen'] = int(db.execute("select value from meta where key='maxlen'").fetchone()[0])
            unk = db.execute("select l, r from words where surface='人' order by cost limit 1").fetchone()
            _state['unk'] = unk or (1285, 1285)
            ov = os.path.join(DATA, 'readings_overrides.json')
            _state['over'] = json.load(open(ov, encoding='utf-8')) if os.path.exists(ov) else {}
    return _state


def _kata_to_hira(s):
    return ''.join(chr(ord(c) - 0x60) if 'ァ' <= c <= 'ヶ' else c for c in s)


def _has_kanji(s):
    return any('一' <= c <= '鿿' or c in '々〆ヶ' for c in s)


def _tokens(text):
    """Best segmentation: list of (surface, reading, pron) (katakana; reading '' for kana-only/unknown)."""
    st = _load()
    db, m, maxlen, (unk_l, unk_r) = st['db'], st['m'], min(st['maxlen'], 24), st['unk']
    n = len(text)
    # ends[i] = candidates ending at i: (cost, prev_index, start, surface, reading, pron, right_id)
    ends = [[] for _ in range(n + 1)]
    ends[0] = [(0, None, 0, '', '', '', 0)]
    cache = {}
    for i in range(n):
        if not ends[i]:
            continue
        subs = [text[i:i + k] for k in range(1, min(maxlen, n - i) + 1)]
        rows = db.execute(f"select surface,l,r,cost,reading,pron from words where surface in ({','.join('?' * len(subs))})",
                          subs).fetchall()
        cands = [(s, l, r, c, rd, pr) for s, l, r, c, rd, pr in rows]
        for w, rd in st['over'].items():                 # hand-corrected words always win
            if text.startswith(w, i):
                kata = ''.join(chr(ord(c) + 0x60) if '\u3041' <= c <= '\u3096' else c for c in rd)
                cands.append((w, unk_l, unk_r, -30000, kata, kata))
        if not any(len(s) == 1 for s, *_ in cands):     # unknown character: keep it, at a high cost
            cands.append((text[i], unk_l, unk_r, 12000, '', ''))
        for s, l, r, c, rd, pr in cands:
            j = i + len(s)
            best = None
            for k, (pc, _pi, _ps, _s, _rd, _pr, pr_id) in enumerate(ends[i]):
                tot = pc + c + int(m[pr_id, l])
                if best is None or tot < best[0]:
                    best = (tot, k)
            ends[j].append((best[0], (i, best[1]), i, s, rd, pr, r))
    # connect to EOS (id 0)
    final = min(range(len(ends[n])), key=lambda k: ends[n][k][0] + int(m[ends[n][k][6], 0]))
    out, pos, k = [], n, final
    while pos > 0:
        cost, prev, start, s, rd, pr, r = ends[pos][k]
        out.append((s, rd, pr))
        pos, k = prev
    return out[::-1]


def to_hiragana(text):
    """Kanji → hiragana readings (dictionary + context); kana, latin, digits, punctuation untouched."""
    if not _has_kanji(text):
        return text
    out = []
    for s, rd, _pr in _tokens(text):
        out.append(_kata_to_hira(rd) if rd and _has_kanji(s) else s)
    return ''.join(out)


def lipsync_kana(text):
    """Whole text as hiragana pronunciation (the sound, not the spelling): 今日は → きょーわ."""
    out = []
    for s, rd, pr in _tokens(text):
        out.append(_kata_to_hira(pr.replace('’', '')) if pr else s)
    return ''.join(out)
