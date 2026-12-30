"""Build the Japanese reading dictionary (engine/voice/data/readings.db + matrix.npy).

Downloads the IPAdic source files (mecab-ipadic, free licence in COPYING) straight from GitHub into
engine/voice/data/_raw, compiles them to a sqlite file plus the connection-cost matrix, then deletes _raw.
No Python package needed: the reader is engine/voice/readings.py (stdlib + numpy).

    python3 tools/build_readings.py [--keep-raw]
"""
import csv
import os
import shutil
import sqlite3
import subprocess
import sys
import urllib.request

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, 'engine', 'voice', 'data')
RAW = os.path.join(DATA, '_raw')
BASE = 'https://raw.githubusercontent.com/taku910/mecab/master/mecab-ipadic/'
# Light by design (the user: "extremely light in the megs"): of the big proper-noun lists (places, organisations,
# names: ~60% of the size) only the common entries are kept; readings_overrides.json covers names the app needs.
CSVS = ['Adj', 'Adnominal', 'Adverb', 'Auxil', 'Conjunction', 'Filler', 'Interjection', 'Noun.adjv', 'Noun.adverbal',
        'Noun', 'Noun.demonst', 'Noun.nai', 'Noun.number', 'Noun.others', 'Noun.verbal', 'Others', 'Postp-col',
        'Postp', 'Prefix', 'Suffix', 'Symbol', 'Verb', 'Noun.place', 'Noun.name', 'Noun.org', 'Noun.proper']
BIG = {'Noun.place', 'Noun.name', 'Noun.org', 'Noun.proper'}    # proper nouns: only the common ones (low word cost)
BIG_MAX_COST = 5500
OTHER = ['matrix.def', 'COPYING']


def download():
    os.makedirs(RAW, exist_ok=True)
    for name in [f'{c}.csv' for c in CSVS] + OTHER:
        path = os.path.join(RAW, name)
        if not os.path.exists(path) or not os.path.getsize(path):
            print('download', name)
            urllib.request.urlretrieve(BASE + name, path)


def is_kana(s):
    return all('぀' <= c <= 'ヿ' or c == 'ー' for c in s)


def main():
    download()
    out_db = os.path.join(DATA, 'readings.db')
    if os.path.exists(out_db):
        os.remove(out_db)
    best = {}
    for c in CSVS:
        with open(os.path.join(RAW, f'{c}.csv'), encoding='euc-jp', errors='replace', newline='') as f:
            for row in csv.reader(f):
                if len(row) < 13:
                    continue
                surface, left, right, cost = row[0], int(row[1]), int(row[2]), int(row[3])
                if c in BIG and cost > BIG_MAX_COST:
                    continue
                reading = row[11] if row[11] != '*' else ''
                pron = row[12] if row[12] != '*' else reading
                key = (surface, left, right)
                if key not in best or cost < best[key][0]:
                    best[key] = (cost, reading, pron)
    db = sqlite3.connect(out_db)
    db.execute('create table words(surface text, l int, r int, cost int, reading text, pron text)')
    db.executemany('insert into words values (?,?,?,?,?,?)',
                   [(s, l, r, c, '' if is_kana(s) and rd == '' else rd, pr) for (s, l, r), (c, rd, pr) in best.items()])
    db.execute('create index ix on words(surface)')
    db.execute('create table meta(key text, value text)')
    db.execute('insert into meta values (?, ?)', ('maxlen', str(max(len(s) for s, _, _ in best))))
    db.commit()
    db.execute('vacuum')
    db.close()
    with open(os.path.join(RAW, 'matrix.def')) as f:
        n_r, n_l = map(int, f.readline().split())
        m = np.zeros((n_r, n_l), dtype=np.int16)
        for line in f:
            r, l, cost = line.split()
            m[int(r), int(l)] = int(cost)
    np.save(os.path.join(DATA, 'matrix.npy'), m)
    shutil.copy(os.path.join(RAW, 'COPYING'), os.path.join(DATA, 'IPADIC_LICENSE.txt'))
    shutil.copy(os.path.join(ROOT, 'tools', 'readings_overrides.json'), os.path.join(DATA, 'readings_overrides.json'))
    print('words', len(best), 'db MB', round(os.path.getsize(out_db) / 1e6, 1), 'matrix', m.shape)
    if '--keep-raw' not in sys.argv:
        shutil.rmtree(RAW)


if __name__ == '__main__':
    main()
