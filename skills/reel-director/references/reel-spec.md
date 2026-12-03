# reel.json — spec reference

One JSON file describes one reel. Relative paths resolve from the spec's
folder; shot `file`s and the intro `plate` resolve from `stock_dir`.

```jsonc
{
  "title": "Short internal name",
  "size": [1080, 1920],          // default; 9:16 vertical
  "fps": 30,                     // default
  "gap": 0.25,                   // silence after each line (s)
  "end_hold": 3.0,               // extra time on the last scene (CTA)
  "captions_top": 1290,          // y of the karaoke captions (keep >= 200 px above the bottom UI zone)
  "stock_dir": "stock/",
  "voice": {
    "engine": "edge",            // edge-tts (free). Per-scene rate/pitch override these.
    "voice": "es-CO-SalomeNeural",
    "rate": "+4%", "pitch": "+0Hz",
    "spoken": {"IAA": "I A A"}  // on-screen spelling -> how the voice must say it
  },
  // or, for a human-sounding read: ElevenLabs (key from ELEVENLABS_API_KEY, never in the spec)
  // "voice": {"engine": "elevenlabs", "voice": "<voice_id>", "model": "eleven_multilingual_v2",
  //           "language": "es", "settings": {"stability": 0.6, "style": 0.2, "speed": 0.9}}
  // scene `rate` scales `speed`; `pitch` is ignored. Library voices need a paid ElevenLabs plan.
  // With "model": "eleven_v3", "direction": "[strong Colombian accent][warm, friendly]" steers
  // accent and mood of any voice (stability must be 0, 0.5 or 1 on v3).
  "brand": {"logo": "brand/logo.png", "font_display": "fonts/montserrat.woff2"},
  "music": {"file": "music/bed.wav", "gain_db": -15, "from": 0},
  "intro": {                     // optional logo sting on black
    "file": "brand/intro.mp4", "duration": 3.04, "vo_offset": 0.3, "gain_db": 2,
    "plate": {"file": "drone.mov", "start": 18}   // footage the black is replaced with
  },
  "scenes": [ /* see below */ ]
}
```

## Scenes

```jsonc
{
  "id": "hook",                          // unique
  "kind": "scene",                       // or "intro" (plays the intro clip; no shots)
  "say": "Mientras tú lo piensas… | otros ya están ganando dinero.",  // | = breath group; "[+6%,+2Hz] " prefix per phrase
  "rate": "+5%", "pitch": "+2Hz",        // optional delivery for this line
  "captions": true,                      // false when a big headline already carries the words
  "shots": [
    {"file": "aerial_lot.mov", "from": 1.0, "until": "ganando"},   // runs until that word is spoken
    {"file": "money.mp4", "from": 0, "cx": 0.5, "grade": "cine", "speed": 1}  // last shot: no until
  ],
  "graphics": [ /* see below */ ]
}
```

Shot fields: `file`, `from` (source seconds), `until` (spoken word, prefix
and accent-insensitive; `until_nth` picks a later occurrence), `cx` (horizontal
centre of the 9:16 crop, 0–1), `grade` (`cine` | `vivid` for paint/product/phone footage: denoise + sharpen + richer colour | `clean` for a presenter in a bright office | `danger` | `dark` | `none`),
`speed` (0.6 = slow motion; use on 50/60 fps sources).

## Graphics

Every graphic appears on the spoken word in `on` (or `at` seconds after the
scene starts) and leaves at the scene end, at the word in `until`, or never
with `"hold": true`. In text, `*word*` renders in the gold accent and `\n`
breaks a line. `top` is the y position in px.

| type | fields |
|---|---|
| `pill` | `text`, `top`=220 |
| `headline` | `text`, `size`=120, `top`=420, `style`: `gold`, `anim`: `scale`/`up`/`mask`, `glow`, `grow` (long words shrink to fit) |
| `logos` | `items`: [{`src`, `w`, `h`, `on`}], `top`=250, `caption`, `caption_sub`, `caption_on` |
| `chips` | `items`: [{`text`, `on`}], `tone`: `danger` (✕ red) / `ok` (✓ green), `top`=300 |
| `checklist` | `title`, `items`: [{`text`, `on`}], `top`=260 |
| `steps` | `items`: [{`text`, `on`}] → numbered pills sliding in, `top`=280 |
| `bid` | `on`, `win_on`, `from`, `to`, `cap`, `lot`, `currency`=`$`, `note`=`EJEMPLO ILUSTRATIVO`, `top`=990 |
| `callout` | point `x`,`y` on the subject (px in the 1080×1920 frame), `text`, `sub`, label `lx`,`ly`,`width`=460, `size`=58 (defaults to the side with more room) — check the point lands on the subject in the contact sheet |
| `lowerthird` | `title`, `sub`, `top`=1060, `icon`: `none` to drop the location pin |
| `icons` | `items`: [{`icon`, `text`, `on`}] → row of round gold badges, `top`=300, `size`=34 |
| `phone` | `title`, `sub`, `chat` (`[{text, me}]`, bubbles appear one by one) or `image` (a screenshot), `avatar` (defaults to brand logo), `top`=250 |
| `cta` | `on`, `button`, `detail`, `handle`, `logo` (defaults to brand logo), `icon`: `none` to drop the WhatsApp glyph |

Icons (`icon` on `pill`, `chips` / `steps` items, `icons` items, `lowerthird`; `detail_icon` on `cta`):
`wrench hammer spray sander tape palette sparkle star car crash shield clock phone pin check chat money`.

## Safe zones (checked by qa.py)

On 1080×1920 the platform UI covers the top 200 px, the bottom 380 px and,
below y=860, a 120 px column of action buttons on the right. Keep every graphic and the captions inside the
remaining area; `qa.py` fails the reel otherwise.

## Camera moves and themes

- `shade` (top level, default 1): strength of the dark top/bottom gradient behind the graphics; lower it (e.g. 0.3) for a bright presenter shot whose wall logo must stay visible.

- Shot `move`: `crash` (snap zoom-in, then a slow creep), `dolly` (strong push-in), `pan` (lateral slide). Omit it for the default gentle push in/out.
- `brand.theme`: `chrome` swaps the gold palette of every graphic for silver (for black/silver marks); `tech` is a HUD look: dark glass panels with cut corners and a neon-blue edge, blue icons, uppercase captions with the spoken word boxed; `chrome-tech` is the same HUD in polished silver (chrome edges, chrome caption box). Omit it to keep gold.
- An intro clip with no audio track is fine: the mix simply skips its sound.
