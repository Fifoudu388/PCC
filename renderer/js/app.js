/* Amorçage de l'application PCC. */

import { transport } from "./transport.js";
import { Store } from "./store.js";
import { Synoptic } from "./synoptic.js";
import * as P from "./panels.js";
import * as D from "./dialogs.js";
import * as Cam from "./cameras.js";
import * as Ops from "./operations.js";
import { openPalette } from "./palette.js";

const store = new Store(transport);
const ui = {
  selection: { type: null, id: null },
  trainFilter: "",
  alarmFilter: "active",
  dock: "journal",
  rightTab: "alarms",
  follow: false,
  inputs: {},
  sessionKey: null,
  booted: false,
  bootedAt: 0,
  lastEventSeq: 0,
  reportedDays: new Set(),
  lastPanelRender: 0,
  lastDockRender: 0,
  lastDialogRender: 0,
};

const toastRoot = document.getElementById("toast-root");
const boot = document.getElementById("boot-overlay");
const bootStatus = document.getElementById("boot-status");

const synoptic = new Synoptic(document.getElementById("synoptic"), {
  onSelect: (selection) => selectEntity(selection, true),
});

/* ------------------------------------------------------------------ Toasts */
function toast({ tone = "info", title = "", text = "", timeout = 6500 }) {
  if (!toastRoot) return;
  const node = document.createElement("div");
  node.className = `toast ${tone}`;
  node.innerHTML = `<div class="t-head"><span>${escapePlain(title ? "NOTIFICATION" : "PCC")}</span><button class="t-close">✕</button></div>
    ${title ? `<div class="t-title">${escapePlain(title)}</div>` : ""}
    ${text ? `<div class="t-text">${escapePlain(text)}</div>` : ""}`;
  node.querySelector(".t-close").addEventListener("click", () => node.remove());
  toastRoot.appendChild(node);
  while (toastRoot.children.length > 3) toastRoot.firstChild.remove();
  setTimeout(() => node.remove(), timeout);
}

function escapePlain(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

window.addEventListener("pcc-toast", (event) => toast(event.detail || {}));

/* --------------------------------------------------------------- Sélection */
function selectEntity(selection, openDialog) {
  ui.selection = selection || { type: null, id: null };
  synoptic.setSelection(ui.selection);
  P.renderFocus(store, ui);
  if (!openDialog || !ui.selection.type) return;
  const { type, id } = ui.selection;
  if (type === "train") D.openTrain(store, ui, id);
  else if (type === "station") D.openStation(store, ui, id);
  else if (type === "equipment") D.openEquipment(store, ui, id);
  else if (type === "incident") D.openIncident(store, ui, id);
}

function clearSelection() {
  ui.selection = { type: null, id: null };
  synoptic.setSelection(ui.selection);
  P.renderFocus(store, ui);
}

function toggleFollow() {
  ui.follow = !ui.follow;
  document.getElementById("follow-train")?.classList.toggle("active", ui.follow);
  synoptic.setFollow(ui.follow);
  if (ui.follow && ui.selection.type === "train") synoptic.focusTrain(ui.selection.id);
}

const paletteActions = {
  openOperations: (tab = "overview") => Ops.openOperations(store, ui, tab),
  openDashboard: () => D.openDashboard(store, ui),
  openCameras: () => Cam.openCameras(store),
  openSaves: () => D.openSaves(store, ui),
  openSession: () => D.openSession(store, ui),
  openHelp: () => D.openHelp(),
  openTelecommand: () => D.openTelecommand(store, ui),
  selectEntity,
  clearSelection,
  toggleFollow,
  fitSynoptic: () => synoptic.fit(),
};

/* ---------------------------------------------------------------- Commandes */
async function runCommand(element) {
  const cmd = element.dataset.cmd;
  if (!cmd) return;
  if (element.dataset.confirm) {
    if (element.dataset.armed !== "1") {
      element.dataset.armed = "1";
      const label = element.textContent;
      element.dataset.label = label;
      element.textContent = "CONFIRMER ?";
      element.classList.add("armed");
      toast({ tone: "warn", title: "Confirmation requise", text: "Cliquez à nouveau sur le bouton pour exécuter la télécommande." });
      setTimeout(() => {
        if (element.dataset.armed !== "1") return;
        element.dataset.armed = "0";
        element.classList.remove("armed");
        element.textContent = label;
      }, 5000);
      return;
    }
    element.dataset.armed = "0";
    element.classList.remove("armed");
    if (element.dataset.label) element.textContent = element.dataset.label;
  }
  let args = {};
  try { args = JSON.parse(element.dataset.args || "{}"); } catch { args = {}; }
  if (element.dataset.fixed) {
    try { Object.assign(args, JSON.parse(element.dataset.fixed)); } catch { /* ignore */ }
  }
  const applyInput = (spec) => {
    if (!spec) return;
    const [name, field] = spec.split(":");
    let value = ui.inputs[name];
    if (value === undefined) {
      const node = document.querySelector(`[data-ui-input="${name}"]`);
      value = node ? node.value : undefined;
    }
    if (value === undefined) return;
    const numeric = new Set(["seconds", "kmh", "segment", "value"]).has(field);
    args[field] = numeric && Number.isFinite(Number(value)) ? Number(value) : value;
  };
  applyInput(element.dataset.input);
  applyInput(element.dataset.input2);

  const previous = element.textContent;
  element.disabled = true;
  const result = await transport.command(cmd, args);
  element.disabled = false;
  element.textContent = previous;

  if (!result.ok) {
    toast({ tone: "danger", title: "Commande refusée", text: result.error || "Action impossible." });
    return;
  }
  if (result.saves) {
    document.dispatchEvent(new CustomEvent("pcc-saves-updated", { detail: result }));
  }
  if (cmd === "set_headway" && result.headway) {
    toast({ tone: "info", title: "Intervalle cible", text: `${result.headway} s — ${result.required} rames nécessaires.` });
  }
  if (cmd === "insert_reserve" && result.train) {
    toast({ tone: "ok", title: "Rame de réserve", text: `${result.train} mise en service depuis le dépôt.` });
  }
  if (cmd === "train_service" && result.train) {
    const label = result.service_kind === "TEST" ? "essai" : result.service_kind === "EMPTY" ? "sans voyageurs" : "commercial";
    toast({ tone: "ok", title: "Service programmé", text: `${result.train} — service ${label}, mission ${result.mission}.` });
  }
  if (cmd === "line_section") {
    const label = result.mode === "SINGLE" ? "Voie unique établie" : result.mode === "CLOSED" ? "Section fermée" : "Circulation normale rétablie";
    toast({ tone: result.mode === "CLOSED" ? "crit" : result.mode === "SINGLE" ? "warn" : "ok",
      title: label, text: `Section ${result.section}.` });
  }
  if (cmd === "train_action") {
    const action = args.action;
    const train = args.train || element.dataset.train || "Rame";
    if (action === "emergency_stop") {
      toast({ tone: "danger", title: "Arrêt d'urgence", text: `${train} — immobilisation demandée, reprise sur autorisation.` });
    } else if (action === "resume") {
      toast({ tone: "ok", title: "Reprise de circulation", text: `${train} — autorisation transmise.` });
    } else if (action === "skip_next") {
      toast({ tone: "warn", title: "Non-arrêt programmé", text: `${train} — desserte supprimée à la prochaine station.` });
    } else if (action === "announce") {
      toast({ tone: "info", title: "Annonce diffusée", text: `${train} — information voyageurs transmise.` });
    } else if (action === "drive_mode") {
      toast({ tone: "info", title: "Mode de conduite", text: `${train} — ${args.mode}.` });
    } else if (action === "send_depot") {
      toast({ tone: "warn", title: "Retrait du service", text: `${train} — acheminement vers le dépôt après le terminus.` });
    } else if (action === "reset_train") {
      toast({ tone: "ok", title: "Réarmement", text: `${train} — automatismes réinitialisés.` });
    } else if (action === "tunnel_evacuation") {
      toast({ tone: "crit", title: "Évacuation tunnel", text: `${train} — section interdite, rames retenues en amont.` });
    } else if (action === "end_tunnel_evacuation") {
      toast({ tone: "ok", title: "Fin d'évacuation", text: `${train} — rame vide, reprise du mouvement autorisée.` });
    } else if (action === "normal_service") {
      toast({ tone: "ok", title: "Service normal", text: `${train} — retour à la mission commerciale.` });
    }
  }
  if (cmd === "station_emergency") {
    toast({ tone: "crit", title: "Mode sécurité", text: "Station fermée, desserte suspendue et alarme critique levée." });
  }
  if (cmd === "station_clear_emergency") {
    toast({ tone: "ok", title: "Fin d'alerte", text: "Station rouverte et desserte rétablie." });
  }
  if (cmd === "load_game" || cmd === "new_session") D.closeModal();
}

document.addEventListener("click", (event) => {
  const command = event.target.closest("[data-cmd]");
  if (command) {
    event.preventDefault();
    runCommand(command);
    return;
  }
  const opener = event.target.closest("[data-open]");
  if (opener) {
    event.preventDefault();
    const [type, id] = opener.dataset.open.split(":");
    selectEntity({ type, id }, true);
    return;
  }
  if (event.target.closest("#focus-follow")) {
    ui.follow = !ui.follow;
    synoptic.setFollow(ui.follow);
    document.getElementById("follow-train").classList.toggle("active", ui.follow);
    if (ui.follow && ui.selection.type === "train") synoptic.focusTrain(ui.selection.id);
    return;
  }
  if (event.target.closest("#focus-clear")) {
    clearSelection();
  }
});

/* Saisies : conserve la valeur courante entre deux rafraîchissements. */
document.addEventListener("input", (event) => {
  const field = event.target.closest("[data-ui-input]");
  if (field) ui.inputs[field.dataset.uiInput] = field.value;
});
document.addEventListener("change", (event) => {
  const field = event.target.closest("[data-ui-input]");
  if (field) ui.inputs[field.dataset.uiInput] = field.value;
});

/* --------------------------------------------------------------- Événements */
store.on("hello", (hello) => {
  const engine = document.getElementById("engine-info");
  if (engine) engine.textContent = `moteur v${hello.server?.version || "1.0.0"} · protocole ${hello.protocol}`;
  const session = document.getElementById("session-label");
  if (session) session.textContent = `Session ${hello.session?.name || "—"}`;
});

transport.on("client_state", (message) => {
  const label = document.getElementById("role-label");
  if (!label) return;
  const definition = (message.roles || []).find((role) => role.id === message.role);
  label.textContent = `POSTE ${definition?.label || message.role || "PCC"}`;
  label.title = definition?.description || "Poste de travail courant";
});

store.on("status", (status) => {
  const dot = document.getElementById("conn-dot");
  const label = document.getElementById("conn-label");
  dot.className = `dot ${status.state}`;
  label.textContent = status.message;
  if (status.state === "error" && !ui.booted) {
    bootStatus.textContent = status.message;
  }
});

store.on("fatal", (info) => {
  bootStatus.textContent = info.message || "Moteur indisponible.";
  document.getElementById("boot-retry").classList.remove("hidden");
});

store.on("snapshot", (snapshot) => {
  if (!ui.booted) {
    ui.booted = true;
    ui.bootedAt = performance.now();
    boot.classList.add("fade");
    setTimeout(() => boot.remove(), 400);
    const session = document.getElementById("session-label");
    if (session) session.textContent = `Session ${snapshot.session?.name || "—"}`;
  }

  const key = `${snapshot.session?.id ?? "live"}:${snapshot.sim?.start}:${snapshot.line?.station_count}`;
  if (ui.sessionKey !== null && ui.sessionKey !== key) {
    onSessionChanged(snapshot);
  }
  if (ui.sessionKey === null) {
    ui.sessionKey = key;
    ui.lastEventSeq = 0;
  }

  processEvents(snapshot.events || []);

  if (snapshot.report && !ui.reportedDays.has(`${snapshot.sim?.day}:${snapshot.sim?.start}`)) {
    ui.reportedDays.add(`${snapshot.sim?.day}:${snapshot.sim?.start}`);
    D.openReport(snapshot.report);
    toast({ tone: "ok", title: "Bilan de journée disponible", text: `Journée ${snapshot.sim?.day} clôturée — rapport généré.` });
  }

  if (snapshot.session) {
    const session = document.getElementById("session-label");
    if (session) session.textContent = `Session ${snapshot.session.name || "—"}`;
  }
});

function onSessionChanged(snapshot) {
  ui.sessionKey = `${snapshot.session?.id ?? "live"}:${snapshot.sim?.start}:${snapshot.line?.station_count}`;
  ui.selection = { type: null, id: null };
  ui.follow = false;
  ui.trainFilter = "";
  ui.inputs = {};
  ui.lastEventSeq = 0;
  ui.reportedDays = new Set();
  document.getElementById("train-search").value = "";
  document.getElementById("follow-train").classList.remove("active");
  D.closeModal();
  Cam.closeCameras();
  Ops.closeOperations();
  synoptic.setFollow(false);
  synoptic.setSelection(ui.selection);
  toast({ tone: "info", title: "Nouvelle session", text: `${snapshot.session?.name || store.modeLabel()} — jour ${snapshot.sim?.day ?? 1}.` });
  P.renderAll(store, ui);
  P.renderActiveDock(store, ui);
}

function processEvents(events) {
  const showToasts = performance.now() - ui.bootedAt > 1200;
  for (const event of events) {
    if (event.seq <= ui.lastEventSeq) continue;
    ui.lastEventSeq = Math.max(ui.lastEventSeq, event.seq);
    if (!showToasts) continue;
    const payload = event.payload || {};
    if (event.type === "alarm") {
      if (["CRITIQUE", "DEFAUT"].includes(payload.priority)) {
        toast({ tone: payload.priority === "CRITIQUE" ? "crit" : "danger", title: `Alarme ${payload.code}`, text: `${payload.origin} — ${payload.description}` });
      }
    } else if (event.type === "incident") {
      if (payload.state === "NOUVEAU") {
        toast({
          tone: payload.severity === "CRITIQUE" ? "crit" : payload.severity === "DEFAUT" ? "danger" : "warn",
          title: `Incident ${payload.id}`,
          text: payload.title,
        });
      }
    } else if (event.type === "comms") {
      toast({ tone: payload.priority === "CRITIQUE" ? "crit" : "info", title: payload.source, text: payload.text, timeout: 8000 });
    } else if (event.type === "day_finished") {
      toast({ tone: "ok", title: "Fin de journée", text: "Le bilan d'exploitation est disponible." });
    }
  }
}

/* ------------------------------------------------------------- Interactions */
function wireUi() {
  document.querySelectorAll(".speed-btn").forEach((button) => {
    button.addEventListener("click", async () => {
      const value = Number(button.dataset.speed);
      if (value === 0) {
        await transport.command("pause", { paused: !(store.sim?.paused ?? true) });
      } else {
        if (store.sim?.paused) await transport.command("pause", { paused: false });
        await transport.command("set_speed", { value });
      }
    });
  });

  document.getElementById("btn-operations")?.addEventListener("click", () => Ops.openOperations(store, ui));
  document.getElementById("btn-palette")?.addEventListener("click", () => openPalette(store, ui, paletteActions));
  document.getElementById("btn-cameras")?.addEventListener("click", () => Cam.openCameras(store));
  document.getElementById("btn-dashboard").addEventListener("click", () => D.openDashboard(store, ui));
  document.getElementById("btn-saves").addEventListener("click", () => D.openSaves(store, ui));
  document.getElementById("btn-session").addEventListener("click", () => D.openSession(store, ui));
  document.getElementById("btn-telecommand")?.addEventListener("click", () => D.openTelecommand(store, ui));
  document.getElementById("btn-help").addEventListener("click", () => D.openHelp());
  document.getElementById("boot-retry").addEventListener("click", () => window.location.reload());

  document.getElementById("train-search").addEventListener("input", (event) => {
    ui.trainFilter = event.target.value;
    P.renderLeftRail(store, ui);
  });
  document.getElementById("alarm-filter").addEventListener("change", (event) => {
    ui.alarmFilter = event.target.value;
    P.renderRightRail(store, ui);
  });
  document.getElementById("ack-all").addEventListener("click", async () => {
    const result = await transport.command("ack_all", {});
    if (result.ok) toast({ tone: "info", title: "Alarmes acquittées", text: `${result.count} alarme(s) prise(s) en compte.` });
  });

  document.querySelectorAll("#right-tabs .tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      document.querySelectorAll("#right-tabs .tab").forEach((t) => t.classList.remove("active"));
      tab.classList.add("active");
      ui.rightTab = tab.dataset.tab;
      document.getElementById("alarm-list").classList.toggle("hidden", ui.rightTab !== "alarms");
      document.getElementById("incident-list").classList.toggle("hidden", ui.rightTab !== "incidents");
      document.getElementById("alarm-tools").classList.toggle("hidden", ui.rightTab !== "alarms");
    });
  });

  document.querySelectorAll("#dock .tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      if (document.body.classList.contains("dock-collapsed")) {
        document.body.classList.remove("dock-collapsed");
        document.getElementById("dock-toggle").textContent = "▾";
      }
      document.querySelectorAll("#dock .tab").forEach((t) => t.classList.remove("active"));
      tab.classList.add("active");
      ui.dock = tab.dataset.dock;
      for (const name of ["journal", "comms", "regulation", "equipment"]) {
        document.getElementById(`dock-${name}`).classList.toggle("hidden", name !== ui.dock);
      }
      P.renderActiveDock(store, ui);
    });
  });

  document.getElementById("dock-toggle").addEventListener("click", () => {
    const collapsed = document.body.classList.toggle("dock-collapsed");
    document.getElementById("dock-toggle").textContent = collapsed ? "▸" : "▾";
    if (!collapsed) P.renderActiveDock(store, ui);
  });

  document.querySelectorAll("[data-layer]").forEach((button) => {
    button.addEventListener("click", () => {
      const layer = button.dataset.layer;
      const active = button.classList.toggle("active");
      synoptic.setLayer(layer, active);
    });
  });

  document.getElementById("follow-train").addEventListener("click", toggleFollow);

  document.getElementById("zoom-in").addEventListener("click", () => synoptic.zoomBy(1.3));
  document.getElementById("zoom-out").addEventListener("click", () => synoptic.zoomBy(1 / 1.3));
  document.getElementById("zoom-fit").addEventListener("click", () => synoptic.fit());
  document.getElementById("view-sud").addEventListener("click", () => synoptic.viewPart("sud"));
  document.getElementById("view-centre").addEventListener("click", () => synoptic.viewPart("centre"));
  document.getElementById("view-nord").addEventListener("click", () => synoptic.viewPart("nord"));

  document.addEventListener("keydown", (event) => {
    // Échap ferme toujours la fenêtre, même si le curseur est dans un champ.
    if (event.key === "Escape") {
      if (Ops.isOperationsOpen()) Ops.closeOperations();
      else if (Cam.isCameraWallOpen()) Cam.closeCameras();
      else if (D.isOpen()) D.closeModal();
      else clearSelection();
      return;
    }
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
      event.preventDefault();
      openPalette(store, ui, paletteActions);
      return;
    }
    const tag = document.activeElement?.tagName;
    if (["INPUT", "TEXTAREA", "SELECT"].includes(tag)) return;
    if (event.code === "Space") {
      event.preventDefault();
      transport.command("pause", { paused: !(store.sim?.paused ?? true) });
    } else if (event.key === "1") transport.command("set_speed", { value: 1 });
    else if (event.key === "2") transport.command("set_speed", { value: 2 });
    else if (event.key === "5") transport.command("set_speed", { value: 5 });
    else if (event.key === "0") transport.command("set_speed", { value: 10 });
    else if (event.key.toLowerCase() === "c" && !D.isOpen()) {
      D.openTelecommand(store, ui);
    }
    else if (event.key.toLowerCase() === "v" && !D.isOpen()) {
      Cam.openCameras(store);
    }
    else if (event.key.toLowerCase() === "o" && !D.isOpen() && !Cam.isCameraWallOpen()) {
      Ops.openOperations(store, ui);
    }
    else if (event.key.toLowerCase() === "f") {
      toggleFollow();
    }
  });
}

/* ------------------------------------------------------------------- Boucle */
function isEditingDock() {
  const active = document.activeElement;
  return active && active.closest("#dock") && ["INPUT", "SELECT", "TEXTAREA"].includes(active.tagName);
}

function frame(timestamp) {
  requestAnimationFrame(frame);
  const snapshot = store.snapshot;
  if (!snapshot) return;

  synoptic.update(snapshot, store.prev, timestamp, store.receivedAt);

  if (timestamp - ui.lastPanelRender > 240) {
    ui.lastPanelRender = timestamp;
    P.renderAll(store, ui);
  }
  if (timestamp - ui.lastDockRender > 900) {
    ui.lastDockRender = timestamp;
    if (!isEditingDock()) P.renderActiveDock(store, ui);
  }
  if (timestamp - ui.lastDialogRender > 700) {
    ui.lastDialogRender = timestamp;
    D.refreshDialogs(store, ui, timestamp);
  }
}

/* ------------------------------------------------------------------- Départ */
wireUi();
setInterval(() => {
  const real = document.getElementById("real-clock");
  if (!real) return;
  const now = new Date();
  real.textContent = `${String(now.getHours()).padStart(2, "0")}:${String(now.getMinutes()).padStart(2, "0")}:${String(now.getSeconds()).padStart(2, "0")}`;
}, 1000);
requestAnimationFrame(frame);
transport.connect();
