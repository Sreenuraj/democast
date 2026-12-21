#!/usr/bin/env python3
"""Render intro/chapter/metrics/comparison/quote/diagram HTML cards to PNG or 30fps animated H.264 MP4."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import (  # noqa: E402
    TEMPLATES_DIR,
    load_demo,
    load_manifest,
    media_duration,
    resolve_beat_time,
    save_manifest,
    selected_scenes,
)


def _scene_wants_animation(scene: dict[str, Any]) -> bool:
    if scene.get("animate") is True:
        return True
    if scene.get("animate") is False:
        return False
    diag = scene.get("diagram") or {}
    if diag.get("animate_packets") or any(("at_s" in n or "at_seg" in n) for n in (diag.get("nodes") or [])):
        return True
    if any(("at_s" in m or "at_seg" in m) for m in (scene.get("metrics") or [])):
        return True
    if scene.get("metrics"):
        return True
    return False


def _resolve_card_beats(payload: dict[str, Any], seg_timings: list[dict[str, Any]]) -> None:
    """Resolve at_seg/at_seg_offset/at_seg_frac into concrete at_s values using measured TTS segment timings."""
    if not seg_timings:
        return
    def _stamp(obj: dict[str, Any]) -> None:
        if "at_seg" in obj and "at_s" not in obj:
            obj["at_s"] = round(resolve_beat_time(obj, seg_timings, 0.0), 3)

    for key in ("bullets", "columns", "steps", "metrics"):
        items = payload.get(key)
        if isinstance(items, list):
            for it in items:
                if isinstance(it, dict):
                    _stamp(it)
    comp = payload.get("comparison")
    if isinstance(comp, dict) and isinstance(comp.get("rows"), list):
        for r in comp["rows"]:
            if isinstance(r, dict):
                _stamp(r)
    diag = payload.get("diagram")
    if isinstance(diag, dict):
        for k in ("groups", "nodes", "edges"):
            for it in (diag.get(k) or []):
                if isinstance(it, dict):
                    _stamp(it)


def _seg_intersects_rect(x1: float, y1: float, x2: float, y2: float, r: dict[str, Any], pad: float = 4.0) -> bool:
    rx0, ry0 = float(r["x"]) + pad, float(r["y"]) + pad
    rx1, ry1 = float(r["x"]) + float(r["w"]) - pad, float(r["y"]) + float(r["h"]) - pad
    # Sample 18 points along segment (fast, exact enough for SVG layout audit)
    for k in range(1, 18):
        t = k / 18.0
        px = x1 + (x2 - x1) * t
        py = y1 + (y2 - y1) * t
        if rx0 < px < rx1 and ry0 < py < ry1:
            return True
    return False


def _audit_diagram_overlaps(sid: str, diag: dict[str, Any] | None) -> None:
    if not isinstance(diag, dict):
        return
    nodes = diag.get("nodes") or []
    groups = diag.get("groups") or []
    for n in nodes:
        lines = n.get("sub") if isinstance(n.get("sub"), list) else ([n["sub"]] if n.get("sub") else [])
        min_h = (72 if n.get("badge") else 44) + (30 + max(0, len(lines) - 1) * 24 if lines else 8) + 24
        if float(n.get("h", 0)) < min_h:
            print(f"  [WARN] {sid}: SVG node '{n.get('id')}' h={n.get('h')} < safe {min_h} (auto-expanded, adjust edge anchors if needed).")
    by_id = {n["id"]: n for n in nodes if "id" in n}
    for e in (diag.get("edges") or []):
        a = by_id.get(e.get("from"))
        b = by_id.get(e.get("to"))
        if not a or not b:
            continue
        def _pt(n, side, default_side):
            s = side or default_side
            if s == "bottom": return n["x"] + n["w"] / 2, n["y"] + n["h"]
            if s == "top": return n["x"] + n["w"] / 2, n["y"]
            if s == "left": return n["x"], n["y"] + n["h"] / 2
            return n["x"] + n["w"], n["y"] + n["h"] / 2
        pts = [_pt(a, e.get("from_side"), "right")] + [tuple(p) for p in (e.get("points") or [])] + [_pt(b, e.get("to_side"), "left")]
        e_at = e.get("at_s")
        a_at = a.get("at_s")
        b_at = b.get("at_s")
        if e_at is not None and (a_at is not None and e_at < a_at or b_at is not None and e_at < b_at):
            print(f"  [WARN] {sid}: SVG edge {e.get('from')}->{e.get('to')} appears (at_s={e_at}) before endpoints ({a_at}, {b_at})!")
        for i in range(len(pts) - 1):
            x1, y1 = pts[i]
            x2, y2 = pts[i + 1]
            for n in nodes:
                if n["id"] in (e.get("from"), e.get("to")):
                    continue
                if _seg_intersects_rect(x1, y1, x2, y2, n):
                    print(f"  [WARN] {sid}: SVG edge {e.get('from')}->{e.get('to')} crosses node '{n['id']}'! Add explicit 'points' waypoints.")
            for g in groups:
                lbl = g.get("label") or ""
                if lbl:
                    lbl_box = {"x": g["x"] + 16, "y": g["y"] + 10, "w": len(lbl) * 10.5 + 24, "h": 28}
                    if _seg_intersects_rect(x1, y1, x2, y2, lbl_box, pad=0):
                        print(f"  [WARN] {sid}: SVG edge {e.get('from')}->{e.get('to')} crosses group label '{lbl}'!")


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
    accent2 = vcfg.get("accent2") or None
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
            animate = _scene_wants_animation(scene)

            payload = {
                "theme": scene.get("theme", theme),
                "accent": scene.get("accent", accent),
                "accent2": scene.get("accent2", accent2),
                "palette": scene.get("palette", palette),
                "layout": scene.get("layout"),
                "chapter_num": scene.get("chapter_num"),
                "kicker": scene.get("kicker"),
                "title": scene.get("title"),
                "subtitle": scene.get("subtitle"),
                "bullets": scene.get("bullets"),
                "columns": scene.get("columns"),
                "steps": scene.get("steps"),
                "metrics": scene.get("metrics"),
                "comparison": scene.get("comparison"),
                "quote": scene.get("quote"),
                "gallery": scene.get("gallery"),
                "diagram": scene.get("diagram"),
                "progress": scene.get("progress"),
                "footer": scene.get("footer"),
                "footer_right": scene.get("footer_right"),
                "animate": animate,
                "duration_s": dur,
            }
            import copy
            payload = copy.deepcopy(payload)
            _resolve_card_beats(payload, entry.get("segment_timings") or [])
            _audit_diagram_overlaps(sid, payload.get("diagram"))
            page.goto(template_uri, wait_until="load")
            page.evaluate(f"window.renderCard({json.dumps(payload)})")
            page.evaluate("() => document.fonts ? document.fonts.ready : Promise.resolve()")
            page.wait_for_timeout(80)

            if animate:
                n_frames = max(2, int(round(dur * fps)))
                mid_frame = max(0, min(n_frames - 1, int(n_frames * 0.72)))
                cmd = [
                    "ffmpeg",
                    "-y",
                    "-f",
                    "image2pipe",
                    "-vcodec",
                    "mjpeg",
                    "-framerate",
                    str(fps),
                    "-i",
                    "-",
                    "-vf",
                    f"scale={width}:{height}:flags=lanczos:in_range=full:out_range=tv,format=yuv420p",
                    "-color_range",
                    "tv",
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
                proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
                assert proc.stdin is not None
                for i in range(n_frames):
                    t_s = i / fps
                    page.evaluate("t => window.__pdvCardSeek && window.__pdvCardSeek(t)", t_s)
                    jpeg = page.screenshot(type="jpeg", quality=92, full_page=False)
                    proc.stdin.write(jpeg)
                    if i == mid_frame:
                        png_path.write_bytes(jpeg)
                proc.stdin.close()
                stderr_out = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
                rc = proc.wait()
                if rc != 0:
                    raise RuntimeError(f"ffmpeg animated card encode failed for {sid}: {stderr_out[-800:]}")
                vdur = media_duration(mp4_path)
                mode_lbl = f"animated {n_frames}f"
            else:
                page.evaluate("t => window.__pdvCardSeek && window.__pdvCardSeek(t)", 999.0)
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
                mode_lbl = "static"

            entry.update(
                {
                    "id": sid,
                    "type": "card",
                    "card_png": str(png_path),
                    "video_path": str(mp4_path),
                    "video_duration_s": round(vdur, 4),
                    "animated": animate,
                    "console_errors": [],
                    "page_errors": [],
                    "http_errors": [],
                }
            )
            manifest["scenes"][sid] = entry
            save_manifest(build_dir, manifest)
            print(f"[cards] {sid}: {vdur:.2f}s ({mode_lbl}) -> {mp4_path.name}")

        context.close()
        browser.close()

    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Render card scenes to PNG or animated H.264 MP4.")
    ap.add_argument("demo_json", help="Path to demo.json")
    ap.add_argument("--scene", help="Comma-separated scene id(s)")
    args = ap.parse_args()
    return render_cards(args.demo_json, scene_filter=args.scene)


if __name__ == "__main__":
    raise SystemExit(main())