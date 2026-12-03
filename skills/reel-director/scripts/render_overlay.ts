// Render the transparent graphics layer of a reel and export layout boxes for QA.
//
// Reads <work>/timeline.json, injects it into assets/overlay-template.html,
// renders every frame with headless Chromium (Playwright) and pipes PNGs into
// FFmpeg as a PNG-in-MOV with alpha. Also samples element boxes every 0.25 s
// into <work>/layout.json so qa.py can check safe zones and overlaps.
//
// Usage (Node 22.18+ runs TypeScript directly):
//   node render_overlay.ts --work work/ [--stills 1.5,8,20]
import { spawn } from "node:child_process";
import { readFileSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

type Box = { id: string; x: number; y: number; w: number; h: number };
type Timeline = { duration: number; fps: number; brand?: { theme?: string } };

// brand.theme restyles the template: `colors` swap the gold palette, `css` is appended to its stylesheet.
// "chrome" suits silver/black marks; "tech" is a cool HUD look (glass panels, cut corners, boxed caption word).
type Theme = { colors: Record<string, string>; css?: string };
const CHROME = { "#fff3c4": "#ffffff", "#f2c86a": "#dfe3e8", "#c8942f": "#8e96a1", "#f7dd95": "#f2f4f7",
  "#8a5d18": "#454b54", "#fff1bf": "#ffffff", "#e2b453": "#b8bfc8", "#f6cf6b": "#e4e8ed", "#cdbf9f": "#c4c8cd",
  "246,214,130": "222,228,236" };
const CUT = "clip-path:polygon(16px 0,100% 0,100% calc(100% - 16px),calc(100% - 16px) 100%,0 100%,0 16px)";
const THEMES: Record<string, Theme> = {
  chrome: { colors: CHROME },
  tech: {
    colors: { "#fff3c4": "#ffffff", "#f2c86a": "#bfeeff", "#c8942f": "#38b6ff", "#f7dd95": "#e8f8ff", "#8a5d18": "#1c64a8",
      "#fff1bf": "#ffffff", "#e2b453": "#4cc3ff", "#f6cf6b": "#5ed4ff", "#cdbf9f": "#a9bccf", "246,214,130": "110,205,255",
      "242,200,106": "90,200,255", "255,240,200": "190,235,255" },
    css: `.pill{border-radius:6px;background:linear-gradient(90deg,rgba(4,14,26,.86),rgba(4,14,26,.62));
  border:2px solid rgba(90,200,255,.8);box-shadow:0 0 26px rgba(60,180,255,.35),inset 0 0 18px rgba(60,180,255,.14);${CUT}}
.card,.chip,.chip.ok{border-radius:6px;background:linear-gradient(135deg,rgba(6,18,32,.9),rgba(3,9,18,.92));
  border:2px solid rgba(90,200,255,.75);box-shadow:0 0 30px rgba(60,180,255,.3),inset 0 0 22px rgba(60,180,255,.12);${CUT}}
.x,.chip.ok .x{background:linear-gradient(135deg,#5ed4ff,#1c64a8);border-radius:8px}
.tick{border-radius:10px;color:#04101c;background:linear-gradient(135deg,#e8f8ff,#4cc3ff 55%,#1c64a8)}
.row{border-top:1px solid rgba(90,200,255,.3)}
#caps{text-transform:uppercase;font-size:66px;letter-spacing:.02em}
#caps span.on{color:#04101c;background:#4cc3ff;-webkit-text-stroke:0;padding:0 .14em;border-radius:6px;
  box-shadow:0 0 26px rgba(76,195,255,.65)}` },
};

const require = createRequire(import.meta.url);
const here = dirname(fileURLToPath(import.meta.url));

function arg(name: string, fallback?: string): string | undefined {
  const i = process.argv.indexOf(name);
  return i >= 0 ? process.argv[i + 1] : fallback;
}

async function main(): Promise<void> {
  const work = resolve(arg("--work") ?? "");
  if (!arg("--work")) throw new Error("--work is required");
  let playwright: typeof import("playwright");
  try {
    playwright = require("playwright");
  } catch {
    throw new Error("playwright is not installed: npm i -g playwright (and a Chromium build)");
  }
  const tl = JSON.parse(readFileSync(resolve(work, "timeline.json"), "utf8")) as Timeline;
  let template = readFileSync(resolve(here, "../assets/overlay-template.html"), "utf8");
  const theme = tl.brand?.theme;
  if (theme && !THEMES[theme]) throw new Error(`unknown brand.theme ${theme} (have: ${Object.keys(THEMES).join(", ")})`);
  if (theme) {
    for (const [from, to] of Object.entries(THEMES[theme].colors)) template = template.split(from).join(to);
    template = template.replace("</style>", (THEMES[theme].css ?? "") + "\n</style>");
  }
  const page_html = template.replace("/*__DATA__*/", `window.TL = ${JSON.stringify(tl)};`);
  const htmlPath = resolve(work, "overlay.html");
  writeFileSync(htmlPath, page_html);

  const browser = await playwright.chromium.launch();
  const [w, h] = (tl as unknown as { size: [number, number] }).size;
  const page = await browser.newPage({ viewport: { width: w, height: h } });
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("file://" + htmlPath);
  await page.evaluate(() => (window as unknown as { timelineReady: Promise<boolean> }).timelineReady);
  if (errors.length) throw new Error("overlay page error: " + errors.join("; "));

  const render = (t: number) =>
    page.evaluate((x) => (window as unknown as { renderFrame: (t: number) => void }).renderFrame(x), t);
  const stills = arg("--stills");
  if (stills) {
    for (const s of stills.split(",").map(Number)) {
      await render(s);
      await page.screenshot({ path: resolve(work, `still-${s.toFixed(2)}.png`), omitBackground: true });
    }
    await browser.close();
    return;
  }

  const layout: { t: number; boxes: Box[] }[] = [];
  for (let t = 0; t < tl.duration; t += 0.25) {
    const boxes = await page.evaluate(
      (x) => (window as unknown as { layoutAt: (t: number) => Box[] }).layoutAt(x), t);
    layout.push({ t: Math.round(t * 100) / 100, boxes });
  }
  writeFileSync(resolve(work, "layout.json"), JSON.stringify(layout));

  const out = resolve(work, "overlay.mov");
  const ff = spawn("ffmpeg", ["-v", "error", "-y", "-f", "image2pipe", "-framerate", String(tl.fps),
    "-c:v", "png", "-i", "-", "-c:v", "png", "-pix_fmt", "rgba", out], { stdio: ["pipe", "inherit", "inherit"] });
  const n = Math.round(tl.duration * tl.fps);
  const t0 = Date.now();
  for (let i = 0; i < n; i++) {
    await render(i / tl.fps);
    const buf = await page.screenshot({ type: "png", omitBackground: true });
    if (!ff.stdin.write(buf)) await new Promise((r) => ff.stdin.once("drain", r));
    if (i % 300 === 0) console.log(`overlay frame ${i}/${n} ${((Date.now() - t0) / 1000).toFixed(0)}s`);
  }
  ff.stdin.end();
  const code: number = await new Promise((r) => ff.on("close", r));
  await browser.close();
  if (errors.length) throw new Error("overlay page error: " + errors.join("; "));
  if (code !== 0) throw new Error(`ffmpeg exited with ${code}`);
  console.log(JSON.stringify({ ok: true, overlay: out, frames: n }));
}

main().catch((e: Error) => {
  console.log(JSON.stringify({ ok: false, error: e.message }));
  process.exit(1);
});
