#!/usr/bin/env python3
"""reverse-reel layout pass: WHERE things sit on screen, measured.

For every sampled frame it finds text lines, faces and people (Apple Vision on
macOS; pytesseract + OpenCV as a fallback), then works out:
  - captions vs headlines vs callouts (by matching text against the transcript
    and by how long each text stays on screen), with exact boxes, line height
    and safe-zone collisions
  - face position and size (shot tightness, split-screen layouts) and where the
    captions sit relative to the face
  - graphic pop-ins / animated regions that are not text or the face, with the
    spoken word that triggered them
  - time-weighted placement heatmaps

All boxes are fractions of the full frame, origin top-left (x, y, w, h).
"y 62%" means 62% of the way down the frame.

Runs automatically from prepare.py. Standalone, on an existing output folder:
  layout.py OUTPUT_DIR [--platform instagram|tiktok|youtube]
Writes layout.json, sheets/placement_map.jpg, sheets/placement_frames.jpg and
adds a "placement" section to manifest.json (and TEXT/GFX rows to timeline.md).
"""
import difflib
import json
import math
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).resolve().parent
CACHE = Path.home() / ".cache" / "reverse-reel"
VISION_SRC = HERE / "vision_layout.swift"
VISION_BIN = CACHE / "vision_layout"

SAFE_ZONES = {  # (top, bottom, right-column) as fractions of a 9:16 frame
    "instagram": (0.11, 0.22, 0.12),
    "tiktok": (0.08, 0.25, 0.14),
    "youtube": (0.08, 0.20, 0.12),
}
RIGHT_COL_FROM = 0.45   # the like/comment/share column starts about here

OVERLAY_MIN_H = 0.024   # text lines shorter than this are UI/screen text inside the footage
HEAT_W, HEAT_H = 27, 48
KIND_COLOURS = {"caption": (255, 214, 0), "headline": (0, 210, 255), "callout": (255, 140, 0),
                "graphic": (255, 0, 200), "face": (60, 230, 90), "graphic_text": (170, 170, 170)}
NUMERIC = re.compile(r"^[\d\s.:,$%/+x-]+$")


def log(msg):
    print(f"[reverse-reel/layout] {msg}", file=sys.stderr, flush=True)


# ------------------------------------------------------------------ detectors
def vision_available():
    if sys.platform != "darwin":
        return False
    if VISION_BIN.exists() and VISION_BIN.stat().st_mtime >= VISION_SRC.stat().st_mtime:
        return True
    if not shutil.which("swiftc"):
        return False
    CACHE.mkdir(parents=True, exist_ok=True)
    log("compiling the Apple Vision helper (one time, ~15 s)")
    r = subprocess.run(["swiftc", "-O", str(VISION_SRC), "-o", str(VISION_BIN)], capture_output=True, text=True)
    if r.returncode != 0:
        log("could not compile vision helper: " + r.stderr.strip()[-300:])
        return False
    return True


def detect_vision(paths):
    lst = CACHE / "frames_list.txt"
    lst.write_text("\n".join(paths))
    r = subprocess.run([str(VISION_BIN), "--list", str(lst)], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip()[-300:])
    return json.loads(r.stdout)["frames"]


def detect_fallback(paths):
    """pytesseract lines + OpenCV Haar faces, whichever are installed."""
    try:
        import pytesseract
    except Exception:
        pytesseract = None
    try:
        import cv2
        casc = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    except Exception:
        cv2 = casc = None
    out = {}
    for p in paths:
        im = Image.open(p).convert("RGB")
        W, H = im.size
        rec = {"w": W, "h": H, "text": [], "faces": [], "people": []}
        if pytesseract:
            d = pytesseract.image_to_data(im, output_type=pytesseract.Output.DICT)
            lines = {}
            for i, word in enumerate(d["text"]):
                if word.strip() and float(d["conf"][i]) > 40:
                    k = (d["block_num"][i], d["par_num"][i], d["line_num"][i])
                    lines.setdefault(k, []).append(i)
            for idx in lines.values():
                x0 = min(d["left"][i] for i in idx); y0 = min(d["top"][i] for i in idx)
                x1 = max(d["left"][i] + d["width"][i] for i in idx)
                y1 = max(d["top"][i] + d["height"][i] for i in idx)
                rec["text"].append({"x": x0 / W, "y": y0 / H, "w": (x1 - x0) / W, "h": (y1 - y0) / H,
                                    "text": " ".join(d["text"][i] for i in idx), "conf": 0.5})
        if casc is not None:
            g = cv2.cvtColor(np.array(im), cv2.COLOR_RGB2GRAY)
            for (x, y, w, h) in casc.detectMultiScale(g, 1.1, 5, minSize=(int(W * 0.06),) * 2):
                rec["faces"].append({"x": x / W, "y": y / H, "w": w / W, "h": h / H, "conf": 0.5})
        out[p] = rec
    return out, ("pytesseract" if pytesseract else "none") + "+" + ("opencv-haar" if casc is not None else "none")


# ------------------------------------------------------------------ geometry helpers
def looks_numeric(s):
    s = s.strip()
    return bool(s) and bool(NUMERIC.match(s.replace("O", "0").replace("o", "0"))) and sum(c.isdigit() for c in s) >= 2


def norm_text(s):
    return re.sub(r"[^a-z0-9$%]+", " ", s.lower()).strip()


def spoken_match(toks, spoken_words):
    """Share of OCR tokens that were said nearby. Fuzzy, because stylised caption fonts
    OCR imperfectly ("COMPIFTELY", "AITOOLS")."""
    if not toks or not spoken_words:
        return 0.0
    joined = "".join(spoken_words)
    hit = 0
    for k in toks:
        if k in spoken_words or (len(k) >= 4 and k in joined) or \
                any(difflib.SequenceMatcher(None, k, w).ratio() >= 0.72 for w in spoken_words if abs(len(w) - len(k)) <= 3):
            hit += 1
    return hit / len(toks)


def tokens(s):
    return [t for t in norm_text(s).split() if t]


def cx(b):
    return b["x"] + b["w"] / 2


def cy(b):
    return b["y"] + b["h"] / 2


def union(bs):
    x0 = min(b["x"] for b in bs); y0 = min(b["y"] for b in bs)
    x1 = max(b["x"] + b["w"] for b in bs); y1 = max(b["y"] + b["h"] for b in bs)
    return {"x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0}


def r3(b):
    return {k: round(float(b[k]), 3) for k in ("x", "y", "w", "h")}


def pct(v):
    return f"{100 * v:.0f}%"


def zone_name(b):
    y = cy(b)
    v = "top" if y < 0.2 else "upper" if y < 0.4 else "middle" if y < 0.6 else "lower" if y < 0.8 else "bottom"
    x = cx(b)
    h = "left" if x < 0.38 else "right" if x > 0.62 else "center"
    return f"{v}-{h}"


def band(b):
    return f"y {pct(b['y'])}-{pct(b['y'] + b['h'])}, x {pct(b['x'])}-{pct(b['x'] + b['w'])}"


def safe_zone_hits(b, platform):
    top, bottom, right = SAFE_ZONES.get(platform, SAFE_ZONES["instagram"])
    hits = []
    if b["y"] < top - 0.005:
        hits.append(f"top bar ({pct(top - b['y'])} into it)")
    if b["y"] + b["h"] > 1 - bottom + 0.005:
        hits.append(f"bottom caption/username bar ({pct(b['y'] + b['h'] - (1 - bottom))} into it)")
    if b["x"] + b["w"] > 1 - right + 0.005 and b["y"] + b["h"] > RIGHT_COL_FROM and b["y"] < 1 - bottom:
        hits.append("right-side like/comment/share column")
    return hits


# ------------------------------------------------------------------ per-frame text blocks
def merge_lines(lines):
    """Group stacked text lines (multi-line captions, two-line headlines) into blocks."""
    lines = sorted(lines, key=lambda l: l["y"])
    blocks = []
    for l in lines:
        placed = False
        for bl in blocks:
            last = bl["lines"][-1]
            hr = max(l["h"], last["h"]) / max(min(l["h"], last["h"]), 1e-6)
            gap = l["y"] - (last["y"] + last["h"])
            overlap = min(l["x"] + l["w"], last["x"] + last["w"]) - max(l["x"], last["x"])
            if hr < 1.8 and -0.5 * last["h"] < gap < 0.9 * max(l["h"], last["h"]) and overlap > 0:
                bl["lines"].append(l)
                placed = True
                break
        if not placed:
            blocks.append({"lines": [l]})
    out = []
    for bl in blocks:
        box = union(bl["lines"])
        out.append({**box, "text": " / ".join(l["text"] for l in bl["lines"]),
                    "line_h": float(np.median([l["h"] for l in bl["lines"]])), "n_lines": len(bl["lines"])})
    return out


# ------------------------------------------------------------------ main analysis
def analyse(out_dir, platform="instagram", manifest=None, transcript=None):
    out_dir = Path(out_dir)
    m = manifest if manifest is not None else json.loads((out_dir / "manifest.json").read_text())
    if transcript is None and (out_dir / "transcript.json").exists():
        transcript = json.loads((out_dir / "transcript.json").read_text())
    words = [w for s in (transcript or {}).get("segments", []) for w in s.get("words", [])]
    dur = m["probe"]["duration"]
    frames = sorted((float(t), p) for t, p in m["frames"].items())
    times = [t for t, _ in frames]
    paths = [p for _, p in frames]
    cuts = [c["t"] for c in m.get("cuts", [])]

    cache = out_dir / "layout_raw.json"
    sig = [[p, os.path.getmtime(p)] for p in paths]
    raw = None
    if cache.exists():
        c = json.loads(cache.read_text())
        if c.get("sig") == sig:
            raw, detector = c["raw"], c["detector"]
            log("reusing cached detections (layout_raw.json)")
    if raw is None:
        if vision_available():
            log(f"Apple Vision: text + faces on {len(paths)} frames (about 0.4 s a frame)")
            raw = detect_vision(paths)
            detector = "apple-vision"
        else:
            log("Apple Vision unavailable; using fallback detectors")
            raw, detector = detect_fallback(paths)
        cache.write_text(json.dumps({"sig": sig, "detector": detector, "raw": raw}))

    # frame durations (time each sample stands for)
    spans = [(times[i + 1] if i + 1 < len(times) else dur) - times[i] for i in range(len(times))]

    per_frame = []
    for (t, p), span in zip(frames, spans):
        r = raw.get(p, {})
        lines = [l for l in r.get("text", []) if l.get("text", "").strip()]
        overlay = [l for l in lines if l["h"] >= OVERLAY_MIN_H]
        scene = [l for l in lines if l["h"] < OVERLAY_MIN_H]
        faces = sorted(r.get("faces", []), key=lambda f: -f["w"] * f["h"])
        per_frame.append({"t": t, "path": p, "span": span, "blocks": merge_lines(overlay),
                          "scene_text": scene, "faces": faces, "people": r.get("people", [])})

    # ---- track text blocks across frames into elements
    elements = []
    open_el = []
    for fi, f in enumerate(per_frame):
        still_open = []
        used = set()
        for el in open_el:
            best, bi = 0, None
            for i, b in enumerate(f["blocks"]):
                if i in used or abs(cy(b) - cy(el["box"])) > 0.06:
                    continue
                s = difflib.SequenceMatcher(None, norm_text(b["text"]), el["key"]).ratio()
                if s < 0.8 and abs(cy(b) - cy(el["box"])) < 0.02 and abs(cx(b) - cx(el["box"])) < 0.05 and \
                        looks_numeric(b["text"]) and looks_numeric(el["text"]):
                    s = 0.99   # a running timer / counter / price ticking: same element, changing digits
                if s > best:
                    best, bi = s, i
            if bi is not None and best >= 0.8:
                b = f["blocks"][bi]
                used.add(bi)
                el["boxes"].append(b)
                el["texts"].add(norm_text(b["text"]))
                el["fis"].append(fi)
                el["last"] = fi
                still_open.append(el)
            else:
                elements.append(el)
        for i, b in enumerate(f["blocks"]):
            if i not in used:
                still_open.append({"key": norm_text(b["text"]), "text": b["text"], "boxes": [b],
                                   "texts": {norm_text(b["text"])}, "fis": [fi], "first": fi, "last": fi, "box": b})
        open_el = still_open
    elements += open_el

    els = []
    for el in elements:
        if not el["key"]:
            continue
        t_in = per_frame[el["first"]]["t"]
        t_out = per_frame[el["last"]]["t"] + per_frame[el["last"]]["span"]
        box = {k: float(np.median([b[k] for b in el["boxes"]])) for k in ("x", "y", "w", "h")}
        line_h = float(np.median([b["line_h"] for b in el["boxes"]]))
        n_lines = int(round(np.median([b["n_lines"] for b in el["boxes"]])))
        text = max((b["text"] for b in el["boxes"]), key=len)
        toks = tokens(text)
        alnum = re.sub(r"[^a-z0-9]", "", "".join(toks))
        if len(alnum) < 2 and not alnum.isdigit():
            continue   # single letters are almost always logos or icons misread as text
        spoken = [t for w in words if t_in - 1.5 <= w["start"] <= t_out + 1.0 for t in tokens(w["w"])]
        match = spoken_match(toks, spoken) if words else None
        counter = looks_numeric(text) and len(el["texts"]) >= 3
        crowd = float(np.median([len(per_frame[i]["blocks"]) for i in el["fis"]]))
        els.append({"t_in": round(t_in, 2), "t_out": round(min(t_out, dur), 2), "text": text,
                    "box": box, "line_h": line_h, "n_lines": n_lines, "words": len(toks),
                    "spoken_match": None if match is None else round(match, 2),
                    "counter": counter, "crowd": crowd})

    # ---- classify: caption / headline / callout
    cap_band = None
    if not words:
        # No transcript: captions are the band where most short-lived text chunks sit.
        short = [cy(e["box"]) for e in els if e["t_out"] - e["t_in"] <= 2.5]
        if len(short) >= 4:
            bins = np.round(np.array(short) / 0.05)
            mode = float(np.bincount(bins.astype(int)).argmax()) * 0.05
            near = [y for y in short if abs(y - mode) <= 0.06]
            if len(near) >= 0.4 * len(short):
                cap_band = float(np.median(near))
    for e in els:
        d = e["t_out"] - e["t_in"]
        if e["spoken_match"] is not None:
            is_cap = e["spoken_match"] >= 0.6 and d <= 4.0
        else:
            is_cap = cap_band is not None and d <= 2.5 and abs(cy(e["box"]) - cap_band) <= 0.06
            if is_cap:
                e["classified_by"] = "position and rhythm (no transcript)"
        if e["counter"]:
            e["kind"] = "callout"   # running timer / counter
        elif is_cap:
            e["kind"] = "caption"
        elif e["crowd"] >= 5 and e["line_h"] < 0.05:
            e["kind"] = "graphic_text"   # one label among many inside a diagram, UI or slide
        elif cy(e["box"]) < 0.42 and e["line_h"] >= 0.03:
            e["kind"] = "headline"
        else:
            e["kind"] = "callout"
    # second pass: (a) short text sitting where the captions sit is a caption even if OCR mangled it;
    # (b) spoken text far above the caption band is a headline that restates the speech.
    caps = [e for e in els if e["kind"] == "caption"]
    if caps:
        band_y = float(np.median([cy(e["box"]) for e in caps]))
        for e in els:
            d = e["t_out"] - e["t_in"]
            if e["kind"] in ("headline", "callout") and not e["counter"] and d <= 2.0 and any(
                    abs(cy(c["box"]) - cy(e["box"])) <= 0.05 and abs(c["t_in"] - e["t_in"]) <= 3.0 and
                    max(c["line_h"], e["line_h"]) / min(c["line_h"], e["line_h"]) < 1.6 for c in caps):
                e["kind"] = "caption"
                e["classified_by"] = "position (OCR text did not match the transcript)"
            elif e["kind"] == "caption" and cy(e["box"]) < 0.42 and cy(e["box"]) < band_y - 0.15:
                e["kind"] = "headline"
                e["classified_by"] = "spoken, but far above the caption band"
    for e in els:
        d = e["t_out"] - e["t_in"]
        e["persistent"] = d >= 0.4 * dur
        e["on_screen_s"] = round(d, 2)
        e["zone"] = zone_name(e["box"])
        e["safe_zone_hits"] = safe_zone_hits(e["box"], platform)
        e["reading_rate_wps"] = round(e["words"] / d, 2) if d > 0 and e["kind"] != "caption" else None
        e["line_height_px_1920"] = round(e["line_h"] * 1920)
        e["box"] = r3(e["box"])
        e["line_h"] = round(e["line_h"], 3)
    els.sort(key=lambda e: e["t_in"])

    # ---- faces
    face_frames = [f for f in per_frame if f["faces"]]
    face_cov = sum(f["span"] for f in face_frames) / max(dur, 1e-6)
    face_summary = None
    if face_frames:
        prim = [f["faces"][0] for f in face_frames]
        fh = np.array([b["h"] for b in prim]); fcy = np.array([cy(b) for b in prim]); fcx = np.array([cx(b) for b in prim])

        def size_name(h):
            return ("extreme close-up" if h > 0.38 else "close-up" if h > 0.22 else "medium close-up" if h > 0.12
                    else "medium / wide" if h > 0.06 else "small (wide shot or picture-in-picture)")
        sizes = {}
        for f, b in zip(face_frames, prim):
            sizes[size_name(b["h"])] = sizes.get(size_name(b["h"]), 0) + f["span"]
        pos = {}
        for f, b in zip(face_frames, prim):
            k = "face in top half" if cy(b) < 0.42 else "face in bottom half" if cy(b) > 0.58 else "face centred"
            pos[k] = pos.get(k, 0) + f["span"]
        # caption relative to the face
        rel = {}
        for f in face_frames:
            fb = f["faces"][0]
            caps = [e for e in els if e["kind"] == "caption" and e["t_in"] <= f["t"] < e["t_out"]]
            for e in caps:
                b = e["box"]
                gap = b["y"] - (fb["y"] + fb["h"])   # caption top minus chin (face-box bottom)
                if -0.25 * fb["h"] <= gap <= 0.03:
                    k = "captions at the chin line"
                elif gap > 0.03:
                    k = "captions below the chin"
                elif b["y"] + b["h"] <= fb["y"]:
                    k = "captions above the head"
                else:
                    k = "captions over the face"
                rel.setdefault(k, []).append(b["y"] - (fb["y"] + fb["h"]))
        face_summary = {
            "on_screen_pct": round(100 * face_cov),
            "median_box": r3({"x": float(np.median([b["x"] for b in prim])), "y": float(np.median([b["y"] for b in prim])),
                              "w": float(np.median([b["w"] for b in prim])), "h": float(np.median(fh))}),
            "median_center_y_pct": round(100 * float(np.median(fcy))),
            "median_center_x_pct": round(100 * float(np.median(fcx))),
            "face_height_pct_range": [round(100 * float(fh.min())), round(100 * float(fh.max()))],
            "shot_size_share_pct": {k: round(100 * v / sum(sizes.values())) for k, v in
                                    sorted(sizes.items(), key=lambda kv: -kv[1])},
            "position_share_pct": {k: round(100 * v / sum(pos.values())) for k, v in
                                   sorted(pos.items(), key=lambda kv: -kv[1])},
            "caption_vs_face": {k: {"frames": len(v), "median_gap_below_chin_pct": round(100 * float(np.median(v)), 1)}
                                for k, v in rel.items()},
            "size_changes": [],
        }
        # punch-ins / punch-outs: face height jumps >= 25% between neighbouring face frames
        for a, b in zip(face_frames, face_frames[1:]):
            ha, hb = a["faces"][0]["h"], b["faces"][0]["h"]
            if b["t"] - a["t"] <= 1.1 and ha > 0 and abs(hb / ha - 1) >= 0.25:
                face_summary["size_changes"].append({
                    "t": round(b["t"], 2), "change": "punch-in" if hb > ha else "punch-out",
                    "face_h_from_to_pct": [round(100 * ha), round(100 * hb)],
                    "with_cut": any(a["t"] < c <= b["t"] for c in cuts)})

    # ---- graphic pop-ins and animated regions (not text, not the face)
    gfx = []
    try:
        import cv2
    except Exception:
        cv2 = None
    small = (108, 192)

    def gray(p):
        return np.asarray(Image.open(p).convert("L").resize(small), dtype=np.float32)

    def mask_for(f):
        mk = np.ones((small[1], small[0]), bool)
        for b in f["blocks"] + f["scene_text"]:
            x0 = int(max(0, b["x"] - 0.015) * small[0]); x1 = int(min(1, b["x"] + b["w"] + 0.015) * small[0]) + 1
            y0 = int(max(0, b["y"] - 0.01) * small[1]); y1 = int(min(1, b["y"] + b["h"] + 0.01) * small[1]) + 1
            mk[y0:y1, x0:x1] = False
        for b in f["faces"]:
            x0 = int(max(0, b["x"] - 0.5 * b["w"]) * small[0]); x1 = int(min(1, b["x"] + 1.5 * b["w"]) * small[0]) + 1
            y0 = int(max(0, b["y"] - 0.5 * b["h"]) * small[1]); y1 = int(min(1, b["y"] + 2.2 * b["h"]) * small[1]) + 1
            mk[y0:y1, x0:x1] = False
        for b in f["people"]:
            x0 = int(b["x"] * small[0]); x1 = int((b["x"] + b["w"]) * small[0]) + 1
            y0 = int(b["y"] * small[1]); y1 = int((b["y"] + b["h"]) * small[1]) + 1
            mk[y0:y1, x0:x1] = False
        return mk

    grays = [gray(f["path"]) for f in per_frame]
    for i in range(1, len(per_frame)):
        a, b = per_frame[i - 1], per_frame[i]
        if any(a["t"] < c <= b["t"] + 0.05 for c in cuts):
            continue
        mk = mask_for(a) & mask_for(b)
        diff = (np.abs(grays[i] - grays[i - 1]) > 28) & mk
        frac = diff.sum() / diff.size
        if frac < 0.006 or frac > 0.55:
            continue
        comps = []
        if cv2 is not None:
            dm = cv2.dilate(diff.astype(np.uint8), np.ones((5, 5), np.uint8))
            n, _, stats, _ = cv2.connectedComponentsWithStats(dm)
            for k in range(1, n):
                x, y, w, h, area = stats[k]
                if area >= 0.004 * diff.size:
                    comps.append({"x": x / small[0], "y": y / small[1], "w": w / small[0], "h": h / small[1]})
        else:
            ys, xs = np.nonzero(diff)
            comps.append({"x": xs.min() / small[0], "y": ys.min() / small[1],
                          "w": (xs.max() - xs.min() + 1) / small[0], "h": (ys.max() - ys.min() + 1) / small[1]})
        for c in comps:
            if c["w"] * c["h"] > 0.6:
                continue
            # does the region hold still afterwards (pop-in) or keep moving (animation / footage motion)?
            holds = None
            if i + 1 < len(per_frame) and not any(b["t"] < ct <= per_frame[i + 1]["t"] + 0.05 for ct in cuts):
                x0, x1 = int(c["x"] * small[0]), int((c["x"] + c["w"]) * small[0]) + 1
                y0, y1 = int(c["y"] * small[1]), int((c["y"] + c["h"]) * small[1]) + 1
                after = np.abs(grays[i + 1][y0:y1, x0:x1] - grays[i][y0:y1, x0:x1]).mean()
                holds = bool(after < 6)
            trig = None
            if words:
                near = [w for w in words if -0.6 <= w["start"] - b["t"] <= 0.15]
                if near:
                    trig = min(near, key=lambda w: abs(w["start"] - b["t"]))["w"].strip()
            gfx.append({"t": round(b["t"], 2), "from_t": round(a["t"], 2), "box": r3(c),
                        "area_pct": round(100 * c["w"] * c["h"], 1), "zone": zone_name(c),
                        "type": "pop-in (appears, then holds)" if holds else
                                "animated / moving region" if holds is False else "change",
                        "near_word": trig, "safe_zone_hits": safe_zone_hits(c, platform)})

    # ---- heatmaps (time-weighted occupancy, each kind normalised to its own max)
    heat = {k: np.zeros((HEAT_H, HEAT_W), np.float32) for k in KIND_COLOURS}

    def stamp(kind, b, wgt):
        x0 = int(b["x"] * HEAT_W); x1 = max(x0 + 1, int(math.ceil((b["x"] + b["w"]) * HEAT_W)))
        y0 = int(b["y"] * HEAT_H); y1 = max(y0 + 1, int(math.ceil((b["y"] + b["h"]) * HEAT_H)))
        heat[kind][max(0, y0):min(HEAT_H, y1), max(0, x0):min(HEAT_W, x1)] += wgt

    for e in els:
        stamp(e["kind"], e["box"], e["t_out"] - e["t_in"])
    for g in gfx:
        if g["type"].startswith("pop-in"):
            stamp("graphic", g["box"], 1.0)
    for f in face_frames:
        stamp("face", f["faces"][0], f["span"])
    heat_n = {k: (v / v.max()).round(3) if v.max() > 0 else v for k, v in heat.items()}

    # ---- summary
    def kind_summary(kind):
        es = [e for e in els if e["kind"] == kind]
        if not es:
            return None
        wts = np.array([e["t_out"] - e["t_in"] for e in es])
        top = np.array([e["box"]["y"] for e in es]); bot = np.array([e["box"]["y"] + e["box"]["h"] for e in es])
        centers = np.array([cy(e["box"]) for e in es]); xs = np.array([cx(e["box"]) for e in es])
        lh = np.array([e["line_h"] for e in es]); wd = np.array([e["box"]["w"] for e in es])

        def wq(v, q):
            o = np.argsort(v); c = np.cumsum(wts[o]) / wts.sum()
            return float(v[o][min(len(v) - 1, np.searchsorted(c, q))])
        ivs = sorted((e["t_in"], e["t_out"]) for e in es)
        covered, cur_s, cur_e = 0.0, None, None
        for s0, e0 in ivs:
            if cur_e is None or s0 > cur_e:
                covered += (cur_e - cur_s) if cur_e is not None else 0
                cur_s, cur_e = s0, e0
            else:
                cur_e = max(cur_e, e0)
        covered += (cur_e - cur_s) if cur_e is not None else 0
        cov = covered / max(dur, 1e-6)
        hits = {}
        for e in es:
            for h in e["safe_zone_hits"]:
                key = h.split(" (")[0]
                hits[key] = round(hits.get(key, 0) + (e["t_out"] - e["t_in"]), 2)
        return {
            "count": len(es),
            "on_screen_pct_of_runtime": round(100 * min(cov, 1.0)),
            "typical_band": f"y {pct(wq(top, 0.5))}-{pct(wq(bot, 0.5))}",
            "center_y_pct_median": round(100 * wq(centers, 0.5)),
            "center_y_pct_range_10_90": [round(100 * wq(centers, 0.1)), round(100 * wq(centers, 0.9))],
            "center_x_pct_median": round(100 * wq(xs, 0.5)),
            "alignment": "centred" if abs(wq(xs, 0.5) - 0.5) < 0.06 else ("left" if wq(xs, 0.5) < 0.5 else "right"),
            "line_height_pct_median": round(100 * wq(lh, 0.5), 1),
            "line_height_px_on_1080x1920": round(1920 * wq(lh, 0.5)),
            "width_pct_median": round(100 * wq(wd, 0.5)),
            "words_per_chunk_median": float(np.median([e["words"] for e in es])),
            "lines_per_block_median": float(np.median([e["n_lines"] for e in es])),
            "seconds_per_chunk_median": round(float(np.median(wts)), 2),
            "safe_zone_collisions_s": hits,
        }

    placement = {
        "detector": detector,
        "coordinates": "fractions of the full frame, origin top-left; y% = distance from the top",
        "platform_safe_zones": dict(zip(("top", "bottom", "right_column"), SAFE_ZONES.get(platform, SAFE_ZONES["instagram"]))),
        "captions": kind_summary("caption"),
        "headlines": kind_summary("headline"),
        "callouts": kind_summary("callout"),
        "persistent_text": [{"text": e["text"], "box": e["box"], "zone": e["zone"]} for e in els if e["persistent"]],
        "counters": [{"t_in": e["t_in"], "t_out": e["t_out"], "example": e["text"], "box": e["box"], "zone": e["zone"]}
                     for e in els if e["counter"]],
        "graphic_text_elements": sum(1 for e in els if e["kind"] == "graphic_text"),
        "face": face_summary,
        "graphics": {
            "events": len(gfx),
            "pop_ins": sum(1 for g in gfx if g["type"].startswith("pop-in")),
            "zone_share": {z: sum(1 for g in gfx if g["zone"] == z) for z in sorted({g["zone"] for g in gfx})},
            "pop_in_zone_share": {z: sum(1 for g in gfx if g["zone"] == z and g["type"].startswith("pop-in"))
                                  for z in sorted({g["zone"] for g in gfx if g["type"].startswith("pop-in")})},
        },
        "screen_text_frames_pct": round(100 * sum(f["span"] for f in per_frame if len(f["scene_text"]) >= 3) / max(dur, 1e-6)),
    }

    layout = {"placement": placement, "elements": els, "graphics": gfx,
              "frames": [{"t": f["t"], "blocks": [{**r3(b), "text": b["text"]} for b in f["blocks"]],
                          "faces": [r3(b) for b in f["faces"]], "people": [r3(b) for b in f["people"]],
                          "screen_text_lines": len(f["scene_text"])} for f in per_frame],
              "heatmaps": {"grid": [HEAT_W, HEAT_H], **{k: v.tolist() for k, v in heat_n.items()}}}
    sheets = out_dir / "sheets"
    sheets.mkdir(exist_ok=True)
    face_sheet = None
    if placement["face"] and m.get("video") and os.path.exists(m["video"]):
        log("measuring face exposure, noise, sharpness and light colour on full-resolution frames")
        q, face_sheet = face_quality(m["video"], face_frames, out_dir)
        if q:
            placement["face"]["quality"] = q
    (out_dir / "layout.json").write_text(json.dumps(layout, indent=1, ensure_ascii=False))

    placement["sheets"] = {
        "face_closeup": face_sheet,
        "map": placement_map(per_frame, els, gfx, face_frames, heat_n, placement, platform, sheets / "placement_map.jpg"),
        "frames": placement_frames(per_frame, els, gfx, sheets / "placement_frames.jpg"),
    }
    placement["layout_json"] = str(out_dir / "layout.json")
    return placement, els, gfx


# ------------------------------------------------------------------ face image quality (full resolution)
def _crete_blur(y):
    """Crete et al. (2007) no-reference blur: 0 = sharp ... 1 = fully blurred."""
    k = np.ones(9) / 9
    bv = np.apply_along_axis(lambda r: np.convolve(r, k, mode="same"), 0, y)
    bh = np.apply_along_axis(lambda r: np.convolve(r, k, mode="same"), 1, y)
    dfv, dfh = np.abs(np.diff(y, axis=0))[4:-4, 4:-4], np.abs(np.diff(y, axis=1))[4:-4, 4:-4]
    dbv, dbh = np.abs(np.diff(bv, axis=0))[4:-4, 4:-4], np.abs(np.diff(bh, axis=1))[4:-4, 4:-4]
    sv, sh = max(dfv.sum(), 1e-6), max(dfh.sum(), 1e-6)
    return max((sv - np.maximum(0, dfv - dbv).sum()) / sv, (sh - np.maximum(0, dfh - dbh).sum()) / sh)


def _focus_detail(gray):
    """How much fine detail a further blur destroys. Self-calibrating, so smooth skin doesn't read as
    out of focus: an in-focus face loses ~0.15-0.2; footage that is already soft loses < 0.05."""
    a = np.asarray(gray, np.float64)
    b = np.asarray(gray.filter(ImageFilter.GaussianBlur(2)), np.float64)
    return float(_crete_blur(b) - _crete_blur(a))


def face_quality(video, face_frames, out_dir, n=6):
    """Measure how the face actually looks, on FULL-RESOLUTION frames pulled from the source.

    Contact-sheet thumbnails are small and recompressed: they make clean footage look soft or
    grainy and shift colours. Every lighting / exposure / sharpness / colour statement in a report
    must come from these numbers and from sheets/face_closeup.jpg, never from thumbnails.

    Deliberately skin-tone neutral: exposure is judged by clipping and crushed shadows, not by
    how bright the skin is; colour cast is read from the scene AROUND the face (the light), never
    from the skin itself.
    """
    if not face_frames or not shutil.which("ffmpeg"):
        return None, None
    picks = [face_frames[int(i * (len(face_frames) - 1) / max(n - 1, 1))] for i in range(min(n, len(face_frames)))]
    picks = list({id(f): f for f in picks}.values())
    tmp = out_dir / "face_full"
    tmp.mkdir(exist_ok=True)
    samples, tiles = [], []
    for f in picks:
        dest = tmp / f"t_{f['t']:06.2f}.png"
        if not dest.exists():
            subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{f['t']:.3f}", "-i", video,
                            "-frames:v", "1", str(dest)], capture_output=True)
        if not dest.exists():
            continue
        im = Image.open(dest).convert("RGB")
        W, H = im.size
        b = f["faces"][0]
        box = (int(b["x"] * W), int(b["y"] * H), int((b["x"] + b["w"]) * W), int((b["y"] + b["h"]) * H))
        if box[2] - box[0] < 16 or box[3] - box[1] < 16:
            continue
        face = im.crop(box)
        rgb = np.asarray(face, np.float32)
        y = rgb @ np.array([0.299, 0.587, 0.114], np.float32)
        gray = Image.fromarray(y.clip(0, 255).astype(np.uint8))
        noise = float((y - np.asarray(gray.filter(ImageFilter.GaussianBlur(1.5)), np.float32)).std())
        half = y.shape[1] // 2
        lr = (y[:, :half].mean() + 1) / (y[:, half:].mean() + 1)
        # scene light colour: a ring of footage beside the face (same light, not skin)
        fx0, fy0, fx1, fy1 = box
        fw = fx1 - fx0
        ring = []
        for x0, x1 in ((max(0, fx0 - fw), max(0, fx0 - fw // 6)), (min(W, fx1 + fw // 6), min(W, fx1 + fw))):
            if x1 - x0 > 8:
                ring.append(np.asarray(im.crop((x0, fy0, x1, fy1)), np.float32).reshape(-1, 3))
        cast = None
        if ring:
            r = np.concatenate(ring)
            r = r[(r.mean(1) > 25) & (r.mean(1) < 245)]   # ignore black bars / blown areas
            if len(r) > 100:
                rb = float(r[:, 0].mean() / max(r[:, 2].mean(), 1))
                cast = round(rb, 2)
        samples.append({
            "t": f["t"], "face_px": [box[2] - box[0], box[3] - box[1]],
            "crushed_shadows_pct": round(100 * float((y <= 16).mean()), 1),
            "clipped_highlights_pct": round(100 * float((y >= 250).mean()), 1),
            "luma_p5_p50_p95": [round(float(np.percentile(y, q))) for q in (5, 50, 95)],
            "noise_std": round(noise, 2),
            "focus_detail": round(_focus_detail(gray), 3) if min(gray.size) >= 120 else None,
            "left_right_ratio": round(float(lr), 2),
            "scene_light_r_over_b": cast,
        })
        # close-up tile: face plus chest and hands, at full resolution, so held objects are identifiable
        cx0 = max(0, int(fx0 - 0.9 * fw)); cx1 = min(W, int(fx1 + 0.9 * fw))
        cy0 = max(0, int(fy0 - 0.4 * (fy1 - fy0))); cy1 = min(H, int(fy1 + 2.6 * (fy1 - fy0)))
        tile = im.crop((cx0, cy0, cx1, cy1))
        tile = tile.resize((360, int(360 * tile.height / tile.width)))
        tiles.append((f["t"], tile))
    if not samples:
        return None, None

    def med(k):
        return float(np.median([x[k] for x in samples if x[k] is not None])) if any(x[k] is not None for x in samples) else None
    crushed, clipped, noise, sharp, lr, cast = (med("crushed_shadows_pct"), med("clipped_highlights_pct"),
                                                med("noise_std"), med("focus_detail"), med("left_right_ratio"),
                                                med("scene_light_r_over_b"))
    verdict = {
        "exposure": ("parts of the face lost in shadow" if crushed > 15 else
                     "highlights blown out on the face" if clipped > 5 else
                     "fine: no meaningful clipped highlights or crushed shadows"),
        "noise": "clean" if noise < 2.5 else "slight grain" if noise < 5 else "visibly grainy",
        "focus": ("face too small in frame to judge focus" if sharp is None else
                  "in focus" if sharp >= 0.10 else "slightly soft" if sharp >= 0.05 else "soft / out of focus"),
        "light_direction": ("strong side light (one half of the face much darker)" if lr > 1.6 or lr < 1 / 1.6 else
                            "mild side light" if lr > 1.25 or lr < 1 / 1.25 else "even across the face"),
        "scene_light_colour": (None if cast is None else
                               "warm (lamp / tungsten)" if cast > 1.35 else
                               "cool (daylight / blue LED)" if cast < 0.85 else "neutral"),
    }
    q = {
        "measured_on": f"{len(samples)} full-resolution frames from the source video (not thumbnails)",
        "verdict": verdict,
        "medians": {"crushed_shadows_pct": crushed, "clipped_highlights_pct": clipped, "noise_std": noise,
                    "focus_detail": sharp, "left_right_ratio": lr, "scene_light_r_over_b": cast},
        "samples": samples,
        "rules": ("Quote these verdicts for lighting, grain, focus and colour; do not judge them from contact sheets. "
                  "Skin brightness and skin colour are not exposure or lighting problems and are never commented on. "
                  "scene_light_colour describes the light in the room (read beside the face), not the person."),
    }
    sheet = None
    if tiles:
        th = max(t.height for _, t in tiles)
        cols = min(3, len(tiles))
        rows = math.ceil(len(tiles) / cols)
        sheet_im = Image.new("RGB", (cols * 360, rows * (th + 28)), (16, 16, 16))
        d = ImageDraw.Draw(sheet_im)
        for i, (t, tile) in enumerate(tiles):
            x, y0 = (i % cols) * 360, (i // cols) * (th + 28)
            d.text((x + 6, y0 + 5), f"{t:.2f}s  full resolution", fill=(255, 255, 255), font=_font(16))
            sheet_im.paste(tile, (x, y0 + 28))
        sheet = out_dir / "sheets" / "face_closeup.jpg"
        sheet_im.save(sheet, quality=92)
        sheet = str(sheet)
    return q, sheet


# ------------------------------------------------------------------ drawing
def _font(size):
    for f in ["/System/Library/Fonts/Supplemental/Arial Bold.ttf", "/System/Library/Fonts/Helvetica.ttc",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]:
        if os.path.exists(f):
            try:
                return ImageFont.truetype(f, size)
            except Exception:
                pass
    return ImageFont.load_default()


def draw_ruler(d, W, H, x_off=0, every=0.1, label=True, colour=(255, 255, 255, 70)):
    f = _font(13)
    for i in range(1, int(1 / every)):
        y = int(H * i * every)
        d.line([(x_off, y), (x_off + W, y)], fill=colour, width=1)
        if label:
            d.text((x_off + 3, y - 15), f"{int(round(i * every * 100))}%", fill=(255, 255, 255, 220), font=f)
    for i in range(1, 4):
        x = x_off + int(W * i / 4)
        d.line([(x, 0), (x, H)], fill=(255, 255, 255, 35), width=1)


def shade_safe(d, W, H, platform, x_off=0):
    top, bottom, right = SAFE_ZONES.get(platform, SAFE_ZONES["instagram"])
    col = (255, 40, 60, 255)
    for y0, y1, x0, x1 in [(0, top, 0, 1), (1 - bottom, 1, 0, 1), (RIGHT_COL_FROM, 1 - bottom, 1 - right, 1)]:
        d.rectangle([x_off + int(x0 * W), int(y0 * H), x_off + int(x1 * W) - 1, int(y1 * H)], outline=col, width=2)


def heat_layer(grid, colour, W, H):
    g = np.array(grid, np.float32)
    a = (np.clip(g, 0, 1) ** 0.6 * 170).astype(np.uint8)
    rgba = np.zeros((g.shape[0], g.shape[1], 4), np.uint8)
    rgba[..., 0], rgba[..., 1], rgba[..., 2] = colour
    rgba[..., 3] = a
    return Image.fromarray(rgba, "RGBA").resize((W, H), Image.BILINEAR)


def placement_map(per_frame, els, gfx, face_frames, heat_n, placement, platform, dest):
    """Left: time-weighted heat of where each kind of element sits, on a dimmed frame, with % ruler and UI zones.
    Right: the numbers."""
    rep = per_frame[len(per_frame) // 2]["path"]
    base = Image.open(rep).convert("RGB")
    W, H = base.size
    base = Image.eval(base, lambda v: int(v * 0.3)).convert("RGBA")
    for kind in ["face", "graphic", "callout", "headline", "caption"]:
        base = Image.alpha_composite(base, heat_layer(heat_n[kind], KIND_COLOURS[kind], W, H))
    d = ImageDraw.Draw(base)
    draw_ruler(d, W, H)
    shade_safe(d, W, H, platform)
    panel_w = 560
    sheet = Image.new("RGB", (W + panel_w, H), (16, 16, 16))
    sheet.paste(base.convert("RGB"), (0, 0))
    d = ImageDraw.Draw(sheet)
    f, fb = _font(16), _font(20)
    y = 14
    d.text((W + 16, y), "WHERE THINGS SIT (time-weighted)", fill=(255, 255, 255), font=fb); y += 34
    d.text((W + 16, y), f"red outlines = {platform} UI zones", fill=(255, 90, 100), font=f); y += 30

    def block(title, colour, lines):
        nonlocal y
        d.rectangle([W + 16, y + 3, W + 30, y + 17], fill=colour)
        d.text((W + 38, y), title, fill=colour, font=fb); y += 26
        for ln in lines:
            d.text((W + 38, y), ln, fill=(230, 230, 230), font=f); y += 21
        y += 10

    for kind, key in [("caption", "captions"), ("headline", "headlines"), ("callout", "callouts")]:
        s = placement.get(key)
        if s:
            hits = ", ".join(f"{k} {v}s" for k, v in s["safe_zone_collisions_s"].items()) or "none"
            block(f"{key.upper()} ({s['on_screen_pct_of_runtime']}% of runtime)", KIND_COLOURS[kind], [
                f"band {s['typical_band']} · centre y {s['center_y_pct_median']}%",
                f"(10-90%: {s['center_y_pct_range_10_90'][0]}-{s['center_y_pct_range_10_90'][1]}%) · {s['alignment']}",
                f"line height {s['line_height_pct_median']}% (~{s['line_height_px_on_1080x1920']} px @1920)",
                f"width {s['width_pct_median']}% · {s['words_per_chunk_median']:g} words/chunk",
                f"UI collisions: {hits}"])
    fs = placement.get("face")
    if fs:
        sz = next(iter(fs["shot_size_share_pct"]), "")
        ps = next(iter(fs["position_share_pct"]), "")
        rel = ", ".join(f"{k} ({v['frames']})" for k, v in fs["caption_vs_face"].items()) or "n/a"
        block(f"FACE ({fs['on_screen_pct']}% of runtime)", KIND_COLOURS["face"], [
            f"centre y {fs['median_center_y_pct']}%, x {fs['median_center_x_pct']}% · {ps}",
            f"mostly {sz} (face {fs['face_height_pct_range'][0]}-{fs['face_height_pct_range'][1]}% tall)",
            f"{rel}"[:60]])
    else:
        block("FACE", KIND_COLOURS["face"], ["no face detected (faceless / screen-led)"])
    gs = placement["graphics"]
    zs = sorted(gs["pop_in_zone_share"].items(), key=lambda kv: -kv[1])[:3]
    block(f"GRAPHICS ({gs['events']} changes, {gs['pop_ins']} pop-ins)", KIND_COLOURS["graphic"],
          ["pop-ins mostly in: " + (", ".join(f"{z} ({n})" for z, n in zs) or "none")])
    sheet.save(dest, quality=88)
    return str(dest)


def placement_frames(per_frame, els, gfx, dest, n=12):
    """Key frames with a 10% grid and every detected box labelled, for checking the numbers by eye."""
    picks = []
    for e in els:
        if e["kind"] != "caption":
            picks.append((e["t_in"], f"{e['kind']}"))
    for g in gfx:
        if g["type"].startswith("pop-in"):
            picks.append((g["t"], "graphic"))
    cap = [e for e in els if e["kind"] == "caption"]
    if cap:
        picks.append((cap[len(cap) // 2]["t_in"], "caption"))
    picks.append((per_frame[0]["t"], "first frame"))
    picks = sorted(set(picks))
    if len(picks) > n:
        step = len(picks) / n
        picks = [picks[int(i * step)] for i in range(n)]
    by_t = {round(f["t"], 2): f for f in per_frame}
    tiles = []
    for t, why in picks:
        f = by_t.get(round(t, 2)) or min(per_frame, key=lambda fr: abs(fr["t"] - t))
        im = Image.open(f["path"]).convert("RGBA")
        W, H = im.size
        ov = Image.new("RGBA", im.size, (0, 0, 0, 0))
        d = ImageDraw.Draw(ov)
        draw_ruler(d, W, H, label=True, colour=(255, 255, 255, 90))
        fl = _font(15)
        for e in els:
            if e["t_in"] <= f["t"] < e["t_out"]:
                b, c = e["box"], KIND_COLOURS[e["kind"]]
                d.rectangle([b["x"] * W, b["y"] * H, (b["x"] + b["w"]) * W, (b["y"] + b["h"]) * H], outline=c + (255,), width=3)
                d.text((b["x"] * W + 2, max(0, b["y"] * H - 17)), f"{e['kind']} y{pct(b['y'])}", fill=c + (255,), font=fl)
        for g in gfx:
            if abs(g["t"] - f["t"]) < 0.01:
                b = g["box"]
                d.rectangle([b["x"] * W, b["y"] * H, (b["x"] + b["w"]) * W, (b["y"] + b["h"]) * H],
                            outline=KIND_COLOURS["graphic"] + (255,), width=3)
        for b in f["faces"][:1]:
            d.rectangle([b["x"] * W, b["y"] * H, (b["x"] + b["w"]) * W, (b["y"] + b["h"]) * H],
                        outline=KIND_COLOURS["face"] + (255,), width=3)
        tile = Image.alpha_composite(im, ov).convert("RGB")
        dd = ImageDraw.Draw(tile)
        dd.rectangle([0, H - 30, W, H], fill=(0, 0, 0))
        dd.text((6, H - 26), f"{f['t']:.2f}s  {why}", fill=(255, 255, 255), font=_font(20))
        tiles.append(tile)
    if not tiles:
        return None
    tw = 270
    th = int(tw * tiles[0].height / tiles[0].width)
    cols = 4
    rows = math.ceil(len(tiles) / cols)
    sheet = Image.new("RGB", (cols * tw, rows * th), (0, 0, 0))
    for i, tile in enumerate(tiles):
        sheet.paste(tile.resize((tw, th)), ((i % cols) * tw, (i // cols) * th))
    sheet.save(dest, quality=86)
    return str(dest)


# ------------------------------------------------------------------ timeline rows
def timeline_rows(els, gfx):
    rows = []
    for e in els:
        if e["kind"] in ("caption", "graphic_text"):
            continue
        hits = f" - UI collision: {', '.join(e['safe_zone_hits'])}" if e["safe_zone_hits"] else ""
        rows.append((e["t_in"], "TEXT", f"{'counter/timer' if e['counter'] else e['kind']} \"{e['text'][:70]}\" {band(e['box'])} ({e['zone']}), "
                     f"line h {pct(e['line_h'])}, on {e['on_screen_s']}s{hits}"))
    for g in gfx:
        if g["type"].startswith("pop-in") or g["area_pct"] >= 3:
            rows.append((g["t"], "GFX", f"{g['type']} {band(g['box'])} ({g['zone']}, {g['area_pct']}% of frame)" +
                         (f" - on word '{g['near_word']}'" if g.get("near_word") else "")))
    return rows


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("output_dir")
    ap.add_argument("--platform", default=None, choices=list(SAFE_ZONES))
    a = ap.parse_args()
    out = Path(a.output_dir).expanduser().resolve()
    m = json.loads((out / "manifest.json").read_text())
    platform = a.platform or (m.get("source_meta") or {}).get("platform") or m.get("platform") or "instagram"
    if platform not in SAFE_ZONES:
        platform = "instagram"
    placement, els, gfx = analyse(out, platform, m)
    m["placement"] = placement
    m["platform"] = platform
    (out / "manifest.json").write_text(json.dumps(m, indent=2, ensure_ascii=False))
    sys.path.insert(0, str(HERE))
    from prepare import build_timeline
    tr = json.loads((out / "transcript.json").read_text()) if (out / "transcript.json").exists() else None
    (out / "timeline.md").write_text(build_timeline(m, tr, timeline_rows(els, gfx)))
    print(json.dumps({k: placement[k] for k in ("detector", "captions", "headlines", "face", "graphics", "sheets")},
                     indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
