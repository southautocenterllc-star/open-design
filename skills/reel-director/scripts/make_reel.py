#!/usr/bin/env python3
"""One command from reel.json to a QA-checked MP4.

Steps: voice -> footage -> overlay -> mix -> qa. Use --from to resume at a
step after editing the spec (shots are cached, so footage re-renders are
cheap when only some shots changed; the voice is reused while its text and
settings are unchanged).

Usage:
  make_reel.py reel.json --work work/ --out reel.mp4 [--from footage] [--jobs 3]
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
STEPS = ["voice", "footage", "overlay", "mix", "qa"]


def step(cmd: list[str]) -> None:
    print("$", " ".join(cmd[1:3]), flush=True)
    if subprocess.run(cmd).returncode != 0:
        sys.exit(f"step failed: {' '.join(cmd[1:3])}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("spec", type=Path)
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--from", dest="start", choices=STEPS, default="voice")
    ap.add_argument("--jobs", type=int, default=3)
    a = ap.parse_args()
    a.work.mkdir(parents=True, exist_ok=True)
    py, todo = sys.executable, STEPS[STEPS.index(a.start):]
    for s in todo:
        if s == "voice":
            step([py, str(HERE / "voiceover.py"), str(a.spec), "--work", str(a.work)])
        elif s == "footage":
            step([py, str(HERE / "build_footage.py"), str(a.spec), "--work", str(a.work), "--jobs", str(a.jobs)])
        elif s == "overlay":
            step(["node", str(HERE / "render_overlay.ts"), "--work", str(a.work)])
        elif s == "mix":
            step([py, str(HERE / "mix.py"), str(a.spec), "--work", str(a.work), "--out", str(a.out)])
        elif s == "qa":
            step([py, str(HERE / "qa.py"), "--work", str(a.work), "--video", str(a.out)])


if __name__ == "__main__":
    main()
