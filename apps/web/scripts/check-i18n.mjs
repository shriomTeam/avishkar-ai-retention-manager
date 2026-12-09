// Lists every string passed to t(), tx(), tn() or T() and checks that messages/fr.ts has a French text for it.
// Run: node scripts/check-i18n.mjs        (add --list to print the missing English keys)
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";

const root = new URL("..", import.meta.url).pathname;
const SKIP = new Set(["node_modules", ".next", "messages", "landing", "privacy", "terms", "admin", "scripts"]);
const files = [];
(function walk(d) {
  for (const f of readdirSync(d)) {
    if (SKIP.has(f)) continue;
    const p = join(d, f);
    if (statSync(p).isDirectory()) walk(p);
    else if (/\.(tsx?)$/.test(f) && !f.endsWith(".d.ts")) files.push(p);
  }
})(root);

const unescape = (s) => s.replace(/\\(["'\\])/g, "$1").replace(/\\n/g, "\n");
const found = new Map();
const STR = String.raw`("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')`;
const one = new RegExp(String.raw`(?<![\w.])(?:t|T|tx|tr)\(\s*${STR}`, "g");
const plural = new RegExp(String.raw`(?<![\w.])(?:tn|trn)\(\s*[^,()]+(?:\([^)]*\))?[^,()]*,\s*${STR}\s*,\s*${STR}`, "g");
for (const file of files) {
  const src = readFileSync(file, "utf8");
  if (/(?<![\w.])(?:t|T|tx)\(\s*`/.test(src)) console.error(`warning: template literal passed to t() in ${file}`);
  for (const m of src.matchAll(one)) found.set(unescape(m[1].slice(1, -1)), file);
  for (const m of src.matchAll(plural)) {
    found.set(unescape(m[1].slice(1, -1)), file);
    found.set(unescape(m[2].slice(1, -1)), file);
  }
}

const fr = readFileSync(join(root, "messages/fr.ts"), "utf8");
const have = new Set();
for (const m of fr.matchAll(new RegExp(String.raw`^\s*${STR}\s*:`, "gm"))) have.add(unescape(m[1].slice(1, -1)));
const missing = [...found.keys()].filter((k) => !have.has(k));
console.log(`${found.size} strings in code, ${have.size} in fr.ts, ${missing.length} missing`);
if (process.argv.includes("--list")) for (const k of missing) console.log(JSON.stringify(k));
else for (const k of missing.slice(0, 20)) console.log(" missing:", JSON.stringify(k));
process.exit(missing.length ? 1 : 0);
