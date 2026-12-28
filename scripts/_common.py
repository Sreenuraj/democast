"""Shared helpers for product-demo-video scripts."""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

SKILL_DIR = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = SKILL_DIR / "templates"
DEFAULT_CACHE_DIR = Path(
    os.environ.get("DEMO_VIDEO_CACHE_DIR", str(Path.home() / ".cache" / "demo-video" / "kokoro"))
)

DEFAULT_VIDEO = {
    "width": 1920,
    "height": 1080,
    "fps": 30,
    "device_scale_factor": 1,
    "crf": 18,
    "preset": "medium",
    "transition": "fade",
    "transition_duration": 0.3,
    "theme": "dark",
    "accent": "#38bdf8",
    "quality": 92,
    "headed": False,
    "embed_captions": True,
    "burn_captions": False,
    "caption_lang": "eng",
    "caption_title": "English",
    "bypass_csp": False,
    "music": None,
    "music_volume_db": -22,
}

DEFAULT_TTS = {
    "engine": "kokoro",
    "voice": "af_heart",
    "lang": "en-us",
    "speed": 1.0,
    "lead_in_s": 0.45,
    "tail_pad_s": 0.75,
    "sentence_pause": 0.36,
    "clause_pause": 0.16,
}

DEFAULT_VOICES = {
    "Host": {"voice": "af_heart", "speed": 0.93},
    "Specialist": {"voice": "am_fenrir", "speed": 1.03},
}


def load_demo(demo_path: str | Path) -> tuple[dict[str, Any], Path, Path]:
    """Load demo.json and return (config, out_dir, build_dir)."""
    p = Path(demo_path).expanduser().resolve()
    if not p.is_file():
        raise FileNotFoundError(f"demo.json not found: {p}")
    data = json.loads(p.read_text(encoding="utf-8"))
    raw_out = data.get("output_dir", ".")
    out_dir = (p.parent / raw_out).resolve() if not Path(raw_out).is_absolute() else Path(raw_out).resolve()
    build_dir = out_dir / "build"
    for sub in ("audio", "cards", "recordings", "scenes", "frames"):
        (build_dir / sub).mkdir(parents=True, exist_ok=True)
    data["_demo_path"] = str(p)
    data["video"] = {**DEFAULT_VIDEO, **(data.get("video") or {})}
    data["tts"] = {**DEFAULT_TTS, **(data.get("tts") or {})}
    data.setdefault("pronunciations", {})
    return data, out_dir, build_dir


def manifest_path(build_dir: Path) -> Path:
    return build_dir / "manifest.json"


def load_manifest(build_dir: Path) -> dict[str, Any]:
    mp = manifest_path(build_dir)
    if mp.is_file():
        return json.loads(mp.read_text(encoding="utf-8"))
    return {"scenes": {}, "final": {}}


def save_manifest(build_dir: Path, manifest: dict[str, Any]) -> None:
    mp = manifest_path(build_dir)
    mp.parent.mkdir(parents=True, exist_ok=True)
    mp.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def apply_pronunciations(text: str, pronunciations: dict[str, str]) -> str:
    """Replace whole tokens / phrases from pronunciation map (longest keys first)."""
    if not text or not pronunciations:
        return text
    out = text
    for key in sorted(pronunciations.keys(), key=len, reverse=True):
        val = pronunciations[key]
        pattern = re.escape(key)
        if re.match(r"^\w", key) and re.search(r"\w$", key):
            pattern = rf"\b{pattern}\b"
        out = re.sub(pattern, val, out)
    return out


def probe_json(path: str | Path) -> dict[str, Any]:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return json.loads(res.stdout)


def media_duration(path: str | Path) -> float:
    info = probe_json(path)
    dur = info.get("format", {}).get("duration")
    if dur is None:
        return 0.0
    return float(dur)


def run_cmd(cmd: list[str], *, check: bool = True, capture: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        capture_output=capture,
        text=True,
        check=check,
    )


def slugify(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", text.strip().lower()).strip("-")
    return s or "demo"


def kokoro_model_paths(cache_dir: Path | None = None) -> tuple[Path, Path]:
    base = cache_dir or DEFAULT_CACHE_DIR
    return base / "kokoro-v1.0.onnx", base / "voices-v1.0.bin"


def resolve_url(base_url: str, url: str) -> str:
    if url.startswith(("http://", "https://", "file://", "data:")):
        return url
    return base_url.rstrip("/") + "/" + url.lstrip("/")


def resolve_beat_time(spec: dict[str, Any], segment_timings: list[dict[str, Any]] | None, default: float = 0.0) -> float:
    """Resolve an animation or action timestamp from explicit at_s OR narration segment_timings (at_seg / at_seg_offset / at_seg_frac)."""
    if "at_s" in spec and spec["at_s"] is not None:
        return float(spec["at_s"])
    if "at_seg" in spec and segment_timings:
        idx = int(spec["at_seg"])
        if 0 <= idx < len(segment_timings):
            seg = segment_timings[idx]
            s0 = float(seg.get("start_s", 0.0))
            s1 = float(seg.get("end_s", s0))
            if "at_seg_frac" in spec:
                return s0 + max(0.0, s1 - s0) * float(spec["at_seg_frac"])
            return s0 + float(spec.get("at_seg_offset", 0.0))
    return float(default)


def selected_scenes(config: dict[str, Any], scene_filter: str | None) -> list[dict[str, Any]]:
    scenes = config.get("scenes") or []
    if not scene_filter:
        return scenes
    wanted = {s.strip() for s in scene_filter.split(",") if s.strip()}
    matched = [s for s in scenes if s["id"] in wanted]
    missing = wanted - {s["id"] for s in matched}
    if missing:
        raise ValueError(f"Unknown scene id(s): {', '.join(sorted(missing))}")
    return matched