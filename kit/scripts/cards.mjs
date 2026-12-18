// The opening and closing screens are the product's, never Clapper's (CARDS.md). The same rule as the backend's
// launchframe_jobs/cards.py, on video.json: the first and last scene and any logo / end / cta beat, with the
// product named in inputs/product.json ({ name, site, ours }). `kit status` prints each problem as a CARDS line;
// `kit build` refuses while any is left.
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";

const OURS = /\b(?:try)?clapper(?:\.co|\.com)?\b|\blaunchframe\b/i;
const OUR_SITES = ["tryclapper.co", "tryclapper.com", "clapper.video"];
const TRY_IT_IN = /\btry\s+it\s+(?:in|on)\b/i;
const ADDRESS = /^(?:[a-z][a-z0-9+.-]*:\/\/)?(?:[\w-]+\.)+[a-z]{2,}(?::\d+)?(?:\/\S*)?$/i;
const HOSTS = /(?:[a-z][a-z0-9+.-]*:\/\/)?((?:[\w-]+\.)+[a-z]{2,})\b/gi;
const FILE = /\.(?:png|jpe?g|svg|webp|gif|mp4|mov|webm|json|mp3|wav|tsx?|woff2?)$/i;
const CARD_BEATS = new Set(["logo", "end", "cta", "close", "closer", "outro"]);
const MIN_NAME = 4;
const TWO_PART = new Set(["ac", "co", "com", "edu", "gov", "net", "org", "ltd", "me", "or", "ne", "go"]);

export const hostOf = (raw) => {
  let t = String(raw || "").trim();
  if (!t) return "";
  if (!t.includes("://")) t = `https://${t}`;
  try { return new URL(t).hostname.toLowerCase().replace(/^www\./, "").replace(/\.$/, ""); } catch { return ""; }
};
export const siteHost = (raw) => {
  const labels = hostOf(raw).split(".").filter(Boolean);
  if (labels.length <= 2) return labels.join(".");
  const two = labels.at(-1).length === 2 && TWO_PART.has(labels.at(-2));
  return labels.slice(two ? -3 : -2).join(".");
};
const tokens = (t) => new Set(String(t || "").toLowerCase().match(/[a-z0-9]+/g) || []);
const label = (site) => (site ? siteHost(site).split(".")[0] || "" : "");

export const isOurs = (text) => {
  const t = String(text || "");
  for (const m of t.matchAll(HOSTS)) {
    const h = hostOf(m[1]);
    if (OUR_SITES.some((s) => h === s || h.endsWith(`.${s}`))) return true;
  }
  return OURS.test(t);
};

export const sameProduct = (aName, aSite, bName, bSite) => {
  const sa = aSite ? siteHost(aSite) : "", sb = bSite ? siteHost(bSite) : "";
  if (sa && sb) return sa === sb;
  const own = (n, s) => new Set([...tokens(n)].filter((w) => w.length >= MIN_NAME).concat(s ? [label(s)] : []).filter(Boolean));
  const ja = [...tokens(aName)].join(""), jb = [...tokens(bName)].join("");
  if (ja && ja === jb) return true;
  const A = own(aName, aSite), B = own(bName, bSite);
  for (const x of A) for (const y of B) if (x.includes(y) || y.includes(x)) return true;
  return false;
};

export const closingHeadline = (name, site) => {
  const n = String(name || "").trim();
  if (n && !ADDRESS.test(n)) return `Try ${n}`;
  const h = n ? siteHost(n) : site ? siteHost(site) : "";
  return h ? `Try it at ${h}` : "Thanks for watching";
};

// every piece of text a scene shows (its props, not timing arrays or file names) and its voice line
const textsOf = (v, out = []) => {
  if (typeof v === "string") {
    const t = v.trim();
    if (t && !FILE.test(t) && !/^#[0-9a-f]{3,8}$/i.test(t)) out.push(t);
  } else if (Array.isArray(v)) {
    if (!(v.length && Array.isArray(v[0]) && typeof v[0][1] === "number")) for (const x of v) textsOf(x, out);
  } else if (v && typeof v === "object") {
    for (const [k, x] of Object.entries(v)) if (k !== "words" && k !== "labels") textsOf(x, out);
  }
  return out;
};
const HEAD_KEYS = ["headline", "title", "line", "promise", "pre", "em", "caption"];
const CTA_KEYS = ["cta", "button", "url", "site", "link"];
const pick = (props, keys) => {
  const stack = [props];
  while (stack.length) {
    const p = stack.shift();
    if (!p || typeof p !== "object" || Array.isArray(p)) continue;
    for (const k of keys) if (typeof p[k] === "string" && p[k].trim()) return p[k].trim();
    if (p.props) stack.push(p.props);
  }
  return "";
};

// the opening and closing scenes of video.json: the first, the last and any logo / end / cta beat
export const cardScenes = (spec) => {
  const scenes = (spec?.scenes || []).filter((s) => s && s.status !== "off");
  if (!scenes.length) return [];
  const out = new Map();
  out.set(scenes[0].id, "opening");
  out.set(scenes.at(-1).id, "closing");
  for (const s of scenes) if (CARD_BEATS.has(String(s.beat || "").toLowerCase()) || /^cta$/i.test(String(s.component || ""))) out.set(s.id, out.get(s.id) || "closing");
  return scenes.filter((s) => out.has(s.id)).map((s) => ({ scene: s, role: out.get(s.id) }));
};

// problems with the cards for `product` ({ name, site, ours }); `brand` = video.json's brand (its name, if set)
export const cardProblems = (spec, product = {}) => {
  const name = String(product?.name || "").trim(), site = String(product?.site || "").trim();
  const known = Boolean(name || site);
  const ours = product?.ours === true || (product?.ours !== false && (isOurs(name) || isOurs(site)));
  const what = name || (site ? siteHost(site) : "this product");
  const out = [];
  const brandName = String(spec?.brand?.name || "").trim();
  if (brandName && known && !sameProduct(brandName, "", name, site))
    out.push(`brand: video.json brand.name is "${brandName}" on a video about ${what}; use ${what}'s name, logo and look (CARDS.md)`);
  if (brandName && known && !ours && isOurs(brandName))
    out.push(`brand: video.json brand.name names Clapper on a video about ${what} (CARDS.md)`);
  for (const { scene, role } of cardScenes(spec)) {
    const texts = [...textsOf(scene.props), ...(scene.vo ? [String(scene.vo)] : [])];
    const head = pick(scene.props, HEAD_KEYS), cta = pick(scene.props, CTA_KEYS);
    const at = `${scene.id} (${role})`;
    if (known && !ours) {
      const said = texts.find((t) => isOurs(t));
      if (said) out.push(`ours ${at}: names Clapper ("${said.slice(0, 60)}") on a video about ${what}; use ${what}'s own name, site and call to action`);
    }
    if (site) {
      // the button, and any line that is only an address: another site there sends the viewer elsewhere
      const links = [cta, ...texts.filter((t) => ADDRESS.test(t))].filter(Boolean);
      const off = links.flatMap((t) => [...t.matchAll(HOSTS)].map((m) => hostOf(m[1]))).find((h) => h && siteHost(h) !== siteHost(site));
      if (off) out.push(`wrong site ${at}: its call to action goes to ${off}, not ${siteHost(site)}`);
    }
    const tried = [head, cta, ...texts].find((t) => t && TRY_IT_IN.test(t));
    if (tried) out.push(`try it in ${at}: "${tried.slice(0, 60)}": never "Try it in <host>"; use the product's own call to action or "${closingHeadline(name, site)}"`);
    if (head && ADDRESS.test(head)) out.push(`address headline ${at}: "${head.slice(0, 60)}": the address is the button, never the headline`);
  }
  return out;
};

export const readProduct = (root) => {
  const f = path.join(root, "inputs", "product.json");
  if (!existsSync(f)) return {};
  try { const p = JSON.parse(readFileSync(f, "utf8")); return p && typeof p === "object" ? p : {}; } catch { return {}; }
};
