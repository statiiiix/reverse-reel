#!/usr/bin/env python3
"""reverse-reel: download a Reel / TikTok / YouTube Short with yt-dlp.

Usage:
  fetch.py URL [--out DIR] [--cookies-from-browser chrome]

Only pass --cookies-from-browser after the user has agreed: it lets yt-dlp
read that browser's cookies to download posts that need a login (Instagram
often does).

Prints JSON: {"video": path, "meta": path, "platform": ...} or {"error": ...}.
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path


def platform_of(url):
    u = url.lower()
    if "instagram.com" in u:
        return "instagram"
    if "tiktok.com" in u:
        return "tiktok"
    if "youtube.com" in u or "youtu.be" in u:
        return "youtube"
    return "other"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("--out")
    ap.add_argument("--cookies-from-browser")
    a = ap.parse_args()

    ytdlp = shutil.which("yt-dlp")
    if not ytdlp:
        print(json.dumps({"error": "yt-dlp not installed", "fix": "uv tool install yt-dlp --with certifi  (or: brew install yt-dlp / pipx install yt-dlp / winget install yt-dlp.yt-dlp)"}))
        sys.exit(2)

    plat = platform_of(a.url)
    slug = re.sub(r"[^A-Za-z0-9_-]+", "-", a.url.rstrip("/").split("/")[-1].split("?")[0])[:40] or "reel"
    out = Path(a.out or (Path.cwd() / "reverse-reel" / f"{plat}-{slug}")).expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)

    cmd = [ytdlp, "--no-playlist", "--no-progress", "-f", "bv*[height<=1920]+ba/b",
           "--merge-output-format", "mp4", "--write-info-json", "-o", str(out / "source.%(ext)s")]
    if a.cookies_from_browser:
        cmd += ["--cookies-from-browser", a.cookies_from_browser]
    cmd.append(a.url)
    r = subprocess.run(cmd, capture_output=True, text=True)

    videos = [p for p in out.glob("source.*") if p.suffix in (".mp4", ".mkv", ".webm", ".mov")]
    if r.returncode != 0 or not videos:
        err = (r.stderr or r.stdout).strip().splitlines()[-5:]
        hint = None
        joined = " ".join(err).lower()
        if any(k in joined for k in ("login", "cookies", "rate-limit", "not available", "private")):
            hint = ("The platform wants a logged-in session. Options: (1) with the user's OK, retry with "
                    "--cookies-from-browser chrome; (2) use Chrome mode; (3) ask the user to save the video "
                    "and drop the file in.")
        print(json.dumps({"error": "download failed", "platform": plat, "stderr_tail": err, "hint": hint}))
        sys.exit(1)

    meta = {"url": a.url, "platform": plat}
    info = out / "source.info.json"
    if info.exists():
        d = json.loads(info.read_text())
        for k in ("title", "description", "uploader", "channel", "upload_date", "duration", "view_count",
                  "like_count", "comment_count", "repost_count", "channel_follower_count", "track", "artist",
                  "tags", "webpage_url"):
            if d.get(k) not in (None, "", []):
                meta[k] = d[k]
        info.unlink()
    (out / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False))
    print(json.dumps({"video": str(videos[0]), "meta": str(out / "meta.json"), "platform": plat,
                      "output_dir": str(out)}, indent=2))


if __name__ == "__main__":
    main()
