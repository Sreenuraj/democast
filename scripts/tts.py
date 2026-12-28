#!/usr/bin/env python3
"""Generate per-scene voice-over WAVs (single or multi-speaker segments) with measured durations.

Supports:
- Offline Kokoro-82M via kokoro-onnx (default), including weighted voice blending
  ("am_michael:0.65+am_fenrir:0.35" or voice_blend dict), IPA phoneme overrides
  ("[word](/ipa/)" or "/ipa/" values in pronunciations), and long-segment sentence
  sub-chunking (max_chunk_phonemes) to prevent rushed prosody on long lists.
- Optional engines: piper (offline), say (macOS), edge (Microsoft Neural via edge-tts),
  and openai (OpenAI Audio Speech API via OPENAI_API_KEY).
- Per-segment WPM pacing guardrails and interactive HTML voice audition packs (--audition-html).
"""

from __future__ import annotations

import argparse
import html
import os
import platform
import re
import shutil
import subprocess
import sys
import wave
from pathlib import Path
from typing import Any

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
INLINE_IPA_RE = re.compile(r"\[([^\]]+)\]\(/([^/]+)/\)")
DEFAULT_MAX_CHUNK_PHONEMES = 220
DEFAULT_WPM_MIN = 125.0
DEFAULT_WPM_MAX = 175.0


def _load_kokoro():
    from kokoro_onnx import Kokoro

    model_p, voices_p = kokoro_model_paths()
    if not model_p.is_file() or not voices_p.is_file():
        raise FileNotFoundError(
            f"Kokoro model files not found in {DEFAULT_CACHE_DIR}. "
            "Run: python3 scripts/check_deps.py --download-models"
        )
    return Kokoro(str(model_p), str(voices_p))


def _normalize_samples(samples: np.ndarray) -> np.ndarray:
    arr = np.asarray(samples, dtype=np.float32).flatten()
    if arr.size == 0:
        return arr
    peak = float(np.max(np.abs(arr)))
    if peak > 0.98:
        arr = arr * (0.95 / peak)
    return arr


def _pad_audio(samples: np.ndarray, sr: int, lead_in_s: float, tail_pad_s: float) -> np.ndarray:
    arr = _normalize_samples(samples)
    if arr.size == 0:
        return arr
    lead = np.zeros(int(round(lead_in_s * sr)), dtype=np.float32)
    tail = np.zeros(int(round(tail_pad_s * sr)), dtype=np.float32)
    return np.concatenate([lead, arr, tail])


def _write_silence(out_wav: Path, duration_s: float, sr: int = TARGET_SR) -> float:
    n = max(1, int(round(duration_s * sr)))
    sf.write(str(out_wav), np.zeros(n, dtype=np.float32), sr, subtype="PCM_16")
    return n / sr


def _resample_if_needed(samples: np.ndarray, src_sr: int, dst_sr: int) -> np.ndarray:
    if src_sr == dst_sr or samples.size == 0:
        return samples
    dur = samples.size / src_sr
    new_len = max(1, int(round(dur * dst_sr)))
    x_old = np.linspace(0.0, 1.0, samples.size, endpoint=False)
    x_new = np.linspace(0.0, 1.0, new_len, endpoint=False)
    return np.interp(x_new, x_old, samples).astype(np.float32)


def _strip_ipa_markup(text: str) -> str:
    """Turn inline '[word](/ipa/)' into clean display text 'word' for captions."""
    if not text or "](" not in text:
        return text
    return INLINE_IPA_RE.sub(r"\1", text)


def _parse_voice_blend(voice_spec: str | dict[str, float] | None, voice_blend: dict[str, float] | None = None) -> dict[str, float] | None:
    """Parse either an explicit voice_blend dict or 'v1:0.65+v2:0.35' string syntax."""
    if isinstance(voice_blend, dict) and voice_blend:
        return {str(k).strip(): float(v) for k, v in voice_blend.items() if float(v) > 0}
    if isinstance(voice_spec, dict) and voice_spec:
        return {str(k).strip(): float(v) for k, v in voice_spec.items() if float(v) > 0}
    if isinstance(voice_spec, str) and "+" in voice_spec:
        parts: dict[str, float] = {}
        for item in voice_spec.split("+"):
            item = item.strip()
            if not item:
                continue
            if ":" in item:
                name, weight = item.rsplit(":", 1)
                parts[name.strip()] = float(weight)
            else:
                parts[item] = 1.0
        if parts:
            return parts
    return None


def _resolve_kokoro_voice(kokoro, tts_cfg: dict[str, Any]) -> tuple[str | np.ndarray, str]:
    """Return (voice_arg_for_kokoro, label_str), supporting single voices and weighted blends."""
    voice_spec = tts_cfg.get("voice", "af_heart")
    blend = _parse_voice_blend(voice_spec, tts_cfg.get("voice_blend"))
    if not blend:
        return str(voice_spec), str(voice_spec)
    total = sum(blend.values())
    if total <= 0:
        raise ValueError(f"Invalid Kokoro voice blend weights: {blend}")
    acc: np.ndarray | None = None
    labels: list[str] = []
    for name, w in blend.items():
        if name not in kokoro.voices:
            raise ValueError(f"Kokoro voice {name!r} not found in available voices.")
        wn = w / total
        vec = np.asarray(kokoro.get_voice_style(name), dtype=np.float32) * wn
        acc = vec if acc is None else (acc + vec)
        labels.append(f"{name}:{wn:.2f}")
    assert acc is not None
    return acc.astype(np.float32), "+".join(labels)


def _split_pronunciations(pronunciations: dict[str, str]) -> tuple[dict[str, str], dict[str, str]]:
    """Split pronunciation map into plain-text replacements and /ipa/ overrides."""
    plain: dict[str, str] = {}
    ipa: dict[str, str] = {}
    for k, v in (pronunciations or {}).items():
        val = str(v).strip()
        if len(val) >= 3 and val.startswith("/") and val.endswith("/"):
            ipa[k] = val[1:-1]
        else:
            plain[k] = val
    return plain, ipa


def _apply_ipa_map(text: str, ipa_map: dict[str, str]) -> str:
    """Wrap matched tokens in inline [token](/ipa/) without touching existing inline IPA."""
    if not text or not ipa_map:
        return text
    protected: list[str] = []

    def _stash(m: re.Match[str]) -> str:
        protected.append(m.group(0))
        return f"\x00IPA{len(protected) - 1}\x00"

    out = INLINE_IPA_RE.sub(_stash, text)
    for key in sorted(ipa_map.keys(), key=len, reverse=True):
        val = ipa_map[key]
        pattern = re.escape(key)
        if re.match(r"^\w", key) and re.search(r"\w$", key):
            pattern = rf"\b{pattern}\b"
        out = re.sub(pattern, lambda m, ipa_v=val: f"[{m.group(0)}](/{ipa_v}/)", out)

    for idx, orig in enumerate(protected):
        out = out.replace(f"\x00IPA{idx}\x00", orig)
    return out


def _prepare_kokoro_input(kokoro, text: str, lang: str) -> tuple[str, bool]:
    """Convert text (optionally containing [word](/ipa/) overrides) into Kokoro input + is_phonemes flag."""
    if "](" not in text or not INLINE_IPA_RE.search(text):
        return text, False
    parts: list[str] = []
    pos = 0
    for m in INLINE_IPA_RE.finditer(text):
        before = text[pos : m.start()]
        if before:
            ph = kokoro.tokenizer.phonemize(before, lang=lang).strip()
            if ph:
                parts.append(ph)
        ipa = m.group(2).strip()
        if ipa:
            parts.append(ipa)
        pos = m.end()
    tail = text[pos:]
    if tail:
        ph = kokoro.tokenizer.phonemize(tail, lang=lang).strip()
        if ph:
            parts.append(ph)
    joined = " ".join(parts)
    joined = re.sub(r"\s+([.,!?;:])", r"\1", joined)
    return joined.strip(), True


def _phoneme_length(kokoro, text: str, lang: str) -> int:
    prepared, is_ph = _prepare_kokoro_input(kokoro, text, lang)
    if is_ph:
        return len(prepared)
    return len(kokoro.tokenizer.phonemize(prepared, lang=lang))


def _chunk_text_for_kokoro(
    kokoro,
    text: str,
    lang: str,
    max_chunk_phonemes: int,
    sentence_pause: float,
    clause_pause: float,
) -> list[tuple[str, float]]:
    """Split long segments at sentence/clause boundaries so Kokoro never hits high-token speed-up drift."""
    clean = re.sub(r"\s+", " ", text.strip())
    if not clean or max_chunk_phonemes <= 0:
        return [(clean, 0.0)]
    if _phoneme_length(kokoro, clean, lang) <= max_chunk_phonemes:
        return [(clean, 0.0)]

    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", clean) if s.strip()]
    units: list[tuple[str, float]] = []
    for sent in sentences:
        if _phoneme_length(kokoro, sent, lang) <= int(max_chunk_phonemes * 1.2):
            units.append((sent, sentence_pause))
        else:
            clauses = [c.strip() for c in re.split(r"(?<=[,;:\u2014])\s+|\s+\u2014\s+", sent) if c.strip()]
            if len(clauses) <= 1:
                units.append((sent, sentence_pause))
            else:
                buf = ""
                for cl in clauses:
                    cand = (buf + " " + cl).strip() if buf else cl
                    if buf and _phoneme_length(kokoro, cand, lang) > max_chunk_phonemes:
                        units.append((buf, clause_pause))
                        buf = cl
                    else:
                        buf = cand
                if buf:
                    units.append((buf, sentence_pause))

    packed: list[tuple[str, float]] = []
    cur_txt = ""
    cur_pause = 0.0
    for utxt, upause in units:
        cand = (cur_txt + " " + utxt).strip() if cur_txt else utxt
        if cur_txt and _phoneme_length(kokoro, cand, lang) > max_chunk_phonemes:
            packed.append((cur_txt, cur_pause))
            cur_txt = utxt
            cur_pause = upause
        else:
            cur_txt = cand
            cur_pause = upause
    if cur_txt:
        packed.append((cur_txt, 0.0))
    return packed


def _synth_kokoro(kokoro, text: str, tts_cfg: dict[str, Any]) -> tuple[np.ndarray, int]:
    voice_arg, _ = _resolve_kokoro_voice(kokoro, tts_cfg)
    lang = str(tts_cfg.get("lang", "en-us"))
    speed = float(tts_cfg.get("speed", 1.0))
    sent_pause = float(tts_cfg.get("sentence_pause", 0.36))
    clause_pause = float(tts_cfg.get("clause_pause", 0.16))
    max_ph = int(tts_cfg.get("max_chunk_phonemes", DEFAULT_MAX_CHUNK_PHONEMES))

    chunks = _chunk_text_for_kokoro(kokoro, text, lang, max_ph, sent_pause, clause_pause)
    parts: list[np.ndarray] = []
    sr_out = TARGET_SR
    for idx, (chunk_txt, gap_s) in enumerate(chunks):
        inp, is_ph = _prepare_kokoro_input(kokoro, chunk_txt, lang)
        samples, sr = kokoro.create(
            inp,
            voice=voice_arg,
            speed=speed,
            lang=lang,
            is_phonemes=is_ph,
            trim=True,
            sentence_pause=sent_pause,
            clause_pause=clause_pause,
        )
        arr = np.asarray(samples, dtype=np.float32).flatten()
        sr_out = int(sr)
        parts.append(arr)
        if idx < len(chunks) - 1 and gap_s > 0:
            parts.append(np.zeros(int(round(gap_s * sr_out)), dtype=np.float32))
    return np.concatenate(parts) if parts else np.zeros(1, dtype=np.float32), sr_out


def _synth_edge(text: str, tts_cfg: dict[str, Any], out_wav: Path) -> None:
    import asyncio
    import edge_tts

    voice = str(tts_cfg.get("edge_voice") or tts_cfg.get("voice") or "en-US-AndrewMultilingualNeural")
    speed = float(tts_cfg.get("speed", 1.0))
    pct = int(round((speed - 1.0) * 100))
    rate = f"{pct:+d}%"
    tmp_mp3 = out_wav.with_suffix(".edge.mp3")

    async def _run() -> None:
        comm = edge_tts.Communicate(_strip_ipa_markup(text), voice=voice, rate=rate)
        await comm.save(str(tmp_mp3))

    asyncio.run(_run())
    subprocess.run(
        ["ffmpeg", "-y", "-i", str(tmp_mp3), "-ar", str(TARGET_SR), "-ac", "1", str(out_wav)],
        capture_output=True,
        check=True,
    )
    tmp_mp3.unlink(missing_ok=True)


def _synth_openai(text: str, tts_cfg: dict[str, Any], out_wav: Path) -> None:
    from openai import OpenAI

    if not os.environ.get("OPENAI_API_KEY"):
        raise RuntimeError("tts.engine='openai' requires OPENAI_API_KEY in the environment.")
    client = OpenAI()
    model = str(tts_cfg.get("openai_model", "gpt-4o-mini-tts"))
    voice = str(tts_cfg.get("openai_voice") or tts_cfg.get("voice") or "ash")
    speed = float(tts_cfg.get("speed", 1.0))
    kwargs: dict[str, Any] = {
        "model": model,
        "voice": voice,
        "input": _strip_ipa_markup(text),
        "speed": speed,
        "response_format": "wav",
    }
    if tts_cfg.get("instructions"):
        kwargs["instructions"] = str(tts_cfg["instructions"])
    resp = client.audio.speech.create(**kwargs)
    out_wav.write_bytes(resp.read())


def _synth_piper(text: str, tts_cfg: dict[str, Any], out_wav: Path) -> None:
    model = tts_cfg.get("piper_model")
    if not model:
        raise ValueError("tts.engine='piper' requires tts.piper_model path to a .onnx voice file.")
    try:
        from piper_tts import PiperVoice  # type: ignore
    except ImportError:
        from piper import PiperVoice  # type: ignore
    voice = PiperVoice.load(model)
    with wave.open(str(out_wav), "wb") as wf:
        voice.synthesize_wav(_strip_ipa_markup(text), wf)


def _synth_say(text: str, tts_cfg: dict[str, Any], out_wav: Path) -> None:
    if platform.system() != "Darwin" or not shutil.which("say"):
        raise RuntimeError("macOS 'say' fallback is only available on macOS.")
    tmp_aiff = out_wav.with_suffix(".aiff")
    cmd = ["say", "-o", str(tmp_aiff)]
    if tts_cfg.get("say_voice"):
        cmd += ["-v", str(tts_cfg["say_voice"])]
    rate = int(round(175 * float(tts_cfg.get("speed", 1.0))))
    cmd += ["-r", str(rate), _strip_ipa_markup(text)]
    subprocess.run(cmd, check=True)
    subprocess.run(
        ["ffmpeg", "-y", "-i", str(tmp_aiff), "-ar", str(TARGET_SR), "-ac", "1", str(out_wav)],
        capture_output=True,
        check=True,
    )
    tmp_aiff.unlink(missing_ok=True)


def _synth_one(engine: str, kokoro, text: str, cfg: dict[str, Any], tmp_wav: Path) -> tuple[np.ndarray, int]:
    eng = engine.lower()
    if eng == "kokoro":
        return _synth_kokoro(kokoro, text, cfg)
    if eng == "edge":
        _synth_edge(text, cfg, tmp_wav)
        data, sr = sf.read(str(tmp_wav), dtype="float32")
        tmp_wav.unlink(missing_ok=True)
        return np.asarray(data, dtype=np.float32).flatten(), int(sr)
    if eng == "openai":
        _synth_openai(text, cfg, tmp_wav)
        data, sr = sf.read(str(tmp_wav), dtype="float32")
        tmp_wav.unlink(missing_ok=True)
        return np.asarray(data, dtype=np.float32).flatten(), int(sr)
    if eng == "piper":
        _synth_piper(text, cfg, tmp_wav)
        data, sr = sf.read(str(tmp_wav), dtype="float32")
        tmp_wav.unlink(missing_ok=True)
        return np.asarray(data, dtype=np.float32).flatten(), int(sr)
    if eng == "say":
        _synth_say(text, cfg, tmp_wav)
        data, sr = sf.read(str(tmp_wav), dtype="float32")
        tmp_wav.unlink(missing_ok=True)
        return np.asarray(data, dtype=np.float32).flatten(), int(sr)
    raise ValueError(f"Unsupported tts.engine: {engine!r} (use kokoro, edge, openai, piper, or say)")


def _apply_all_pronunciations(text: str, pronunciations: dict[str, str], engine: str) -> str:
    plain_map, ipa_map = _split_pronunciations(pronunciations)
    spoken = apply_pronunciations(text, plain_map)
    if engine.lower() == "kokoro" and ipa_map:
        spoken = _apply_ipa_map(spoken, ipa_map)
    return spoken


def _voice_label(engine: str, cfg: dict[str, Any], kokoro) -> str:
    eng = engine.lower()
    if eng == "kokoro":
        _, lbl = _resolve_kokoro_voice(kokoro, cfg)
        return lbl
    return f"{eng}:{cfg.get(f'{eng}_voice') or cfg.get('voice') or eng}"


def _safe_filename(spec: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]+", "_", spec).strip("_") or "voice"


def _write_audition_html(out_dir: Path, sample_text: str, rows: list[dict[str, Any]]) -> Path:
    cards_html = []
    for r in rows:
        status_pill = (
            f"<span class='pill ok'>{r['dur_s']:.2f}s &middot; {r['wpm']:.0f} WPM</span>"
            if not r.get("error")
            else "<span class='pill err'>Unavailable</span>"
        )
        body = (
            f"<audio controls preload='metadata' src='{html.escape(r['file'])}'></audio>"
            if not r.get("error")
            else f"<div class='err-msg'>{html.escape(str(r['error']))}</div>"
        )
        cards_html.append(
            f"""
            <div class="card">
              <div class="card-top">
                <div>
                  <div class="vname">{html.escape(r['label'])}</div>
                  <div class="vmeta">{html.escape(r['engine'])} &middot; speed {r['speed']:.2f}</div>
                </div>
                {status_pill}
              </div>
              {body}
            </div>
            """
        )

    doc = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Voice Audition Pack</title>
<style>
  :root {{ --bg:#0b1120; --surface:#111c33; --border:rgba(255,255,255,.12); --text:#f8fafc; --muted:#94a3b8; --accent:#27eaa6; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; padding:36px 24px 64px; font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif; background:var(--bg); color:var(--text); }}
  .wrap {{ max-width:960px; margin:0 auto; }}
  h1 {{ margin:0 0 8px; font-size:28px; letter-spacing:-.02em; }}
  .quote {{ margin:14px 0 28px; padding:16px 20px; background:var(--surface); border:1px solid var(--border); border-left:3px solid var(--accent); border-radius:10px; color:#e2e8f0; line-height:1.55; font-size:15px; }}
  .grid {{ display:grid; grid-template-columns:repeat(auto-fill,minmax(420px,1fr)); gap:16px; }}
  .card {{ background:var(--surface); border:1px solid var(--border); border-radius:12px; padding:16px 18px; }}
  .card-top {{ display:flex; justify-content:space-between; align-items:flex-start; gap:12px; margin-bottom:12px; }}
  .vname {{ font-weight:600; font-size:15px; word-break:break-word; }}
  .vmeta {{ color:var(--muted); font-size:12px; margin-top:2px; }}
  .pill {{ font-size:12px; font-weight:600; padding:4px 10px; border-radius:999px; white-space:nowrap; }}
  .pill.ok {{ background:rgba(39,234,166,.14); color:var(--accent); }}
  .pill.err {{ background:rgba(239,68,68,.16); color:#fca5a5; }}
  audio {{ width:100%; height:38px; }}
  .err-msg {{ color:#fca5a5; font-size:12px; line-height:1.4; }}
</style>
</head>
<body>
  <div class="wrap">
    <h1>Voice Audition Pack</h1>
    <div style="color:var(--muted);font-size:14px;">Click play on each voice below and pick the tone and pacing that feels most natural.</div>
    <div class="quote">{html.escape(_strip_ipa_markup(sample_text))}</div>
    <div class="grid">
      {''.join(cards_html)}
    </div>
  </div>
</body>
</html>
"""
    html_path = out_dir / "audition.html"
    html_path.write_text(doc, encoding="utf-8")
    return html_path


def list_voices() -> int:
    k = _load_kokoro()
    voices = sorted(k.get_voices())
    print(f"Available Kokoro voices ({len(voices)}):")
    for v in voices:
        print(f"  {v}")
    print("\nTip: Blend two Kokoro voices with 'am_michael:0.65+am_fenrir:0.35'.")
    return 0


def render_samples(
    text: str,
    voices: list[str],
    out_dir: Path,
    speed: float,
    lang: str,
    audition_html: bool = False,
    max_chunk_phonemes: int = DEFAULT_MAX_CHUNK_PHONEMES,
) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    need_kokoro = any(not v.startswith(("edge:", "openai:", "piper:", "say:")) for v in voices)
    k = _load_kokoro() if need_kokoro else None
    rows: list[dict[str, Any]] = []
    word_count = max(1, len(_strip_ipa_markup(text).split()))

    for spec in voices:
        if spec.startswith(("edge:", "openai:", "piper:", "say:")):
            eng, vname = spec.split(":", 1)
        else:
            eng, vname = "kokoro", spec
        cfg = {
            "voice": vname,
            "speed": speed,
            "lang": lang,
            "sentence_pause": 0.28,
            "clause_pause": 0.12,
            "max_chunk_phonemes": max_chunk_phonemes,
        }
        fname = f"sample_{_safe_filename(spec)}.wav"
        out = out_dir / fname
        tmp = out.with_suffix(".raw.wav")
        try:
            raw, sr = _synth_one(eng, k, text, cfg, tmp)
            raw = _resample_if_needed(_normalize_samples(raw), sr, TARGET_SR)
            sf.write(str(out), raw, TARGET_SR, subtype="PCM_16")
            dur = raw.size / TARGET_SR
            wpm = (word_count / dur * 60.0) if dur > 0 else 0.0
            print(f"Wrote {out} ({dur:.2f}s, {wpm:.0f} WPM)")
            rows.append({"label": spec, "engine": eng, "speed": speed, "file": fname, "dur_s": dur, "wpm": wpm})
        except Exception as exc:
            print(f"[WARN] Failed sample {spec}: {exc}")
            rows.append({"label": spec, "engine": eng, "speed": speed, "file": fname, "dur_s": 0.0, "wpm": 0.0, "error": str(exc)})

    if audition_html:
        hp = _write_audition_html(out_dir, text, rows)
        print(f"Wrote interactive audition player -> {hp}")
    return 0


def render_dialogue_pairs(
    dialogue: list[dict[str, str]],
    pairs: list[str],
    out_dir: Path,
    speed: float,
    lang: str,
    audition_html: bool = False,
    max_chunk_phonemes: int = DEFAULT_MAX_CHUNK_PHONEMES,
) -> int:
    """Render dual-host back-and-forth Q&A WAVs for voice-pair auditioning.

    Each pair entry uses 'Label=hostVoice|specialistVoice' (or 'hostVoice|specialistVoice').
    Voices support Kokoro blends ('a:0.6+b:0.4') and speed suffixes ('voice@1.02').
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    k = _load_kokoro()
    rows: list[dict[str, Any]] = []
    total_words = sum(len(_strip_ipa_markup(seg.get("text", "")).split()) for seg in dialogue)

    def _split_speed(spec: str) -> tuple[str, float]:
        if "@" in spec:
            v, sp = spec.rsplit("@", 1)
            return v.strip(), float(sp.strip())
        return spec.strip(), speed

    for raw_pair in pairs:
        if "=" in raw_pair:
            label, pair_spec = raw_pair.split("=", 1)
            label = label.strip()
        else:
            pair_spec = raw_pair
            label = raw_pair.strip()
        parts = [p.strip() for p in pair_spec.split("|")]
        if len(parts) != 2:
            rows.append({"label": label, "engine": "kokoro", "speed": speed, "file": "", "dur_s": 0.0, "wpm": 0.0, "error": f"Expected 'Host|Specialist', got {pair_spec!r}"})
            continue
        v_host, sp_host = _split_speed(parts[0])
        v_spec, sp_spec = _split_speed(parts[1])
        speaker_cfgs = {
            "host": {"voice": v_host, "speed": sp_host, "lang": lang, "sentence_pause": 0.36, "clause_pause": 0.16, "max_chunk_phonemes": max_chunk_phonemes},
            "specialist": {"voice": v_spec, "speed": sp_spec, "lang": lang, "sentence_pause": 0.36, "clause_pause": 0.16, "max_chunk_phonemes": max_chunk_phonemes},
        }
        fname = f"pair_{_safe_filename(label)}.wav"
        out = out_dir / fname
        tmp = out.with_suffix(".raw.wav")
        try:
            chunks: list[np.ndarray] = [np.zeros(int(round(0.40 * TARGET_SR)), dtype=np.float32)]
            speech_s = 0.0
            for idx, seg in enumerate(dialogue):
                sp_key = str(seg.get("speaker", "Host")).strip().lower()
                cfg = speaker_cfgs.get(sp_key, speaker_cfgs["host"])
                txt = seg["text"].strip()
                raw, sr = _synth_one("kokoro", k, txt, cfg, tmp)
                raw = _resample_if_needed(_normalize_samples(raw), sr, TARGET_SR)
                chunks.append(raw)
                speech_s += raw.size / TARGET_SR
                if idx < len(dialogue) - 1:
                    nxt = dialogue[idx + 1]
                    nxt_txt = nxt.get("text", "").strip()
                    nxt_sp = str(nxt.get("speaker", "Host")).strip().lower()
                    if txt.endswith("?"):
                        gap = 0.85
                    elif nxt_txt.endswith("?"):
                        gap = 0.50
                    elif nxt_sp != sp_key:
                        gap = 0.42
                    else:
                        gap = 0.30
                    chunks.append(np.zeros(int(round(float(seg.get("pause_s", gap)) * TARGET_SR)), dtype=np.float32))
            chunks.append(np.zeros(int(round(0.65 * TARGET_SR)), dtype=np.float32))
            combined = _normalize_samples(np.concatenate(chunks))
            sf.write(str(out), combined, TARGET_SR, subtype="PCM_16")
            dur = combined.size / TARGET_SR
            wpm = (total_words / speech_s * 60.0) if speech_s > 0 else 0.0
            print(f"Wrote {out} ({dur:.2f}s total, {speech_s:.2f}s speech, {wpm:.0f} WPM) [{v_host} | {v_spec}]")
            rows.append({
                "label": f"{label}  ({v_host} + {v_spec})",
                "engine": "kokoro (offline dual-host)",
                "speed": speed,
                "file": fname,
                "dur_s": dur,
                "wpm": wpm,
            })
        except Exception as exc:
            print(f"[WARN] Failed pair {label}: {exc}")
            rows.append({"label": label, "engine": "kokoro", "speed": speed, "file": fname, "dur_s": 0.0, "wpm": 0.0, "error": str(exc)})

    if audition_html:
        sample_preview = " / ".join(f"{seg.get('speaker', 'Host')}: {seg.get('text', '')}" for seg in dialogue)
        hp = _write_audition_html(out_dir, sample_preview, rows)
        print(f"Wrote interactive dual-host audition player -> {hp}")
    return 0


def generate_tts(demo_path: str | Path, scene_filter: str | None = None, engine_override: str | None = None) -> int:
    config, _out_dir, build_dir = load_demo(demo_path)
    manifest = load_manifest(build_dir)
    base_tts_cfg = dict(config["tts"])
    if engine_override:
        base_tts_cfg["engine"] = engine_override
    default_engine = base_tts_cfg.get("engine", "kokoro").lower()
    pronunciations = config.get("pronunciations") or {}
    raw_voices_map = config.get("voices") or {}
    voices_map = {str(k).strip().lower(): v for k, v in raw_voices_map.items()}
    wpm_min = float(base_tts_cfg.get("wpm_min", DEFAULT_WPM_MIN))
    wpm_max = float(base_tts_cfg.get("wpm_max", DEFAULT_WPM_MAX))
    scenes = selected_scenes(config, scene_filter)

    kokoro = None

    def _get_kokoro():
        nonlocal kokoro
        if kokoro is None:
            kokoro = _load_kokoro()
        return kokoro

    override_keys = (
        "engine",
        "voice",
        "voice_blend",
        "speed",
        "lang",
        "sentence_pause",
        "clause_pause",
        "max_chunk_phonemes",
        "say_voice",
        "piper_model",
        "edge_voice",
        "openai_voice",
        "openai_model",
        "instructions",
    )

    for scene in scenes:
        sid = scene["id"]
        out_wav = build_dir / "audio" / f"{sid}.wav"
        tmp_wav = out_wav.with_suffix(".raw.wav")
        default_lead = float(base_tts_cfg.get("lead_in_s", 0.45))
        if scene.get("chapter") and "lead_in_s" not in scene:
            default_lead = max(default_lead, 0.75)
        lead_in = float(scene.get("lead_in_s", default_lead))
        tail_pad = float(scene.get("pad_after_s", base_tts_cfg.get("tail_pad_s", 0.75)))
        segments = scene.get("segments") or None
        narration = (scene.get("narration") or "").strip()

        scene_tts = dict(base_tts_cfg)
        for k in override_keys:
            if k in scene:
                scene_tts[k] = scene[k]

        segment_timings: list[dict[str, Any]] = []
        used_voices: list[str] = []
        used_engines: list[str] = []

        if segments:
            chunks: list[np.ndarray] = [np.zeros(int(round(lead_in * TARGET_SR)), dtype=np.float32)]
            cursor_s = lead_in
            joined_texts: list[str] = []
            joined_spoken: list[str] = []

            for i, seg in enumerate(segments):
                seg_text = (seg.get("text") or "").strip()
                if not seg_text:
                    continue
                seg_speaker = (seg.get("speaker") or "").strip()
                sp_key = seg_speaker.lower()
                alias_cfg = voices_map.get(sp_key) if sp_key else None
                if alias_cfg is None and seg.get("role"):
                    alias_cfg = voices_map.get(str(seg["role"]).strip().lower())
                if alias_cfg is None:
                    if seg_speaker and voices_map and not any(k in seg for k in ("voice", "voice_blend", "edge_voice", "openai_voice")):
                        print(
                            f"  [WARN] [tts] {sid} seg {i}: speaker {seg_speaker!r} did not match "
                            f"voices keys {sorted(raw_voices_map.keys())!r} — falling back to default voice!"
                        )
                    alias_cfg = {}
                seg_cfg = {**scene_tts, **alias_cfg}
                for k in override_keys:
                    if k in seg:
                        seg_cfg[k] = seg[k]

                seg_engine = str(seg_cfg.get("engine", default_engine)).lower()
                if seg_engine not in used_engines:
                    used_engines.append(seg_engine)

                pre_pause = float(seg.get("pause_before_s", 0.0))
                if pre_pause > 0:
                    chunks.append(np.zeros(int(round(pre_pause * TARGET_SR)), dtype=np.float32))
                    cursor_s += pre_pause

                spoken = _apply_all_pronunciations(seg_text, pronunciations, seg_engine)
                k_inst = _get_kokoro() if seg_engine == "kokoro" else None
                raw, sr = _synth_one(seg_engine, k_inst, spoken, seg_cfg, tmp_wav)
                raw = _resample_if_needed(_normalize_samples(raw), sr, TARGET_SR)
                sdur = raw.size / TARGET_SR
                chunks.append(raw)

                seg_voice = _voice_label(seg_engine, seg_cfg, k_inst)
                if seg_voice not in used_voices:
                    used_voices.append(seg_voice)

                caption_txt = _strip_ipa_markup(seg.get("captions", seg_text))
                words = len(caption_txt.split())
                wpm = round((words / sdur * 60.0), 1) if sdur > 0 else 0.0
                if words >= 8 and (wpm < wpm_min or wpm > wpm_max):
                    print(
                        f"  [WARN] [tts] {sid} seg {i} ({seg_speaker or seg_voice}): "
                        f"{wpm:.1f} WPM ({words}w in {sdur:.2f}s — target {wpm_min:.0f}-{wpm_max:.0f} WPM)"
                    )
                if seg_engine == "kokoro" and float(seg_cfg.get("speed", 1.0)) < 0.98 and any(v in seg_voice for v in ("am_fenrir", "am_michael", "am_onyx", "bm_george")):
                    print(
                        f"  [WARN] [tts] {sid} seg {i} ({seg_voice}): "
                        f"speed={float(seg_cfg.get('speed', 1.0)):.2f} < 0.98 can sound flat/tired — try 1.00-1.03 for lively contrast."
                    )
                if re.search(r"\?\s+\S", caption_txt):
                    print(
                        f"  [WARN] [tts] {sid} seg {i} ({seg_speaker or seg_voice}): "
                        "mid-segment '?' followed by more text — split the question into its own segment ending in '?' "
                        "so TTS preserves rising question pitch and inserts a thinking beat."
                    )

                segment_timings.append(
                    {
                        "speaker": seg_speaker or None,
                        "voice": seg_voice,
                        "text": caption_txt,
                        "start_s": round(cursor_s, 4),
                        "end_s": round(cursor_s + sdur, 4),
                        "wpm": wpm,
                    }
                )
                joined_texts.append(caption_txt)
                joined_spoken.append(spoken)
                cursor_s += sdur

                is_question = caption_txt.rstrip().endswith("?")
                next_seg = segments[i + 1] if i < len(segments) - 1 else None
                next_text = (next_seg.get("text") or "").strip() if next_seg else ""
                next_speaker = (next_seg.get("speaker") or "").strip().lower() if next_seg else ""
                next_is_question = next_text.endswith("?")
                if is_question and next_seg is not None and next_speaker and sp_key and next_speaker == sp_key:
                    print(
                        f"  [WARN] [tts] {sid} seg {i}: same speaker ({seg_speaker!r}) asks '?' and immediately answers — "
                        "switch speakers for real back-and-forth Q&A."
                    )
                if i < len(segments) - 1:
                    if is_question:
                        gap_default = 0.85
                    elif next_is_question:
                        gap_default = 0.50
                    elif next_speaker and sp_key and next_speaker != sp_key:
                        gap_default = 0.42
                    else:
                        gap_default = 0.30
                else:
                    gap_default = 0.0
                post_pause = float(seg.get("pause_s", gap_default))
                if is_question and i < len(segments) - 1 and post_pause < 0.65:
                    print(
                        f"  [WARN] [tts] {sid} seg {i} ({seg_speaker or seg_voice}): "
                        f"question pause_s={post_pause:.2f}s < 0.65s — use 0.75-0.95s for natural Q&A breathing room."
                    )
                if post_pause > 0:
                    chunks.append(np.zeros(int(round(post_pause * TARGET_SR)), dtype=np.float32))
                    cursor_s += post_pause

            distinct_speakers = {(st.get("speaker") or "").strip().lower() for st in segment_timings if st.get("speaker")}
            distinct_voices = {st.get("voice") for st in segment_timings if st.get("voice")}
            if len(distinct_speakers) >= 2 and len(distinct_voices) <= 1:
                print(
                    f"  [WARN] [tts] {sid}: {len(distinct_speakers)} distinct speakers ({sorted(distinct_speakers)}) "
                    f"all collapsed to 1 voice ({sorted(distinct_voices)})! Check 'voices' mapping."
                )

            chunks.append(np.zeros(int(round(tail_pad * TARGET_SR)), dtype=np.float32))
            combined = np.concatenate(chunks)
            combined = _normalize_samples(combined)
            sf.write(str(out_wav), combined, TARGET_SR, subtype="PCM_16")
            dur = combined.size / TARGET_SR
            spoken_dur = max(0.0, cursor_s - lead_in)
            narration = " ".join(joined_texts)
            spoken_text = " ".join(joined_spoken)
        elif not narration:
            min_dur = float(scene.get("duration_s", scene.get("min_duration_s", 3.0)))
            dur = _write_silence(out_wav, min_dur, TARGET_SR)
            spoken_dur = 0.0
            spoken_text = ""
        else:
            sc_engine = str(scene_tts.get("engine", default_engine)).lower()
            used_engines.append(sc_engine)
            spoken_text = _apply_all_pronunciations(narration, pronunciations, sc_engine)
            k_inst = _get_kokoro() if sc_engine == "kokoro" else None
            raw, sr = _synth_one(sc_engine, k_inst, spoken_text, scene_tts, tmp_wav)
            raw = _resample_if_needed(raw, sr, TARGET_SR)
            raw_dur = raw.size / TARGET_SR
            padded = _pad_audio(raw, TARGET_SR, lead_in, tail_pad)
            sf.write(str(out_wav), padded, TARGET_SR, subtype="PCM_16")
            dur = padded.size / TARGET_SR
            spoken_dur = raw_dur
            vname = _voice_label(sc_engine, scene_tts, k_inst)
            used_voices.append(vname)
            clean_narration = _strip_ipa_markup(narration)
            words = len(clean_narration.split())
            wpm = round((words / raw_dur * 60.0), 1) if raw_dur > 0 else 0.0
            if words >= 8 and (wpm < wpm_min or wpm > wpm_max):
                print(
                    f"  [WARN] [tts] {sid} ({vname}): "
                    f"{wpm:.1f} WPM ({words}w in {raw_dur:.2f}s — target {wpm_min:.0f}-{wpm_max:.0f} WPM)"
                )
            narration = clean_narration
            if scene.get("speaker"):
                segment_timings.append(
                    {
                        "speaker": scene.get("speaker"),
                        "voice": vname,
                        "text": _strip_ipa_markup(scene.get("captions", clean_narration)),
                        "start_s": round(lead_in, 4),
                        "end_s": round(lead_in + raw_dur, 4),
                        "wpm": wpm,
                    }
                )

        min_dur = float(scene.get("min_duration_s", 0.0))
        if min_dur > dur:
            data, sr = sf.read(str(out_wav), dtype="float32")
            extra = np.zeros(int(round((min_dur - dur) * sr)), dtype=np.float32)
            combined = np.concatenate([data, extra])
            sf.write(str(out_wav), combined, sr, subtype="PCM_16")
            dur = combined.size / sr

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
                "captions": _strip_ipa_markup(scene.get("captions", narration)),
                "tts_engine": ",".join(used_engines) if used_engines else default_engine,
                "tts_voice": ",".join(used_voices) if used_voices else str(scene_tts.get("voice", default_engine)),
                "segment_timings": segment_timings,
            }
        )
        v_tag = f" [{','.join(used_voices)}]" if used_voices else ""
        print(f"[tts] {sid}: {dur:.2f}s (speech {spoken_dur:.2f}s){v_tag} -> {out_wav.name}")

    save_manifest(build_dir, manifest)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Synthesize narration WAVs per scene.")
    ap.add_argument("demo_json", nargs="?", help="Path to demo.json")
    ap.add_argument("--scene", help="Comma-separated scene id(s) to regenerate")
    ap.add_argument("--engine", choices=["kokoro", "edge", "openai", "piper", "say"], help="Override tts.engine")
    ap.add_argument("--list-voices", action="store_true", help="List available Kokoro voices")
    ap.add_argument("--sample", help="Render sample WAV(s) for this sentence instead of demo.json")
    ap.add_argument("--dialogue-json", help="Path to JSON list of {speaker,text} turns for dual-host --pairs audition")
    ap.add_argument("--pairs", help="Comma-separated 'Label=hostVoice|specialistVoice' entries (supports blends and @speed)")
    ap.add_argument(
        "--voices",
        default="af_heart,am_michael,am_fenrir,am_michael:0.65+am_fenrir:0.35,bf_emma",
        help="Comma-separated voices (supports Kokoro blends 'a:0.65+b:0.35' or 'edge:voice')",
    )
    ap.add_argument("--sample-dir", default=".", help="Output folder for --sample or --pairs")
    ap.add_argument("--audition-html", action="store_true", help="Also generate interactive audition.html player")
    ap.add_argument("--speed", type=float, default=1.0)
    ap.add_argument("--lang", default="en-us")
    ap.add_argument("--max-chunk-phonemes", type=int, default=DEFAULT_MAX_CHUNK_PHONEMES)
    args = ap.parse_args()

    if args.list_voices:
        return list_voices()
    if args.pairs:
        import json as _json

        if args.dialogue_json:
            dialogue = _json.loads(Path(args.dialogue_json).read_text(encoding="utf-8"))
        else:
            dialogue = [
                {"speaker": "Host", "text": "When someone gets blocked on an approval at work, they usually dig through old emails and half-written tickets."},
                {"speaker": "Host", "text": "How does this keep bad advice out?"},
                {"speaker": "Specialist", "text": "Fair question. Nothing shows up in search until a second person reviews and approves it."},
            ]
        pair_list = [p.strip() for p in args.pairs.split(",") if p.strip()]
        return render_dialogue_pairs(
            dialogue,
            pair_list,
            Path(args.sample_dir),
            args.speed,
            args.lang,
            audition_html=args.audition_html,
            max_chunk_phonemes=args.max_chunk_phonemes,
        )
    if args.sample:
        vs = [v.strip() for v in args.voices.split(",") if v.strip()]
        return render_samples(
            args.sample,
            vs,
            Path(args.sample_dir),
            args.speed,
            args.lang,
            audition_html=args.audition_html,
            max_chunk_phonemes=args.max_chunk_phonemes,
        )
    if not args.demo_json:
        ap.error("demo_json is required unless using --list-voices or --sample")
    return generate_tts(args.demo_json, scene_filter=args.scene, engine_override=args.engine)


if __name__ == "__main__":
    raise SystemExit(main())