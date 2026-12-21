#!/usr/bin/env python3
"""One-command pipeline runner: tts -> cards -> record -> assemble -> verify."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import assemble as assemble_mod  # noqa: E402
import cards as cards_mod  # noqa: E402
import record as record_mod  # noqa: E402
import tts as tts_mod  # noqa: E402
import verify as verify_mod  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="Run full or partial product-demo-video pipeline.")
    ap.add_argument("demo_json", help="Path to demo.json")
    ap.add_argument("--scene", help="Regenerate only comma-separated scene id(s), then re-assemble & verify")
    ap.add_argument("--skip-tts", action="store_true")
    ap.add_argument("--skip-cards", action="store_true")
    ap.add_argument("--skip-record", action="store_true")
    ap.add_argument("--skip-verify", action="store_true")
    ap.add_argument("--engine", choices=["kokoro", "piper", "say", "edge", "openai"], help="Override tts.engine")
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--burn-captions", action="store_true")
    ap.add_argument("--music", help="Optional background music file")
    args = ap.parse_args()

    if not args.skip_tts:
        rc = tts_mod.generate_tts(args.demo_json, scene_filter=args.scene, engine_override=args.engine)
        if rc != 0:
            return rc
    if not args.skip_cards:
        rc = cards_mod.render_cards(args.demo_json, scene_filter=args.scene)
        if rc != 0:
            return rc
    if not args.skip_record:
        rc = record_mod.record_scenes(args.demo_json, scene_filter=args.scene, headed_override=args.headed)
        if rc != 0:
            return rc
    rc = assemble_mod.assemble(
        args.demo_json,
        burn_captions_override=True if args.burn_captions else None,
        music_override=args.music,
    )
    if rc != 0:
        return rc
    if not args.skip_verify:
        return verify_mod.verify(args.demo_json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())