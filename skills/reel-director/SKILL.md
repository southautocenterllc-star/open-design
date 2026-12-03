---
name: reel-director
description: |
  Direct a vertical short-form video (Reels / TikTok / Shorts) end to end from a brief: sales script, natural TTS voiceover with word timings, fast-cut graded stock footage, word-synced animated graphics and karaoke captions, ducked music and sound design, then an automatic QA gate (loudness, safe zones, overlaps, soft shots, dead frames). Also cleans up a talking-head take (silences, retakes, fillers) from a word-level transcript.
triggers:
  - "reel"
  - "reels"
  - "short video"
  - "tiktok video"
  - "youtube shorts"
  - "vertical video"
  - "video ad"
  - "video promocional"
  - "video para redes"
od:
  mode: utility
  category: video-generation
---

# Reel director

Make a 9:16 reel that holds attention and sells, from a brief, with one spec
file and one command. Everything is driven by the spoken words: shots cut on
words, graphics land on words, captions follow words.

## Requirements

FFmpeg 6+, Python 3.10+, `pip install edge-tts`, Node 22.18+ with
`playwright` and a Chromium build. Optional for talking-head cleanup:
`faster-whisper` or `openai-whisper`.

## Workflow

1. **Brief.** Get: business and offer, audience, the one action you want
   (WhatsApp / link / call) and its exact contact, language and accent,
   brand assets (logo PNG with alpha or on black, intro sting, font), target
   length (30–45 s for ads). Ask only for what is missing.
2. **Script like a marketer.** 6–9 lines, one idea each:
   hook (first 2 s, a tension or a question, never the logo) → stakes/problem
   → mechanism (how it works, concrete names) → risk you remove → proof /
   trust → payoff → CTA with urgency. No invented numbers, prices or
   guarantees; mark any illustrative figure as such (the `bid` graphic says
   `EJEMPLO ILUSTRATIVO`). Write for the ear: short clauses, `…` for breaths.
3. **Footage.** Search licensed stock (e.g. Adobe Stock free tier, Mixkit)
   with concrete queries per line. Prefer 4K or 1080p-*wide* sources
   (a 720p landscape clip becomes 2.7x upscaled in 9:16 and looks soft),
   drone/aerial for scale, close-ups for emotion, motion in every shot.
   Never use watermarked previews. Keep a list of asset IDs and licenses.
4. **Write `reel.json`** (schema: `references/reel-spec.md`, worked example:
   `examples/auction-advisor/reel.json`). Aim for a cut every 1–2 s: give
   each line 2–3 shots split with `until` words. Vary `rate`/`pitch` per line
   (energetic hook and CTA, slower trust line) — a flat rate is what makes
   TTS sound robotic. Keep rates between -5% and +8%. Break long lines into
   breath groups with `|` (`"¿Te chocaron el carro? | [-2%] Tranquilo…"`):
   each phrase is read with its own intonation and a real pause, which is the
   biggest single step from "TTS" to "person".
   Voice: when the script mixes in English words (brand names, "upgrade",
   "WhatsApp", US city names) use a multilingual voice such as
   `en-US-AvaMultilingualNeural` / `en-US-AndrewMultilingualNeural`: they
   read Spanish naturally and say the English words in English, but with a
   foreign accent. When the client wants a local accent (e.g. es-CO), keep the
   local voice and respell the English words in `spoken`
   (`"upgrade": "ápgreid"`, `"Charlotte": "Sharlot"`).
5. **Render:** `python scripts/make_reel.py reel.json --work work/ --out reel.mp4`
   (`--from footage|overlay|mix|qa` to resume; shots and voice are cached).
6. **QA gate.** `make_reel.py` ends with `qa.py`. Fix every ERROR and re-run.
   Read every warning and decide. Then OPEN `work/qa/contact-sheet.png` and
   look: is the subject inside each crop (adjust `cx`), do callout points land
   on the subject, does each shot match
   its line, is every graphic readable over its shot? Automated checks do not
   replace looking.
7. **Deliver** with: what changed and why (marketing reasoning), stock
   licenses used, anything illustrative, and that platforms may require an
   AI-voice disclosure.

## Scripts

| script | does |
|---|---|
| `make_reel.py` | runs the whole pipeline below |
| `voiceover.py` | edge-tts per scene, per-line rate/pitch, word timings, pronunciation map |
| `build_footage.py` | word-timed layout → `timeline.json`; 9:16 crop, push-in/out, grade, vignette, grain; intro screen-blended over a plate; parallel + cached |
| `render_overlay.ts` | renders `assets/overlay-template.html` (pill, headline, logos, chips, checklist, steps, bid, callout, lowerthird, cta, karaoke captions) to PNG-alpha MOV; exports `layout.json` |
| `photo3d.ts` | turns client photos into 3D clips (Chromium CSS 3D): `flip` before→after timed with `--at`/`--turn`, `orbit` carousel, `tilt` floating card; use the clips as shots |
| `mix.py` | warm voice chain + room, ducked music, whooshes on cuts, sub hits, -14 LUFS; final H.264/AAC MP4 |
| `qa.py` | size/fps/duration, loudness and true peak, platform safe zones, overlaps, black/frozen frames, soft upscales, shot pacing, contact sheet |
| `transcribe.py` + `plan_cuts.py` | talking-head mode: word-level transcript → cut plan removing dead air, retakes, fillers |

## Hard rules

- Hook before logo. The intro sting goes after the first line.
- Every on-screen claim must be true for the business; no fabricated stats.
- Third-party logos (auction houses, brands) only to say where the business
  operates, never to imply partnership. Prefer the official files.
- Do not ship with QA errors. Do not ship without looking at the contact sheet.
