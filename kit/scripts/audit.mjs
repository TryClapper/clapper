// What `kit check` / `build` make of the measurements src/lib/audit.tsx reports. Frames are sampled smartly
// (refineFrames): every COARSE-th frame (each fully measured: entrances, motion and the settled slide), the last
// frame, and every COUNT_STEP-th frame through a counter's count; every hold and run below is timed from the
// frames themselves (a sample stands until the next one), so it judges alike at any spacing.
export const STEP = 6;
export const COARSE = 12;
export const COUNT_STEP = 2;
/** The full measures run on every FULL_EVERY-th frame (and the last, and through counts): twice COARSE */
export const FULL_EVERY = 24;
export const HOLD_S = 0.5; // a headline line is fully sharp at least this long
/** how long a run of samples lasts: from its first sample until the sample after its last (a sample stands until
 *  the next one; the scene's last sample for STEP frames). With every STEP-th frame this is n × STEP. */
const nextOf = (samples) => { const m = new Map(); samples.forEach((x, i) => m.set(x.f, i + 1 < samples.length ? samples[i + 1].f : x.f + STEP)); return m; };
let NEXT = new Map();
const lasts = (f0, f1, fps) => ((NEXT.get(f1) ?? f1 + STEP) - f0) / fps;

/** The frames still to measure after a first pass every COARSE-th frame (samples sorted by frame, of a scene of
 *  `frames` frames): the last frame, and every COUNT_STEP-th frame around a counter that is counting (frames it
 *  shares with the first pass are measured again, so the count is one run). → sorted frame numbers. */
export const refineFrames = (samples, frames) => {
  const have = new Set(samples.map((m) => m.f));
  const out = have.has(frames - 1) ? [] : [frames - 1];
  const counting = samples.filter((m) => m.counting).map((m) => m.f);
  if (counting.length) {
    const a = Math.max(0, Math.min(...counting) - COARSE), b = Math.min(frames - 1, Math.max(...counting) + COARSE);
    for (let f = a; f <= b; f += COUNT_STEP) out.push(f);
  }
  return [...new Set(out)].sort((x, y) => x - y);
};

/** the frames as runs on one stride (one render call each): [{ from, to, every }] */
export const framePasses = (fs) => {
  const out = [];
  for (const f of fs) {
    const p = out[out.length - 1];
    if (p && p.to === p.from && f - p.to <= COARSE) { p.every = f - p.to; p.to = f; }
    else if (p && p.to !== p.from && f - p.to === p.every) p.to = f;
    else out.push({ from: f, to: f, every: STEP });
  }
  return out;
};


/** scenes: [{ id, frames, samples: [{ f, cut, edge, lines, sizes }] }] → { problems, notes } (one line each). */
export const judge = (scenes, fps) => {
  const problems = [], notes = [];
  const at = (f) => `${(f / fps).toFixed(1)} s`;
  // text cut off, cards at the edge: on screen and still for at least 0.3 s
  for (const s of scenes) {
    for (const [key, name, fix] of [
      ["cut", "CUT OFF TEXT", "make its box wider or let it wrap, shorten the words last (data-cut-ok only when a cut preview is the point)"],
      ["edge", "AT THE EDGE", "keep 24 px from the frame's edge (move it or zoom less); data-edge-ok on a close-up meant to crop it"],
    ]) {
      const runs = new Map();
      let prev = new Map();
      for (const m of s.samples) {
        const now = new Map(); // key → the frame its run began
        for (const x of m[key]) {
          const k = `${x.t}|${x.b ? x.b.join() : ""}`; // a moving card has another place each sample: not settled
          now.set(k, prev.get(k) ?? m.f);
          if ((m.f - now.get(k)) / fps >= 0.3 && !runs.has(x.t)) runs.set(x.t, m.f);
        }
        prev = now;
      }
      for (const [t, f] of runs) problems.push(`${name} ${s.id} @ ${f}: "${t}": ${fix}`);
    }
    // small text: refused when not one word is 24 px for over 2 s (a page shown whole first fits in that);
    // a note when most words are under 20 px for over 2.5 s (often labels nobody has to read)
    NEXT = nextOf(s.samples);
    let run = -1, worst = 0, where = [0, 0], none = -1, longest = 0, at24 = [0, 0];
    for (const m of s.samples) {
      let all = 0, small = 0;
      for (const [px, n] of Object.entries(m.sizes)) { all += n; if (Number(px) < 20) small += n; }
      run = all > 60 && small / all > 0.6 && !m.lines.length ? (run < 0 ? m.f : run) : -1;
      if (run >= 0 && lasts(run, m.f, fps) > worst) { worst = lasts(run, m.f, fps); where = [run, m.f]; }
      const big = Object.keys(m.sizes).some((px) => Number(px) >= 24);
      none = all > 60 && !big && !m.lines.length ? (none < 0 ? m.f : none) : -1;
      if (none >= 0 && lasts(none, m.f, fps) > longest) { longest = lasts(none, m.f, fps); at24 = [none, m.f]; }
    }
    if (worst > 2.5) notes.push(`SMALL TEXT ${s.id} @ ${where[0]}–${where[1]}: most words are under 20 px for ${worst.toFixed(1)} s; move the camera closer to the part that matters, or make it larger and leave less of the screen empty`);
    if (longest > 2) problems.push(`SMALL TEXT ${s.id} @ ${at24[0]}–${at24[1]}: nothing on screen is 24 px or larger for ${longest.toFixed(1)} s; make what the viewer should read at least 24 px, or move the camera closer sooner`);
  }
  // headline lines: the longest fully sharp stretch, carried over a cut when the next scene still draws it
  const lines = new Map();
  let start = 0;
  for (const s of scenes) {
    const here = new Set();
    NEXT = nextOf(s.samples.map((m) => ({ f: start + m.f })));
    for (const m of s.samples) {
      const now = new Map();
      for (const l of m.lines) now.set(l.t, now.get(l.t) || l.sharp);
      const g = start + m.f; // film frame
      for (const [t, sharp] of now) {
        const r = lines.get(t) ?? { from: -1, best: 0, scene: s.id, last: 0 };
        r.from = sharp ? (r.from < 0 ? g : r.from) : -1;
        if (r.from >= 0 && lasts(r.from, g, fps) > r.best) r.best = lasts(r.from, g, fps);
        r.scene = here.has(t) || !lines.has(t) ? r.scene : r.scene;
        r.last = start + m.f;
        lines.set(t, r);
        here.add(t);
      }
      for (const [t, r] of lines) if (!now.has(t)) r.from = -1;
    }
    start += s.frames;
  }
  for (const [t, r] of lines) if (r.best < HOLD_S - 1e-6) problems.push(
    `LINE NOT HELD ${r.scene}: "${t}" is fully sharp for ${r.best.toFixed(1)} s before it goes (at ${at(r.last)}): finish it earlier or end the scene later, so it holds ${HOLD_S} s (a copy of it in the next scene must be drawn finished too)`);
  return { problems, notes };
};

// Where each blank stretch of the stitched film is, said so it can be fixed in one go: inside a scene (its own
// frames: what leaves fades out before what comes next arrives), at its very start, or across a cut.
// runs: "first-last" film frames; scenes: [{ id, frames }] in film order (no cut timeline).
export const blankReport = (runs, scenes, fps) => {
  const sec = (f) => (f / fps).toFixed(2) + "s";
  const starts = [];
  scenes.reduce((at, s) => (starts.push(at), at + s.frames), 0);
  const sceneAt = (f) => { let i = 0; while (i + 1 < scenes.length && starts[i + 1] <= f) i++; return i; };
  return runs.map((r) => {
    const [a, b] = r.split("-").map(Number);
    const when = `${sec(a)}-${sec(b + 1)}`;
    const i = sceneAt(a), j = sceneAt(b);
    if (!scenes.length) return `blank frames (nothing on screen) at ${when}`;
    const s = scenes[i], fa = a - starts[i], fb = b - starts[i];
    if (i !== j)
      return `blank frames (nothing on screen) at ${when}, across the cut ${s.id}→${scenes[j].id}: overlap the outgoing and incoming scene so something is always visible`;
    if (fa === 0)
      return `blank frames (nothing on screen) at ${when}: ${s.id} starts empty (its frames 0–${fb}); have something on screen from its frame 0`;
    return `blank frames (nothing on screen) at ${when}, inside ${s.id} (its frames ${fa}–${fb}, ${fb - fa + 1} frames): what leaves has faded out before what comes next arrives; start the next thing's entry at frame ${Math.max(0, fa - 6)} or earlier so the two overlap, in one edit`;
  });
};
