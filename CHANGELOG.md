# Changelog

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
