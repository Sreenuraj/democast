#!/usr/bin/env python3
"""Generate per-scene offline voice-over WAVs and record measured durations."""

from __future__ import annotations

import argparse
import platform
import shutil
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import (  # noqa: E402
    DEFAULT_CACHE_DIR,
    apply_pronunciations,
    kokoro_model_paths,
    load_demo,
    load_manifest,
    save_manifest,
    selected_scenes,
)

TARGET_SR = 24000


def _load_kokoro():
    from kokoro_onnx import Kokoro

    model_p, voices_p = kokoro_model_paths()
    if not model_p.is_file() or not voices_p.is_file():
        raise FileNotFoundError(
            f"Kokoro model files not found in {DEFAULT_CACHE_DIR}. "
            "Run: python3 scripts/check_deps.py --download-models"
        )
    return Kokoro(str(model_p), str(voices_p))


def _pad_audio(samples: np.ndarray, sr: int, lead_in_s: float, tail_pad_s: float) -> np.ndarray:
    arr = np.asarray(samples, dtype=np.float32).flatten()
    if arr.size == 0:
        return arr
    peak = float(np.max(np.abs(arr)))
    if peak > 0.98:
        arr = arr * (0.95 / peak)
    lead = np.zeros(int(round(lead_in_s * sr)), dtype=np.float32)
    tail = np.zeros(int(round(tail_pad_s * sr)), dtype=np.float32)
    return np.concatenate([lead, arr, tail])


def _write_silence(out_wav: Path, duration_s: float, sr: int = TARGET_SR) -> float:
    n = max(1, int(round(duration_s * sr)))
    sf.write(str(out_wav), np.zeros(n, dtype=np.float32), sr, subtype="PCM_16")
    return n / sr


def _synth_kokoro(kokoro, text: str, tts_cfg: dict) -> tuple[np.ndarray, int]:
    samples, sr = kokoro.create(
        text,
        voice=tts_cfg["voice"],
        speed=float(tts_cfg.get("speed", 1.0)),
        lang=tts_cfg.get("lang", "en-us"),
        trim=True,
        sentence_pause=float(tts_cfg.get("sentence_pause", 0.28)),
        clause_pause=float(tts_cfg.get("clause_pause", 0.12)),
    )
    return samples, sr


def _synth_piper(text: str, tts_cfg: dict, out_wav: Path) -> None:
    model = tts_cfg.get("piper_model")
    if not model:
        raise ValueError("tts.engine='piper' requires tts.piper_model path to a .onnx voice file.")
    try:
        from piper_tts import PiperVoice  # type: ignore
    except ImportError:
        from piper import PiperVoice  # type: ignore
    voice = PiperVoice.load(model)
    with wave.open(str(out_wav), "wb") as wf:
        voice.synthesize_wav(text, wf)


def _synth_say(text: str, tts_cfg: dict, out_wav: Path) -> None:
    if platform.system() != "Darwin" or not shutil.which("say"):
        raise RuntimeError("macOS 'say' fallback is only available on macOS.")
    tmp_aiff = out_wav.with_suffix(".aiff")
    cmd = ["say", "-o", str(tmp_aiff)]
    if tts_cfg.get("say_voice"):
        cmd += ["-v", str(tts_cfg["say_voice"])]
    rate = int(round(175 * float(tts_cfg.get("speed", 1.0))))
    cmd += ["-r", str(rate), text]
    subprocess.run(cmd, check=True)
    subprocess.run(
        ["ffmpeg", "-y", "-i", str(tmp_aiff), "-ar", str(TARGET_SR), "-ac", "1", str(out_wav)],
        capture_output=True,
        check=True,
    )
    tmp_aiff.unlink(missing_ok=True)


def list_voices() -> int:
    k = _load_kokoro()
    voices = sorted(k.get_voices())
    print(f"Available Kokoro voices ({len(voices)}):")
    for v in voices:
        print(f"  {v}")
    return 0


def render_samples(text: str, voices: list[str], out_dir: Path, speed: float, lang: str) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    k = _load_kokoro()
    for v in voices:
        samples, sr = k.create(text, voice=v, speed=speed, lang=lang, trim=True)
        out = out_dir / f"sample_{v}.wav"
        sf.write(str(out), samples, sr, subtype="PCM_16")
        print(f"Wrote {out} ({len(samples)/sr:.2f}s)")
    return 0


def generate_tts(demo_path: str | Path, scene_filter: str | None = None, engine_override: str | None = None) -> int:
    config, _out_dir, build_dir = load_demo(demo_path)
    manifest = load_manifest(build_dir)
    tts_cfg = dict(config["tts"])
    if engine_override:
        tts_cfg["engine"] = engine_override
    engine = tts_cfg.get("engine", "kokoro").lower()
    pronunciations = config.get("pronunciations") or {}
    scenes = selected_scenes(config, scene_filter)

    kokoro = None
    if engine == "kokoro":
        kokoro = _load_kokoro()

    for scene in scenes:
        sid = scene["id"]
        narration = (scene.get("narration") or "").strip()
        out_wav = build_dir / "audio" / f"{sid}.wav"
        lead_in = float(scene.get("lead_in_s", tts_cfg.get("lead_in_s", 0.35)))
        tail_pad = float(scene.get("pad_after_s", tts_cfg.get("tail_pad_s", 0.55)))

        if not narration:
            min_dur = float(scene.get("duration_s", scene.get("min_duration_s", 3.0)))
            dur = _write_silence(out_wav, min_dur, TARGET_SR)
            spoken_dur = 0.0
            spoken_text = ""
        else:
            spoken_text = apply_pronunciations(narration, pronunciations)
            if engine == "kokoro":
                samples, sr = _synth_kokoro(kokoro, spoken_text, tts_cfg)
                raw_dur = len(samples) / sr
                padded = _pad_audio(samples, sr, lead_in, tail_pad)
                sf.write(str(out_wav), padded, sr, subtype="PCM_16")
                dur = len(padded) / sr
                spoken_dur = raw_dur
            elif engine == "piper":
                tmp_wav = out_wav.with_suffix(".raw.wav")
                _synth_piper(spoken_text, tts_cfg, tmp_wav)
                data, sr = sf.read(str(tmp_wav), dtype="float32")
                tmp_wav.unlink(missing_ok=True)
                raw_dur = len(data) / sr
                padded = _pad_audio(data, sr, lead_in, tail_pad)
                sf.write(str(out_wav), padded, sr, subtype="PCM_16")
                dur = len(padded) / sr
                spoken_dur = raw_dur
            elif engine == "say":
                tmp_wav = out_wav.with_suffix(".raw.wav")
                _synth_say(spoken_text, tts_cfg, tmp_wav)
                data, sr = sf.read(str(tmp_wav), dtype="float32")
                tmp_wav.unlink(missing_ok=True)
                raw_dur = len(data) / sr
                padded = _pad_audio(data, sr, lead_in, tail_pad)
                sf.write(str(out_wav), padded, sr, subtype="PCM_16")
                dur = len(padded) / sr
                spoken_dur = raw_dur
            else:
                raise ValueError(f"Unsupported tts.engine: {engine!r} (use kokoro, piper, or say)")

        min_dur = float(scene.get("min_duration_s", 0.0))
        if min_dur > dur:
            data, sr = sf.read(str(out_wav), dtype="float32")
            extra = np.zeros(int(round((min_dur - dur) * sr)), dtype=np.float32)
            combined = np.concatenate([data, extra])
            sf.write(str(out_wav), combined, sr, subtype="PCM_16")
            dur = len(combined) / sr

        entry = manifest["scenes"].setdefault(sid, {})
        entry.update(
            {
                "id": sid,
                "type": scene.get("type", "web"),
                "audio_path": str(out_wav),
                "audio_duration_s": round(dur, 4),
                "speech_duration_s": round(spoken_dur, 4),
                "lead_in_s": round(lead_in, 4),
                "tail_pad_s": round(tail_pad, 4),
                "narration": narration,
                "spoken_text": spoken_text,
                "captions": scene.get("captions", narration),
                "tts_engine": engine,
                "tts_voice": tts_cfg.get("voice") if engine == "kokoro" else tts_cfg.get(f"{engine}_voice", engine),
            }
        )
        print(f"[tts] {sid}: {dur:.2f}s (speech {spoken_dur:.2f}s) -> {out_wav.name}")

    save_manifest(build_dir, manifest)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Synthesize offline narration WAVs per scene.")
    ap.add_argument("demo_json", nargs="?", help="Path to demo.json")
    ap.add_argument("--scene", help="Comma-separated scene id(s) to regenerate")
    ap.add_argument("--engine", choices=["kokoro", "piper", "say"], help="Override tts.engine")
    ap.add_argument("--list-voices", action="store_true", help="List available Kokoro voices")
    ap.add_argument("--sample", help="Render sample WAV(s) for this sentence instead of demo.json")
    ap.add_argument("--voices", default="af_heart,am_michael,bf_emma", help="Comma-separated voices for --sample")
    ap.add_argument("--sample-dir", default=".", help="Output folder for --sample")
    ap.add_argument("--speed", type=float, default=1.0)
    ap.add_argument("--lang", default="en-us")
    args = ap.parse_args()

    if args.list_voices:
        return list_voices()
    if args.sample:
        vs = [v.strip() for v in args.voices.split(",") if v.strip()]
        return render_samples(args.sample, vs, Path(args.sample_dir), args.speed, args.lang)
    if not args.demo_json:
        ap.error("demo_json is required unless using --list-voices or --sample")
    return generate_tts(args.demo_json, scene_filter=args.scene, engine_override=args.engine)


if __name__ == "__main__":
    raise SystemExit(main())