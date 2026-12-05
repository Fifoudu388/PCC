/* Vérification syntaxique de tous les modules JavaScript du projet. */

import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

const ROOT = path.resolve(path.dirname(new URL(import.meta.url).pathname), "..");
const FOLDERS = ["renderer/js", "electron", "tools"];

function walk(dir) {
  const out = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) out.push(...walk(full));
    else if (/\.(js|mjs|cjs)$/.test(entry.name)) out.push(full);
  }
  return out;
}

const files = FOLDERS.flatMap((folder) => {
  const dir = path.join(ROOT, folder);
  return fs.existsSync(dir) ? walk(dir) : [];
});

let failed = 0;
for (const file of files) {
  try {
    execFileSync(process.execPath, ["--check", file], { stdio: "pipe" });
    console.log(`  ok   ${path.relative(ROOT, file)}`);
  } catch (error) {
    failed += 1;
    console.error(`  FAIL ${path.relative(ROOT, file)}`);
    console.error(String(error.stderr || error.message));
  }
}
console.log(`\n${files.length - failed}/${files.length} module(s) JavaScript valides.`);
process.exit(failed ? 1 : 0);
