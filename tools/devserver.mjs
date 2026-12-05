/* Serveur de développement : interface statique + moteur Python supervisé.

   npm run dev
   puis http://127.0.0.1:4173/ (PCC_BROWSER=0 pour ne pas ouvrir de navigateur). */

import { spawn } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createHost } from "./host.mjs";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const PORT = Number(process.env.PCC_DEV_PORT || 4173);
const HOST = process.env.PCC_DEV_HOST || "0.0.0.0";
const PYTHON = process.env.PCC_PYTHON || (process.platform === "win32" ? "python" : "python3");
const MODE = process.env.PCC_MODE || "free";

let engineInfo = null;
let shuttingDown = false;

const engine = spawn(
  PYTHON,
  [
    "-m", "engine",
    "--host", "127.0.0.1",
    "--port", "0",
    "--data-dir", path.join(ROOT, "data"),
    "--seed-demo",
    "--mode", MODE,
  ],
  {
    cwd: ROOT,
    env: { ...process.env, PYTHONUNBUFFERED: "1", PYTHONIOENCODING: "utf-8" },
    stdio: ["ignore", "pipe", "pipe"],
  }
);

let buffer = "";
engine.stdout.setEncoding("utf8");
engine.stdout.on("data", (chunk) => {
  buffer += chunk;
  let index;
  while ((index = buffer.indexOf("\n")) >= 0) {
    const line = buffer.slice(0, index).trim();
    buffer = buffer.slice(index + 1);
    if (!line) continue;
    try {
      const message = JSON.parse(line);
      if (message.event === "ready") {
        engineInfo = message;
        console.log(`[moteur] prêt — 127.0.0.1:${message.port} (pid ${message.pid})`);
      } else if (message.event === "error") {
        console.error(`[moteur] erreur : ${message.error}`);
      } else {
        console.log("[moteur]", message);
      }
    } catch {
      console.log("[moteur]", line);
    }
  }
});
engine.stderr.on("data", (chunk) => process.stderr.write(`[moteur] ${chunk}`));
engine.on("error", (error) => {
  console.error(`[moteur] impossible de lancer ${PYTHON} : ${error.message}`);
});
engine.on("exit", (code, signal) => {
  engineInfo = null;
  if (!shuttingDown) {
    console.error(`[moteur] arrêt inattendu (code ${code}${signal ? `, ${signal}` : ""})`);
  }
});

const host = await createHost({
  rendererDir: path.join(ROOT, "renderer"),
  getEngine: () => engineInfo,
  injectDevConfig: true,
  host: HOST,
  port: PORT,
});

console.log(`[pcc] interface  : http://127.0.0.1:${host.port}/`);
console.log(`[pcc] WebSocket  : ws://127.0.0.1:${host.port}/ws (jeton injecté côté serveur)`);
console.log(`[pcc] données    : ${path.join(ROOT, "data")}`);

async function shutdown() {
  if (shuttingDown) return;
  shuttingDown = true;
  console.log("\n[pcc] arrêt en cours…");
  try { engine.kill("SIGTERM"); } catch { /* déjà arrêté */ }
  await host.close();
  process.exit(0);
}

process.on("SIGINT", shutdown);
process.on("SIGTERM", shutdown);
