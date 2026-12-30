# Angel Engine LLMs

Angel Engine keeps its LLM configuration and downloaded files in the Game folder:

- `data/llm.json`: selected provider, model, base URL, and generation parameters.
- `data/secrets.json`: API keys (created with mode `0600`; excluded by `.gitignore`).
- `models/llm/`: downloaded checkpoints and the Hugging Face cache at
  `models/llm/.cache/huggingface/`. Partial Hub downloads are resumable.

The default local model is PrismML Bonsai 8B 1-bit MLX
(`prism-ml/Bonsai-8B-mlx-1bit`, 1.28 GB). Angel Engine uses a custom
`lowbit` runtime: it reads the checkpoint's own `quantization` block
(1-bit affine, group size 128), unpacks each 1-bit code, and repacks it into
upstream MLX's affine 2-bit layout with `nn.QuantizedLinear(bits=2)`. The
repacked cache is stored in `models/llm/repacked/`. No PrismML MLX or llama.cpp
fork is installed or required. The verified 335 MB Qwen3 0.6B MLX checkpoint
remains catalogued as a tiny alternative but is not downloaded.

## Local runtimes

- **MLX**: Apple Silicon only. Install `mlx` and `mlx-lm` in the same Python
  environment as the app; the app never installs packages itself.
- **llama.cpp**: install `llama-cpp-python`, or place a built `llama-server`
  binary in `Game/runtime/llama.cpp/` (or its `build/bin/` directory). The app
  starts the server bound to localhost, at below-normal priority, and stops it
  when the model is unloaded or the app exits. Windows accepts
  `llama-server.exe`; Linux/macOS use `llama-server`.
- **Transformers**: fallback for local safetensors checkpoints when the
  installed `torch` and `transformers` support the model. Device selection is
  CUDA, MPS, then CPU. GGUF files are not Transformers checkpoints.

On Windows and Linux, install/build llama.cpp for the platform's CPU or CUDA
runtime. CUDA detection uses `torch.cuda` and falls back to `nvidia-smi`.
`llama-server` is optional and its absence is shown in Model settings. MLX is
only offered on Apple Silicon. Model sizing reserves approximately 5 GB for
the running TTS voice plus 2 GB for the OS/runtime.

## API providers

The API mode sends HTTP requests using `requests` and has no provider SDK
dependency. OpenAI-compatible endpoints cover OpenAI, OpenRouter, DeepSeek,
Groq, Together, Ollama (`http://localhost:11434/v1`), LM Studio
(`http://localhost:1234/v1`), and custom servers. Anthropic Messages and Google
Gemini use their respective streaming HTTP formats. Add a provider key in the
Model settings; it is masked in the UI and is not included in logs or
`llm.json`. Local API servers can use an empty key. The Test button sends a
short request; it does not call paid services unless the selected provider is
remote.

## Downloading and catalog maintenance

The Model panel supports Hub repo-id search, file listing, cancellable downloads,
and resume. A Hugging Face token can be added for gated repos. Search and
downloads use the standard Hub API/cache under `models/llm/`.

To add a catalog model, first verify its repo with the Hugging Face model API
(`https://huggingface.co/api/models/<owner>/<repo>`) and inspect files with
`/tree/main?recursive=false&expand=true`. Add its repository ID, exact file
names, bytes, runtime, license, platform/RAM tier, and any quantization
requirements to `engine/llm/catalog.json`. Do not list model IDs that have not
been verified.

## PrismML Bonsai findings (verified 2026-12-14)

- Verified PrismML 1-bit MLX repos: `prism-ml/Bonsai-8B-mlx-1bit`
  (1,280,131,424-byte weights), `prism-ml/Bonsai-4B-mlx-1bit`
  (628,865,840-byte weights), and `prism-ml/Bonsai-1.7B-mlx-1bit`
  (269,060,904-byte weights). All use custom 1-bit g128 kernels and require
  the **PrismML MLX fork**. The machine used for this work has upstream
  `mlx_lm 0.31.3`; none of these 1-bit MLX models can load with that runtime.
- Verified 1-bit GGUF repos: `prism-ml/Bonsai-8B-gguf`
  (`Bonsai-8B-Q1_0.gguf`, 1,158,654,496 bytes),
  `prism-ml/Bonsai-4B-gguf` (`Bonsai-4B-Q1_0.gguf`, 572,270,624 bytes), and
  `prism-ml/Bonsai-1.7B-gguf` (`Bonsai-1.7B-Q1_0.gguf`, 248,302,272 bytes).
  These Q1_0 g128 models require the **PrismML llama.cpp fork**, not the
  generic llama.cpp server or Python bindings.
- `prism-ml/Ternary-Bonsai-2-2B-gguf` exists and describes PTQ1_0, PQ2_0, and
  Q2_0 packings. Q2_0 (about 0.55 GB) works with upstream llama.cpp b11556+;
  PTQ1_0 and PQ2_0 require the PrismML fork. The listed Q2_0 uses the standard
  llama.cpp backend; no vision projection is downloaded.

The catalog lists exact file names and sizes and marks each custom-kernel
variant as unsupported by an unmodified runtime. The 8B 1-bit MLX Bonsai is the default. Its 1-bit affine weights are repacked
losslessly into 2-bit affine weights using the installed upstream MLX/MLX-LM;
three representative tensors were verified at `max_abs_diff = 0.0`. GGUF
Bonsai 1-bit and ternary custom quantization types are marked unsupported when
their block format cannot be verified from public specifications; the engine
does not guess them. Standard upstream llama.cpp formats remain available
through the llama.cpp backend.

## Subtitles: a translator, not the brain

The brain writes Japanese only (`[emotion 0.6] 日本語の文。`). Every finished line is translated by a small separate model,
LFM2-350M-ENJP-MT (Liquid AI, LFM Open License v1.0). On Apple silicon the 8-bit MLX build in `engine/models/translate/lfm2-350m-enjp-mt-mlx8/`
(364 MB, 0.2 s a line); elsewhere the PyTorch weights in `lfm2-350m-enjp-mt/` on the CPU (680 MB, 1.7 s a line); `ANGEL_SUBTITLES_BACKEND=torch`
forces the second. The MLX build translates while the brain is idle (normal replies: subtitles about 0.2 s after the reply); while the brain
is writing (every lecture) the CPU build does, because two MLX jobs at once corrupted the lecture text (3 and 6 lines instead of 11 to 16).
Weights are released after 15 idle minutes. One worker thread does all of it, so a subtitle neither waits for the brain
nor competes with the voice, and every line gets one: an empty or looping output is retried with a stronger repetition penalty.
The user's address word goes in as the name the subtitle should print (`persona.subtitle_names`, e.g. `{"先生": "Sensei"}`, `{"貴方": "Rover"}`);
"teacher / doctor / Mr." are put back to the name. In a lecture each line is asked as soon as it is written. The card shows only the English
of the lines on it. If the model is missing, or `ANGEL_SUBTITLES=brain` is set, the old format below is used (the brain writes both halves).
`engine/llm/translator.py`; tests: `tools/_work/translate_test.py`, `subtitle_e2e.py`, `card_subtitle_test.py`.

## Bilingual replies (the brain writes both halves: the fallback)

Replies use one line per sentence:

`[emotion 0.6] 日本語の文。 ⟨⟩ English subtitle.`

`⟨⟩` is the selected delimiter. Japanese is sent to the voice/lip-sync path;
English is stored and shown as the subtitle. Settings provides English,
Japanese, Both, or Off modes (English is default). Invalid emotions are mapped
to the character's nearest valid expression. Missing Japanese or English halves
can be repaired by a small background translation request. Character style
examples are sampled from `lines.json`, with cached translations in
`characters/<id>/lines_en.json`.

The repack cache is keyed by source `model.safetensors` SHA-256 plus the
`angel-lowbit-affine-v2` repack version, with exactly one cache directory under
`models/llm/repacked/`. The default 8B model loads through a persistent dedicated
MLX worker thread, so model loading and generation remain off the window render
thread. Cached loads measured about 9–10 seconds; first repack measured about
5.5 minutes on this 16 GB M5 in the low-priority test.
