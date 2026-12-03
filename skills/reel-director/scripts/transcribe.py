#!/usr/bin/env python3
"""Word-level transcription for reel-director.

Engines, in order of preference (first one installed wins unless --engine):
  faster-whisper  pip install faster-whisper
  whisper         pip install openai-whisper

Writes {"language", "engine", "model", "words": [{text,start,end}]}.
If no engine is installed the script fails with an install hint; the agent
may instead accept a word-level transcript the user already has (any JSON
with a words[] list of text/start/end, e.g. ElevenLabs Scribe output).

Usage:
  transcribe.py INPUT --out transcript.json [--language es] [--model small]
"""
from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path

from reel_common import ReelError, main_guard, probe, save_json


def _engine(choice: str) -> str:
    available = [name for name, mod in (("faster-whisper", "faster_whisper"), ("whisper", "whisper"))
                 if importlib.util.find_spec(mod)]
    if choice != "auto":
        if choice not in available:
            raise ReelError(f"Engine '{choice}' is not installed. Installed: {available or 'none'}.")
        return choice
    if not available:
        raise ReelError("No transcription engine installed. Run `pip install faster-whisper` "
                        "(or openai-whisper), or supply an existing word-level transcript JSON.")
    return available[0]


def _faster(path: Path, model_name: str, language: str | None) -> tuple[list[dict], str]:
    from faster_whisper import WhisperModel  # type: ignore[import-not-found]
    model = WhisperModel(model_name, device="auto", compute_type="auto")
    segments, info = model.transcribe(str(path), language=language, word_timestamps=True,
                                      vad_filter=False, condition_on_previous_text=True)
    words = [{"text": w.word.strip(), "start": round(w.start, 3), "end": round(w.end, 3)}
             for seg in segments for w in (seg.words or []) if w.word.strip()]
    return words, info.language


def _openai(path: Path, model_name: str, language: str | None) -> tuple[list[dict], str]:
    import whisper  # type: ignore[import-not-found]
    model = whisper.load_model(model_name)
    result = model.transcribe(str(path), language=language, word_timestamps=True,
                              condition_on_previous_text=True)
    words = [{"text": w["word"].strip(), "start": round(w["start"], 3), "end": round(w["end"], 3)}
             for seg in result.get("segments", []) for w in seg.get("words", []) if w["word"].strip()]
    return words, result.get("language", language or "")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--language", default=None, help="ISO code, e.g. es, en. Omit to auto-detect.")
    ap.add_argument("--model", default="small", help="Whisper model size (base/small/medium/large-v3).")
    ap.add_argument("--engine", default="auto", choices=["auto", "faster-whisper", "whisper"])
    args = ap.parse_args()

    info = probe(args.input)
    if not info["has_audio"]:
        raise ReelError(f"{args.input} has no audio stream to transcribe.")
    engine = _engine(args.engine)
    fn = _faster if engine == "faster-whisper" else _openai
    words, lang = fn(args.input, args.model, args.language)
    if not words:
        raise ReelError("Transcription returned no words. Check the audio or pass --language.")
    save_json(args.out, {"language": lang, "engine": engine, "model": args.model,
                         "source": str(args.input), "words": words})
    print(json.dumps({"ok": True, "out": str(args.out), "engine": engine, "language": lang,
                      "words": len(words), "text": " ".join(w["text"] for w in words)[:600]},
                     ensure_ascii=False))


if __name__ == "__main__":
    main_guard(main)
