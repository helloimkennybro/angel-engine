# Changelog

## 2.1.2

- **Brain quality.** Her default brain can be picked at a bigger precision, in the first-start window (Quality, next to Change)
  and in Settings > Advanced > Brain quality: on a Mac MLX 4-bit (the default, 4.6 GB), 6-bit (6.7 GB) or 8-bit (8.7 GB); on a PC
  GGUF Q4_K_M (the default, 5.0 GB), Q5_K_M, Q6_K or Q8_0 (8.7 GB). Bigger is a little smarter but slower and needs more memory.
  Each is pinned to an exact file with its checksum; one that is not downloaded yet is downloaded first (she keeps the brain she
  has until then) and then loaded. Hidden when she runs a model you picked yourself or an API.
- **Setup prepares every voice clip (Mac):** the setup window now waits until all of her clips are voice files (it used to wait for
  her most-used emotions only and encode the rest in the background, which could overlap her first replies). Skip still starts
  her at once.
- **Voice quality on a PC without an NVIDIA card:** Full (FP32, the default) or Faster (int8: the layers of her voice model's
  diffusion blocks in 8-bit on the processor, no extra download). On a 2-core test machine her voice alone made a sentence about
  2.6 times faster (first sound 13.5 s -> 5.2 s median over 8 sentences; faster than real time). Not checked by ear yet; the
  default is unchanged.
- **Start on her first phrase** (Settings > Voice & Mic, off by default): her voice starts on the words before the first comma
  of her reply instead of waiting for the whole first sentence. On a Mac her first chunk of voice came 0.2-0.8 s sooner in our
  test (0.39-0.59 s instead of 0.74-1.19 s, at the lowest priority). That pause can sound different, so it stays off until it has
  been checked by ear. Streamed or not, the takes are the same.
- Tests: the Windows test logs how much processor time each program uses. On the test machine (no graphics card) the window is
  drawn in software on the same two cores as her voice, which is most of why her voice starts so late there.

## 2.1.1

- **Jiggle physics removed from Yuuka.** Yuuka and Pajama Yuuka no longer have chest physics, a chest touch area or chest lines.
  Updating removes them from your copy as well, including any Studio edits of them. The app runs characters without a chest
  section (the Studio hides the chest tools for them).
- **Chest physics and chest touch are for adult characters only.** They work only when a character's package says `"adult": true`;
  the engine ignores them on any other character, and the CPM catalog check refuses a package that has them without it.
- **Camellia** (an adult character) keeps her chest touch and now bounces when poked: a push on her Live2D model's own chest
  physics, which swing it out and settle it as the creator tuned them.
- **Faster replies.** Her voice starts on the first sentence while the brain is still writing the rest, on every spoken reply
  (lecture mode already did this). On a Mac her brain writes two throw-away tokens at load, so her first reply after launch no
  longer pays for the GPU's one-time setup (first word 3.0 s to 1.6 s, first sound 3.75 s to about 2 s, measured at the lowest
  priority), and its memory stays wired between replies, so a reply after a pause no longer starts about 1.6 s later. On a PC without a graphics card, subtitles wait until her voice has started, so they don't slow it.
- Tests: GUI test windows open behind whatever you are working on and never take the focus.

## 2.1.0

- **MomoTalk looks like MomoTalk.** Rebuilt from the game's own MomoTalk screen and the open-source MomoTalk editor's colours: the
  pink title bar with the bold logo, her row from the student list (picture, name, her last line, a red unread badge for replies that
  came while it was closed), a white chat pane where her messages start with her picture and name in slate bubbles with a tail,
  Sensei's blue bubbles, and the game's "Reply" card at the bottom with the field to type in (orange border while typing).
  New messenger style keys: list, list_active, name, muted, badge, reply, reply_border, reply_stripe, field_border, focus, and
  "reply_title". Updating from 1.2.0 gives Yuuka the new colours, unless you changed her docks yourself.
- **MomoTalk in GelUI.** With the app's glass on (any computer not in Eco mode), MomoTalk's title bar, her row, the Reply card,
  the field and the send button are liquid glass over the dock's glass panel; the bubbles stay solid so her messages read clearly.
  In Eco mode (or with glass off) it is the flat MomoTalk.
- **Her face in MomoTalk on installed copies.** The app never ships or downloads her picture (it is her game art), so installed
  copies had no avatar in the docks and a generated cover in the Library. The app now renders her thumbnail once from her own rig.

## 1.2.0

- **Docks:** small apps that belong to a character, each a round button under the gear that opens a panel on the right. The engine
  ships the dock types and a character fills them in with JSON (`character.json` "docks"), so a package from the Library never brings
  code. Two types:
  - **messenger**: Yuuka's is **MomoTalk**. A message typed there is a text: she texts back in short bubbles, one per line, and does
    not say it out loud. It is the same conversation as the chat.
  - **ledger**: Yuuka's is the **Seminar Ledger**. Write down what you spent; it adds up the month against her budget, and she comments
    on each entry in her own voice (her lines, by how much of the budget is gone). Her outfits share one book.
- **Her colours:** the interface takes the character's own accent (`character.json` "theme"), and changes with her (Pajama Yuuka is
  violet). It is the first swatch in Settings > Appearance; picking another colour keeps yours.
- **Categories in the Library:** characters are sorted by the game or series they are from (Blue Archive, Wuthering Waves, Original...),
  one pill each above the cards, and search matches them. CPM packages name theirs in `package.json` "category".
- A character you already have gets the new sections of its definition (her colours, her docks) when the app updates; nothing you
  changed in the Studio is touched.
- Windows: her voice no longer hangs at start on some PCs (the audio decoder waited for keyboard input); a crash of the voice process
  is written to its log with where it happened.

Also in this release (made for 1.0.1, which was not published on its own):

- Made for Blue Archive fans first: Blue Archive's Constant Moderato and Aoharu are the app's two menu tracks (Settings > Scene >
  Menu music). They are downloaded from the Blue Archive wiki with her files (4.4 MB), hash-checked; neither is redistributed by the app.
- Her voice quality can be picked: Full (F16, the default and the one checked by ear), High (Q8_0), Medium (Q6_K), Smaller (Q5_K) and
  Smallest (Q4_K), in the first-start window (Quality) and in Settings > Voice & Mic. Each keeps its own prepared voice files; if the
  picked one isn't downloaded yet, she talks with the one that is.
- The first-start window has the app's look: the same glass card, buttons, switches, fonts and springs as Settings.
- The first-start window prepares the voice clips of the character being launched (it used to take the first one listed).
- A Hugging Face voice repo of .gguf files is explained instead of being called "not an Irodori-TTS model".
- Faster replies after the first launch: the background read-back check of her voice (a speech recognizer re-hearing each sentence,
  for logs only) is off. On a 16 GB Mac loading it slowed her next reply to 5-10 s; now her first word comes after about 1 s and a
  short reply is done in about 2 s. The microphone still works: it loads the recognizer when it is first used.
- Her voice's background work (preparing her other clips) also waits while her brain writes, not only while she speaks.
- Camellia no longer ships inside the app: she is installed from Settings > Library (CPM) only. The app and the repository now carry only
  the characters marked as bundled in `engine/pkgmgr/catalog.json` (the two Yuukas), and the first launch copies only those.
- Installing a character whose files come from a shop zip no longer fails when the zip is found in Downloads.
- Camellia's CPM package no longer names a breath file she doesn't have (the Library refused to install her).
- Licence: Angel Engine's code, logo and icons are now under the MIT licence.
- The `ffmpeg` program inside the apps now comes with its GPL licence texts, build details and source links (`docs/third_party/ffmpeg/`).

## 1.0.0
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
