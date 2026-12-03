// Turn still photos into 3D motion clips (9:16) to cut into a reel like stock footage.
//
// Photos sit on cards in a real CSS 3D scene (perspective camera, depth, soft shadow, a gloss
// sweep across the paint) over a blurred, darkened copy of the photo, rendered frame by frame
// in headless Chromium and piped into FFmpeg. build_footage.py then grades and pushes in as usual.
//
// Modes:
//   flip   before.jpg after.jpg   card turns over from the "before" to the "after" photo
//   orbit  a.jpg b.jpg c.jpg ...  cards orbit the camera, each one swinging to the front in turn
//   tilt   photo.jpg              one card floats and swings slowly in 3D (parallax background)
// Append @<0-100> to a photo to set the horizontal crop centre (e.g. side.jpg@35).
//
// Usage (Node 22.18+ runs TypeScript directly):
//   node photo3d.ts flip --out flip.mp4 [--dur 5] [--fps 30] [--at 3.2] [--turn 1] before.jpg after.jpg
// For flip, --at is the second the card is edge-on (time it to the word that reveals the result)
// and --turn how long the turn takes; by default it turns through the middle third.
import { spawn } from "node:child_process";
import { writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, resolve } from "node:path";
import { pathToFileURL } from "node:url";

const W = 1080, H = 1920;
const require = createRequire(import.meta.url);

type Photo = { url: string; pos: number };

type Args = { mode: string; out: string; dur: number; fps: number; at: number; turn: number; photos: Photo[] };

function parse(): Args {
  const argv = process.argv.slice(2), rest: string[] = [];
  const opt: Record<string, string> = {};
  for (let i = 0; i < argv.length; i++) {
    if (argv[i].startsWith("--")) opt[argv[i].slice(2)] = argv[++i];
    else rest.push(argv[i]);
  }
  const [mode, ...files] = rest;
  const need = { flip: 2, orbit: 3, tilt: 1 }[mode as "flip"];
  if (!need) throw new Error("mode must be flip, orbit or tilt");
  if (files.length < need || (mode !== "orbit" && files.length !== need))
    throw new Error(`${mode} takes ${mode === "orbit" ? "3 or more photos" : need + " photo(s)"}`);
  if (!opt.out) throw new Error("--out is required");
  const photos = files.map((f) => {
    const m = f.match(/^(.*?)(?:@(\d+(?:\.\d+)?))?$/)!;
    return { url: pathToFileURL(resolve(m[1])).href, pos: m[2] ? Number(m[2]) : 50 };
  });
  const dur = Number(opt.dur ?? 5), at = Number(opt.at ?? dur / 2), turn = Number(opt.turn ?? dur * 0.36);
  if (at - turn / 2 < 0 || at + turn / 2 > dur) throw new Error("--at/--turn put the flip outside the clip");
  return { mode, out: resolve(opt.out), dur, fps: Number(opt.fps ?? 30), at, turn, photos };
}

function page({ mode, photos, at, turn, dur }: Args): string {
  const img = (p: Photo) => `<img src="${p.url}" style="object-position:${p.pos}% 50%">`;
  const n = photos.length;
  const cards = mode === "flip"
    ? `<div class="card c0"><div class="face">${img(photos[0])}<i></i></div>` +
      `<div class="face back">${img(photos[1])}<i></i></div></div>`
    : photos.map((p, i) => `<div class="card c${i}"><div class="face">${img(p)}<i></i></div></div>`).join("");
  const cw = mode === "orbit" ? 640 : 860;
  return `<!doctype html><html><head><style>
  *{margin:0;box-sizing:border-box}
  body{width:${W}px;height:${H}px;overflow:hidden;background:#000}
  #bg{position:absolute;inset:-120px;background:url('${photos[mode === "flip" ? 1 : 0].url}') center/cover;
      filter:blur(46px) brightness(.38) saturate(1.25)}
  #stage{position:absolute;inset:0;perspective:2100px;perspective-origin:50% 46%}
  #world{position:absolute;left:50%;top:48%;transform-style:preserve-3d}
  .card{position:absolute;width:${cw}px;height:${Math.round(cw * 16 / 9)}px;left:${-cw / 2}px;
        top:${-Math.round(cw * 8 / 9)}px;transform-style:preserve-3d}
  .face{position:absolute;inset:0;border-radius:30px;overflow:hidden;backface-visibility:hidden;
        box-shadow:0 60px 120px rgba(0,0,0,.65),0 0 0 2px rgba(255,255,255,.08)}
  .back{transform:rotateY(180deg)}
  img{width:100%;height:100%;object-fit:cover;display:block}
  i{position:absolute;inset:-40%;background:linear-gradient(105deg,transparent 42%,rgba(255,255,255,.22) 50%,transparent 58%);
    transform:translateX(var(--g,-60%))}
  #floor{position:absolute;left:0;right:0;bottom:0;height:520px;background:linear-gradient(transparent,rgba(0,0,0,.75))}
  </style></head><body><div id="bg"></div><div id="stage"><div id="world">${cards}</div></div><div id="floor"></div>
  <script>
  const ease = (x) => x < .5 ? 4*x*x*x : 1 - Math.pow(-2*x + 2, 3) / 2;
  const clamp = (x) => Math.max(0, Math.min(1, x));
  const N = ${n}, mode = "${mode}", T0 = ${(at - turn / 2) / dur}, TW = ${turn / dur};
  window.frame = (p) => {   // p: 0..1 through the clip
    const bg = document.getElementById('bg'), cards = [...document.querySelectorAll('.card')];
    bg.style.transform = 'translateX(' + (-30 + 60 * p) + 'px) scale(1.04)';
    if (mode === 'flip') {
      const f = ease(clamp((p - T0) / TW));                // the turn, timed by --at/--turn
      const lift = Math.sin(f * Math.PI);                  // card pulls back while it turns
      cards[0].style.transform = 'translateZ(' + (-260 * lift) + 'px) rotateX(' + (4 - 3 * p) + 'deg) rotateY(' +
        (-10 + 20 * p + 180 * f) + 'deg) rotateZ(' + (-1.2 + 2.4 * p) + 'deg)';
      cards[0].querySelectorAll('i').forEach((g, k) => g.style.setProperty('--g', (k ? -60 + 140 * clamp((p - T0 - TW) / .3)
        : -60 + 140 * clamp(p / Math.max(T0, .05))) + '%'));
      bg.style.backgroundImage = f > .5 ? "url('${photos[1]?.url}')" : "url('${photos[0].url}')";
    } else if (mode === 'orbit') {
      const R = 760, spin = -360 / N * (N - 1) * ease(p);  // ends with the last photo in front
      cards.forEach((c, i) => {
        const a = i * 360 / N + spin;
        c.style.transform = 'rotateY(' + a + 'deg) translateZ(' + R + 'px) rotateY(' + (-a * .35) + 'deg)';
        const front = Math.cos(a * Math.PI / 180);
        c.style.filter = 'brightness(' + (.45 + .55 * Math.max(0, front)) + ')';
      });
      document.getElementById('world').style.transform = 'translateZ(-760px) rotateX(-6deg)';
    } else {
      cards[0].style.transform = 'rotateY(' + (-14 + 28 * ease(p)) + 'deg) rotateX(' + (5 - 6 * p) + 'deg) translateZ(' +
        (-120 + 160 * p) + 'px)';
      cards[0].querySelector('i').style.setProperty('--g', (-60 + 130 * clamp((p - .2) / .6)) + '%');
      bg.style.transform = 'translateX(' + (40 - 80 * p) + 'px) scale(1.06)';
    }
  };
  </script></body></html>`;
}

async function main(): Promise<void> {
  const a = parse();
  const html = resolve(dirname(a.out), `.photo3d-${process.pid}.html`);
  writeFileSync(html, page(a));
  const { chromium } = require("playwright") as typeof import("playwright");
  const browser = await chromium.launch();
  const pg = await browser.newPage({ viewport: { width: W, height: H } });
  await pg.goto(pathToFileURL(html).href);
  await pg.evaluate(() => Promise.all([...document.images].map((i) => i.decode())));
  const n = Math.round(a.dur * a.fps);
  const ff = spawn("ffmpeg", ["-v", "error", "-y", "-f", "image2pipe", "-framerate", String(a.fps), "-i", "-",
    "-c:v", "libx264", "-crf", "15", "-preset", "medium", "-pix_fmt", "yuv420p", a.out], { stdio: ["pipe", "inherit", "inherit"] });
  for (let i = 0; i < n; i++) {
    await pg.evaluate((p) => (window as unknown as { frame: (p: number) => void }).frame(p), i / (n - 1));
    const buf = await pg.screenshot({ type: "jpeg", quality: 94 });
    if (!ff.stdin.write(buf)) await new Promise((r) => ff.stdin.once("drain", r));
  }
  ff.stdin.end();
  const code = await new Promise<number>((r) => ff.on("close", r));
  await browser.close();
  (await import("node:fs")).rmSync(html, { force: true });
  if (code !== 0) throw new Error(`ffmpeg exited with ${code}`);
  console.log(JSON.stringify({ ok: true, out: a.out, frames: n }));
}

main().catch((e) => { console.error(String(e)); process.exit(1); });
