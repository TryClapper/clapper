// The kit's animations, played: the ways a thing comes in (fade, rise, slide, pop, typing, count…), their settings'
// defaults, the easings, and what each draws at a frame. A scene's motion table plays its entries through these
// (lib/motionTable.ts).
export type Dir = "up" | "down" | "left" | "right";
export const EASES = ["smooth", "spring", "linear", "in", "in-out", "overshoot", "elastic", "bounce"] as const;
export type Ease = (typeof EASES)[number];
export type Move = { type: MoveType; at: number; frames: number; till?: number; tf?: string; op?: number; dir?: Dir; dist?: number; blur?: number; bounce?: number; ease?: Ease; cursor?: boolean; from?: number; part?: "words"; damping?: number; stiffness?: number; mass?: number; hl?: string };
/** what may animate only its words */
export const WORDS_ONLY: readonly string[] = ["fade", "focus", "typing", "words", "count", "ticker", "scramble"];
export const MOVE_TYPES = ["fade", "rise", "slide", "pop", "scale", "zoom", "focus", "wipe", "toast", "press", "typing", "words", "lines", "count", "ticker", "stagger", "grow", "draw", "none", "highlight", "scramble"] as const;
export const DIRS = ["up", "down", "left", "right"] as const;
/** a spring's settings' bounds (Remotion's spring config) */
export const SPRING = { damping: [1, 100], stiffness: [1, 1000], mass: [0.1, 10] } as const;
/** the settings' bounds: distance and blur in its own pixels, bounce 0–1, count from */
export const DIST = 400, BLUR = 40, FROM = 1e9;
/** the ways that show its words bit by bit instead of moving it */
export const REVEAL: readonly MoveType[] = ["typing", "words", "count", "ticker", "scramble"];
/** the ways drawn on what is inside it (its rows, its strokes), not on it */
export const INSIDE: readonly MoveType[] = ["stagger", "draw"];
export type MoveType = (typeof MOVE_TYPES)[number];

/** a kind's settings unless changed (Remocn's own defaults where it has the kind) */
export const DEFAULTS: Partial<Record<MoveType, Partial<Move>>> = {
  rise: { dir: "up", dist: 20, blur: 0 },
  slide: { dir: "left", dist: 60 },
  pop: { bounce: 0.5, ease: "spring" },
  focus: { blur: 14 },
  wipe: { dir: "right" },
  toast: { dist: 80, bounce: 0.3, ease: "spring" },
  typing: { cursor: true, ease: "linear" },
  words: { ease: "linear" },
  lines: { dist: 30 },
  count: { from: 0 },
  ticker: { ease: "linear" },
  stagger: { dist: 16 },
  grow: { dir: "right" },
  draw: { ease: "smooth" },
  highlight: { hl: "#fde68a" },
  scramble: { ease: "linear" },
};
/** a move with its kind's defaults filled in */
export const withDefaults = (m: Move): Move => ({ ...DEFAULTS[m.type], ...m });
/** kept for older looks: how far a slide travels */
export const SLIDE = 60;
/** A damped spring (Remotion's spring: damping, stiffness, mass) played over the animation's length: 0 → 1, settled
 * by the end (its time stretched so it is). */
const springAt = (x: number, damping = 10, stiffness = 100, mass = 1) => {
  if (x >= 1) return 1;
  const w0 = Math.sqrt(stiffness / mass), z = damping / (2 * Math.sqrt(stiffness * mass));
  const settle = Math.min(60, 6 / Math.max(0.05, z * w0)); // seconds of its own time until it is still
  const t = x * settle;
  if (z < 1) {
    const wd = w0 * Math.sqrt(1 - z * z);
    return 1 - Math.exp(-z * w0 * t) * (Math.cos(wd * t) + ((z * w0) / wd) * Math.sin(wd * t));
  }
  return 1 - (1 + w0 * t) * Math.exp(-w0 * t);
};
const bounceOut = (x: number) => {
  const n = 7.5625, d = 2.75;
  if (x < 1 / d) return n * x * x;
  if (x < 2 / d) return n * (x -= 1.5 / d) * x + 0.75;
  if (x < 2.5 / d) return n * (x -= 2.25 / d) * x + 0.9375;
  return n * (x -= 2.625 / d) * x + 0.984375;
};
/** 0 → 1 by an easing (Remotion's): smooth (cubic out), linear, in, in-out, overshoot (back out, by `bounce`),
 * elastic, bounce, spring (Remotion's spring with `sp`; else a soft overshoot by `bounce`) */
export const eased = (t: number, ease: Ease = "smooth", bounce = 0, sp?: { damping?: number; stiffness?: number; mass?: number }) => {
  const x = Math.max(0, Math.min(1, t));
  switch (ease) {
    case "linear":
      return x;
    case "in":
      return x ** 3;
    case "in-out":
      return x < 0.5 ? 4 * x ** 3 : 1 - (-2 * x + 2) ** 3 / 2;
    case "overshoot": {
      const c1 = 1.70158 * (0.5 + 2 * (bounce || 0.5)), c3 = c1 + 1;
      return 1 + c3 * (x - 1) ** 3 + c1 * (x - 1) ** 2;
    }
    case "elastic":
      return x === 0 || x === 1 ? x : 2 ** (-10 * x) * Math.sin((x * 10 - 0.75) * ((2 * Math.PI) / 3)) + 1;
    case "bounce":
      return bounceOut(x);
    case "spring": {
      if (sp && (sp.damping !== undefined || sp.stiffness !== undefined || sp.mass !== undefined)) return springAt(x, sp.damping, sp.stiffness, sp.mass);
      const c = 3 * bounce;
      return 1 + (c + 1) * (x - 1) ** 3 + c * (x - 1) ** 2;
    }
    default:
      return 1 - (1 - x) ** 3;
  }
};

/** Where an animation is at a frame of the scene: 1 shown as it ends up, 0 not yet (or no longer) there; null when
 * it isn't playing (before an in, the thing is held hidden: 0; a press isn't drawn outside its time). */
export const moveAt = (m: Move, frame: number, out: boolean): number | null => {
  const e = (t: number) => eased(t, m.ease ?? DEFAULTS[m.type]?.ease, m.bounce ?? DEFAULTS[m.type]?.bounce, m);
  if (!out) {
    if (frame < m.at) return m.type === "press" ? null : 0;
    if (frame >= Math.max(m.at + m.frames, m.type === "press" ? 0 : (m.till ?? 0))) return null;
    return m.type === "press" ? Math.min(1, (frame - m.at + 1) / m.frames) : e((frame - m.at + 1) / m.frames);
  }
  const from = m.at - m.frames;
  if (frame < from) return null;
  if (frame >= m.at) return 0;
  return 1 - e((frame - from + 1) / m.frames);
};

export const r1 = (n: number) => Math.round(n * 10) / 10;
/** a marker behind its words, swept in to `p` of their width (each line its own, as a marker pen would) */
export const marker = (colour: string, p: number): Record<string, string> => ({
  "background-image": `linear-gradient(${colour}, ${colour})`,
  "background-repeat": "no-repeat",
  "background-position": "0 88%",
  "background-size": `${r1(p * 100)}% 42%`,
  "box-decoration-break": "clone",
  "-webkit-box-decoration-break": "clone",
});
/** a direction's sign along x and y: where it comes from is the other way (up comes from below) */
export const along = (dir: Dir) => ({ up: [0, 1], down: [0, -1], left: [1, 0], right: [-1, 0] })[dir];


/** What an animation draws at a frame (``now``: it, how far through, and whether it is going out), on top of a
 * base scale and offset, into ``s``; ``highlightIn``: a highlight stays once it has swept in. */
export const drawMove = (s: Record<string, string>, now: [Move, number, boolean] | null, highlightIn: Move | undefined, frame: number | undefined, scale: number, x: number, y: number): Record<string, string> => {
  let sx = scale, sy = sx, dx = x, dy = y;
  if (now && now[0].part === "words") {
    // only the words: the box is left as the scene draws it
    const [m, p] = now;
    const pc = Math.round(Math.max(0, Math.min(1, p)) * 1000) / 10;
    if (m.type === "fade") s["-webkit-text-fill-color"] = `color-mix(in srgb, currentColor ${pc}%, transparent)`;
    if (m.type === "focus") {
      const b = r1((1 - Math.max(0, Math.min(1, p))) * (m.blur ?? 14));
      s["-webkit-text-fill-color"] = `color-mix(in srgb, currentColor ${Math.round(pc * pc) / 100}%, transparent)`;
      if (b > 0) s["text-shadow"] = `0 0 ${b}px color-mix(in srgb, currentColor ${pc}%, transparent)`;
    }
  } else if (now) {
    const [m, p, out] = now;
    const q = (out ? -1 : 1) * (1 - p); // how far from where it ends up (going out, on past it)
    const clampP = Math.max(0, Math.min(1, p));
    let shows = clampP;
    const [ax, ay] = along(m.dir ?? "up");
    switch (m.type) {
      case "rise":
      case "slide":
      case "toast":
        dx += ax * (m.dist ?? 0) * q;
        dy += ay * (m.dist ?? 0) * q;
        shows = Math.min(1, clampP * (m.type === "slide" ? 1.6 : 2));
        if (m.blur && Math.abs(q) > 0.001) s.filter = `blur(${r1(Math.abs(q) * m.blur)}px)`;
        break;
      case "pop":
        sx *= 0.6 + 0.4 * p, sy = sx;
        shows = Math.min(1, clampP * 2);
        break;
      case "scale":
        sx *= 0.85 + 0.15 * p, sy = sx;
        break;
      case "zoom":
        sx *= 1 + 0.2 * (1 - p), sy = sx;
        break;
      case "focus":
        if (Math.abs(q) > 0.001) s.filter = `blur(${r1(Math.abs(q) * (m.blur ?? 14))}px)`;
        sx *= 1 + 0.04 * Math.abs(q), sy = sx;
        break;
      case "wipe": {
        const cut = r1(Math.abs(q) * 100);
        const side = { right: `0 ${cut}% 0 0`, left: `0 0 0 ${cut}%`, up: `${cut}% 0 0 0`, down: `0 0 ${cut}% 0` }[m.dir ?? "right"];
        s["clip-path"] = `inset(${side})`;
        shows = 1;
        break;
      }
      case "lines": {
        // rises from under its own lower edge, which hides it until it is through
        const d = (m.dist ?? 30) * Math.abs(q);
        dy += d;
        s["clip-path"] = `inset(0 0 ${r1(d)}px 0)`;
        shows = 1;
        break;
      }
      case "grow":
        if (m.dir === "up") (sy *= clampP, (s["transform-origin"] = "center bottom"));
        else (sx *= clampP, (s["transform-origin"] = "left center"));
        shows = 1;
        break;
      case "press":
        sx *= 1 - 0.06 * Math.sin(Math.PI * clampP), sy = sx;
        shows = 1;
        break;
      case "none":
        shows = p > 0 ? 1 : 0; // there from its start, as it ends up: no movement
        break;
      case "highlight":
        Object.assign(s, marker(m.hl ?? "#fde68a", clampP));
        shows = 1;
        break;
      default:
        // fade; the words shown bit by bit, the rows one by one and the strokes drawn along show it whole
        if (REVEAL.includes(m.type) || INSIDE.includes(m.type)) shows = p > 0 || out ? 1 : 0;
    }
    if (m.type !== "press") {
      s.opacity = String(Math.round((m.op ?? 1) * shows * 1000) / 1000);
      if (m.tf) s.transform = m.tf;
    }
  }
  // a highlight stays once it has swept in
  if (!now && highlightIn?.type === "highlight" && frame !== undefined && frame >= highlightIn.at + highlightIn.frames) Object.assign(s, marker(highlightIn.hl ?? "#fde68a", 1));
  if (sx !== 1 || sy !== 1) s.scale = sx === sy ? String(Math.round(sx * 10000) / 10000) : `${Math.round(sx * 10000) / 10000} ${Math.round(sy * 10000) / 10000}`;
  if (dx || dy) s.translate = `${r1(dx)}px ${r1(dy)}px`;
  return s;
};

/** An entry's own animation at a frame (no hold, no way out): the move with its defaults, and how far through. */
export const playingIn = (m: Move | undefined, frame: number | undefined): [Move, number, boolean] | null => {
  if (!m || frame === undefined) return null;
  const w = withDefaults(m);
  const p = moveAt(w, frame, false);
  return p === null ? null : [w, p, false];
};

// ---------------------------------------------------------------- words shown bit by bit (typing, word by word, counting)
/** Its numbers counted up to `p` of themselves ("1,240 users" → "620 users" halfway), written as they are
 * (separators, decimals). */
export const countedTo = (text: string, p: number, from = 0): string =>
  p >= 1
    ? text
    : text.replace(/\d[\d,]*(\.\d+)?/g, (n) => {
        const dec = n.includes(".") ? n.split(".")[1]!.length : 0;
        const to = Number(n.replace(/,/g, ""));
        const v = Math.max(0, from + (to - from) * Math.max(0, p));
        const s = v.toFixed(dec);
        if (!n.includes(",")) return s;
        const [i, f] = s.split(".");
        return i!.replace(/\B(?=(\d{3})+(?!\d))/g, ",") + (f ? `.${f}` : "");
      });

/** Its digits rolling and locking left to right at `p` (a ticker): a digit not yet locked shows one that changes
 * every frame; separators and the rest stay. */
/** Its letters shuffling and settling left to right at `p` (a decode): a letter not yet settled shows another that
 * changes every few frames; spaces and punctuation stay. */
export const scrambledTo = (text: string, p: number, frame: number): string => {
  if (p >= 1) return text;
  const chars = [...text], n = chars.length || 1, set = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789";
  return chars.map((c, i) => (/[A-Za-z0-9]/.test(c) && (i + 1) / n > p ? set[(c.charCodeAt(0) * 7 + Math.floor(frame / 2) * 13 + i * 31) % set.length]! : c)).join("");
};
export const tickedTo = (text: string, p: number, frame: number): string => {
  if (p >= 1) return text;
  const n = (text.match(/\d/g) ?? []).length;
  let i = 0;
  return text.replace(/\d/g, (d) => {
    const locked = (i + 1) / n <= p;
    const k = i++;
    return locked ? d : String((Number(d) + frame * 3 + k * 7) % 10);
  });
};
/** the caret a typewriter shows while it types (the kit's Caret, as a letter) */
export const CARET = "\u258F";

/** How much of `text` shows when `p` of it is through: letters, or whole words (and the spaces between). */
export const shownPart = (text: string, p: number, words: boolean): string => {
  if (p >= 1) return text;
  if (p <= 0) return "";
  if (!words) return text.slice(0, Math.round(text.length * p));
  const bits = text.split(/(\s+)/);
  const n = Math.round(bits.filter((b) => b.trim()).length * p);
  let seen = 0, out = "";
  for (const b of bits) {
    if (b.trim()) {
      if (seen >= n) break;
      seen++;
    }
    out += b;
  }
  return out.trimEnd();
};
