#!/usr/bin/env python3
"""Generate one voiceover clip per scene with word timings (edge-tts).

Each scene's `say` text is spoken with the spec voice; `rate`/`pitch` on the
scene override the defaults, which is what keeps the read from sounding
robotic (vary the delivery per line, keep rates between -5% and +8%).
`spoken` maps on-screen spellings to how they must be pronounced
(e.g. {"IAA": "I A A"}); word timings are mapped back to the on-screen text.

Writes <work>/vo/<scene>.wav (48 kHz mono, silence trimmed) and
<work>/vo/vo.json: [{id, file, duration, words:[{text,start,end}]}].

Re-running is free when no spoken text or voice setting changed (cached by key).

Usage:
  voiceover.py reel.json --work work/ [--force]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path
from typing import Any

from reel_common import ReelError, main_guard, run, save_json
from reel_spec import load_spec, norm_word


def _spoken_text(text: str, spoken: dict[str, str]) -> str:
    for shown, said in spoken.items():
        text = text.replace(shown, said)
    return text


def _remap_words(words: list[dict[str, Any]], spoken: dict[str, str]) -> list[dict[str, Any]]:
    """Map words said differently (I / A / A, ápgreid) back to their display form (IAA, upgrade)."""
    out: list[dict[str, Any]] = []
    pieces = {shown: [norm_word(p) for p in said.split()] for shown, said in spoken.items()}
    i = 0
    while i < len(words):
        merged = False
        for shown, parts in pieces.items():
            seg = [norm_word(w["text"]) for w in words[i:i + len(parts)]]
            if seg == parts:
                out.append({"text": shown, "start": words[i]["start"], "end": words[i + len(parts) - 1]["end"]})
                i += len(parts)
                merged = True
                break
        if not merged:
            out.append(words[i])
            i += 1
    return out


async def _edge(text: str, voice: str, rate: str, pitch: str, mp3: Path) -> list[dict[str, Any]]:
    try:
        import edge_tts  # type: ignore
    except ImportError as exc:
        raise ReelError("edge-tts is not installed: pip install edge-tts") from exc
    comm = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch,
                                proxy=os.environ.get("HTTPS_PROXY"), boundary="WordBoundary")
    words: list[dict[str, Any]] = []
    with mp3.open("wb") as f:
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                s = chunk["offset"] / 1e7
                words.append({"text": chunk["text"], "start": s, "end": s + chunk["duration"] / 1e7})
    if not words:
        raise ReelError(f"TTS returned no word timings for: {text[:60]}")
    return words


def make_voiceover(spec: dict[str, Any], work: Path, force: bool = False) -> list[dict[str, Any]]:
    v = spec["voice"]
    if v["engine"] != "edge":
        raise ReelError(f"voice engine {v['engine']!r} is not supported yet (use 'edge')")
    spoken = v.get("spoken", {})
    out_dir = work / "vo"
    out_dir.mkdir(parents=True, exist_ok=True)
    key = json.dumps([v, [(sc["id"], sc.get("say"), sc.get("rate"), sc.get("pitch")) for sc in spec["scenes"]]],
                     sort_keys=True, ensure_ascii=False)
    key_file, vo_json = out_dir / "voice.key", out_dir / "vo.json"
    if not force and key_file.exists() and vo_json.exists() and key_file.read_text() == key:
        print("voice unchanged: reusing", vo_json)
        return json.loads(vo_json.read_text())
    result = []
    for sc in spec["scenes"]:
        if sc.get("kind") == "intro" and not sc.get("say"):
            continue
        sid, text = sc["id"], sc["say"]
        mp3, wav = out_dir / f"{sid}.mp3", out_dir / f"{sid}.wav"
        words = asyncio.run(_edge(_spoken_text(text, spoken), v["voice"], sc.get("rate", v["rate"]),
                                  sc.get("pitch", v["pitch"]), mp3))
        trim = max(words[0]["start"] - 0.04, 0.0)
        run(["ffmpeg", "-v", "error", "-y", "-ss", f"{trim:.3f}", "-i", str(mp3), "-af",
             "areverse,silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.06,areverse,"
             "aresample=48000", "-ac", "1", str(wav)])
        dur = float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                         str(wav)]).stdout)
        words = [{"text": w["text"], "start": round(w["start"] - trim, 3), "end": round(w["end"] - trim, 3)}
                 for w in words]
        words = _remap_words(words, spoken)
        result.append({"id": sid, "file": str(wav), "duration": round(dur, 3), "words": words})
        print(f"vo {sid} {dur:.2f}s  " + " ".join(w["text"] for w in words), flush=True)
    save_json(vo_json, result)
    key_file.write_text(key)
    return result


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("spec", type=Path)
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--force", action="store_true", help="regenerate even if the script is unchanged")
    a = ap.parse_args()
    make_voiceover(load_spec(a.spec), a.work, a.force)


if __name__ == "__main__":
    main_guard(main)
