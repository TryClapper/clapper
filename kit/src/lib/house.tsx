// The house look: clean, light and minimal (from the Cal.com film the client liked). Use it when the site's own
// type or product look can't be read with confidence (capture says "type NOT read", the home page failed, or the
// site shows no product screens). When the site's look is clear, follow the site instead; never force this.
//
// Type: headlines in brand.font (house: Inter Tight 400, 0em tracking; nothing on screen heavier than the headline), product UI in brand.ui (house: Inter),
// labels and code in brand.mono. Product UI: a white window on a soft grey dotted stage, light-grey sidebar,
// near-black primary, three greys for text, green for success.
import React from "react";
import { AbsoluteFill } from "remotion";
import type { LucideIcon } from "lucide-react";
import { brand } from "./spec";
import { LOOK, keyStyle } from "./look";

export const H = {
  head: brand.font || "Inter Tight",
  ui: brand.ui || "Inter",
  mono: brand.mono || "JetBrains Mono",
  stage: "#F3F4F6",
  window: "#FFFFFF",
  sidebar: "#F7F8F9",
  subtle: "#F3F4F6",
  active: "#E5E7EB",
  line: "#E5E7EB",
  lineStrong: "#D1D5DB",
  ink: "#242424",
  text: "#242424",
  text2: "#5F6570",
  text3: "#9CA3AF",
  green: "#22C55E",
  greenText: "#15803D",
  greenBg: "#DCFCE7",
};

/** Headline tracking at display / headline sizes (40 px and up). Under 40 px headlines always get 0em
 *  (`headAt`): negative tracking makes small type touch. "0em" is the house default (the owner picked regular
 *  400 at 0em, like premium launch films; -0.006em and 500 / 600 were turned down). */
export const HEAD_TRACK = "0em";
/** Headline tracking for a given size: HEAD_TRACK at 40 px and up, 0em below. */
export const headTrack = (size: number) => (size >= 40 ? HEAD_TRACK : "0em");

/** The house type scale at 1920 × 1080 (px, weight, tracking in em). Nothing on screen below 13 px. */
export const TYPE = {
  display: { fontSize: 76, fontWeight: 400, letterSpacing: HEAD_TRACK, lineHeight: 1.05 },
  headline: { fontSize: 58, fontWeight: 400, letterSpacing: HEAD_TRACK, lineHeight: 1.08 },
  stat: { fontSize: 44, fontWeight: 500, letterSpacing: "0em", lineHeight: 1.1 },
  sub: { fontSize: 26, fontWeight: 500, letterSpacing: "0em", lineHeight: 1.35 },
  body: { fontSize: 20, fontWeight: 500, lineHeight: 1.45 },
  pageTitle: { fontSize: 32, fontWeight: 400, letterSpacing: "0em", lineHeight: 1.15 },
  ui: { fontSize: 16, fontWeight: 500, lineHeight: 1.4 },
  uiStrong: { fontSize: 16, fontWeight: 500, lineHeight: 1.4 },
  uiSmall: { fontSize: 14, fontWeight: 500, lineHeight: 1.4 },
  label: { fontSize: 13, fontWeight: 500, letterSpacing: "0.06em", textTransform: "uppercase" as const },
} satisfies Record<string, React.CSSProperties>;

/** The headline weight: the site's (brand.displayWeight) when capture measured it, else the house 400 (regular). */
export const HEAD_WEIGHT = Number(brand.displayWeight) || 400;

/** Type roles every style scene sets its text with, so all styles share the house type (or the site's, through
 *  brand.font / brand.ui / brand.mono / brand.displayWeight). The scene picks the size from TYPE (nothing on
 *  screen below 13 px after any scaling):
 *  head  = headlines, punch lines, titles over a scene (the video's headline look; use `headAt(size)`)
 *  stat  = big numbers and counts (brand.font 500)
 *  ui / uiStrong = product UI, cards, rows, chips (brand.ui 500; titles differ by size and colour, never by a
 *                  weight heavier than the headline's)
 *  mono / label  = IDs, timestamps, code / small uppercase labels (brand.mono 500) */
/** The type of every headline in the film, first line to closer: the video's headline look (look.tsx), whatever
 *  the site uses (the owner, 2026-11-29). The site's type (H.head / H.ui, brand.displayWeight) is for product
 *  screens only. */
const PROBLEM = { fontFamily: LOOK.family, fontWeight: LOOK.weight, letterSpacing: LOOK.track, lineHeight: 1.08 };

/** Headline type once the product is on screen (solution, gather line, closer): the same look as the problem. */
export const SOL = { family: LOOK.family, weight: LOOK.weight, track: LOOK.track, scale: LOOK.scale };

export const ROLE = {
  /** problem and hook lines, punch lines over the problem */
  problem: PROBLEM,
  /** headlines in the product / solution phase and the closer (never product screens: they use H.head / H.ui) */
  head: { fontFamily: SOL.family, fontWeight: SOL.weight, letterSpacing: SOL.track, lineHeight: 1.08 },
  stat: { fontFamily: H.head, fontWeight: 500, letterSpacing: "0em", lineHeight: 1.1 },
  ui: { fontFamily: H.ui, fontWeight: 500, letterSpacing: "0em" },
  uiStrong: { fontFamily: H.ui, fontWeight: 500, letterSpacing: "0em" },
  mono: { fontFamily: H.mono, fontWeight: 500, letterSpacing: "0em" },
  label: { fontFamily: H.mono, fontWeight: 500, letterSpacing: "0.06em", textTransform: "uppercase" as const },
} satisfies Record<string, React.CSSProperties>;

/** ROLE.head at a given size (the look's own scale applied). */
export const headAt = (size: number): React.CSSProperties =>
  ({ ...ROLE.head, fontSize: Math.round(size * SOL.scale) });

/** ROLE.problem at a given size (the look's own size scale, so every look fills the same space). */
export const problemAt = (size: number): React.CSSProperties => ({ ...ROLE.problem, fontSize: Math.round(size * LOOK.scale) });

const emProps = (key: React.CSSProperties, ink: string) => {
  const { color, ...around } = key;
  return { emColor: (color as string | undefined) ?? ink, emStyle: around };
};

/** FocusText props for a problem / hook line (`*word*` is the key word): the video's headline look, its key word
 *  in the look's red treatment. Spread into FocusText; pass `color` after it for a dark stage. */
export const problemText = (size: number, dark = false) => ({
  font: LOOK.family, weight: LOOK.weight, tracking: LOOK.track, size: Math.round(size * LOOK.scale), lineHeight: 1.08,
  ...emProps(keyStyle("problem", dark), dark ? "#FFFFFF" : "#111318"),
});

/** FocusText props for a headline once the product is on screen (solution, gather line, closer): the same look as
 *  the problem; the key word in the product's colour. */
export const headText = (size: number, dark = false) =>
  ({ font: LOOK.family, weight: LOOK.weight, tracking: LOOK.track, size: Math.round(size * LOOK.scale), lineHeight: 1.08,
    ...emProps(keyStyle("product", dark), dark ? "#FFFFFF" : "#111318") });

export const PASTEL =["#FDDCA8", "#C7D2FE", "#BBF7D0", "#FBCFE8", "#BAE6FD", "#FDE68A", "#DDD6FE", "#FECACA"];

/** Light stage behind app windows: soft grey with a faint dot grid and a lighter top. */
export const Stage: React.FC<{ opacity?: number }> = ({ opacity = 1 }) => (
  <AbsoluteFill style={{ opacity, background: H.stage }}>
    <AbsoluteFill style={{ backgroundImage: "radial-gradient(rgba(36,36,36,0.07) 1.2px, transparent 1.6px)", backgroundSize: "30px 30px" }} />
    <AbsoluteFill style={{ background: "radial-gradient(55% 45% at 50% 0%, rgba(255,255,255,0.9), transparent 70%)" }} />
  </AbsoluteFill>
);

export const CHROME = 48;
/** Browser window: muted dots, centred URL pill, hairline border, one soft shadow. */
export const Win: React.FC<{ x: number; y: number; w: number; h: number; url: string; children?: React.ReactNode; style?: React.CSSProperties }> = ({ x, y, w, h, url, children, style }) => (
  <div style={{ position: "absolute", left: x, top: y, width: w, height: h, borderRadius: 16, overflow: "hidden", background: H.window, border: `1px solid ${H.line}`,
    boxShadow: "0 1px 2px rgba(17,24,39,0.05), 0 40px 90px -40px rgba(17,24,39,0.28)", fontFamily: H.ui, color: H.text, ...style }}>
    <div style={{ position: "relative", height: CHROME, display: "flex", alignItems: "center", borderBottom: `1px solid ${H.line}`, background: "#FAFAFA" }}>
      <div style={{ position: "absolute", left: 20, display: "flex", gap: 8 }}>{[0, 1, 2].map((i) => <span key={i} style={{ width: 12, height: 12, borderRadius: 6, background: "#D9DCE1" }} />)}</div>
      <div style={{ margin: "0 auto", height: 30, minWidth: 300, padding: "0 18px", borderRadius: 8, background: H.subtle, display: "flex", alignItems: "center", justifyContent: "center", fontSize: 14, color: H.text2 }}>{url}</div>
    </div>
    <div style={{ position: "absolute", left: 0, top: CHROME, width: w, height: h - CHROME }}>{children}</div>
  </div>
);

export const Badge: React.FC<{ children: React.ReactNode; tone?: "neutral" | "green" | "dark"; Icon?: LucideIcon }> = ({ children, tone = "neutral", Icon }) => {
  const [c, bg] = tone === "green" ? [H.greenText, H.greenBg] : tone === "dark" ? ["#fff", H.ink] : [H.text2, H.subtle];
  return <span style={{ display: "inline-flex", alignItems: "center", gap: 6, height: 26, padding: "0 10px", borderRadius: 7, fontFamily: H.ui, fontSize: 13, fontWeight: 500,
    color: c, background: bg, whiteSpace: "nowrap" }}>{Icon && <Icon size={13} strokeWidth={2.5} />}{children}</span>;
};

export const Btn: React.FC<{ children: React.ReactNode; Icon?: LucideIcon; dark?: boolean; h?: number; style?: React.CSSProperties }> = ({ children, Icon, dark, h = 40, style }) => (
  <div style={{ height: h, padding: "0 16px", borderRadius: 10, display: "inline-flex", alignItems: "center", justifyContent: "center", gap: 8, fontFamily: H.ui, fontSize: 15, fontWeight: 500,
    whiteSpace: "nowrap", boxSizing: "border-box", background: dark ? H.ink : "#fff", color: dark ? "#fff" : H.text, border: `1px solid ${dark ? H.ink : H.line}`, ...style }}>
    {Icon && <Icon size={16} strokeWidth={2.2} />}{children}
  </div>
);

// sidebar geometry, exported so the camera and cursor can aim at it
export const SIDE_USER = 64, SIDE_ROW = 36, SIDE_GAP = 2;
/** Light-grey sidebar: user on top, icon + label rows, a grey active row, help pinned at the bottom. */
export const Side: React.FC<{ x: number; y: number; w: number; h: number; user: React.ReactNode; nav: [string, LucideIcon][]; active: string; help?: LucideIcon; helpLabel?: string }> = ({ x, y, w, h, user, nav, active, help: Help, helpLabel }) => (
  <div style={{ position: "absolute", left: x, top: y, width: w, height: h, background: H.sidebar, borderRight: `1px solid ${H.line}`, boxSizing: "border-box", padding: "0 12px", fontFamily: H.ui }}>
    <div style={{ height: SIDE_USER, display: "flex", alignItems: "center", gap: 10, padding: "0 8px" }}>{user}</div>
    {nav.map(([n, Icon]) => {
      const on = n === active;
      return (
        <div key={n} style={{ height: SIDE_ROW, marginBottom: SIDE_GAP, display: "flex", alignItems: "center", gap: 11, padding: "0 10px", borderRadius: 8, fontSize: 15,
          fontWeight: on ? 600 : 500, color: on ? H.ink : H.text2, background: on ? H.active : "transparent" }}>
          <Icon size={17} strokeWidth={2} color={on ? H.ink : H.text2} />{n}
        </div>
      );
    })}
    {Help && (
      <div style={{ position: "absolute", left: 12, right: 12, bottom: 12, height: SIDE_ROW, display: "flex", alignItems: "center", gap: 11, padding: "0 10px", fontSize: 15, fontWeight: 500, color: H.text2 }}>
        <Help size={17} strokeWidth={2} />{helpLabel}
      </div>
    )}
  </div>
);

/** Page header inside the app: quiet breadcrumb, then a 32 px title and one line of muted copy. */
export const PageHead: React.FC<{ crumb?: string; title: string; sub?: string; right?: React.ReactNode }> = ({ crumb, title, sub, right }) => (
  <div style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", gap: 24, fontFamily: H.ui }}>
    <div>
      {crumb && <div style={{ ...TYPE.uiSmall, color: H.text3, marginBottom: 6 }}>{crumb}</div>}
      <div style={{ ...TYPE.pageTitle, fontFamily: H.head, color: H.ink }}>{title}</div>
      {sub && <div style={{ ...TYPE.ui, color: H.text2, marginTop: 6 }}>{sub}</div>}
    </div>
    {right && <div style={{ display: "flex", gap: 10, alignItems: "center" }}>{right}</div>}
  </div>
);
