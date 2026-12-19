#!/usr/bin/env python3
"""Render intro/chapter/outro/diagram HTML cards to PNG -> H.264 MP4 via Playwright + ffmpeg."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import (  # noqa: E402
    TEMPLATES_DIR,
    load_demo,
    load_manifest,
    media_duration,
    save_manifest,
    selected_scenes,
)


def render_cards(demo_path: str | Path, scene_filter: str | None = None) -> int:
    config, _out_dir, build_dir = load_demo(demo_path)
    manifest = load_manifest(build_dir)
    vcfg = config["video"]
    width = int(vcfg["width"])
    height = int(vcfg["height"])
    fps = int(vcfg["fps"])
    crf = int(vcfg["crf"])
    preset = str(vcfg["preset"])
    theme = str(vcfg.get("theme", "dark"))
    accent = str(vcfg.get("accent", "#38bdf8"))
    palette = vcfg.get("palette") or None
    template_uri = (TEMPLATES_DIR / "title-card.html").resolve().as_uri()

    scenes = [s for s in selected_scenes(config, scene_filter) if s.get("type") == "card"]
    if not scenes:
        print("[cards] No card scenes selected.")
        return 0

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=1)
        page = context.new_page()

        for scene in scenes:
            sid = scene["id"]
            entry = manifest["scenes"].get(sid) or {}
            dur = float(entry.get("audio_duration_s") or scene.get("duration_s") or 3.5)
            png_path = build_dir / "cards" / f"{sid}.png"
            mp4_path = build_dir / "recordings" / f"{sid}.mp4"

            payload = {
                "theme": scene.get("theme", theme),
                "accent": scene.get("accent", accent),
                "palette": scene.get("palette", palette),
                "kicker": scene.get("kicker"),
                "title": scene.get("title"),
                "subtitle": scene.get("subtitle"),
                "bullets": scene.get("bullets"),
                "columns": scene.get("columns"),
                "steps": scene.get("steps"),
                "diagram": scene.get("diagram"),
                "footer": scene.get("footer"),
                "footer_right": scene.get("footer_right"),
            }
            page.goto(template_uri, wait_until="load")
            page.evaluate(f"window.renderCard({json.dumps(payload)})")
            page.evaluate("() => document.fonts ? document.fonts.ready : Promise.resolve()")
            page.wait_for_timeout(120)
            page.screenshot(path=str(png_path), full_page=False)

            cmd = [
                "ffmpeg",
                "-y",
                "-loop",
                "1",
                "-i",
                str(png_path),
                "-t",
                f"{dur:.4f}",
                "-r",
                str(fps),
                "-vf",
                f"scale={width}:{height}:flags=lanczos,format=yuv420p",
                "-c:v",
                "libx264",
                "-preset",
                preset,
                "-crf",
                str(crf),
                "-movflags",
                "+faststart",
                "-an",
                str(mp4_path),
            ]
            res = subprocess.run(cmd, capture_output=True, text=True)
            if res.returncode != 0:
                raise RuntimeError(f"ffmpeg failed for card {sid}: {res.stderr[-800:]}")

            vdur = media_duration(mp4_path)
            entry.update(
                {
                    "id": sid,
                    "type": "card",
                    "card_png": str(png_path),
                    "video_path": str(mp4_path),
                    "video_duration_s": round(vdur, 4),
                    "console_errors": [],
                    "page_errors": [],
                    "http_errors": [],
                }
            )
            manifest["scenes"][sid] = entry
            print(f"[cards] {sid}: {vdur:.2f}s -> {mp4_path.name}")

        context.close()
        browser.close()

    save_manifest(build_dir, manifest)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Render card scenes to PNG and H.264 MP4.")
    ap.add_argument("demo_json", help="Path to demo.json")
    ap.add_argument("--scene", help="Comma-separated scene id(s)")
    args = ap.parse_args()
    return render_cards(args.demo_json, scene_filter=args.scene)


if __name__ == "__main__":
    raise SystemExit(main())