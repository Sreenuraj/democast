---
name: democast
description: Produce narrated product demo videos programmatically from any running web app using Playwright CDP recording, offline local Python TTS (kokoro-onnx), HTML/SVG flowchart cards, ffmpeg assembly, and automated A/V verification. Use when the user wants to record, narrate, generate, or regenerate a product demo or walkthrough video.
---

# democast — Product Demo Video

Create repeatable, human-friendly narrated product demo videos from a real running web app. Scripts live in `scripts/` relative to this skill directory (`<SKILL_DIR>`). Nothing here is tied to any specific project.

## Workflow

1. **Interview** — Ask the short set of questions in [references/interview.md](references/interview.md) (skip any already answered).
2. **Check & offer to install dependencies** — Run `python3 <SKILL_DIR>/scripts/check_deps.py`. If anything is missing (e.g., `kokoro-onnx`, `playwright`, Chromium, or the ~337 MB offline voice model), list exactly what is missing and **ask the user for permission before running** `--install-tts`, `--install-playwright`, or `--download-models`. Stop early if `ffmpeg` is missing and give the OS install command (`brew install ffmpeg` / `apt install ffmpeg`).
3. **Study the project** — Read the target project's README, docs, and UI source. Confirm the app is running (or start it via the project's own scripts). Use real UI states and real data; never fake screens or run paid API calls without asking first.
4. **Write human-friendly plan & script** — Author `<out_dir>/demo.json` following [references/script-schema.md](references/script-schema.md) (template: [templates/demo.example.json](templates/demo.example.json)).
   - **Write for human ears, not code parsers:** explain acronyms the first time (*"a large language model, or LLM"*), keep raw IDs/rule codes/table names/long role strings on screen only, and use short, natural, conversational sentences.
   - Prefer SVG `diagram` flowcharts over dense bullet slides, and match `video.palette` to the app's real colors.
   - Present scenes, actions, and narration to the user and **wait for explicit approval before recording**.
5. **Generate narration** — Synthesize WAVs per scene and record measured durations in `build/manifest.json`:
   ```bash
   python3 <SKILL_DIR>/scripts/tts.py <out_dir>/demo.json
   ```
   Use `--list-voices` or `--sample "Test line" --voices af_heart,am_michael` to audition voices.
6. **Render cards & SVG flowcharts:**
   ```bash
   python3 <SKILL_DIR>/scripts/cards.py <out_dir>/demo.json
   ```
7. **Record UI (isolated page per scene)** — Capture crisp H.264 video via Playwright CDP `Page.startScreencast` with animated cursor, ripples, highlights, auto inner-container scrolling, and `setup_actions` run *before* `t=0` so frame 1 matches narration immediately:
   ```bash
   python3 <SKILL_DIR>/scripts/record.py <out_dir>/demo.json [--headed] [--scene <id>]
   ```
8. **Assemble & caption** — Mux A/V, normalize loudness (`-16 LUFS`), stitch with smooth transitions (`dissolve` inside one view/modal, `smoothleft` across pages), write sidecar `.srt`/`.vtt` (optional `--burn-captions`, `--music <file>`):
   ```bash
   python3 <SKILL_DIR>/scripts/assemble.py <out_dir>/demo.json
   ```
9. **Verify & visually review** — Run `ffprobe`, A/V sync, silence, loudness, motion, blank/error frame checks, and build `build/contact_sheet.png`:
   ```bash
   python3 <SKILL_DIR>/scripts/verify.py <out_dir>/demo.json
   ```
   Inspect `build/contact_sheet.png` (confirm no leaked modals or static frames). Edit `demo.json` and rebuild only the affected scene (`--scene <id>`) when tweaking.
10. **Hand over** — Report output paths (MP4, `demo.json`, `.srt`, `.vtt`, contact sheet), verification results, anything not verified, and open questions.

## One-command rebuild

```bash
python3 <SKILL_DIR>/scripts/build.py <out_dir>/demo.json [--scene <id>] [--skip-tts] [--headed] [--burn-captions] [--music track.mp3]
```

## Portability & References

- **Output location:** Configurable via `output_dir` in `demo.json`.
- **Model cache:** `DEMO_VIDEO_CACHE_DIR` env var (default `~/.cache/demo-video/kokoro`).
- **Platforms:** macOS and Linux (Windows not targeted). macOS `say` fallback is macOS-only.
- **References:** [interview.md](references/interview.md) · [script-schema.md](references/script-schema.md) · [lessons-learned.md](references/lessons-learned.md) · [troubleshooting.md](references/troubleshooting.md) · [NOTICE.md](NOTICE.md).