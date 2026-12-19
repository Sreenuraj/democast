# democast

A reusable agent skill (and standalone Python toolkit) that turns any running web application into a crisp, narrated product demo video — programmatically, offline-first, and repeatable from a single JSON script.

It interviews you first, checks dependencies (and asks before installing anything), studies your running app, drafts human-friendly narration for your approval, synthesizes voice-over locally in Python, records real UI interactions with Playwright CDP, renders SVG flowchart slides matching your app's colors, stitches everything with smooth transitions, and verifies audio/video quality automatically.

> **Why not `recordVideo`?** Playwright's built-in video recorder hardcodes VP8 at 1 Mbps, which blurs small UI text. This skill captures crisp JPEG frames over CDP `Page.startScreencast`, tracks exact timestamps to eliminate drift, and encodes H.264 (`libx264` CRF 18) with your system `ffmpeg`.

---

## Features

- **Real UI recording (no faked screens):** Animated SVG cursor, eased bezier motion, click ripples, focus highlights, smooth auto-scrolling inside dashboard containers, and human-paced typing.
- **Zero leaked modals & exact timing:** Every web scene opens on a fresh isolated browser page, and `setup_actions` run *before* `t=0` so frame 1 always matches the narration immediately.
- **Local, offline narration:** Primary TTS via [`kokoro-onnx`](https://github.com/thewh1teagle/kokoro-onnx) (Kokoro-82M v1.0, Apache 2.0 weights — natural voices, fast on CPU, no cloud calls). Optional `piper-tts` or macOS `say` fallbacks.
- **Human-first script writing:** Built-in rules remind the agent to explain acronyms on first mention, keep raw IDs/table names on screen only, and write conversational narration for real audiences.
- **SVG Flowchart & Architecture Slides:** Declarative HTML/CSS/SVG cards inherit your app's exact color palette (`video.palette`) — rendered via Playwright, so `ffmpeg` needs no `drawtext`/`libass`.
- **Smooth transitions & captions:** Configurable per-scene transitions (`smoothleft` across pages, `dissolve` inside the same modal/view), EBU R128 loudness normalization (`-16 LUFS`), sidecar `.srt`/`.vtt` subtitles, optional burned-in captions (`--burn-captions`), and optional ducked background music (`--music`).
- **Automated quality gates:** `verify.py` checks streams, resolution, FPS, codec, duration accuracy, per-scene A/V drift, loudness, long silences, blank frames, low frame counts, browser console/HTTP errors, and builds `build/contact_sheet.png`.
- **Single-scene rebuilds:** Edit any one scene in `demo.json` and rebuild just that clip with `--scene <id>`.

---

## Requirements

- **Platforms:** macOS (Apple Silicon & Intel) and Linux (`x86_64` / `arm64`). Windows is not targeted.
- **System tools:** `python3` (3.10+), `ffmpeg` / `ffprobe`, `espeak-ng`
  - macOS: `brew install ffmpeg espeak-ng`
  - Debian/Ubuntu: `sudo apt install ffmpeg espeak-ng`
- **Python packages** (`requirements.txt`): `playwright` (+ Chromium), `kokoro-onnx`, `soundfile`, `numpy>=2.0,<2.4`, `pillow`
- **Voice model cache (~337 MB, one-time download):** stored in `~/.cache/demo-video/kokoro` (override via `DEMO_VIDEO_CACHE_DIR`).

---

## Quick Start

### 1. Check dependencies (safe, read-only)
```bash
python3 scripts/check_deps.py
```

When prompted by the skill (or directly if you choose):
```bash
python3 scripts/check_deps.py --install-deps --install-playwright --download-models
```

### 2. Audition offline voices
```bash
python3 scripts/tts.py --list-voices
python3 scripts/tts.py --sample "Welcome to our quick product walkthrough." --voices af_heart,am_michael,bf_emma --sample-dir ./samples
```

### 3. Build a demo from `demo.json`
Copy `templates/demo.example.json` into your target project, customize scenes/palette/narration, and run:
```bash
python3 scripts/build.py path/to/demo.json
```

Useful flags:
- `--scene <id>` — regenerate one scene and re-stitch
- `--skip-tts` — reuse existing narration WAVs
- `--headed` — use headed Chromium for WebGL/GPU-heavy pages
- `--burn-captions` — burn translucent caption bars into the MP4 (no `libass` needed)
- `--music track.mp3` — mix a licensed background track underneath speech (`-22 dB`)

---

## Installing as an Agent Skill

```bash
git clone https://github.com/Sreenuraj/democast.git ~/.postqode/skills/democast
```
*(Or copy it into your preferred coding agent's global skills folder.)* When invoked, the skill walks through:
1. Short interview (skipping anything you already answered)
2. Permission-gated dependency check & install
3. Studying your project & verifying the running app
4. Writing `demo.json` and stopping for your approval before recording
5. Generating narration, cards, isolated UI recordings, smooth assembly, and verification report

---

## Sample Output & Measured Cost

Built live against the public [`playwright.dev`](https://playwright.dev/) site from [`examples/playwright-dev-demo/demo.json`](examples/playwright-dev-demo/demo.json):

[![Watch the full narrated HD demo](examples/playwright-dev-demo/preview.gif)](https://github.com/Sreenuraj/democast/raw/main/examples/playwright-dev-demo/democast-playwright-demo.mp4)

*Silent animated highlight preview — click the GIF above (or download the MP4 below) for the full 48-second narrated HD video with voice-over.*

- **Video (with audio):** [`examples/playwright-dev-demo/democast-playwright-demo.mp4`](examples/playwright-dev-demo/democast-playwright-demo.mp4) (`47.97 s`, `1280×720` @ `30 fps`, H.264 / AAC, `5.2 MB`, `I = -16.0 LUFS`, peak `-1.5 dBFS`)
- **Captions:** [`democast-playwright-demo.srt`](examples/playwright-dev-demo/democast-playwright-demo.srt) & [`democast-playwright-demo.vtt`](examples/playwright-dev-demo/democast-playwright-demo.vtt) (12 cues, also burned into the MP4)
- **Contact sheet:** [`contact_sheet.png`](examples/playwright-dev-demo/contact_sheet.png)
- **Verification:** [`verify_report.json`](examples/playwright-dev-demo/verify_report.json) — **14 / 14 checks PASS**

### Build Time & Cost (Apple M4, 16 GB RAM, CPU-only)

| Stage | Time | Cost |
|---|---:|---:|
| Offline narration (`kokoro-onnx`, 4 scenes / `49.1 s` speech) | `10.02 s` | `$0.00` |
| HTML + SVG flowchart slides (2 cards) | `3.01 s` | `$0.00` |
| Live Playwright CDP recording (2 pages, `358` frames) | `29.58 s` | `$0.00` |
| FFmpeg mux, `-16 LUFS`, `smoothleft`/`dissolve` stitch & burned captions | `7.56 s` | `$0.00` |
| Automated verification (14 checks + contact sheet) | `1.85 s` | `$0.00` |
| **Total** | **`52.03 s`** | **`$0.00`** |

*(No API keys, cloud TTS, or paid rendering services used. Authoring time for `demo.json` depends on how many scenes you script — editing one scene and rebuilding only that clip takes a few seconds with `--scene <id>`.)*

---

## Repository Structure

```text
├── SKILL.md                  # Concise agent workflow & triggers
├── README.md                 # Public documentation & quick start
├── LICENSE                   # MIT License
├── NOTICE.md                 # Third-party attributions
├── requirements.txt          # Minimal Python dependencies
├── examples/
│   └── playwright-dev-demo/  # Public-site sample demo (MP4, captions, JSON, report)
├── references/
│   ├── interview.md          # Pre-demo interview checklist
│   ├── script-schema.md      # demo.json specification
│   ├── lessons-learned.md    # 11 field-tested production demo rules
│   └── troubleshooting.md    # Platform notes & common fixes
├── templates/
│   ├── title-card.html       # Palette-aware HTML/CSS + SVG flowchart card renderer
│   └── demo.example.json     # Minimal 2-scene starter template
└── scripts/
    ├── _common.py            # Shared config, manifest & ffprobe helpers
    ├── check_deps.py         # Dependency checker & optional installer
    ├── cursor.js             # Injected cursor, ripple, highlight & auto-inner-scroll JS
    ├── tts.py                # Per-scene offline TTS (kokoro-onnx, piper/say fallbacks)
    ├── cards.py              # Renders HTML/SVG cards to PNG -> H.264 MP4
    ├── record.py             # Isolated Playwright CDP Page.startScreencast recorder
    ├── assemble.py           # Mux, loudnorm, xfade transitions, .srt/.vtt & burn-in
    ├── verify.py             # Automated A/V, sync, motion & error checks + contact sheet
    └── build.py              # Full or partial single-command pipeline runner
```

---

## Credits & Licenses

- **This skill:** MIT License (`LICENSE`).
- **[Stageshow](https://benji.org/stageshow)** by Benji Taylor (MIT License — see `NOTICE.md`): Cubic-bezier easing curves, cursor hotspot/ripple CSS patterns, and the contact-sheet visual verification discipline were adapted from Stageshow. No brand logos, icons, or photographs from Stageshow are included.
- **[kokoro-onnx](https://github.com/thewh1teagle/kokoro-onnx)** (MIT) & **[Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M)** (Apache 2.0): Offline neural text-to-speech engine and model weights.
- **[Playwright](https://playwright.dev/)** (Apache 2.0) & **[FFmpeg](https://ffmpeg.org/)** (LGPL/GPL): Browser automation, CDP screencast capture, and media assembly.
- **No paid APIs required:** All TTS, card rendering, recording, assembly, and verification run 100% locally.