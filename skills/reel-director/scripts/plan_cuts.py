#!/usr/bin/env python3
"""Plan the cut of a talking-head take from its word-level transcript.

Removes (never touching the words you keep):
  * dead air before the first word / after the last word
  * pauses longer than --gap, trimmed to a natural breath (not to zero)
  * retakes: when a 3+ word phrase restarts within a short window, the
    earlier attempt is dropped and the LAST take is kept
  * filler words (opt-in with --drop-fillers)
  * any manual ranges passed with --cut START-END (source seconds)

Writes an EDL (keep ranges in source time + human-readable reasons) and the
transcript retimed onto the edited timeline. Nothing is rendered here: the
agent must read `decisions` and the retake list before the cut plan is applied,
because heuristics can miss a retake or flag a deliberate repetition.

Usage:
  plan_cuts.py transcript.json --duration 62.4 --out-dir work/ [--gap 0.5]
"""
from __future__ import annotations

import argparse
import json
import re
import unicodedata
from pathlib import Path

from reel_common import ReelError, Word, load_words, main_guard, save_json

FILLERS = {"um", "uh", "erm", "hmm", "mm", "mmm", "eh", "em", "ehm", "este", "o sea", "ah"}
SENTENCE_END = re.compile(r"[.!?¡¿…]$")


def norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^\w']+", "", text)


def find_retakes(words: list[Word], ngram: int, window: int) -> list[tuple[float, float, str]]:
    """Return (start, end, phrase) spans of abandoned attempts."""
    keys = [norm(w["text"]) for w in words]
    spans: list[tuple[float, float, str]] = []
    i = 0
    while i < len(words) - ngram:
        head = keys[i:i + ngram]
        hit = None
        if all(head):
            for j in range(i + 1, min(len(words) - ngram + 1, i + window + 1)):
                if keys[j:j + ngram] == head:
                    hit = j
        if hit is not None:
            phrase = " ".join(w["text"] for w in words[i:hit])
            spans.append((words[i]["start"], words[hit]["start"], phrase))
            i = hit
        else:
            i += 1
    return spans


def merge(ranges: list[tuple[float, float]]) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for s, e in sorted(r for r in ranges if r[1] - r[0] > 0.001):
        if out and s <= out[-1][1] + 0.001:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


def complement(deletes: list[tuple[float, float]], duration: float) -> list[tuple[float, float]]:
    keeps, cursor = [], 0.0
    for s, e in deletes:
        if s > cursor:
            keeps.append((cursor, s))
        cursor = max(cursor, e)
    if cursor < duration:
        keeps.append((cursor, duration))
    return [(round(s, 3), round(e, 3)) for s, e in keeps if e - s >= 0.08]


def retime(words: list[Word], keeps: list[tuple[float, float]]) -> list[Word]:
    out, offset = [], 0.0
    for ks, ke in keeps:
        for w in words:
            mid = (w["start"] + w["end"]) / 2
            if ks <= mid < ke:
                out.append({"text": w["text"],
                            "start": round(max(w["start"], ks) - ks + offset, 3),
                            "end": round(min(w["end"], ke) - ks + offset, 3)})
        offset += ke - ks
    return out


def parse_cut(value: str) -> tuple[float, float]:
    try:
        a, b = value.split("-", 1)
        s, e = float(a), float(b)
    except ValueError as exc:
        raise ReelError(f"--cut expects START-END in seconds, got '{value}'") from exc
    if e <= s:
        raise ReelError(f"--cut range must have END > START: '{value}'")
    return s, e


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("transcript", type=Path)
    ap.add_argument("--duration", type=float, required=True, help="Source duration in seconds (probe.py).")
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--gap", type=float, default=0.5, help="Pauses longer than this are trimmed.")
    ap.add_argument("--breath", type=float, default=0.16, help="Pause kept inside a phrase.")
    ap.add_argument("--sentence-breath", type=float, default=0.24, help="Pause kept after . ! ?")
    ap.add_argument("--head-pad", type=float, default=0.08)
    ap.add_argument("--tail-pad", type=float, default=0.35)
    ap.add_argument("--no-retakes", action="store_true", help="Disable retake detection.")
    ap.add_argument("--retake-ngram", type=int, default=3)
    ap.add_argument("--retake-window", type=int, default=14, help="Words to look ahead for a restart.")
    ap.add_argument("--drop-fillers", action="store_true")
    ap.add_argument("--cut", action="append", default=[], help="Manual delete range START-END (repeatable).")
    args = ap.parse_args()

    words = load_words(args.transcript)
    deletes: list[tuple[float, float]] = []
    decisions: list[dict] = []

    first, last = words[0]["start"], words[-1]["end"]
    if first - args.head_pad > 0.05:
        deletes.append((0.0, first - args.head_pad))
        decisions.append({"kind": "head", "start": 0.0, "end": round(first - args.head_pad, 3)})
    if args.duration - (last + args.tail_pad) > 0.05:
        deletes.append((last + args.tail_pad, args.duration))
        decisions.append({"kind": "tail", "start": round(last + args.tail_pad, 3), "end": args.duration})

    for prev, nxt in zip(words, words[1:]):
        gap = nxt["start"] - prev["end"]
        if gap > args.gap:
            keep = args.sentence_breath if SENTENCE_END.search(prev["text"]) else args.breath
            s = prev["end"] + keep * 0.6
            e = nxt["start"] - keep * 0.4
            if e > s:
                deletes.append((s, e))
                decisions.append({"kind": "pause", "start": round(s, 3), "end": round(e, 3),
                                  "gap": round(gap, 2), "after": prev["text"]})

    retakes = [] if args.no_retakes else find_retakes(words, args.retake_ngram, args.retake_window)
    for s, e, phrase in retakes:
        deletes.append((s, e))
        decisions.append({"kind": "retake", "start": round(s, 3), "end": round(e, 3), "dropped": phrase})

    if args.drop_fillers:
        for w in words:
            if norm(w["text"]) in {norm(f) for f in FILLERS}:
                deletes.append((w["start"], w["end"]))
                decisions.append({"kind": "filler", "start": w["start"], "end": w["end"], "word": w["text"]})

    for value in args.cut:
        s, e = parse_cut(value)
        deletes.append((s, e))
        decisions.append({"kind": "manual", "start": s, "end": e})

    keeps = complement(merge(deletes), args.duration)
    if not keeps:
        raise ReelError("The plan deletes everything. Loosen --gap or review --cut ranges.")
    edited = round(sum(e - s for s, e in keeps), 3)
    retimed = retime(words, keeps)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    edl_path, tr_path = args.out_dir / "edl.json", args.out_dir / "transcript.edited.json"
    save_json(edl_path, {"source_duration": args.duration, "edited_duration": edited,
                         "keep": [{"start": s, "end": e} for s, e in keeps],
                         "decisions": sorted(decisions, key=lambda d: d["start"]),
                         "params": {k: v for k, v in vars(args).items() if k not in ("transcript", "out_dir")}})
    save_json(tr_path, {"timeline": "edited", "words": retimed})
    print(json.dumps({
        "ok": True, "edl": str(edl_path), "transcript": str(tr_path),
        "source_duration": args.duration, "edited_duration": edited,
        "removed_pct": round(100 * (1 - edited / args.duration), 1) if args.duration else 0,
        "keep_ranges": len(keeps),
        "retakes": [{"start": round(s, 2), "end": round(e, 2), "dropped": p} for s, e, p in retakes],
    }, ensure_ascii=False))


if __name__ == "__main__":
    main_guard(main)
