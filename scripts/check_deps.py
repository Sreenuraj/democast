#!/usr/bin/env python3
"""Check dependencies required by product-demo-video and optionally install Kokoro."""

from __future__ import annotations

import argparse
import platform
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import DEFAULT_CACHE_DIR, kokoro_model_paths  # noqa: E402

KOKORO_RELEASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1"
MODEL_URL = f"{KOKORO_RELEASE}/kokoro-v1.0.onnx"
VOICES_URL = f"{KOKORO_RELEASE}/voices-v1.0.bin"


def _has_module(name: str) -> bool:
    try:
        __import__(name)
        return True
    except ImportError:
        return False


def _download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    print(f"Downloading {dest.name} -> {dest}")
    urllib.request.urlretrieve(url, tmp)
    tmp.replace(dest)
    size_mb = dest.stat().st_size / (1024 * 1024)
    print(f"  saved ({size_mb:.1f} MB)")


def _check_chromium() -> bool:
    if not _has_module("playwright"):
        return False
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            b = p.chromium.launch(headless=True)
            b.close()
        return True
    except Exception:
        return False


def main() -> int:
    ap = argparse.ArgumentParser(description="Check dependencies for product-demo-video.")
    ap.add_argument("--install-deps", action="store_true", help="Install missing Python deps from requirements.txt.")
    ap.add_argument("--install-tts", action="store_true", help="Install kokoro-onnx via pip (pins numpy<2.4).")
    ap.add_argument("--install-playwright", action="store_true", help="Install Playwright Python & Chromium browser.")
    ap.add_argument("--download-models", action="store_true", help="Download Kokoro v1.0 ONNX & voices (~337 MB).")
    ap.add_argument("--skip-browser-launch", action="store_true", help="Skip launching Chromium during check.")
    args = ap.parse_args()

    req_file = Path(__file__).resolve().parent.parent / "requirements.txt"
    if args.install_deps and req_file.is_file():
        subprocess.run([sys.executable, "-m", "pip", "install", "-r", str(req_file)], check=True)
    if args.install_tts:
        subprocess.run([sys.executable, "-m", "pip", "install", "-U", "kokoro-onnx", "numpy>=2.0,<2.4"], check=True)
    if args.install_playwright:
        subprocess.run([sys.executable, "-m", "pip", "install", "-U", "playwright"], check=True)
        subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"], check=True)
    if args.download_models:
        model_p, voices_p = kokoro_model_paths()
        if not model_p.is_file():
            _download(MODEL_URL, model_p)
        if not voices_p.is_file():
            _download(VOICES_URL, voices_p)

    checks: list[tuple[str, bool, str]] = []
    checks.append(("python>=3.10", sys.version_info >= (3, 10), f"found {platform.python_version()}"))
    checks.append(("ffmpeg", bool(shutil.which("ffmpeg")), "brew install ffmpeg  # or apt install ffmpeg"))
    checks.append(("ffprobe", bool(shutil.which("ffprobe")), "installed with ffmpeg"))
    checks.append(("espeak-ng", bool(shutil.which("espeak-ng")), "brew install espeak-ng  # or apt install espeak-ng"))

    for mod, hint in (
        ("playwright", "pip install playwright && python3 -m playwright install chromium"),
        ("soundfile", "pip install soundfile"),
        ("numpy", 'pip install "numpy>=2.0,<2.4"'),
        ("PIL", "pip install pillow"),
        ("kokoro_onnx", 'pip install kokoro-onnx "numpy>=2.0,<2.4"  # or pass --install-tts'),
    ):
        checks.append((f"py:{mod}", _has_module(mod), hint))

    if not args.skip_browser_launch:
        checks.append(("chromium-launch", _check_chromium(), "python3 -m playwright install chromium"))

    model_p, voices_p = kokoro_model_paths()
    checks.append((f"model:{model_p.name}", model_p.is_file(), f"pass --download-models (cache: {DEFAULT_CACHE_DIR})"))
    checks.append((f"model:{voices_p.name}", voices_p.is_file(), f"pass --download-models (cache: {DEFAULT_CACHE_DIR})"))

    has_say = platform.system() == "Darwin" and bool(shutil.which("say"))
    has_piper = _has_module("piper_tts") or _has_module("piper")

    missing = 0
    print(f"Platform: {platform.system()} {platform.machine()} · Python {platform.python_version()}")
    print(f"Kokoro cache: {DEFAULT_CACHE_DIR}")
    for name, ok, hint in checks:
        status = "OK" if ok else "MISSING"
        print(f"  [{status:7s}] {name}" + ("" if ok else f"  -> {hint}"))
        if not ok:
            missing += 1

    print(f"Optional fallbacks: piper_tts={'OK' if has_piper else 'no'}, macOS say={'OK' if has_say else 'no'}")

    if missing:
        print(f"\n{missing} required check(s) missing.")
        return 1
    print("\nAll required checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())