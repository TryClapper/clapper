#!/usr/bin/env node
// Finds words shown on screen that are typed into scene code instead of video.json. The app's edit section
// lists video.json (each scene's props and `shared`), so text typed into a .tsx file is not a proper field there.
//
//   node scripts/text-check.mjs            lines "HARD-CODED TEXT file:line "text"" for this folder's video
//   node scripts/text-check.mjs --json     every hit with its place in the file (the app's fallback editor)
//   import { hardCodedText } from "./text-check.mjs"
//
// Looked at: the scene files video.json uses, and every file in src/lib (the kit's own ones too: a copy lives in
// the video's folder and its words are on screen like any other). Counted as on-screen text: JSX text ("Card
// declined"), a string written straight into JSX or into a component's prop (title="Pay now"), either branch of a
// condition shown in JSX ({done ? "Completed" : "Running…"}), a string split into words for a headline
// ("Your customer wanted to pay.".split(" ")), a default value of a prop ({ title = "Pay now" }), and a constant or
// data table of words that JSX shows ({LINK}, {ROWS.map(...)}). Not counted: styles, colours, sizes, icon names,
// file paths, ids, SVG paths.
import { parse } from "@babel/parser";
import { existsSync, readFileSync, readdirSync } from "node:fs";
import path from "node:path";

const SKIP_LIB = new Set(["fonts.gen"]); // generated, holds font data only
const SKIP_ATTR = new Set(["style", "className", "key", "id", "src", "href", "fill", "stroke", "d", "viewBox", "points", "transform",
  "icon", "kind", "tone", "variant", "color", "colour", "bg", "font", "fontFamily", "align", "dir", "type", "role", "as", "ref", "xmlns",
  // which motion-table entry an element is (lib/motionTable.ts): a name for the editor, never shown
  "data-motion"]);
const SKIP_KEYS = new Set([...SKIP_ATTR, "background", "border", "boxShadow", "fontWeight", "letterSpacing", "lineHeight", "width", "height",
  "padding", "margin", "display", "position", "justifyContent", "alignItems", "gap", "opacity", "radius", "borderRadius", "filter",
  "transformOrigin", "textAlign", "overflow", "fontSize", "accent", "ink", "line", "mono", "ui", "sans", "serif", "file", "image", "img",
  "avatar", "logo", "seed", "easing"]);

const CSS = /^(#[0-9a-f]{3,8}|rgba?\(|hsla?\(|(linear|radial|conic)-gradient|url\(|cubic-bezier|var\(|calc\(|translate|scale|rotate|matrix)/i;
const UNIT = /\d(px|%|deg|em|rem|ms|s|fr|vh|vw)(?![A-Za-z])/;
const FONT_STACK = /(sans-serif|serif|monospace|system-ui)/;
const TOKEN = /^[a-z][a-z0-9_-]{0,24}$/; // icon keys, ids, enum values: not words people read
const FILE = /^[\w\-/.]+\.(png|jpe?g|svg|webp|gif|mp3|wav|mp4|json|tsx?|css)$/i;
const SVG_PATH = /^[MmLlHhVvCcSsQqTtAaZz][\d\s,.\-+eMmLlHhVvCcSsQqTtAaZz]*$/;

/** Is this string something a viewer reads (not a style, colour, size, token, path or SVG path)? */
export const isWords = (raw) => {
  const s = String(raw).trim();
  if (!s || !/[A-Za-z0-9]/.test(s)) return false;
  if (CSS.test(s) || FONT_STACK.test(s) || FILE.test(s) || TOKEN.test(s)) return false;
  if (SVG_PATH.test(s) && /\d/.test(s)) return false;
  if (UNIT.test(s) && !/[A-Za-z]{3,}\s+[A-Za-z]{3,}/.test(s.replace(UNIT, ""))) return false;
  if (/^[\d\s.,:\-+/*()·•–—|]+$/.test(s) && !/\d{2,}/.test(s)) return false; // "0 0", "1 / 2", "· 0:"
  return true;
};

const parseFile = (file) => {
  try {
    const src = readFileSync(file, "utf8");
    return { src, ast: parse(src, { sourceType: "module", plugins: ["typescript", "jsx"], errorRecovery: true }) };
  } catch {
    return null;
  }
};

const SKIP_WALK = new Set(["loc", "start", "end", "leadingComments", "trailingComments", "innerComments", "extra"]);
/** Depth-first walk; `visit(node, ancestors, key)` may return false to skip the node's children. */
const walk = (node, visit, ancestors = [], key = null) => {
  if (!node || typeof node.type !== "string") return;
  if (visit(node, ancestors, key) === false) return;
  const next = [...ancestors, node];
  for (const k of Object.keys(node)) {
    if (SKIP_WALK.has(k)) continue;
    const v = node[k];
    if (Array.isArray(v)) for (const c of v) walk(c, visit, next, k);
    else if (v && typeof v.type === "string") walk(v, visit, next, k);
  }
};

const strValue = (n) => {
  if (!n) return null;
  if (n.type === "StringLiteral") return n.value;
  if (n.type === "TemplateLiteral" && n.expressions.length === 0) return n.quasis.map((q) => q.value.cooked).join("");
  return null;
};
const keyName = (p) => (p.key?.type === "Identifier" ? p.key.name : strValue(p.key));
const attrName = (a) => (typeof a?.name?.name === "string" ? a.name.name : null);
const tagName = (el) => {
  const n = el?.openingElement?.name;
  return n?.type === "JSXIdentifier" ? n.name : n?.type === "JSXMemberExpression" ? n.property.name : null;
};

/** Every readable string inside a constant's value (a string, arrays/objects of them, either branch of a
 * condition), skipping style-like keys. `hint` is the constant's name and the key path inside it. */
const wordsIn = (n, out, hint) => {
  const v = strValue(n);
  if (v !== null) {
    if (isWords(v)) out.push({ node: n, kind: "string", hint });
    return;
  }
  if (!n) return;
  if (n.type === "ArrayExpression") for (const e of n.elements) wordsIn(e, out, hint);
  else if (n.type === "ObjectExpression")
    for (const p of n.properties) {
      if (p.type !== "ObjectProperty") continue;
      const k = keyName(p);
      if (k && SKIP_KEYS.has(k)) continue;
      wordsIn(p.value, out, k ? `${hint} ${k}` : hint);
    }
  else if (n.type === "ConditionalExpression") { wordsIn(n.consequent, out, hint); wordsIn(n.alternate, out, hint); }
  else if (n.type === "LogicalExpression") wordsIn(n.right, out, hint);
  else if (n.type === "TSAsExpression" || n.type === "TSSatisfiesExpression") wordsIn(n.expression, out, hint);
};

/** Constants (any scope) whose value holds readable words, by name. */
const constants = (ast) => {
  const out = new Map();
  walk(ast, (n) => {
    if (n.type !== "VariableDeclarator" || n.id.type !== "Identifier" || !n.init) return;
    // a scene's motion table names its animations and settings (`anim: "typeOut"`); the words it shows come from
    // props (`words: "shared.priya.answer"` names where)
    if (n.id.name === "MOTION") return;
    const found = [];
    wordsIn(n.init, found, n.id.name);
    if (found.length) out.set(n.id.name, found);
  });
  return out;
};

/** Names shown in JSX (`{LINK}`, `{ROWS.map(...)}`, `url={URL_CO}`), leaving out styles, class names, keys and
 * style-like object keys (`style={{ fontFamily: FONT }}` doesn't show FONT). */
const shownNames = (ast) => {
  const names = new Set();
  walk(ast, (n, anc) => {
    if (n.type !== "JSXExpressionContainer") return;
    const parent = anc[anc.length - 1];
    if (parent?.type === "JSXAttribute" && SKIP_ATTR.has(attrName(parent))) return false;
    walk(n.expression, (m, a2, k) => {
      const p = a2[a2.length - 1];
      if (m.type === "ObjectProperty" && SKIP_KEYS.has(keyName(m) ?? "")) return false;
      if (m.type === "JSXAttribute" && SKIP_ATTR.has(attrName(m))) return false;
      if (m.type !== "Identifier") return;
      if (p && p.type === "MemberExpression" && k === "property" && !p.computed) return;
      if (p && p.type === "ObjectProperty" && k === "key") return;
      names.add(m.name);
    });
  });
  return names;
};

const SVG_ATTR = /^(stroke|fill|stop|clip|mask|marker|gradient|pattern|preserve|text[A-Z]|font[A-Z]|[xyr]\d?$|c[xy]$|offset|opacity|points|width|height)/;

/** Names a scene imports from src/lib (`import { ROWS } from "../lib/client"`): only those can be lib constants. */
const libImports = (ast) => {
  const names = new Set();
  for (const n of ast.program.body)
    if (n.type === "ImportDeclaration" && /^\.\.?\/(\.\.\/)?lib\//.test(n.source.value))
      for (const sp of n.specifiers) if (sp.type === "ImportSpecifier") names.add(sp.local.name);
  return names;
};

/** Text typed straight into JSX in one file: JSX text, strings shown in JSX (also either branch of a condition),
 * readable prop values, "…".split(), prop defaults. */
export const inlineText = (ast) => {
  const out = [];
  walk(ast, (n, anc, key) => {
    const parent = anc[anc.length - 1];
    if (n.type === "JSXText") {
      const t = n.value.replace(/\s+/g, " ").trim();
      if (t && /[A-Za-z0-9]/.test(t)) out.push({ node: n, kind: "jsx", hint: tagName(parent) ?? "text" });
      return;
    }
    let v = strValue(n), template = false;
    if (v === null && n.type === "TemplateLiteral") { // `${n} items`: the words around the values
      v = n.quasis.map((q) => q.value.cooked).join(" ").replace(/\s+/g, " ").trim();
      template = true;
      const css = /\b(px|deg|em|rem|ms|fr|vh|vw|s|translate[XYZ]?|translate3d|scale[XYZ]?|rotate[XYZ]?|rgba?|hsla?|calc|var|url|inset|solid|dashed)\b/gi;
      if (!/[A-Za-z]{2,}/.test(v.replace(css, " "))) return;
    }
    if (v === null) return;
    // climb through conditions (`a ? "x" : "y"`, `a && "x"`) to where the string ends up
    let i = anc.length - 1, k = key, child = n;
    while (i >= 0 && ((anc[i].type === "ConditionalExpression" && child !== anc[i].test) || (anc[i].type === "LogicalExpression" && child === anc[i].right))) {
      child = anc[i];
      i -= 1;
    }
    const at = anc[i];
    if (child !== n) k = null;
    if (at?.type === "JSXExpressionContainer" && isWords(v)) {
      const host = anc[i - 1];
      if (host?.type === "JSXAttribute") {
        const name = attrName(host);
        if (name && !SKIP_ATTR.has(name) && !SVG_ATTR.test(name)) out.push({ node: n, kind: template ? "template" : "string", hint: name });
      } else out.push({ node: n, kind: template ? "template" : "string", hint: tagName(host) ?? "text" });
      return;
    }
    // a word handed to a helper that draws it: {seg(n, "bad calls")} (not methods like .toLocaleString("en-US"),
    // nor icon or motion helpers)
    if (at?.type === "CallExpression" && at.arguments.includes(child) && at.callee.type === "Identifier"
      && !/(icon|ease|enter|spring|interpolate|shake|color|colou?r)/i.test(at.callee.name) && isWords(v)) {
      let j = i - 1;
      while (j >= 0 && (anc[j].type === "ConditionalExpression" || anc[j].type === "LogicalExpression")) j -= 1;
      if (anc[j]?.type === "JSXExpressionContainer" && anc[j - 1]?.type !== "JSXAttribute")
        out.push({ node: n, kind: template ? "template" : "string", hint: at.callee.name });
      return;
    }
    if (at?.type === "JSXAttribute" && (k === "value" || child !== n)) {
      const name = attrName(at);
      if (typeof name === "string" && !SKIP_ATTR.has(name) && !SVG_ATTR.test(name) && !/^[\d.\s-]+$/.test(v) && isWords(v))
        out.push({ node: n, kind: "attr", hint: name });
      return;
    }
    // "a b c".split(" ") is words a scene shows one by one; but into `new Set(...)` it is a list to look words up in
    // (a list of joining words a check leaves out), never on screen
    const lookup = anc.at(-3)?.type === "NewExpression" && anc.at(-3)?.callee?.name === "Set";
    if (parent?.type === "MemberExpression" && key === "object" && parent.property?.name === "split" && isWords(v) && !lookup)
      out.push({ node: n, kind: template ? "template" : "string", hint: "words" });
    if (parent?.type === "AssignmentPattern" && key === "right" && isWords(v)) {
      const name = parent.left?.type === "Identifier" ? parent.left.name : "default";
      if (!SKIP_KEYS.has(name) && !/(icon|font|origin|easing|colou?r|tone)$/i.test(name)) out.push({ node: n, kind: template ? "template" : "string", hint: name });
    }
  });
  return out;
};

/** How many times each string value is written in a file (a word that is also compared somewhere, like
 * `st === "Running"`, can't be changed in one place). */
const literalCounts = (ast) => {
  const counts = new Map();
  walk(ast, (n) => {
    const v = n.type === "JSXText" ? n.value.replace(/\s+/g, " ").trim() : strValue(n);
    if (v) counts.set(v, (counts.get(v) ?? 0) + 1);
  });
  return counts;
};

/** A hit as the report and the app see it: line, the shown text, and where it sits in the file in code points
 * (`start`/`end` cover the text itself; for JSX text, without the spaces around it). */
const place = (src, h) => {
  const n = h.node;
  let start = n.start, end = n.end, text;
  if (n.type === "JSXText") {
    const lead = n.value.length - n.value.trimStart().length;
    start = n.start + lead;
    end = n.start + n.value.trimEnd().length;
    text = n.value.replace(/\s+/g, " ").trim();
  } else text = strValue(n) ?? n.quasis.map((q) => q.value.cooked).join(" ").replace(/\s+/g, " ").trim();
  const cp = (i) => [...src.slice(0, i)].length;
  const line = src.slice(0, start).split("\n").length;
  return { line, text, kind: h.kind, hint: h.hint, start: cp(start), end: cp(end), raw: src.slice(start, end) };
};

/** Hard-coded on-screen text in the video in `root` that uses `components` (scene component names). Each hit:
 * file, line, text, kind (jsx | attr | string), hint (where it is: a tag, prop or constant name), start/end
 * (code points), raw (the source there), scene (the component, for scene files), single (the string is written
 * only where it shows, so it can be changed in place). */
export const hardCodedText = (root, components) => {
  const rel = (f) => path.relative(root, f);
  const found = [];
  const seen = new Set();
  const add = (file, src, counts, hits, scene) => {
    for (const h of hits) {
      const p = place(src, h);
      const k = `${file}:${p.start}`;
      if (seen.has(k)) continue;
      seen.add(k);
      found.push({ file: rel(file), ...p, scene: scene ?? null, single: true, _counts: counts });
    }
  };
  const libDir = path.join(root, "src", "lib");
  const libConsts = new Map(); // words constants in the video's lib files
  if (existsSync(libDir))
    for (const f of readdirSync(libDir).sort()) {
      const base = f.replace(/\.(tsx?|mjs)$/, "");
      if (!/\.tsx?$/.test(f) || SKIP_LIB.has(base)) continue;
      const file = path.join(libDir, f);
      const parsed = parseFile(file);
      if (!parsed) continue;
      const counts = literalCounts(parsed.ast);
      add(file, parsed.src, counts, inlineText(parsed.ast));
      const shown = shownNames(parsed.ast);
      for (const [name, hits] of constants(parsed.ast)) {
        libConsts.set(name, { file, src: parsed.src, counts, hits });
        if (shown.has(name)) add(file, parsed.src, counts, hits);
      }
    }
  for (const comp of new Set(components)) {
    if (!/^[A-Za-z0-9_-]{1,40}$/.test(comp)) continue;
    const file = path.join(root, "src", "scenes", `${comp}.tsx`);
    const parsed = existsSync(file) ? parseFile(file) : null;
    if (!parsed) continue;
    const counts = literalCounts(parsed.ast);
    add(file, parsed.src, counts, inlineText(parsed.ast), comp);
    const shown = shownNames(parsed.ast);
    const own = constants(parsed.ast);
    const imported = libImports(parsed.ast);
    for (const [name, hits] of own) if (shown.has(name)) add(file, parsed.src, counts, hits, comp);
    for (const name of shown)
      if (!own.has(name) && imported.has(name) && libConsts.has(name)) {
        const c = libConsts.get(name);
        add(c.file, c.src, c.counts, c.hits);
      }
  }
  // a word written more often in its file than it is shown there is also used as a value (compared, a key)
  const shownCount = new Map();
  for (const f of found) shownCount.set(`${f.file}\0${f.text}`, (shownCount.get(`${f.file}\0${f.text}`) ?? 0) + 1);
  for (const f of found) {
    f.single = f.kind !== "template" && (f._counts.get(f.text) ?? 0) <= shownCount.get(`${f.file}\0${f.text}`);
    delete f._counts;
  }
  return found.sort((a, b) => a.file.localeCompare(b.file) || a.start - b.start);
};

/** The lines `kit status` and `kit build` print: at most `per` per file, then a count. */
export const report = (found, per = 12) => {
  const lines = [];
  const byFile = new Map();
  for (const f of found) byFile.set(f.file, [...(byFile.get(f.file) ?? []), f]);
  for (const [file, hits] of byFile) {
    for (const h of hits.slice(0, per)) lines.push(`HARD-CODED TEXT ${file}:${h.line} ${JSON.stringify(h.text.slice(0, 80))}`);
    if (hits.length > per) lines.push(`HARD-CODED TEXT ${file}: and ${hits.length - per} more`);
  }
  if (lines.length)
    lines.push("HARD-CODED TEXT: move every word shown on screen into the scene's props (or `shared`) in video.json, give it a label in the scene's `labels`, and read it from props; the edit section lists video.json");
  return lines;
};

if (import.meta.url === `file://${process.argv[1]}`) {
  const root = process.cwd();
  const spec = JSON.parse(readFileSync(path.join(root, "video.json"), "utf8"));
  const comps = (spec.scenes ?? []).map((s) => String(s.component));
  const found = hardCodedText(root, comps);
  if (process.argv.includes("--json")) process.stdout.write(JSON.stringify(found));
  else for (const ln of report(found)) console.log(ln);
}
