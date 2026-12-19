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
    "clause_pause": 0.12
  },
  "pronunciations": {
    "API": "A P I",
    "CLI": "C L I"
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
- **`card`** — HTML/CSS slide rendered via Playwright (`title-card.html`) to crisp PNG → MP4. Supports `kicker`, `title`, `subtitle`, `bullets`, `columns`, `steps`, **`diagram`** (vector SVG flowchart: `{ width, height, groups, nodes, edges }`), `footer`, `footer_right`, and `duration_s` (auto-matched to narration if narration is set).
- **`web`** — Live URL recorded on a **fresh isolated browser page** via Playwright CDP `Page.startScreencast`. Supports **`setup_actions`** (executed *before* `t=0` so frame 1 starts on the exact tab/run/modal being narrated) and **`actions`** (timed gestures recorded on camera).
- **`external`** — Pre-recorded MP4 clip (e.g., an accelerated live execution) referenced in `manifest.json`.

## Per-Scene Controls
- `transition` / `transition_duration`: Override global transition for the cut *into* this scene (e.g. `"dissolve"` inside one modal, `"smoothleft"` across pages, `"fade"`, `"wipeleft"`, `"cut"`).
- `setup_actions`: Same action grammar as `actions`, executed before recording starts.
- `start_cursor`: `[x, y]` initial cursor position.

## Supported Actions (inside `web` scenes)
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
| `scroll` | `y` (delta or absolute via `absolute: true`), `selector?`, `duration_ms?` | Smooth eased scroll of window or scrollable container. |
| `scroll_to` | `selector`, `block?`, `duration_ms?` | Smoothly scroll element into view. |
| `type` | `selector`, `text`, `delay_ms?`, `clear?` | Click field smoothly, then type character-by-character. |
| `press` | `key`, `pause_ms?` | Press keyboard key (`Enter`, `Escape`, `Tab`, etc.). |
| `zoom` | `selector`, `scale?`, `duration_ms?`, `ms?` | Smooth CSS focus zoom centered on `selector`. |
| `reset_zoom` | `duration_ms?` | Return viewport scale cleanly to `1.0`. |
| `eval` | `js` | Run a small read-only/UI JS snippet when needed (e.g., open a section). |
| `hide_cursor` / `show_cursor` | — | Fade cursor out/in cleanly. |

Optional per-action pacing: set `"at_s": 2.5` to wait until scene elapsed time reaches `2.5 s` before starting that action, keeping motions locked to spoken phrases!

## Scene-Level Controls
- `min_duration_s`: Minimum scene clip duration even if narration is shorter.
- `pad_after_s`: Extra hold after narration ends (overrides `tts.tail_pad_s`).
- `allow_console_errors`: `true` only if an app intentionally logs expected errors in a scene; otherwise `verify.py` flags them.
- `ignore_http_statuses`: List of status codes to ignore in error checks (e.g. `[404]` for a favicon).
- `captions`: Optional override string for subtitle text (defaults to `narration`).