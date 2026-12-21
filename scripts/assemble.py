#!/usr/bin/env python3
"""Mux per-scene A/V, normalize loudness, stitch scenes, write .srt/.vtt (+ optional burn-in & music)."""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import (  # noqa: E402
    load_demo,
    load_manifest,
    media_duration,
    save_manifest,
    slugify,
)


def _fmt_srt_time(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000)))
    h, rem = divmod(ms_total, 3600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _fmt_vtt_time(seconds: float) -> str:
    return _fmt_srt_time(seconds).replace(",", ".")


def _split_cues(text: str, max_chars: int = 86) -> list[str]:
    clean = re.sub(r"\s+", " ", (text or "").strip())
    if not clean:
        return []
    sentences = re.split(r"(?<=[.!?])\s+", clean)
    cues: list[str] = []
    for sent in sentences:
        if len(sent) <= max_chars:
            cues.append(sent)
        else:
            words = sent.split()
            buf = ""
            for w in words:
                cand = (buf + " " + w).strip()
                if len(cand) <= max_chars:
                    buf = cand
                else:
                    if buf:
                        cues.append(buf)
                    buf = w
            if buf:
                cues.append(buf)
    return cues


def _write_subtitles(cues: list[tuple[float, float, str]], srt_path: Path, vtt_path: Path) -> None:
    srt_lines = []
    vtt_lines = ["WEBVTT", ""]
    for i, (t0, t1, txt) in enumerate(cues, 1):
        wrapped = "\n".join(textwrap.wrap(txt, width=54))
        srt_lines.append(f"{i}\n{_fmt_srt_time(t0)} --> {_fmt_srt_time(t1)}\n{wrapped}\n")
        vtt_lines.append(f"{_fmt_vtt_time(t0)} --> {_fmt_vtt_time(t1)}\n{wrapped}\n")
    srt_path.write_text("\n".join(srt_lines), encoding="utf-8")
    vtt_path.write_text("\n".join(vtt_lines), encoding="utf-8")


def _load_caption_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ]
    for path in candidates:
        if Path(path).is_file():
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                pass
    return ImageFont.load_default()


def _burn_captions(
    video_in: Path,
    cues: list[tuple[float, float, str]],
    video_out: Path,
    width: int,
    height: int,
    crf: int,
    preset: str,
    bottom_frac: float = 0.042,
) -> None:
    if not cues:
        shutil.copy2(video_in, video_out)
        return
    tmp = Path(tempfile.mkdtemp(prefix="pdv_caps_"))
    font_size = max(18, int(round(height * 0.025)))
    font = _load_caption_font(font_size)
    total_dur = media_duration(video_in)
    blank_png = tmp / "blank.png"
    Image.new("RGBA", (width, height), (0, 0, 0, 0)).save(blank_png)

    # Single-pass concat PNG overlay track scales cleanly to hundreds of cues
    concat_lines: list[str] = []
    cur_t = 0.0
    esc = lambda p: str(p).replace("'", "'\\''")
    for idx, (t0, t1, txt) in enumerate(sorted(cues, key=lambda c: c[0])):
        s0 = max(cur_t, float(t0))
        s1 = max(s0 + 0.05, min(total_dur, float(t1)))
        if s0 - cur_t > 0.01:
            concat_lines.append(f"file '{esc(blank_png)}'")
            concat_lines.append(f"duration {s0 - cur_t:.4f}")
        wrapped = "\n".join(textwrap.wrap(txt, width=68))
        img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        bbox = draw.multiline_textbbox((0, 0), wrapped, font=font, spacing=6, align="center")
        tw = bbox[2] - bbox[0]
        th = bbox[3] - bbox[1]
        pad_x, pad_y = 24, 11
        x0 = (width - tw) // 2 - pad_x
        x1 = (width + tw) // 2 + pad_x
        y1 = height - int(height * bottom_frac)
        y0 = y1 - th - pad_y * 2
        draw.rounded_rectangle((x0, y0, x1, y1), radius=14, fill=(15, 23, 42, 218), outline=(255, 255, 255, 38), width=1)
        draw.multiline_text(
            ((width - tw) // 2, y0 + pad_y),
            wrapped,
            font=font,
            fill=(248, 250, 252, 255),
            spacing=6,
            align="center",
        )
        png = tmp / f"cap_{idx:04d}.png"
        img.save(png)
        concat_lines.append(f"file '{esc(png)}'")
        concat_lines.append(f"duration {s1 - s0:.4f}")
        cur_t = s1

    if total_dur - cur_t > 0.01:
        concat_lines.append(f"file '{esc(blank_png)}'")
        concat_lines.append(f"duration {total_dur - cur_t:.4f}")
    concat_lines.append(f"file '{esc(blank_png)}'")
    concat_file = tmp / "caps.txt"
    concat_file.write_text("\n".join(concat_lines) + "\n", encoding="utf-8")

    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(video_in),
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(concat_file),
        "-filter_complex",
        "[0:v][1:v]overlay=0:0:format=auto[vout]",
        "-map",
        "[vout]",
        "-map",
        "0:a",
        "-c:v",
        "libx264",
        "-preset",
        preset,
        "-crf",
        str(crf),
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "copy",
        "-t",
        f"{total_dur:.4f}",
        "-movflags",
        "+faststart",
        str(video_out),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    shutil.rmtree(tmp, ignore_errors=True)
    if res.returncode != 0:
        raise RuntimeError(f"Caption burn-in failed: {res.stderr[-1000:]}")


def _build_split_video(
    left_path: Path,
    right_path: Path,
    out_path: Path,
    width: int,
    height: int,
    fps: int,
    crf: int,
    preset: str,
    left_label: str = "",
    right_label: str = "",
    target_dur: float | None = None,
) -> float:
    half_w = width // 2 - 4
    ldur = media_duration(left_path)
    rdur = media_duration(right_path)
    dur = float(target_dur or max(ldur, rdur))
    pad_l = max(0.0, dur - ldur)
    pad_r = max(0.0, dur - rdur)
    header_h = 46 if (left_label or right_label) else 0
    pane_h = height - header_h

    # Build lightweight PNG header strip if labels provided (avoids drawtext dependency)
    inputs = ["-i", str(left_path), "-i", str(right_path)]
    bg_png = None
    if header_h > 0:
        tmp_png = out_path.with_suffix(".split_bg.png")
        img = Image.new("RGBA", (width, height), (15, 23, 42, 255))
        draw = ImageDraw.Draw(img)
        font = _load_caption_font(18)
        if left_label:
            draw.text((22, 13), left_label.upper(), fill=(56, 189, 248, 255), font=font)
        if right_label:
            draw.text((half_w + 28, 13), right_label.upper(), fill=(129, 140, 248, 255), font=font)
        draw.rectangle((half_w, 0, half_w + 8, height), fill=(30, 41, 59, 255))
        img.save(tmp_png)
        bg_png = tmp_png
        inputs = ["-loop", "1", "-t", f"{dur:.4f}", "-i", str(tmp_png)] + inputs
        fc = (
            f"[1:v]scale={half_w}:{pane_h}:force_original_aspect_ratio=decrease,"
            f"pad={half_w}:{pane_h}:(ow-iw)/2:(oh-ih)/2:color=#0f172a,fps={fps},"
            f"tpad=stop_mode=clone:stop_duration={pad_l:.4f}[l];"
            f"[2:v]scale={half_w}:{pane_h}:force_original_aspect_ratio=decrease,"
            f"pad={half_w}:{pane_h}:(ow-iw)/2:(oh-ih)/2:color=#0f172a,fps={fps},"
            f"tpad=stop_mode=clone:stop_duration={pad_r:.4f}[r];"
            f"[0:v][l]overlay=0:{header_h}[m1];"
            f"[m1][r]overlay={half_w+8}:{header_h},format=yuv420p[vout]"
        )
    else:
        fc = (
            f"color=c=#0f172a:s={width}x{height}:d={dur:.4f}:r={fps}[bg];"
            f"[0:v]scale={half_w}:{pane_h}:force_original_aspect_ratio=decrease,"
            f"pad={half_w}:{pane_h}:(ow-iw)/2:(oh-ih)/2:color=#0f172a,fps={fps},"
            f"tpad=stop_mode=clone:stop_duration={pad_l:.4f}[l];"
            f"[1:v]scale={half_w}:{pane_h}:force_original_aspect_ratio=decrease,"
            f"pad={half_w}:{pane_h}:(ow-iw)/2:(oh-ih)/2:color=#0f172a,fps={fps},"
            f"tpad=stop_mode=clone:stop_duration={pad_r:.4f}[r];"
            f"[bg][l]overlay=0:0[m1];"
            f"[m1][r]overlay={half_w+8}:0,format=yuv420p[vout]"
        )

    cmd = [
        "ffmpeg", "-y", *inputs, "-filter_complex", fc,
        "-map", "[vout]", "-t", f"{dur:.4f}",
        "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
        "-movflags", "+faststart", "-an", str(out_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if bg_png:
        bg_png.unlink(missing_ok=True)
    if res.returncode != 0:
        raise RuntimeError(f"split compositor failed for {out_path.name}: {res.stderr[-1000:]}")
    return media_duration(out_path)


def _apply_speed_badge(
    vid_in: Path,
    vid_out: Path,
    speed: float,
    badge_text: str | None,
    width: int,
    height: int,
    fps: int,
    crf: int,
    preset: str,
) -> Path:
    badge_png = None
    inputs = ["-i", str(vid_in)]
    vf_base = f"setpts=PTS/{speed:.4f},scale={width}:{height}:flags=lanczos,fps={fps},format=yuv420p"
    if badge_text:
        badge_png = vid_out.with_suffix(".badge.png")
        img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        font = _load_caption_font(16)
        bbox = draw.textbbox((0, 0), badge_text.upper(), font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        x1 = width - 24
        x0 = x1 - tw - 34
        y0 = 20
        y1 = y0 + th + 18
        rad = max(6, (y1 - y0) // 2)
        draw.rounded_rectangle((x0, y0, x1, y1), radius=rad, fill=(15, 23, 42, 220), outline=(255, 255, 255, 70), width=1)
        draw.text((x0 + 17, y0 + 8), badge_text.upper(), fill=(248, 250, 252, 255), font=font)
        img.save(badge_png)
        inputs += ["-i", str(badge_png)]
        cmd = [
            "ffmpeg", "-y", *inputs,
            "-filter_complex", f"[0:v]{vf_base}[b];[b][1:v]overlay=0:0[vout]",
            "-map", "[vout]", "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
            "-movflags", "+faststart", "-an", str(vid_out),
        ]
    else:
        cmd = [
            "ffmpeg", "-y", *inputs, "-vf", vf_base,
            "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
            "-movflags", "+faststart", "-an", str(vid_out),
        ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if badge_png:
        badge_png.unlink(missing_ok=True)
    if res.returncode != 0:
        raise RuntimeError(f"speed/badge processing failed: {res.stderr[-800:]}")
    return vid_out


def _write_chapters_ffmetadata(chapters: list[tuple[float, float, str]], out_path: Path) -> None:
    lines = [";FFMETADATA1"]
    for t0, t1, title in chapters:
        clean = re.sub(r"[=;\n\\]", " ", title).strip()
        if not clean:
            continue
        lines += [
            "[CHAPTER]",
            "TIMEBASE=1/1000",
            f"START={max(0, int(round(t0 * 1000)))}",
            f"END={max(1, int(round(t1 * 1000)))}",
            f"title={clean}",
        ]
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _mux_scene(
    vid_path: Path,
    aud_path: Path,
    out_path: Path,
    width: int,
    height: int,
    fps: int,
    crf: int,
    preset: str,
) -> float:
    vdur = media_duration(vid_path)
    adur = media_duration(aud_path)
    target = max(vdur, adur)
    vpad = max(0.0, target - vdur)
    apad = max(0.0, target - adur)

    vf = f"scale={width}:{height}:flags=lanczos:out_range=tv,fps={fps},format=yuv420p"
    if vpad > 0.01:
        vf += f",tpad=stop_mode=clone:stop_duration={vpad:.4f}"
    af = "aresample=48000,aformat=channel_layouts=stereo,loudnorm=I=-16:TP=-1.5:LRA=11"
    if apad > 0.01:
        af += f",apad=pad_dur={apad:.4f}"

    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(vid_path),
        "-i",
        str(aud_path),
        "-vf",
        vf,
        "-af",
        af,
        "-t",
        f"{target:.4f}",
        "-c:v",
        "libx264",
        "-preset",
        preset,
        "-crf",
        str(crf),
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-ar",
        "48000",
        "-ac",
        "2",
        "-movflags",
        "+faststart",
        str(out_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"ffmpeg mux failed for {out_path.name}: {res.stderr[-1000:]}")
    return media_duration(out_path)


def assemble(
    demo_path: str | Path,
    *,
    burn_captions_override: bool | None = None,
    music_override: str | None = None,
) -> int:
    config, out_dir, build_dir = load_demo(demo_path)
    manifest = load_manifest(build_dir)
    vcfg = config["video"]
    width = int(vcfg["width"])
    height = int(vcfg["height"])
    fps = int(vcfg["fps"])
    crf = int(vcfg["crf"])
    preset = str(vcfg["preset"])
    transition = str(vcfg.get("transition", "smoothleft")).lower()
    td = float(vcfg.get("transition_duration", 0.4))
    burn = bool(vcfg.get("burn_captions", False)) if burn_captions_override is None else burn_captions_override
    embed_caps = bool(vcfg.get("embed_captions", True)) and not burn
    cap_lang = str(vcfg.get("caption_lang", "eng"))
    cap_title = str(vcfg.get("caption_title", "English"))
    music = music_override if music_override is not None else vcfg.get("music")
    music_db = float(vcfg.get("music_volume_db", -22))

    ordered_scenes = config.get("scenes") or []
    muxed: list[tuple[dict[str, Any], Path, float]] = []

    for scene in ordered_scenes:
        sid = scene["id"]
        entry = manifest["scenes"].get(sid)
        if not entry:
            raise RuntimeError(f"Scene {sid} missing from manifest — run tts/cards/record first.")
        ap = Path(entry["audio_path"])
        if scene.get("type") == "split":
            lp_raw = scene.get("left_video") or (manifest["scenes"].get(scene.get("left_scene", ""), {}) or {}).get("video_path", "")
            rp_raw = scene.get("right_video") or (manifest["scenes"].get(scene.get("right_scene", ""), {}) or {}).get("video_path", "")
            lp = Path(lp_raw)
            rp = Path(rp_raw)
            if not lp.is_file() or not rp.is_file():
                raise FileNotFoundError(f"Split scene {sid} missing left/right video: left={lp}, right={rp}")
            vp = build_dir / "recordings" / f"{sid}.mp4"
            _build_split_video(
                lp, rp, vp, width, height, fps, crf, preset,
                left_label=str(scene.get("left_label", "")),
                right_label=str(scene.get("right_label", "")),
                target_dur=float(entry.get("audio_duration_s") or 0.0) or None,
            )
            entry["video_path"] = str(vp)
            entry["video_duration_s"] = round(media_duration(vp), 4)
        elif scene.get("type") == "external":
            src = Path(scene.get("video_path") or entry.get("video_path", ""))
            if not src.is_absolute():
                src = (Path(config["_demo_path"]).parent / src).resolve()
            if not src.is_file():
                raise FileNotFoundError(f"External scene {sid} video not found: {src}")
            speed = float(scene.get("speed", 1.0))
            raw_badge = scene.get("speed_badge", None)
            if raw_badge is False or raw_badge == "":
                badge_txt = None
            elif isinstance(raw_badge, str):
                badge_txt = raw_badge
            else:
                badge_txt = f"{speed:g}× accelerated" if speed >= 1.75 else None
            if abs(speed - 1.0) > 0.01 or badge_txt:
                vp = build_dir / "recordings" / f"{sid}.mp4"
                _apply_speed_badge(src, vp, speed, badge_txt, width, height, fps, crf, preset)
            else:
                vp = src
            entry["video_path"] = str(vp)
            entry["video_duration_s"] = round(media_duration(vp), 4)
        else:
            vp = Path(entry["video_path"])
        if not vp.is_file() or not ap.is_file():
            raise FileNotFoundError(f"Missing media for scene {sid}: video={vp.exists()}, audio={ap.exists()}")
        out_scene = build_dir / "scenes" / f"{sid}.mp4"
        dur = _mux_scene(vp, ap, out_scene, width, height, fps, crf, preset)
        entry["muxed_path"] = str(out_scene)
        entry["muxed_duration_s"] = round(dur, 4)
        muxed.append((scene, out_scene, dur))
        print(f"[assemble] muxed {sid}: {dur:.2f}s")

    # Compute exact timeline starts, subtitle cues (speaker-aware), and MP4 chapters
    cues: list[tuple[float, float, str]] = []
    chapters: list[tuple[float, float, str]] = []
    show_speakers = bool(config.get("video", {}).get("show_speakers", False))
    timeline_start = 0.0
    use_xfade = transition != "cut" and len(muxed) > 1 and td > 0

    def _scene_transition(idx: int) -> tuple[str, float]:
        sc = muxed[idx][0]
        tname = str(sc.get("transition", transition)).lower()
        tdur = float(sc.get("transition_duration", td))
        if tname == "cut" or tdur <= 0:
            return "fade", 0.0
        return tname, min(tdur, muxed[idx - 1][2] * 0.4, muxed[idx][2] * 0.4)

    for idx, (scene, _path, dur) in enumerate(muxed):
        sid = scene["id"]
        entry = manifest["scenes"][sid]
        if idx > 0 and use_xfade:
            _, d_eff = _scene_transition(idx)
            timeline_start -= d_eff
        entry["timeline_start_s"] = round(timeline_start, 4)
        entry["timeline_end_s"] = round(timeline_start + dur, 4)

        if scene.get("chapter"):
            chapters.append((timeline_start, timeline_start + dur, str(scene["chapter"])))

        seg_timings = entry.get("segment_timings") or []
        if seg_timings:
            for seg in seg_timings:
                s_txt = (seg.get("text") or "").strip()
                if not s_txt:
                    continue
                if show_speakers and seg.get("speaker"):
                    s_txt = f"{seg['speaker']}: {s_txt}"
                s0 = timeline_start + float(seg.get("start_s", 0.0))
                s1 = min(timeline_start + dur, timeline_start + float(seg.get("end_s", 0.0)))
                chunks = _split_cues(s_txt)
                total_chars = sum(len(c) for c in chunks) or 1
                cur = s0
                span = max(0.2, s1 - s0)
                for c in chunks:
                    cdur = span * (len(c) / total_chars)
                    cues.append((cur, min(s1, cur + cdur), c))
                    cur += cdur
        else:
            cap_text = (entry.get("captions") or scene.get("captions") or scene.get("narration") or "").strip()
            speech_dur = float(entry.get("speech_duration_s") or 0.0)
            lead_in = float(entry.get("lead_in_s") or 0.0)
            if cap_text and speech_dur > 0:
                chunks = _split_cues(cap_text)
                total_chars = sum(len(c) for c in chunks) or 1
                cur = timeline_start + lead_in
                for c in chunks:
                    cdur = speech_dur * (len(c) / total_chars)
                    cues.append((cur, min(timeline_start + dur, cur + cdur), c))
                    cur += cdur
        timeline_start += dur

    slug = slugify(config.get("slug") or config.get("title") or "demo")
    stitched = build_dir / f"{slug}_stitched.mp4"
    final_mp4 = out_dir / f"{slug}.mp4"
    srt_path = out_dir / f"{slug}.srt"
    vtt_path = out_dir / f"{slug}.vtt"

    if len(muxed) == 1:
        shutil.copy2(muxed[0][1], stitched)
    elif use_xfade:
        inputs = []
        for _, p, _ in muxed:
            inputs += ["-i", str(p)]
        vf_parts: list[str] = []
        af_parts: list[str] = []
        offset = muxed[0][2]
        v_prev = "[0:v]"
        a_prev = "[0:a]"
        for i in range(1, len(muxed)):
            tname, d_eff = _scene_transition(i)
            offset = max(0.0, offset - d_eff)
            v_out = "[vout]" if i == len(muxed) - 1 else f"[vx{i}]"
            a_out = "[aout]" if i == len(muxed) - 1 else f"[ax{i}]"
            if d_eff <= 0:
                vf_parts.append(f"{v_prev}[{i}:v]xfade=transition=fade:duration=0.04:offset={max(0.0, offset - 0.04):.4f}{v_out}")
                af_parts.append(f"{a_prev}[{i}:a]acrossfade=d=0.04:c1=tri:c2=tri{a_out}")
            else:
                vf_parts.append(f"{v_prev}[{i}:v]xfade=transition={tname}:duration={d_eff:.4f}:offset={offset:.4f}{v_out}")
                af_parts.append(f"{a_prev}[{i}:a]acrossfade=d={d_eff:.4f}:c1=tri:c2=tri{a_out}")
            offset += muxed[i][2]
            v_prev, a_prev = v_out, a_out
        cmd = [
            "ffmpeg",
            "-y",
            *inputs,
            "-filter_complex",
            ";".join(vf_parts + af_parts),
            "-map",
            "[vout]",
            "-map",
            "[aout]",
            "-c:v",
            "libx264",
            "-preset",
            preset,
            "-crf",
            str(crf),
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            str(stitched),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"ffmpeg xfade stitch failed: {res.stderr[-1200:]}")
    else:
        inputs = []
        concat_inputs = []
        for i, (_, p, _) in enumerate(muxed):
            inputs += ["-i", str(p)]
            concat_inputs.append(f"[{i}:v][{i}:a]")
        fc = f"{''.join(concat_inputs)}concat=n={len(muxed)}:v=1:a=1[vout][aout]"
        cmd = [
            "ffmpeg",
            "-y",
            *inputs,
            "-filter_complex",
            fc,
            "-map",
            "[vout]",
            "-map",
            "[aout]",
            "-c:v",
            "libx264",
            "-preset",
            preset,
            "-crf",
            str(crf),
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            str(stitched),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"ffmpeg concat stitch failed: {res.stderr[-1200:]}")

    _write_subtitles(cues, srt_path, vtt_path)

    working = stitched
    if music:
        music_path = Path(music).expanduser().resolve()
        if not music_path.is_file():
            raise FileNotFoundError(f"Background music file not found: {music_path}")
        mixed = build_dir / f"{slug}_mixed.mp4"
        total_dur = media_duration(working)
        fc = (
            f"[1:a]volume={music_db:.1f}dB,"
            f"afade=t=in:st=0:d=1.5,afade=t=out:st={max(0.0, total_dur-2.5):.2f}:d=2.5[bg];"
            "[0:a][bg]amix=inputs=2:duration=first:dropout_transition=2[aout]"
        )
        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(working),
            "-stream_loop",
            "-1",
            "-i",
            str(music_path),
            "-filter_complex",
            fc,
            "-map",
            "0:v",
            "-map",
            "[aout]",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-shortest",
            "-movflags",
            "+faststart",
            str(mixed),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"Background music mix failed: {res.stderr[-1000:]}")
        working = mixed

    bottom_frac = float(vcfg.get("caption_margin_bottom_frac", 0.042))
    need_mux_meta = bool(chapters or (embed_caps and cues and srt_path.is_file()))
    pre_meta = build_dir / f"{slug}_premeta.mp4" if need_mux_meta else final_mp4
    if burn:
        _burn_captions(working, cues, pre_meta, width, height, crf, preset, bottom_frac=bottom_frac)
    else:
        shutil.copy2(working, pre_meta)

    if need_mux_meta:
        total_out = media_duration(pre_meta)
        mux_inputs = ["-i", str(pre_meta)]
        meta_idx = None
        sub_idx = None
        next_idx = 1
        if chapters:
            expanded: list[tuple[float, float, str]] = []
            for ci, (t0, _t1, title) in enumerate(chapters):
                end_t = chapters[ci + 1][0] if ci + 1 < len(chapters) else total_out
                expanded.append((t0, max(t0 + 0.5, end_t), title))
            meta_file = build_dir / "chapters.ffmetadata"
            _write_chapters_ffmetadata(expanded, meta_file)
            mux_inputs += ["-i", str(meta_file)]
            meta_idx = next_idx
            next_idx += 1
        if embed_caps and cues and srt_path.is_file():
            mux_inputs += ["-i", str(srt_path)]
            sub_idx = next_idx
            next_idx += 1

        cmd = ["ffmpeg", "-y", *mux_inputs]
        if meta_idx is not None:
            cmd += ["-map_metadata", str(meta_idx)]
        cmd += ["-map", "0:v", "-map", "0:a"]
        if sub_idx is not None:
            cmd += ["-map", f"{sub_idx}:0"]
        cmd += ["-c:v", "copy", "-c:a", "copy"]
        if sub_idx is not None:
            cmd += [
                "-c:s", "mov_text",
                "-metadata:s:s:0", f"language={cap_lang}",
                "-metadata:s:s:0", f"title={cap_title}",
                "-metadata:s:s:0", f"handler_name={cap_title}",
                "-disposition:s:0", "default",
            ]
        cmd += ["-movflags", "+faststart", str(final_mp4)]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"Failed embedding chapters/subtitles: {res.stderr[-800:]}")
        if pre_meta != final_mp4:
            pre_meta.unlink(missing_ok=True)

    final_dur = media_duration(final_mp4)
    expected_dur = sum(d for _, _, d in muxed)
    if use_xfade:
        for i in range(1, len(muxed)):
            _, d_eff = _scene_transition(i)
            expected_dur -= d_eff

    manifest["final"] = {
        "video_path": str(final_mp4),
        "srt_path": str(srt_path),
        "vtt_path": str(vtt_path),
        "duration_s": round(final_dur, 4),
        "expected_duration_s": round(expected_dur, 4),
        "width": width,
        "height": height,
        "fps": fps,
        "transition": "fade" if use_xfade else "cut",
        "transition_duration_s": td if use_xfade else 0.0,
        "burned_captions": burn,
        "embedded_captions": bool(embed_caps and cues),
        "music": str(music) if music else None,
        "cue_count": len(cues),
        "chapter_count": len(chapters),
    }
    save_manifest(build_dir, manifest)
    print(f"[assemble] DONE -> {final_mp4} ({final_dur:.2f}s, {len(cues)} cues)")
    print(f"[assemble] captions -> {srt_path.name}, {vtt_path.name}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Assemble final demo MP4 and subtitles.")
    ap.add_argument("demo_json", help="Path to demo.json")
    ap.add_argument("--burn-captions", action="store_true", help="Burn translucent caption bar into video")
    ap.add_argument("--music", help="Optional licensed background music file")
    args = ap.parse_args()
    return assemble(
        args.demo_json,
        burn_captions_override=True if args.burn_captions else None,
        music_override=args.music,
    )


if __name__ == "__main__":
    raise SystemExit(main())