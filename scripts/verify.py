#!/usr/bin/env python3
"""Run automated A/V, sync, silence, loudness, frame & browser-error checks + contact sheet PNG."""

from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import load_demo, load_manifest, probe_json  # noqa: E402


def _extract_frame(video_path: Path, ts: float, out_png: Path) -> bool:
    cmd = [
        "ffmpeg",
        "-y",
        "-ss",
        f"{max(0.0, ts):.3f}",
        "-i",
        str(video_path),
        "-frames:v",
        "1",
        "-q:v",
        "2",
        str(out_png),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    return res.returncode == 0 and out_png.is_file()


def _detect_silence(video_path: Path, noise_db: str = "-42dB", min_dur_s: float = 2.5) -> list[tuple[float, float]]:
    cmd = [
        "ffmpeg",
        "-i",
        str(video_path),
        "-af",
        f"silencedetect=noise={noise_db}:d={min_dur_s}",
        "-f",
        "null",
        "-",
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    starts = [float(x) for x in re.findall(r"silence_start:\s*([0-9.]+)", res.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end:\s*([0-9.]+)", res.stderr)]
    spans: list[tuple[float, float]] = []
    for i, st in enumerate(starts):
        en = ends[i] if i < len(ends) else -1.0
        spans.append((st, en))
    return spans


def _measure_loudness(video_path: Path) -> dict[str, float | None]:
    cmd = ["ffmpeg", "-i", str(video_path), "-af", "ebur128=peak=true", "-f", "null", "-"]
    res = subprocess.run(cmd, capture_output=True, text=True)
    i_match = re.findall(r"I:\s*(-?[0-9.]+)\s*LUFS", res.stderr)
    tp_match = re.findall(r"Peak:\s*(-?[0-9.]+)\s*dBFS", res.stderr)
    return {
        "integrated_lufs": float(i_match[-1]) if i_match else None,
        "true_peak_dbfs": float(tp_match[-1]) if tp_match else None,
    }


def _build_contact_sheet(thumbs: list[tuple[str, Path]], out_png: Path, cols: int = 3) -> None:
    if not thumbs:
        return
    tw, th = 480, 270
    label_h = 30
    rows = math.ceil(len(thumbs) / cols)
    sheet = Image.new("RGB", (cols * (tw + 12) + 12, rows * (th + label_h + 12) + 12), (15, 23, 42))
    draw = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 14)
    except Exception:
        font = ImageFont.load_default()

    for idx, (label, fp) in enumerate(thumbs):
        r, c = divmod(idx, cols)
        x = 12 + c * (tw + 12)
        y = 12 + r * (th + label_h + 12)
        im = Image.open(fp).convert("RGB").resize((tw, th), Image.Resampling.LANCZOS)
        sheet.paste(im, (x, y))
        draw.rectangle((x, y + th, x + tw, y + th + label_h), fill=(30, 41, 59))
        draw.text((x + 10, y + th + 7), label[:58], fill=(226, 232, 240), font=font)
    sheet.save(out_png)


def verify(demo_path: str | Path) -> int:
    config, _out_dir, build_dir = load_demo(demo_path)
    manifest = load_manifest(build_dir)
    final = manifest.get("final") or {}
    video_path = Path(final.get("video_path", ""))
    if not video_path.is_file():
        raise FileNotFoundError(f"Final video not found: {video_path}")

    checks: list[dict[str, Any]] = []

    def add(name: str, ok: bool, detail: str, severity: str = "FAIL") -> None:
        checks.append({"check": name, "status": "PASS" if ok else severity, "detail": detail})

    info = probe_json(video_path)
    streams = info.get("streams") or []
    vstreams = [s for s in streams if s.get("codec_type") == "video"]
    astreams = [s for s in streams if s.get("codec_type") == "audio"]
    dur = float(info.get("format", {}).get("duration", 0.0))
    size_mb = float(info.get("format", {}).get("size", 0)) / (1024 * 1024)

    add("video_stream", len(vstreams) >= 1, f"{len(vstreams)} video stream(s)")
    add("audio_stream", len(astreams) >= 1, f"{len(astreams)} audio stream(s)")

    if vstreams:
        vs = vstreams[0]
        w, h = int(vs.get("width", 0)), int(vs.get("height", 0))
        ew, eh = int(final.get("width", w)), int(final.get("height", h))
        codec = vs.get("codec_name")
        pix = vs.get("pix_fmt")
        rfr = vs.get("r_frame_rate", "0/1")
        num, den = (int(x) for x in rfr.split("/")) if "/" in rfr else (int(rfr), 1)
        fps_actual = num / max(1, den)
        efps = float(final.get("fps", 30))
        add("resolution", (w, h) == (ew, eh), f"{w}x{h} (expected {ew}x{eh})")
        add("video_codec", codec == "h264" and pix == "yuv420p", f"codec={codec}, pix_fmt={pix}")
        add("fps", abs(fps_actual - efps) <= 0.5, f"{fps_actual:.2f} fps (expected {efps:.2f})")

    if astreams:
        aus = astreams[0]
        add("audio_codec", aus.get("codec_name") == "aac", f"codec={aus.get('codec_name')}, sr={aus.get('sample_rate')}")

    exp_dur = float(final.get("expected_duration_s", dur))
    add("duration_match", abs(dur - exp_dur) <= 0.35, f"{dur:.2f}s (expected {exp_dur:.2f}s, size={size_mb:.1f} MB)")

    # Per-scene A/V drift & browser error checks
    frames_dir = build_dir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    thumbs: list[tuple[str, Path]] = []
    blank_frames: list[str] = []
    drift_issues: list[str] = []
    browser_issues: list[str] = []

    for scene in config.get("scenes") or []:
        sid = scene["id"]
        entry = manifest["scenes"].get(sid) or {}
        adur = float(entry.get("audio_duration_s", 0.0))
        vdur = float(entry.get("video_duration_s", 0.0))
        if abs(vdur - adur) > 0.35:
            drift_issues.append(f"{sid}: video={vdur:.2f}s audio={adur:.2f}s")

        if not scene.get("allow_console_errors", False):
            ce = entry.get("console_errors") or []
            pe = entry.get("page_errors") or []
            he = entry.get("http_errors") or []
            if ce or pe or he:
                browser_issues.append(f"{sid}: console={len(ce)} page={len(pe)} http={len(he)}")

        t0 = float(entry.get("timeline_start_s", 0.0))
        t1 = float(entry.get("timeline_end_s", t0 + vdur))
        mid = (t0 + t1) / 2.0
        sample_ts = [min(dur - 0.1, t0 + 0.35), min(dur - 0.1, mid), min(dur - 0.1, max(t0 + 0.35, t1 - 0.4))]
        sample_labels = ["start", "mid", "end"]
        for lbl, ts in zip(sample_labels, sample_ts):
            fp = frames_dir / f"{sid}_{lbl}.png"
            if _extract_frame(video_path, ts, fp):
                arr = np.asarray(Image.open(fp).convert("L"), dtype=np.float32)
                mean_l = float(arr.mean())
                std_l = float(arr.std())
                if std_l < 4.0 and (mean_l < 12.0 or mean_l > 245.0):
                    blank_frames.append(f"{sid}_{lbl} (mean={mean_l:.1f}, std={std_l:.1f})")
                if lbl == "mid" or (lbl == "start" and scene.get("type") == "card"):
                    thumbs.append((f"{sid} · {lbl} ({ts:.1f}s)", fp))

    low_frames = []
    for scene in config.get("scenes") or []:
        if scene.get("type", "web") != "web":
            continue
        sid = scene["id"]
        entry = manifest["scenes"].get(sid) or {}
        fc = int(entry.get("frames_captured", 0))
        vd = float(entry.get("video_duration_s", 0.0))
        if vd >= 5.0 and fc < 10:
            low_frames.append(f"{sid}: {fc} frames in {vd:.1f}s")

    add("scene_av_sync", len(drift_issues) == 0, "ok" if not drift_issues else "; ".join(drift_issues))
    add("blank_frames", len(blank_frames) == 0, "none" if not blank_frames else "; ".join(blank_frames))
    add("web_motion", len(low_frames) == 0, "ok" if not low_frames else "; ".join(low_frames), severity="WARN")
    add("browser_errors", len(browser_issues) == 0, "none" if not browser_issues else "; ".join(browser_issues), severity="WARN")

    # Silence & loudness
    silences = _detect_silence(video_path, "-42dB", 2.5)
    add("long_silence", len(silences) == 0, "none >2.5s" if not silences else str([(round(a, 1), round(b, 1)) for a, b in silences]), severity="WARN")

    # Pacing & speaker-voice guards
    collapsed_voices: list[str] = []
    tight_qa_gaps: list[str] = []
    chapter_cards = 0
    chapter_count = 0
    for scene in config.get("scenes") or []:
        sid = scene["id"]
        if scene.get("layout") == "chapter":
            chapter_cards += 1
        if scene.get("chapter"):
            chapter_count += 1
        st = (manifest["scenes"].get(sid) or {}).get("segment_timings") or []
        speakers = {(s.get("speaker") or "").strip().lower() for s in st if s.get("speaker")}
        voices = {s.get("voice") for s in st if s.get("voice")}
        if len(speakers) >= 2 and len(voices) <= 1:
            collapsed_voices.append(f"{sid} ({sorted(speakers)} -> {sorted(voices)})")
        for idx in range(len(st) - 1):
            txt = (st[idx].get("text") or "").rstrip()
            if txt.endswith("?"):
                gap = float(st[idx + 1].get("start_s", 0.0)) - float(st[idx].get("end_s", 0.0))
                if gap < 0.65:
                    tight_qa_gaps.append(f"{sid} seg {idx} ({gap:.2f}s)")
    add(
        "speaker_voice_diversity",
        len(collapsed_voices) == 0,
        "ok" if not collapsed_voices else "; ".join(collapsed_voices),
        severity="WARN",
    )
    add(
        "qa_thinking_beats",
        len(tight_qa_gaps) == 0,
        "ok" if not tight_qa_gaps else "; ".join(tight_qa_gaps),
        severity="WARN",
    )
    add(
        "chapter_cards",
        chapter_count < 4 or chapter_cards >= 1,
        f"{chapter_cards} chapter card(s) across {chapter_count} chapter(s)",
        severity="WARN",
    )

    # SRT topic pause rhythm & missing video_duration_s integrity check
    missing_meta = []
    for scene in config.get("scenes") or []:
        sid = scene["id"]
        entry = manifest["scenes"].get(sid) or {}
        if float(entry.get("audio_duration_s") or 0.0) <= 0 or float(entry.get("video_duration_s") or 0.0) <= 0:
            missing_meta.append(sid)
    add(
        "manifest_integrity",
        len(missing_meta) == 0,
        "ok" if not missing_meta else f"missing duration(s): {', '.join(missing_meta)}",
        severity="FAIL",
    )

    srt_check_p = Path(final.get("srt_path", ""))
    pause_ok = True
    pause_detail = "srt missing"
    if srt_check_p.is_file():
        def _srt_s(ts: str) -> float:
            h, m, rest = ts.split(":")
            sec, ms = rest.split(",")
            return int(h) * 3600 + int(m) * 60 + int(sec) + int(ms) / 1000.0

        prev_end = 0.0
        gaps_08 = 0
        for block in srt_check_p.read_text(encoding="utf-8").strip().split("\n\n"):
            lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
            if len(lines) < 2 or " --> " not in lines[1]:
                continue
            st_s, en_s = lines[1].split(" --> ", 1)
            st_t, en_t = _srt_s(st_s), _srt_s(en_s)
            if prev_end > 0 and (st_t - prev_end) >= 0.8:
                gaps_08 += 1
            prev_end = en_t
        needed = max(1, chapter_count // 2) if chapter_count >= 4 else 0
        pause_ok = gaps_08 >= needed
        pause_detail = f"{gaps_08} gap(s) >=0.8s (target >={needed} for {chapter_count} chapter(s))"
    add("pause_rhythm", pause_ok, pause_detail, severity="WARN")

    loud = _measure_loudness(video_path)
    lufs = loud["integrated_lufs"]
    tp = loud["true_peak_dbfs"]
    lufs_ok = lufs is not None and -22.0 <= lufs <= -11.0
    add("loudness", lufs_ok, f"I={lufs} LUFS, peak={tp} dBFS")

    # Subtitle files present
    srt_p = Path(final.get("srt_path", ""))
    vtt_p = Path(final.get("vtt_path", ""))
    add("captions_sidecar", srt_p.is_file() and vtt_p.is_file(), f"srt={srt_p.is_file()}, vtt={vtt_p.is_file()}")

    contact_sheet = build_dir / "contact_sheet.png"
    _build_contact_sheet(thumbs, contact_sheet)

    fails = [c for c in checks if c["status"] == "FAIL"]
    warns = [c for c in checks if c["status"] == "WARN"]
    report = {
        "video": str(video_path),
        "duration_s": round(dur, 3),
        "size_mb": round(size_mb, 2),
        "loudness": loud,
        "silences": silences,
        "contact_sheet": str(contact_sheet),
        "checks": checks,
        "passed": len(fails) == 0,
        "fail_count": len(fails),
        "warn_count": len(warns),
    }
    report_path = build_dir / "verify_report.json"
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    print(f"\n=== VERIFY REPORT: {video_path.name} ({dur:.2f}s, {size_mb:.1f} MB) ===")
    for c in checks:
        print(f"  [{c['status']:4s}] {c['check']:18s} {c['detail']}")
    print(f"Contact sheet: {contact_sheet}")
    print(f"JSON report  : {report_path}")
    return 1 if fails else 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Verify assembled demo video and generate contact sheet.")
    ap.add_argument("demo_json", help="Path to demo.json")
    args = ap.parse_args()
    return verify(args.demo_json)


if __name__ == "__main__":
    raise SystemExit(main())