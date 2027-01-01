# Angel Engine 2.1.2

## What's new in 2.1.2

* **Pick her brain's quality.** In the first-start window (Quality) and in Settings > Advanced > Brain quality: on a Mac 4-bit (the
  default), 6-bit or 8-bit; on a PC Q4_K_M (the default), Q5_K_M, Q6_K or Q8_0. Bigger is a little smarter, but slower, needs more
  memory and is a bigger download.
* **A faster voice choice for PCs without an NVIDIA card:** Settings > Voice & Mic > Voice quality > Faster (int8), about 2.6
  times faster on a processor in our test. Not checked by ear yet; Full stays the default.
* **Start on her first phrase** (Settings > Voice & Mic, off by default): she starts speaking on the words before her first comma
  instead of waiting for the whole first sentence. Off until it has been checked by ear.

## From 2.1.1

* **Jiggle physics removed from Yuuka**; chest physics and chest touch are for adult characters only (Camellia keeps hers).
* **Faster replies on a Mac**, and subtitles that wait for her voice on PCs without a graphics card.

## From 2.1.0

* **MomoTalk that looks like MomoTalk**, in GelUI glass on computers that run the app's glass effects (flat in Eco mode), and her
  face in MomoTalk and the Library on installed copies.

## Also in 2.1 (from 1.2.0)

* **Docks: little apps that belong to her.** Yuuka has MomoTalk (text her; she texts back without speaking) and the **Seminar
  Ledger** (log what you spend; she comments in her own voice).
* **Her colours.** The app follows her accent colour: blue for Yuuka, violet for Pajama Yuuka.
* **Categories in the Library** (Blue Archive, Wuthering Waves, Original...).
* **Made for Blue Archive fans first**, with Constant Moderato and Aoharu as menu music; other games' characters come through the Library.
* **Pick her voice quality**, a first-start window in the app's look, faster replies after the first launch, Camellia as a Library
  character, a Windows voice start fix, and the MIT licence.


> **A fan project, made for fun.** It still has rough edges (see Known problems). Your chats and settings live in the Angel Engine folder,
> see below.

Angel Engine is a desktop companion: an animated, voiced 2D character you chat with, with a local brain, a cloned Japanese voice,
touch reactions (head pats), English subtitles, a lecture mode and editors for rigs, animations, touch areas and the voice.

## Downloads

| File | For |
|---|---|
| `AngelEngine-macos-arm64.dmg` | Mac with Apple silicon (M1 or newer), macOS 14+. Open it and drag Angel Engine to Applications. The app is not notarized, see "First start on a Mac" below. |
| `AngelEngine-windows-x64-GPU-Setup.exe` | Windows 10/11, 64-bit, with an NVIDIA graphics card: her brain runs on the card (CUDA). |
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
* On a 16 GB Mac the brain (about 4.4 GB), the voice and its read-back checker (about 1.2 GB) leave little room: expect swapping if you run
  other heavy apps. On 8 GB machines turn on Eco mode (Settings > Advanced; it is on automatically for low-memory machines).
* On an Apple-silicon Mac her voice starts about 0.5 s after a sentence of her reply is written (speech.cpp on Metal). After a fresh install
  the setup window prepares her voice clips for the emotions she uses most (once, at the lowest priority, mostly while the brain still
  downloads; Skip is there); the others are prepared later while she is quiet. A sentence in an emotion that is not prepared yet waits
  for its clips once (up to about 15 s).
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
