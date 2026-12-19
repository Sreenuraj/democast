# Lessons Learned (Production Demo Best Practices)

Field-tested patterns distilled from building real narrated demos with this skill:

1. **Always use a fresh browser page per scene** — SPAs keep modals, drawers, and active tabs in memory across hash-route changes (`/#matrix` → `/#lab/scorecard`). Reusing one `page` can silently leave an open modal covering the next page. `record.py` now creates and closes a new `page` per web scene automatically.
2. **Use `setup_actions` so frame 1 matches narration immediately** — Never spend the first 3 seconds of narration clicking through run lists or modal openers to reach the tab you are already describing. Put navigation/selection/tab-opening clicks in `setup_actions` (runs before `t=0`), and reserve `actions` for highlighting, scrolling, and interactive gestures.
3. **One clip per tab or page, then stitch smoothly** — Recording each tab (e.g., Timeline / Verdict / Execution / Trace) and each page as its own short isolated clip makes editing/re-recording effortless and eliminates mid-demo clutter.
4. **Match transitions to the cut** — Use `"dissolve"` (or `"fade"`) when switching tabs inside the same view/modal, and `"smoothleft"` (morph-style slide) when moving between top-level pages or slides (`video.transition` default + per-scene `transition` override).
5. **Prefer vector SVG flowcharts over dense bullet slides** — Use `diagram` (`nodes`, `edges`, `groups`, `badges`) on card scenes to explain architectures, evaluation pipelines, and cause/effect flows visually.
6. **Match the slide palette to the product UI** — Use `video.palette` so intro/chapter/outro slides share the target app's exact canvas, surface, border, and brand accent colors (no jarring dark-slide → light-app flash).
7. **Auto-scroll inner containers** — Modern dashboard SPAs keep `window.scrollY == 0` and scroll inside `overflow-y: auto` divs. `cursor.js` detects the largest visible scrollable container automatically.
8. **Accelerate long waits honestly** — When recording a live background job, you do not need to hold on real-time waiting; speed-fit the recorded clip with `ffmpeg setpts` and disclose the acceleration in narration.
9. **Check `web_motion` AND visually verify frames** — Automated `ffprobe`/loudness checks can pass even on a frozen scene or a leaked modal. Always check `frames_captured` (`web_motion` warns on `<10` frames) and inspect `build/contact_sheet.png`!
10. **Match exact narration terminology** — Do not call a system "black box" if your harness reads internal database tables; use the exact tab/label names shown on screen.
11. **Write narration for human ears, not code parsers** — Remember demos are for humans, including non-engineers:
    - Spell out/explain domain acronyms the first time you say them (*"a large language model, or LLM"*, *"role-based access control, or RBAC"*, *"a command-line tool, or CLI"*).
    - Keep raw code names, internal rule IDs, database table names, and long identifier strings (like `BILLING_ADMIN_ROLE_V2` or `ERR_AUTH_042`) **on screen only** — in speech, say what they mean (*"a clear set of verdict rules"*, *"the admin billing role instead of read-only access"*, *"a missing permission error"*).
    - Use short, natural, conversational sentences with varied rhythm instead of dense brochure prose.