// What `kit check` / `build` make of the measurements src/lib/audit.tsx reports for every STEP-th frame.
export const STEP = 6;
export const HOLD_S = 0.5; // a headline line is fully sharp at least this long
const span = (n, fps) => (n * STEP) / fps;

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
        const now = new Map();
        for (const x of m[key]) {
          const k = `${x.t}|${x.b ? x.b.join() : ""}`; // a moving card has another place each sample: not settled
          now.set(k, (prev.get(k) ?? 0) + 1);
          if (span(now.get(k) - 1, fps) >= 0.3 && !runs.has(x.t)) runs.set(x.t, m.f);
        }
        prev = now;
      }
      for (const [t, f] of runs) problems.push(`${name} ${s.id} @ ${f}: "${t}": ${fix}`);
    }
    // small text: refused when not one word is 24 px for over 2 s (a page shown whole first fits in that);
    // a note when most words are under 20 px for over 2.5 s (often labels nobody has to read)
    let run = 0, worst = 0, where = 0, none = 0, longest = 0, at24 = 0;
    for (const m of s.samples) {
      let all = 0, small = 0;
      for (const [px, n] of Object.entries(m.sizes)) { all += n; if (Number(px) < 20) small += n; }
      run = all > 60 && small / all > 0.6 && !m.lines.length ? run + 1 : 0;
      if (run > worst) { worst = run; where = m.f; }
      const big = Object.keys(m.sizes).some((px) => Number(px) >= 24);
      none = all > 60 && !big && !m.lines.length ? none + 1 : 0;
      if (none > longest) { longest = none; at24 = m.f; }
    }
    if (span(worst, fps) > 2.5) notes.push(`SMALL TEXT ${s.id} @ ${where - (worst - 1) * STEP}–${where}: most words are under 20 px for ${span(worst, fps).toFixed(1)} s; move the camera closer to the part that matters, or make it larger and leave less of the screen empty`);
    if (span(longest, fps) > 2) problems.push(`SMALL TEXT ${s.id} @ ${at24 - (longest - 1) * STEP}–${at24}: nothing on screen is 24 px or larger for ${span(longest, fps).toFixed(1)} s; make what the viewer should read at least 24 px, or move the camera closer sooner`);
  }
  // headline lines: the longest fully sharp stretch, carried over a cut when the next scene still draws it
  const lines = new Map();
  let start = 0;
  for (const s of scenes) {
    const here = new Set();
    for (const m of s.samples) {
      const now = new Map();
      for (const l of m.lines) now.set(l.t, now.get(l.t) || l.sharp);
      for (const [t, sharp] of now) {
        const r = lines.get(t) ?? { run: 0, best: 0, scene: s.id, last: 0 };
        r.run = sharp ? r.run + 1 : 0;
        if (r.run > r.best) r.best = r.run;
        r.scene = here.has(t) || !lines.has(t) ? r.scene : r.scene;
        r.last = start + m.f;
        lines.set(t, r);
        here.add(t);
      }
      for (const [t, r] of lines) if (!now.has(t)) r.run = 0;
    }
    start += s.frames;
  }
  for (const [t, r] of lines) if (span(r.best, fps) < HOLD_S - 1e-6) problems.push(
    `LINE NOT HELD ${r.scene}: "${t}" is fully sharp for ${span(r.best, fps).toFixed(1)} s before it goes (at ${at(r.last)}): finish it earlier or end the scene later, so it holds ${HOLD_S} s (a copy of it in the next scene must be drawn finished too)`);
  return { problems, notes };
};
