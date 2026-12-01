#!/usr/bin/env python3
"""reverse-reel setup check.

Reports (as JSON) whether everything the skill needs is present, and can
download a Whisper model or save preferences once the user has agreed.

Usage:
  check_setup.py                      # report status (JSON)
  check_setup.py --download large-v3  # download a model (only after the user said yes)
  check_setup.py --set model=large-v3-turbo
  check_setup.py --set skip_transcription=true
"""
import os
os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")  # torch + ctranslate2 OpenMP clash on Intel Macs

import argparse
import importlib.util
import json
import platform
import shutil
import subprocess
import sys
from pathlib import Path

CONFIG_PATH = Path.home() / ".config" / "reverse-reel" / "config.json"
HF_HUB = Path(os.environ.get("HF_HUB_CACHE", Path.home() / ".cache" / "huggingface" / "hub"))

# faster-whisper model name -> Hugging Face repo, approximate download size
MODELS = {
    "large-v3": ("Systran/faster-whisper-large-v3", "3.1 GB"),
    "large-v3-turbo": ("mobiuslabsgmbh/faster-whisper-large-v3-turbo", "1.6 GB"),
    "medium": ("Systran/faster-whisper-medium", "1.5 GB"),
    "small": ("Systran/faster-whisper-small", "0.5 GB"),
}
DEFAULT_CONFIG = {"model": "large-v3", "skip_transcription": False, "language": None}


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_PATH.exists():
        try:
            cfg.update(json.loads(CONFIG_PATH.read_text()))
        except Exception:
            pass
    return cfg


def save_config(cfg):
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2))


SKILL_DIR = Path(__file__).resolve().parent.parent


def install_hint(tool):
    """Install command for this OS (macOS: Homebrew, Linux: apt, Windows: winget)."""
    system = platform.system()
    hints = {
        "ffmpeg": {"Darwin": "brew install ffmpeg", "Linux": "sudo apt install ffmpeg  (or your distro's package manager)",
                   "Windows": "winget install Gyan.FFmpeg"},
        "yt-dlp": {"Darwin": "uv tool install yt-dlp --with certifi   (or: brew install yt-dlp)",
                   "Linux": "uv tool install yt-dlp --with certifi   (or: pipx install yt-dlp)",
                   "Windows": "uv tool install yt-dlp --with certifi   (or: winget install yt-dlp.yt-dlp)"},
    }
    return hints[tool].get(system, hints[tool]["Linux"])


def has_module(name):
    return importlib.util.find_spec(name) is not None


def hf_cached(repo):
    d = HF_HUB / ("models--" + repo.replace("/", "--")) / "snapshots"
    if not d.exists():
        return None
    for snap in d.iterdir():
        if (snap / "model.bin").exists():
            return str(snap)
    return None


def find_models():
    """All Whisper large-v3-family weights we can find, in any common format."""
    found = []
    for name, (repo, _) in MODELS.items():
        p = hf_cached(repo)
        if p:
            found.append({"name": name, "backend": "faster-whisper", "path": p})
    ow = Path.home() / ".cache" / "whisper"
    for f in ["large-v3.pt", "large-v3-turbo.pt", "turbo.pt"]:
        if (ow / f).exists():
            found.append({"name": f[:-3], "backend": "openai-whisper", "path": str(ow / f)})
    for repo in ["mlx-community/whisper-large-v3-mlx", "mlx-community/whisper-large-v3-turbo"]:
        d = HF_HUB / ("models--" + repo.replace("/", "--"))
        if d.exists():
            found.append({"name": repo, "backend": "mlx-whisper", "path": str(d)})
    return found


def tool_version(cmd):
    path = shutil.which(cmd)
    if not path:
        return None
    try:
        out = subprocess.run([path, "--version" if cmd == "yt-dlp" else "-version"],
                             capture_output=True, text=True, timeout=15).stdout
        return out.splitlines()[0] if out else path
    except Exception:
        return path


def status():
    cfg = load_config()
    models = find_models()
    backends = {
        "faster-whisper": has_module("faster_whisper"),
        "openai-whisper": has_module("whisper"),
        "mlx-whisper": has_module("mlx_whisper"),
    }
    usable = [m for m in models if backends.get(m["backend"])]
    preferred = next((m for m in usable if m["name"] == cfg["model"]), None) or (usable[0] if usable else None)
    is_apple_silicon = platform.system() == "Darwin" and platform.machine() == "arm64"

    actions = []
    if not shutil.which("ffmpeg"):
        actions.append({"need": "ffmpeg", "why": "required for every mode except pure Chrome viewing",
                        "install": install_hint("ffmpeg")})
    if not backends["faster-whisper"] and not backends["openai-whisper"] and not backends["mlx-whisper"]:
        actions.append({"need": "faster-whisper", "why": "runs the Whisper model locally",
                        "install": f"{sys.executable} -m pip install --user faster-whisper"})
    if not usable and not cfg.get("skip_transcription"):
        actions.append({"need": "whisper-model", "ask_user": True,
                        "options": {k: v[1] for k, v in MODELS.items() if k in ("large-v3", "large-v3-turbo")},
                        "install": "check_setup.py --download large-v3   (or large-v3-turbo)",
                        "why": "no local Whisper large-v3 model found; transcription powers the audio, "
                               "dead-air and beat-map layers"})
    if not shutil.which("yt-dlp"):
        actions.append({"need": "yt-dlp", "why": "only needed for link mode (pasting a URL)",
                        "install": install_hint("yt-dlp")})

    vision_ok = platform.system() == "Darwin" and bool(shutil.which("swiftc"))
    placement = ("apple-vision (on-device text + face boxes)" if vision_ok else
                 "fallback: pytesseract + OpenCV" if has_module("pytesseract") or has_module("cv2") else "none")
    if not vision_ok and platform.system() == "Darwin":
        actions.append({"need": "xcode-command-line-tools", "optional": True,
                        "why": "lets the placement pass use Apple's on-device OCR and face detection "
                               "(exact caption / headline / face positions)",
                        "install": "xcode-select --install"})

    return {
        "skill_dir": str(SKILL_DIR),
        "scripts_dir": str(SKILL_DIR / "scripts"),
        "placement_detector": placement,
        "ready_for_file_mode": bool(shutil.which("ffmpeg")) and (bool(preferred) or cfg.get("skip_transcription")),
        "ready_for_link_mode": bool(shutil.which("yt-dlp")) and bool(shutil.which("ffmpeg")),
        "ffmpeg": tool_version("ffmpeg"),
        "ffprobe": bool(shutil.which("ffprobe")),
        "yt_dlp": tool_version("yt-dlp"),
        "python": sys.executable,
        "pillow": has_module("PIL"),
        "numpy": has_module("numpy"),
        "whisper_backends": backends,
        "whisper_models_found": models,
        "transcription_model": preferred,
        "machine": f"{platform.system()} {platform.machine()}" + (" (Apple Silicon)" if is_apple_silicon else ""),
        "config": cfg,
        "config_path": str(CONFIG_PATH),
        "actions_needed": actions,
    }


def download(name):
    if name not in MODELS:
        sys.exit(f"unknown model {name!r}; choose from {', '.join(MODELS)}")
    if not has_module("faster_whisper"):
        sys.exit("faster-whisper is not installed. Install it first: "
                 f"{sys.executable} -m pip install --user faster-whisper")
    from faster_whisper.utils import download_model
    repo, size = MODELS[name]
    print(f"Downloading {repo} (~{size}) into {HF_HUB} ...", file=sys.stderr, flush=True)
    path = download_model(name)
    cfg = load_config()
    cfg["model"] = name
    cfg["skip_transcription"] = False
    save_config(cfg)
    print(json.dumps({"downloaded": name, "path": path}))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--download", metavar="MODEL")
    ap.add_argument("--set", action="append", metavar="KEY=VALUE", default=[])
    a = ap.parse_args()
    if a.download:
        download(a.download)
        return
    if a.set:
        cfg = load_config()
        for kv in a.set:
            k, _, v = kv.partition("=")
            cfg[k] = {"true": True, "false": False, "null": None}.get(v.lower(), v)
        save_config(cfg)
    print(json.dumps(status(), indent=2))


if __name__ == "__main__":
    main()
