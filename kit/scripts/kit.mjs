#!/usr/bin/env node
// launch-kit CLI. All output is short on purpose: every line printed here is
// read by Claude, so no progress bars, no render logs.
//
//   node scripts/kit.mjs status                 scene table: frames, start, status, cache, VO budget, DEAD AIR, LAYOUT, HARD-CODED TEXT
//   node scripts/kit.mjs still s02 90 [s03 0]   small JPEG stills (40% scale) → out/stills/
//   node scripts/kit.mjs scene s02 [s03]        render scenes if changed, then report empty-frame runs
//   node scripts/kit.mjs seams                  (also BARE STAGE: nothing on screen 10 frames either side of a cut)
//   node scripts/kit.mjs seams                  compare the last frame of each scene with the first of the next
//   node scripts/kit.mjs check                  all checks in one pass, before rendering: status, what is really drawn (CUT OFF TEXT,
//                                               AT THE EDGE, LINE NOT HELD, SMALL TEXT), seams, one contact sheet → out/stills/sheet.jpg
//   node scripts/kit.mjs build                  render changed scenes, stitch, mux audio, verify
//
// Env: REMOTION_BROWSER (path to Chrome if the download is blocked), SCALE (still scale, default 0.4), CONCURRENCY, PRESET (x264, default veryfast; use slow for delivery)
import { bundle } from "@remotion/bundler";
import { renderFrames, renderMedia, renderStill, selectComposition } from "@remotion/renderer";
import { createHash } from "node:crypto";
import { execFileSync } from "node:child_process";
import { existsSync, lstatSync, mkdirSync, readFileSync, readdirSync, renameSync, writeFileSync, rmSync } from "node:fs";
import { cpus } from "node:os";
import path from "node:path";
import { hardCodedText, report as textReport } from "./text-check.mjs";
import { allowedRoots, guardWebpack } from "./bundle-guard.mjs";
import { judge, STEP } from "./audit.mjs";

const ROOT = process.cwd();
const OUT = path.join(ROOT, "out");
const SCENES_DIR = path.join(OUT, "scenes");
const spec = JSON.parse(readFileSync("video.json", "utf8"));
// video.json is written by the agent and this script may run outside its sandbox: scene ids and component names
// become file paths and ffmpeg concat entries, so only plain names and whole frame counts get through.
const NAME = /^[A-Za-z0-9_-]{1,40}$/;
if (!Array.isArray(spec.scenes) || !spec.scenes.length) { console.error("error: video.json has no scenes"); process.exit(1); }
for (const s of spec.scenes) {
  if (!NAME.test(String(s.id)) || !NAME.test(String(s.component)) || !Number.isInteger(s.frames) || s.frames <= 0) {
    console.error(`error: scene ${JSON.stringify(s.id)}: id and component must be letters, digits, - or _ (≤ 40), frames a positive whole number`);
    process.exit(1);
  }
}
const { fps } = spec.meta;
if (!Number.isInteger(fps) || fps <= 0 || fps > 120) { console.error("error: meta.fps must be a whole number 1-120"); process.exit(1); }
const total = spec.scenes.reduce((n, s) => n + s.frames, 0);
const [cmd = "status", ...args] = process.argv.slice(2);
const browserExecutable = process.env.REMOTION_BROWSER || null; // set if Chrome download is blocked
const concurrency = Number(process.env.CONCURRENCY) || Math.max(1, cpus().length);

// ---------- cache ----------
const readAll = (dir) =>
  readdirSync(dir, { withFileTypes: true }).flatMap((e) =>
    e.isDirectory() ? readAll(path.join(dir, e.name)) : [readFileSync(path.join(dir, e.name))]
  );
const libHash = createHash("sha256");
for (const b of readAll("src/lib")) libHash.update(b);
const LIB = libHash.digest("hex");

const sceneHash = (s) => {
  const h = createHash("sha256");
  const file = `src/scenes/${s.component}.tsx`;
  h.update(JSON.stringify({ s: { ...s, status: undefined, vo: undefined }, brand: spec.brand, meta: spec.meta, shared: spec.shared }));
  h.update(LIB);
  if (existsSync(file)) h.update(readFileSync(file));
  return h.digest("hex").slice(0, 12);
};
const cached = (s) => path.join(SCENES_DIR, `${s.id}.${sceneHash(s)}.mp4`);
const isCached = (s) => existsSync(cached(s));

// ---------- helpers ----------
const find = (id) => {
  const s = spec.scenes.find((x) => x.id === id);
  if (!s) throw new Error(`no scene "${id}" in video.json (have: ${spec.scenes.map((x) => x.id).join(", ")})`);
  return s;
};
let serveUrl;
// the scenes may import only from this folder and the packages (bundle-guard.mjs)
const getBundle = async () => (serveUrl ??= await bundle({
  entryPoint: path.join(ROOT, "src/index.ts"), onProgress: () => {}, webpackOverride: guardWebpack(allowedRoots(ROOT)),
}));
// Each bundle is a ~75 MB copy of the project in the temp folder: remove it when the command ends, or a day of renders fills the disk.
process.on("exit", () => { if (serveUrl && !/^https?:/.test(serveUrl)) rmSync(serveUrl, { recursive: true, force: true }); });
const comp = async (id) => selectComposition({ serveUrl: await getBundle(), id, logLevel: "error", browserExecutable });

const renderScene = async (s) => {
  if (isCached(s)) return console.log(`${s.id} cached`);
  const t = Date.now();
  mkdirSync(SCENES_DIR, { recursive: true });
  for (const f of readdirSync(SCENES_DIR)) if (f.startsWith(`${s.id}.`)) rmSync(path.join(SCENES_DIR, f)); // drop stale versions
  await renderMedia({
    // frames captured as PNG (JPEG blurred text edges) and kept near-lossless: the only real encode is the final one
    composition: await comp(s.id), serveUrl: await getBundle(), codec: "h264", crf: 8, imageFormat: "png",
    pixelFormat: "yuv420p", muted: true, concurrency, logLevel: "error", outputLocation: cached(s), browserExecutable,
  });
  console.log(`${s.id} rendered ${s.frames}f in ${((Date.now() - t) / 1000).toFixed(1)}s`);
};

// Runs of frames that are just background (luma range < 8) longer than `min` frames.
const emptyRuns = (file, min = 20) => {
  const csv = execFileSync("ffprobe", ["-v", "error", "-f", "lavfi", "-i", `movie=${file},signalstats`,
    "-show_entries", "frame_tags=lavfi.signalstats.YMIN,lavfi.signalstats.YMAX", "-of", "csv=p=0"], { maxBuffer: 1 << 26 }).toString();
  const empty = csv.trim().split("\n").map((l) => { const [a, b] = l.split(",").map(Number); return Math.abs(b - a) < 8; });
  const runs = [];
  for (let i = 0, st = -1; i <= empty.length; i++) {
    if (empty[i] && st < 0) st = i;
    if (!empty[i] && st >= 0) { if (i - st > min) runs.push(`${st}-${i - 1}`); st = -1; }
  }
  return runs;
};

const probe = (file) =>
  JSON.parse(execFileSync("ffprobe", ["-v", "error", "-select_streams", "v:0", "-count_frames",
    "-show_entries", "stream=nb_read_frames,r_frame_rate,pix_fmt,color_range:format=duration", "-of", "json", file]).toString());

// Where each voice line ends inside its scene (frames), from public/audio/vo/timing.json and the clips.
const voEnds = () => {
  const t = "public/audio/vo/timing.json";
  if (!existsSync(t)) return {};
  const ends = {};
  for (const ln of JSON.parse(readFileSync(t, "utf8"))) {
    // written by the agent: only its own clips, never a path elsewhere
    if (!/^public\/audio\/vo\/[A-Za-z0-9_-]{1,40}\.mp3$/.test(String(ln.file))) continue;
    const st = lstatSync(ln.file, { throwIfNoEntry: false });
    if (!st?.isFile() || st.nlink !== 1 || lstatSync("public/audio/vo").isSymbolicLink() || lstatSync("public/audio").isSymbolicLink() || lstatSync("public").isSymbolicLink()) continue;
    let secs;
    try { secs = Number(execFileSync("ffprobe", ["-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", ln.file], { timeout: 15000 }).toString()); } catch { continue; }
    if (!Number.isFinite(secs)) continue;
    ends[ln.scene] = Math.max(ends[ln.scene] ?? 0, Number(ln.frame) + Math.round(secs * fps));
  }
  return ends;
};

// Layout problems the style's code can't fix by itself (each printed as LAYOUT; fix them before the build).
const layoutProblems = () => {
  const out = [];
  return out;
};

// ---------- commands ----------
const status = () => (spec.meta.voice === false ? readStatus() : voiceStatus());

// The narrator's pace (inputs/voice.json, written by the server for the voice that reads this video):
// seconds a word plus seconds a full stop; without it, the old 2.6 words a second.
const PACE = (() => {
  try { return JSON.parse(readFileSync("inputs/voice.json", "utf8")); } catch { return {}; }
})();
const WORD_S = PACE.wordSeconds ?? 1 / 2.6, STOP_S = PACE.stopSeconds ?? 0, AIR_S = PACE.airSeconds ?? 0.3;
const MAX_PAUSE_S = PACE.maxPauseSeconds ?? 2.0;
const saySeconds = (text) => {
  const words = text ? text.trim().split(/\s+/).length : 0;
  const stops = Math.max(1, (text.match(/[.!?…]+(?=\s|$)/g) || []).length);
  return words ? words * WORD_S + (stops - 1) * STOP_S : 0;
};
const wordBudget = (secs) => Math.max(1, Math.floor((Math.max(0, secs - AIR_S) + STOP_S) / (WORD_S + STOP_S / 8) + (STOP_S ? 0 : 0.5)));

// Scenes (all but the last) that run on more than MAX_PAUSE_S after their voice line ends: a pause under the
// music up to then is fine (the voice is never slowed to fill it); more sounds like a mistake. `build`
// refuses while any is left.
const deadAir = () => {
  if (spec.meta.voice === false) return [];
  const ends = voEnds();
  return spec.scenes.slice(0, -1).filter((s) => ends[s.id] !== undefined && s.frames - ends[s.id] > MAX_PAUSE_S * fps).map((s) =>
    `${s.id}: ${((s.frames - ends[s.id]) / fps).toFixed(1)} s with no voice after its line (up to ${MAX_PAUSE_S} s is fine); write a fuller line for the scene's time, or end the scene sooner (${ends[s.id] + Math.round(MAX_PAUSE_S * fps)} frames at most) and give the freed frames to a product scene`);
};

// Big text drawn around the headline look: every headline (problem line, punch line, title over a scene, gather
// line, closer) takes its type from house's problemText / headText (FocusText) or problemAt / headAt, never from
// HEAD, brand.font or a font name of its own. Product screens may keep the site's type: big numbers and titles
// inside a mockup carry `/* ui */` on their line. `build` refuses while any is left.
const KIT_FILES = new Set(["house.tsx", "look.tsx", "cine.tsx", "motion.ts", "fx.tsx", "ui.tsx", "appkit.tsx", "tour.tsx", "fonts.ts", "fonts.gen.ts", "spec.ts", "exit.tsx", "scenes.tsx"]);
const headlineType = () => {
  const out = [];
  const walk = (d) => {
    if (!existsSync(d)) return;
    for (const e of readdirSync(d, { withFileTypes: true })) {
      const f = path.join(d, e.name);
      if (e.isDirectory()) walk(f);
      else if (/\.tsx?$/.test(e.name) && !(d === "src/lib" && KIT_FILES.has(e.name))) {
        readFileSync(f, "utf8").split("\n").forEach((line, i) => {
          if (/\/\*\s*ui\s*\*\//.test(line)) return;
          const looked = /problemText|headText|problemAt|headAt|keyStyle|\{\.\.\.type\}/.test(line);
          if (looked) return;
          const focus = /<FocusText\b/.test(line) && /\bfont=/.test(line);
          const big = [...line.matchAll(/font(?:Size)?:\s*(\d+(?:\.\d+)?)/g)].some((m) => Number(m[1]) >= 48) && /font(?:Family)?\s*[:=]\s*(HEAD|H\.head|brand\.font|["'{])/.test(line) && !/fontWeight:\s*[^,]*mono/i.test(line);
          if (focus || big) out.push(`${f}:${i + 1}: big text outside the headline look; use problemText(size) for a problem/hook line, headText(size) (FocusText) or headAt/problemAt (a div) otherwise; or mark a number/title inside a product screen with /* ui */`);
        });
      }
    }
  };
  walk("src");
  return out;
};

// A follow camera (fx camAt) works from the top-left corner: its `.transform` without that origin lands off target.
const cameraOrigin = () => {
  const out = [];
  const walk = (d) => {
    if (!existsSync(d)) return;
    for (const e of readdirSync(d, { withFileTypes: true })) {
      const f = path.join(d, e.name);
      if (e.isDirectory()) { walk(f); continue; }
      if (!/\.tsx?$/.test(e.name)) continue;
      const lines = readFileSync(f, "utf8").split("\n");
      const cams = lines.flatMap((l) => [...l.matchAll(/(?:const|let)\s+(\w+)\s*=\s*camAt\(\s*\w+\s*,/g)].map((m) => m[1]));
      lines.forEach((l, i) => {
        const near = lines.slice(Math.max(0, i - 1), i + 2).join(" ");
        if (cams.some((c) => new RegExp(`\\b${c}\\.transform\\b`).test(l)) && !/transformOrigin/.test(near))
          out.push(`${f}:${i + 1}: camAt's .transform without its origin lands off target; spread .style instead (style={{ ...cam.style }})`);
      });
    }
  };
  walk("src");
  return out;
};

const voiceStatus = () => {
  let start = 0;
  console.log("id   start  frames  status    cache  VO(words/budget)  name");
  for (const s of spec.scenes) {
    const words = s.vo ? s.vo.trim().split(/\s+/).length : 0;
    const budget = wordBudget(s.frames / fps);
    const over = s.vo && saySeconds(s.vo) > s.frames / fps - AIR_S + Math.max(0.05, WORD_S / 2);
    const vo = `${words}/${budget}${over ? " OVER" : ""}`;
    console.log(`${s.id.padEnd(4)} ${String(start).padStart(5)}  ${String(s.frames).padStart(6)}  ${s.status.padEnd(8)}  ${isCached(s) ? "yes" : "no "}    ${vo.padEnd(16)}  ${s.name}`);
    start += s.frames;
  }
  console.log(`total ${total}f = ${(total / fps).toFixed(3)}s`);
  for (const q of deadAir()) console.log(`DEAD AIR ${q}`);
  for (const l of layoutProblems()) console.log(`LAYOUT ${l}`);
  for (const l of headlineType()) console.log(`HEADLINE TYPE ${l}`);
  for (const l of cameraOrigin()) console.log(`CAMERA ${l}`);
  printHardCoded();
};

// With no voice (meta.voice false) the on-screen words carry the story: each scene must hold long enough to
// read them, about 3 words a second plus a second to take it in.
const READ_WPS = 3;
const wordsIn = (v) =>
  typeof v === "string" ? v.trim().split(/\s+/).filter(Boolean).length
  : Array.isArray(v) ? v.reduce((n, x) => n + wordsIn(x), 0)
  : v && typeof v === "object" ? Object.values(v).reduce((n, x) => n + wordsIn(x), 0)
  : 0;
const readStatus = () => {
  let start = 0;
  const long = [];
  console.log("id   start  frames  status    cache  READ TIME(words/fits)  name");
  for (const s of spec.scenes) {
    const words = wordsIn(s.props);
    const fits = Math.max(1, Math.floor((s.frames / fps - 1) * READ_WPS));
    const read = `${words}/${fits}${words > fits ? " OVER" : ""}`;
    console.log(`${s.id.padEnd(4)} ${String(start).padStart(5)}  ${String(s.frames).padStart(6)}  ${s.status.padEnd(8)}  ${isCached(s) ? "yes" : "no "}    ${read.padEnd(21)}  ${s.name}`);
    if (words > fits) long.push(`${s.id}: ${words} words on screen in ${(s.frames / fps).toFixed(1)} s (fits ${fits}); cut words or lengthen the scene to ${Math.ceil((words / READ_WPS + 1) * fps)} frames`);
    start += s.frames;
  }
  console.log(`total ${total}f = ${(total / fps).toFixed(3)}s`);
  for (const l of long) console.log(`TOO MUCH TO READ ${l}`);
  for (const l of cameraOrigin()) console.log(`CAMERA ${l}`);
  printHardCoded();
};

// Words typed into scene code instead of video.json aren't proper fields in the app's edit section (it lists
// video.json). With TEXT_CHECK=strict (the hosted app's runs) `build` refuses while any is left; otherwise a warning.
const STRICT_TEXT = process.env.TEXT_CHECK === "strict";
const hardCoded = () => {
  try {
    return textReport(hardCodedText(ROOT, spec.scenes.map((s) => String(s.component))));
  } catch (e) {
    return [`text check skipped: ${String(e.message).split("\n")[0]}`];
  }
};
const printHardCoded = () => { for (const ln of hardCoded()) console.log(ln); };

const still = async () => {
  if (args.length < 2 || args.length % 2) throw new Error("usage: still <sceneId> <frame> [<sceneId> <frame> ...]");
  const scale = Number(process.env.SCALE) || 0.4;
  mkdirSync(path.join(OUT, "stills"), { recursive: true });
  for (let i = 0; i < args.length; i += 2) {
    const s = find(args[i]), frame = Math.min(Number(args[i + 1]), s.frames - 1);
    const output = path.join(OUT, "stills", `${s.id}-${frame}.jpg`);
    await renderStill({ composition: await comp(s.id), serveUrl: await getBundle(), frame, scale, imageFormat: "jpeg", jpegQuality: 70, output, logLevel: "error", browserExecutable });
    console.log(output);
  }
};

const scene = async () => {
  if (!args.length) throw new Error("usage: scene <sceneId> [...]");
  for (const id of args) {
    const s = find(id);
    await renderScene(s);
    const runs = emptyRuns(cached(s));
    console.log(`${s.id} check: ${runs.length ? `empty frames ${runs.join(", ")}` : "ok"}`);
  }
};

// Every STEP-th frame of each scene measured in the browser (src/lib/audit.tsx), kept per scene version in
// out/audit. An older video whose Root has no audit reports nothing and is left alone.
const audit = async () => {
  const dir = path.join(OUT, "audit"); mkdirSync(dir, { recursive: true });
  const sheetDir = path.join(OUT, "stills"); mkdirSync(sheetDir, { recursive: true });
  const all = [];
  for (const s of spec.scenes) {
    const key = path.join(dir, `${s.id}.${sceneHash(s)}.json`);
    const shots = [0.3, 0.62, 0.92].map((k) => Math.round((s.frames * k) / STEP) * STEP).filter((f) => f < s.frames);
    if (!existsSync(key) || shots.some((f) => !existsSync(path.join(sheetDir, `sheet-${s.id}-${f}.jpg`)))) {
      const samples = [];
      await renderFrames({
        composition: await comp(s.id), serveUrl: await getBundle(), inputProps: {}, imageFormat: "jpeg", jpegQuality: 75, scale: 0.4,
        outputDir: null, everyNthFrame: STEP, concurrency, muted: true, logLevel: "error", browserExecutable, envVariables: { LF_AUDIT: "1" },
        onStart: () => {}, onFrameUpdate: () => {},
        onFrameBuffer: (buf, f) => { if (shots.includes(f)) writeFileSync(path.join(sheetDir, `sheet-${s.id}-${f}.jpg`), buf); },
        onBrowserLog: ({ text }) => { if (text.startsWith("LFAUDIT ")) { try { samples.push(JSON.parse(text.slice(8))); } catch {} } },
      });
      for (const f of readdirSync(dir)) if (f.startsWith(`${s.id}.`)) rmSync(path.join(dir, f));
      const byFrame = new Map(samples.map((m) => [m.f, m])); // the last measure of a frame (after fonts)
      writeFileSync(key, JSON.stringify([...byFrame.values()].sort((a, b) => a.f - b.f)));
    }
    all.push({ id: s.id, frames: s.frames, samples: JSON.parse(readFileSync(key, "utf8")), shots });
  }
  return { ...judge(all, fps), shots: all.flatMap((s) => s.shots.map((f) => [s.id, f])) };
};

// Everything that can be wrong, found in one pass and before any scene is rendered, so all of it is fixed together.
const check = async () => {
  status();
  const { problems, notes, shots } = await audit();
  for (const l of [...problems, ...notes]) console.log(l);
  const files = shots.map(([id, f]) => path.join(OUT, "stills", `sheet-${id}-${f}.jpg`)).filter(existsSync);
  if (files.length) {
    const sheet = path.join(OUT, "stills", "sheet.jpg"), w = 480, h = Math.round((480 * spec.meta.height) / spec.meta.width / 2) * 2;
    const ins = files.flatMap((f) => ["-i", f]);
    const layout = files.map((_, i) => `${(i % 3) * w}_${Math.floor(i / 3) * h}`).join("|");
    const graph = files.map((_, i) => `[${i}:v]scale=${w}:${h}[v${i}]`).join(";") + (files.length > 1
      ? `;${files.map((_, i) => `[v${i}]`).join("")}xstack=inputs=${files.length}:layout=${layout}:fill=black[o]` : ";[v0]null[o]");
    execFileSync("ffmpeg", ["-y", "-v", "error", ...ins, "-filter_complex", graph, "-map", "[o]", "-frames:v", "1", sheet]);
    console.log(`${sheet} (3 a row): ${shots.map(([id, f]) => `${id} ${f}`).join(", ")}`);
  }
  await seams();
  console.log(problems.length ? `check: ${problems.length} to fix. Fix them all (and what the sheet shows), then check once more` : "check: ok, build next");
};

const build = async () => {
  const quiet = deadAir();
  if (quiet.length) {
    for (const q of quiet) console.log(`DEAD AIR ${q}`);
    console.log("build refused: fix every DEAD AIR line first (the voice must carry each scene to its cut)");
    process.exitCode = 1;
    return;
  }
  const type = headlineType();
  if (type.length) {
    for (const l of type) console.log(`HEADLINE TYPE ${l}`);
    console.log("build refused: give every headline the video's look first (house problemText / headText, KIT.md)");
    process.exitCode = 1;
    return;
  }
  const typed = STRICT_TEXT ? hardCoded().filter((l) => l.startsWith("HARD-CODED TEXT")) : [];
  if (typed.length) {
    for (const l of typed) console.log(l);
    console.log("build refused: every word on screen must be editable. Move each HARD-CODED TEXT into the scene's props (or `shared`) in video.json, label it in the scene's `labels`, and read it from props");
    process.exitCode = 1;
    return;
  }
  if (STRICT_TEXT) { // a new video by the agent; a person's edit of an older one is never refused
    const bad = [...cameraOrigin().map((l) => `CAMERA ${l}`), ...(await audit()).problems];
    if (bad.length) {
      for (const l of bad) console.log(l);
      console.log("build refused: fix every line above together, then build again");
      process.exitCode = 1;
      return;
    }
  }
  for (const s of spec.scenes) await renderScene(s); // anything Lambda didn't do
  const list = path.join(OUT, "concat.txt");
  writeFileSync(list, spec.scenes.map((s) => `file '${cached(s)}'`).join("\n"));
  const p = probe(cached(spec.scenes[0])).streams[0];
  const fullRange = p.pix_fmt === "yuvj420p" || p.color_range === "pc";
  const vf = (fullRange ? "scale=in_range=full:out_range=limited," : "") + "format=yuv420p";
  const mix = ["public/audio/mix.wav", "public/audio/mix.mp3"].find(existsSync);
  const final = path.join(OUT, "final.mp4");
  execFileSync("ffmpeg", ["-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", list, ...(mix ? ["-i", mix] : []),
    "-vf", vf, "-c:v", "libx264", "-crf", "14", "-preset", process.env.PRESET || "slow", "-tune", "animation",
    "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv",
    ...(mix ? ["-map", "0:v", "-map", "1:a", "-c:a", "aac", "-b:a", "192k", "-t", String(total / fps)] : ["-an"]),
    "-movflags", "+faststart", final]);
  const f = probe(final);
  const v = f.streams[0];
  // a blank stretch in the stitched film is a hand-off with nothing on screen: never OK
  const blank = emptyRuns(final, 3).map((r) => r.split("-").map((n) => (Number(n) / fps).toFixed(2) + "s").join("-"));
  const ok = Number(v.nb_read_frames) === total && v.pix_fmt === "yuv420p" && !blank.length;
  printHardCoded();
  console.log(`final ${final}: ${v.nb_read_frames}/${total}f ${v.r_frame_rate} ${v.pix_fmt} ${Number(f.format.duration).toFixed(3)}s audio:${mix ? "yes" : "none"} ${ok ? "OK" : "MISMATCH"}`);
  if (blank.length) console.log(`blank frames (nothing on screen) at ${blank.join(", ")}: overlap the outgoing and incoming scene so something is always visible, then build again`);
};


// Connected cuts: the last frame of scene N and the first frame of scene N+1 should be identical.
// Renders both as PNG, diffs them with ffmpeg and prints one line per cut; on a jump it writes
// out/stills/seam-<a>-<b>.png (last | first | difference) to look at.
const seams = async () => {
  const scale = Number(process.env.SCALE) || 0.4;
  const dir = path.join(OUT, "stills"); mkdirSync(dir, { recursive: true });
  for (let i = 0; i < spec.scenes.length - 1; i++) {
    const a = spec.scenes[i], b = spec.scenes[i + 1];
    const fa = path.join(dir, `seam-${a.id}-last.png`), fb = path.join(dir, `seam-${b.id}-first.png`);
    await renderStill({ composition: await comp(a.id), serveUrl: await getBundle(), frame: a.frames - 1, scale, imageFormat: "png", output: fa, logLevel: "error", browserExecutable });
    await renderStill({ composition: await comp(b.id), serveUrl: await getBundle(), frame: 0, scale, imageFormat: "png", output: fb, logLevel: "error", browserExecutable });
    const out = execFileSync("ffmpeg", ["-v", "error", "-i", fa, "-i", fb, "-filter_complex",
      "[0:v]format=gbrp[a];[1:v]format=gbrp[b];[a][b]blend=all_mode=difference,format=gray,signalstats,metadata=print:file=-", "-f", "null", "-"], { encoding: "utf8" });
    const avg = Number((out.match(/YAVG=([\d.]+)/) || [])[1] || 0), max = Number((out.match(/YMAX=(\d+)/) || [])[1] || 0);
    const ok = avg < 0.15; // a few anti-aliased pixels may differ; a real jump moves the average
    if (!ok) execFileSync("ffmpeg", ["-v", "error", "-y", "-i", fa, "-i", fb, "-filter_complex",
      "[0:v]split[a][x];[1:v]split[b][y];[a]format=gbrp[a2];[b]format=gbrp[b2];[a2][b2]blend=all_mode=difference,eq=contrast=6,format=rgb24[d];[x]format=rgb24[x2];[y]format=rgb24[y2];[x2][y2][d]hstack=inputs=3", path.join(dir, `seam-${a.id}-${b.id}.png`)]);
    console.log(`${a.id}→${b.id} ${ok ? "seamless" : "JUMP"} (diff avg ${avg.toFixed(2)}, max ${max})${ok ? "" : `  see out/stills/seam-${a.id}-${b.id}.png`}`);
    // never a bare stage across the cut: 10 frames before it or 10 after, something must be on screen (text, UI)
    const ba = path.join(dir, `bare-${a.id}-end.png`), bb = path.join(dir, `bare-${b.id}-start.png`);
    await renderStill({ composition: await comp(a.id), serveUrl: await getBundle(), frame: Math.max(0, a.frames - 10), scale, imageFormat: "png", output: ba, logLevel: "error", browserExecutable });
    await renderStill({ composition: await comp(b.id), serveUrl: await getBundle(), frame: Math.min(10, b.frames - 1), scale, imageFormat: "png", output: bb, logLevel: "error", browserExecutable });
    const ea = edges(ba), eb = edges(bb);
    if (ea < BARE && eb < BARE) console.log(`${a.id}→${b.id} BARE STAGE (nothing on screen 10 frames either side of the cut: edges ${ea.toFixed(2)} / ${eb.toFixed(2)}); start the next scene's first element at once or hold the last one longer  see out/stills/bare-${a.id}-end.png`);
  }
};

// How much drawn detail a still has (mean of an edge map): a background, glow or gradient alone is near 0; any text or
// UI raises it. Under BARE the frame shows nothing.
const BARE = 0.15; // calibrated 2026-11-19: small or dark-stage type reads at 0.19+, an empty stage or a heavy blur at < 0.02
const edges = (file) => {
  const out = execFileSync("ffmpeg", ["-v", "error", "-i", file, "-vf", "format=gray,edgedetect=low=0.08:high=0.2,signalstats,metadata=print:file=-", "-f", "null", "-"], { encoding: "utf8" });
  return Number((out.match(/YAVG=([\d.]+)/) || [])[1] || 0);
};

const cmds = { status, check, still, scene, seams, build };
if (!cmds[cmd]) { console.error(`unknown command "${cmd}" (status | check | still | scene | seams | build)`); process.exit(1); }
try { await cmds[cmd](); } catch (e) { console.error(`error: ${e.message.split("\n")[0]}`); process.exit(1); }
