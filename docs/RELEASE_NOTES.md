# Angel Engine 1.0.0-alpha.2 (experimental)

> **This is an experimental alpha, made for fun. Expect bugs, rough edges and things that change or break between releases.**
> Back up anything you care about (your chats and settings live in the Angel Engine folder, see below).

Angel Engine is a desktop companion: an animated, voiced 2D character you chat with, with a local brain, a cloned Japanese voice,
touch reactions (head pats), English subtitles, a lecture mode and editors for rigs, animations, touch areas and the voice.

## Downloads

| File | For |
|---|---|
| `AngelEngine-macos-arm64.dmg` | Mac with Apple silicon (M1 or newer), macOS 14+. Open it and drag Angel Engine to Applications. The app is not notarized, see "First start on a Mac" below. |
| `AngelEngine-windows-x64-Setup.exe` | Windows 10/11, 64-bit. Run it: no administrator rights needed, it adds a Start menu shortcut and an uninstaller. SmartScreen will warn (unsigned): More info > Run anyway. |

**The first start sets everything up.** One window lists what your computer still needs (her files, her voice, her brain, the subtitles: about
10 GB) and downloads it with one click. Every file is checked, and a stopped download goes on where it was. You need about 12 GB of free disk
space and a decent connection. You can also start with her alone and get the rest later.

Your characters, models, settings and chats live in `~/Library/Application Support/Angel Engine` (macOS) or
`%LOCALAPPDATA%\Angel Engine` (Windows), never inside the program, so you can replace the app freely.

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
* On Windows the voice runs on the processor, so she takes much longer to answer aloud than on a Mac. On the 4-core test machine without a
  graphics card one short reply took two to three and a half minutes from message to the end of her voice.
* On computers with few processor cores or no NVIDIA graphics card, Eco mode turns itself on (plainer panels, less work): Settings > Advanced.
* The macOS app is ad-hoc signed only. Intel Macs are not built.

**Speed and memory**
* On a 16 GB Mac the brain (about 4.4 GB), the voice and its read-back checker (about 1.2 GB) leave little room: expect swapping if you run
  other heavy apps. On 8 GB machines turn on Eco mode (Settings > Advanced; it is on automatically for low-memory machines).
* After you send a message the first sound takes roughly 2 to 5 seconds on an Apple-silicon Mac, longer for the first message after launch.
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

No licence file has been chosen yet, so by default all rights are reserved until one is added. Third-party components keep their own licences
(Irodori-TTS, Semantic-DACVAE: `engine/voice/vendor/`; M PLUS Rounded 1c: OFL; IPAdic reading dictionary: `engine/voice/data/`; llama.cpp
on Windows: MIT). The AI models are downloaded from their authors' pages on Hugging Face and keep their own licences: Irodori-TTS and
Semantic-DACVAE (MIT), kotoba-whisper, Qwen3 and opus-mt-ja-en (Apache-2.0), LFM2-350M-ENJP-MT (LFM Open License v1.0).
