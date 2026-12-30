#!/usr/bin/env python3
"""Build a character's voice dataset description from a Wuthering Waves wiki voicelines page (Fandom / MediaWiki).

    python3 tools/make_wiki_voice.py camellia --page Camellya/Voicelines/Japanese [--wiki https://wutheringwaves.fandom.com]

It asks the wiki's own API which audio files the page uses and for each file's address, size and sha1, reads the page's tables for the
Japanese text, romaji and English of every line, then writes (inside characters/<id>/ only):

  assets.json                     the files as group "voice" with their wiki links (the asset downloader fetches them; nothing is hosted here)
  voices/clip_metadata/manifest.json   one entry per clip (title, emotion, flags; durations come from --measure). Measurements only: publishable
  voices/clip_metadata/transcripts.json  the page's Japanese text, romaji and English per clip. Stays local (the wiki's text is CC BY-SA)
  voices/voice.json               emotion -> reference clips, only if it does not exist yet (the picks come from each line's text and are
                                  marked as not confirmed by listening, exactly like the other characters')

Existing entries of assets.json that are not voice files (a manual archive source, the rig ...) are kept. Run the asset downloader afterwards;
`--hashes` then adds the sha256 of every file that arrived and passed its sha1. Links, sizes and hashes only ever come from the wiki and from
the bytes themselves. Stdlib only."""
import argparse
import hashlib
import json
import os
import re
import sys
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
GAME = os.path.dirname(HERE)
UA = {'User-Agent': 'AngelEngine-AssetDownloader/1'}
# The wiki's "Combat VO" template names its rows by a short key; the files are named by the full phrase.
COMBAT = {'chest': 'Supply Chest', 'enemynear': 'Enemies Near', 'esummon': 'Echo Summon', 'etransform': 'Echo Transform',
          'fallen': 'Fallen', 'glider': 'Glider', 'hit': 'Hit', 'injured': 'Injured', 'introoutro': 'Intro & Outro Skills',
          'resliberation': 'Resonance Liberation', 'resskill': 'Resonance Skill', 'sensor': 'Sensor'}
# emotion of each kind of line, from what the line IS (greeting, a hit, a farewell ...), not from how it sounds
KIND_EMOTION = {'Thoughts': 'warm', 'Hobby': 'curious', 'Trouble': 'concerned', 'Favorite Food': 'happy', 'Disliked Food': 'disappointed',
                'Ideals': 'confident', 'Chat': 'playful', 'About': 'amused', 'Birthday': 'happy', 'Idle': 'neutral',
                'Self-Introduction': 'confident', 'Greeting': 'warm', 'Join Team': 'confident', 'Ascension': 'warm',
                'Resonance Skill': 'confident', 'Resonance Liberation': 'excited', 'Intro & Outro Skills': 'stern', 'Hit': 'playful',
                'Injured': 'amused', 'Fallen': 'sad', 'Echo Summon': 'excited', 'Echo Transform': 'playful', 'Enemies Near': 'concentrating',
                'Glider': 'relieved', 'Sensor': 'playful', 'Supply Chest': 'happy'}


# emotions some characters have and the first voice.json does not: a delivery description of the emotion only
EXTRA_CAPTIONS = {'sad': '悲しそうに、沈んだ声で、静かに話している。',
                  'yandere': '低く落ち着いた声で、微笑みを含んだまま、ぞっとするほど優しくささやくように話している。'}
# emotions whose clips are picked by hand (the wiki has no line *type* for them): the possessive, dark-sweet lines
EXTRA_PICKS = {'yandere': ['Resonance_Liberation_02', 'Thoughts_IV', 'Resonance_Skill_07']}


def api(wiki, **q):
    url = wiki.rstrip('/') + '/api.php?' + urllib.parse.urlencode(dict(q, format='json'))
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
        return json.load(r)


def clean(text):
    """Page markup -> plain text: {{Extra Effect|word|...}} keeps `word`, [[a|b]] keeps b, <br /> goes."""
    text = re.sub(r'\{\{[^|{}]*\|([^|{}]*)(?:\|[^{}]*)?\}\}', r'\1', text)
    text = re.sub(r'\[\[(?:[^\]|]*\|)?([^\]]*)\]\]', r'\1', text)
    return re.sub(r'<[^>]+>', '', text).strip()


def parse(wikitext, character, lang):
    rows = {}
    for m in re.finditer(r'^\|(vo_\d+_\d+)_(\w+)\s*=\s*(.*)$', wikitext, re.M):
        rows.setdefault(m.group(1), {})[m.group(2)] = m.group(3).strip()
    out = []
    for key, r in rows.items():
        name = r.get('file', '').replace('{character}', character).replace('{language}', lang).strip()
        if name:
            out.append({'file': name.replace(' ', '_'), 'title': clean(r.get('subtitle') or r.get('title') or ''), 'ja': clean(r.get('tx', '')),
                        'romaji': clean(r.get('rm', '')), 'en': clean(r.get('tl', '')), 'intimacy': r.get('intimacy', '')})
    combat = wikitext[wikitext.index('==Combat==') + 10:] if '==Combat==' in wikitext else ''
    for m in re.finditer(r'^\|(\w+?)_(\d+)_tx\s*=\s*(.*)$', combat, re.M):
        kind, n = COMBAT.get(m.group(1)), int(m.group(2))
        if not kind:
            continue
        get = lambda suffix: (re.search(r'^\|%s_%d_%s\s*=\s*(.*)$' % (m.group(1), n, suffix), combat, re.M) or [None, ''])[1]
        out.append({'file': '%s%s_%s_%02d.ogg' % (character, lang, kind.replace(' ', '_'), n),
                    'title': '%s %d' % (kind, n), 'ja': clean(m.group(3)), 'romaji': clean(get('rm')), 'en': clean(get('tl')), 'intimacy': ''})
    return out


def kind_of(title):
    for k in sorted(KIND_EMOTION, key=len, reverse=True):
        if title.lower().startswith(k.lower()):
            return k
    return None


def build(cid, wiki, page, character, lang):
    folder = os.path.join(GAME, 'characters', cid)
    if not os.path.isfile(os.path.join(folder, 'character.json')):
        sys.exit('characters/%s/character.json not found' % cid)
    images = api(wiki, action='parse', page=page, prop='images')['parse']['images']
    ogg = [x for x in images if x.lower().endswith('.ogg')]
    info = {}
    for i in range(0, len(ogg), 40):
        d = api(wiki, action='query', titles='|'.join('File:' + x for x in ogg[i:i + 40]), prop='imageinfo', iiprop='url|sha1|size|mime')
        for p in d['query']['pages'].values():
            ii = (p.get('imageinfo') or [None])[0]
            if ii:
                info[p['title'][5:].replace(' ', '_')] = ii
    text = api(wiki, action='parse', page=page, prop='wikitext')['parse']['wikitext']['*']
    lines = {x['file']: x for x in parse(text, character, lang)}
    # a file the page uses but no table row describes keeps its name only
    missing_text = [f for f in info if f not in lines]
    entries, manifest, texts = [], {}, {}
    for f in sorted(info):
        ii = info[f]
        entries.append({'path': 'voices/' + f, 'urls': [ii['url']], 'sha1': ii['sha1'], 'size': int(ii['size']), 'group': 'voice'})
        row = lines.get(f, {})
        manifest[f] = {'title': row.get('title', ''), 'emotion': KIND_EMOTION.get(kind_of(row.get('title', '')) or '', ''), 'intensity': '',
                       'notes': '', 'verified': '', 'has_text': bool(row.get('ja')), 'source': '%s/wiki/%s' % (wiki.rstrip('/'), page)}
        texts[f] = {'transcript_ja': row.get('ja', ''), 'romaji': row.get('romaji', ''), 'translation_en': row.get('en', '')}
    # assets.json: keep everything that is not a voice file
    path = os.path.join(folder, 'assets.json')
    a = json.load(open(path, encoding='utf-8')) if os.path.isfile(path) else {'version': 1, 'files': []}
    old = {e['path']: e for e in a.get('files', []) if e.get('group') == 'voice'}
    for e in entries:                                          # keep a sha256 that is already known and still matches
        o = old.get(e['path'])
        if o and o.get('sha1') == e['sha1'] and o.get('sha256'):
            e['sha256'] = o['sha256']
    a['files'] = [e for e in a.get('files', []) if e.get('group') != 'voice'] + entries
    a.setdefault('groups', {})['voice'] = 'Her Japanese voice lines (the wiki page %s)' % page
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(a, f, ensure_ascii=False, indent=1)
        f.write('\n')
    mdir = os.path.join(folder, 'voices', 'clip_metadata')
    os.makedirs(mdir, exist_ok=True)
    # the wiki's text (Fandom: CC BY-SA) stays on this machine in transcripts.json: the manifest the engine reads, and the one that gets
    # published, holds measurements only
    with open(os.path.join(mdir, 'transcripts.json'), 'w', encoding='utf-8') as f:
        json.dump(texts, f, ensure_ascii=False, indent=1)
        f.write('\n')
    with open(os.path.join(mdir, 'manifest.json'), 'w', encoding='utf-8') as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
        f.write('\n')
    return folder, entries, manifest, texts, missing_text


def write_voice_json(folder, manifest, texts, character, lang):
    path = os.path.join(folder, 'voices', 'voice.json')
    if os.path.exists(path):
        return False
    by_emotion = {}
    for f, m in manifest.items():
        if m['emotion'] and m.get('has_text'):
            by_emotion.setdefault(m['emotion'], []).append(f)
    neutral = sorted(by_emotion.get('neutral', [])) or sorted(manifest)[:3]
    ref = lambda f: f[len(character + lang) + 1:-4]            # Camellya_JA_Idle_I.ogg -> Idle_I
    captions = _captions()
    doc = {'_about': 'Emotion -> voice for Irodori-TTS. refs: zero-shot reference clips (voices/%s%s_<ref>.ogg): the lines whose kind says the '
                     'emotion (a greeting is warm, a fallen line sad ...). NOT confirmed by listening: tune them in the Studio > Voice tab. They go '
                     'first in the reference, topped up with her neutral clips to ~_ref_seconds so the voice stays hers. caption: Japanese delivery '
                     'description (emotion only, never the voice itself).' % (character, lang),
           '_ref_seconds': 30.0, '_clip_name': '%s%s_%%s.ogg' % (character, lang),
           '_warmup': next((t['transcript_ja'] for f, t in texts.items() if manifest[f]['title'] == 'Greeting' and t['transcript_ja']), '')}
    for emo in captions:
        refs = sorted(by_emotion.get(emo, []))[:3] or neutral[:3]
        picks = [x for x in EXTRA_PICKS.get(emo, []) if '%s%s_%s.ogg' % (character, lang, x) in manifest]
        doc[emo] = {'refs': picks or [ref(x) for x in refs], 'caption': captions[emo], 'emoji': None}
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
        f.write('\n')
    return True


def _captions():
    """Emotion -> Japanese delivery description, from the first character that has a voice.json (they describe the emotion, never the voice)."""
    chars = os.path.join(GAME, 'characters')
    for cid in sorted(os.listdir(chars)):
        p = os.path.join(chars, cid, 'voices', 'voice.json')
        if os.path.isfile(p):
            d = json.load(open(p, encoding='utf-8'))
            caps = {k: v.get('caption') for k, v in d.items() if isinstance(v, dict) and 'refs' in v}
            return {**EXTRA_CAPTIONS, **caps}
    sys.exit('no voice.json to take the emotion captions from; add one first')


def measure(cid):
    """Add each downloaded clip's duration and quality flags (short / clipped / quiet / long_silence) to the manifest: the emotion layer
    only uses clean clips longer than 2 s as fillers for the reference. Measured from the audio itself with the engine's own decoder
    (engine/voice/tts/runtime/audio_io.py: ffmpeg from imageio-ffmpeg), so run it with the app's Python."""
    import numpy as np
    sys.path.insert(0, os.path.join(GAME, 'engine', 'voice', 'tts', 'runtime'))
    import audio_io
    folder = os.path.join(GAME, 'characters', cid, 'voices')
    path = os.path.join(folder, 'clip_metadata', 'manifest.json')
    man = json.load(open(path, encoding='utf-8'))
    n = 0
    for f, m in man.items():
        p = os.path.join(folder, f)
        if not os.path.isfile(p):
            continue
        sr = audio_io.SR
        x = audio_io.load(p, sr)
        flags = []
        dur = len(x) / sr
        if dur < 1.0:
            flags.append('short')
        if float(np.max(np.abs(x))) >= 0.999:
            flags.append('clipped')
        if float(np.sqrt(np.mean(x * x))) < 0.01:
            flags.append('quiet')
        win = int(0.05 * sr)
        if len(x) > win:
            rms = np.sqrt(np.convolve(x * x, np.ones(win) / win, mode='valid'))[::win]
            quiet = rms < 0.1 * (rms.max() + 1e-9)
            run = best = 0
            for q in quiet:
                run = run + 1 if q else 0
                best = max(best, run)
            if best * 0.05 > 1.2:
                flags.append('long_silence')
        m['duration'] = round(dur, 2)
        m['auto_flags'] = flags
        n += 1
    with open(path, 'w', encoding='utf-8') as fh:
        json.dump(man, fh, ensure_ascii=False, indent=1)
        fh.write('\n')
    clean = sum(1 for m in man.values() if m.get('duration', 0) > 2.0 and not m.get('auto_flags'))
    print('measured %d clips; %d are clean and longer than 2 s' % (n, clean))


def add_hashes(cid):
    folder = os.path.join(GAME, 'characters', cid)
    path = os.path.join(folder, 'assets.json')
    a = json.load(open(path, encoding='utf-8'))
    done = bad = 0
    for e in a['files']:
        if e.get('group') != 'voice':
            continue
        p = os.path.join(folder, *e['path'].split('/'))
        if not os.path.isfile(p):
            continue
        data = open(p, 'rb').read()
        if e.get('sha1') and hashlib.sha1(data).hexdigest() != e['sha1']:
            bad += 1
            continue
        e['sha256'] = hashlib.sha256(data).hexdigest()
        done += 1
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(a, f, ensure_ascii=False, indent=1)
        f.write('\n')
    print('sha256 added to %d files; %d files did not match their wiki sha1 and were skipped' % (done, bad))


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('character', help='characters/<id>')
    ap.add_argument('--page', default='Camellya/Voicelines/Japanese')
    ap.add_argument('--wiki', default='https://wutheringwaves.fandom.com')
    ap.add_argument('--name', default='Camellya', help='the wiki file prefix (Camellya_JA_...)')
    ap.add_argument('--lang', default='_JA')
    ap.add_argument('--measure', action='store_true', help='only add durations and quality flags to the manifest (after the files are downloaded)')
    ap.add_argument('--hashes', action='store_true', help='only add sha256 to downloaded voice files that match their wiki sha1')
    a = ap.parse_args()
    if a.measure:
        measure(a.character)
        sys.exit(0)
    if a.hashes:
        add_hashes(a.character)
        sys.exit(0)
    folder, entries, manifest, texts, missing_text = build(a.character, a.wiki, a.page, a.name, a.lang)
    made = write_voice_json(folder, manifest, texts, a.name, a.lang)
    total = sum(e['size'] for e in entries)
    print('%d voice files, %.1f MB; %d with text; voice.json %s' % (len(entries), total / 1e6, sum(1 for m in manifest.values() if m['has_text']),
                                                                    'written' if made else 'kept'))
    if missing_text:
        print('no table row for:', ', '.join(missing_text))
