import React from "react";
import { useCurrentFrame, useVideoConfig } from "remotion";
import { SceneShell } from "../lib/SceneShell";
import { arc, ease, pressFx } from "../lib/motion";
import { cameraAt, motionStyle } from "../lib/motionTable";
import { Pressable } from "../lib/product";
import { brand } from "../lib/spec";
import { ROLE, TYPE, headAt } from "../lib/house";
import { Cursor, Grad, Mono } from "../lib/ui";
import { CtaBackdrop } from "../lib/handoff";
import { inkOn, launchLogo, LogoGround, LogoMotion, useLogoLook } from "../lib/logo";

// Logo 0 (LogoMotion), line 14 / 24, button 32, pill 44; the cursor arcs to the button and presses it.
export const T = { line: 14, em: 24, button: 32, pill: 44, press: 96 };
// a slow push in, all scene long
export const CAMERA = [{ at: 0, x: 960, y: 540, zoom: 1 }, { at: 180, x: 960, y: 540, zoom: 1.05 }];
export const MOTION = {
  wordmark: { kind: "picture", anim: "popTurn", at: 0, size: 0.8, rot: -60 },
  // the headline's two halves are alike: one group
  line: { kind: "text", group: "headline", anim: "rise", at: T.line, dur: 51, dist: 30, ease: "spring", damping: 14, stiffness: 120, mass: 1 },
  em: { kind: "text", group: "headline", anim: "rise", at: T.em, dur: 51, dist: 30, ease: "spring", damping: 14, stiffness: 120, mass: 1 },
  button: { kind: "button", anim: "rise", at: T.button, dur: 51, dist: 30, ease: "spring", damping: 14, stiffness: 120, mass: 1 },
  press: { kind: "button", anim: "press", at: T.press, dur: 24, ring: 16 },
  pill: { kind: "badge", anim: "fade", at: T.pill, dur: 51, ease: "spring", damping: 14, stiffness: 120, mass: 1 },
  cursor: { kind: "cursor", anim: "path", keys: [{ at: 64, x: 1150, y: 1060 }, { at: 94, x: 760, y: 668 }] },
};
const M = MOTION;
export const PRESS = M.press.at;

export const Cta: React.FC<{ word1: string; word2: string; pre: string; em: string; button: string; sub: string; command: string; commandNote?: string }> = ({ word1, word2, pre, em, button, sub, command, commandNote }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  // the cursor along its keys, curved between
  const ks = M.cursor.keys, seg = Math.max(0, ks.findIndex((k, i) => i > 0 && frame < k.at) - 1);
  const ka = ks[frame >= ks[ks.length - 1]!.at ? ks.length - 2 : seg]!, kb = ks[frame >= ks[ks.length - 1]!.at ? ks.length - 1 : seg + 1]!;
  const cur = arc(ka, kb, ease(frame, ka.at, kb.at, 0, 1));
  const done = frame >= PRESS + 4;
  const zoom = cameraAt(CAMERA, frame).zoom;
  const logo = { ...launchLogo(brand, `${word1}${word2}`), name: `${word1}${word2}` }, look = useLogoLook(logo.src);
  return (
    <SceneShell push={[zoom, zoom]} noExit>
      <CtaBackdrop /> {/* same component ProductDemo's closing wipe reveals */}
      {/* a logo on its own box: its colour opens out from the logo and fills the frame */}
      <LogoGround ground={look.ground} t={(frame - M.wordmark.at) / fps} length={0.7} cy="34%" z={0} />
      <div style={{ textAlign: "center", position: "relative" }}>
        {/* the client's logo, animated (src/lib/logo.tsx): alone when it has the name, else mark + name in their font */}
        <div data-motion="wordmark" style={{ display: "inline-flex", justifyContent: "center" }}>
          <LogoMotion logo={logo} t={(frame - M.wordmark.at) / fps} length={0.9} height={120} color={brand.fg} glow={brand.accent} />
        </div>
        <div style={{ ...headAt(TYPE.display.fontSize), marginTop: 30, ...(look.ground ? { color: inkOn(look.ground).ink } : {}) }}>
          <span data-motion="line" style={{ display: "inline-block", ...motionStyle(M.line, frame) }}>{pre}</span>{" "}
          <span data-motion="em" style={{ display: "inline-block", ...motionStyle(M.em, frame) }}><Grad>{em}</Grad></span>
        </div>
        <div data-motion="button" style={{ display: "flex", justifyContent: "center", alignItems: "center", gap: 30, marginTop: 52, ...motionStyle(M.button, frame) }}>
          <Pressable data-motion="press" frame={frame} at={PRESS} radius={14}>
            <div style={{ background: brand.fg, color: "#fff", borderRadius: 14, padding: "24px 44px", ...ROLE.uiStrong, fontSize: 36,
              boxShadow: done ? `0 0 0 ${ease(frame, PRESS, PRESS + M.press.dur, 0, M.press.ring)}px rgba(99,102,241,${ease(frame, PRESS, PRESS + M.press.dur, 0.35, 0)})` : "0 20px 40px -20px rgba(17,24,39,0.5)" }}>
              {button} →
            </div>
          </Pressable>
          <div style={{ fontSize: 30, color: brand.muted, fontWeight: 500 }}>{sub}</div>
        </div>
        <div data-motion="pill" style={{ display: "inline-flex", marginTop: 40, background: brand.surface, border: `1.5px solid ${brand.line}`, borderRadius: 12, padding: "12px 22px", ...motionStyle(M.pill, frame) }}>
          <Mono style={{ fontSize: 26, color: brand.fg }}>{command}{commandNote ? <> <span style={{ color: brand.pass }}>{commandNote}</span></> : null}</Mono>
        </div>
      </div>
      {frame >= ks[0]!.at && <Cursor data-motion="cursor" x={cur.x} y={cur.y} scale={pressFx(frame, PRESS).squish} />}
    </SceneShell>
  );
};
