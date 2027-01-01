# Changelog

## v1.1.1

- **Fixed: Settings lagged on the Windows GPU version.** With an NVIDIA card, every click in Settings took about a second: the Settings
rows asked the NVIDIA driver for its version (by running `nvidia-smi`) about 12 times per frame. The driver is now asked once per launch,
and a Settings frame takes about a millisecond again. The Mac and the Windows CPU version were not affected.

## v1.1.0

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

## v1.0.0
- Her voice on the Mac runs on speech.cpp (C++, Metal): the same Irodori-TTS model, about 3 to 4 times faster per sentence (first sound
  after about 0.5 s in the app instead of about 2 s), and it sounds the same (blind A/B). A Mac install downloads 1.9 GB for her voice
  instead of 3.5 GB. If speech.cpp cannot start, the previous voice takes over.
- Remove Angel Engine from a Mac in Settings > Advanced: remove the app and keep your files, or remove everything (chats, settings,
  characters, models). The Windows uninstaller asks the same question.
- Two Windows versions: CPU (any PC) and GPU (NVIDIA: the brain on CUDA). Her brain on Windows reads her instructions in once and keeps
  them on disk, so after the first start her first written word comes in about 2 s instead of about a minute on a processor.
- The first start lets you choose what to install (presets: everything, her voice without the AI, only her) and pick any model from
  Hugging Face for her voice or her brain. Her voice can be installed later from Settings > Voice & Mic, without a restart.
- Her voice no longer waits for the read-back check before it plays (the check runs afterwards and is logged).

## 1.0.0-alpha.2 (experimental)
- One setup window on the first start downloads everything: her files, her voice, her brain and the subtitle models. Before this a fresh
  install had no voice and no brain. Checked files, pause and resume, a disk space check.
- Windows has a brain now: Qwen3 through llama.cpp, on the graphics card when it fits there. Computers with little memory get a smaller model.
- Fixed: the app stopped at start on Windows (it could not play her .ogg music); the app quit right after the first download; saving an API key failed on Windows; the file picker and the kanji reading dictionary
  were missing from the packaged apps; the API brains needed a library that was not included.
- Only two downloads: the macOS disk image and the Windows installer. The portable zips are gone.

## 1.0.0-alpha.1 (experimental)
First public alpha. Characters as packages (Spine 3.8/4.2, Live2D Cubism moc3 v5), asset downloader and CPM catalog, local brain
(Qwen3-8B 4-bit on MLX; eco mode for small machines), cloned Japanese voice with read-back checking, English subtitles, touch reactions,
lecture mode, GelUI, Studio editors with undo, in-app updater (delta updates), macOS and Windows builds made by GitHub Actions.
See `docs/RELEASE_NOTES.md` for the known problems. Expect bugs.
