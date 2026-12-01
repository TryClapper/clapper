// Only for `kit check` / `build`: measures what is really drawn and reports it to kit.mjs (one console line a
// frame, read there by audit.mjs). In a normal render it adds nothing.
import React, { useLayoutEffect, useRef, useState } from "react";
import { continueRender, delayRender, useCurrentFrame } from "remotion";

declare const process: { env: Record<string, string | undefined> }; // set by kit.mjs; no node types needed
const ON = process.env.LF_AUDIT === "1";
const W = 1920, H = 1080;
type Seen = { opacity: number; blur: number; scale: number };
const num = (s: string | null | undefined) => Number(s) || 0;

/** Report one frame: text cut off, boxes at the frame's edge, small letters, and each headline line's sharpness. */
const measure = (root: HTMLElement) => {
  const seen = new Map<Element, Seen>(), painted = new Map<Element, boolean>();
  const look = (el: Element): Seen => {
    const known = seen.get(el);
    if (known) return known;
    const up: Seen = el === root || !el.parentElement ? { opacity: 1, blur: 0, scale: 1 } : look(el.parentElement);
    const c = getComputedStyle(el), m = /blur\(([\d.]+)px\)/.exec(c.filter);
    const s = { opacity: c.visibility === "hidden" ? 0 : up.opacity * num(c.opacity), blur: Math.max(up.blur, m ? num(m[1]) : 0), scale: up.scale };
    seen.set(el, s);
    return s;
  };
  const isPainted = (el: Element) => {
    let p = painted.get(el);
    if (p === undefined) {
      const c = getComputedStyle(el);
      p = (c.backgroundColor !== "rgba(0, 0, 0, 0)" && c.backgroundColor !== "transparent") || c.backgroundImage !== "none" || c.boxShadow !== "none";
      painted.set(el, p);
    }
    return p;
  };
  const box = (el: Element) => { const r = el.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom].map((v) => Math.round(v)); };
  const on = (b: number[]) => b[2] > 0 && b[3] > 0 && b[0] < W && b[1] < H && b[2] > b[0] && b[3] > b[1];
  const shown = (el: Element) => { const s = look(el); return s.opacity > 0.6 && s.blur < 1; };
  const cut: unknown[] = [], edge: unknown[] = [], lines: unknown[] = [], sizes: Record<number, number> = {};
  for (const el of Array.from(root.querySelectorAll<HTMLElement>("*"))) {
    const c = getComputedStyle(el);
    if (el.dataset.focusText !== undefined) { // one headline line (FocusText): sharp, or still forming / leaving
      const letters = Array.from(el.querySelectorAll<HTMLElement>("[data-l]"));
      const soft = letters.some((l) => { const s = look(l); return s.blur > 1.5 || s.opacity < 0.9; });
      if (letters.length && on(box(el)) && look(el).opacity > 0.1) lines.push({ t: el.dataset.focusText, sharp: !soft });
    }
    const text = (el.textContent ?? "").trim();
    if (!text || !shown(el)) continue;
    const ownText = Array.from(el.childNodes).some((n) => n.nodeType === 3 && n.textContent?.trim());
    if ((c.textOverflow === "ellipsis" && c.overflowX !== "visible" && el.scrollWidth > el.clientWidth + 1) ||
        (c.webkitLineClamp !== "none" && Number(c.webkitLineClamp) > 0 && el.scrollHeight > el.clientHeight + 2)) {
      if (on(box(el)) && !el.closest("[data-cut-ok]")) cut.push({ t: text.slice(0, 60) });
    }
    const b = box(el), w = b[2] - b[0];
    // a card: painted, rounded, under half the frame wide, not inside a bigger painted thing that crosses the same edge
    if (on(b) && parseFloat(c.borderRadius) >= 6 && w >= 160 && w < W * 0.48 && b[3] - b[1] >= 48 && isPainted(el) && !el.closest("[data-edge-ok]")) {
      const M = 24;
      const over = (q: number[]) => [q[0] < M, q[1] < M, q[2] > W - M, q[3] > H - M];
      const mine = over(b);
      if (mine.some(Boolean) && (Math.min(b[2], W) - Math.max(b[0], 0)) * (Math.min(b[3], H) - Math.max(b[1], 0)) > 0.35 * w * (b[3] - b[1])) {
        let inside = false;
        for (let p = el.parentElement; p && p !== root; p = p.parentElement) {
          const q = box(p);
          const full = q[2] - q[0] >= W * 0.98 && q[3] - q[1] >= H * 0.98;
          if (!full && isPainted(p) && over(q).some((v, i) => v && mine[i])) { inside = true; break; }
        }
        if (!inside) edge.push({ t: text.slice(0, 40), b });
      }
    }
    if (ownText && on(b) && el.offsetWidth) {
      const px = parseFloat(c.fontSize) * (el.getBoundingClientRect().width / el.offsetWidth);
      if (el.closest("[data-focus-text]") === null) sizes[Math.round(px)] = (sizes[Math.round(px)] ?? 0) + text.length;
    }
  }
  return { cut, edge, lines, sizes };
};

const Probe: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const frame = useCurrentFrame(), ref = useRef<HTMLDivElement>(null);
  const [handle] = useState(() => delayRender("audit fonts"));
  const [ready, setReady] = useState(false);
  useLayoutEffect(() => { document.fonts.ready.then(() => { setReady(true); continueRender(handle); }); }, [handle]);
  useLayoutEffect(() => {
    if (ready && ref.current) console.log("LFAUDIT " + JSON.stringify({ f: frame, ...measure(ref.current) }));
  }, [frame, ready]);
  return <div ref={ref} style={{ position: "absolute", inset: 0 }}>{children}</div>;
};

/** Wraps a scene when the kit is checking it; otherwise the scene itself. */
export const audited = (C: React.ComponentType<any>): React.ComponentType<any> =>
  ON ? ((p: Record<string, unknown>) => <Probe><C {...p} /></Probe>) : C;
