import React from "react";
import { AbsoluteFill, interpolateColors, useCurrentFrame, useVideoConfig } from "remotion";
import { SceneShell } from "../lib/SceneShell";
import { ease, enter, shake } from "../lib/motion";
import { cameraAt, motionStyle } from "../lib/motionTable";
import { brand } from "../lib/spec";
import { ROLE, TYPE, problemAt } from "../lib/house";
import { keyStyle } from "../lib/look";
import { Card, IconTile, Label, Mono, Persona, Pill, TypeLine, Wave } from "../lib/ui";
import { Blur, Tilt3D } from "../lib/fx";
import { Bot, Mail, MessageSquare, PhoneCall, TriangleAlert } from "lucide-react";
import { PILE, PileSlot, ProblemCard } from "../lib/pile";

// TEMPLATE · the hook: one real moment where the product's absence hurts (a call, a chat, an email).
// The card tilts in (3D); the customer's line 8; the reply 34, typed from 40 at 1.3 chars/f; the bad phrase
// goes red 92–104 and vibrates; flag 100; the card eases down while the headline lands at HEAD; caption 150.
// MORPH: the headline whips up with motion blur while the card shrinks, tilts and turns into problem card 0
// of ProblemStack, landing exactly in its pile slot (`first` must equal ProblemStack's problems[0]).
export const T = { caller: 8, agent: 34, type: 40, hl: 92, flag: 100, drop: 102, head: 108, em: 134, caption: 150, morph: 180 };
// the slow push in, all scene long
export const CAMERA = [{ at: 0, x: 960, y: 540, zoom: 1 }, { at: 210, x: 960, y: 540, zoom: 1.06 }];
// Every element a person may want to change has an entry: its type (kind), its animation and that animation's
// settings, its look. The kit's animations (rise, fade…) are played by motionStyle, so they can be swapped by name;
// the scene's own (tiltIn, typeOut, wordRise…) are named, with their settings, and read from here. Alike things
// share a group (the two chat bubbles). The header doesn't move: anim "none".
export const MOTION = {
  card: { kind: "card", anim: "tiltIn", at: 0, rx: 22, ry: -18, z: -300, dist: 190, size: 0.9 }, // then down by dist, to size, at T.drop
  label: { kind: "text", anim: "none" },
  caller: { kind: "text", group: "bubble", anim: "rise", at: T.caller, dur: 51, dist: 30, ease: "spring", damping: 14, stiffness: 120, mass: 1 },
  agent: { kind: "text", group: "bubble", anim: "typeOut", at: T.agent, cps: 1.3, dist: 30 }, // typed from T.type
  bad: { kind: "text", anim: "markRed", at: T.hl, dur: 12, shake: 5 },
  flag: { kind: "badge", anim: "pop", at: T.flag, shake: 8 },
  head: { kind: "text", anim: "wordRise", at: T.head, gap: 4, dist: 40 },
  em: { kind: "text", anim: "rise", at: T.em, dist: 40, shake: 7 },
  caption: { kind: "text", anim: "rise", at: T.caption, dur: 51, dist: 20, ease: "spring", damping: 14, stiffness: 120, mass: 1 },
  morph: { kind: "card", anim: "morph", at: T.morph, dur: 28 }, // into ProblemStack's first card
};
const CARD_W = 1100, CARD_H = 431;
// target: first problem card in the next scene (screen px, unrotated), from PILE + REST[0]
const R1 = { cx: PILE.left + PILE.scale * (-10 - 260 + 260), cy: PILE.top + PILE.scale * (0 - 60 + 52.5), w: 520 * PILE.scale, h: 105 * PILE.scale };

type Props = { kind?: "call" | "chat" | "email"; header: string; caller: [string, string]; agent: string; bad: string; flag: string; pre: string; em: string; caption: string; first: [string, string, string] };
const KIND = { call: PhoneCall, chat: MessageSquare, email: Mail };

export const Hook: React.FC<Props> = ({ kind = "call", header, caller, agent, bad, flag, pre, em, caption, first }) => {
  const KindIcon = KIND[kind];
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const M = MOTION, DROP_Y = M.card.dist, DROP_S = M.card.size;
  const card = enter(frame, fps, M.card.at);
  const a = enter(frame, fps, M.agent.at), f = enter(frame, fps, M.flag.at);
  const shown = Math.max(0, Math.floor((frame - T.type) * M.agent.cps));
  const hl = ease(frame, M.bad.at, M.bad.at + M.bad.dur, 0, 1);
  const drop = ease(frame, T.drop, T.drop + 30, 0, 1);
  const waveColor = interpolateColors(hl, [0, 1], [brand.accent, brand.danger]);
  const words = pre.split(" ");
  // the camera's push, applied here so the morph can work in screen px
  const cam = cameraAt(CAMERA, frame).zoom;
  const m = (fr: number) => ease(fr, M.morph.at, M.morph.at + M.morph.dur, 0, 1);
  const e = m(frame);
  const whip = (fr: number) => m(fr) ** 2 * -620;
  const morphing = frame >= M.morph.at;

  const body = (
    <>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 28 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 14 }}>
          <KindIcon size={26} color={waveColor} style={{ opacity: 0.7 + 0.3 * Math.sin(frame * 0.25) }} />
          <span data-motion="label" style={motionStyle(M.label, frame)}><Label color={brand.fg}>{header}</Label></span>
        </div>
        {kind === "call" && <Wave frame={frame} width={300} height={44} color={waveColor} bars={30} />}
      </div>
      <div data-motion="caller" style={{ display: "flex", gap: 18, alignItems: "flex-start", ...motionStyle(M.caller, frame) }}>
        <Persona name={caller[0]} size={60} bg="#FEF3C7" />
        <div style={{ background: brand.tint, borderRadius: "6px 22px 22px 22px", padding: "18px 26px", fontSize: 34, fontWeight: 500 }}>{caller[1]}</div>
      </div>
      <div data-motion="agent" style={{ display: "flex", flexDirection: "column", alignItems: "flex-end", marginTop: 22, opacity: Math.min(1, a * 1.5), transform: `translateY(${(1 - a) * M.agent.dist}px)` }}>
        <div style={{ display: "flex", gap: 18, alignItems: "flex-start" }}>
          <div style={{ background: "#EEF2FF", borderRadius: "22px 6px 22px 22px", padding: "18px 26px", fontSize: 34, fontWeight: 500, maxWidth: 820, minHeight: 50 }}>
            <span data-motion="bad"><TypeLine text={agent} shown={shown} bad={bad} hl={hl} caret={shown < agent.length} jitter={shake(frame, M.bad.at + 6, M.bad.shake)} /></span>
          </div>
          <IconTile Icon={Bot} color="#fff" tint={brand.accent} size={60} />
        </div>
        <div data-motion="flag" style={{ marginTop: 16, marginRight: 70, opacity: frame < M.flag.at ? 0 : Math.min(1, f * 1.5), transform: `scale(${0.6 + 0.4 * f})`, transformOrigin: "right center" }}>
          <div style={{ transform: shake(frame, M.flag.at + 4, M.flag.shake, 0.4) }}><Pill style={{ fontSize: 26, padding: "10px 20px" }}><TriangleAlert size={24} /> {flag}</Pill></div>
        </div>
      </div>
    </>
  );

  // morph box: from the call card's screen rect to the problem card's
  const r0 = { cx: 960, cy: 540 + DROP_Y * cam, w: CARD_W * DROP_S * cam, h: CARD_H * DROP_S * cam };
  const lerp = (x: number, y: number) => x + (y - x) * e;
  const box = { cx: lerp(r0.cx, R1.cx), cy: lerp(r0.cy, R1.cy), w: lerp(r0.w, R1.w), h: lerp(r0.h, R1.h) };
  const prev = m(frame - 1), vx = (R1.cx - r0.cx) * (e - prev), vy = (R1.cy - r0.cy) * (e - prev);
  const rot = -3 * e + Math.sin(e * Math.PI) * -9; // tilts through the move, settles at the slot's -3°

  return (
    <AbsoluteFill>
      <SceneShell push={[1, 1]} noExit>
        <div style={{ position: "absolute", inset: 0, transform: `scale(${cam})`, display: "flex", alignItems: "center", justifyContent: "center" }}>
          <Blur id="headWhip" vy={whip(frame) - whip(frame - 1)} k={0.5} style={{ position: "absolute", top: 90, width: "100%", textAlign: "center", ...problemAt(TYPE.display.fontSize), lineHeight: 1.12,
            transform: `translateY(${whip(frame)}px)`, opacity: 1 - ease(frame, M.morph.at + 6, M.morph.at + 18, 0, 1) }}>
            <div data-motion="head">
              {words.map((w, i) => {
                const at = M.head.at + i * M.head.gap, p = enter(frame, fps, at);
                return <span key={i} style={{ display: "inline-block", marginRight: "0.26em", opacity: frame < at ? 0 : Math.min(1, p * 1.5), transform: `translateY(${(1 - p) * M.head.dist}px)` }}>{w}</span>;
              })}
            </div>
            <div data-motion="em" style={{ opacity: enter(frame, fps, M.em.at), transform: `translateY(${(1 - enter(frame, fps, M.em.at)) * M.em.dist}px)` }}>
              <span style={{ ...keyStyle("problem"), transform: shake(frame, M.em.at + 6, M.em.shake) }}>{em}</span>
            </div>
            <div data-motion="caption" style={{ marginTop: 18, ...motionStyle(M.caption, frame) }}><Mono style={{ fontSize: 30, color: brand.muted }}>{caption}</Mono></div>
          </Blur>
          {/* the call card enters with a 3D tilt, then goes flat (sharp) */}
          {(() => {
            const el = <Card data-motion="card" style={{ width: CARD_W, padding: "34px 44px", boxSizing: "border-box", opacity: morphing ? 0 : Math.min(1, card * 1.4), transform: `translateY(${drop * DROP_Y}px) scale(${1 - drop * (1 - DROP_S)})` }}>{body}</Card>;
            return card < 0.999 ? <Tilt3D p={Math.min(1, card)} frame={frame} rx={M.card.rx} ry={M.card.ry} z={M.card.z} float={false}>{el}</Tilt3D> : el;
          })()}
        </div>
      </SceneShell>

      {morphing && (
        <Blur id="cardMorph" vx={vx} vy={vy} k={0.4} style={{ position: "absolute", inset: 0 }}>
          {/* box */}
          <div data-motion="morph" style={{ position: "absolute", left: box.cx - box.w / 2, top: box.cy - box.h / 2, width: box.w, height: box.h, transform: `rotate(${rot}deg)`, borderRadius: lerp(24 * DROP_S * cam, 22 * PILE.scale),
            background: brand.surface, border: `${lerp(1.5, 2.4)}px solid ${interpolateColors(e, [0, 1], [brand.line, "#FCA5A5"])}`, boxSizing: "border-box", overflow: "hidden",
            boxShadow: "0 1px 2px rgba(17,24,39,0.04), 0 30px 70px -30px rgba(17,24,39,0.22)", opacity: 1 - ease(e, 0.85, 1, 0, 1) }}>
            {/* the call, shrinking with the box, fades first */}
            <div style={{ position: "absolute", left: "50%", top: "50%", width: CARD_W, height: CARD_H, padding: "34px 44px", boxSizing: "border-box",
              transform: `translate(-50%, -50%) scale(${box.w / CARD_W})`, opacity: 1 - ease(e, 0.05, 0.45, 0, 1) }}>{body}</div>
          </div>
          {/* the problem card, in its exact final slot, carried along with the box */}
          <div data-motion="morph" style={{ position: "absolute", inset: 0, transform: `translate(${box.cx - R1.cx}px, ${box.cy - R1.cy}px)`, opacity: ease(e, 0.4, 0.8, 0, 1) }}>
            <div style={{ position: "absolute", left: PILE.left, top: PILE.top, transform: `scale(${PILE.scale})`, transformOrigin: "0 0" }}>
              <PileSlot i={0} rot={rot + 3}><ProblemCard name={first[0]} icon={first[1]} sample={first[2]} /></PileSlot>
            </div>
          </div>
        </Blur>
      )}
    </AbsoluteFill>
  );
};
