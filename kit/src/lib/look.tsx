// The headline look: the type for headlines, punch lines and titles over a scene (never product screens, which
// keep the site's type). Three looks, one per style (head-looks.json):
//   serif  = Instrument Serif; the key word in italic, in colour   (calm: Day, Dilemma, Relay)
//   marker = Sora 700; a marker-pen stroke behind the key word       (Tangle, Haystack and others)
//   box    = Outfit 700; the key word in a solid coloured box        (Pile, Flood, Switch)
// The key word is red only while it names the problem; once the product is on screen it takes the product's colour.
import React from "react";
import { brand, spec } from "./spec";
import table from "./head-looks.json";

export type LookName = keyof typeof table.looks;
export type Look = (typeof table.looks)[LookName] & { name: LookName };

/** The look for these scene component names (brand.headLook wins when it names a look). */
export const lookFor = (components: string[], override?: string): Look => {
  const pick = (n: string) => ({ ...table.looks[n as LookName], name: n as LookName });
  if (override && override in table.looks) return pick(override);
  const video = (table as { video?: string }).video; // this video's style's look, written by the server
  if (video && video in table.looks) return pick(video);
  for (const c of components) {
    const hit = table.byScene.find(([prefix]) => c.startsWith(prefix));
    if (hit) return pick(hit[1]);
  }
  return pick(table.fallback);
};

export const LOOK: Look = lookFor((spec.scenes ?? []).map((s) => s.component), brand.headLook);

const RED = "#E5484D";
const MARKER = "#FFD54A";

/** `#rrggbb` (or `#rgb`) at an alpha, for tints of the product's colour. */
export const rgba = (hex: string, a: number) => {
  let h = (hex || "#FF6C37").replace("#", "");
  if (h.length === 3) h = [...h].map((c) => c + c).join("");
  const n = parseInt(h.slice(0, 6), 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
};

/** The key word's style. tone "problem" = red (marker: yellow); "product" = the product's colour.
 *  `dark` = on a dark background (the marker's tint deepens so it doesn't glow). */
export const keyStyle = (tone: "problem" | "product" = "problem", dark = false, look: Look = LOOK): React.CSSProperties => {
  const c = tone === "problem" ? brand.danger || RED : brand.accent || "#FF6C37";
  const base: React.CSSProperties = { display: "inline-block", whiteSpace: "nowrap" };
  if (look.name === "serif") return { ...base, fontStyle: "italic", color: c, paddingRight: "0.06em" };
  if (look.name === "box") return { ...base, background: c, color: "#FFFFFF", padding: "0.03em 0.16em 0.09em", borderRadius: "0.14em", lineHeight: 1.12 };
  const ink = tone === "problem" ? MARKER : rgba(c, dark ? 0.42 : 0.32);
  return { ...base, background: `linear-gradient(transparent 56%, ${ink} 56%, ${ink} 92%, transparent 92%)`, padding: "0 0.06em" };
};

/** The key word of a headline, in the video's look. */
export const Key: React.FC<{ tone?: "problem" | "product"; dark?: boolean; style?: React.CSSProperties; children: React.ReactNode }> = ({ tone = "problem", dark, style, children }) => (
  <span style={{ ...keyStyle(tone, dark), ...style }}>{children}</span>
);
