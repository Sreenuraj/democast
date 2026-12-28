---
name: democast
description: Produce narrated product demo videos programmatically from any running web app using Playwright CDP recording, offline local Python TTS (kokoro-onnx), animated HTML/SVG cards, ffmpeg assembly, native toggleable subtitles, and automated A/V verification. Use when the user wants to record, narrate, generate, or regenerate a product demo or walkthrough video.
---

# democast — Product Demo Video

Create repeatable, human-first narrated demo videos from real running web apps (and optional Electron windows via CDP). Scripts live in `scripts/` relative to this skill directory (`<SKILL_DIR>`). Nothing here is tied to any specific project.

## Hard Quality Rules (Always Enforce)

- **Show, don't tell:** Never write defensive or meta narration (*"we're not here to sell X"*, *"let us show you how our team thinks"*, *"zero overlaps verified"*, *"subtitles toggleable"*). Open on the real problem and let the proof speak.
- **Natural human dialog, zero AI slop:** Write short spoken sentences with natural contractions like engineers walking a peer through live work. Cut em-dash (`—`) run-ons, trailing `-ing` filler clauses, colon reveals, rhetorical setups, summary-recap endings, and salesy/pleading kickers. Never manually space standard acronyms (`"A I"`, `"A P I"`) — keep `AI`, `API`, `LLM`, `IDE`, `CI`, `HTTP` clean in `text` and use `/ipa/` overrides only for true exceptions.
- **No private info on slides or footers:** Keep internal repo file paths, credentials, emails, personal names, and private URLs off screen (use `mask_selectors` to blur sensitive UI fields before frame 1).
- **Human pacing & breathing room:** Open with a clear roadmap of what viewers will see (naturally weaving in familiar domain concepts). Close **each** section with a calm summary card and crisp tagline — and weave short, natural **2-person Q&A** inside each section instead of dumping all Q&A rapidly at the end. Clear every `[WARN] [tts] ... WPM` pacing warning before recording/stitching.
- **Real action over static tours:** Whenever feasible, record a real test/workflow running live (via CDP / Electron / terminal) before summarizing what was validated.
- **Narration-synced visuals:** Run `tts.py` first, then bind card reveals and UI actions to measured `segment_timings` (`at_seg`, `at_seg_offset`, `at_seg_frac`). Nothing should appear before the speaker mentions it.
- **Zero cramped boxes or crossed lines:** Fix every `[WARN]` from `cards.py` (cramped node height, edge crossing node, edge crossing group label) and visually inspect card PNGs before recording/stitching.
- **Native toggleable subtitles by default:** Embed `mov_text` soft subtitles (`embed_captions: true`, `burn_captions: false`) so QuickTime/VLC/browsers can toggle them ON/OFF. Pass `--burn-captions` only when explicitly requested.

## Workflow

1. **`grill-me` alignment interview** — Study the target repositories directly first (never trust stale summary docs alone). Then run adaptive `❓ Q / ➡️ Recommended` rounds from [references/interview.md](references/interview.md) until thesis, structure, live runs, privacy masks, voice selection (offering an interactive `--audition-html` voice sample pack), and batch plan are settled.
2. **Check & offer to install dependencies** — Run `python3 <SKILL_DIR>/scripts/check_deps.py`. Ask permission before installing missing packages or downloading the ~337 MB voice model.
3. **Voice audition & human `demo.json` script** — Default offline dual-host pairing: **`Host` = `af_heart` (`0.93×`), `Specialist` = `am_fenrir` (`1.03×` — never slow deep male voices below `0.98×`)**. If the user wants to compare voices by ear, generate a quick audition pack (`tts.py --sample "<domain line>" --voices ... --audition-html` for single voices, or `tts.py --pairs "Label=host|specialist,..." --dialogue-json <turns.json> --audition-html` for dual-host Q&A pairs) covering single voices and Kokoro blends (`a:0.65+b:0.35`). Draft `demo.json` following [references/script-schema.md](references/script-schema.md) with zero AI slop and clean acronyms. Lead with a concrete user problem, frame every section with a calm `layout: "chapter"` opener (`01`, `02`, `03`, `lead_in_s: 0.90`, `pad_after_s: 1.20`), close with a crisp takeaway card (`✓`), place `chapter_badge` at `"bl"` on right-drawer screens, and use standard CSS/`text=` spotlight selectors (no `>> nth=`). Prefer animated SVG `diagram` flowcharts (with routed `points` waypoints), `metrics` count-ups, `comparison` tables, and `gallery` screenshot montages matching `video.palette`. Wait for approval before recording.
4. **Generate narration & check pacing** — Synthesize single- or dual-host WAVs and measured `segment_timings` (fixing any `[WARN] [tts] ... WPM` pacing spikes before recording):
   ```bash
   python3 <SKILL_DIR>/scripts/tts.py <out_dir>/demo.json [--scene <ids>]
   ```
5. **Build & visually verify in batches** — Never render a long video blind! Build cards batch → Section 1 → Section 2 → ... using `--scene <ids>`:
   - `cards.py` auto-expands cramped node heights, keeps packet dots behind label pills, audits edge/label overlaps, and saves `manifest.json` per scene.
   - `record.py` saves `manifest.json` per scene for instant resume, supports `spotlight`, `mask_selectors`, `chapter_badge`, and Electron `cdp_url` attach.
6. **Assemble** — Mux A/V, normalize loudness (`-16 LUFS`), compose `split` or speed-ramped `external` clips, stitch transitions, embed MP4 chapters + toggleable `mov_text` subtitles + `.srt`/`.vtt`:
   ```bash
   python3 <SKILL_DIR>/scripts/assemble.py <out_dir>/demo.json
   ```
7. **Mandatory self-review & visual audit** — Run `verify.py`, confirm `0` FAILs (including `scene_av_sync`, `speaker_voice_diversity`, `qa_thinking_beats`, `chapter_cards`, `pause_rhythm`), then **open and inspect `build/contact_sheet.png` plus start/mid/end frames of every scene with internal `goto` navigation or drawers** (catch `"Version not found"`, blank spinners, overlapped titles, hidden/skipped spotlights, or wrong role visibility). On dual-host videos, confirm distinct pitch contrast and real topic gaps (`>= 0.8s` at chapter switches) in the `.srt`. Fix only affected scenes (`--scene <id>`) and re-verify before handing over.
8. **Hand over & clean up** — Report output paths (MP4, `demo.json`, `.srt`, `.vtt`, contact sheet), verification results, anything unverified, and open items. Delete temporary auth cookies, stop throwaway servers/DBs, and offer to clean up bulky build intermediates once approved.

## One-command rebuild

```bash
python3 <SKILL_DIR>/scripts/build.py <out_dir>/demo.json [--scene <id>] [--skip-tts] [--headed] [--burn-captions] [--music track.mp3]
```

## Portability & References

- **Model cache:** `DEMO_VIDEO_CACHE_DIR` (default `~/.cache/demo-video/kokoro`). **Platforms:** macOS & Linux.
- **References:** [interview.md](references/interview.md) · [script-schema.md](references/script-schema.md) · [lessons-learned.md](references/lessons-learned.md) · [troubleshooting.md](references/troubleshooting.md) · [NOTICE.md](NOTICE.md).