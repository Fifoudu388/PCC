/* Processus principal Electron : moteur Python intégré + fenêtre PCC. */

import { app, BrowserWindow, dialog, Menu, shell } from "electron";
import { spawn, spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createHost } from "../tools/host.mjs";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, "..");
const SMOKE_TEST = process.argv.includes("--smoke-test");
const REPORT_ARG = process.argv.find((value) => value.startsWith("--smoke-report="));
const REPORT_PATH = REPORT_ARG
  ? path.resolve(REPORT_ARG.slice("--smoke-report=".length))
  : null;
const STARTUP_TIMEOUT_MS = 30000;
const GLOBAL_TIMEOUT_MS = 90000;

let engineProcess = null;
let engineInfo = null;
let engineResolve = null;
const engineReady = new Promise((resolve) => { engineResolve = resolve; });
let hostServer = null;
let mainWindow = null;
let quitting = false;
let smokeFinished = false;
const rendererErrors = [];

if (SMOKE_TEST) {
  app.disableHardwareAcceleration();
  app.commandLine.appendSwitch("no-sandbox");
  app.commandLine.appendSwitch("disable-dev-shm-usage");
  app.setPath("userData", fs.mkdtempSync(path.join(os.tmpdir(), "pcc-smoke-")));
}

const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
}

function dataDirectory() {
  return path.join(app.getPath("userData"), "data");
}

function resolveEngine() {
  const binary = process.platform === "win32" ? "pcc-engine.exe" : "pcc-engine";
  const packaged = path.join(process.resourcesPath || "", "engine", binary);
  if (fs.existsSync(packaged)) {
    return { command: packaged, args: [], cwd: path.dirname(packaged) };
  }
  const python = process.env.PCC_PYTHON || (process.platform === "win32" ? "python" : "python3");
  return { command: python, args: ["-m", "engine"], cwd: ROOT };
}

function failEngine(message, extra = {}) {
  if (SMOKE_TEST) {
    finishSmoke(false, { error: message, engine: extra });
    return;
  }
  dialog.showErrorBox("Moteur indisponible", message);
  app.quit();
}

function startEngine() {
  const { command, args, cwd } = resolveEngine();
  const fullArgs = [
    ...args,
    "--host", "127.0.0.1",
    "--port", "0",
    "--data-dir", dataDirectory(),
    "--seed-demo",
    "--mode", "free",
  ];
  try {
    engineProcess = spawn(command, fullArgs, {
      cwd,
      windowsHide: true,
      env: { ...process.env, PYTHONUNBUFFERED: "1", PYTHONIOENCODING: "utf-8" },
      stdio: ["ignore", "pipe", "pipe"],
    });
  } catch (error) {
    failEngine(`Impossible de démarrer le moteur de simulation.\n\n${error.message}`);
    return;
  }

  let buffer = "";
  engineProcess.stdout.setEncoding("utf8");
  engineProcess.stdout.on("data", (chunk) => {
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
          try { engineResolve(message); } catch { /* ignore */ }
          console.log(`[moteur] prêt sur 127.0.0.1:${message.port}`);
        } else if (message.event === "error") {
          console.error(`[moteur] ${message.error}`);
          if (SMOKE_TEST && !engineInfo) {
            finishSmoke(false, { error: `moteur : ${message.error}` });
          }
        }
      } catch {
        console.log("[moteur]", line);
      }
    }
  });
  engineProcess.stderr.on("data", (chunk) => console.error(`[moteur] ${chunk}`));
  engineProcess.on("error", (error) => {
    failEngine(`Le moteur Python n'a pas pu être lancé.\n\n${error.message}`);
  });
  engineProcess.on("exit", (code, signal) => {
    engineInfo = null;
    if (quitting) return;
    console.error(`[moteur] arrêt inattendu (${code}${signal ? `, ${signal}` : ""})`);
    const message =
      "Le moteur de simulation s'est arrêté de manière inattendue. L'application va se fermer.";
    if (SMOKE_TEST) {
      finishSmoke(false, { error: message, exit: { code, signal } });
      return;
    }
    dialog.showErrorBox("Moteur arrêté", message);
    app.quit();
  });
}

function withTimeout(promise, ms, label) {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error(label)), ms);
    promise.then(
      (value) => { clearTimeout(timer); resolve(value); },
      (error) => { clearTimeout(timer); reject(error); }
    );
  });
}

function stopEngine() {
  if (!engineProcess) return;
  const pids = [...new Set([engineInfo?.pid, engineProcess.pid].filter(Boolean))];
  if (process.platform === "win32") {
    // PyInstaller onefile : le processus lancé est un lanceur qui garde un
    // enfant Python vivant. taskkill /T ferme tout l'arbre pour que le test
    // CI ne reste pas suspendu à un enfant orphelin.
    for (const pid of pids) {
      try {
        spawnSync("taskkill", ["/pid", String(pid), "/T", "/F"], {
          windowsHide: true,
          stdio: "ignore",
        });
      } catch { /* ignore */ }
    }
  }
  try { engineProcess.kill(); } catch { /* ignore */ }
  engineProcess = null;
}

function finishSmoke(ok, detail = {}) {
  if (smokeFinished) return;
  smokeFinished = true;
  const report = {
    ok: !!ok,
    at: new Date().toISOString(),
    platform: process.platform,
    electron: process.versions.electron,
    ...detail,
  };
  const line = JSON.stringify(report);
  if (ok) console.log(`[smoke] OK ${line}`);
  else console.error(`[smoke] ÉCHEC ${line}`);
  if (REPORT_PATH) {
    try {
      fs.mkdirSync(path.dirname(REPORT_PATH), { recursive: true });
      fs.writeFileSync(REPORT_PATH, JSON.stringify(report, null, 2), "utf8");
    } catch (error) {
      console.error(`[smoke] rapport impossible à écrire : ${error.message}`);
    }
  }
  quitting = true;
  try { mainWindow?.destroy(); } catch { /* ignore */ }
  stopEngine();
  try { hostServer?.close(); } catch { /* ignore */ }
  app.exit(ok ? 0 : 1);
}

const SMOKE_PAGE_SCRIPT = `
new Promise((resolve, reject) => {
  const result = {
    preload: false, hello: false, snapshot: false,
    commandResult: false, commandOk: false,
  };
  if (!window.pcc || typeof window.pcc.send !== "function") {
    reject(new Error("window.pcc absent : preload non chargé"));
    return;
  }
  result.preload = true;
  const commandId = 990001;
  let sent = false;
  const deadline = setTimeout(
    () => reject(new Error("aucun snapshot ou résultat de commande après 20 s")),
    20000
  );
  const trySend = () => {
    if (sent) return;
    if (window.pcc.send({ type: "command", id: commandId, cmd: "set_speed", args: { value: 1 } })) {
      sent = true;
    } else {
      setTimeout(trySend, 250);
    }
  };
  trySend();
  window.pcc.onMessage((message) => {
    if (message.type === "hello") result.hello = true;
    if (message.type === "snapshot") {
      result.snapshot = true;
      result.sequence = message.seq;
      result.trains = Array.isArray(message.trains) ? message.trains.length : 0;
      result.mode = message.sim ? message.sim.mode : null;
      result.overall = message.kpi ? message.kpi.overall : null;
      result.simClock = message.sim ? message.sim.clock : null;
    }
    if (message.type === "command_result" && message.id === commandId) {
      result.commandResult = true;
      result.commandOk = !!message.ok;
    }
    if (result.snapshot && result.commandResult) {
      clearTimeout(deadline);
      setTimeout(() => {
        const clock = document.getElementById("sim-clock");
        result.clockText = clock ? clock.textContent.trim() : "";
        const synoptic = document.getElementById("synoptic");
        result.synoptic = !!synoptic && synoptic.childElementCount > 0;
        result.synopticNodes = synoptic ? synoptic.childElementCount : 0;
        result.bootVisible = !!document.querySelector("#boot-overlay:not(.hidden)");
        result.connection = window.pcc.getStatus ? window.pcc.getStatus() : null;
        resolve(result);
      }, 900);
    }
  });
  window.pcc.send({ type: "sync" });
})
`;

async function runSmokeTest() {
  const started = Date.now();
  try {
    const info = await withTimeout(engineReady, STARTUP_TIMEOUT_MS, "moteur non prêt");
    const checks = await mainWindow.webContents.executeJavaScript(SMOKE_PAGE_SCRIPT, true);
    const ok = Boolean(
      checks.preload &&
      checks.hello &&
      checks.snapshot &&
      checks.trains > 0 &&
      checks.commandResult &&
      checks.commandOk &&
      checks.connection &&
      checks.connection.state === "connected"
    );
    checks.uiRendered = Boolean(
      checks.synoptic && /^\d{2}:\d{2}:\d{2}$/.test(checks.clockText || "")
    );
    finishSmoke(ok, {
      elapsedMs: Date.now() - started,
      engine: {
        port: info.port,
        pid: info.pid,
        protocol: info.protocol,
        alive: Boolean(engineProcess) && engineProcess.exitCode === null,
      },
      checks,
      rendererErrors,
    });
  } catch (error) {
    finishSmoke(false, {
      elapsedMs: Date.now() - started,
      error: String((error && error.message) || error),
      rendererErrors,
    });
  }
}

async function createWindow() {
  hostServer = await createHost({
    rendererDir: path.join(ROOT, "renderer"),
    getEngine: () => engineInfo,
    port: 0,
  });

  mainWindow = new BrowserWindow({
    width: 1920,
    height: 1080,
    minWidth: 1280,
    minHeight: 760,
    show: false,
    backgroundColor: "#0e1419",
    title: "PCC — Ligne H Horizon",
    autoHideMenuBar: true,
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: false,
      spellcheck: false,
      backgroundThrottling: false,
      additionalArguments: [`--pcc-ws=${hostServer.wsUrl}`],
    },
  });

  mainWindow.webContents.on("console-message", (_event, level, message) => {
    if (level >= 2) {
      const entry = `[renderer:${level}] ${message}`;
      if (level >= 3) rendererErrors.push(entry);
      console.log(entry);
    }
  });

  Menu.setApplicationMenu(null);
  if (SMOKE_TEST) {
    // Une fenêtre masquée ne déclenche pas requestAnimationFrame sous Xvfb :
    // on l'affiche sans focus pour que l'interface soit réellement rendue.
    mainWindow.showInactive();
  } else {
    mainWindow.once("ready-to-show", () => mainWindow.show());
  }
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:/.test(url)) shell.openExternal(url);
    return { action: "deny" };
  });
  mainWindow.on("closed", () => { mainWindow = null; });
  await mainWindow.loadURL(hostServer.url);
}

if (gotLock) {
  app.on("second-instance", () => {
    if (mainWindow) {
      if (mainWindow.isMinimized()) mainWindow.restore();
      mainWindow.focus();
    }
  });

  app.whenReady().then(async () => {
    startEngine();
    try {
      await createWindow();
    } catch (error) {
      if (SMOKE_TEST) {
        finishSmoke(false, { error: `interface : ${error.message}`, rendererErrors });
        return;
      }
      dialog.showErrorBox(
        "Démarrage impossible",
        `L'interface PCC n'a pas pu être ouverte.\n\n${error.message}`
      );
      app.quit();
      return;
    }
    if (SMOKE_TEST) {
      setTimeout(() => {
        if (!smokeFinished) {
          finishSmoke(false, { error: "délai global du test dépassé", rendererErrors });
        }
      }, GLOBAL_TIMEOUT_MS);
      await runSmokeTest();
    }
  });
}

app.on("window-all-closed", () => {
  if (!SMOKE_TEST) app.quit();
});

app.on("before-quit", () => {
  quitting = true;
  stopEngine();
  try { hostServer?.close(); } catch { /* ignore */ }
});
