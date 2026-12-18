import React from "react";
import { AbsoluteFill, interpolateColors, useCurrentFrame, useVideoConfig } from "remotion";
import { SceneShell } from "../lib/SceneShell";
import { ease, enter, shake } from "../lib/motion";
import { cameraAt, motionStyle } from "../lib/motionTable";
import { brand } from "../lib/spec";
import { ROLE, TYPE, problemAt } from "../lib/house";
import { keyStyle } from "../lib/look";
import { D } from "../lib/product";
import { ICONS, PILE, PileSlot, ProblemCard } from "../lib/pile";
import { Blur, Glow, Wipe } from "../lib/fx";
import { BrandMark, DarkStage, MARK } from "../lib/handoff";

// TEMPLATE. With `landed` (the default when a Hook scene comes first) card 0 is already in its slot: it is the
// Hook's card, morphed. Without it, card 0 drops like the others.
// The others drop one at a time at DROP(i) with motion blur and pile up unevenly: each one lands (+12), jolts and
// settles still before the next one falls (a card never keeps vibrating; only the newest one moves).
// Right half: what each one does to a caller (+12); punch line at PUNCH.
// Exit: the whole pile and the copy implode into the brand mark, then a dark circle wipe opens the app's stage.
export const T = { drop: 6, punch: 128, implode: 200, assemble: 206, wipe: 220 };
// a slow push in until the implode (no scale after it, so the hand-off lines up)
export const CAMERA = [{ at: 0, x: 960, y: 540, zoom: 1 }, { at: 200, x: 960, y: 540, zoom: 1.05 }];
export const MOTION = {
  head: { kind: "text", anim: "rise", at: 0, dur: 51, dist: 30, ease: "spring", damping: 14, stiffness: 120, mass: 1 },
  card: { kind: "card", anim: "dropPile", at: T.drop, gap: 26, shake: 7 }, // one at a time, gap frames apart
  // each one slides in after its card lands (+after); played by the kit, so the editor can swap it
  effect: { kind: "list", anim: "slide", dir: "left", after: 12, dur: 51, dist: 30, ease: "spring", damping: 14, stiffness: 120, mass: 1 },
  // the punch line rises (the kit's); its key word shakes as it lands (the scene's own, `shake`)
  punch: { kind: "text", anim: "rise", at: T.punch, dur: 51, dist: 30, ease: "spring", damping: 14, stiffness: 120, mass: 1, shake: 6 },
  implode: { kind: "other", anim: "implode", at: T.implode, dur: 20 },
  mark: { kind: "picture", anim: "assemble", at: T.assemble, dur: 16, gap: 3 },
  wipe: { kind: "other", anim: "circleWipe", at: T.wipe, dur: 20 },
};
const M = MOTION;
export const DROP = (i: number) => M.card.at + i * M.card.gap;
export const PUNCH = M.punch.at;
export const IMPLODE = [M.implode.at, M.implode.at + M.implode.dur] as const, ASSEMBLE = M.mark.at, WIPE = [M.wipe.at, M.wipe.at + M.wipe.dur] as const;

const SCATTER = [{ x: -180, y: -140, r: -50 }, { x: 200, y: -60, r: 60 }, { x: -160, y: 180, r: 40 }, { x: 190, y: 200, r: -70 }];

export const ProblemStack: React.FC<{ head: string; problems: [string, string, string, string][]; punchPre: string; punchEm: string; landed?: boolean }> = ({ head, problems, punchPre, punchEm, landed = true }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  // implode: everything is pulled into the centre, spinning, with blur from the pull speed
  const imp = (f: number) => ease(f, IMPLODE[0], IMPLODE[1], 0, 1) ** 2;
  const k = imp(frame), kv = (imp(frame) - imp(frame - 1)) * 900;
  const pullL = { x: (MARK.cx - 500) * k, y: (MARK.cy - 760) * k }, pullR = { x: (MARK.cx - 1410) * k, y: (MARK.cy - 470) * k };
  const part = (i: number) => { const q = ease(frame, ASSEMBLE + i * M.mark.gap, ASSEMBLE + i * M.mark.gap + M.mark.dur, 0, 1); return { x: SCATTER[i].x * (1 - q), y: SCATTER[i].y * (1 - q), r: SCATTER[i].r * (1 - q), o: Math.min(1, q * 2) }; };
  const wipe = ease(frame, WIPE[0], WIPE[1], 0, 1);
  const markColor = interpolateColors(ease(frame, WIPE[0], WIPE[0] + 6, 0, 1), [0, 1], [brand.fg, D.text]);
  const drift = cameraAt(CAMERA, frame).zoom; // its own camera push
  return (
    <AbsoluteFill>
      <SceneShell push={[1, 1]} noExit>
        <div style={{ position: "absolute", left: 0, top: 0, width: 1920, height: 1080, transform: `scale(${drift})` }}>
          {/* left: the pile */}
          <Blur id="pileImplode" vx={kv * 0.5} vy={kv * 0.3} style={{ position: "absolute", inset: 0, opacity: 1 - ease(frame, IMPLODE[1] - 6, IMPLODE[1], 0, 1),
            transform: `translate(${pullL.x}px, ${pullL.y}px) scale(${1 - 0.92 * k}) rotate(${-40 * k}deg)`, transformOrigin: "500px 760px" }}>
            <div data-motion="implode" style={{ position: "absolute", left: PILE.left, top: PILE.top, transform: `scale(${PILE.scale})`, transformOrigin: "0 0" }}>
              {problems.map(([name, , icon, sample], i) => {
                const first = landed && i === 0;
                const drop = (f: number) => (first ? 1 : enter(f, fps, DROP(i)));
                if (!first && frame < DROP(i)) return null;
                const p = drop(frame), vy = ((1 - p) - (1 - drop(frame - 1))) * -1000;
                const bump = problems.slice(i + 1).reduce((a, _, j) => { const t = frame - DROP(i + 1 + j) - 12; return a + (t > 0 && t < 10 ? Math.sin((t / 10) * Math.PI) * 3 : 0); }, 0);
                return (
                  <PileSlot key={name} i={i} dy={(1 - p) * -1000 + bump} rot={(1 - p) * (i % 2 ? 20 : -20)}>
                    <Blur id={`drop${i}`} vy={vy} k={0.35}>
                      <div data-motion="card" style={{ transform: shake(frame, first ? 0 : DROP(i) + 12, M.card.shake, 0) }}><ProblemCard name={name} icon={icon} sample={sample} /></div>
                    </Blur>
                  </PileSlot>
                );
              })}
            </div>
          </Blur>
          {/* right: what it does to callers */}
          <Blur id="copyImplode" vx={kv * 0.6} style={{ position: "absolute", inset: 0, opacity: 1 - ease(frame, IMPLODE[0] + 4, IMPLODE[1] - 2, 0, 1),
            transform: `translate(${pullR.x}px, ${pullR.y}px) scale(${1 - 0.9 * k})`, transformOrigin: "1410px 470px" }}>
            <div style={{ position: "absolute", left: 1010, top: 170, width: 800 }}>
              <div data-motion="head" style={{ ...problemAt(TYPE.headline.fontSize), ...motionStyle(M.head, frame) }}>{head}</div>
              <div style={{ marginTop: 34, display: "flex", flexDirection: "column", gap: 16 }}>
                {problems.map(([name, effect, icon], i) => {
                  const line = { ...M.effect, at: DROP(i) + M.effect.after };
                  const Icon = ICONS[icon];
                  return (
                    <div key={name} data-motion="effect" style={{ display: "flex", gap: 16, alignItems: "center", fontSize: 30, fontWeight: 500, ...motionStyle(line, frame) }}>
                      <Icon size={30} color={brand.danger} strokeWidth={2.4} />
                      <span>{effect}</span>
                    </div>
                  );
                })}
              </div>
              <div data-motion="punch" style={{ marginTop: 44, ...problemAt(TYPE.headline.fontSize), ...motionStyle(M.punch, frame) }}>
                {punchPre} <span style={{ ...keyStyle("problem"), transform: shake(frame, PUNCH + 10, M.punch.shake) }}>{punchEm}</span>
              </div>
            </div>
          </Blur>
        </div>
      </SceneShell>
      {/* hand-off: dark stage opens from the centre; the mark sits exactly where the app scene picks it up */}
      {frame >= WIPE[0] && <Wipe x={MARK.cx} y={MARK.cy} p={wipe}><div data-motion="wipe" style={{ position: "absolute", inset: 0 }}><DarkStage frame={0} /></div></Wipe>}
      {frame >= ASSEMBLE - 4 && <Glow x={MARK.cx} y={MARK.cy} r={260} color="rgba(139,147,255,0.30)" frame={frame} p={ease(frame, ASSEMBLE, ASSEMBLE + 16, 0, 1) * (1 - wipe)} />}
      {frame >= ASSEMBLE && (
        <div data-motion="mark" style={{ position: "absolute", left: MARK.cx - MARK.size / 2, top: MARK.cy - MARK.size / 2 }}>
          <BrandMark size={MARK.size} color={markColor} parts={[0, 1, 2, 3].map(part)} />
        </div>
      )}
    </AbsoluteFill>
  );
};
