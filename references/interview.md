# Pre-Demo `grill-me` Alignment Interview

Do **not** run a passive checklist and rush into recording. Before authoring `demo.json`, modifying scripts, or recording a single frame, run an adaptive **`grill-me` design-tree interview** until **both you and the user** share the exact same mental model of the story, purpose, boundaries, and proof.

## Step 0 — Independent Fact-Finding First (Agent's Job)
Before asking questions:
- Read the **actual target repositories directly** (README, architecture, CI scripts, authoring workflows, live APIs) — never rely solely on stale summary docs or old notes.
- Note what is live/verified, what runs via CLI vs. UI, what requires paid API calls, and what might contain private data.

## Step 1 — Adaptive Frontier Rounds (`❓ Q / ➡️ Recommended`)
Ask only unsettled branches (skip anything already clearly answered). Group 4–6 sharp questions per round, each with your concrete `➡️ Recommended` answer so the user can either accept quickly or correct your assumption immediately.

| Branch | Key Question to Settle | Why It Matters |
|---|---|---|
| **A. Core Thesis (What Are We Selling?)** | Are we selling **a product/UI**, or **the team's capability, engineering principles, and practices** (using real systems as proof)? | Prevents over-selling UI chrome when the real buyer cares about engineering rigor. |
| **B. Structure (Connected vs. Independent)** | If showing multiple systems, are they **one connected pipeline** or **separate, independent paths/examples** showing different ways to solve the problem? | Stops the narrator from falsely framing unrelated repos as one product suite. |
| **C. Real Action vs. Static Tour** | Which **live/real actions** must happen on camera (e.g., running an actual test via CLI/UI, triggering a live request and watching telemetry refresh, showing how engineers *author* tests)? | Static UI tours feel like slideware; real executions prove the principles work. |
| **D. CLI / Authoring / Behind-the-Scenes** | Should we show **how CI runs (CLI)** and **how the team authors tests consistently** (rules, workflows, invariants) — clarifying that the UI is only a local convenience? | Crucial credibility builder for technical buyers and engineering leaders. |
| **E. Audience, Tone & Voice** | Who is the viewer (business, technical, mixed)? Single crisp voice or dual-host dialogue? **Would you like me to generate a short interactive voice audition pack (`audition.html` + WAVs) so you can listen and pick your preferred voice(s) or blends before we record?** Any length target? | Sets spoken cadence, acronym handling, and lets the user choose a voice by ear instead of guessing from names. |
| **F. Data, Privacy & Paid Calls** | Which real data/states are safe to show? What must be masked/blurred? Are any **paid live LLM/API calls** approved, or strictly mocked/stored runs? | Zero leaked names/secrets and zero surprise bills. |
| **G. Captions, Visuals & Output** | Resolution/theme/brand palette? **Native toggleable soft subtitles (`mov_text` inside MP4 — default, toggleable in QuickTime/VLC)** vs. burned-in pixels? Chapter markers? | Avoids un-removable captions or mismatched aesthetics. |
| **H. Batch-by-Batch Review Plan** | Confirm building & visually reviewing **in batches** (Batch 1: animated cards → Batch 2: Path 1 → Batch 3: Path 2 → Batch 4: Path 3 → final stitch) rather than blindly rendering everything at once. | Catches overlapping SVG lines, empty screens, and A/V timing drift early! |

## Step 2 — Hard Stop Gate
Do **not** write the full production video until the user confirms:
1. The **core thesis** (team/capability vs. product),
2. The **exact relationship** between featured systems (connected vs. independent paths),
3. The **real on-camera runs/authoring demos**,
4. The **voice selection** (generate an audition pack with `tts.py --sample ... --audition-html` whenever the user wants to compare voices or blends by ear), and
5. The **batch review sequence**.

Tips:
- Write narration for **human ears, not code parsers**: explain acronyms on first mention, avoid reading raw IDs or stale test counts aloud, cut AI-slop phrasing (em-dash run-ons, colon reveals, trailing `-ing` fillers, summary-recap/pleading endings), and keep spoken beats tight and conversational.
- Always offer to generate an interactive voice audition pack (`tts.py --sample "<realistic line with domain terms>" --voices ... --audition-html`) before synthesizing a multi-scene demo so the user can pick the voice(s) and pacing by ear.