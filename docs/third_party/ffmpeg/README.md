# FFmpeg in Angel Engine

The macOS app and the Windows installers include an `ffmpeg` program. It comes with the Python package
[imageio-ffmpeg 0.6.0](https://github.com/imageio/imageio-ffmpeg), and the voice uses it only to read her
reference clips (`engine/voice/tts/runtime/audio_io.py`). Angel Engine runs it as a separate program; it is
not part of Angel Engine's own code, which is under the MIT licence in `LICENSE`.

FFmpeg is free software by the FFmpeg developers (https://ffmpeg.org). These builds are licensed under the
GNU General Public License:

| System | Program | Licence | Built by |
|---|---|---|---|
| macOS (Apple silicon) | `ffmpeg-macos-aarch64-v7.1` | GPL version 2 or later (`GPL-2.0.txt`) | the build imageio-ffmpeg ships for macOS arm64 |
| Windows x64 | `ffmpeg-win-x86_64-v7.1.exe` | GPL version 3 (`GPL-3.0.txt`) | gyan.dev (https://www.gyan.dev/ffmpeg/builds/), shipped by imageio-ffmpeg |

Each build's exact configuration, including the libraries built into it, is in `config-macos.txt` and
`config-windows.txt` (printed by the program itself with `ffmpeg -buildconf`).

## Source code

- FFmpeg 7.1 source: https://ffmpeg.org/releases/ffmpeg-7.1.tar.xz . The same file is attached to the
  Angel Engine 1.0.0 release (SHA-256 `40973d44970dbc83ef302b0609f2e74982be2d85916dd2ee7472d30678a7abe6`).
- How imageio-ffmpeg gets its builds: https://github.com/imageio/imageio-ffmpeg
- The Windows builder's sources and library list: https://www.gyan.dev/ffmpeg/builds/

If you need the source of any part of these builds and cannot find it from the links above, open an issue at
https://github.com/helloimkennybro/angel-engine/issues and it will be provided.
