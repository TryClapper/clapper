import React from "react";
import { AbsoluteFill, useCurrentFrame, useVideoConfig } from "remotion";
import {
  Bell, Bot, ChartColumn, CircleCheck, CircleX, Folder, Layers, LayoutDashboard, ListChecks, MessagesSquare, Play, Radio, Rocket, Search, Settings, Share2, Sparkles, Users, Zap,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { SceneShell } from "../lib/SceneShell";
import { arc, ease, enter, pressFx, shake } from "../lib/motion";
import { cameraAt, motionStyle, motionText } from "../lib/motionTable";
import { Cursor, GRAD, Persona, Tour } from "../lib/ui";
import { Badge, Btn, CTRL, Crumbs, D, Panel, Pressable, S, Sidebar, Tabs, TitleBar, Verdict, navCenterY } from "../lib/product";
import { LineChart } from "../lib/charts";
import { H, ROLE, TYPE } from "../lib/house";
import { Blur, Glow, Wipe } from "../lib/fx";
import { BrandMark, Build3D, CtaBackdrop, DarkStage, LEAD, MARK, SIDEBAR_LOGO } from "../lib/handoff";

// TEMPLATE: a product demo built from the kit. Copy it, rename it, and change props + timings for a new
// product. It shows every pattern: full screen → zoom; curved cursor → real press; button state
// (Running… → Completed); a live list; score rows that fill then stamp a verdict; a tour callout; a nav
// click that swaps the page; stats that count; a line chart that jumps. Every frame constant is here.
// Connected cuts: for the first LEAD frames the window builds in 3D around the brand mark handed over by
// ProblemStack; new pages whip in with motion blur; a glow sits behind what failed; the scene ends with a
// circle wipe from the chart's last point into the CTA's backdrop. Every time is a frame of the scene.
// What moves is listed in MOTION and CAMERA (the editor reads and changes them); the scene draws from them.
export const T = { items: 94, press: 90, rows: 130, done: 200, tour: 202, nav: 308, swap: 312, stats: 316, chart: 326, checks: 346, tour2: 430 };
const END_WIPE = [LEAD + 462, LEAD + 480] as const; // scene length = LEAD + 480
// what the camera looks at (x, y in 1920 × 1080) and how close, from stop to stop; zoomed stops sit just below
// the title bar
export const CAMERA = [
  { at: 0, x: 960, y: 540, zoom: 1 },
  { at: 106, x: 960, y: 540, zoom: 1 },
  { at: 132, x: 1086, y: 569.875, zoom: 1.28 },
  { at: 260, x: 1086, y: 569.875, zoom: 1.28 },
  { at: 282, x: 960, y: 540, zoom: 1 },
  { at: 330, x: 960, y: 540, zoom: 1 },
  { at: 354, x: 1110.19, y: 583.48, zoom: 1.24 },
  { at: 510, x: 1110.19, y: 583.48, zoom: 1.24 },
];
export const MOTION = {
  // the cursor's path: to a spot on the screen (rest, the action button, the nav item it opens), moved by x, y
  cursor: { kind: "cursor", anim: "path", keys: [{ at: 0, spot: "rest", x: 0, y: 0 }, { at: 66, spot: "rest", x: 0, y: 0 }, { at: 88, spot: "action", x: 0, y: 0 }, { at: 100, spot: "action", x: 0, y: 0 }, { at: 116, spot: "rest", x: 0, y: 0 }, { at: 284, spot: "rest", x: 0, y: 0 }, { at: 306, spot: "nav", x: 0, y: 0 }] },
  press: { kind: "button", anim: "press", at: T.press, dur: 14 },
  item: { kind: "list", anim: "queue", at: T.items, dur: 36, gap: 8, doneGap: 10 },
  row: { kind: "list", anim: "scoreFill", at: T.rows, dur: 20, gap: 12, shake: 5 },
  page: { kind: "other", anim: "whip", at: T.swap, dur: 16, dist: 180 },
  stat: { kind: "number", anim: "count", at: T.stats, dur: 50, ease: "in-out" }, // each from its own start value
  chart: { kind: "chart", anim: "drawJump", at: T.chart },
  check: { kind: "list", anim: "fade", at: T.checks, gap: 8, dur: 51, ease: "spring", damping: 14, stiffness: 120, mass: 1 },
  // the two guided-tour callouts are alike: one group
  logo: { kind: "picture", anim: "handOff", at: 0, dur: LEAD }, // the mark handed over by ProblemStack lands on the sidebar logo
  tour: { kind: "card", group: "tour", anim: "tour", at: T.tour, dur: 54 },
  tour2: { kind: "card", group: "tour", anim: "tour", at: T.tour2, dur: 62 },
};
const { item, row } = MOTION;
export const ITEM_RUN = (i: number) => item.at + i * item.gap, ITEM_DONE = (i: number) => item.at + item.dur + i * item.doneGap, ROW = (i: number) => row.at + i * row.gap;

// layout — equal margin, one grid
const M = 88, AX = M, AY = M, AW = 1920 - 2 * M, AH = 1080 - 2 * M, CH = 52, TOP = AY + CH, SB = 248;
const MAINX = AX + SB, PX = MAINX + 40, PW = AW - SB - 80, PR = PX + PW;
const PY = TOP + 32, HDR = 66, TY = PY + HDR + 24, CY = TY + CTRL + 20, CB = AY + AH - 28;
const LIST_W = 440, ROWS_X = PX + LIST_W + S.lg, ROWS_W = PR - ROWS_X, ROW_Y = (i: number) => CY + 52 + 28 + i * 84;
const CHART_W = PW - 540;
const PASTEL = ["#FDDCA8", "#C7D2FE", "#BBF7D0", "#FBCFE8", "#BAE6FD", "#FDE68A", "#DDD6FE", "#FECACA"];

const ICON: Record<string, LucideIcon> = { layout: LayoutDashboard, folder: Folder, play: Play, chart: ChartColumn, users: Users, settings: Settings, bell: Bell,
  search: Search, list: ListChecks, rocket: Rocket, sparkles: Sparkles, bot: Bot, radio: Radio, layers: Layers, message: MessagesSquare };

/** Where the cursor is: along its keys, each one a spot on the screen moved by x, y; curved between. */
const cursorAt = (f: number, spots: Record<string, { x: number; y: number }>) => {
  const pts = MOTION.cursor.keys.map((k) => {
    const o = k as { at: number; spot?: string; x?: number; y?: number }, p = spots[o.spot ?? "rest"] ?? spots.rest!;
    return { at: o.at, x: p.x + (o.x ?? 0), y: p.y + (o.y ?? 0) };
  });
  if (f <= pts[0]!.at) return pts[0]!;
  for (let i = 1; i < pts.length; i++) if (f < pts[i]!.at) return arc(pts[i - 1]!, pts[i]!, ease(f, pts[i - 1]!.at, pts[i]!.at, 0, 1));
  return pts[pts.length - 1]!;
};

type Row = [string, string, number, "pass" | "fail" | "warn"];
type Props = {
  app: { brand: string; user: string; org: string };
  nav: [string, [string, string][]][];
  list: { url: string; crumbs: string[]; title: string; tabs: string[]; nav: string; action: string; listTitle: string; items: [string, string][]; rowsTitle: string; rows: Row[] };
  report: { url: string; crumbs: string[]; title: string; tabs: string[]; nav: string; stats: [string, number, number, string, string][]; chartTitle: string; points: [string, number][]; lo: number; hi: number; grid: number[]; unit: string };
  tours: { eyebrow: string; title: string; body: string; chips?: [string, "pass" | "fail" | "warn" | "accent"][] }[];
  /** the screens' own words: buttons, badges and states */
  ui: { share: string; running: string; completed: string; items: string; queued: string; progress: string; done: string; live: string; evaluating: string; improved: string; sideTitle: string; step: string };
};

export const ProductDemo: React.FC<Props> = (p) => {
  const raw = useCurrentFrame();
  const frame = raw; // every time here is a frame of the scene
  const { fps } = useVideoConfig();
  const nav = p.nav.map(([s, items]) => [s, items.map(([n, ic]) => [n, ICON[ic] ?? Folder])] as [string, [string, LucideIcon][]]);
  const { x: fx, y: fy, zoom: z } = cameraAt(CAMERA, frame);
  const { page, press } = MOTION;
  const report = frame >= page.at, pg = report ? p.report : p.list, pin = report ? ease(frame, page.at, page.at + 8, 0, 1) : 1;
  const state = frame < press.at + 8 ? "idle" : frame < T.done ? "running" : "done";

  // the cursor's places (tip offset ≈ 5, 4): at rest, on the primary action, on the sidebar item it opens
  const cur = cursorAt(frame, { rest: { x: 1868, y: 1046 }, action: { x: PR - 80 - 5, y: PY + HDR / 2 - 4 }, nav: { x: AX + 100 - 5, y: navCenterY(nav, TOP, p.report.nav) - 4 } });
  const presses = [press.at, T.nav];
  const tourOff = (a: number, b: number) => enter(frame, fps, a) * (1 - ease(frame, b - 8, b, 0, 1));
  const bgIn = 1; // the dark stage is already open: ProblemStack's wipe revealed it
  const build = ease(raw, 2, LEAD, 0, 1);
  const swapX = (f: number) => (report ? (1 - ease(f, page.at, page.at + page.dur, 0, 1)) * page.dist : 0), swapV = swapX(frame) - swapX(frame - 1);
  // closing wipe: from the chart's last point (screen px) into the CTA's backdrop
  const r = p.report, Y2c = CY + 132 + 20, ch = CB - Y2c - 52, last = r.points[r.points.length - 1][1];
  const endPt = { x: PX + CHART_W - 44, y: Y2c + 52 + 30 + (ch - 74) * (1 - (last - r.lo) / (r.hi - r.lo)) };
  const toCta = ease(raw, END_WIPE[0], END_WIPE[1], 0, 1);
  const failRow = p.list.rows.findIndex((row) => row[3] === "fail");

  return (
    <SceneShell push={[1, 1]} noExit>
      <DarkStage frame={Math.max(0, frame - LEAD)} />
      <div style={{ position: "absolute", left: 0, top: 0, width: 1920, height: 1080, transformOrigin: "0 0", transform: `translate(${960 - fx * z}px, ${540 - fy * z}px) scale(${z})`, opacity: bgIn, fontFamily: D.font, color: D.text }}>
        <Build3D p={build} frame={raw} origin={`${SIDEBAR_LOGO.x}px ${SIDEBAR_LOGO.y}px`}>
        <div style={{ position: "absolute", left: AX, top: AY, width: AW, height: AH, borderRadius: 16, overflow: "hidden", background: D.window, border: "1px solid rgba(255,255,255,0.09)",
          boxShadow: "0 0 0 1px rgba(0,0,0,0.6), 0 60px 140px -40px rgba(0,0,0,0.85), inset 0 1px 0 rgba(255,255,255,0.05)" }}>
          <TitleBar w={AW} h={CH} url={pg.url} />
        </div>
        <Sidebar x={AX} y={TOP} w={SB} h={AH - CH} brand={p.app.brand} mark={<BrandMark size={SIDEBAR_LOGO.size} />} nav={nav} active={pg.nav} pressed={[p.report.nav, pressFx(frame, T.nav).dark]}
          user={<><Persona name={p.app.user} size={30} bg="#C7D2FE" /><div><div style={{ fontSize: 14, fontWeight: 500 }}>{p.app.user}</div><div style={{ fontSize: 13, color: D.text3 }}>{p.app.org}</div></div></>} />

        <Blur id="pageSwap" vx={swapV} k={0.5} style={{ position: "absolute", left: 0, top: 0, width: 1920, height: 1080, transform: `translateX(${swapX(frame)}px)` }}>
        <div data-motion="page" style={{ position: "absolute", left: PX, top: PY, width: PW, height: HDR, display: "flex", alignItems: "center", opacity: pin }}>
          <div><Crumbs items={pg.crumbs} /><div style={{ ...TYPE.pageTitle, fontFamily: H.head, lineHeight: "40px", marginTop: 6 }}>{pg.title}</div></div>
          <div style={{ marginLeft: "auto", display: "flex", alignItems: "center", gap: S.sm }}>
            <Btn Icon={Share2}>{p.ui.share}</Btn>
            {!report && <Pressable data-motion="press" frame={frame} at={press.at}>{state === "idle" ? <Btn kind="primary" Icon={Play}>{p.list.action}</Btn> : state === "running" ? <Btn kind="running" spin={frame}>{p.ui.running}</Btn> : <Btn kind="success" Icon={CircleCheck}>{p.ui.completed}</Btn>}</Pressable>}
          </div>
        </div>
        <div data-motion="page" style={{ position: "absolute", left: PX, top: TY, opacity: pin }}><Tabs items={pg.tabs} active={0} /></div>

        {!report && (
          <>
            <Panel x={PX} y={CY} w={LIST_W} h={CB - CY} title={p.list.listTitle} right={<Badge>{p.list.items.length} {p.ui.items}</Badge>}>
              <div style={{ padding: "12px 12px", display: "flex", flexDirection: "column", gap: 4 }}>
                {p.list.items.map(([name, meta], i) => {
                  const st = frame < ITEM_RUN(i) ? "queued" : frame < ITEM_DONE(i) ? "progress" : "done";
                  return (
                    <div key={name} data-motion="item" style={{ height: 56, display: "flex", alignItems: "center", gap: 12, padding: "0 12px", borderRadius: 10, background: st === "progress" ? "rgba(139,147,255,0.07)" : "transparent" }}>
                      <Persona name={name} size={32} bg={PASTEL[i % PASTEL.length]} />
                      <div style={{ flex: 1, minWidth: 0 }}><div style={{ fontSize: 15, fontWeight: 500 }}>{name}</div><div style={{ fontSize: 13, color: D.text3 }}>{meta}</div></div>
                      <Badge tone={st === "done" ? "pass" : st === "progress" ? "accent" : "neutral"}>{p.ui[st]}</Badge>
                    </div>
                  );
                })}
              </div>
            </Panel>
            <Panel x={ROWS_X} y={CY} w={ROWS_W} h={CB - CY} title={p.list.rowsTitle} right={<Badge tone="accent" Icon={Zap}>{p.ui.live}</Badge>}>
              {p.list.rows.map(([name, val, score, v], i) => {
                const r0 = ROW(i), q = enter(frame, fps, r0 - 8), done = frame >= r0 + row.dur + 2, vv = enter(frame, fps, r0 + row.dur + 2), fill = ease(frame, r0, r0 + row.dur, 0, score);
                const c = v === "pass" ? D.green : v === "fail" ? D.red : D.amber;
                return (
                  <div key={name} data-motion="row" style={{ position: "absolute", left: 24, right: 24, top: ROW_Y(i) - CY - 52, height: 56, opacity: frame < r0 - 8 ? 0 : Math.min(1, q * 1.5),
                    transform: `${v === "fail" ? shake(frame, r0 + row.dur + 2, row.shake, 0.3) : ""} translateX(${(1 - q) * -20}px)` }}>
                    <div style={{ display: "flex", alignItems: "center", gap: S.sm, height: 30 }}>
                      <span style={{ fontSize: 19, fontWeight: 500 }}>{name}</span>
                      {!done && frame >= r0 && <span style={{ fontFamily: D.mono, fontSize: 13, color: D.text3 }}>{p.ui.evaluating}</span>}
                      <span style={{ marginLeft: "auto", fontSize: 17, color: D.text2, opacity: done ? 1 : 0 }}>{val}</span>
                      {done ? <Verdict v={v} p={vv} /> : <span style={{ width: 66 }} />}
                    </div>
                    <div style={{ marginTop: 14, height: 7, borderRadius: 4, background: "rgba(255,255,255,0.06)", overflow: "hidden" }}>
                      <div style={{ width: `${fill * 100}%`, height: "100%", borderRadius: 4, background: done ? c : GRAD, boxShadow: done ? `0 0 12px ${c}66` : "none" }} />
                    </div>
                  </div>
                );
              })}
            </Panel>
          </>
        )}

        {report && (() => {
          const w = (PW - 40) / 3, Y2 = CY + 132 + 20;
          return (
            <div style={{ opacity: pin }}>
              {p.report.stats.map(([label, from, to, suffix, delta], i) => { const counted = { ...MOTION.stat, from }; return (
                <Panel key={label} x={PX + i * (w + 20)} y={CY} w={w} h={132}>
                  <div style={{ padding: "0 22px", height: "100%", display: "flex", flexDirection: "column", justifyContent: "center" }}>
                    <div style={{ ...TYPE.label, color: D.text3 }}>{label}</div>
                    <div data-motion="stat" style={{ ...ROLE.stat, fontSize: 34, fontVariantNumeric: "tabular-nums", marginTop: 4, ...motionStyle(counted, frame) }}>{motionText(counted, `${to.toFixed(Number.isInteger(to) && Number.isInteger(from) ? 0 : 1)}${suffix}`, frame)}</div>
                    <div style={{ fontSize: 13, color: D.greenText, fontWeight: 500, marginTop: 2 }}>{delta}</div>
                  </div>
                </Panel>
              ); })}
              <Panel x={PX} y={Y2} w={CHART_W} h={CB - Y2} title={p.report.chartTitle} right={<Badge tone="pass" Icon={CircleCheck}>{p.ui.improved}</Badge>}>
                <LineChart data-motion="chart" frame={frame} start={MOTION.chart.at} w={CHART_W} h={CB - Y2 - 52} points={p.report.points} lo={p.report.lo} hi={p.report.hi} grid={p.report.grid} fmt={(v) => `${v}${p.report.unit}`} />
              </Panel>
              <Panel x={PX + CHART_W + 20} y={Y2} w={PW - CHART_W - 20} h={CB - Y2} title={p.ui.sideTitle}>
                <div style={{ padding: "18px 20px", display: "flex", flexDirection: "column", gap: 12 }}>
                  {p.report.stats.map(([label, , , , delta], i) => (
                    <div key={label} data-motion="check" style={{ display: "flex", alignItems: "center", gap: 12, height: 48, padding: "0 14px", borderRadius: 10, background: D.raised, boxShadow: `inset 0 0 0 1px ${D.line}`, ...motionStyle({ ...MOTION.check, at: MOTION.check.at + i * MOTION.check.gap }, frame) }}>
                      <CircleCheck size={18} color={D.green} /><span style={{ fontSize: 15, fontWeight: 500, flex: 1 }}>{label}</span><span style={{ fontSize: 14, color: D.greenText, fontWeight: 500 }}>{delta}</span>
                    </div>
                  ))}
                </div>
              </Panel>
            </div>
          );
        })()}

        </Blur>
        {/* glow behind what failed */}
        {!report && failRow >= 0 && frame >= ROW(failRow) + row.dur + 2 && <Glow x={ROWS_X + ROWS_W * 0.72} y={ROW_Y(failRow) + 28} r={280} color="rgba(248,113,113,0.16)" frame={frame} p={ease(frame, ROW(failRow) + row.dur + 2, ROW(failRow) + row.dur + 20, 0, 1)} />}
        {p.tours[0] && <Tour data-motion="tour" n={1} p={tourOff(MOTION.tour.at, MOTION.tour.at + MOTION.tour.dur)} rect={{ x: ROWS_X + 12, y: ROW_Y(1) - 14, w: ROWS_W - 24, h: 84 }} card={{ x: PX + 24, y: CY + 300, w: LIST_W - 48 + 40, h: 170 }}
          Icon={Sparkles} eyebrow={p.tours[0].eyebrow} title={p.tours[0].title} body={p.tours[0].body} chips={p.tours[0].chips} step={p.ui.step} dimColor="rgba(2,4,8,0.62)" />}
        {p.tours[1] && <Tour data-motion="tour2" n={2} p={tourOff(MOTION.tour2.at, MOTION.tour2.at + MOTION.tour2.dur)} rect={{ x: PX, y: CY + 152, w: CHART_W, h: CB - CY - 152 }} card={{ x: PX + CHART_W + 40, y: CY + 260, w: 480, h: 170 }}
          Icon={ChartColumn} eyebrow={p.tours[1].eyebrow} title={p.tours[1].title} body={p.tours[1].body} chips={p.tours[1].chips} step={p.ui.step} dimColor="rgba(2,4,8,0.62)" />}

        </Build3D>
        {raw >= LEAD && <Cursor data-motion="cursor" x={cur.x} y={cur.y} light scale={(1 / Math.max(1, z * 0.85)) * Math.min(...presses.map((f) => pressFx(frame, f).squish))} />}
        {presses.map((f) => frame >= f && frame < f + press.dur && (
          <div key={f} style={{ position: "absolute", left: cur.x + 5 - 22, top: cur.y + 4 - 22, width: 44, height: 44, borderRadius: 22, border: `2px solid ${D.green}`, opacity: 1 - (frame - f) / press.dur, transform: `scale(${0.4 + (frame - f) / press.dur})` }} />
        ))}
      </div>
      {/* hand-off in: the mark from ProblemStack lands on the sidebar logo while the window builds */}
      {raw < LEAD && (() => {
        const L = MOTION.logo, k = ease(raw, L.at, L.at + L.dur - 4, 0, 1), size = MARK.size + (SIDEBAR_LOGO.size - MARK.size) * k;
        const x0 = MARK.cx - MARK.size / 2, y0 = MARK.cy - MARK.size / 2;
        return <div data-motion="logo" style={{ position: "absolute", left: x0 + (SIDEBAR_LOGO.x - x0) * k, top: y0 + (SIDEBAR_LOGO.y - y0) * k, opacity: 1 - ease(raw, L.at + L.dur - 6, L.at + L.dur, 0, 1) }}><BrandMark size={size} /></div>;
      })()}
      {/* hand-off out: the result point opens into the CTA */}
      {toCta > 0 && <Wipe x={(endPt.x - fx) * z + 960} y={(endPt.y - fy) * z + 540} p={toCta}><CtaBackdrop /></Wipe>}
    </SceneShell>
  );
};
