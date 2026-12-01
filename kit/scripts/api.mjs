// API.md: one line per helper in src/lib (its signature and what it is for), so nobody opens the files to find them.
import { readdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";

export const apiOf = (dir) => {
  const out = ["# Kit helpers (generated): name, parameters, purpose. Import from ../lib/<file>.", ""];
  for (const f of readdirSync(dir).sort()) {
    if (!/\.tsx?$/.test(f) || /gen|audit|-math|fonts|spec|SceneShell/.test(f)) continue;
    const src = readFileSync(path.join(dir, f), "utf8"), rows = [];
    const re = /(?:\/\*\*([\s\S]*?)\*\/\s*\n)?export (?:const|function) (\w+)([^\n]*(?:\n[^\n]*){0,14})/g;
    for (let m; (m = re.exec(src)); re.lastIndex = m.index + m[0].indexOf("export ") + 8) {
      const doc = (m[1] ?? "").replace(/\s*\n\s*\*?\s*/g, " ").trim();
      let sig = m[3].split(/=>\s*[({\n]|\n\n/)[0].replace(/\/\/[^\n]*/g, "").replace(/\s+/g, " ").replace(/^\s*[:=]\s*/, "").trim();
      if (/^React\.FC/.test(sig)) sig = sig.includes("}>") ? sig.slice(8, sig.indexOf("}>") + 2).replace(/[<>]|React\./g, "") : sig.slice(8);
      if (!doc && !/React\.FC|^\(/.test(m[3].replace(/^\s*[:=]\s*/, ""))) continue;
      rows.push(`- \`${m[2]}\` ${sig.slice(0, 200)}${doc ? ` — ${doc.slice(0, 170)}` : ""}`);
    }
    if (rows.length) out.push(`## ${f}`, ...rows, "");
  }
  return out.join("\n");
};
if (process.argv[1]?.endsWith("api.mjs")) writeFileSync("API.md", apiOf("src/lib"));
