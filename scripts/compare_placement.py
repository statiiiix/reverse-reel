#!/usr/bin/env python3
"""reverse-reel: compare WHERE several videos put their captions, headlines,
callouts, graphics and face, and draw the consensus layout.

Usage:
  compare_placement.py DIR [DIR ...] [--out DIR] [--platform instagram|tiktok|youtube]

Each DIR is a prepare.py output folder (layout.json is created if missing).
Writes placement_comparison.md and placement_comparison.jpg to --out
(default: the parent of the first DIR).
"""
import argparse
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from layout import KIND_COLOURS, SAFE_ZONES, RIGHT_COL_FROM, _font, draw_ruler, heat_layer  # noqa: E402

PANEL_W, PANEL_H = 300, 533


def load(d, platform):
    d = Path(d).expanduser().resolve()
    if not (d / "layout.json").exists():
        subprocess.run([sys.executable, str(HERE / "layout.py"), str(d), "--platform", platform],
                       check=True, stdout=subprocess.DEVNULL)
    L = json.loads((d / "layout.json").read_text())
    m = json.loads((d / "manifest.json").read_text())
    meta = m.get("source_meta") or {}
    name = meta.get("channel") or meta.get("uploader") or d.name
    return {"dir": d, "name": name, "L": L, "P": L["placement"], "dur": m["probe"]["duration"],
            "likes": meta.get("like_count"), "views": meta.get("view_count")}


def med(xs):
    xs = [x for x in xs if x is not None]
    return float(np.median(xs)) if xs else None


def rng(xs):
    xs = [x for x in xs if x is not None]
    return (min(xs), max(xs)) if xs else (None, None)


def dominant(d):
    return max(d.items(), key=lambda kv: kv[1])[0] if d else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dirs", nargs="+")
    ap.add_argument("--out")
    ap.add_argument("--platform", default="instagram", choices=list(SAFE_ZONES))
    a = ap.parse_args()
    vids = [load(d, a.platform) for d in a.dirs]
    out = Path(a.out).expanduser().resolve() if a.out else vids[0]["dir"].parent
    out.mkdir(parents=True, exist_ok=True)
    n = len(vids)

    # ---------------------------------------------------------------- table
    rows = []
    for v in vids:
        P = v["P"]
        c, h, f, g = P.get("captions"), P.get("headlines"), P.get("face"), P.get("graphics") or {}
        rel = dominant({k: x["frames"] for k, x in (f or {}).get("caption_vs_face", {}).items()}) if f else None
        rows.append([
            v["name"],
            f"{c['center_y_pct_median']}% ({c['center_y_pct_range_10_90'][0]}-{c['center_y_pct_range_10_90'][1]})" if c else "none",
            f"{c['line_height_px_on_1080x1920']} px · {c['width_pct_median']}% wide · {c['words_per_chunk_median']:g} w" if c else "",
            f"{h['typical_band']} · {h['line_height_px_on_1080x1920']} px · {h['on_screen_pct_of_runtime']}% of time" if h else "none",
            (f"y {f['median_center_y_pct']}% · {dominant(f['shot_size_share_pct'])} · {f['on_screen_pct']}% of time"
             if f else "no face"),
            rel or "",
            ", ".join(z for z, _ in sorted(g.get("pop_in_zone_share", {}).items(), key=lambda kv: -kv[1])[:2]) or "",
            ", ".join(f"{k.split(' ')[0]} {s}s" for k, s in (c or {}).get("safe_zone_collisions_s", {}).items()) or "clear",
        ])
    hdr = ["Creator", "Caption centre y (10-90%)", "Caption size", "Headline", "Face", "Captions vs face",
           "Pop-ins mostly", "Caption UI collisions"]
    md = ["# Placement comparison", "",
          f"{n} videos. All positions are % of the frame, measured from the top-left "
          "(y 60% = 60% of the way down). Sizes are text-line heights on a 1080×1920 canvas.", "",
          "| " + " | ".join(hdr) + " |", "|" + "---|" * len(hdr)]
    md += ["| " + " | ".join(str(x).replace("|", "/") for x in r) + " |" for r in rows]

    # ---------------------------------------------------------------- consensus
    caps = [v["P"]["captions"] for v in vids if v["P"].get("captions")]
    heads = [v["P"]["headlines"] for v in vids if v["P"].get("headlines")]
    faces = [v["P"]["face"] for v in vids if v["P"].get("face") and v["P"]["face"]["on_screen_pct"] >= 15]
    top, bottom, right = SAFE_ZONES[a.platform]
    md += ["", "## Consensus", ""]
    cons = {}
    if caps:
        cy = [c["center_y_pct_median"] for c in caps]
        cons["caption_y"] = med(cy)
        cons["caption_px"] = med([c["line_height_px_on_1080x1920"] for c in caps])
        cons["caption_w"] = med([c["width_pct_median"] for c in caps])
        centred = sum(1 for c in caps if c["alignment"] == "centred")
        bands = Counter("top third (y<33%)" if y < 33 else "middle (33-60%)" if y < 60 else
                        f"lower third, above the UI (60-{100 - bottom * 100:.0f}%)" if y <= 100 - bottom * 100 else
                        "inside the bottom UI bar" for y in cy)
        clear = sum(1 for c in caps if not c["safe_zone_collisions_s"])
        md.append(f"- **Captions** ({len(caps)}/{n} videos): centre at **y {cons['caption_y']:.0f}%** "
                  f"(range {min(cy)}-{max(cy)}%), line height **~{cons['caption_px']:.0f} px** at 1920 tall, "
                  f"about {cons['caption_w']:.0f}% of the width, "
                  f"{med([c['words_per_chunk_median'] for c in caps]):g} words on screen at a time. "
                  f"{centred}/{len(caps)} centred. {clear}/{len(caps)} never touch the {a.platform} UI zones. "
                  f"Where they sit: {', '.join(f'{k} {c}/{len(caps)}' for k, c in bands.most_common())}; "
                  f"per video: {', '.join(f'{v}%' for v in sorted(cy))}.")
    if heads:
        hy = [hh["center_y_pct_median"] for hh in heads]
        cons["headline_y"] = med(hy)
        cons["headline_px"] = med([hh["line_height_px_on_1080x1920"] for hh in heads])
        md.append(f"- **Headlines / titles** ({len(heads)}/{n}): centre at **y {cons['headline_y']:.0f}%** "
                  f"(range {min(hy)}-{max(hy)}%), line height **~{cons['headline_px']:.0f} px**, i.e. "
                  f"{cons['headline_px'] / max(cons.get('caption_px') or 1, 1):.1f}× the caption size. "
                  f"Top UI bar ends at y {top * 100:.0f}%.")
    if faces:
        fy = [ff["median_center_y_pct"] for ff in faces]
        cons["face_y"] = med(fy)
        cons["face_box"] = {k: med([ff["median_box"][k] for ff in faces]) for k in ("x", "y", "w", "h")}
        pos = Counter(dominant(ff["position_share_pct"]) for ff in faces)
        size = Counter(dominant(ff["shot_size_share_pct"]) for ff in faces)
        rel = Counter(dominant({k: x["frames"] for k, x in ff["caption_vs_face"].items()}) for ff in faces
                      if ff["caption_vs_face"])
        md.append(f"- **Face** ({len(faces)}/{n} show a face ≥15% of the time): centre at **y {cons['face_y']:.0f}%** "
                  f"(range {min(fy)}-{max(fy)}%); mostly {', '.join(f'{k} ({c})' for k, c in pos.most_common())}; "
                  f"shot size {', '.join(f'{k} ({c})' for k, c in size.most_common())}; "
                  f"captions: {', '.join(f'{k} ({c})' for k, c in rel.most_common()) or 'n/a'}.")
    else:
        md.append(f"- **Face**: none of the {n} videos keep a face on screen ≥15% of the time.")
    gz = Counter()
    for v in vids:
        for z, k in (v["P"].get("graphics") or {}).get("pop_in_zone_share", {}).items():
            gz[z] += k
    if gz:
        tot = sum(gz.values())
        md.append("- **Graphics / pop-ins**: " + ", ".join(f"{z} {100 * k / tot:.0f}%" for z, k in gz.most_common(4)) +
                  " of all detected pop-ins (new non-text elements that appear and hold).")
    md += ["", "Numbers come from on-device OCR and face detection on sampled frames; stylised fonts can be misread "
           "and text that is part of the footage (a word in a screen recording) can be counted as an overlay. "
           "Check `sheets/placement_frames.jpg` in each folder before quoting an exact figure.", ""]

    # ---------------------------------------------------------------- picture
    kinds = ["caption", "headline", "callout", "graphic", "face"]
    titles = {"caption": "CAPTIONS", "headline": "HEADLINES", "callout": "CALLOUTS", "graphic": "GRAPHICS",
              "face": "FACE"}
    head_h = 40
    sheet = Image.new("RGB", (PANEL_W * (len(kinds) + 1), PANEL_H + head_h), (14, 14, 14))
    d = ImageDraw.Draw(sheet)
    for i, k in enumerate(kinds):
        grids = [np.array(v["L"]["heatmaps"][k], np.float32) for v in vids if np.array(v["L"]["heatmaps"][k]).max() > 0]
        panel = Image.new("RGBA", (PANEL_W, PANEL_H), (28, 28, 28, 255))
        if grids:
            mean = np.mean(grids, axis=0)
            panel = Image.alpha_composite(panel, heat_layer(mean / mean.max(), KIND_COLOURS[k], PANEL_W, PANEL_H))
        pd = ImageDraw.Draw(panel)
        draw_ruler(pd, PANEL_W, PANEL_H)
        for y0, y1, x0, x1 in [(0, top, 0, 1), (1 - bottom, 1, 0, 1), (RIGHT_COL_FROM, 1 - bottom, 1 - right, 1)]:
            pd.rectangle([int(x0 * PANEL_W), int(y0 * PANEL_H), int(x1 * PANEL_W) - 1, int(y1 * PANEL_H)],
                         outline=(255, 40, 60, 255), width=2)
        sheet.paste(panel.convert("RGB"), (i * PANEL_W, head_h))
        d.text((i * PANEL_W + 8, 10), f"{titles[k]} ({len(grids)}/{n})", fill=KIND_COLOURS[k], font=_font(18))

    # blueprint panel: every video's caption and headline band, plus the median face box
    bx = len(kinds) * PANEL_W
    bp = Image.new("RGBA", (PANEL_W, PANEL_H), (36, 36, 36, 255))
    zl = Image.new("RGBA", bp.size, (0, 0, 0, 0))
    zd = ImageDraw.Draw(zl)
    for y0, y1, x0, x1 in [(0, top, 0, 1), (1 - bottom, 1, 0, 1), (RIGHT_COL_FROM, 1 - bottom, 1 - right, 1)]:
        zd.rectangle([int(x0 * PANEL_W), int(y0 * PANEL_H), int(x1 * PANEL_W) - 1, int(y1 * PANEL_H)],
                     fill=(255, 40, 60, 50), outline=(255, 40, 60, 255), width=2)
    if cons.get("face_box"):
        b = cons["face_box"]
        zd.rectangle([b["x"] * PANEL_W, b["y"] * PANEL_H, (b["x"] + b["w"]) * PANEL_W, (b["y"] + b["h"]) * PANEL_H],
                     fill=KIND_COLOURS["face"] + (40,), outline=KIND_COLOURS["face"] + (255,), width=2)
    fl = _font(12)
    used = []

    def free_y(y):
        while any(abs(y - u) < 13 for u in used):
            y += 13
        used.append(y)
        return y
    for v in vids:
        for key, kind in (("headlines", "headline"), ("captions", "caption")):
            c = v["P"].get(key)
            if not c:
                continue
            yc = c["center_y_pct_median"] / 100 * PANEL_H
            hh = max(3, c["line_height_px_on_1080x1920"] / 1920 * PANEL_H)
            w = c["width_pct_median"] / 100 * PANEL_W
            x0 = c["center_x_pct_median"] / 100 * PANEL_W - w / 2
            zd.rectangle([x0, yc - hh / 2, x0 + w, yc + hh / 2], fill=KIND_COLOURS[kind] + (120,),
                         outline=KIND_COLOURS[kind] + (255,))
            ly = free_y(yc - 7)
            zd.line([(x0 + w, yc), (PANEL_W - 104, ly + 7)], fill=KIND_COLOURS[kind] + (160,))
            zd.text((PANEL_W - 102, ly), str(v["name"])[:15], fill=KIND_COLOURS[kind] + (255,), font=fl)
    bp = Image.alpha_composite(bp, zl)
    draw_ruler(ImageDraw.Draw(bp), PANEL_W, PANEL_H)
    sheet.paste(bp.convert("RGB"), (bx, head_h))
    d.text((bx + 8, 10), "EACH VIDEO'S BANDS", fill=(255, 255, 255), font=_font(18))
    img = out / "placement_comparison.jpg"
    sheet.save(img, quality=88)
    md.insert(2, f"![placement]({img.name})")
    md.insert(3, "")
    (out / "placement_comparison.md").write_text("\n".join(md))
    print(json.dumps({"markdown": str(out / "placement_comparison.md"), "image": str(img), "consensus": cons},
                     indent=2, default=float))


if __name__ == "__main__":
    main()
