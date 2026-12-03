#!/usr/bin/env python3
"""Generate one voiceover clip per scene with word timings (edge-tts or ElevenLabs).

Each scene's `say` text is spoken with the spec voice; `rate`/`pitch` on the
scene override the defaults, which is what keeps the read from sounding
robotic (vary the delivery per line, keep rates between -5% and +8%).
Split a line into breath groups with `|` (each phrase is synthesised on its own
and joined with a pause that follows its punctuation); `[+6%,+2Hz]` at the start
of a phrase changes its delivery. `spoken` maps on-screen spellings to how they must be pronounced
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
import re
from pathlib import Path
from typing import Any

from reel_common import ReelError, main_guard, run, save_json
from reel_spec import load_spec, norm_word


def _spoken_text(text: str, spoken: dict[str, str]) -> str:
    for shown, said in spoken.items():
        text = text.replace(shown, said)
    return text


def _phrases(text: str, rate: str, pitch: str) -> list[tuple[str, str, str]]:
    """Split `say` on `|` into breath groups. Each is synthesised on its own, so it gets its
    own natural contour; an optional `[+6%,+2Hz]` prefix changes the delivery of that phrase."""
    out = []
    for raw in text.split("|"):
        raw, r, p = raw.strip(), rate, pitch
        m = re.match(r"^\[([+-]\d+%)\s*(?:,\s*([+-]\d+Hz))?\]\s*", raw)
        if m:
            r, p, raw = m.group(1), m.group(2) or pitch, raw[m.end():]
        if raw:
            out.append((raw, r, p))
    return out


def _pause_after(phrase: str) -> float:
    """Breath between phrases, from how the phrase ends."""
    end = phrase.rstrip()[-1:]
    return {"…": 0.30, ".": 0.26, "!": 0.24, "?": 0.24, ":": 0.16, ",": 0.12, ";": 0.16}.get(end, 0.08)


def _join(parts: list[tuple[Path, float]], wav: Path) -> None:
    if len(parts) == 1:
        run(["ffmpeg", "-v", "error", "-y", "-i", str(parts[0][0]), "-c", "copy", str(wav)])
        return
    cmd, chains = ["ffmpeg", "-v", "error", "-y"], []
    for i, (part, pause) in enumerate(parts):
        cmd += ["-i", str(part)]
        chains.append(f"[{i}:a]apad=pad_dur={pause:.3f}[p{i}]")
    lab = "".join(f"[p{i}]" for i in range(len(parts)))
    cmd += ["-filter_complex", ";".join(chains) + f";{lab}concat=n={len(parts)}:v=0:a=1[a]", "-map", "[a]",
            "-ar", "48000", "-ac", "1", str(wav)]
    run(cmd)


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


def _eleven(text: str, v: dict[str, Any], rate: str, mp3: Path) -> list[dict[str, Any]]:
    """ElevenLabs TTS with character timestamps, folded into word timings.
    The key comes from ELEVENLABS_API_KEY (never from the spec). `rate` ("+3%") scales the
    voice's base `settings.speed` so per-line delivery works the same as with edge."""
    import base64
    import ssl
    import urllib.error
    import urllib.request
    key = os.environ.get("ELEVENLABS_API_KEY")
    if not key:
        raise ReelError("ELEVENLABS_API_KEY is not set (load it from your .env, never put it in reel.json)")
    settings = {"stability": 0.55, "similarity_boost": 0.8, "style": 0.2, "use_speaker_boost": True, "speed": 1.0,
                **v.get("settings", {})}
    pct = float(re.sub(r"[^\d.+-]", "", rate or "0") or 0)
    settings["speed"] = round(min(1.2, max(0.7, settings["speed"] * (1 + pct / 100))), 3)
    # `direction` (eleven_v3 audio tags, e.g. "[strong Colombian accent][warm]") steers accent and mood
    body = {"text": (v.get("direction", "") + " " + text).strip(), "model_id": v.get("model", "eleven_multilingual_v2"),
            "voice_settings": settings}
    if v.get("language"):
        body["language_code"] = v["language"]
    req = urllib.request.Request(
        f"https://api.elevenlabs.io/v1/text-to-speech/{v['voice']}/with-timestamps?output_format=mp3_44100_128",
        data=json.dumps(body).encode(), headers={"xi-api-key": key, "Content-Type": "application/json"})
    ctx = ssl.create_default_context(cafile=os.environ.get("SSL_CERT_FILE") or None)
    try:
        data = json.load(urllib.request.urlopen(req, context=ctx, timeout=120))
    except urllib.error.HTTPError as exc:
        raise ReelError(f"ElevenLabs {exc.code}: {exc.read()[:300]!r}") from exc
    mp3.write_bytes(base64.b64decode(data["audio_base64"]))
    al = data.get("normalized_alignment") or data["alignment"]
    words: list[dict[str, Any]] = []
    cur, start, end, tag = "", 0.0, 0.0, False
    for ch, a, b in zip(al["characters"], al["character_start_times_seconds"], al["character_end_times_seconds"]):
        if ch in "[]":  # audio tags are directions, not words
            tag = ch == "["
            continue
        if tag:
            continue
        if ch.isspace():
            if cur:
                words.append({"text": cur, "start": start, "end": end})
            cur = ""
            continue
        if not cur:
            start = a
        cur, end = cur + ch, b
    if cur:
        words.append({"text": cur, "start": start, "end": end})
    words = [{**w, "text": re.sub(r"^[^\w]+|[^\w]+$", "", w["text"])} for w in words]
    words = [w for w in words if w["text"]]
    if not words:
        raise ReelError(f"TTS returned no word timings for: {text[:60]}")
    return words


def make_voiceover(spec: dict[str, Any], work: Path, force: bool = False) -> list[dict[str, Any]]:
    v = spec["voice"]
    if v["engine"] not in ("edge", "elevenlabs"):
        raise ReelError(f"voice engine {v['engine']!r} is not supported (use 'edge' or 'elevenlabs')")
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
        wav = out_dir / f"{sid}.wav"
        parts, words, t0 = [], [], 0.0
        phrases = _phrases(text, sc.get("rate", v["rate"]), sc.get("pitch", v["pitch"]))
        if v["engine"] == "elevenlabs":  # one request per line keeps its intonation continuous
            phrases = [(" ".join(ph for ph, _, _ in phrases), phrases[0][1], phrases[0][2])]
        for i, (phrase, rate, pitch) in enumerate(phrases):
            mp3, part = out_dir / f"{sid}.{i}.mp3", out_dir / f"{sid}.{i}.wav"
            said = _spoken_text(phrase, spoken)
            pw = (_eleven(said, v, rate, mp3) if v["engine"] == "elevenlabs"
                  else asyncio.run(_edge(said, v["voice"], rate, pitch, mp3)))
            trim = max(pw[0]["start"] - 0.04, 0.0)
            run(["ffmpeg", "-v", "error", "-y", "-ss", f"{trim:.3f}", "-i", str(mp3), "-af",
                 "areverse,silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.06,areverse,"
                 "aresample=48000", "-ac", "1", str(part)])
            pdur = float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                              str(part)]).stdout)
            words += [{"text": w["text"], "start": round(t0 + w["start"] - trim, 3),
                       "end": round(t0 + w["end"] - trim, 3)} for w in pw]
            pause = _pause_after(phrase) if i < len(phrases) - 1 else 0.0
            parts.append((part, pause))
            t0 += pdur + pause
        _join(parts, wav)
        dur = float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                         str(wav)]).stdout)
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
