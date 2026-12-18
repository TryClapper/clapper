// A scene's motion table, played. The AI may write any motion it likes, any way; a scene's `MOTION` table says
// what each animated thing is and how it moves, in plain values a person can read and change:
//
//   export const MOTION = {
//     reply: { kind: "text", anim: "focus", at: T.reply, dur: 24, blur: 14, color: "#111827" },
//     open:  { kind: "number", anim: "count", at: T.flood, dur: 60, from: 0 },
//     card:  { kind: "card", anim: "custom" },          // its own motion, written in the scene: shown, not replayed
//   };
//   <div data-motion="reply" style={{ ...motionStyle(MOTION.reply, frame) }}>{motionText(MOTION.reply, words, frame)}</div>
//
// Played through these helpers, a change to an entry (its animation, start, length, direction, colours…) changes
// what the scene draws. An entry the scene animates its own way says `anim: "custom"`: nothing here touches it.
import type React from "react";
import { DIRS, EASES, WORDS_ONLY, CARET, countedTo, DEFAULTS, type Move, MOVE_TYPES, type MoveType, SPRING, scrambledTo, shownPart, drawMove, playingIn, tickedTo, withDefaults, eased } from "./moves";

export type MotionEntry = {
  kind?: string; anim?: string; at?: number; dur?: number;
  // plain words, as a table written without types has them (`dir: "up"`); others than these are ignored
  dir?: string; dist?: number; blur?: number; bounce?: number; ease?: string;
  from?: number; to?: number; size?: number; color?: string; bg?: string; border?: string; on?: boolean; words?: string;
  /** a spring's settings (Remotion's), a highlight's colour */
  damping?: number; stiffness?: number; mass?: number; hl?: string;
  /** its words' font (one of the renderer's) and weight */
  font?: string; weight?: number;
  /** alike elements share a group: changed all at once */
  group?: string;
  /** "words": only its words animate (a message bubble's), its box stays as drawn */
  part?: string;
  [own: string]: unknown;
};

/** Whether an entry's animation is one of the kit's (so these helpers play it), not the scene's own. A scene may
 * keep its own motion and still let a person swap it: `kitAnim(MOTION.x) ? motionStyle(MOTION.x, f) : ownStyle`. */
export const kitAnim = (e: MotionEntry): boolean => typeof e.anim === "string" && (MOVE_TYPES as readonly string[]).includes(e.anim);

const moveOf = (e: MotionEntry): Move | null => {
  if (!e.anim || !(MOVE_TYPES as readonly string[]).includes(e.anim)) return null;
  const m: Move = { type: e.anim as MoveType, at: Math.max(0, Math.round(e.at ?? 0)), frames: Math.max(1, Math.round(e.dur ?? 20)) };
  const ok = { dir: (v: unknown) => DIRS.includes(v as never), ease: (v: unknown) => EASES.includes(v as never), num: (v: unknown) => typeof v === "number" && Number.isFinite(v) };
  for (const k of ["dir", "dist", "blur", "bounce", "ease", "from"] as const) {
    const v = e[k];
    if (v !== undefined && (k === "dir" ? ok.dir(v) : k === "ease" ? ok.ease(v) : ok.num(v))) (m as Record<string, unknown>)[k] = v;
  }
  for (const k of ["damping", "stiffness", "mass"] as const) {
    const v = e[k];
    if (ok.num(v) && (v as number) >= SPRING[k][0] && (v as number) <= SPRING[k][1]) m[k] = v as number;
  }
  if (typeof e.hl === "string" && /^#[0-9a-fA-F]{6}$/.test(e.hl)) m.hl = e.hl.toLowerCase();
  if (typeof e.cursor === "boolean") m.cursor = e.cursor;
  if (e.part === "words" && WORDS_ONLY.includes(m.type)) m.part = "words";
  return withDefaults(m);
};
const camel = (k: string) => k.replace(/^-webkit-/, "Webkit-").replace(/-([a-z])/g, (_, c: string) => c.toUpperCase());

/** How far through its animation an entry is at a frame (0 → 1; 1 once done, and for `custom`). */
export const motionAt = (e: MotionEntry, frame: number): number => {
  const m = moveOf(e);
  if (!m) return 1;
  return frame < m.at ? 0 : frame >= m.at + m.frames ? 1 : eased((frame - m.at + 1) / m.frames, m.ease ?? DEFAULTS[m.type]?.ease, m.bounce ?? DEFAULTS[m.type]?.bounce, m);
};

/** The styles an entry draws at a frame: its animation (none for `custom`) and its colours and size. */
export const motionStyle = (e: MotionEntry, frame: number, svg = false): React.CSSProperties => {
  const m = moveOf(e);
  // played by a kit animation, it stays on its own layer before, while and after it plays (an opacity or a move puts
  // it there while it plays): otherwise, once done, it drops behind what the scene positions over it (a backdrop)
  const out: Record<string, string | number> = m && !svg ? { isolation: "isolate" } : {};
  for (const [k, v] of Object.entries(drawMove({}, playingIn(m ?? undefined, frame), m ?? undefined, frame, 1, 0, 0))) out[camel(k)] = v;
  if (e.color) out.color = e.color;
  if (e.bg) out[svg ? "fill" : "backgroundColor"] = e.bg;
  if (e.border) out[svg ? "stroke" : "borderColor"] = e.border;
  if (e.size) out.fontSize = e.size;
  if (typeof e.font === "string" && e.font) out.fontFamily = `"${e.font.replace(/["\\]/g, "")}", system-ui, sans-serif`;
  if (typeof e.weight === "number" && e.weight >= 100 && e.weight <= 900) out.fontWeight = Math.round(e.weight / 100) * 100;
  return out as React.CSSProperties;
};

/** Its styles split for a thing with a box and words in it: what goes on the box, what goes on the words (an entry
 * with `part: "words"` animates only the words). */
export const motionParts = (e: MotionEntry, frame: number): { box: React.CSSProperties; words: React.CSSProperties } =>
  e.part === "words" ? { box: {}, words: motionStyle(e, frame) } : { box: motionStyle(e, frame), words: {} };

/** The words an entry shows at a frame: typed out, word by word, counted or ticking (as written for the others). */
export const motionText = (e: MotionEntry, text: string, frame: number): string => {
  const m = moveOf(e);
  if (!m || !["typing", "words", "count", "ticker", "scramble"].includes(m.type)) return text;
  const p = frame < m.at ? 0 : frame >= m.at + m.frames ? 1 : (frame - m.at + 1) / m.frames;
  if (m.type === "count") return countedTo(text, eased(p, m.ease ?? "smooth"), e.from ?? 0);
  if (m.type === "ticker") return tickedTo(text, p, frame);
  if (m.type === "scramble") return scrambledTo(text, p, frame);
  const shown = shownPart(text, p, m.type === "words");
  return m.type === "typing" && e.cursor !== false && p > 0 && p < 1 ? shown + CARET : shown;
};

/** A switch or check: on once its animation is through (or as written, `on`). */
export const motionOn = (e: MotionEntry, frame: number): boolean => (e.on ?? true) && motionAt(e, frame) >= 0.5;

// ---------- the camera and keyframes: lists of points in time
//
//   export const CAMERA = [{ at: 0, x: 960, y: 540, zoom: 1 }, { at: T.pull, x: 960, y: 470, zoom: 1.6, ease: "smooth" }];
//   const cam = cameraAt(CAMERA, frame);                          // { x, y, zoom, …any other number it has }
//   row: { kind: "card", anim: "custom", keys: [{ at: 0, x: -400, opacity: 0 }, { at: 20, x: 0, opacity: 1 }] }
//   <div data-motion="row" style={keysAt(MOTION.row.keys, frame)} />
//
// Every number of a point moves smoothly to the next point's (a point's `ease`: how it gets there: smooth, linear,
// spring, or "hold" to jump). Before the first point it is the first; after the last, the last. Points' values
// may be changed, and points added or deleted; the scene reads the list as it is.
export type Point = { at: number; ease?: string; [value: string]: number | string | boolean | undefined };

/** Every number of a list of points at a frame (the points in time order). */
export const pointsAt = (points: readonly Point[], frame: number): Record<string, number> => {
  const ps = [...points].filter((p) => typeof p.at === "number").sort((a, b) => a.at - b.at);
  if (!ps.length) return {};
  const nums = (p: Point) => Object.fromEntries(Object.entries(p).filter(([k, v]) => k !== "at" && typeof v === "number")) as Record<string, number>;
  if (frame <= ps[0]!.at) return nums(ps[0]!);
  const i = ps.findIndex((p) => p.at > frame);
  if (i < 0) return nums(ps[ps.length - 1]!);
  const a = ps[i - 1]!, b = ps[i]!;
  const t = (frame - a.at) / Math.max(1, b.at - a.at);
  const how = b.ease ?? "smooth";
  const k = how === "hold" ? 0 : eased(t, (EASES as readonly string[]).includes(how) ? (how as never) : "smooth", how === "spring" ? 0.4 : 0);
  const from = nums(a), to = nums(b), out: Record<string, number> = {};
  for (const key of new Set([...Object.keys(from), ...Object.keys(to)])) {
    const x = from[key] ?? to[key]!, y = to[key] ?? from[key]!;
    out[key] = x + (y - x) * k;
  }
  return out;
};

/** Where the camera is at a frame: x and y (what it looks at, in the scene's 1920 × 1080) and zoom, and any other
 * number its points have. */
export const cameraAt = (points: readonly Point[], frame: number): { x: number; y: number; zoom: number; [value: string]: number } => {
  const v = pointsAt(points, frame);
  return { x: 960, y: 540, zoom: 1, ...v };
};

/** An element's styles from its keyframes at a frame: x, y (px), scale, rot (deg), opacity, blur (px). */
export const keysAt = (keys: readonly Point[] | undefined, frame: number): React.CSSProperties => {
  if (!keys?.length) return {};
  const v = pointsAt(keys, frame);
  const out: Record<string, string | number> = {};
  if (v.x !== undefined || v.y !== undefined) out.translate = `${Math.round((v.x ?? 0) * 10) / 10}px ${Math.round((v.y ?? 0) * 10) / 10}px`;
  if (v.scale !== undefined) out.scale = Math.round(v.scale * 10000) / 10000;
  if (v.rot !== undefined) out.rotate = `${Math.round(v.rot * 100) / 100}deg`;
  if (v.opacity !== undefined) out.opacity = Math.max(0, Math.min(1, v.opacity));
  if (v.blur) out.filter = `blur(${Math.round(Math.max(0, v.blur) * 10) / 10}px)`;
  return out as React.CSSProperties;
};

/** The camera table as the kit's other cameras read it, so a scene keeps its own camera and the table still
 *  says where it goes: `shotAt(frame, shotKeys(CAMERA))` (Rig: x, y, z, zoom, focus, roll) and
 *  `camAt(frame, camKeys(CAMERA))` (follow camera: x, y, zoom). */
export const shotKeys = (points: readonly Point[]): [number, Record<string, number>][] =>
  [...points].filter((p) => typeof p.at === "number").sort((a, b) => a.at - b.at)
    .map((p) => [p.at, Object.fromEntries(Object.entries(p).filter(([k, v]) => k !== "at" && typeof v === "number")) as Record<string, number>]);
export const camKeys = (points: readonly Point[]): [number, number, number, number][] => {
  const c = (p: Point, k: string, d: number) => (typeof p[k] === "number" ? (p[k] as number) : d);
  return [...points].filter((p) => typeof p.at === "number").sort((a, b) => a.at - b.at)
    .map((p) => [p.at, c(p, "x", 960), c(p, "y", 540), c(p, "zoom", 1)]);
};
