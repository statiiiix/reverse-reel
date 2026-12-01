#!/usr/bin/env python3
"""reverse-reel: turn a short-form video into measured evidence for analysis.

Produces, in the output folder:
  manifest.json      every measurement (probe, cuts, motion, audio, transcript stats)
  timeline.md        one chronological list of cuts, shifts, audio hits, silences, speech
  transcript.json    word-level transcript (if transcription ran)
  frames/            individual frames (t_XX.XX.jpg), dense in the 0-3 s hook
  sheets/            labelled contact sheets: hook.jpg, body_01.jpg ..., safezones.jpg,
                     placement_map.jpg, placement_frames.jpg
  layout.json        exact boxes for captions, headlines, callouts, faces and graphic pop-ins
  audio.wav          16 kHz mono audio

Usage:
  prepare.py VIDEO [--out DIR] [--model large-v3] [--language en] [--no-transcribe]
                   [--interval 0.5] [--platform instagram|tiktok|youtube] [--no-layout]
"""
import os

# On Intel Macs, torch and ctranslate2 each ship their own OpenMP runtime
# (libiomp5); loading both aborts faster-whisper unless this is set.
os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")

import argparse
import json
import math
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageStat

SR = 16000
HARD_CUT = 0.30     # ffmpeg scene score at/above which we call it a cut
SOFT_SHIFT = 0.10   # zooms, punch-ins, big motion, graphic pop-ins
HOOK_END = 3.0
HOOK_STEP = 0.25

# Approximate UI overlay zones as fractions of a 9:16 frame (top, bottom, right).
SAFE_ZONES = {
    "instagram": (0.11, 0.22, 0.12),
    "tiktok": (0.08, 0.25, 0.14),
    "youtube": (0.08, 0.20, 0.12),
}


def log(msg):
    print(f"[reverse-reel] {msg}", file=sys.stderr, flush=True)


def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


# ---------------------------------------------------------------- probe
def probe(video):
    if shutil.which("ffprobe"):
        r = run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", video])
        try:
            d = json.loads(r.stdout)
            v = next(s for s in d["streams"] if s["codec_type"] == "video")
            num, den = (v.get("avg_frame_rate") or "0/1").split("/")
            return {
                "duration": float(d["format"]["duration"]),
                "width": int(v["width"]), "height": int(v["height"]),
                "fps": round(float(num) / float(den), 3) if float(den) else None,
                "has_audio": any(s["codec_type"] == "audio" for s in d["streams"]),
            }
        except Exception:
            pass
    # Fallback: parse `ffmpeg -i` banner.
    err = run(["ffmpeg", "-hide_banner", "-i", video]).stderr
    dur = re.search(r"Duration: (\d+):(\d+):([\d.]+)", err)
    vid = re.search(r"Stream #.*Video:.*?(\d{2,5})x(\d{2,5})", err)
    fps = re.search(r"([\d.]+) fps", err)
    rot = re.search(r"rotation of (-?[\d.]+)", err)
    w, h = (int(vid.group(1)), int(vid.group(2))) if vid else (0, 0)
    if rot and abs(float(rot.group(1))) in (90.0, 270.0):
        w, h = h, w
    return {
        "duration": int(dur.group(1)) * 3600 + int(dur.group(2)) * 60 + float(dur.group(3)) if dur else 0.0,
        "width": w, "height": h,
        "fps": float(fps.group(1)) if fps else None,
        "has_audio": "Audio:" in err,
    }


# ---------------------------------------------------------------- cuts
def detect_shifts(video, workdir):
    """Scene-change scores for every frame above SOFT_SHIFT, deduped to events."""
    out = workdir / "scene_scores.txt"
    run(["ffmpeg", "-hide_banner", "-nostats", "-i", video, "-an", "-vf",
         f"scale=320:-2,select='gt(scene\\,{SOFT_SHIFT})',metadata=print:file={out}",
         "-f", "null", "-"])
    events, t = [], None
    if out.exists():
        for line in out.read_text().splitlines():
            m = re.search(r"pts_time:([\d.]+)", line)
            if m:
                t = float(m.group(1))
            m = re.search(r"lavfi\.scene_score=([\d.]+)", line)
            if m and t is not None:
                events.append((t, float(m.group(1))))
        out.unlink()
    # Merge bursts (fast motion fires on many frames): keep the strongest within 0.25 s.
    merged = []
    for t, s in events:
        if merged and t - merged[-1][0] < 0.25:
            if s > merged[-1][1]:
                merged[-1] = (t, s)
        else:
            merged.append((t, s))
    cuts = [{"t": round(t, 3), "score": round(s, 3)} for t, s in merged if s >= HARD_CUT]
    shifts = [{"t": round(t, 3), "score": round(s, 3)} for t, s in merged if s < HARD_CUT]
    return cuts, shifts


# ---------------------------------------------------------------- frames
def frame_times(duration, cuts, interval):
    ts = [round(i * HOOK_STEP, 2) for i in range(int(HOOK_END / HOOK_STEP) + 1) if i * HOOK_STEP < duration]
    t = HOOK_END + interval
    while t < duration - 0.05:
        ts.append(round(t, 2))
        t += interval
    for c in cuts:  # land a frame just after every cut so each shot is seen
        x = round(min(c["t"] + 0.12, duration - 0.05), 2)
        if all(abs(x - y) > 0.15 for y in ts):
            ts.append(x)
    last = round(max(duration - 0.08, 0), 2)
    if all(abs(last - y) > 0.15 for y in ts):
        ts.append(last)  # the final frame matters for loop analysis
    return sorted(ts)


def extract_frames(video, times, frames_dir, width):
    frames_dir.mkdir(parents=True, exist_ok=True)
    paths = {}
    for i, t in enumerate(times):
        p = frames_dir / f"t_{t:06.2f}.jpg"
        run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{t:.3f}", "-i", video,
             "-frames:v", "1", "-vf", f"scale={width}:-2", "-q:v", "3", str(p)])
        if p.exists():
            paths[t] = p
        if i % 20 == 0:
            log(f"frames {i}/{len(times)}")
    return paths


def motion_series(paths):
    """Mean absolute pixel difference (0-255) between consecutive sampled frames."""
    out, prev, prev_t = [], None, None
    for t in sorted(paths):
        im = Image.open(paths[t]).convert("L").resize((90, 160))
        a = np.asarray(im, dtype=np.float32)
        if prev is not None:
            out.append({"from": prev_t, "to": t, "diff": round(float(np.abs(a - prev).mean()), 2)})
        prev, prev_t = a, t
    return out


def _font(size):
    for f in ["/System/Library/Fonts/Supplemental/Arial Bold.ttf", "/System/Library/Fonts/Helvetica.ttc",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]:
        if os.path.exists(f):
            try:
                return ImageFont.truetype(f, size)
            except Exception:
                pass
    return ImageFont.load_default()


def contact_sheet(items, cols, thumb_w, dest, cut_times, title):
    """items: list of (t, path). Draws timestamp labels; red bar = a cut happened just before."""
    if not items:
        return None
    ims = [Image.open(p).convert("RGB") for _, p in items]
    th = int(thumb_w * ims[0].height / ims[0].width)
    rows = math.ceil(len(ims) / cols)
    label_h, head = 26, 34
    sheet = Image.new("RGB", (cols * thumb_w, head + rows * (th + label_h)), (18, 18, 18))
    d = ImageDraw.Draw(sheet)
    d.text((8, 6), title, fill=(255, 255, 255), font=_font(20))
    f = _font(18)
    # tag only the first sampled frame after each cut
    ts = [t for t, _ in items]
    # (a frame is always sampled 0.12 s after each cut, so anything further away is a later sheet's first frame)
    first_after = {f for f in (min((t for t in ts if t >= c), default=None) for c in cut_times)
                   if f is not None and min(f - c for c in cut_times if c <= f) <= 0.3}
    for i, ((t, _), im) in enumerate(zip(items, ims)):
        x, y = (i % cols) * thumb_w, head + (i // cols) * (th + label_h)
        sheet.paste(im.resize((thumb_w, th)), (x, y + label_h))
        after_cut = t in first_after
        d.rectangle([x, y, x + thumb_w - 2, y + label_h - 2], fill=(190, 30, 30) if after_cut else (40, 40, 40))
        d.text((x + 6, y + 3), f"{t:.2f}s" + ("  CUT" if after_cut else ""), fill=(255, 255, 255), font=f)
    sheet.save(dest, quality=85)
    return str(dest)


def safezone_sheet(paths, dest, platform):
    """Four frames with the platform's approximate UI overlay zones shaded."""
    ts = sorted(paths)
    if not ts:
        return None
    picks = [ts[0]] + [ts[int(len(ts) * f)] for f in (0.33, 0.66)] + [ts[-1]]
    top, bottom, right = SAFE_ZONES.get(platform, SAFE_ZONES["instagram"])
    tiles = []
    for t in picks:
        im = Image.open(paths[t]).convert("RGBA")
        w, h = im.size
        ov = Image.new("RGBA", im.size, (0, 0, 0, 0))
        d = ImageDraw.Draw(ov)
        shade = (255, 0, 80, 90)
        d.rectangle([0, 0, w, int(h * top)], fill=shade)
        d.rectangle([0, int(h * (1 - bottom)), w, h], fill=shade)
        d.rectangle([int(w * (1 - right)), int(h * 0.45), w, int(h * (1 - bottom))], fill=shade)
        tile = Image.alpha_composite(im, ov).convert("RGB")
        ImageDraw.Draw(tile).text((8, 8), f"{t:.2f}s", fill=(255, 255, 0), font=_font(22))
        tiles.append(tile)
    w, h = tiles[0].size
    sheet = Image.new("RGB", (w * len(tiles), h), (0, 0, 0))
    for i, tile in enumerate(tiles):
        sheet.paste(tile.resize((w, h)), (i * w, 0))
    sheet.save(dest, quality=85)
    return str(dest)


# ---------------------------------------------------------------- audio
def extract_audio(video, dest):
    run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", video, "-vn", "-ac", "1",
         "-ar", str(SR), "-c:a", "pcm_s16le", str(dest)])
    return dest.exists()


def load_wav(path):
    import wave
    with wave.open(str(path), "rb") as w:
        raw = w.readframes(w.getnframes())
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def db(x):
    return 20 * np.log10(np.maximum(x, 1e-6))


def audio_analysis(samples):
    hop = int(SR * 0.05)                          # 50 ms frames
    n = len(samples) // hop
    if n < 4:
        return {}, None
    frames = samples[: n * hop].reshape(n, hop)
    rms_db = db(np.sqrt((frames ** 2).mean(axis=1)))
    spec = np.abs(np.fft.rfft(frames * np.hanning(hop), axis=1))
    freqs = np.fft.rfftfreq(hop, 1 / SR)
    low = spec[:, freqs < 150].sum(axis=1)
    high = spec[:, freqs > 3000].sum(axis=1)
    total = spec.sum(axis=1) + 1e-9
    flux = np.concatenate([[0], np.maximum(np.diff(spec, axis=0), 0).sum(axis=1)])

    # silences: below -40 dBFS for >= 0.3 s
    silences, start = [], None
    for i, v in enumerate(list(rms_db) + [0]):
        if v < -40 and start is None:
            start = i
        elif v >= -40 and start is not None:
            if (i - start) * 0.05 >= 0.3:
                silences.append({"start": round(start * 0.05, 2), "end": round(i * 0.05, 2),
                                 "dur": round((i - start) * 0.05, 2)})
            start = None

    # transients: sudden energy jump well above the local level
    hits = []
    power = spec ** 2
    lo_mask, hi_mask = freqs < 150, freqs > 3000
    for i in range(4, n):
        local = np.median(rms_db[max(0, i - 10):i])
        jump = rms_db[i] - local
        if jump >= 8 and rms_db[i] > -32 and flux[i] > np.percentile(flux, 90):
            if hits and i * 0.05 - hits[-1]["t"] < 0.2:
                continue
            # classify by where the *new* energy sits in the spectrum
            delta = np.maximum(power[i] - np.median(power[max(0, i - 10):i], axis=0), 0)
            tot = delta.sum() + 1e-12
            lo_share, hi_share = delta[lo_mask].sum() / tot, delta[hi_mask].sum() / tot
            kind = "low-end hit (bass drop / boom / kick)" if lo_share > 0.5 else \
                   "bright transient (whoosh / click / riser)" if hi_share > 0.35 else \
                   "mid-range hit (voice onset / snap / impact)"
            hits.append({"t": round(i * 0.05, 2), "jump_db": round(float(jump), 1),
                         "level_db": round(float(rms_db[i]), 1), "quiet_before": bool(local < -35),
                         "kind": kind,
                         "band_share": {"low": round(float(lo_share), 2), "high": round(float(hi_share), 2)}})
    # Second pass: low-end hits hidden under speech (bass drops barely move overall loudness).
    low_pow_db = db(np.sqrt(power[:, lo_mask].sum(axis=1)) + 1e-9)
    lo_frac = power[:, lo_mask].sum(axis=1) / (power.sum(axis=1) + 1e-12)
    for i in range(4, n):
        lj = low_pow_db[i] - np.median(low_pow_db[max(0, i - 10):i])
        if lj >= 15 and lo_frac[i] > 0.55 and rms_db[i] > -30 and lo_frac[max(0, i - 1)] < lo_frac[i]:
            t = round(i * 0.05, 2)
            if any(abs(h["t"] - t) < 0.4 and h["kind"].startswith("low") for h in hits):
                continue
            hits.append({"t": t, "jump_db": round(float(lj), 1), "level_db": round(float(rms_db[i]), 1),
                         "quiet_before": False, "kind": "low-end hit (bass drop / boom / kick)",
                         "band_share": {"low": round(float(lo_frac[i]), 2), "high": 0.0},
                         "note": "found in the low band only; may sit under speech"})
    hits.sort(key=lambda h: h["t"])
    loud = {"mean_db": round(float(rms_db.mean()), 1), "peak_db": round(float(rms_db.max()), 1)}
    return {"loudness": loud, "silences": silences, "transients": hits}, rms_db


# ---------------------------------------------------------------- transcription
def transcribe(audio_path, model_name, language):
    sys.path.insert(0, str(Path(__file__).parent))
    from check_setup import find_models
    found = {m["name"]: m for m in find_models()}
    t0 = time.time()
    try:
        from faster_whisper import WhisperModel
        local = model_name in found and found[model_name]["backend"] == "faster-whisper"
        log(f"transcribing with faster-whisper {model_name} (CPU int8; a 60 s reel takes a few minutes on CPU)")
        model = WhisperModel(model_name, device="cpu", compute_type="int8",
                             cpu_threads=os.cpu_count() or 4, local_files_only=local)
        segs, info = model.transcribe(str(audio_path), language=language, word_timestamps=True,
                                      vad_filter=False, condition_on_previous_text=False, beam_size=5)
        segments = []
        for s in segs:
            segments.append({"start": round(s.start, 2), "end": round(s.end, 2), "text": s.text.strip(),
                             "words": [{"w": w.word.strip(), "start": round(w.start, 2), "end": round(w.end, 2),
                                        "p": round(w.probability, 2)} for w in (s.words or [])]})
        lang = info.language
        backend = "faster-whisper"
    except ImportError:
        import whisper  # openai-whisper fallback
        log(f"transcribing with openai-whisper {model_name}")
        model = whisper.load_model(model_name)
        r = model.transcribe(str(audio_path), language=language, word_timestamps=True,
                             condition_on_previous_text=False)
        segments = [{"start": round(s["start"], 2), "end": round(s["end"], 2), "text": s["text"].strip(),
                     "words": [{"w": w["word"].strip(), "start": round(w["start"], 2), "end": round(w["end"], 2),
                                "p": round(w.get("probability", 1), 2)} for w in s.get("words", [])]}
                    for s in r["segments"]]
        lang = r.get("language")
        backend = "openai-whisper"
    return {"backend": backend, "model": model_name, "language": lang,
            "seconds": round(time.time() - t0, 1), "segments": segments}


def speech_stats(tr, duration, rms_db):
    words = [w for s in tr["segments"] for w in s["words"]]
    if not words:
        return {"words": 0}
    gaps = []
    for a, b in zip(words, words[1:]):
        g = b["start"] - a["end"]
        if g > 0.3:
            gaps.append({"after_word": a["w"], "start": a["end"], "end": b["start"], "dur": round(g, 2)})
    speech_time = sum(w["end"] - w["start"] for w in words)
    out = {
        "words": len(words),
        "first_word_at": words[0]["start"],
        "last_word_end": words[-1]["end"],
        "words_per_second": round(len(words) / max(words[-1]["end"] - words[0]["start"], 0.1), 2),
        "speech_coverage_pct": round(100 * speech_time / max(duration, 0.1), 1),
        "dead_air_gaps_over_0_3s": gaps,
        "low_confidence_words": [w for w in words if w["p"] < 0.5][:30],
    }
    # The quietest moments inside the speech span approximate the music/ambience bed
    # (Whisper pads word boundaries, so word gaps themselves are unreliable).
    if rms_db is not None:
        i0, i1 = int(words[0]["start"] / 0.05), min(int(words[-1]["end"] / 0.05), len(rms_db))
        span = rms_db[i0:i1]
        if len(span) > 10:
            floor, speech = float(np.percentile(span, 10)), float(np.percentile(span, 75))
            out["floor_during_speech_db"] = round(floor, 1)
            out["speech_level_db"] = round(speech, 1)
            out["bed_guess"] = ("continuous bed (music/ambience) under the voice" if floor > -38 else
                                "quiet bed, or music that ducks hard under speech" if floor > -50 else
                                "voice is essentially dry (no bed between phrases)")
    return out


def nearest_word(t, words, window=0.35):
    best = None
    for w in words:
        d = abs(w["start"] - t)
        if d <= window and (best is None or d < best[0]):
            best = (d, w["w"])
    return best[1] if best else None


# ---------------------------------------------------------------- timeline
def build_timeline(m, tr, extra=None):
    ev = list(extra or [])
    for c in m["cuts"]:
        ev.append((c["t"], "CUT", f"hard cut (score {c['score']})" +
                   (f" - on word '{c['near_word']}'" if c.get("near_word") else "")))
    for s in m["soft_shifts"]:
        ev.append((s["t"], "SHIFT", f"zoom/punch-in/graphic/motion (score {s['score']})" +
                   (f" - on word '{s['near_word']}'" if s.get("near_word") else "")))
    for h in m.get("audio", {}).get("transients", []):
        extra = " + cut" if any(abs(c["t"] - h["t"]) < 0.15 for c in m["cuts"]) else ""
        if h.get("likely_speech_onset"):
            extra += " (probably the voice resuming, not SFX)"
        ev.append((h["t"], "AUDIO", f"{h['kind']} (+{h['jump_db']} dB){extra}"))
    for s in m.get("audio", {}).get("silences", []):
        ev.append((s["start"], "SILENCE", f"{s['dur']} s below -40 dBFS"))
    for g in (m.get("speech") or {}).get("dead_air_gaps_over_0_3s", []):
        ev.append((g["start"], "GAP", f"{g['dur']} s pause in speech after '{g['after_word']}'"))
    for s in (tr or {}).get("segments", []):
        ev.append((s["start"], "SPEECH", f"[{s['start']:.2f}-{s['end']:.2f}] {s['text']}"))
    ev.sort(key=lambda e: (e[0], e[1] != "CUT"))
    lines = ["# Event timeline", "", f"Duration {m['probe']['duration']:.2f}s - "
             f"{len(m['cuts'])} cuts, {len(m['soft_shifts'])} soft shifts", "",
             "| t (s) | type | detail |", "|---|---|---|"]
    lines += [f"| {t:6.2f} | {k} | {d.replace('|', '/')} |" for t, k, d in ev]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--out")
    ap.add_argument("--model")
    ap.add_argument("--language")
    ap.add_argument("--no-transcribe", action="store_true")
    ap.add_argument("--interval", type=float, help="seconds between frames after the hook (default auto)")
    ap.add_argument("--platform", default="instagram", choices=list(SAFE_ZONES))
    ap.add_argument("--meta", help="meta.json from fetch.py, merged into the manifest")
    ap.add_argument("--no-layout", action="store_true", help="skip the text/face/graphic placement pass")
    a = ap.parse_args()

    sys.path.insert(0, str(Path(__file__).parent))
    from check_setup import load_config
    cfg = load_config()

    video = str(Path(a.video).expanduser().resolve())
    if not os.path.exists(video):
        sys.exit(f"video not found: {video}")
    out = Path(a.out or (Path.cwd() / "reverse-reel" / Path(video).stem)).expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)
    (out / "sheets").mkdir(exist_ok=True)

    p = probe(video)
    dur = p["duration"]
    log(f"{dur:.2f}s {p['width']}x{p['height']} @ {p['fps']} fps")
    interval = a.interval or max(0.5, round(dur / 120, 2))

    log("detecting cuts and shifts")
    cuts, shifts = detect_shifts(video, out)

    times = frame_times(dur, cuts, interval)
    paths = extract_frames(video, times, out / "frames", 540 if p["width"] <= p["height"] else 960)
    motion = motion_series(paths)

    cut_ts = [c["t"] for c in cuts]
    hook_items = [(t, paths[t]) for t in sorted(paths) if t <= HOOK_END + 1e-6]
    body_items = [(t, paths[t]) for t in sorted(paths) if t > HOOK_END + 1e-6]
    sheets = {"hook": contact_sheet(hook_items, 5, 216, out / "sheets" / "hook.jpg", cut_ts,
                                    "HOOK 0-3s (every 0.25s)")}
    per = 12
    body = []
    for i in range(0, len(body_items), per):
        chunk = body_items[i:i + per]
        body.append(contact_sheet(chunk, 6, 180, out / "sheets" / f"body_{i // per + 1:02d}.jpg", cut_ts,
                                  f"{chunk[0][0]:.1f}s - {chunk[-1][0]:.1f}s"))
    sheets["body"] = body
    sheets["safezones"] = safezone_sheet(paths, out / "sheets" / "safezones.jpg", a.platform)

    m = {"video": video, "output_dir": str(out), "platform": a.platform, "probe": p, "frame_interval_after_hook": interval,
         "cuts": cuts, "soft_shifts": shifts, "motion": motion, "sheets": sheets,
         "frames": {f"{t:.2f}": str(pth) for t, pth in sorted(paths.items())}}
    if a.meta and os.path.exists(a.meta):
        m["source_meta"] = json.loads(Path(a.meta).read_text())

    # Pacing metrics
    shots = len(cuts) + 1
    hook_motion = [x for x in motion if x["to"] <= 0.5 + 1e-6]
    m["pacing"] = {
        "shots": shots,
        "average_shot_length_s": round(dur / shots, 2),
        "cuts_per_10s": round(10 * len(cuts) / max(dur, 0.1), 2),
        "first_cut_at": cuts[0]["t"] if cuts else None,
        "first_visual_change_at": min([c["t"] for c in cuts] + [s["t"] for s in shifts], default=None),
        "first_cut_in_1_5_to_2_8s_window": bool(cuts and 1.5 <= cuts[0]["t"] <= 2.8),
        "motion_first_0_5s": round(max([x["diff"] for x in hook_motion], default=0), 2),
        "motion_scale_note": "mean pixel diff 0-255 between sampled frames; <2 static, 2-8 light, >8 strong",
        "shot_lengths": [round(b - a_, 2) for a_, b in zip([0] + cut_ts, cut_ts + [dur])],
    }

    tr, rms_db = None, None
    if p["has_audio"]:
        wav = out / "audio.wav"
        if extract_audio(video, wav):
            log("analysing audio")
            audio, rms_db = audio_analysis(load_wav(wav))
            m["audio"] = audio
            skip = a.no_transcribe or cfg.get("skip_transcription")
            if not skip:
                try:
                    tr = transcribe(wav, a.model or cfg.get("model") or "large-v3", a.language or cfg.get("language"))
                    (out / "transcript.json").write_text(json.dumps(tr, indent=2, ensure_ascii=False))
                    m["transcript"] = {"path": str(out / "transcript.json"), "backend": tr["backend"],
                                       "model": tr["model"], "language": tr["language"], "seconds": tr["seconds"],
                                       "text": " ".join(s["text"] for s in tr["segments"])}
                    m["speech"] = speech_stats(tr, dur, rms_db)
                except Exception as e:
                    m["transcript_error"] = f"{type(e).__name__}: {e}"
                    log(f"transcription failed: {m['transcript_error']}")
    else:
        m["audio"] = {"note": "video has no audio track"}

    words = [w for s in (tr or {}).get("segments", []) for w in s["words"]]
    for ev in cuts + shifts:
        w = nearest_word(ev["t"], words)
        if w:
            ev["near_word"] = w
    # A transient right where speech resumes after a pause is usually the voice, not an SFX.
    for h in m.get("audio", {}).get("transients", []):
        if h.get("quiet_before") and h["kind"].startswith("mid") and \
                any(-0.1 <= h["t"] - w["start"] <= 0.3 for w in words):
            h["likely_speech_onset"] = True

    layout_rows = []
    if not a.no_layout:
        try:
            from layout import analyse, timeline_rows
            placement, els, gfx = analyse(out, a.platform, m, tr)
            m["placement"] = placement
            layout_rows = timeline_rows(els, gfx)
            for k in ("map", "frames", "face_closeup"):
                if placement["sheets"].get(k):
                    sheets["placement_" + k] = placement["sheets"][k]
        except Exception as e:
            m["placement_error"] = f"{type(e).__name__}: {e}"
            log(f"layout pass failed: {m['placement_error']}")

    (out / "manifest.json").write_text(json.dumps(m, indent=2, ensure_ascii=False))
    (out / "timeline.md").write_text(build_timeline(m, tr, layout_rows))
    log(f"done -> {out}")
    print(json.dumps({"output_dir": str(out), "duration": dur, "cuts": len(cuts), "soft_shifts": len(shifts),
                      "frames": len(paths), "transcribed": tr is not None,
                      "sheets": [sheets["hook"]] + body + [sheets["safezones"]] +
                                [sheets[k] for k in ("placement_map", "placement_frames", "placement_face_closeup") if sheets.get(k)]},
                     indent=2))


if __name__ == "__main__":
    main()
