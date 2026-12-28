# `demo.json` Script Schema

Every demo lives in one JSON file so any scene can be edited and regenerated without re-running the whole pipeline.

```json
{
  "title": "Product Demo",
  "subtitle": "Short subtitle shown on the intro card",
  "output_dir": ".",
  "base_url": "http://127.0.0.1:3000",
  "video": {
    "width": 1920,
    "height": 1080,
    "fps": 30,
    "device_scale_factor": 1,
    "crf": 18,
    "preset": "medium",
    "transition": "smoothleft",
    "transition_duration": 0.4,
    "theme": "light",
    "accent": "#0064d9",
    "palette": {
      "bg": "#e8edf2",
      "bg2": "#dde5ee",
      "surface": "#ffffff",
      "border": "#cfd8e1",
      "text": "#1d2d3e",
      "muted": "#475e75",
      "accent": "#0064d9",
      "accent_soft": "#ebf3ff"
    },
    "quality": 92,
    "headed": false,
    "burn_captions": false,
    "music": null,
    "music_volume_db": -22
  },
  "tts": {
    "engine": "kokoro",
    "voice": "af_heart",
    "lang": "en-us",
    "speed": 1.0,
    "lead_in_s": 0.35,
    "tail_pad_s": 0.55,
    "sentence_pause": 0.28,
    "clause_pause": 0.12,
    "max_chunk_phonemes": 220,
    "wpm_min": 125,
    "wpm_max": 175
  },
  "pronunciations": {
    "nginx": "/ˌɛndʒɪnˈɛks/",
    "SQLite": "/ˌɛskjuːɛlˈaɪt/"
  },
  "scenes": [
    {
      "id": "01_intro",
      "type": "card",
      "kicker": "PRODUCT DEMO",
      "title": "My App",
      "subtitle": "What it does in one crisp line",
      "bullets": ["Point one", "Point two", "Point three"],
      "narration": "Welcome to My App..."
    },
    {
      "id": "02_home",
      "type": "web",
      "url": "/",
      "wait_for": "main",
      "wait_ms": 600,
      "narration": "Here is the main workspace...",
      "actions": [
        { "do": "wait", "ms": 500 },
        { "do": "move", "selector": "nav a:first-child", "duration_ms": 650 },
        { "do": "highlight", "selector": "h1", "ms": 1800, "clear": true },
        { "do": "click", "selector": "button#open", "duration_ms": 550, "pause_ms": 600 },
        { "do": "scroll", "y": 420, "duration_ms": 900 },
        { "do": "scroll_to", "selector": "#results", "duration_ms": 800 },
        { "do": "type", "selector": "input[name='q']", "text": "hello", "delay_ms": 50 },
        { "do": "press", "key": "Enter" },
        { "do": "zoom", "selector": "#summary", "scale": 1.18, "ms": 2200 },
        { "do": "reset_zoom" },
        { "do": "hide_cursor" }
      ]
    }
  ]
}
```

## Supported Scene Types
- **`card`** — HTML/CSS/SVG slide rendered via Playwright (`title-card.html`). Set `"animate": true` (auto-enabled when using `metrics` or `diagram.animate_packets` / `at_s`) for deterministic 30fps motion video via `window.__pdvCardSeek(t)`. Supports:
  - `layout`: default, or `"chapter"` (with `chapter_num`)
  - `kicker`, `title`, `subtitle`, `bullets` (strings or `{ text, at_s }`), `columns`, `steps`
  - `metrics`: Hero Stat Callouts (`value` or `count_from`→`count_to`, `prefix`, `suffix`, `decimals`, `label`, `note`, `delta`, `variant`, `at_s`)
  - `comparison`: styled table (`headers`, `rows`, `highlight_col`)
  - `quote`: editorial pull-quote (`{ text, author, sub }`)
  - `diagram`: vector SVG flowchart (`{ width, height, animate_packets, groups, nodes, edges }`). Nodes support `at_s`/`at_seg`, `pulse`, and `variant` (`default`, `accent`, `accent2`, `soft`, `success`, `warn`, `danger`, `dark`). Edges support `at_s`/`at_seg`, `tone`, `label`, `label_pos: [x,y]`, `points: [[x,y],...]` (rounded-corner routed waypoints so edges never cross cards), `dashed`, and `packet: true`.
  - `progress`: top-right chapter stepper (`{ current, labels }`), `footer`, `footer_right`
- **`web`** — Live URL recorded on a **fresh isolated browser page** via Playwright CDP `Page.startScreencast`. Supports `setup_actions`, `mask_selectors` (pre-record blur), `chapter_badge` (persistent corner pill), and timed `actions`.
- **`electron`** (or `web` with `cdp_url`) — Attaches to a running Chromium/Electron window via `connect_over_cdp(cdp_url)` using optional `attach_url_contains` / `attach_title_contains` hints without closing the host window.
- **`split`** — Side-by-side compositor combining `left_video`/`left_scene` and `right_video`/`right_scene` with optional `left_label` / `right_label`.
- **`external`** — Pre-recorded MP4 clip (`video_path`) with optional honest `speed` ramp (e.g. `4.0`) and `speed_badge` (defaults to `"4× accelerated"`).

## Multi-Voice, Voice Blending, IPA & Engines
Define an optional top-level `"voices"` map (default dual-host pairing: `{ "Host": { "voice": "af_heart", "speed": 0.93 }, "Specialist": { "voice": "am_fenrir", "speed": 1.03 } }`), override `"engine"` / `"voice"` / `"voice_blend"` / `"speed"` / `"lang"` on any scene or segment, or pass a `"segments"` array inside a scene:
```json
"segments": [
  { "speaker": "Host", "text": "How fast does this update?", "pause_s": 0.72 },
  { "speaker": "Engineer", "text": "Changes show up as soon as you save." }
]
```
- **Kokoro voice blending:** Pass `"voice": "am_michael:0.65+am_fenrir:0.35"` or `"voice_blend": {"am_michael": 0.65, "am_fenrir": 0.35}` to combine two Kokoro style vectors.
- **IPA phoneme overrides (clean captions):** Keep normal uppercase acronyms (`AI`, `API`, `LLM`, `IDE`, `CI`, `HTTP`) directly in `text` (never manually space `"A I"`). For homographs or domain terms, wrap IPA in slashes in `"pronunciations"` (`"nginx": "/ˌɛndʒɪnˈɛks/"`) or inline as `[record](/ɹᵻkˈɔːɹd/)` — `tts.py` automatically strips inline IPA markup from `.srt`/`.vtt` captions.
- **Steady pacing guardrails:** `tts.max_chunk_phonemes` (default `220`) sub-chunks long segments at sentence boundaries to prevent Kokoro speed-up drift; `tts.wpm_min` / `tts.wpm_max` (default `125`–`175`) emit `[WARN]` for rushed or dragging lines.
- **Optional engines:** `kokoro` (default, 100% offline), `piper` (offline), `say` (macOS), `edge` (`edge-tts`, requires network), or `openai` (`gpt-4o-mini-tts`, requires `OPENAI_API_KEY`).
- **Voice audition pack:** Run `tts.py --sample "<line>" --voices "af_heart,am_fenrir,am_michael:0.65+am_fenrir:0.35" --sample-dir ./audition --audition-html` for single voices, or `tts.py --pairs "Default=af_heart|am_fenrir" --dialogue-json turns.json --sample-dir ./audition --audition-html` for back-and-forth dual-host Q&A pairs.
- **Speaker lookup & Q&A pacing:** `voices` keys match case-insensitively. Questions belong in their own segment ending in `?` (defaults: `0.50s` pre-question breath, `0.85s` thinking beat after `?`, `0.42s` between speakers, `0.30s` same speaker continuing; `lead_in_s` bumps to `0.75s` on scenes with `chapter`). Override per segment with `pause_before_s` / `pause_s`.
- Set `video.show_speakers: true` to prefix captions with speaker names.

## Per-Scene Controls
- `chapter`: Adds a clickable MP4 chapter marker (`FFMETADATA1`) starting at this scene.
- `transition` / `transition_duration`: Override global transition for the cut *into* this scene (e.g. `"dissolve"` inside one modal, `"smoothleft"` across pages, `"fade"`, `"wipeleft"`, `"cut"`).
- `setup_actions`: Same action grammar as `actions`, executed before recording starts.
- `mask_selectors`: CSS selectors blurred before frame 1 for privacy/sanitization.
- `chapter_badge`: String or `{ text, position, tone }` pill shown during the scene.
- `start_cursor`: `[x, y]` initial cursor position.

## Supported Actions (inside `web` / `electron` scenes)
| Action | Fields | Behavior |
|---|---|---|
| `goto` | `url`, `wait_for?`, `wait_ms?` | Navigate inside the same scene (keeps recording running). |
| `wait` | `ms` (or `fraction` of audio duration) | Hold frame smoothly. |
| `wait_for` | `selector`, `timeout_ms?` | Wait for element to be visible (real load state). |
| `move` | `selector` or `x`,`y`, `duration_ms?`, `cursor?` | Eased bezier glide (`pointer` / `hand` / `ibeam`). |
| `hover` | `selector`, `duration_ms?`, `pause_ms?` | Move to element and trigger hover state. |
| `click` | `selector` or `x`,`y`, `duration_ms?`, `pause_ms?`, `force?`, `scroll_into_view?` | Smooth move → press dip → ripple → real Playwright click. |
| `highlight` | `selector`, `ms?`, `clear?`, `label?` | Draw animated focus ring (+ optional pill label) around element. |
| `clear_highlights` | — | Remove all active highlight rings. |
| `spotlight` | `selector`, `ms?`, `dim?`, `clear?`, `label?` | Dim rest of viewport with crisp rounded cutout + optional callout pill. |
| `clear_spotlight` | — | Remove spotlight overlay. |
| `mask` / `clear_masks` | `selectors` (array) or `selector` | Blur/unblur sensitive DOM elements (emails, tokens, prompts). |
| `badge` / `clear_badge` | `text`, `position?` (`tl`/`tr`/`bl`/`br`), `tone?` (`dark`/`accent`/`warn`), `ms?` | Show/clear floating overlay pill badge. |
| `scroll` | `y` (delta or absolute via `absolute: true`), `selector?`, `duration_ms?` | Smooth eased scroll of window or scrollable container. |
| `scroll_to` | `selector`, `block?`, `duration_ms?` | Smoothly scroll element into view. |
| `type` | `selector`, `text`, `delay_ms?`, `clear?` | Click field smoothly, then type character-by-character. |
| `press` | `key`, `pause_ms?` | Press keyboard key (`Enter`, `Escape`, `Tab`, etc.). |
| `zoom` | `selector`, `scale?`, `duration_ms?`, `ms?` | Smooth CSS focus zoom centered on `selector`. |
| `reset_zoom` | `duration_ms?` | Return viewport scale cleanly to `1.0`. |
| `eval` | `js` | Run a small read-only/UI JS snippet when needed (e.g., open a section). |
| `hide_cursor` / `show_cursor` | — | Fade cursor out/in cleanly. |

Optional narration-synced pacing (works on BOTH card elements and web actions!):
- `"at_s": 2.5` — explicit seconds from scene start
- `"at_seg": 1` — exact start of TTS segment index `1` (from `manifest.json` measured `segment_timings`)
- `"at_seg_offset": 0.6` — seconds after that segment starts
- `"at_seg_frac": 0.45` — percentage through that segment (e.g., `0.45` = 45% through that speaker's line)

Subtitles default to **native toggleable `mov_text` soft subtitles** inside the MP4 (`video.embed_captions: true`, `video.burn_captions: false`), plus sidecar `.srt`/`.vtt`. Set `burn_captions: true` (or pass `--burn-captions`) only when hard-burned pixels are explicitly requested.

## Scene-Level Controls
- `min_duration_s`: Minimum scene clip duration even if narration is shorter.
- `pad_after_s`: Extra hold after narration ends (overrides `tts.tail_pad_s`).
- `allow_console_errors`: `true` only if an app intentionally logs expected errors in a scene; otherwise `verify.py` flags them.
- `ignore_http_statuses`: List of status codes to ignore in error checks (e.g. `[404]` for a favicon).
- `captions`: Optional override string for subtitle text (defaults to `narration`).