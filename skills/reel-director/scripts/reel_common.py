"""Shared helpers for the reel-director scripts (stdlib only).

Every script in this folder talks to FFmpeg/ffprobe through these helpers so
error handling and JSON shapes stay identical across the pipeline.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

# Word-level transcript shape used across the pipeline:
#   {"language": "es", "words": [{"text": "Hola", "start": 0.12, "end": 0.40}, ...]}
Word = dict[str, Any]


class ReelError(RuntimeError):
    """A failure the agent should report verbatim to the user."""


def require_tool(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise ReelError(f"'{name}' was not found on PATH. Install FFmpeg 6+ (it ships ffprobe).")
    return path


def run(cmd: list[str], *, capture: bool = True) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(cmd, text=True, capture_output=capture)
    if proc.returncode != 0:
        tail = (proc.stderr or "").strip().splitlines()[-12:]
        raise ReelError(f"Command failed ({proc.returncode}): {' '.join(cmd[:6])} ...\n" + "\n".join(tail))
    return proc


def probe(path: Path) -> dict[str, Any]:
    """Return a compact description of a media file."""
    require_tool("ffprobe")
    if not path.exists():
        raise ReelError(f"Input not found: {path}")
    out = run([
        "ffprobe", "-v", "error", "-print_format", "json",
        "-show_format", "-show_streams", str(path),
    ]).stdout
    data = json.loads(out)
    video = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
    audio = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), None)
    info: dict[str, Any] = {
        "path": str(path),
        "duration": float(data.get("format", {}).get("duration", 0.0)),
        "has_video": video is not None,
        "has_audio": audio is not None,
    }
    if video:
        w, h = int(video.get("width", 0)), int(video.get("height", 0))
        rotation = _rotation(video)
        if rotation in (90, 270):
            w, h = h, w
        num, _, den = (video.get("avg_frame_rate") or "0/1").partition("/")
        fps = float(num) / float(den or 1) if float(den or 1) else 0.0
        info.update({"width": w, "height": h, "rotation": rotation, "fps": round(fps, 3),
                     "video_codec": video.get("codec_name")})
    if audio:
        info.update({"audio_codec": audio.get("codec_name"),
                     "sample_rate": int(audio.get("sample_rate", 0) or 0),
                     "channels": audio.get("channels")})
    return info


def _rotation(stream: dict[str, Any]) -> int:
    rot = stream.get("tags", {}).get("rotate")
    if rot is None:
        for side in stream.get("side_data_list", []) or []:
            if "rotation" in side:
                rot = side["rotation"]
    try:
        return int(float(rot or 0)) % 360
    except (TypeError, ValueError):
        return 0


def load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ReelError(f"File not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ReelError(f"Invalid JSON in {path}: {exc}") from exc


def save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def load_words(path: Path) -> list[Word]:
    """Load a word-level transcript and validate its shape."""
    data = load_json(path)
    words = data.get("words") if isinstance(data, dict) else data
    if not isinstance(words, list) or not words:
        raise ReelError(f"{path} has no 'words' list. Expected {{'words': [{{text,start,end}}]}}.")
    clean: list[Word] = []
    for i, w in enumerate(words):
        try:
            text = str(w["text"]).strip()
            start, end = float(w["start"]), float(w["end"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ReelError(f"Word #{i} in {path} is missing text/start/end") from exc
        if not text or w.get("type") in ("spacing", "audio_event"):
            continue
        if end < start:
            start, end = end, start
        clean.append({"text": text, "start": start, "end": end})
    clean.sort(key=lambda w: w["start"])
    return clean


def main_guard(fn) -> None:  # type: ignore[no-untyped-def]
    """Run a CLI entry point, printing ReelError as a one-line JSON failure."""
    try:
        fn()
    except ReelError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        sys.exit(1)
