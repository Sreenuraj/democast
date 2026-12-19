# Pre-Demo Interview Questions

Ask only the questions the user has **not** already answered. Group them into one compact message with sensible defaults so the user can approve quickly.

| # | Question | Default if unspecified |
|---|---|---|
| 1 | **Purpose:** Who is this demo for and what action/impression should it leave? | Product walkthrough for stakeholders |
| 2 | **Audience:** Technical engineers, product/business leaders, or mixed? | Mixed (plain English, accurate terms) |
| 3 | **Length:** Target duration (e.g., 60 s, 2–3 min, 5 min)? | 2–4 minutes |
| 4 | **Key topics:** Ordered list of concepts, flows, or pages to cover? | Overview → core workflow → results |
| 5 | **Tone:** Crisp & executive, friendly & conversational, or technical deep-dive? | Crisp, clear, confident |
| 6 | **Language & voice:** Language code + preferred narrator voice (can audition samples)? | `en-us`, `af_heart` (or `am_michael`) |
| 7 | **Must show:** Specific screens, states, runs, or interactions that must appear? | Verified core screens with real data |
| 8 | **Must avoid:** Secrets, internal URLs, unfinished tabs, costly live runs, or jargon? | No secrets, no paid runs, no fake screens |
| 9 | **Output & style:** Resolution (`1920×1080` / `1280×720`), theme (`dark` / `light`), captions (sidecar vs burned-in), output folder? | `1920×1080` @ 30 fps, `light` (matching the app), sidecar `.srt`/`.vtt`, `demo-output/<name>/` |
| 10 | **Missing dependencies (only ask if `check_deps.py` reports gaps):** OK to install missing Python packages (`kokoro-onnx`, `playwright`, Chromium) and download the offline voice model (~337 MB)? | Ask explicitly before installing or downloading anything |

Tips:
- When a project has acronyms or product names, offer to audition 2–3 voices with `--sample` before recording the full video.
- Write narration for the **chosen audience's ears**: explain unfamiliar acronyms the first time, avoid reading internal IDs/table names out loud, and keep sentences short and conversational.