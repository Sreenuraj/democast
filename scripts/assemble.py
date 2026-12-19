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
) -> None:
    if not cues:
        shutil.copy2(video_in, video_out)
        return
    tmp = Path(tempfile.mkdtemp(prefix="pdv_caps_"))
    font_size = max(18, int(round(height * 0.028)))
    font = _load_caption_font(font_size)
    inputs: list[str] = ["-i", str(video_in)]
    filters: list[str] = []
    last_label = "[0:v]"
    for idx, (t0, t1, txt) in enumerate(cues):
        wrapped = "\n".join(textwrap.wrap(txt, width=58))
        img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        bbox = draw.multiline_textbbox((0, 0), wrapped, font=font, spacing=6, align="center")
        tw = bbox[2] - bbox[0]
        th = bbox[3] - bbox[1]
        pad_x, pad_y = 24, 12
        x0 = (width - tw) // 2 - pad_x
        x1 = (width + tw) // 2 + pad_x
        y1 = height - int(height * 0.045)
        y0 = y1 - th - pad_y * 2
        draw.rounded_rectangle((x0, y0, x1, y1), radius=12, fill=(10, 15, 28, 210))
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
        inputs += ["-i", str(png)]
        out_label = f"[v{idx}]"
        filters.append(f"{last_label}[{idx+1}:v]overlay=0:0:enable='between(t,{t0:.3f},{t1:.3f})'{out_label}")
        last_label = out_label

    cmd = [
        "ffmpeg",
        "-y",
        *inputs,
        "-filter_complex",
        ";".join(filters),
        "-map",
        last_label,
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
        "-movflags",
        "+faststart",
        str(video_out),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    shutil.rmtree(tmp, ignore_errors=True)
    if res.returncode != 0:
        raise RuntimeError(f"Caption burn-in failed: {res.stderr[-1000:]}")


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

    vf = f"scale={width}:{height}:flags=lanczos,fps={fps},format=yuv420p"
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
    music = music_override if music_override is not None else vcfg.get("music")
    music_db = float(vcfg.get("music_volume_db", -22))

    ordered_scenes = config.get("scenes") or []
    muxed: list[tuple[dict[str, Any], Path, float]] = []

    for scene in ordered_scenes:
        sid = scene["id"]
        entry = manifest["scenes"].get(sid)
        if not entry:
            raise RuntimeError(f"Scene {sid} missing from manifest — run tts/cards/record first.")
        vp = Path(entry["video_path"])
        ap = Path(entry["audio_path"])
        if not vp.is_file() or not ap.is_file():
            raise FileNotFoundError(f"Missing media for scene {sid}: video={vp.exists()}, audio={ap.exists()}")
        out_scene = build_dir / "scenes" / f"{sid}.mp4"
        dur = _mux_scene(vp, ap, out_scene, width, height, fps, crf, preset)
        entry["muxed_path"] = str(out_scene)
        entry["muxed_duration_s"] = round(dur, 4)
        muxed.append((scene, out_scene, dur))
        print(f"[assemble] muxed {sid}: {dur:.2f}s")

    # Compute exact timeline starts & subtitle cues
    cues: list[tuple[float, float, str]] = []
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

    if burn:
        _burn_captions(working, cues, final_mp4, width, height, crf, preset)
    else:
        shutil.copy2(working, final_mp4)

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
        "music": str(music) if music else None,
        "cue_count": len(cues),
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