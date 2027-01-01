# Angel Engine v1.1.1

A small fix on top of v1.1.0.

## Fixed in v1.1.1

**Fixed: Settings lagged on the Windows GPU version.** With an NVIDIA card, every click in Settings took about a second: the Settings
rows asked the NVIDIA driver for its version (by running `nvidia-smi`) about 12 times per frame. The driver is now asked once per launch,
and a Settings frame takes about a millisecond again. The Mac and the Windows CPU version were not affected.

Installs of 1.0.0 and 1.1.0 offer this update when they start (Settings > About).

## What's new in v1.1.0

Everything since 1.0.0, in one release (made for Blue Archive fans first).


**Docks, MomoTalk and her world**
- **Docks:** small apps that belong to a character, each a round button under the gear that opens a panel on the right. The engine
  ships the dock types and a character fills them in with JSON (`character.json` "docks"), so a package from the Library never brings
  code. Two types:
  - **messenger**: Yuuka's is **MomoTalk**, built to look like the game's: the pink title bar with the bold logo, her row from the
    student list (picture, name, her last line, a red unread badge for replies that came while it was closed), a white chat pane
    with her slate bubbles, Sensei's blue bubbles, and the game's "Reply" card with the field to type in. A message typed there is a
    text: she texts back in short bubbles, one per line, and does not say it out loud. It is the same conversation as the chat.
    With the app's glass on (not in Eco mode), its bars, cards and button are GelUI liquid glass; in Eco mode it is flat.
  - **ledger**: Yuuka's is the **Seminar Ledger**. Write down what you spent; it adds up the month against her budget, and she comments
    on each entry in her own voice. Her outfits share one book.
- **Her colours:** the interface takes the character's own accent (`character.json` "theme") and changes with her (Pajama Yuuka is
  violet). It is the first swatch in Settings > Appearance; picking another colour keeps yours.
- **Categories in the Library:** characters are sorted by the game or series they are from (Blue Archive, Wuthering Waves, Original...),
  one pill each above the cards, and search matches them. CPM packages name theirs in `package.json` "category".
- **Menu music:** Blue Archive's Constant Moderato and Aoharu (Settings > Scene > Menu music), downloaded from the Blue Archive wiki with
  her files (4.4 MB), hash-checked; neither is redistributed by the app.
- **Her face in the docks on installed copies:** the app renders her thumbnail once from her own rig (it never ships her game art).
- A character you already have gets the new sections of its definition (her colours, her docks) when the app updates; nothing you
  changed in the Studio is touched.

**Characters**
- **Jiggle physics removed from Yuuka.** Yuuka and Pajama Yuuka have no chest physics, chest touch area or chest lines; updating removes
  them from your copy too, including any Studio edits of them. The app runs characters without a chest section.
- **Chest physics and chest touch are for adult characters only** (`"adult": true` in the package); the engine ignores them on any other
  character, and the CPM catalog check refuses a package that has them without it. Camellia (an adult character) bounces when poked,
  on her Live2D model's own physics.
- Camellia no longer ships inside the app: she is installed from Settings > Library (CPM) only. The app carries only the characters
  marked as bundled (the two Yuukas). Installing a character from a shop zip in Downloads works again, and Camellia's package no
  longer names a breath file she doesn't have.

**Quality choices**
- **The same precisions for her brain and her voice, on every system:** Full (16-bit), 8-bit, 6-bit and 4-bit, in the first-start
  window (Quality) and in Settings (Voice & Mic > Voice quality, Advanced > Brain quality). Each is pinned to an exact file with its
  checksum.
  - **Her voice:** Full is the default and the one checked by ear. Mac: F16, Q8_0, Q6_K, Q4_K (speech.cpp). PC: Full FP32 (PyTorch);
    8-bit is int8 on a processor (about 2.6 times faster in our test) or Q8_0 with an NVIDIA card; 6 and 4-bit are Q6_K and Q4_K on
    speech.cpp, a 21 MB download when picked. The smaller ones are not checked by ear yet.
  - **Her brain:** 4-bit is the default (Mac MLX 4.6 GB, PC Q4_K_M 5.0 GB), then 6-bit, 8-bit (8.7 GB) and Full (16.4 GB, shown on
    computers with 24 GB or more). Bigger is a little smarter but slower. Hidden when she runs a model you picked or an API.

**Smaller installers**
- The Windows GPU installer no longer carries llama.cpp's CUDA build (784 MB). On a PC with an NVIDIA card its first start downloads
  it together with her brain, and her brain runs through Vulkan until it is here. The CPU installer never needs it.
- OpenVINO GenAI (94 MB) left both Windows installers: it is downloaded only when you pick an OpenVINO model for her brain.
- Same models and same quality: nothing she runs by default changed.

**Speed**
- Her voice starts on the first sentence while the brain is still writing the rest, on every spoken reply.
- On a Mac her brain warms the GPU at load and keeps its memory wired between replies, so the first reply and a reply after a pause
  don't start late.
- **Setup prepares every voice clip (Mac)** before she starts, so nothing is left encoding while you talk to her. Skip still starts
  her at once.
- **Start on her first phrase** (Settings > Voice & Mic, off by default): her voice starts on the words before the first comma. On a
  Mac her first chunk came 0.2-0.8 s sooner in our test. That pause can sound different, so it stays off until checked by ear.
- The background read-back check of her voice is off (on a 16 GB Mac it slowed her next reply to 5-10 s). The microphone still works.
- On a PC without a graphics card, subtitles wait until her voice has started, so they don't slow it.

**Also**
- The first-start window has the app's glass look (GelUI), and prepares the voice of the character being launched.
- A Hugging Face voice repo of .gguf files is explained instead of being called "not an Irodori-TTS model".
- Windows: her voice no longer hangs at start on some PCs (the audio decoder waited for keyboard input).
- Licence: Angel Engine's code, logo and icons are under the MIT licence; the bundled `ffmpeg` comes with its GPL licence texts,
  build details and source links (`docs/third_party/ffmpeg/`).
- Tests: GUI test windows open behind your work; the Windows test logs how much processor time each program uses.

## Downloads

| File | For |
|---|---|
| `AngelEngine-macos-arm64.dmg` | Mac with Apple silicon (M1 or newer), macOS 14+. Open it and drag Angel Engine to Applications. The app is not notarized, see "First start on a Mac" below. |
| `AngelEngine-windows-x64-GPU-Setup.exe` | Windows 10/11, 64-bit, with an NVIDIA graphics card: her brain and voice run on the card (CUDA, downloaded at the first start). |
| `AngelEngine-windows-x64-CPU-Setup.exe` | Windows 10/11, 64-bit, any PC (her brain on another graphics card through Vulkan, else on the processor). |

The Windows installers need no administrator rights and add a Start menu shortcut and an uninstaller. SmartScreen will warn (unsigned):
More info > Run anyway.

**The first start sets everything up.** One window lists what your computer still needs (her files, her voice, her brain, the subtitles: about
10 GB) and downloads it with one click. Every file is checked, and a stopped download goes on where it was. You need about 12 GB of free disk
space and a decent connection. You can also start with her alone and get the rest later.

Your characters, models, settings and chats live in `~/Library/Application Support/Angel Engine` (macOS) or
`%LOCALAPPDATA%\Angel Engine` (Windows), never inside the program, so you can replace the app freely.

**Removing it.** Mac: Settings > Advanced > **Remove the app** (keeps your chats, settings, characters and models, so installing again
finds them) or **Remove everything** (deletes those too). Windows: uninstall it from Settings > Apps or the Start menu; the uninstaller asks
whether to delete your files as well.

**First start on a Mac:** macOS blocks apps that are not notarized. Try to open Angel Engine once, then go to System Settings > Privacy &
Security, scroll down and click **Open Anyway**. On macOS 14 and older, right-click > Open also works.

## Characters are limited in a fresh install

A fresh install ships **no character art, rigs, voices or music**. It contains only each character's definition (personality, touch map,
lines). On first launch the setup window asks before it fetches a character's files from the public links in its `assets.json`.

* **Hayase Yuuka** (Blue Archive), two outfits (school and pajama): downloaded on first launch. Her art belongs to Nexon Games / Yostar; this
  is a fan project and her files are never redistributed here.
* **Camellia / 椿** (Wuthering Waves character, Live2D model by shibutani): her model is **not** downloadable from this project. Get it
  from the creator's free BOOTH page with your own account and import the zip (Settings > Library). The creator's terms apply: no streaming,
  monetization or resale.
* More characters come from the CPM catalog (Settings > Library), a repository of JSON only. Only Spine 3.8/4.2 and Live2D Cubism (moc3 v5)
  rigs are supported for now.

## Known problems (things we have seen; this list is not complete)

**Platform**
* The Windows version is built and tested on GitHub's Windows machines only, which have no graphics card. It has **not been tried on a real
  Windows PC** yet.
* On a Windows PC without an NVIDIA graphics card her voice runs on the processor and is slow. On GitHub's 2-core test machine (no
  graphics card) her written reply came about 26 s after a message and her first sound about 40-50 s after it, because the brain and
  the voice share the two cores; the voice alone makes a second of speech in about 1.8 s there. Lecture mode works there but pauses
  about a minute between parts. A PC with more cores is faster; an NVIDIA card much faster (not yet measured).
* On computers with few processor cores or no NVIDIA graphics card, Eco mode turns itself on (plainer panels, less work): Settings > Advanced.
* The macOS app is ad-hoc signed only. Intel Macs are not built.

**Speed and memory**
* On a 16 GB Mac the brain (about 4.4 GB), and the voice leave little room: expect swapping if you run
  other heavy apps. On 8 GB machines turn on Eco mode (Settings > Advanced; it is on automatically for low-memory machines).
* On an Apple-silicon Mac her voice starts about 0.5 s after a sentence of her reply is written (speech.cpp on Metal). After a fresh install
  the setup window prepares all of her voice clips once (at the lowest priority, mostly while the brain still downloads; Skip is
  there). If you skip it, the rest is prepared while she is quiet, and a sentence in an emotion that is not prepared yet waits for
  its clips once (up to about 15 s).
* A few short frame hitches (about 0.1 s) happen when the subtitle translator loads, shortly after launch.

**Brain and voice**
* The local brain is a small model: it sometimes loses the thread of a conversation, mixes up who said what, or writes odd phrasing.
  Replies are meant to be Japanese for the voice with an English subtitle; a subtitle can arrive late or occasionally not at all.
* Some kanji have no lip-sync reading and use stand-in mouth shapes (a warning is logged).
* The voice was tuned by ear for Yuuka only. Camellia's voice has not been approved by ear and may sound off.
* Lecture mode (long, streamed explanations) is experimental and can cut off or repeat.

**Characters and editors**
* Live2D (Camellia): occasional flicker or clipping of lashes and clothing; touch reactions are less reliable than Yuuka's.
* The Studio editors can feel slow when scrolling long lists and have edge cases (use Undo and the red Reset button if something breaks).
* The app tells you when a new version is out; you install it by downloading the new installer.

## Report bugs

Open an issue with: your OS and chip, the steps, and what you saw (a screenshot helps). If the app printed errors in a terminal, paste them.

## Licence

Angel Engine's own code, and its own logo and icons, are under the MIT licence (`LICENSE`). Yuuka belongs to Nexon Games / Yostar and Camellia to shibutani; neither is covered by this licence.
The apps include an `ffmpeg` program, which the voice uses to read her clips. It is GPL software (version 2 or later on macOS, version 3 on
Windows): the licence texts, each build's configuration and the source links are in `docs/third_party/ffmpeg/`, and the FFmpeg 7.1 source is
attached to this release (`ffmpeg-7.1.tar.xz`). Other third-party components keep their own licences
(Irodori-TTS, Semantic-DACVAE: `engine/voice/vendor/`; speech.cpp on the Mac: MIT; M PLUS Rounded 1c: OFL; IPAdic reading dictionary: `engine/voice/data/`; llama.cpp
on Windows: MIT). The AI models are downloaded from their authors' pages on Hugging Face and keep their own licences: Irodori-TTS and
Semantic-DACVAE (MIT), kotoba-whisper, Qwen3 and opus-mt-ja-en (Apache-2.0), LFM2-350M-ENJP-MT (LFM Open License v1.0).
