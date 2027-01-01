# Character packages

Settings > Library lists characters as picture cards. **Install** downloads one, **Use** switches to it, **Remove** deletes it
(asks twice), **Add file** installs a package zip you already have. Yuuka and Pajama Yuuka ship with the app as json only (their art, voice and music are downloaded; see *Assets* below) and stay.

A package is **data only**. The installer unpacks json, images, audio, Spine rig files (`.skel`, `.atlas`) and `.safetensors`
voice files, and refuses everything else (`.py`, scripts, libraries, links inside the zip, paths that climb out of the folder).
Installing a package cannot run code. Each download resumes if it stops, is checked against its sha256, is unpacked into a
staging folder and checked (the `character.json` loads, every file it names exists, an outfit's parent character is installed)
before anything is moved into `characters/`. A package that fails leaves `characters/` untouched.

## Making one

1. Build the character as a folder under `characters/<id>/` (see `engine/pack.py`): `character.json`, `rig/`, `voices/`, `lines.json`,
   `thumb.png` (the card picture) ...
2. `python3 tools/pack_character.py <id> --url https://where/you/host/<id>.zip`
   writes `<id>.zip` and prints its catalog entry (with the sha256 and size filled in).
3. Host the zip anywhere that serves **https**. Fill in the entry's summary, author, license (who owns the art, voice and music),
   `preview` (a picture URL, up to 3 MB) and add it to a catalog file.

An outfit of an existing character sets `"extends": "<parent id>"` in its `character.json` (like Pajama Yuuka). The parent has to
be installed first.

## Category, colours and docks (1.2)

**Category.** `package.json` (and a catalog entry) names the character's category: the game or series she is from, or `"Original"`.
The Library shows one pill per category above the cards, and search matches it too. A package without one is sorted by its tags
(`blue archive`, `wuthering-waves`, `original`), else under "Other".

```json
"category": "Blue Archive"
```

**Colours.** `character.json` `"theme": {"accent": "#3E8BE8"}` is her colour. The interface takes it while she is on screen (the
first swatch in Settings > Appearance, on by default); a colour the user picks themselves turns that off. An outfit may have its own
(Pajama Yuuka is violet).

**Docks.** Small apps that belong to her, each a round button under the gear that opens a panel on the right. The engine ships the
dock *types*; a character only fills them in with JSON, so a package never brings code:

```json
"docks": [
  {"type": "messenger", "title": "MomoTalk", "icon": "chat",
   "hint": "Sensei messaged you on MomoTalk, the messenger app everyone in Kivotos uses.",
   "placeholder": "Message Yuuka", "empty": "Text her. She answers like a text, without speaking.",
   "style": {"header": "#F78FA7", "header_text": "#FFFFFF", "background": "#EEF2F6",
             "her_bubble": "#4C5B6F", "her_text": "#FFFFFF", "my_bubble": "#4A8AD8", "my_text": "#FFFFFF"}},
  {"type": "ledger", "id": "seminar_ledger", "title": "Seminar Ledger", "icon": "ledger", "currency": "¥", "budget": 30000,
   "hello": "[warm 0.3] 今月の支出、ちゃんと記録してくださいね。",
   "lines": {"fine": ["[warm 0.4] ..."], "careful": ["[concerned 0.4] ..."], "near": ["[stern 0.45] ..."], "over": ["[stern 0.5] ..."]}}
]
```

| type | what it is |
|---|---|
| `messenger` | a phone messenger with her: the same conversation as the chat, but a message typed here is a text. Her brain is told so (`hint` is added to the engine's own texting note), she answers in short bubbles, one per line, and does not say it out loud. |
| `ledger` | an expense book: amounts and what they were for, this month's total against `budget`. After each entry she says one of `lines` (by how much of the budget is gone: under half `fine`, from half `careful`, from 85% `near`, over `over`) in her own voice. Kept in `data/docks/<id>.json`, so her outfits share one book. |

`icon` is one of `chat`, `note`, `ledger`, `star`. Up to 4 docks. Her lines use her own emotion tags, like `lines.json`.
An outfit (`"extends"`) has her docks unless it lists its own.

## Catalog file

```json
{"version": 1, "packages": [
  {"id": "some_character", "name": "Display name", "variant": "Normal", "kind": "2d", "version": "1.0",
   "summary": "One line.", "author": "Who made it", "license": "Who owns the art, voice, music", "tags": ["spine"],
   "preview": "https://host/some_character_preview.png",
   "download": {"zip": {"url": "https://host/some_character.zip", "sha256": "...", "size": 12345678}}}
]}
```

Instead of one zip, `"download": {"files": [{"path": "rig/x.skel", "url": "https://...", "sha256": "...", "size": 1}, ...]}` lists each
file with its own link, so heavy files can live on a CDN while the catalog stays small.

Point the app at a catalog by putting its URL in `data/packages/config.json` as `{"catalog_url": "https://.../catalog.json"}`
(Library > Refresh fetches it). Without a catalog URL the app uses only its built-in list and never touches the network.
With one, the app also asks it for new packages in the background: once at start and every 10 minutes (`PackageManager.POLL_S`), keeps
the last good list if a fetch fails, and shows one notice ("New character in the library: ...") for a package that appears while it
runs.

## Rules the installer enforces

| Rule | Why |
|---|---|
| https links only (plus file:// for local testing with `ANGEL_PKG_ALLOW_LOCAL=1`) | no plain-text downloads, a catalog cannot point the app at local services |
| data file types only | a package can never carry code |
| 2 GiB unpacked, 5000 files, no zip bombs, no links in the zip | a damaged or hostile zip cannot fill the disk |
| the sha256 must match when the catalog gives one | a changed or damaged file is refused |
| bundled characters cannot be removed or replaced; the character in use, and a parent of an installed outfit, cannot be removed | so Remove never breaks the app |
| Remove keeps `data/overrides/<id>.json` (your own tweaks) | reinstalling brings your edits back |

## Assets: json in the repository, files from links

The repository (and the Library) only has to host small json files. A character's `character.json` says where its art, rig, voice
and music are, and the **asset downloader** fetches them. This is how Hayase Yuuka ships: the engine does not contain her art,
voice or music (they belong to Nexon Games / Yostar); her json points at their public sources.

```json
"assets": "assets.json"                       a manifest in the character's folder, or
"assets": "https://cdn.example/yuuka.json"    a manifest on a CDN (relative links inside it resolve against that link), or
"assets": {"files": [...]}                    the manifest inline
```

Manifest (`assets.json`):

```json
{"version": 1, "base_url": "https://cdn.example/yuuka/",
 "license": "who owns it; shown before the download", "note": "anything else the user should read first",
 "groups": {"rig": "Spine rig", "voice": "Voice lines"},
 "files": [{"path": "rig/Yuuka_home.skel", "url": "https://...", "sha256": "...", "size": 391554, "group": "rig"},
           {"path": "voices/Yuuka_Gachaget.ogg", "urls": ["https://mirror-1/...", "https://mirror-2/..."], "sha1": "..."}]}
```

- **CDNs:** any https host; redirects are followed (each hop has to be https too); `urls` lists mirrors tried in order; relative
  links resolve against `base_url` (or the manifest's own link); big files resume from `<file>.part` (HTTP Range); 3 parallel downloads.
- **Checks:** `sha256` or `sha1` (wikis publish sha1) and `size` are verified before a file is kept; a file that is already there and
  correct is skipped, one that is damaged is fetched again. Data file types only, paths stay inside the character's folder
  (a symlink does not lead out), 1.5 GiB per file, 6 GiB per character. A file without a link is reported as "no link yet" and
  never stops the others.
- **Running it:** `python3 asset_downloader.py` (all characters that list assets; shows size, hosts and the rights text, asks first),
  `python3 asset_downloader.py yuuka --yes`, `--check` (report only), `--group voice,rig`. `run.py` runs the same check for the
  character it is about to start (an outfit also checks its parent) and asks before downloading; `--no-assets` skips it. In
  Settings > Library a json-only character shows **Download** (with the file count and size) instead of **Use**, and stays out of the
  Outfit picker until its files are here; installing a json-only package from a catalog downloads them in the same step.
- **Making a manifest:** `python3 tools/make_assets_manifest.py <id> [--wiki https://bluearchive.fandom.com] [--base rig=https://cdn/x/rig/]`
  lists the asset files in the folder with their sha256 and size, looks the voice files up on a MediaWiki wiki (CDN link + sha1) and
  fills `--base` links per group; links already in `assets.json` are kept when you re-run it. `voices/ref_latents.safetensors` is left out
  on purpose: it is derived from the voice and the app rebuilds it (`python3 engine/voice/tts/runtime/ref_latents.py` to prebuild).

Where Yuuka's files come from (all public, all checked against the hashes in her manifest):
- **Voice (75 lines):** the Blue Archive Fandom wiki's CDN (`static.wikia.nocookie.net`).
- **Menu music:** `Constant Moderato.ogg` from the same wiki (her `character.json` names `music/Constant_Moderato.ogg`).
- **Spine rigs (both outfits):** the community mirror `SunsetMkt/blue-archive-spine-production`, pinned to one commit and listed twice,
  through jsDelivr first and GitHub raw second, so a changed or removed branch cannot alter what you get. The files are byte-identical to the originals.
  To move to your own CDN, put its link first: `make_assets_manifest.py <id> --base rig=https://your.cdn/yuuka/rig/ --base rig=<fallback>`.
- **Not downloaded, on purpose:** `thumb.png` (render it with `tools/make_thumbnail.py`; a missing one just shows a generated cover) and
  `voices/ref_latents.safetensors` (derived from the voice and rebuilt by the app). Package validation skips both.

Tests: `tools/_work/assets_test.py` (29 checks against a local server), `tools/_work/assets_ui.py` (the Library flow in the real window).



## Shops that must not be mirrored (manual source)
A model whose licence gives no redistribution right (a free BOOTH model, for example) is never hosted. Its json lists the files
with their sha256 and a `manual` source; the engine never touches the user's shop account:

    "manual": {"name": "BOOTH (free, with your own account)", "page": "https://booth.pm/...", "archive": "11月椿.zip"}
    "files": [{"path": "rig/x.moc3", "from": "x/x.moc3", "sha256": "...", "size": 6469824, "group": "rig"}]

Install the json (Library) -> Download opens a panel with the page (Open the page), the file name, and a file picker (Choose the
downloaded file) or Look in Downloads -> the user downloads it with their own account -> the engine takes it from there (or from
Add file) -> every file is checked against its sha256 and only the listed files
are unpacked. Names inside a zip made on a Chinese or Japanese system (GBK / Shift-JIS) are decoded, and a renamed folder
still matches by content. A cpm entry for such a model is JSON only: download paths, touch areas and reactions, no art.

**Adult characters only:** chest physics (a `chest` section, or `vtuber.bounce` on a Live2D character) and the touch place `chest`
work only when character.json says `"adult": true`. The engine ignores them on any other character, and the catalog check refuses a
package that has them without it. Only mark a character adult when the character is one in its own story.
The engine does not log in to shops, read browser cookies or ask for a shop password: that would put the user's account in
our hands, and no shop offers a sign-in the engine could use.

## The CPM repository and publishing

`cpm_repo/` is the source of the separate **cpm** repository: JSON only (package cards, character json, lines, `assets.json`), plus
`tools/build_catalog.py` (builds the catalog with pinned links and hashes), `tools/validate_catalog.py` (refuses media files, links on
protected packages, unsafe paths, bad hashes, unknown rig formats) and tests. The engine reads the catalog it builds (Settings > Library).

`tools/publish_scan.py` lists what the engine repository would contain and scans it for secrets, personal e-mail addresses,
absolute personal paths, restricted media, weights and oversized files; `--cpm cpm_repo` scans the CPM repository the same way.
It excludes `data/`, `models/`, every character's `rig/`, `voices/`, `music/` and thumbnails, backups, images and the graph.
`ANGEL_DATA_DIR` / `ANGEL_CHARACTERS_DIR` run the engine (and the end-to-end test `tools/_work/cpm_e2e_test.py`) on an isolated copy.

## Voice for a character that has none (wiki voice lines)

`tools/make_wiki_voice.py <id> --page <wiki page>` builds a character's voice dataset from a MediaWiki voicelines page (the Wuthering Waves
wiki for Camellia: `Camellya/Voicelines/Japanese`). It asks the wiki's own API for each audio file's address, size and sha1 and writes:

- `assets.json`: the files as group `voice` with their wiki links. Nothing is hosted here; the asset downloader fetches them.
- `voices/voice.json`: emotion -> reference clips, picked from what each line *is* (a greeting is warm, a fallen line sad). **Not confirmed
  by listening**: tune it in Studio > Voice. Delivery captions are taken from the first character that has a voice.json.
- `voices/clip_metadata/manifest.json`: one entry per clip. `--measure` (run with the app's Python) adds each clip's duration and quality
  flags, the only fields the emotion layer reads. Measurements only, so it can be published.
- `voices/clip_metadata/transcripts.json`: the page's Japanese text, romaji and English. Stays on the machine (the wiki's text is CC BY-SA);
  it is excluded from both repositories.

Run order: tool -> `asset_downloader.py <id> --group voice` -> tool `--measure` -> tool `--hashes` (adds sha256 of the verified bytes).
Then add a `voice` section to `character.json` (`recordings`, `config`, `breath`, `latents`, `manifest`). `breath.json` and
`ref_latents.safetensors` are optional: without them the audio is left as the codec made it and references are encoded at first use.

`tools/stage_cpm.py` copies each character's publishable JSON (character, lines, assets, the voice setup above) into `cpm_repo/packages/`.

### Protected model, public voice: `linked_groups`

A package whose model may not be redistributed (`redistribution: none`) can still list groups that are public on someone else's host:
`"linked_groups": ["voice"]` in `package.json`. Files in those groups need an https link and a hash; every other file still needs the
`manual` source and may not carry a link. The validator enforces both directions.

### How she addresses you

`persona.address` (`{"ja": ..., "en": ...}`) names the user the way the character's own story does: Camellia says 貴方 and the English
subtitle says Rover. A persona that already says it in its own text (Yuuka: 先生 / Sensei) leaves the field out.
