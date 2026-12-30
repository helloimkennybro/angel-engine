"""Write characters/<id>/assets.json: the list the asset downloader reads (see docs/PACKAGES.md, "Assets").

    python3 tools/make_assets_manifest.py yuuka --wiki https://bluearchive.fandom.com
    python3 tools/make_assets_manifest.py yuuka --base rig=https://cdn.example/yuuka/rig/ --base rig=https://mirror.example/yuuka/rig/
    (--base can be given more than once for a group: those are mirrors, tried in that order)

Every asset file the character folder has (rig, music, voices/*.ogg, thumb, reference ...; not json/csv/text, which stay in the
repository) is listed with its sha256 and size, so the downloader can verify what it fetches. Links:
  --wiki API-ROOT     voice files are looked up on a MediaWiki wiki by their file name (File:Yuuka_Battle_Damage_1.ogg); the wiki's own
                      CDN link, size and sha1 are used, and a file whose sha1 differs from yours is left without a link (it changed)
  --base GROUP=URL    the link of a file in that group is URL + its path inside the group's folder (rig/a.skel -> URL/a.skel)
Links already in an existing assets.json are kept, so re-running never throws away a link you added by hand.
It also makes sure character.json says  "assets": "assets.json".  Groups: rig, music, voice, art."""
import argparse
import hashlib
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

GAME = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
UA = 'AngelEngine-AssetDownloader/1'
TEXT_EXT = {'.json', '.csv', '.txt', '.md'}
GROUP_OF = {'rig': 'rig', 'music': 'music', 'voices': 'voice'}
DEFAULT_LICENSE = ('Character, art, voice and music: (c) NEXON Games Co., Ltd. / Yostar. Not part of Angel Engine and not '
                   'redistributed by it; downloaded from their public sources for your personal, non-commercial use.')


def digest(path, algo):
    h = hashlib.new(algo)
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def wiki_lookup(api, names):
    """{local file name: {'url', 'sha1', 'size'}} for the names the wiki has."""
    out = {}
    names = list(names)
    for i in range(0, len(names), 40):
        batch = names[i:i + 40]
        q = urllib.parse.urlencode({'action': 'query', 'format': 'json', 'prop': 'imageinfo', 'iiprop': 'url|sha1|size',
                                    'redirects': 1, 'titles': '|'.join('File:' + n for n in batch)})
        req = urllib.request.Request(api.rstrip('/') + '/api.php?' + q, headers={'User-Agent': UA})
        with urllib.request.urlopen(req, timeout=40) as r:
            data = json.load(r)
        by_title = {p['title']: p for p in data.get('query', {}).get('pages', {}).values() if p.get('imageinfo')}
        for n in batch:
            p = by_title.get('File:' + n.replace('_', ' '))
            if p:
                ii = p['imageinfo'][0]
                out[n] = {'url': ii['url'], 'sha1': ii['sha1'], 'size': ii['size']}
        time.sleep(0.3)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('character')
    ap.add_argument('--wiki', help='MediaWiki root (https://bluearchive.fandom.com): look the voice files up there')
    ap.add_argument('--base', action='append', default=[], metavar='GROUP=URL', help='links for a group: URL + file name')
    ap.add_argument('--license', default=None)
    ap.add_argument('--note', default=None)
    a = ap.parse_args()
    folder = os.path.join(GAME, 'characters', a.character)
    if not os.path.isfile(os.path.join(folder, 'character.json')):
        sys.exit('no such character: ' + a.character)
    out_path = os.path.join(folder, 'assets.json')
    old = {}
    if os.path.isfile(out_path):
        with open(out_path, encoding='utf-8') as f:
            old_doc = json.load(f)
        old = {e['path']: e for e in old_doc.get('files', [])}
    else:
        old_doc = {}
    files = []
    for root, _dirs, names in os.walk(folder):
        for n in sorted(names):
            full = os.path.join(root, n)
            rel = os.path.relpath(full, folder).replace(os.sep, '/')
            ext = os.path.splitext(n)[1].lower()
            if (ext in TEXT_EXT or n.startswith('.') or n.endswith('.part') or n.endswith('.ogg.mp3')
                    or n == 'ref_latents.safetensors'                 # derived from the voice: the app rebuilds it (runtime/ref_latents.py)
                    or rel == 'thumb.png'                             # rendered from the rig: tools/make_thumbnail.py
                    or rel.split('/')[0] in ('animations', 'clips', 'reference') or '/clip_metadata/' in '/' + rel):
                continue
            files.append(rel)
    files.sort()
    wiki = {}
    if a.wiki:
        wiki = wiki_lookup(a.wiki, [os.path.basename(f) for f in files if f.endswith('.ogg') and f.split('/')[0] in ('voices', 'music')])
    bases = {}                                                  # group -> [mirror prefixes, in the order given]
    for b in a.base:
        g, _, u = b.partition('=')
        bases.setdefault(g, []).append(u if u.endswith('/') else u + '/')
    entries, linked, drifted = [], 0, []
    for rel in files:
        full = os.path.join(folder, *rel.split('/'))
        top = rel.split('/')[0]
        group = GROUP_OF.get(top, 'art')
        e = {'path': rel, 'urls': [], 'sha256': digest(full, 'sha256'), 'size': os.path.getsize(full), 'group': group}
        prev = old.get(rel)
        if prev and prev.get('sha256') == e['sha256']:
            e['urls'] = list(prev.get('urls') or ([prev['url']] if prev.get('url') else []))
        name = os.path.basename(rel)
        if name in wiki:
            w = wiki[name]
            if w['sha1'] == digest(full, 'sha1'):
                e['urls'] = [w['url']] + [u for u in e['urls'] if u != w['url']]
                e['sha1'] = w['sha1']
            else:
                drifted.append(rel)
        if group in bases and not e['urls']:
            tail = rel.split('/', 1)[1] if '/' in rel else rel
            e['urls'] = [prefix + tail for prefix in bases[group]]
        if not e['urls'] and group in ('music', 'art') and rel not in open(os.path.join(folder, 'character.json'), encoding='utf-8').read():
            print('  left out (no link, and character.json does not name it):', rel)
            continue
        linked += bool(e['urls'])
        entries.append(e)
    doc = {'version': 1, 'license': a.license or old_doc.get('license') or DEFAULT_LICENSE,
           'note': a.note or old_doc.get('note') or '',
           'groups': {'rig': 'Spine rig (the character you see)', 'voice': 'Voice lines (her voice)', 'music': 'Menu music',
                      'art': 'Pictures'},
           'files': entries}
    with open(out_path, 'w', encoding='utf-8') as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
        f.write('\n')
    cj = os.path.join(folder, 'character.json')
    with open(cj, encoding='utf-8') as f:
        text = f.read()
    if '"assets"' not in text:
        new, n = re.subn(r'(\n(\s*)"thumbnail": "[^"]*",)', r'\1\n\2"assets": "assets.json",', text, count=1)
        if not n:
            sys.exit('wrote assets.json, but could not find "thumbnail" in character.json to put "assets" after it: add\n'
                     '  "assets": "assets.json",\nyourself.')
        with open(cj, 'w', encoding='utf-8') as f:
            f.write(new)
        json.loads(new)
    total = sum(e['size'] for e in entries)
    print('%s: %d files, %.1f MB; %d with a link, %d still need one' % (a.character, len(entries), total / 1e6, linked, len(entries) - linked))
    for g in ('rig', 'music', 'voice', 'art'):
        es = [e for e in entries if e['group'] == g]
        if es:
            print('  %-6s %3d files, %6.1f MB, %d without a link' % (g, len(es), sum(e['size'] for e in es) / 1e6, sum(1 for e in es if not e['urls'])))
    if drifted:
        print('  these differ from the wiki copy (changed there, or yours was edited), left without a link:', ', '.join(drifted[:8]))


if __name__ == '__main__':
    main()
