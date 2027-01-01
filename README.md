# Angel Engine

> **v1.1.1.** A fan project made for fun. Grab it from [Releases](../../releases).

A desktop buddy you can actually talk to: an animated, voiced 2D character who chats, reacts when you poke her, texts you back,
judges your spending, and helps you study. Made for Blue Archive fans first, starting with Hayase Yuuka (both outfits). More
characters from other games are coming through the Library; Camellia from Wuthering Waves is already there.

![Yuuka in Angel Engine](docs/screenshots/01_yuuka.jpg)

| | |
|---|---|
| ![MomoTalk: text her, she texts back](docs/screenshots/02_momotalk.jpg) | ![The Seminar Ledger: she comments on your spending](docs/screenshots/03_seminar_ledger.jpg) |
| **MomoTalk.** Text her; she texts back. | **Seminar Ledger.** Log what you spend; she has opinions. |
| ![Pajama Yuuka with her violet colours](docs/screenshots/04_pajama_momotalk.jpg) | ![The Library, sorted by category](docs/screenshots/05_library_categories.jpg) |
| **Her colours.** The app follows whoever is on screen. | **The Library.** Characters sorted by where they're from. |

## Get it

- **Mac** (Apple silicon, macOS 14+): `AngelEngine-macos-arm64.dmg`, drag it to Applications.
- **Windows 10/11:** `AngelEngine-windows-x64-GPU-Setup.exe` if you have an NVIDIA card, otherwise the `CPU` one.

The first start downloads her files, voice, brain and subtitles (about 10 GB). Everything runs on your own computer.
Stuck? See `docs/MANUAL.md` and the known problems in `docs/RELEASE_NOTES.md`.

## How it was made

AI is involved heavily with the coding process. This started as a joke for a birthday present for my friend. And I wanna prototype it fast, so this is how I made Angel Engine. All progress are supervised (By me) and checked and verified before sent to release.

## Run from source

```
pip install -r requirements.txt
python3 run.py        # py run.py on Windows
```

How it all fits together: `docs/DEVELOPER.md`. Making your own character: `docs/PACKAGES.md`.

## Credits and licences

- Angel Engine's own code, logo and icons: MIT (`LICENSE`). That doesn't cover anything below.
- Yuuka (Blue Archive) belongs to Nexon Games / Yostar. Her files are never redistributed here.
- Camellia (椿) is by shibutani (渋谷芒): free on BOOTH, no streaming, monetization or resale. Never mirrored here.
- Her voice is Irodori-TTS and Semantic-DACVAE (licences in `engine/voice/vendor/`), cloned from the game's voice clips: for private use only.
- Font: M PLUS Rounded 1c (OFL). The apps include `ffmpeg` (GPL; details and source in `docs/third_party/ffmpeg/`).
