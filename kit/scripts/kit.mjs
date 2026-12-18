#!/usr/bin/env node
// launch-kit CLI. All output is short on purpose: every line printed here is
// read by Claude, so no progress bars, no render logs.
//
//   node scripts/kit.mjs status                 scene table: frames, start, status, cache, VO budget, DEAD AIR, LAYOUT, HARD-CODED TEXT, CARDS (CARDS.md)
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
import { getCompositions, openBrowser, renderFrames, renderMedia, renderStill, selectComposition } from "@remotion/renderer";
import { createHash } from "node:crypto";
import { execFileSync } from "node:child_process";
import { existsSync, lstatSync, mkdirSync, readFileSync, readdirSync, realpathSync, renameSync, writeFileSync, rmSync, utimesSync } from "node:fs";
import { cpus } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { hardCodedText, report as textReport } from "./text-check.mjs";
import { allowedRoots, guardWebpack } from "./bundle-guard.mjs";
import { blankReport, COARSE, FULL_EVERY, framePasses, judge, refineFrames } from "./audit.mjs";
import { cardProblems, readProduct } from "./cards.mjs";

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
// The editor's cut list, when the video has one: only `build` plays it. Scenes are rendered, cached and checked whole.
let cut = null, length = total;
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

// The person's looks for a scene (video.json `looks`, written by the editor's Update), handed to its render page;
// none: the render is as it always was.
let sceneLooks = () => null, sceneEnv = () => ({}), videoRecolour = () => null, videoRefont = () => null, sceneMoments = () => null;
const sceneHash = (s) => {
  const h = createHash("sha256");
  const file = `src/scenes/${s.component}.tsx`;
  h.update(JSON.stringify({ s: { ...s, status: undefined, vo: undefined }, brand: spec.brand, meta: spec.meta, shared: spec.shared }));
  h.update(LIB);
  if (existsSync(file)) h.update(readFileSync(file));
  const looks = sceneLooks(s); // only when it has some: every scene rendered before keeps its render
  if (looks) h.update(JSON.stringify({ looks }));
  const recolour = videoRecolour(); // likewise
  if (recolour) h.update(JSON.stringify({ recolour }));
  const refont = videoRefont(); // likewise
  if (refont) h.update(JSON.stringify({ refont }));
  const moments = sceneMoments(s); // likewise
  if (moments) h.update(JSON.stringify({ moments }));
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
let webpackOverride = () => guardWebpack(allowedRoots(ROOT));
const getBundle = async () => (serveUrl ??= await bundle({
  entryPoint: path.join(ROOT, "src/index.ts"), onProgress: () => {}, webpackOverride: webpackOverride(),
}));
// Each bundle is a ~75 MB copy of the project in the temp folder: remove it when the command ends, or a day of renders fills the disk.
process.on("exit", () => { if (serveUrl && !/^https?:/.test(serveUrl)) rmSync(serveUrl, { recursive: true, force: true }); });
const comp = async (id) => selectComposition({ serveUrl: await getBundle(), id, logLevel: "error", browserExecutable });

const renderScene = async (s) => {
  if (isCached(s)) {
    // the newest of a scene's renders is the one its spec asks for now (a recording's cards pick it by that)
    const now = new Date();
    try { utimesSync(cached(s), now, now); } catch { /* read-only: fine */ }
    return console.log(`${s.id} cached`);
  }
  const t = Date.now();
  mkdirSync(SCENES_DIR, { recursive: true });
  for (const f of readdirSync(SCENES_DIR)) if (f.startsWith(`${s.id}.`)) rmSync(path.join(SCENES_DIR, f)); // drop stale versions
  await renderMedia({
    // frames captured as PNG (JPEG blurred text edges) and kept near-lossless: the only real encode is the final one
    composition: await comp(s.id), serveUrl: await getBundle(), codec: "h264", crf: 8, imageFormat: "png",
    pixelFormat: "yuv420p", muted: true, concurrency, logLevel: "error", outputLocation: cached(s), browserExecutable, envVariables: sceneEnv(s),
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
const KIT_FILES = new Set(["house.tsx", "look.tsx", "cine.tsx", "motion.ts", "fx.tsx", "ui.tsx", "appkit.tsx", "tour.tsx", "fonts.ts", "fonts.gen.ts", "spec.ts", "exit.tsx", "scenes.tsx", "drawn.tsx", "logo.tsx"]);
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

// The opening and closing screens are the product's, never Clapper's, never "Try it in <host>" (CARDS.md)
const cardsLines = () => cardProblems(spec, readProduct(ROOT));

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
  for (const l of cardsLines()) console.log(`CARDS ${l}`);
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
  for (const l of cardsLines()) console.log(`CARDS ${l}`);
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
// What the editor can't read yet (never refuses a build): a scene that lists none of its motion, and entries no
// element is marked with.
const motionTodo = () => {
  const out = [];
  if (typeof momentsOf !== "function") return out; // the free kit has no editor, so no motion tables to check
  return out;
};
// What the editor's panel will show for each scene: its elements by type, how each animates (a kit animation it
// can swap, the scene's own, or none), groups, camera and keyframes, and the lines still to fix. `kit editor` prints
// it as JSON (read after a run); `kit check` prints a line a scene, so the review covers it.
const editorReport = () => {
  if (typeof momentsOf !== "function") return null;
  const scenes = [];
  for (const comp of new Set(spec.scenes.map((s) => String(s.component)))) {
    const file = path.join(ROOT, "src", "scenes", `${comp}.tsx`);
    if (!/^[A-Za-z0-9_-]{1,40}$/.test(comp) || !existsSync(file)) continue;
    const { motion } = momentsOf(readFileSync(file, "utf8"), `scenes/${comp}.tsx`, { ties: true });
    const marked = new Set(Object.values(motion.els));
    const animOf = (e) => e.values?.anim?.made ?? e.anim;
    const kinds = {};
    for (const e of motion.entries) kinds[e.kind ?? "other"] = (kinds[e.kind ?? "other"] ?? 0) + 1;
    scenes.push({
      component: comp,
      elements: motion.entries.length,
      kinds,
      played: motion.entries.filter((e) => e.played && animOf(e) !== "none").length,
      none: motion.entries.filter((e) => animOf(e) === "none").length,
      own: motion.entries.filter((e) => !e.played && animOf(e) !== "none").map((e) => `${e.key}:${animOf(e) ?? "?"}`),
      groups: [...new Set(motion.entries.map((e) => e.group).filter(Boolean))],
      unmarked: motion.entries.filter((e) => !marked.has(e.key)).map((e) => e.key),
      camera: motion.lists.some((l) => l.kind === "camera"),
      keys: motion.lists.filter((l) => l.kind === "keys").length,
    });
  }
  let issues = [];
  try { issues = motionTodo(); } catch (e) { issues = [`motion check skipped: ${String(e.message).split("\n")[0]}`]; }
  return { scenes, issues };
};
const editor = () => console.log(JSON.stringify(editorReport()));
const printEditor = () => {
  const rep = editorReport();
  if (!rep) return 0;
  for (const s of rep.scenes) {
    const kinds = Object.entries(s.kinds).map(([k, n]) => `${n} ${k}`).join(", ");
    console.log(`EDITOR ${s.component}: ${s.elements} elements (${kinds || "none listed"}); ${s.played} kit-animated, ${s.own.length} own${s.own.length ? ` (${s.own.join(", ")})` : ""}, ${s.none} still${s.groups.length ? `; groups ${s.groups.join(", ")}` : ""}${s.camera ? "; camera" : ""}${s.keys ? `; ${s.keys} keyframe lists` : ""}`);
  }
  console.log(rep.issues.length
    ? `EDITOR: ${rep.issues.length} line(s) above the editor can't read yet (MOTION / CAMERA / KEYFRAMES): fix them with the rest`
    : "EDITOR: every listed element can be changed in the editor");
  return rep.issues.length;
};
const printHardCoded = () => {
  for (const ln of hardCoded()) console.log(ln);
  try { for (const ln of motionTodo()) console.log(ln); } catch (e) { console.log(`motion check skipped: ${String(e.message).split("\n")[0]}`); }
};

const still = async () => {
  if (args.length < 2 || args.length % 2) throw new Error("usage: still <sceneId> <frame> [<sceneId> <frame> ...]");
  const scale = Number(process.env.SCALE) || 0.4;
  mkdirSync(path.join(OUT, "stills"), { recursive: true });
  for (let i = 0; i < args.length; i += 2) {
    const s = find(args[i]), frame = Math.min(Number(args[i + 1]), s.frames - 1);
    const output = path.join(OUT, "stills", `${s.id}-${frame}.jpg`);
    await renderStill({ composition: await comp(s.id), serveUrl: await getBundle(), frame, scale, imageFormat: "jpeg", jpegQuality: 70, output, logLevel: "error", browserExecutable, envVariables: sceneEnv(s) });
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
  // the scenes to measure render side by side (AUDIT_PARALLEL at once, each with its share of the CPUs): one
  // bundle, one browser, several tabs; the measures are the same as one by one
  const all = new Array(spec.scenes.length);
  const lanes = Math.max(1, Math.min(Number(process.env.AUDIT_PARALLEL) || 1, spec.scenes.length));
  const each = Math.max(1, Math.floor(concurrency / lanes));
  if (lanes > 1) await getBundle();
  let next = 0;
  // each lane keeps one browser for all its scenes and passes (a browser launched per render is most of the cost)
  const lane = async () => {
    let browser = null;
    try { for (let i = next++; i < spec.scenes.length; i = next++) all[i] = await measure(spec.scenes[i], () => (browser ??= openBrowser("chrome", { browserExecutable, logLevel: "error" }))); }
    finally { if (browser) await (await browser).close({ silent: true }).catch(() => {}); }
  };
  let allComps = null;
  const measure = async (s, browserOf) => {
    const key = path.join(dir, `${s.id}.${sceneHash(s)}.json`);
    const shots = [0.3, 0.62, 0.92].map((k) => Math.round((s.frames * k) / COARSE) * COARSE).filter((f) => f < s.frames);
    // CHECK_FAST=1 (a re-check made by a script): the measures only, no pictures (the sheet is for a person reviewing)
    const pictures = process.env.CHECK_FAST !== "1";
    if (!existsSync(key) || (pictures && shots.some((f) => !existsSync(path.join(sheetDir, `sheet-${s.id}-${f}.jpg`))))) {
      const samples = [];
      // smart sampling (audit.mjs): every COARSE-th frame first, then every STEP-th wherever something measured
      // changed between two of them, every COUNT_STEP-th through a count, and the last frame; the judge times
      // every hold from the frames themselves, so still stretches measured sparsely judge the same
      const puppeteerInstance = await browserOf();
      // every scene's composition from one load of the bundle (a page load per scene is most of the time)
      allComps ??= getCompositions(await getBundle(), { logLevel: "error", browserExecutable, puppeteerInstance });
      const composition = (await allComps).find((c) => c.id === s.id) ?? await selectComposition({ serveUrl: await getBundle(), id: s.id, logLevel: "error", browserExecutable, puppeteerInstance });
      const pass = async (frameRange, everyNthFrame) => renderFrames({
        composition, serveUrl: await getBundle(), puppeteerInstance, inputProps: {}, ...(pictures ? { imageFormat: "jpeg", jpegQuality: 75 } : { imageFormat: "none" }), scale: 0.4,
        outputDir: null, everyNthFrame, frameRange, concurrency: lanes > 1 ? Math.min(each, Number(process.env.AUDIT_TABS) || each) : concurrency, muted: true, logLevel: "error", browserExecutable, envVariables: { LF_AUDIT: "1", LF_AUDIT_FULL_EVERY: process.env.AUDIT_EVERY ? "1" : String(FULL_EVERY) },
        onStart: () => {}, onFrameUpdate: () => {},
        ...(pictures ? { onFrameBuffer: (buf, f) => { if (shots.includes(f)) writeFileSync(path.join(sheetDir, `sheet-${s.id}-${f}.jpg`), buf); } } : {}),
        onBrowserLog: ({ text }) => { if (text.startsWith("LFAUDIT ")) { try { samples.push(JSON.parse(text.slice(8))); } catch {} } },
      });
      if (process.env.AUDIT_EVERY) await pass(null, Number(process.env.AUDIT_EVERY)); // the old way (a comparison)
      else {
        // every COARSE-th frame counted back from the last, so the settled last frame is one of them
        await pass([(s.frames - 1) % COARSE, s.frames - 1], COARSE);
        const sorted = [...new Map(samples.map((m) => [m.f, m])).values()].sort((a, b) => a.f - b.f);
        for (const p of framePasses(refineFrames(sorted, s.frames))) await pass(p.from === p.to ? p.from : [p.from, p.to], p.every);
      }
      for (const f of readdirSync(dir)) if (f.startsWith(`${s.id}.`)) rmSync(path.join(dir, f));
      const byFrame = new Map(samples.map((m) => [m.f, m])); // the last measure of a frame (after fonts)
      writeFileSync(key, JSON.stringify([...byFrame.values()].sort((a, b) => a.f - b.f)));
    }
    return { id: s.id, frames: s.frames, samples: JSON.parse(readFileSync(key, "utf8")), shots };
  };
  await Promise.all(Array.from({ length: lanes }, lane));
  return { ...judge(all, fps), shots: all.flatMap((s) => s.shots.map((f) => [s.id, f])) };
};

// Everything that can be wrong, found in one pass and before any scene is rendered, so all of it is fixed together.
// The sound plan (audio.json) names this video's scenes: one written for other scenes (the kit's example, an old
// story) plays its tension, lift and sounds nowhere, so the music has no shape.
const soundPlan = () => {
  const f = path.join(ROOT, "audio.json");
  if (!existsSync(f)) return [];
  let cfg;
  try { cfg = JSON.parse(readFileSync(f, "utf8")); } catch { return ["audio.json isn't JSON: write it again"]; }
  const ids = new Set(spec.scenes.map((x) => x.id));
  const named = [...["tension", "groove", "dip"].flatMap((k) => (Array.isArray(cfg[k]) ? cfg[k] : [])), ...["riser_into", "lift", "resolve"].map((k) => cfg[k]).filter(Boolean),
    ...(Array.isArray(cfg.events) ? cfg.events.map((e) => e?.scene) : [])];
  const unknown = [...new Set(named.filter((x) => !ids.has(x)).map(String))];
  return unknown.length ? [`audio.json names scenes this video doesn't have: ${unknown.join(", ")}. Write it for this video's scenes (${[...ids].join(", ")}): tension, the lift, groove, the resolve and any sounds`] : [];
};

const check = async () => {
  status();
  const { problems, notes, shots } = await audit();
  for (const l of soundPlan()) problems.push(`SOUND PLAN ${l}`);
  for (const l of [...problems, ...notes]) console.log(l);
  problems.push(...cardsLines()); // printed by status above; never "ok" while a card is someone else's
  const editorTodo = printEditor(); // the review covers what the editor's panel will read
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
  // CHECK_FAST=1 (a re-check made by a script): the measures only; the seams and the sheet's review are for a
  // person reviewing, made once after
  if (process.env.CHECK_FAST !== "1") {
    await seams();
  }
  // the editor's lines are part of the job: never "ok" while one is left (a new video by the agent)
  const todo = problems.length + (process.env.MOTION_CHECK === "strict" ? editorTodo : 0);
  console.log(todo ? `check: ${todo} to fix${editorTodo && process.env.MOTION_CHECK === "strict" ? ` (${editorTodo} of them for the editor: MOTION / CAMERA / KEYFRAMES lines)` : ""}. Fix them all (and what the sheet shows), then check once more` : "check: ok, build next");
};

const build = async () => {
  // a person's change (a cut, or anything from the editor or the change form: LF_CUTS) is their choice: the checks
  // on pace and style, which may be newer than the video, don't refuse it
  const theirs = cut || (process.env.LF_CUTS === "1" && process.env.TEXT_CHECK !== "strict");
  const plan = theirs ? [] : soundPlan();
  if (plan.length) {
    for (const l of plan) console.log(`SOUND PLAN ${l}`);
    console.log("build refused: fix the SOUND PLAN line first");
    process.exitCode = 1;
    return;
  }
  const quiet = theirs ? [] : deadAir();
  if (quiet.length) {
    for (const q of quiet) console.log(`DEAD AIR ${q}`);
    console.log("build refused: fix every DEAD AIR line first (the voice must carry each scene to its cut)");
    process.exitCode = 1;
    return;
  }
  const type = theirs ? [] : headlineType();
  const wrongCards = theirs ? [] : cardsLines();
  if (wrongCards.length) {
    for (const l of wrongCards) console.log(`CARDS ${l}`);
    console.log("build refused: the opening and closing screens must be the product's own (CARDS.md): fix every CARDS line first");
    process.exitCode = 1;
    return;
  }
  if (type.length) {
    for (const l of type) console.log(`HEADLINE TYPE ${l}`);
    console.log("build refused: give every headline the video's look first (house problemText / headText, KIT.md)");
    process.exitCode = 1;
    return;
  }
  const typed = STRICT_TEXT && !cut ? hardCoded().filter((l) => l.startsWith("HARD-CODED TEXT")) : [];
  if (typed.length) {
    for (const l of typed) console.log(l);
    console.log("build refused: every word on screen must be editable. Move each HARD-CODED TEXT into the scene's props (or `shared`) in video.json, label it in the scene's `labels`, and read it from props");
    process.exitCode = 1;
    return;
  }
  // a new video by the agent: everything it animates is in its tables and read from there, so a person can change it
  // (MOTION_CHECK=strict; a fix to an older video, and a person's edit, are never refused for it)
  // Asked once: the second build goes ahead with what is left (the video is never held back for the editor)
  const untold = process.env.MOTION_CHECK === "strict" && !cut ? motionTodo() : [];
  const asked = path.join(OUT, "motion-asked.txt");
  if (untold.length && !existsSync(asked)) {
    for (const l of untold) console.log(l);
    mkdirSync(OUT, { recursive: true });
    writeFileSync(asked, untold.join("\n") + "\n");
    console.log("build refused, once: the editor can't read every element yet. This is part of the job, not optional: fix each line above (KIT.md, Motion table, has a worked example), run `kit check` until it says ok, then build. Your motion stays as it is; only its numbers move into MOTION / CAMERA / keys and the scene reads them from there");
    process.exitCode = 1;
    return;
  }
  if (untold.length) {
    for (const l of untold) console.log(`left as it is: ${l}`);
    writeFileSync(path.join(OUT, "motion-left.txt"), untold.join("\n") + "\n");
  }
  if (STRICT_TEXT) { // a new video by the agent; a person's edit of an older one is never refused
    const bad = cut ? [] : [...cameraOrigin().map((l) => `CAMERA ${l}`), ...(await audit()).problems];
    if (bad.length) {
      for (const l of bad) console.log(l);
      console.log("build refused: fix every line above together, then build again");
      process.exitCode = 1;
      return;
    }
  }
  const used = cut ? spec.scenes.filter((s) => cut.some((c) => c.scene === s.id)) : spec.scenes;
  for (const s of used) await renderScene(s); // anything Lambda didn't do
  const p = used.length ? probe(cached(used[0])).streams[0] : {}; // a film of blanks only has no scene
  const fullRange = p.pix_fmt === "yuvj420p" || p.color_range === "pc";
  const vf = (fullRange ? "scale=in_range=full:out_range=limited," : "") + "format=yuv420p";
  const mix = ["public/audio/mix.wav", "public/audio/mix.mp3"].find(existsSync);
  const final = path.join(OUT, "final.mp4");
  let inputs, filter, film = "0:v", sound = "1:a";
  if (!cut) {
    const list = path.join(OUT, "concat.txt");
    writeFileSync(list, spec.scenes.map((s) => `file '${cached(s)}'`).join("\n"));
    inputs = ["-f", "concat", "-safe", "0", "-i", list];
    filter = ["-vf", vf];
  }
  execFileSync("ffmpeg", ["-y", "-v", "error", ...inputs, ...(mix ? ["-i", mix] : []), ...layer,
    ...filter, "-c:v", "libx264", "-crf", "14", "-preset", process.env.PRESET || "slow", "-tune", "animation",
    "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv",
    ...(mix ? ["-map", film, "-map", sound, "-c:a", "aac", "-b:a", "192k", "-t", String(length / fps)] : cut ? ["-map", film, "-an"] : ["-an"]),
    "-movflags", "+faststart", final]);
  const f = probe(final);
  const v = f.streams[0];
  // a blank stretch in the stitched film is a hand-off with nothing on screen: never OK
  const runs = emptyRuns(final, 3);
  const blank = cut
    ? runs.map((r) => `blank frames (nothing on screen) at ${r.split("-").map((n) => (Number(n) / fps).toFixed(2) + "s").join("-")}`)
    : blankReport(runs, spec.scenes, fps);
  const ok = Number(v.nb_read_frames) === length && v.pix_fmt === "yuv420p" && (cut || !blank.length); // a person may hold or cut to an empty frame
  printHardCoded();
  console.log(`final ${final}: ${v.nb_read_frames}/${length}f ${v.r_frame_rate} ${v.pix_fmt} ${Number(f.format.duration).toFixed(3)}s audio:${mix ? "yes" : "none"} ${ok ? "OK" : "MISMATCH"}`);
  if (blank.length) console.log(`${blank.join("\n")}\nthen build again`);
};


// Connected cuts: the last frame of scene N and the first frame of scene N+1 should be identical.
// Renders both as PNG, diffs them with ffmpeg and prints one line per cut; on a jump it writes
// out/stills/seam-<a>-<b>.png (last | first | difference) to look at.
// CHECK_ONLY=s04,s05: a re-check after only these scenes changed (and the scenes after them): the seams of the
// others are as they were; every scene's measures still count (cached)
const ONLY = process.env.CHECK_ONLY ? new Set(process.env.CHECK_ONLY.split(",").filter(Boolean)) : null;
const seams = async () => {
  const scale = Number(process.env.SCALE) || 0.4;
  const dir = path.join(OUT, "stills"); mkdirSync(dir, { recursive: true });
  for (let i = 0; i < spec.scenes.length - 1; i++) {
    const a = spec.scenes[i], b = spec.scenes[i + 1];
    if (ONLY && !ONLY.has(a.id) && !ONLY.has(b.id)) continue;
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


const cmds = { status, check, still, scene, seams, build, editor };
if (!cmds[cmd]) { console.error(`unknown command "${cmd}" (status | check | still | scene | seams | build | editor)`); process.exit(1); }
try { await cmds[cmd](); } catch (e) { console.error(`error: ${e.message.split("\n")[0]}`); process.exit(1); }
