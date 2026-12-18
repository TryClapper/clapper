// The client's logo, everywhere a video shows it (intro, turn, close, end card, corner lockups), in every style and
// theme. One rule for all of them:
// - A logo that already spells the name (a lockup: wide, or `hasName`) is shown ALONE. Never type the name again
//   beside it, under it or over it.
// - A square mark (an icon) gets the name beside it, in the brand's own font (its wordmark font, else its site's
//   primary font), never the theme's or the video's headline font.
// - No logo: the name alone, in that same font.
// - Where the logo enters, it moves (LogoReveal): never a plain fade of a flat picture.
// Launch videos: put the client's logo in public/ and name it in video.json `brand.logo` ("logo.png"), with
// `brand.wordFont` (their font) and, when its shape misleads, `brand.logoHasName` ("true" / "false").
import React, { useEffect, useState } from "react";
import { continueRender, delayRender, Easing, Img, staticFile } from "remotion";

export type LogoSource = {
  src?: string;
  aspect?: number;
  hasName?: boolean;
  name: string;
  font?: string;
  weight?: number;
};
export type LogoKind = "lockup" | "mark" | "none";

const aspects = new Map<string, number>();
/** A picture's width ÷ height; waits for an image to load (the render holds until it is known). */
export const useAspect = (src?: string, known?: number) => {
  const start = known ?? (src ? aspects.get(src) : 1);
  const [aspect, setAspect] = useState<number | undefined>(start);
  const [handle] = useState(() => (start === undefined ? delayRender("logo size") : null));
  useEffect(() => {
    if (handle === null || !src) return;
    const im = new Image();
    const done = (a: number) => { aspects.set(src, a); setAspect(a); continueRender(handle); };
    im.onload = () => done(im.naturalWidth && im.naturalHeight ? im.naturalWidth / im.naturalHeight : 1);
    im.onerror = () => done(1);
    im.src = src;
  }, [handle, src]);
  return aspect ?? 1;
};
/** light: it has light parts and dark parts of its own; ground: the solid box it sits on; lum: how light its own
 *  ink is (0 black … 1 white, over its opaque pixels), null when unknown */
type Look = { light: boolean; ground: string | null; lum?: number | null };
const looks = new Map<string, Look>();
const lumOf = (hex: string) => { const h = hex.replace("#", ""); const f = h.length === 3 ? h.split("").map((c) => c + c).join("") : h.slice(0, 6);
  const [r, g, b] = [0, 2, 4].map((i) => parseInt(f.slice(i, i + 2), 16) / 255); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
const svgHasLight = (svg: string) => {
  const cols = [...svg.matchAll(/(?:fill|stop-color|stroke)[=:]\s*"?\s*(#[0-9a-f]{3,8}|white)\b/gi)].map((m) => (m[1].toLowerCase() === "white" ? "#ffffff" : m[1]));
  const dark = cols.some((c) => lumOf(c) < 0.5) || /currentColor|fill="black"/i.test(svg) || /<(path|rect|circle|polygon)\b(?![^>]*\bfill=)/i.test(svg); // currentColor and no fill draw black
  return cols.some((c) => lumOf(c) > 0.75) && dark;
};
const hex2 = (n: number) => Math.round(n).toString(16).padStart(2, "0");
/** What the logo picture looks like: whether it has light parts of its own, and the solid colour of the box it
 *  sits on (`ground`: a logo cut from a page or a JPG keeps its background; the video lays that same colour around
 *  it so the box disappears). No box (see-through edges) or no single colour on its edges: `ground` is null. */
export const useLogoLook = (src?: string): Look => {
  const svg = src?.startsWith("data:image/svg+xml") ? decodeURIComponent(src.split(",", 2)[1] ?? "") : null;
  const known: Look | undefined = !src ? { light: false, ground: null } : svg !== null ? { light: svgHasLight(svg), ground: null, lum: svgLum(svg) } : looks.get(src);
  const [v, setV] = useState<Look | undefined>(known);
  const [handle] = useState(() => (known === undefined ? delayRender("logo look") : null));
  useEffect(() => {
    if (handle === null || !src) return;
    const done = (x: Look) => { looks.set(src, x); setV(x); continueRender(handle); };
    const im = new Image(); im.crossOrigin = "anonymous";
    im.onload = () => { try {
      const W = 96, H = Math.max(4, Math.round(W * im.naturalHeight / Math.max(1, im.naturalWidth)));
      const c = document.createElement("canvas"); c.width = W; c.height = H;
      const x = c.getContext("2d")!; x.drawImage(im, 0, 0, W, H); const d = x.getImageData(0, 0, W, H).data;
      let light = 0, dark = 0, sum = 0, n = 0;
      for (let i = 0; i < d.length; i += 4) { if (d[i + 3] < 128) continue; const l = (0.2126 * d[i] + 0.7152 * d[i + 1] + 0.0722 * d[i + 2]) / 255; sum += l; n++; if (l > 0.75) light++; else if (l < 0.5) dark++; }
      // the edge ring: one solid, opaque colour = the logo's own ground
      const ring: number[][] = [];
      for (let px = 0; px < W; px++) for (const py of [0, H - 1]) ring.push([...d.slice((py * W + px) * 4, (py * W + px) * 4 + 4)]);
      for (let py = 0; py < H; py++) for (const px of [0, W - 1]) ring.push([...d.slice((py * W + px) * 4, (py * W + px) * 4 + 4)]);
      const opaque = ring.filter((p) => p[3] > 240);
      let ground: string | null = null;
      if (opaque.length > ring.length * 0.9) {
        const med = [0, 1, 2].map((k) => opaque.map((p) => p[k]).sort((a, b) => a - b)[opaque.length >> 1]);
        const same = opaque.filter((p) => Math.abs(p[0] - med[0]) + Math.abs(p[1] - med[1]) + Math.abs(p[2] - med[2]) < 24).length;
        if (same > opaque.length * 0.85) ground = `#${med.map(hex2).join("")}`;
      }
      done({ light: light > 12 && dark > 12, ground, lum: n ? sum / n : null });
    } catch { done({ light: false, ground: null }); } };
    im.onerror = () => done({ light: false, ground: null });
    im.src = src;
  }, [handle, src]);
  return v ?? { light: false, ground: null };
};
const svgLum = (svg: string): number | null => {
  const cols = [...svg.matchAll(/(?:fill|stop-color|stroke)[=:]\s*"?\s*(#[0-9a-f]{3,8}|white)\b/gi)].map((m) => (m[1].toLowerCase() === "white" ? "#ffffff" : m[1]));
  if (/currentColor|fill="black"/i.test(svg) || /<(path|rect|circle|polygon)\b(?![^>]*\bfill=)/i.test(svg)) cols.push("#000000");
  return cols.length ? cols.reduce((a, c) => a + lumOf(c), 0) / cols.length : null;
};
/** Contrast of two luminances, as WCAG measures it (1 = none, 21 = black on white). */
export const contrastOf = (a: number, b: number) => (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
export const LOGO_CONTRAST = 2.2;
/** How a logo stands on a ground (the colour behind it) so it always reads: as it is when it reads there or sits
 *  on its own box; else on a plate in `plate` (the brand's dark) when the logo reads on that, else a logo all in
 *  one ink is recoloured to the ink that reads (`tone`), and one in several inks gets a black or white plate. */
export const logoOn = (look: Look, on?: string, plate?: string): { tone?: string; plated?: string } => {
  if (!on || look.ground || look.lum == null || !/^#[0-9a-f]{3,8}$/i.test(on)) return {};
  const g = lumOf(on);
  if (contrastOf(look.lum, g) >= LOGO_CONTRAST) return {};
  // the brand's own dark (or light) as a plate: the logo as its makers show it on their own dark slides
  if (plate && /^#[0-9a-f]{3,8}$/i.test(plate) && contrastOf(look.lum, lumOf(plate)) >= LOGO_CONTRAST) return { plated: plate };
  if (!look.light) return { tone: g > 0.5 ? "brightness(0)" : "brightness(0) invert(1)" };
  return { plated: look.lum > 0.5 ? "#14161A" : "#FFFFFF" };
};
/** Does the logo have light parts of its own (Notion's white cube face)? Then on a dark ground it keeps its own
 *  colours; only a logo all in dark ink is drawn white there. A logo on its own box is never recoloured. */
export const useHasLight = (src?: string) => { const L = useLogoLook(src); return L.light || !!L.ground; };
/** Ink that reads on a ground colour (text and lines laid over the logo's own ground). */
export const inkOn = (ground: string) => (lumOf(ground) > 0.55 ? { ink: "#14161A", sub: "#5B6068" } : { ink: "#F4F4F2", sub: "#A3A7AE" });
/** A wide logo (2:1 or wider) nearly always has the name in it; `hasName` overrides the guess. */
export const logoKind = (src: string | undefined, aspect: number, hasName?: boolean): LogoKind =>
  !src ? "none" : (hasName ?? aspect >= 2) ? "lockup" : "mark";

const OPEN = Easing.bezier(0.16, 1, 0.3, 1);
const lin = (t: number, a: number, d: number) => Math.min(1, Math.max(0, (t - a) / d));
const nameStyle = (L: LogoSource, size: number, ink: string): React.CSSProperties => ({
  font: `${L.weight ?? 650} ${size}px ${L.font ?? "inherit"}`, letterSpacing: "-0.02em", color: ink, whiteSpace: "nowrap", lineHeight: 1.1 });

/** The logo standing still (corners, sidebars, lockups inside a scene). `height` = the logo's (or the mark's) height. */
/** A picture of the logo, recoloured or on its plate when it wouldn't read on its ground (logoOn). */
const Pic: React.FC<{ src: string; height: number; aspect: number; tone?: string; plated?: string; style?: React.CSSProperties }> = ({ src, height, aspect, tone, plated, style }) =>
  plated
    ? <span style={{ display: "inline-flex", alignItems: "center", justifyContent: "center", flexShrink: 0, background: plated, borderRadius: height * 0.24,
        padding: height * 0.2, ...style }}><Img src={src} style={{ height: height * 0.8, width: height * 0.8 * aspect, display: "block" }} /></span>
    : <Img src={src} style={{ height, width: height * aspect, filter: tone, ...style }} />;

/** The logo standing still (corners, sidebars, lockups inside a scene). `height` = the logo's (or the mark's) height.
 *  `on`: the colour behind it; a logo that wouldn't read there is recoloured or put on a plate (`plate`'s colour). */
export const LogoStill: React.FC<{ logo: LogoSource; height: number; white?: boolean; color?: string; on?: string; plate?: string }> = ({ logo: L, height, white, color = "#111", on, plate }) => {
  const aspect = useAspect(L.src, L.aspect);
  const kind = logoKind(L.src, aspect, L.hasName);
  const look = useLogoLook(L.src);
  const own = look.light || !!look.ground;
  const fix = white ? {} : logoOn(look, on, plate);
  const tone = white && !own ? "brightness(0) invert(1)" : fix.tone;
  if (kind === "lockup") return <span style={{ display: "block" }}><Pic src={L.src!} height={height} aspect={aspect} tone={tone} plated={fix.plated} style={{ display: "block" }} /></span>;
  const word = <span style={nameStyle(L, height * 0.9, white ? "#fff" : color)}>{L.name}</span>;
  if (kind === "none") return word;
  return <span style={{ display: "inline-flex", alignItems: "center", gap: height * 0.28 }}>
    <Pic src={L.src!} height={height} aspect={aspect} tone={tone} plated={fix.plated} />{word}</span>;
};

/**
 * The logo entering (`t` in seconds, from `at`, over `length`). Lockup: wipes in left to right out of a blur, then a
 * glint of light runs across it once. Mark + name: the mark grows in with a small turn, then the name slides out from
 * behind it. Name only: it rises in out of a blur. `white`: on a dark ground (a logo all in dark ink is drawn white; one with light parts keeps its colours);
 * `glow` colours the glint.
 */
export const LogoMotion: React.FC<{ logo: LogoSource; t: number; at?: number; length?: number; height: number; white?: boolean; color?: string; glow?: string; nameMark?: string; on?: string; plate?: string }> = ({ logo: L, t, at = 0, length = 0.9, height, white, color = "#111", glow, nameMark, on, plate }) => {
  const aspect = useAspect(L.src, L.aspect);
  const kind = logoKind(L.src, aspect, L.hasName);
  const look = useLogoLook(L.src);
  const own = look.light || !!look.ground;
  const fix = white ? {} : logoOn(look, on, plate);
  const tone = white && !own ? "brightness(0) invert(1)" : (fix.tone ?? "");
  const ink = white ? "#FFFFFF" : color;
  const boxed = !!look.ground || !!fix.plated; // on its own box (or plate): no glow spilling round the box's edge
  if (kind === "lockup" && fix.plated) { // a lockup that needs a plate rises in on it, as a mark does
    const m = OPEN(lin(t, at, length));
    return <div style={{ opacity: Math.min(1, m * 1.5), transform: `translateY(${(1 - m) * height * 0.18}px) scale(${0.94 + 0.06 * m})` }}>
      <Pic src={L.src!} height={height} aspect={aspect} plated={fix.plated} /></div>;
  }
  if (kind === "lockup") {
    const w = height * aspect, p = OPEN(lin(t, at, length)), g = lin(t, at + length * 0.85, 0.9);
    const img = (extra: React.CSSProperties) => <Img src={L.src!} style={{ position: "absolute", inset: 0, width: w, height, ...extra }} />;
    const band = -30 + 160 * g; // the glint's centre, in % of the width
    return (
      <div style={{ position: "relative", width: w, height, transform: `translateY(${(1 - p) * height * 0.18}px) scale(${0.96 + 0.04 * p})` }}>
        {img({ filter: `${tone} blur(${(1 - p) * 10}px)`, clipPath: `inset(-20% ${(1 - p) * 100}% -20% 0)`, opacity: Math.min(1, p * 1.6) })}
        <div data-motion={nameMark} style={{ opacity: g > 0 && g < 1 ? 1 : 0 }}>
          {img({ filter: `${tone} brightness(1.8)${boxed ? "" : ` drop-shadow(0 0 ${height * 0.12}px ${glow ?? "rgba(255,255,255,0.9)"})`}`,
            clipPath: `polygon(${band - 9}% -20%, ${band + 3}% -20%, ${band - 3}% 120%, ${band - 15}% 120%)`, opacity: Math.sin(g * Math.PI) })}
        </div>
      </div>
    );
  }
  const m = OPEN(lin(t, at, length * 0.7)), n = OPEN(lin(t, at + (kind === "none" ? 0 : length * 0.45), length));
  const word = <div style={nameStyle(L, height * 0.9, ink)}>{L.name}</div>;
  if (kind === "none") return <div data-motion={nameMark} style={{ opacity: n, transform: `translateY(${(1 - n) * 20}px)`, filter: `blur(${(1 - n) * 6}px)` }}>{word}</div>;
  return (
    <div style={{ display: "flex", alignItems: "center", gap: height * 0.28 }}>
      <Pic src={L.src!} height={height} aspect={aspect} tone={tone || undefined} plated={fix.plated} style={{ opacity: Math.min(1, m * 1.5), transform: `scale(${0.55 + 0.45 * m}) rotate(${(1 - m) * -12}deg)` }} />
      <div data-motion={nameMark} style={{ overflow: "hidden", paddingRight: 6 }}>
        <div style={{ transform: `translateX(${-(1 - n) * 105}%)`, opacity: Math.min(1, n * 2) }}>{word}</div>
      </div>
    </div>
  );
};

/** A launch video's logo, from video.json `brand` (logo, wordFont, font, logoHasName) and the video's title. */
export const launchLogo = (brand: Record<string, string>, title: string): LogoSource => {
  const file = brand.logo;
  const src = !file ? undefined : /^(https?:|data:)/.test(file) ? file : staticFile(file.replace(/^public\//, ""));
  const fam = brand.wordFont ?? brand.font;
  return { src, name: brand.name ?? title, font: fam ? `'${fam}', sans-serif` : undefined,
    hasName: brand.logoHasName === undefined ? undefined : brand.logoHasName === "true",
  };
};

/** Where a logo on its own box enters, the box's colour opens out from the logo and fills the frame, so the box
 *  disappears into the scene (the logo is never cut out of its background). Put it behind the logo; null when the
 *  logo has no box of one solid colour (then it sits on the scene's own ground as it is). The parent sets
 *  `isolation: "isolate"`. */
export const LogoGround: React.FC<{ ground: string | null; t: number; at?: number; length?: number; cx?: string; cy?: string; z?: number }> = ({ ground, t, at = 0, length = 0.7, cx = "50%", cy = "45%", z = -1 }) => {
  if (!ground) return null;
  const p = OPEN(lin(t, at, length));
  // behind everything else in the scene (its parent isolates, so it never drops behind the theme's own ground)
  return <div style={{ position: "absolute", inset: 0, zIndex: z, background: ground, clipPath: `circle(${p * 150}% at ${cx} ${cy})` }} />;
};
