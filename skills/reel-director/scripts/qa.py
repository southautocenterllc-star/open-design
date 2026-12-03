#!/usr/bin/env python3
"""Automatic QA gate for a finished reel. Run it before showing the reel to anyone.

Errors (exit 1) — the reel must be fixed:
  * wrong size / fps / duration (vs timeline.json)
  * loudness outside -14 ±1.5 LUFS, or true peak above -1.0 dBTP
  * text or graphics inside the platform UI zones (top bar, caption/buttons
    area at the bottom, action-button column on the right)
  * two graphics overlapping each other or the captions
  * black or frozen stretches that are not the intended final fade
Warnings — judgement calls the agent must look at:
  * shots upscaled more than 1.9x from the source (will look soft)
  * very short (<0.7 s) or very long (>3.5 s) shots for a reel
  * reel longer than 60 s or a first scene longer than 3 s (weak hook)

Also writes <work>/qa/contact-sheet.png (one frame per shot, timestamped)
for the agent to LOOK at — automated checks do not replace viewing it.

Usage:
  qa.py --work work/ --video reel.mp4 [--json]
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

from reel_common import load_json, main_guard, probe, run

# Reels / TikTok / Shorts UI overlap on a 1080x1920 frame (px). The action-button
# column on the right only exists from about the middle of the frame down.
SAFE = {"top": 200, "bottom": 380, "left": 40, "right": 120, "right_from_y": 860}
PERSIST = 3  # consecutive 0.25 s samples: entrance/exit animations are not violations
MIN_SHOT, MAX_SHOT = 0.7, 3.5


def _overlap(a: dict[str, float], b: dict[str, float]) -> float:
    w = min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"])
    h = min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"])
    if w <= 0 or h <= 0:
        return 0.0
    return w * h / min(a["w"] * a["h"], b["w"] * b["h"])


def check_layout(layout: list[dict[str, Any]], size: list[int]) -> list[str]:
    W, H = size
    streak: dict[str, int] = {}
    issues: dict[str, str] = {}

    def hit(key: str, msg: str, seen: set[str]) -> None:
        seen.add(key)
        streak[key] = streak.get(key, 0) + 1
        if streak[key] == PERSIST:
            issues.setdefault(key, msg)

    for frame in layout:
        t, boxes, seen = frame["t"], frame["boxes"], set()
        for b in boxes:
            edges = []
            if b["y"] < SAFE["top"]:
                edges.append("top")
            if b["y"] + b["h"] > H - SAFE["bottom"]:
                edges.append("bottom")
            if b["x"] < SAFE["left"]:
                edges.append("left")
            if b["x"] + b["w"] > W - SAFE["right"] and b["y"] + b["h"] > SAFE["right_from_y"]:
                edges.append("right")
            if edges:
                hit(f"safe:{b['id']}:{','.join(edges)}",
                    f"t={t:.2f}s {b['id']} sits in the platform UI zone ({', '.join(edges)})", seen)
        for i, a in enumerate(boxes):
            for b in boxes[i + 1:]:
                if a["id"].split(".")[0] != b["id"].split(".")[0] and _overlap(a, b) > 0.08:
                    hit(f"ovl:{a['id']}:{b['id']}", f"t={t:.2f}s {a['id']} overlaps {b['id']}", seen)
        for key in list(streak):
            if key not in seen:
                streak[key] = 0
    return list(issues.values())


def loudness(video: Path) -> tuple[float, float]:
    err = run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(video), "-af", "ebur128=peak=true",
               "-f", "null", "-"]).stderr
    integ = float(re.findall(r"I:\s+(-?[\d.]+) LUFS", err)[-1])
    peak = float(re.findall(r"Peak:\s+(-?[\d.]+) dBFS", err)[-1])
    return integ, peak


def dead_stretches(video: Path, duration: float) -> list[str]:
    err = run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(video), "-vf",
               "blackdetect=d=0.4:pix_th=0.06,freezedetect=n=0.002:d=1.0", "-an", "-f", "null", "-"]).stderr
    out = []
    for s, e in re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", err):
        if float(e) < duration - 0.6:
            out.append(f"black frames {float(s):.2f}-{float(e):.2f}s")
    for s in re.findall(r"freeze_start: ([\d.]+)", err):
        if float(s) < duration - 1.5:
            out.append(f"frozen picture from {float(s):.2f}s")
    return out


def contact_sheet(video: Path, shots: list[dict[str, Any]], out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    times = "+".join(f"eq(n\\,{round((s['start'] + s['dur'] / 2) * 30)})" for s in shots)
    cols = min(len(shots), 9)
    rows = -(-len(shots) // cols)
    run(["ffmpeg", "-v", "error", "-y", "-i", str(video), "-vf",
         f"select='{times}',scale=240:-2,drawtext=text='%{{pts\\:hms}}':x=6:y=6:fontsize=16:fontcolor=white:"
         f"box=1:boxcolor=black@.6,tile={cols}x{rows}", "-frames:v", "1", "-fps_mode", "vfr", str(out)])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--video", type=Path, required=True)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    tl = load_json(a.work / "timeline.json")
    errors: list[str] = []
    warnings: list[str] = []

    info = probe(a.video)
    W, H = tl["size"]
    if (info.get("width"), info.get("height")) != (W, H):
        errors.append(f"size is {info.get('width')}x{info.get('height')}, expected {W}x{H}")
    if abs(info.get("fps", 0) - tl["fps"]) > 0.05:
        errors.append(f"fps is {info.get('fps')}, expected {tl['fps']}")
    if abs(info["duration"] - tl["duration"]) > 0.15:
        errors.append(f"duration {info['duration']:.2f}s differs from timeline {tl['duration']:.2f}s")
    if not info["has_audio"]:
        errors.append("no audio track")
    else:
        integ, peak = loudness(a.video)
        if abs(integ + 14) > 1.5:
            errors.append(f"integrated loudness {integ:.1f} LUFS (target -14 ±1.5)")
        if peak > -1.0:
            errors.append(f"true peak {peak:.1f} dBTP (must be <= -1.0)")
    layout_path = a.work / "layout.json"
    if layout_path.exists():
        errors += check_layout(load_json(layout_path), tl["size"])
    else:
        warnings.append("layout.json missing: safe-zone/overlap checks skipped (re-run render_overlay.ts)")
    errors += dead_stretches(a.video, info["duration"])

    stock = [s for s in tl["shots"] if s["kind"] == "stock"]
    for s in stock:
        name = Path(s["file"]).name
        if s.get("upscale", 1) > 1.9:
            warnings.append(f"{name} ({s.get('src_res')}) is upscaled {s['upscale']}x: likely soft, use a 4K/1080p-wide source")
        if s["dur"] < MIN_SHOT and s is not stock[-1]:
            warnings.append(f"{name} at {s['start']:.2f}s lasts only {s['dur']:.2f}s")
        if s["dur"] > MAX_SHOT and s["scene"] != tl["scenes"][-1]["id"]:
            warnings.append(f"{name} at {s['start']:.2f}s lasts {s['dur']:.2f}s: split it for reel pacing")
    if tl["duration"] > 60:
        warnings.append(f"reel is {tl['duration']:.0f}s; reels over 60 s lose completion rate")
    first = tl["scenes"][0]
    if first["end"] - first["start"] > 6 or not first.get("graphics"):
        warnings.append("hook scene is long or has no on-screen hook text")

    sheet = a.work / "qa" / "contact-sheet.png"
    contact_sheet(a.video, tl["shots"], sheet)
    report = {"ok": not errors, "errors": errors, "warnings": warnings, "contact_sheet": str(sheet),
              "duration": round(info["duration"], 2)}
    (a.work / "qa" / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    if a.json:
        print(json.dumps(report, ensure_ascii=False))
    else:
        print("QA", "PASS" if not errors else "FAIL", f"({info['duration']:.1f}s)")
        for e in errors:
            print("  ERROR  ", e)
        for w in warnings:
            print("  warning", w)
        print("  contact sheet:", sheet)
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main_guard(main)
