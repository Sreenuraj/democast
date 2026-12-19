# Troubleshooting & Platform Notes

## Platform Support
- **macOS (Apple Silicon & Intel):** Fully supported. Uses `kokoro-onnx` (CPU/ONNX), Chromium CDP screencast, and system `ffmpeg` (`libx264`). Optional macOS `say` fallback available when Kokoro is not installed.
- **Linux (x86_64 / arm64):** Supported for headless recording, `kokoro-onnx` (or `piper-tts`), Playwright cards, and `ffmpeg`. Install `ffmpeg`, `espeak-ng`, and Playwright system libs (`python3 -m playwright install-deps chromium`).
- **Windows:** Not targeted or verified.

## `ffmpeg` Without `drawtext` / `libass`
Homebrew's default `ffmpeg` formula on macOS often omits `libfreetype` and `libass`, so `drawtext` and `subtitles` filters are unavailable. This skill avoids both:
- Title/chapter/outro cards are rendered as HTML/CSS via Playwright (`scripts/cards.py`).
- Captions are always written as sidecar `.srt` and `.vtt` files (`scripts/assemble.py`).
- Optional `--burn-captions` renders crisp translucent caption bars using Pillow PNG overlays + ffmpeg `overlay` (no `libass` needed).

## Common Issues
- **Kokoro model missing:** Run `python3 scripts/check_deps.py --download-models` (approx. 337 MB total) or set `DEMO_VIDEO_CACHE_DIR` to an existing cache.
- **`numpy` / `numba` conflict on install:** `pip install "numpy>=2.0,<2.4"` keeps both `kokoro-onnx` and `numba`/`whisper` happy.
- **WebGL / canvas / iframe stalls in headless:** Re-run `record.py` with `--headed` (still captures only the emulated viewport; OS chrome is never shown).
- **Strict CSP blocking injected cursor:** Check the capture log for CSP warnings. You can temporarily disable CSP inside Playwright via `bypass_csp: true` in `demo.json` (`"video": { "bypass_csp": true }`) for local demos only.
- **Acronyms sound odd:** Add phonetic overrides to `pronunciations` in `demo.json` (e.g., `"CLI": "C L I"`, `"RBAC": "R-back"`). Captions still show the clean written text.
- **One scene needs a tweak:** Edit that scene in `demo.json`, then run `python3 scripts/build.py <out_dir>/demo.json --scene <id>` to regenerate just that scene's audio/video and re-stitch.