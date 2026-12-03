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

// brand.theme swaps the template's gold palette; "chrome" suits silver/black marks
const THEMES: Record<string, Record<string, string>> = {
  chrome: { "#fff3c4": "#ffffff", "#f2c86a": "#dfe3e8", "#c8942f": "#8e96a1", "#f7dd95": "#f2f4f7",
    "#8a5d18": "#454b54", "#fff1bf": "#ffffff", "#e2b453": "#b8bfc8", "#f6cf6b": "#e4e8ed", "#cdbf9f": "#c4c8cd",
    "246,214,130": "222,228,236" },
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
  for (const [from, to] of Object.entries(theme ? THEMES[theme] : {})) template = template.split(from).join(to);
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
