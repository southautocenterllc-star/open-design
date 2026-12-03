#!/usr/bin/env python3
"""Mix the soundtrack and composite the final reel.

Voice: warmth (+200 Hz), presence (+3 kHz), tamed sibilance (-7.5 kHz),
gentle compression and a small-room early reflection so the TTS does not
sound glued to the microphone. Music is ducked under the voice with a
sidechain. Each scene cut gets a soft whoosh, each in-scene cut a lighter
swish, and the intro and the last scene a low sub hit. The intro clip's own
audio plays under the intro. Loudness is normalised to -14 LUFS / -1.5 dBTP
(the Reels/TikTok/Shorts target).

Writes <work>/mix.wav and the final MP4 (H.264 high, AAC 256k, faststart).

Usage:
  mix.py reel.json --work work/ --out reel.mp4
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from reel_common import load_json, main_guard, probe, run
from reel_spec import load_spec

VOICE_CHAIN = ("aresample=48000,highpass=f=75,equalizer=f=200:t=q:w=1:g=2,equalizer=f=3000:t=q:w=1.5:g=1.5,"
               "equalizer=f=7500:t=q:w=2:g=-2.5,acompressor=threshold=-21dB:ratio=2.5:attack=8:release=120:makeup=2.5,"
               "aecho=0.9:0.6:17|29:0.09|0.06")


def build_mix(spec: dict[str, Any], tl: dict[str, Any], work: Path) -> Path:
    D = tl["duration"]
    pad = f"apad=whole_dur={D},aformat=channel_layouts=stereo"
    inputs: list[str] = []
    chains: list[str] = []
    labels: list[str] = []

    def add_input(*args: str) -> int:
        inputs.extend(args)
        return sum(1 for a in inputs if a == "-i") - 1

    def delay(sec: float) -> str:
        ms = int(max(sec, 0) * 1000)
        return f"adelay={ms}|{ms}"

    vo = [s for s in tl["scenes"] if s.get("vo_file")]
    for k, s in enumerate(vo):
        i = add_input("-i", s["vo_file"])
        chains.append(f"[{i}:a]{VOICE_CHAIN},{delay(s['vo_start'])},{pad}[v{k}]")
    chains.append(f"{''.join(f'[v{k}]' for k in range(len(vo)))}amix=inputs={len(vo)}:normalize=0,asplit=2[vo][key]")
    labels.append("[vo]")

    music = spec.get("music")
    if music and music.get("file"):
        i = add_input("-i", music["file"])
        chains.append(f"[{i}:a]aresample=48000,atrim={music.get('from', 0)}:{music.get('from', 0) + D},asetpts=PTS-STARTPTS,"
                      f"volume={music.get('gain_db', -15)}dB,afade=t=in:d=0.15,afade=t=out:st={D - 1.6}:d=1.6,"
                      f"aformat=channel_layouts=stereo[m0];[m0][key]sidechaincompress=threshold=0.03:ratio=6:attack=15:"
                      f"release=350:makeup=1[mus]")
        labels.append("[mus]")
    else:
        chains.append("[key]anullsink")

    intro_sc = next((s for s in tl["scenes"] if s.get("kind") == "intro"), None)
    intro = spec.get("intro")
    if intro_sc and intro and intro.get("use_audio", True) and probe(Path(intro["file"]))["has_audio"]:
        i = add_input("-i", intro["file"])
        chains.append(f"[{i}:a]aresample=48000,volume={intro.get('gain_db', 2)}dB,{delay(intro_sc['start'])},{pad}[intro]")
        labels.append("[intro]")

    scene_starts = {round(s["start"], 2) for s in tl["scenes"]}
    for k, s in enumerate(tl["scenes"][1:]):  # scene cuts: soft pink-noise swell
        i = add_input("-f", "lavfi", "-t", "0.5", "-i", "anoisesrc=color=pink:sample_rate=48000:amplitude=0.6")
        chains.append(f"[{i}:a]highpass=f=500,lowpass=f=6000,afade=t=in:d=0.3:curve=exp,afade=t=out:st=0.3:d=0.2,"
                      f"volume=-17dB,{delay(s['start'] - 0.28)},{pad}[w{k}]")
        labels.append(f"[w{k}]")
    for k, sh in enumerate(x for x in tl["shots"] if x["start"] > 0 and round(x["start"], 2) not in scene_starts):
        i = add_input("-f", "lavfi", "-t", "0.35", "-i", "anoisesrc=color=white:sample_rate=48000:amplitude=0.5")
        chains.append(f"[{i}:a]highpass=f=1800,lowpass=f=9000,afade=t=in:d=0.17:curve=exp,afade=t=out:st=0.17:d=0.18,"
                      f"volume=-24dB,{delay(sh['start'] - 0.17)},{pad}[c{k}]")
        labels.append(f"[c{k}]")
    hits = ([intro_sc["start"]] if intro_sc else []) + [tl["scenes"][-1]["start"]]
    for k, st in enumerate(hits):
        i = add_input("-f", "lavfi", "-t", "1.2", "-i", "sine=frequency=52:sample_rate=48000")
        chains.append(f"[{i}:a]volume=0.9,afade=t=in:d=0.01,afade=t=out:st=0.05:d=1.1:curve=exp,{delay(st)},{pad}[b{k}]")
        labels.append(f"[b{k}]")

    chains.append(f"{''.join(labels)}amix=inputs={len(labels)}:normalize=0,atrim=0:{D},"
                  f"loudnorm=I=-14:TP=-1.5:LRA=9,aresample=48000[out]")
    out = work / "mix.wav"
    run(["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", ";".join(chains), "-map", "[out]",
         "-c:a", "pcm_s16le", str(out)])
    return out


def composite(work: Path, mix: Path, out: Path, fps: int) -> None:
    run(["ffmpeg", "-v", "error", "-y", "-i", str(work / "footage.mp4"), "-i", str(work / "overlay.mov"),
         "-i", str(mix), "-filter_complex", "[0:v][1:v]overlay=0:0:format=auto,format=yuv420p[v]",
         "-map", "[v]", "-map", "2:a", "-c:v", "libx264", "-preset", "slow", "-crf", "17", "-profile:v", "high",
         "-r", str(fps), "-c:a", "aac", "-b:a", "256k", "-shortest", "-movflags", "+faststart", str(out)])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("spec", type=Path)
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    spec = load_spec(a.spec)
    tl = load_json(a.work / "timeline.json")
    composite(a.work, build_mix(spec, tl, a.work), a.out, spec["fps"])
    print(json.dumps({"ok": True, "out": str(a.out)}))


if __name__ == "__main__":
    main_guard(main)
