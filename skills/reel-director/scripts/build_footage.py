#!/usr/bin/env python3
"""Lay the scenes out on the voiceover and render the graded footage track.

Timing comes from the spoken words: a scene lasts as long as its line plus
`gap`; inside a scene each shot runs until the word named in its `until`
field. Every shot is cropped to 9:16 (centred on `cx`), pushed in or out
slowly (alternating), graded, vignetted and grained. An intro clip on black
is screen-blended over a darkened `plate` so its black background vanishes.

Shots render in parallel and are cached by their parameters, so re-running
after a small spec change only re-renders the shots that changed.

Writes <work>/timeline.json and <work>/footage.mp4.

Usage:
  build_footage.py reel.json --work work/ [--jobs 3]
"""
from __future__ import annotations

import argparse
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from reel_common import ReelError, load_json, main_guard, probe, run, save_json
from reel_spec import load_spec, norm_word

GRADES = {
    "cine": ("eq=contrast=1.12:saturation=1.1:brightness=-0.02:gamma=0.97,"
             "colorbalance=rs=-.05:gs=-.01:bs=.06:rm=.01:bm=-.01:rh=.07:gh=.02:bh=-.06"),
    # paint, chrome, food, product: clean phone noise, crisp detail, rich but not neon colour
    "vivid": ("hqdn3d=1.5:1.2:5:4,cas=0.55,eq=contrast=1.1:saturation=1.22:brightness=-0.015:gamma=0.98,"
              "colorbalance=rs=-.03:bs=.04:rh=.05:bh=-.04"),
    "danger": "eq=contrast=1.18:saturation=0.7:brightness=-0.04,colorbalance=rs=.1:gs=-.03:bs=-.05:rh=.05",
    "dark": ("eq=contrast=1.12:saturation=1.1:brightness=-0.09:gamma=0.97,"
             "colorbalance=rs=-.05:gs=-.01:bs=.06:rh=.07:gh=.02:bh=-.06"),
    # talking-head A-roll: keep a bright, natural office look
    "clean": "eq=contrast=1.04:saturation=1.04:brightness=0.03:gamma=1.08,cas=0.35",
    "none": "null",
}
FINISH = "vignette=angle=PI/4.6,noise=alls=5:allf=t+u,format=yuv420p"
FINISH_CLEAN = "noise=alls=3:allf=t+u,format=yuv420p"  # no vignette: keeps a bright room bright
SOFT_UPSCALE = 1.9  # QA warns above this source->output magnification


def word_time(words: list[dict[str, Any]], word: str, nth: int = 0) -> float:
    key = norm_word(word)
    hits = [w for w in words if norm_word(w["text"]).startswith(key)]
    if len(hits) <= nth:
        raise ReelError(f"word '{word}' not found in: {' '.join(w['text'] for w in words)}")
    return hits[nth]["start"]


def layout(spec: dict[str, Any], vo: list[dict[str, Any]]) -> dict[str, Any]:
    by_id = {v["id"]: v for v in vo}
    t, gap = 0.0, spec["gap"]
    tl: dict[str, Any] = {"fps": spec["fps"], "size": spec["size"], "brand": spec["brand"],
                          "captions_top": spec.get("captions_top", 1290), "shade": spec.get("shade", 1), "scenes": [], "shots": []}
    for i, sc in enumerate(spec["scenes"]):
        start, line = t, by_id.get(sc["id"])
        is_last = i == len(spec["scenes"]) - 1
        if sc.get("kind") == "intro":
            intro = spec["intro"]
            vo_start = start + intro.get("vo_offset", 0.3)
            end = start + max(intro["duration"], (line["duration"] + 0.3 + gap) if line else 0)
            tl["shots"].append({"kind": "intro", "start": start, "dur": end - start})
        else:
            vo_start = start + 0.10
            end = vo_start + line["duration"] + gap + (spec["end_hold"] if is_last else 0)
            cursor = start
            for j, sh in enumerate(sc["shots"]):
                last = j == len(sc["shots"]) - 1
                d = end - cursor if last else vo_start + word_time(line["words"], sh["until"],
                                                                     sh.get("until_nth", 0)) - cursor - 0.05
                if d < 0.4:
                    raise ReelError(f"scene '{sc['id']}' shot {j} would last {d:.2f}s; pick a later 'until' word")
                tl["shots"].append({**sh, "kind": "stock", "scene": sc["id"], "start": cursor, "dur": d})
                cursor += d
        tl["scenes"].append({
            "id": sc["id"], "kind": sc.get("kind", "scene"), "start": round(start, 3), "end": round(end, 3),
            "vo_start": round(vo_start, 3), "vo_file": line["file"] if line else None,
            "words": [{"text": w["text"], "start": round(vo_start + w["start"], 3),
                       "end": round(vo_start + w["end"], 3)} for w in (line["words"] if line else [])],
            "captions": sc.get("captions", True), "graphics": sc.get("graphics", []),
        })
        t = end
    tl["duration"] = round(t, 3)
    return tl


def _shot_cmd(spec: dict[str, Any], sh: dict[str, Any], n: int, zoom_in: bool, out: Path) -> list[str]:
    w_out, h_out = spec["size"]
    z = f"'1+0.07*on/{n}'" if zoom_in else f"'1.07-0.07*on/{n}'"
    x = "'iw/2-(iw/zoom/2)'"
    move = sh.get("move")  # camera moves: crash (snap zoom in, then creep), dolly (strong push), pan (lateral)
    if move == "crash":
        z = f"'1+0.3*(1-pow(1-min(on/9,1),3))+0.04*on/{n}'"
    elif move == "dolly":
        z = f"'1+0.2*on/{n}'"
    elif move == "pan":
        z, x = "'1.16'", f"'(iw-iw/zoom)*on/{n}'"
    elif move:
        raise ReelError(f"unknown move {move!r} (use crash, dolly or pan)")
    zp = (f"zoompan=z={z}:x={x}:y='ih/2-(ih/zoom/2)':d=1:s={w_out}x{h_out}:fps={spec['fps']}")
    big = f"scale={w_out * 2}:{h_out * 2}:flags=lanczos,fps={spec['fps']}"
    enc = ["-frames:v", str(n), "-an", "-c:v", "libx264", "-crf", "14", "-preset", "medium", str(out)]
    if sh["kind"] == "intro":
        intro = spec["intro"]
        plate = intro["plate"]
        info = probe(Path(plate["file"]))
        cw = int(info["height"] * 9 / 16) // 2 * 2
        fc = (f"[0:v]crop={cw}:{info['height']},{big},{zp},eq=brightness=-0.16:saturation=0.55:contrast=1.05,"
              f"gblur=sigma=5,format=gbrp[bg];[1:v]scale={w_out}:-2,pad={w_out}:{h_out}:(ow-iw)/2:(oh-ih)/2,"
              f"fps={spec['fps']},format=gbrp[lg];[bg][lg]blend=all_mode=screen,{FINISH}[v]")
        return ["ffmpeg", "-v", "error", "-y", "-ss", str(plate.get("start", 0)), "-i", plate["file"],
                "-i", intro["file"], "-filter_complex", fc, "-map", "[v]", *enc]
    info = probe(Path(sh["file"]))
    w, h = info["width"], info["height"]
    crop = ""
    if w / h > w_out / h_out:
        cw = int(h * w_out / h_out) // 2 * 2
        x = int(min(max(sh.get("cx", 0.5) * w - cw / 2, 0), w - cw))
        crop = f"crop={cw}:{h}:{x}:0,"
    speed = sh.get("speed", 1)
    pts = f"setpts={1 / speed:.4f}*PTS," if speed != 1 else ""
    # hold the last frame if the source ends early, so a short clip can never shift the cut list
    pts += f"tpad=stop_mode=clone:stop_duration={n / spec['fps'] + 1:.2f},"
    grade = sh.get('grade', 'cine')
    vf = f"{pts}{crop}{big},{zp},{GRADES[grade]},{FINISH_CLEAN if grade == 'clean' else FINISH}"
    return ["ffmpeg", "-v", "error", "-y", "-ss", f"{sh.get('from', 0):.3f}", "-i", sh["file"],
            "-map", "0:v:0", "-vf", vf, *enc]


def render(spec: dict[str, Any], tl: dict[str, Any], work: Path, jobs: int) -> Path:
    cache = work / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    fps, tasks = spec["fps"], []
    for i, sh in enumerate(tl["shots"]):
        n = round((sh["start"] + sh["dur"]) * fps) - round(sh["start"] * fps)
        src = sh.get("file") or spec["intro"]["file"]
        key = json.dumps([sh, n, i % 2, spec["size"], Path(src).stat().st_mtime, spec.get("intro"),
                          GRADES.get(sh.get("grade", "cine")), FINISH, FINISH_CLEAN],  # filter edits invalidate the cache
                         sort_keys=True, default=str)
        out = cache / f"shot_{hashlib.sha1(key.encode()).hexdigest()[:12]}.mp4"
        if sh["kind"] == "stock":
            info = probe(Path(sh["file"]))
            src_h = info["height"] if info["width"] / info["height"] > spec["size"][0] / spec["size"][1] \
                else info["width"] * spec["size"][1] / spec["size"][0]
            sh["upscale"] = round(spec["size"][1] / src_h, 2)
            sh["src_res"] = f"{info['width']}x{info['height']}"
        sh["frames"], sh["cache"] = n, out.name
        tasks.append((sh, n, i % 2 == 0, out))

    def one(task: tuple[dict[str, Any], int, bool, Path]) -> str:
        sh, n, zin, out = task
        if out.exists() and out.stat().st_size > 0:
            return f"cached {out.name}"
        run(_shot_cmd(spec, sh, n, zin, out))
        return f"rendered {out.name} ({Path(sh.get('file') or 'intro').name}, {n} frames)"

    with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        for msg in pool.map(one, tasks):
            print(msg, flush=True)
    lst = work / "shots.txt"
    lst.write_text("".join(f"file '{t[3]}'\n" for t in tasks))
    footage = work / "footage.mp4"
    run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(footage)])
    return footage


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("spec", type=Path)
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--jobs", type=int, default=3)
    a = ap.parse_args()
    spec = load_spec(a.spec)
    tl = layout(spec, load_json(a.work / "vo" / "vo.json"))
    render(spec, tl, a.work, a.jobs)
    save_json(a.work / "timeline.json", tl)
    print(json.dumps({"ok": True, "duration": tl["duration"], "shots": len(tl["shots"])}))


if __name__ == "__main__":
    main_guard(main)
