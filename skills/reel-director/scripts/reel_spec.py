"""Load and validate a reel spec (reel.json) and resolve its file paths.

The spec is the single source of truth for one reel: voice, scenes (what is
said, which shots play, which graphics appear on which spoken word), brand,
music and intro. See references/reel-spec.md for the full schema.
"""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from typing import Any

from reel_common import ReelError, load_json

GRAPHIC_TYPES = {"pill", "headline", "logos", "chips", "checklist", "steps", "bid", "callout", "lowerthird", "icons", "cta", "phone"}
GRADES = {"cine", "vivid", "clean", "danger", "dark", "none"}


def norm_word(text: str) -> str:
    """Accent/case/punctuation-insensitive form used to match trigger words."""
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^\w]+", "", text)


def _resolve(base: Path, value: str | None) -> str | None:
    if not value:
        return value
    p = Path(value).expanduser()
    return str(p if p.is_absolute() else (base / p).resolve())


def load_spec(path: Path) -> dict[str, Any]:
    spec = load_json(path)
    base = path.parent.resolve()
    errors: list[str] = []
    if not isinstance(spec.get("scenes"), list) or not spec["scenes"]:
        raise ReelError(f"{path}: 'scenes' must be a non-empty list")
    spec.setdefault("size", [1080, 1920])
    spec.setdefault("fps", 30)
    spec.setdefault("gap", 0.25)
    spec.setdefault("end_hold", 3.0)
    voice = spec.setdefault("voice", {})
    voice.setdefault("engine", "edge")
    voice.setdefault("voice", "es-CO-SalomeNeural")
    voice.setdefault("rate", "+4%")
    voice.setdefault("pitch", "+0Hz")
    stock = Path(_resolve(base, spec.get("stock_dir", ".")) or base)
    spec["stock_dir"] = str(stock)
    for key in ("music", "intro"):
        block = spec.get(key)
        if block:
            block["file"] = _resolve(base, block.get("file"))
            if block.get("plate"):
                block["plate"]["file"] = _resolve(stock, block["plate"]["file"])
    brand = spec.setdefault("brand", {})
    for key in ("logo", "font_display", "font_serif"):
        brand[key] = _resolve(base, brand.get(key))
    ids = set()
    for i, sc in enumerate(spec["scenes"]):
        sid = sc.get("id") or f"s{i:02d}"
        sc["id"] = sid
        if sid in ids:
            errors.append(f"duplicate scene id '{sid}'")
        ids.add(sid)
        if sc.get("kind") == "intro":
            if not spec.get("intro"):
                errors.append(f"scene '{sid}' is an intro but the spec has no 'intro' block")
            continue
        if not sc.get("say"):
            errors.append(f"scene '{sid}' has no 'say' text")
        shots = sc.get("shots") or []
        if not shots:
            errors.append(f"scene '{sid}' has no shots")
        for j, sh in enumerate(shots):
            sh["file"] = _resolve(stock, sh.get("file"))
            if not sh["file"] or not Path(sh["file"]).exists():
                errors.append(f"scene '{sid}' shot {j}: file not found: {sh.get('file')}")
            if sh.get("grade", "cine") not in GRADES:
                errors.append(f"scene '{sid}' shot {j}: grade must be one of {sorted(GRADES)}")
            if j < len(shots) - 1 and not sh.get("until"):
                errors.append(f"scene '{sid}' shot {j}: every shot but the last needs 'until' (a spoken word)")
        for g in sc.get("graphics") or []:
            if g.get("type") not in GRAPHIC_TYPES:
                errors.append(f"scene '{sid}': unknown graphic type {g.get('type')!r}")
            for item in g.get("items") or []:
                if isinstance(item, dict) and item.get("src"):
                    item["src"] = _resolve(base, item["src"])
    if errors:
        raise ReelError(f"{path} is invalid:\n- " + "\n- ".join(errors))
    return spec
