#!/usr/bin/env python3
"""Record web scenes via Playwright CDP Page.startScreencast synced to measured audio duration."""

from __future__ import annotations

import argparse
import base64
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from playwright.sync_api import Page, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import (  # noqa: E402
    SKILL_DIR,
    load_demo,
    load_manifest,
    media_duration,
    resolve_beat_time,
    resolve_url,
    save_manifest,
    selected_scenes,
)

CURSOR_JS = (SKILL_DIR / "scripts" / "cursor.js").read_text(encoding="utf-8")


def _inject_cursor(page: Page, accent: str) -> None:
    try:
        page.evaluate(CURSOR_JS)
        page.evaluate("accent => window.__pdv && window.__pdv.init(accent)", accent)
    except Exception:
        pass


def _wait_ready(
    page: Page,
    wait_for: str | None,
    wait_ms: int,
    timeout_ms: int = 20000,
    wait_not_text: str | None = None,
) -> None:
    try:
        page.wait_for_load_state("networkidle", timeout=min(timeout_ms, 8000))
    except Exception:
        pass
    if wait_for:
        page.locator(wait_for).first.wait_for(state="visible", timeout=timeout_ms)
    if wait_not_text:
        try:
            page.wait_for_function(
                "txt => !document.body || !document.body.innerText.includes(txt)",
                arg=wait_not_text,
                timeout=timeout_ms,
            )
        except Exception:
            pass
    try:
        page.evaluate("() => document.fonts ? document.fonts.ready : Promise.resolve()")
    except Exception:
        pass
    if wait_ms > 0:
        page.wait_for_timeout(wait_ms)


def _element_box(page: Page, selector: str, scroll_into_view: bool = False) -> dict[str, float]:
    loc = page.locator(selector).first
    loc.wait_for(state="visible", timeout=15000)
    if scroll_into_view:
        try:
            loc.evaluate("el => el.scrollIntoView({ behavior: 'smooth', block: 'center' })")
            page.wait_for_timeout(450)
        except Exception:
            pass
    box = loc.bounding_box()
    if not box:
        raise RuntimeError(f"Could not determine bounding box for selector: {selector}")
    return box


def _run_action(
    page: Page,
    action: dict[str, Any],
    base_url: str,
    accent: str,
    t_start: float,
    target_dur: float,
    segment_timings: list[dict[str, Any]] | None = None,
) -> None:
    # Optional phrase-locked timestamp relative to scene start (supports at_s or at_seg/at_seg_frac/at_seg_offset)
    if "at_s" in action or "at_seg" in action:
        beat_s = resolve_beat_time(action, segment_timings, 0.0)
        wait_s = beat_s - (time.monotonic() - t_start)
        if wait_s > 0.01:
            page.wait_for_timeout(int(wait_s * 1000))

    kind = action.get("do")
    if kind == "wait":
        if "fraction" in action:
            ms = int(float(action["fraction"]) * target_dur * 1000)
        else:
            ms = int(action.get("ms", 500))
        if ms > 0:
            page.wait_for_timeout(ms)
        return

    if kind == "wait_for":
        page.locator(action["selector"]).first.wait_for(
            state="visible", timeout=int(action.get("timeout_ms", 15000))
        )
        return

    if kind == "goto":
        url = resolve_url(base_url, action["url"])
        page.goto(url, wait_until="domcontentloaded", timeout=30000)
        _wait_ready(page, action.get("wait_for"), int(action.get("wait_ms", 500)))
        _inject_cursor(page, accent)
        return

    if kind == "move":
        dur = int(action.get("duration_ms", 600))
        if "selector" in action:
            b = _element_box(page, action["selector"], bool(action.get("scroll_into_view", False)))
            tx, ty = b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
        else:
            tx, ty = float(action["x"]), float(action["y"])
        page.evaluate("([x,y,d]) => window.__pdv.moveTo(x,y,d,'house')", [tx, ty, dur])
        page.mouse.move(tx, ty)
        if action.get("pause_ms"):
            page.wait_for_timeout(int(action["pause_ms"]))
        return

    if kind == "hover":
        dur = int(action.get("duration_ms", 550))
        b = _element_box(page, action["selector"], bool(action.get("scroll_into_view", False)))
        tx, ty = b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
        page.evaluate("([x,y,d]) => window.__pdv.moveTo(x,y,d,'house')", [tx, ty, dur])
        page.locator(action["selector"]).first.hover(timeout=10000)
        if action.get("pause_ms"):
            page.wait_for_timeout(int(action["pause_ms"]))
        return

    if kind == "click":
        dur = int(action.get("duration_ms", 550))
        if "selector" in action:
            sel = action["selector"]
            b = _element_box(page, sel, bool(action.get("scroll_into_view", False)))
            tx, ty = b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
            page.evaluate("([x,y,d]) => window.__pdv.moveTo(x,y,d,'house')", [tx, ty, dur])
            page.evaluate("() => window.__pdv.press(true)")
            page.wait_for_timeout(90)
            page.evaluate("([x,y]) => window.__pdv.ripple(x,y)", [tx, ty])
            try:
                page.locator(sel).first.click(timeout=10000, force=bool(action.get("force", False)))
            except Exception:
                page.mouse.click(tx, ty)
            page.wait_for_timeout(110)
            page.evaluate("() => window.__pdv.press(false)")
        else:
            tx, ty = float(action["x"]), float(action["y"])
            page.evaluate("([x,y,d]) => window.__pdv.moveTo(x,y,d,'house')", [tx, ty, dur])
            page.evaluate("() => window.__pdv.press(true)")
            page.wait_for_timeout(90)
            page.evaluate("([x,y]) => window.__pdv.ripple(x,y)", [tx, ty])
            page.mouse.click(tx, ty)
            page.wait_for_timeout(110)
            page.evaluate("() => window.__pdv.press(false)")
        _inject_cursor(page, accent)
        if action.get("pause_ms"):
            page.wait_for_timeout(int(action["pause_ms"]))
        return

    if kind == "highlight":
        b = _element_box(page, action["selector"], bool(action.get("scroll_into_view", False)))
        rect = {"left": b["x"], "top": b["y"], "width": b["width"], "height": b["height"]}
        page.evaluate("([r, lbl]) => window.__pdv.highlightRect(r, lbl)", [rect, action.get("label")])
        hold_ms = int(action.get("ms", 1600))
        if hold_ms > 0:
            page.wait_for_timeout(hold_ms)
        if action.get("clear", False):
            page.evaluate("() => window.__pdv.clearHighlights()")
        return

    if kind == "clear_highlights":
        page.evaluate("() => window.__pdv.clearHighlights()")
        return

    if kind == "spotlight":
        b = _element_box(page, action["selector"], bool(action.get("scroll_into_view", False)))
        rect = {"left": b["x"], "top": b["y"], "width": b["width"], "height": b["height"]}
        dim = float(action.get("dim", 0.56))
        page.evaluate(
            "([r, lbl, d]) => window.__pdv.spotlightRect(r, lbl, d)",
            [rect, action.get("label"), dim],
        )
        hold_ms = int(action.get("ms", 1800))
        if hold_ms > 0:
            page.wait_for_timeout(hold_ms)
        if action.get("clear", False):
            page.evaluate("() => window.__pdv.clearSpotlight()")
        return

    if kind == "clear_spotlight":
        page.evaluate("() => window.__pdv.clearSpotlight()")
        return

    if kind == "mask":
        sels = action.get("selectors") or ([action["selector"]] if action.get("selector") else [])
        page.evaluate("sels => window.__pdv.maskSelectors(sels)", sels)
        return

    if kind == "clear_masks":
        page.evaluate("() => window.__pdv.clearMasks()")
        return

    if kind == "badge":
        page.evaluate(
            "([txt, pos, tone, id]) => window.__pdv.setBadge(txt, pos, tone, id)",
            [
                action.get("text", ""),
                action.get("position", "tl"),
                action.get("tone", "dark"),
                action.get("id", "main"),
            ],
        )
        if action.get("ms"):
            page.wait_for_timeout(int(action["ms"]))
        return

    if kind == "clear_badge":
        page.evaluate("() => window.__pdv.clearBadges()")
        return

    if kind == "scroll":
        dur = int(action.get("duration_ms", 800))
        dy = float(action.get("y", 400))
        absolute = bool(action.get("absolute", False))
        sel = action.get("selector")
        if sel:
            page.locator(sel).first.evaluate(
                "(el, args) => window.__pdv.smoothScroll(el, args.dy, args.abs, args.dur)",
                {"dy": dy, "abs": absolute, "dur": dur},
            )
        else:
            page.evaluate(
                "args => window.__pdv.smoothScroll(null, args.dy, args.abs, args.dur)",
                {"dy": dy, "abs": absolute, "dur": dur},
            )
        if action.get("pause_ms"):
            page.wait_for_timeout(int(action["pause_ms"]))
        return

    if kind == "scroll_to":
        sel = action["selector"]
        block = action.get("block", "center")
        dur = int(action.get("duration_ms", 700))
        page.locator(sel).first.evaluate(
            "(el, block) => el.scrollIntoView({ behavior: 'smooth', block })", block
        )
        page.wait_for_timeout(dur)
        return

    if kind == "type":
        sel = action["selector"]
        b = _element_box(page, sel, bool(action.get("scroll_into_view", False)))
        tx, ty = b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
        page.evaluate("([x,y]) => window.__pdv.moveTo(x,y,450,'house')", [tx, ty])
        loc = page.locator(sel).first
        loc.click(timeout=10000)
        if action.get("clear", False):
            loc.fill("")
        loc.type(str(action.get("text", "")), delay=int(action.get("delay_ms", 45)))
        if action.get("pause_ms"):
            page.wait_for_timeout(int(action["pause_ms"]))
        return

    if kind == "press":
        page.keyboard.press(str(action["key"]))
        if action.get("pause_ms"):
            page.wait_for_timeout(int(action["pause_ms"]))
        return

    if kind == "select":
        sel = action["selector"]
        loc = page.locator(sel).first
        loc.wait_for(state="visible", timeout=15000)
        if "value" in action:
            loc.select_option(value=str(action["value"]))
        elif "label" in action:
            loc.select_option(label=str(action["label"]))
        if action.get("pause_ms"):
            page.wait_for_timeout(int(action["pause_ms"]))
        return

    if kind == "zoom":
        b = _element_box(page, action["selector"], bool(action.get("scroll_into_view", False)))
        rect = {"left": b["x"], "top": b["y"], "width": b["width"], "height": b["height"]}
        scale = float(action.get("scale", 1.16))
        dur = int(action.get("duration_ms", 700))
        page.evaluate("([r,s,d]) => window.__pdv.zoomTo(r,s,d)", [rect, scale, dur])
        page.wait_for_timeout(dur)
        if action.get("ms"):
            page.wait_for_timeout(int(action["ms"]))
        return

    if kind == "reset_zoom":
        dur = int(action.get("duration_ms", 550))
        page.evaluate("d => window.__pdv.resetZoom(d)", dur)
        page.wait_for_timeout(dur)
        return

    if kind == "eval":
        page.evaluate(action["js"])
        if action.get("pause_ms"):
            page.wait_for_timeout(int(action["pause_ms"]))
        return

    if kind == "hide_cursor":
        page.evaluate("() => window.__pdv.hideCursor()")
        return

    if kind == "show_cursor":
        page.evaluate("() => window.__pdv.showCursor()")
        return

    raise ValueError(f"Unknown action do={kind!r}")


def _encode_frames(
    frames: list[tuple[float, Path]],
    total_dur: float,
    out_mp4: Path,
    width: int,
    height: int,
    fps: int,
    crf: int,
    preset: str,
) -> None:
    if not frames:
        raise RuntimeError("No frames captured for scene.")
    concat_file = out_mp4.with_suffix(".frames.txt")
    lines: list[str] = []
    # Clamp first frame to t=0
    frames_sorted = sorted(frames, key=lambda item: item[0])
    for i, (ts, fpath) in enumerate(frames_sorted):
        start_t = 0.0 if i == 0 else max(0.0, ts)
        end_t = total_dur if i == len(frames_sorted) - 1 else max(start_t + 0.008, frames_sorted[i + 1][0])
        dur = max(0.008, end_t - start_t)
        escaped = str(fpath).replace("'", "'\\''")
        lines.append(f"file '{escaped}'")
        lines.append(f"duration {dur:.6f}")
    last_escaped = str(frames_sorted[-1][1]).replace("'", "'\\''")
    lines.append(f"file '{last_escaped}'")
    concat_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(concat_file),
        "-vf",
        f"fps={fps},scale={width}:{height}:flags=lanczos:in_range=full:out_range=tv,format=yuv420p",
        "-color_range",
        "tv",
        "-t",
        f"{total_dur:.4f}",
        "-c:v",
        "libx264",
        "-preset",
        preset,
        "-crf",
        str(crf),
        "-movflags",
        "+faststart",
        "-an",
        str(out_mp4),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    concat_file.unlink(missing_ok=True)
    if res.returncode != 0:
        raise RuntimeError(f"ffmpeg encode failed: {res.stderr[-1000:]}")


def record_scenes(demo_path: str | Path, scene_filter: str | None = None, headed_override: bool = False) -> int:
    config, _out_dir, build_dir = load_demo(demo_path)
    manifest = load_manifest(build_dir)
    base_url = str(config.get("base_url") or "")
    vcfg = config["video"]
    width = int(vcfg["width"])
    height = int(vcfg["height"])
    dsf = int(vcfg.get("device_scale_factor", 1))
    fps = int(vcfg["fps"])
    crf = int(vcfg["crf"])
    preset = str(vcfg["preset"])
    quality = int(vcfg.get("quality", 92))
    accent = str(vcfg.get("accent", "#38bdf8"))
    bypass_csp = bool(vcfg.get("bypass_csp", False))
    headed = headed_override or bool(vcfg.get("headed", False))

    scenes = [s for s in selected_scenes(config, scene_filter) if s.get("type", "web") in ("web", "electron")]
    if not scenes:
        print("[record] No web/electron scenes selected.")
        return 0

    web_scenes = [s for s in scenes if not s.get("cdp_url") and s.get("type", "web") == "web"]
    ext_scenes = [s for s in scenes if s.get("cdp_url") or s.get("type") == "electron"]

    def _record_one(page: Page, ctx, scene: dict[str, Any], attached: bool) -> None:
        sid = scene["id"]
        scene_accent = str(scene.get("accent", accent))
        entry = manifest["scenes"].get(sid) or {}
        target_dur = float(entry.get("audio_duration_s") or scene.get("duration_s") or 5.0)
        ignore_http = {int(c) for c in (scene.get("ignore_http_statuses") or [404])}
        console_errors: list[str] = []
        page_errors: list[str] = []
        http_errors: list[str] = []

        def on_console(msg):
            if msg.type == "error":
                console_errors.append(msg.text[:300])

        def on_pageerror(err):
            page_errors.append(str(err)[:300])

        def on_response(resp):
            try:
                status = resp.status
                if status >= 400 and status not in ignore_http:
                    http_errors.append(f"{status} {resp.url[:160]}")
            except Exception:
                pass

        page.on("console", on_console)
        page.on("pageerror", on_pageerror)
        page.on("response", on_response)

        url = resolve_url(base_url, scene["url"]) if scene.get("url") else page.url
        if not attached and scene.get("url"):
            print(f"[record] {sid}: navigating -> {url} (target {target_dur:.2f}s)")
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
        elif attached:
            print(f"[record] {sid}: attached CDP window -> {page.title()!r} (target {target_dur:.2f}s)")
            if scene.get("url"):
                page.goto(url, wait_until="domcontentloaded", timeout=30000)
        _wait_ready(
            page,
            scene.get("wait_for"),
            int(scene.get("wait_ms", 500)),
            wait_not_text=scene.get("wait_not_text"),
        )
        _inject_cursor(page, scene_accent)

        # Apply optional sanitization masks before frame 1
        if scene.get("mask_selectors"):
            page.evaluate("sels => window.__pdv && window.__pdv.maskSelectors(sels)", scene["mask_selectors"])

        # Run setup_actions BEFORE t=0 so frame 1 opens cleanly on the exact target
        # tab, modal, or filter described at the start of the scene's narration.
        for setup_act in scene.get("setup_actions") or []:
            _run_action(page, setup_act, base_url, scene_accent, time.monotonic(), target_dur)
        if scene.get("setup_actions"):
            _inject_cursor(page, scene_accent)
            if scene.get("mask_selectors"):
                page.evaluate("sels => window.__pdv && window.__pdv.maskSelectors(sels)", scene["mask_selectors"])
            if scene.get("setup_wait_ms", 300):
                page.wait_for_timeout(int(scene.get("setup_wait_ms", 300)))

        # Apply optional persistent chapter / overlay badge
        if scene.get("chapter_badge"):
            cb = scene["chapter_badge"]
            if isinstance(cb, str):
                page.evaluate("txt => window.__pdv && window.__pdv.setBadge(txt, 'tl', 'dark', 'chapter')", cb)
            elif isinstance(cb, dict):
                page.evaluate(
                    "([txt, pos, tone]) => window.__pdv && window.__pdv.setBadge(txt, pos, tone, 'chapter')",
                    [cb.get("text", ""), cb.get("position", "tl"), cb.get("tone", "dark")],
                )

        # Warm initial cursor spot near upper-left margin (or custom start_cursor)
        if scene.get("show_cursor_on_start", True):
            sx, sy = scene.get("start_cursor", [120, 120])
            page.evaluate("([x,y]) => window.__pdv && window.__pdv.place(x, y)", [sx, sy])

        tmp_dir = Path(tempfile.mkdtemp(prefix=f"pdv_{sid}_"))
        frames: list[tuple[float, Path]] = []
        frame_counter = {"n": 0}
        recording = {"active": False, "t0": 0.0}

        cdp = ctx.new_cdp_session(page)

        def on_frame(params):
            sid_ack = params.get("sessionId")
            try:
                if recording["active"]:
                    now = time.monotonic() - recording["t0"]
                    data = base64.b64decode(params["data"])
                    idx = frame_counter["n"]
                    frame_counter["n"] += 1
                    fp = tmp_dir / f"f_{idx:05d}.jpg"
                    fp.write_bytes(data)
                    frames.append((now, fp))
            finally:
                if sid_ack is not None:
                    try:
                        cdp.send("Page.screencastFrameAck", {"sessionId": sid_ack})
                    except Exception:
                        pass

        cdp.on("Page.screencastFrame", on_frame)
        recording["t0"] = time.monotonic()
        recording["active"] = True
        cdp.send(
            "Page.startScreencast",
            {
                "format": "jpeg",
                "quality": quality,
                "maxWidth": width * dsf,
                "maxHeight": height * dsf,
                "everyNthFrame": 1,
            },
        )

        # Capture guaranteed opening frame at t=0
        init_fp = tmp_dir / "f_init.jpg"
        try:
            page.screenshot(path=str(init_fp), type="jpeg", quality=quality)
            frames.append((0.0, init_fp))
        except Exception:
            pass

        end_t = 0.0
        seg_timings = entry.get("segment_timings") or []
        try:
            for act in scene.get("actions") or []:
                _run_action(page, act, base_url, scene_accent, recording["t0"], target_dur, seg_timings)

            remaining = target_dur - (time.monotonic() - recording["t0"])
            if remaining > 0.02:
                page.wait_for_timeout(int(remaining * 1000))
            elif remaining < -0.5:
                print(
                    f"  [warn] {sid}: actions ran {-remaining:.2f}s longer than narration "
                    f"({target_dur:.2f}s) — video will extend to match or trim!"
                )
        finally:
            recording["active"] = False
            end_t = time.monotonic() - recording["t0"]
            end_fp = tmp_dir / "f_end.jpg"
            try:
                page.screenshot(path=str(end_fp), type="jpeg", quality=quality)
                frames.append((end_t, end_fp))
            except Exception:
                pass
            try:
                cdp.send("Page.stopScreencast")
                cdp.detach()
            except Exception:
                pass
            try:
                page.remove_listener("console", on_console)
                page.remove_listener("pageerror", on_pageerror)
                page.remove_listener("response", on_response)
            except Exception:
                pass
            if attached:
                # Never close an externally attached Electron / IDE window; just clean overlays
                try:
                    page.evaluate("() => { if (window.__pdv) { window.__pdv.clearHighlights(); window.__pdv.clearSpotlight(); window.__pdv.clearBadges(); window.__pdv.clearMasks(); window.__pdv.hideCursor(); window.__pdv.resetZoom(0); } }")
                except Exception:
                    pass
            else:
                try:
                    page.close()
                except Exception:
                    pass

        out_mp4 = build_dir / "recordings" / f"{sid}.mp4"
        encode_dur = target_dur if (end_t <= target_dur + 0.35) else end_t
        _encode_frames(frames, encode_dur, out_mp4, width, height, fps, crf, preset)
        shutil.rmtree(tmp_dir, ignore_errors=True)

        vdur = media_duration(out_mp4)
        entry.update(
            {
                "id": sid,
                "type": scene.get("type", "web"),
                "url": url,
                "video_path": str(out_mp4),
                "video_duration_s": round(vdur, 4),
                "frames_captured": len(frames),
                "console_errors": console_errors,
                "page_errors": page_errors,
                "http_errors": http_errors,
            }
        )
        manifest["scenes"][sid] = entry
        save_manifest(build_dir, manifest)
        err_note = ""
        if console_errors or page_errors or http_errors:
            err_note = f" [ERRORS: console={len(console_errors)}, page={len(page_errors)}, http={len(http_errors)}]"
        print(f"[record] {sid}: {vdur:.2f}s ({len(frames)} frames) -> {out_mp4.name}{err_note}")

    with sync_playwright() as p:
        if web_scenes:
            browser = p.chromium.launch(
                headless=not headed,
                args=["--disable-dev-shm-usage", "--font-render-hinting=none"],
            )
            context = browser.new_context(
                viewport={"width": width, "height": height},
                device_scale_factor=dsf,
                bypass_csp=bypass_csp,
                reduced_motion="no-preference",
            )
            for scene in web_scenes:
                page = context.new_page()
                _record_one(page, context, scene, attached=False)
            context.close()
            browser.close()

        for scene in ext_scenes:
            cdp_url = str(scene["cdp_url"])
            ext_browser = p.chromium.connect_over_cdp(cdp_url)
            url_hint = (scene.get("attach_url_contains") or "").lower()
            title_hint = (scene.get("attach_title_contains") or "").lower()
            target_page = None
            target_ctx = None
            for ctx in ext_browser.contexts:
                for pg in ctx.pages:
                    try:
                        u = (pg.url or "").lower()
                        t = (pg.title() or "").lower()
                    except Exception:
                        continue
                    if (url_hint and url_hint in u) or (title_hint and title_hint in t):
                        target_page = pg
                        target_ctx = ctx
                        break
                if target_page:
                    break
            if not target_page and ext_browser.contexts and ext_browser.contexts[0].pages:
                target_ctx = ext_browser.contexts[0]
                target_page = target_ctx.pages[0]
            if not target_page or not target_ctx:
                raise RuntimeError(f"Could not find attachable page on CDP endpoint {cdp_url} for scene {scene['id']}")
            _record_one(target_page, target_ctx, scene, attached=True)

    save_manifest(build_dir, manifest)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Record web scenes using CDP Page.startScreencast.")
    ap.add_argument("demo_json", help="Path to demo.json")
    ap.add_argument("--scene", help="Comma-separated scene id(s)")
    ap.add_argument("--headed", action="store_true", help="Launch Chromium in headed mode (for WebGL/GPU apps)")
    args = ap.parse_args()
    return record_scenes(args.demo_json, scene_filter=args.scene, headed_override=args.headed)


if __name__ == "__main__":
    raise SystemExit(main())