/* Centre d'exploitation : scénarios, crises, graphique de marche,
   signalisation, information voyageurs, dépôt et postes de travail. */

import { escapeHtml, fmtNumber } from "./format.js";
import { transport } from "./transport.js";

const TABS = [
  ["overview", "SYNTHÈSE"],
  ["scenarios", "SCÉNARIOS"],
  ["crisis", "CRISE"],
  ["marey", "MAREY"],
  ["signals", "SIGNALISATION"],
  ["editor", "ÉDITEUR"],
  ["passenger", "VOYAGEURS"],
  ["depot", "DÉPÔT"],
  ["roles", "POSTES"],
];

const PLAN_LABELS = {
  NORMAL: "Service normal",
  DEGRADED: "Service dégradé",
  PARTIAL: "Desserte partielle",
  SUSPENDED: "Trafic suspendu",
};
const LEVEL_LABELS = { INFO: "Information", ATTENTION: "Attention", CRITIQUE: "Critique" };
const STATE_LABELS = { FREE: "LIBRE", SET: "ENCLENCHÉ", OCCUPIED: "OCCUPÉ" };
const ASPECT_LABELS = { GREEN: "VERT", YELLOW: "JAUNE", RED: "ROUGE" };
const MAINTENANCE_LABELS = { PREVENTIVE: "Visite préventive", REPAIR: "Réparation", CLEANING: "Nettoyage" };
const INCIDENT_LABELS = {
  door_fault: "Défaut de porte", traction_defect: "Défaut de traction",
  comms_lost: "Perte de liaison", passenger_alarm: "Alarme voyageur",
  immobilization: "Rame immobilisée", flat_wheel: "Anomalie roulement",
  escalator_fault: "Escalier en défaut", lift_fault: "Ascenseur en défaut",
  psd_fault: "PSD en défaut", crowding: "Affluence", switch_failure: "Aiguillage en défaut",
  power_anomaly: "Alimentation traction", signal_anomaly: "Signalisation",
  track_obstruction: "Obstacle sur la voie", access_incident: "Incident d'accès",
};
const CRISIS_LABELS = {
  station_fire: "Incendie en station", tunnel: "Évacuation tunnel",
  obstruction: "Obstacle sur la voie", power: "Défaut d'alimentation",
  crowd: "Affluence de crise",
};
const EVENT_TYPES = [
  ["incident", "Incident"],
  ["crisis", "Crise"],
  ["restriction", "Restriction de vitesse"],
  ["headway", "Changement d'intervalle"],
  ["info", "Information voyageurs"],
  ["station_access", "Accès station"],
];

let root = null;
let body = null;
let currentStore = null;
let currentUi = null;
let unsubStore = null;
let unsubTransport = null;
let lastRefresh = 0;
let scheduled = false;

const state = {
  tab: "overview",
  role: "PCC",
  clientId: null,
  clients: [],
  crisisKind: "station_fire",
  crisisTarget: "",
  infoTarget: "line",
  infoLevel: "INFO",
  infoText: "",
  planNote: "",
  planNoteTouched: false,
  jobTrain: "",
  jobKind: "PREVENTIVE",
  draft: null,
  savedScenarios: {},
};

function ops() {
  return currentStore?.snapshot?.ops || {};
}

function stations() {
  return currentStore?.line?.stations || [];
}

function segments() {
  return currentStore?.line?.segments || [];
}

function trains() {
  return currentStore?.trains || [];
}

function stationName(id) {
  return stations().find((s) => s.id === id)?.name || id || "—";
}

function segmentName(id) {
  const seg = segments().find((s) => s.id === id || String(s.idx) === String(id));
  return seg ? `${stationName(seg.from)} → ${stationName(seg.to)}` : id || "—";
}

function roleLabel(id) {
  return roleDefs().find((r) => r.id === id)?.label || id || "PCC";
}

function roleDefs() {
  return ops().roles || [];
}

function notify(tone, title, text) {
  window.dispatchEvent(new CustomEvent("pcc-toast", {
    detail: { tone, title, text, timeout: 6500 },
  }));
}

function minutes(seconds) {
  const s = Math.max(0, Math.round(Number(seconds) || 0));
  return s >= 60 ? `${Math.floor(s / 60)} min ${String(s % 60).padStart(2, "0")}` : `${s} s`;
}

function h(value) {
  return value == null || value === "" ? "—" : escapeHtml(value);
}

function toneFor(value, warn = 60, danger = 180) {
  const n = Number(value) || 0;
  if (n >= danger) return "danger";
  if (n >= warn) return "warn";
  return "ok";
}

function defaultDraft() {
  return {
    id: null, label: "", description: "", duration: 900, headway: 175,
    crowd: "normal", objectives: { punctuality: 85, regularity: 80, incidents: 70 },
    events: [{ at: 120, type: "incident", incident: "crowding", target: "auto" }],
  };
}

function draftFromScenario(scenario) {
  const source = scenario || {};
  return {
    id: source.id || null,
    label: source.label || "",
    description: source.description || "",
    duration: Number(source.duration) || 900,
    headway: Number(source.headway) || 175,
    crowd: source.crowd || "normal",
    objectives: {
      punctuality: Number(source.objectives?.punctuality ?? 85),
      regularity: Number(source.objectives?.regularity ?? 80),
      incidents: Number(source.objectives?.incidents ?? 70),
    },
    events: (source.events || []).map((event) => ({ ...event })),
  };
}

function isEditing() {
  const active = document.activeElement;
  return Boolean(root && active && root.contains(active)
    && ["INPUT", "TEXTAREA", "SELECT"].includes(active.tagName));
}

function scheduleRender() {
  if (scheduled) return;
  scheduled = true;
  window.setTimeout(() => {
    scheduled = false;
    if (root) render(false);
  }, 240);
}

function ensureSubscriptions() {
  if (!unsubStore && currentStore) {
    unsubStore = currentStore.on("snapshot", () => scheduleRender());
  }
  if (!unsubTransport) {
    unsubTransport = transport.on("client_state", (message) => {
      state.role = message.role || "PCC";
      state.clientId = message.client ?? state.clientId;
      state.clients = message.clients || [];
      if (root) render(true);
    });
  }
}

export function openOperations(store, ui, tab = "overview") {
  currentStore = store;
  currentUi = ui;
  state.tab = TABS.some(([id]) => id === tab) ? tab : "overview";
  state.role = transport.role || "PCC";
  if (!root) {
    root = document.createElement("div");
    root.className = "ops-overlay";
    root.setAttribute("role", "dialog");
    root.setAttribute("aria-modal", "true");
    root.setAttribute("aria-label", "Centre d'exploitation");
    document.body.appendChild(root);
    wire();
  }
  ensureSubscriptions();
  render(true);
}

export function closeOperations() {
  if (unsubStore) unsubStore();
  if (unsubTransport) unsubTransport();
  unsubStore = null;
  unsubTransport = null;
  root?.remove();
  root = null;
  body = null;
  currentStore = null;
  currentUi = null;
}

export function isOperationsOpen() {
  return Boolean(root);
}

export function refreshOperations(store, ui, now = performance.now()) {
  currentStore = store || currentStore;
  currentUi = ui || currentUi;
  if (!root || isEditing() || now - lastRefresh < 900) return;
  lastRefresh = now;
  render(false);
}

/* ------------------------------------------------------------------ Events */
function wire() {
  root.addEventListener("click", (event) => {
    const close = event.target.closest("[data-ops-close]");
    if (close) { closeOperations(); return; }
    const tab = event.target.closest("[data-ops-tab]");
    if (tab) {
      state.tab = tab.dataset.opsTab;
      render(true);
      return;
    }
    const role = event.target.closest("[data-ops-role]");
    if (role) {
      switchRole(role.dataset.opsRole);
      return;
    }
    const template = event.target.closest("[data-ops-template]");
    if (template) {
      state.infoText = template.dataset.opsTemplate || "";
      render(true);
      return;
    }
    const kind = event.target.closest("[data-ops-crisis-kind]");
    if (kind) {
      state.crisisKind = kind.dataset.opsCrisisKind;
      state.crisisTarget = defaultCrisisTarget(state.crisisKind);
      render(true);
      return;
    }
    const start = event.target.closest("[data-ops-start-scenario]");
    if (start) {
      runOps("start_scenario", { scenario: start.dataset.opsStartScenario });
      return;
    }
    const edit = event.target.closest("[data-ops-edit-scenario]");
    if (edit) {
      const scenario = state.savedScenarios[edit.dataset.opsEditScenario]
        || (ops().scenario_catalog || []).find((s) => s.id === edit.dataset.opsEditScenario);
      if (scenario) {
        state.draft = draftFromScenario(scenario);
        state.tab = "editor";
        render(true);
      }
      return;
    }
    const remove = event.target.closest("[data-ops-delete-scenario]");
    if (remove) {
      if (window.confirm("Supprimer ce scénario personnalisé ?")) {
        runOps("delete_scenario", { scenario: remove.dataset.opsDeleteScenario });
      }
      return;
    }
    const addEvent = event.target.closest("[data-ops-add-event]");
    if (addEvent) {
      if (!state.draft) state.draft = defaultDraft();
      state.draft.events.push({ at: 120, type: "incident", incident: "crowding", target: "auto" });
      render(true);
      return;
    }
    const delEvent = event.target.closest("[data-ops-delete-event]");
    if (delEvent) {
      const index = Number(delEvent.dataset.opsDeleteEvent);
      state.draft?.events.splice(index, 1);
      render(true);
      return;
    }
    const newScenario = event.target.closest("[data-ops-new-scenario]");
    if (newScenario) {
      state.draft = defaultDraft();
      render(true);
      return;
    }
    const save = event.target.closest("[data-ops-save-scenario]");
    if (save) {
      saveScenario();
      return;
    }
    const plan = event.target.closest("[data-ops-plan]");
    if (plan) {
      runOps("service_plan", { mode: plan.dataset.opsPlan, note: state.planNote });
      return;
    }
    const publish = event.target.closest("[data-ops-publish]");
    if (publish) {
      runOps("publish_info", {
        target: state.infoTarget, level: state.infoLevel, text: state.infoText,
      });
      return;
    }
    const retract = event.target.closest("[data-ops-retract]");
    if (retract) {
      runOps("retract_info", { message: retract.dataset.opsRetract });
      return;
    }
    const maintenance = event.target.closest("[data-ops-maintenance]");
    if (maintenance) {
      runOps("maintenance_start", { train: state.jobTrain, kind: state.jobKind });
      return;
    }
    const command = event.target.closest("[data-ops-cmd]");
    if (command) {
      let args = {};
      try { args = JSON.parse(command.dataset.opsArgs || "{}"); } catch { args = {}; }
      runOps(command.dataset.opsCmd, args);
    }
  });

  root.addEventListener("change", (event) => {
    const field = event.target.closest("[data-ops-field]");
    if (field) updateField(field);
    const step = event.target.closest("[data-ops-crisis-step]");
    if (step) {
      runOps("crisis_step", {
        step: step.dataset.opsCrisisStep, done: Boolean(step.checked),
      });
    }
  });

  root.addEventListener("input", (event) => {
    const field = event.target.closest("[data-ops-field]");
    if (field) updateField(field);
    const eventField = event.target.closest("[data-ops-event-field]");
    if (eventField) updateEventField(eventField);
    if (event.target.matches('[data-ops-field="infoText"]')) {
      const counter = root.querySelector(".ops-char-count");
      if (counter) counter.textContent = `${state.infoText.length}/280`;
    }
  });
}

function updateField(field) {
  const key = field.dataset.opsField;
  const value = field.type === "checkbox" ? field.checked : field.value;
  if (key === "infoTarget") state.infoTarget = value;
  else if (key === "infoLevel") state.infoLevel = value;
  else if (key === "infoText") state.infoText = value;
  else if (key === "planNote") { state.planNote = value; state.planNoteTouched = true; }
  else if (key === "jobTrain") state.jobTrain = value;
  else if (key === "jobKind") state.jobKind = value;
  else if (key === "crisisTarget") state.crisisTarget = value;
  else if (key?.startsWith("editor.")) {
    if (!state.draft) state.draft = defaultDraft();
    const attr = key.slice(7);
    if (attr.startsWith("objectives.")) {
      state.draft.objectives[attr.slice(11)] = Number(value) || 0;
    } else if (["duration", "headway"].includes(attr)) {
      state.draft[attr] = Number(value) || 0;
    } else {
      state.draft[attr] = value;
    }
  }
}

function updateEventField(field) {
  if (!state.draft) return;
  const index = Number(field.dataset.opsEventIndex);
  const key = field.dataset.opsEventField;
  if (!Number.isInteger(index) || !state.draft.events[index]) return;
  const value = field.type === "number" ? Number(field.value) || 0 : field.value;
  const event = state.draft.events[index];
  event[key] = value;
  if (key === "type") {
    const defaults = {
      incident: "crowding", crisis: "obstruction", restriction: "auto",
      headway: "auto", info: "line", station_access: "RESTRICTED",
    };
    delete event.incident;
    delete event.crisis;
    delete event.kmh;
    delete event.seconds;
    delete event.access;
    delete event.level;
    delete event.text;
    if (value === "incident") event.incident = "crowding";
    else if (value === "crisis") event.crisis = "obstruction";
    else if (value === "restriction") event.kmh = 40;
    else if (value === "headway") event.seconds = 170;
    else if (value === "station_access") event.access = "RESTRICTED";
    else if (value === "info") event.level = "INFO";
    event.target = event.target || defaults[value] || "auto";
    render(true);
  }
}

function defaultCrisisTarget(kind) {
  const profile = (ops().crisis_types || []).find((item) => item.id === kind);
  if (!profile) return "";
  if (profile.scope === "station") return stations()[0]?.id || "";
  if (profile.scope === "segment") return segments()[0]?.id || "";
  return trains().find((t) => !["GARAGE", "MAINTENANCE", "WITHDRAWN"].includes(t.state))?.id || "";
}

async function runOps(action, args) {
  const result = await transport.command("ops", { action, ...args });
  if (!result?.ok) {
    notify("danger", "Action refusée", result?.error || "L'opération n'a pas pu être exécutée.");
    return result;
  }
  const titles = {
    start_scenario: "Scénario lancé", finish_scenario: "Scénario clôturé",
    start_crisis: "Crise déclenchée", crisis_step: "Checklist mise à jour",
    finish_crisis: "Crise clôturée", route_action: "Itinéraire mis à jour",
    publish_info: "Information diffusée", retract_info: "Message retiré",
    service_plan: "Plan de transport mis à jour", save_scenario: "Scénario enregistré",
    delete_scenario: "Scénario supprimé", maintenance_start: "Intervention lancée",
    maintenance_cancel: "Intervention annulée",
  };
  notify("ok", titles[action] || "Opération effectuée",
    result.debrief ? `Score ${result.debrief.score}/100 — ${result.debrief.grade}`
      : result.scenario ? `${result.scenario.label || result.scenario.id}` : "Commande appliquée.");
  if (action === "save_scenario" && result.scenario) {
    // Le moteur renvoie une vue publique sans la liste d'événements pour
    // l'éditeur : conserver le brouillon courant évite de le vider après save.
    state.draft = { ...state.draft, id: result.scenario.id };
    state.savedScenarios[result.scenario.id] = { ...state.draft };
    state.tab = "editor";
  }
  if (action === "delete_scenario" && state.draft?.id === args.scenario) {
    state.draft = null;
  }
  render(true);
  return result;
}

function switchRole(role) {
  if (!role || role === state.role) return;
  const sent = transport.setRole(role);
  if (!sent) {
    notify("danger", "Poste non connecté", "La liaison au moteur n'est pas disponible.");
    return;
  }
  state.role = role;
  notify("info", "Changement de poste", `Vous êtes maintenant sur le poste ${roleLabel(role)}.`);
  render(true);
}

function saveScenario() {
  if (!state.draft) state.draft = defaultDraft();
  const draft = state.draft;
  if (!draft.label.trim()) {
    notify("warn", "Nom requis", "Donnez un nom au scénario avant de l'enregistrer.");
    return;
  }
  const scenario = {
    id: draft.id || undefined,
    label: draft.label.trim(),
    description: draft.description,
    duration: Number(draft.duration) || 900,
    headway: Number(draft.headway) || 175,
    crowd: draft.crowd,
    objectives: { ...draft.objectives },
    events: draft.events.map((event) => {
      const row = { at: Number(event.at) || 0, type: event.type };
      for (const key of ["target", "incident", "crisis", "text", "access", "level", "kmh", "seconds"]) {
        if (event[key] !== undefined && event[key] !== "") row[key] = event[key];
      }
      return row;
    }),
  };
  runOps("save_scenario", { scenario });
}

/* ------------------------------------------------------------------ Render */
function render(force) {
  if (!root || !currentStore) return;
  if (!force && isEditing()) return;
  const previous = body;
  const scrollTop = previous?.scrollTop || 0;
  const snapshot = currentStore.snapshot || {};
  const sim = snapshot.sim || {};
  const info = ops();
  const activeScenario = info.scenario;
  const activeCrisis = info.crisis;
  const plan = info.passenger?.plan || { mode: "NORMAL", label: "Service normal", note: "" };
  const kpi = snapshot.kpi || {};
  const clients = snapshot.clients || state.clients || [];
  const counts = {
    scenarios: activeScenario ? "●" : "",
    crisis: activeCrisis ? "!" : "",
    signals: (info.routes || []).filter((route) => route.state === "SET").length || "",
    passenger: (info.passenger?.messages || []).length || "",
    depot: info.maintenance?.active_jobs || "",
    roles: clients.length || "",
  };
  root.innerHTML = `
    <div class="ops-shell">
      <header class="ops-head">
        <div class="ops-brand">
          <div class="ops-brand-mark">PCC</div>
          <div>
            <div class="ops-title">CENTRE D'EXPLOITATION</div>
            <div class="ops-sub">Scénarios · crise · régulation · information · dépôt</div>
          </div>
        </div>
        <div class="ops-head-status">
          <span class="ops-clock mono">${h(sim.clock || "—")}</span>
          <span class="ops-head-line">${h(sim.phase_label || "—")}</span>
          <span class="pill ${activeCrisis ? "crit" : activeScenario ? "warn" : "ok"}">${activeCrisis ? "CRISE EN COURS" : activeScenario ? "SCÉNARIO" : "EXPLOITATION"}</span>
        </div>
        <div class="ops-head-actions">
          <span class="ops-role-badge ${state.role === "PCC" ? "accent" : "warn"}">${h(roleLabel(state.role))}</span>
          <span class="ops-clients" title="Postes connectés">${clients.length || 1} poste${(clients.length || 1) > 1 ? "s" : ""}</span>
          <button class="ops-close" data-ops-close title="Fermer (Échap)">✕</button>
        </div>
      </header>
      <nav class="ops-tabs" aria-label="Sections du centre d'exploitation">
        ${TABS.map(([id, label]) => `<button class="ops-tab ${state.tab === id ? "active" : ""}" data-ops-tab="${id}">${label}${counts[id] ? `<span class="ops-tab-dot">${counts[id]}</span>` : ""}</button>`).join("")}
      </nav>
      <div class="ops-body" id="ops-body">${renderTab(state.tab, snapshot)}</div>
      <footer class="ops-foot">
        <span class="ops-foot-role">POSTE : <strong>${h(roleLabel(state.role))}</strong></span>
        <span class="ops-foot-sep"></span>
        <span>${activeScenario ? `SCÉNARIO ${h(activeScenario.label)} · ${Math.round(activeScenario.progress || 0)} %` : "AUCUN SCÉNARIO ACTIF"}</span>
        <span class="ops-foot-sep"></span>
        <span>${activeCrisis ? `CRISE ${h(activeCrisis.label)}` : "AUCUNE CRISE"}</span>
        <span class="spacer"></span>
        <span class="ops-foot-hint">Échap ferme le centre · chaque navigateur porte son propre poste</span>
      </footer>
    </div>`;
  body = root.querySelector("#ops-body");
  if (body) body.scrollTop = scrollTop;
  if (state.tab === "marey") {
    const canvas = root.querySelector("#ops-marey");
    if (canvas) window.requestAnimationFrame(() => drawMarey(canvas, info.marey || {}));
  }
}

function renderTab(tab, snapshot) {
  switch (tab) {
    case "scenarios": return renderScenarios();
    case "crisis": return renderCrisis();
    case "marey": return renderMarey();
    case "signals": return renderSignals();
    case "editor": return renderEditor();
    case "passenger": return renderPassenger();
    case "depot": return renderDepot();
    case "roles": return renderRoles(snapshot);
    default: return renderOverview(snapshot);
  }
}

function sectionHead(title, note, actions = "") {
  return `<div class="ops-section-head"><div><h2>${title}</h2>${note ? `<p>${note}</p>` : ""}</div><span class="spacer"></span>${actions}</div>`;
}

function renderOverview(snapshot) {
  const info = ops();
  const kpi = snapshot.kpi || {};
  const scenario = info.scenario;
  const crisis = info.crisis;
  const plan = info.passenger?.plan || { mode: "NORMAL", label: "Service normal" };
  const maintenance = info.maintenance || {};
  const conflicts = info.marey?.conflicts || [];
  const activeMessages = info.passenger?.messages || [];
  const routeCount = (info.routes || []).filter((route) => route.state === "SET").length;
  const nextEvent = scenario ? Math.max(0, Number(scenario.remaining) || 0) : null;
  return `
    <div class="ops-page">
      ${sectionHead("SYNTHÈSE D'EXPLOITATION", "Vue transversale de la ligne, des scénarios et des moyens engagés.")}
      <div class="ops-kpis">
        ${statCard("Ponctualité", `${fmtNumber(kpi.punctuality, 1)} %`, toneFor(100 - (kpi.punctuality || 100), 5, 15), "objectif scénario")}
        ${statCard("Régularité", `${fmtNumber(kpi.regularity, 1)} %`, toneFor(100 - (kpi.regularity || 100), 5, 15), "dispersion des intervalles")}
        ${statCard("Intervalle", `${fmtNumber(kpi.headway, 0)} s`, toneFor(Math.abs((kpi.headway || 0) - (kpi.target_headway || 0)), 15, 40), `cible ${fmtNumber(kpi.target_headway, 0)} s`)}
        ${statCard("Rame en ligne", `${fmtNumber(kpi.in_service, 0)} / ${fmtNumber(kpi.fleet, 0)}`, "accent", `${fmtNumber(kpi.late, 0)} en retard`)}
        ${statCard("Disponibilité dépôt", `${fmtNumber(maintenance.availability, 1)} %`, toneFor(100 - (maintenance.availability || 0), 8, 20), `${fmtNumber(maintenance.active_jobs, 0)} intervention(s)`)}
        ${statCard("Postes connectés", `${Math.max(1, (snapshot.clients || []).length)}`, "info", "session partagée")}
      </div>
      <div class="ops-grid-2">
        <div class="ops-panel">
          <div class="ops-panel-head"><h3>SCÉNARIO</h3>${scenario ? `<span class="pill warn">EN COURS</span>` : `<span class="pill muted">LIBRE</span>`}</div>
          <div class="ops-panel-body">
            ${scenario ? `
              <div class="ops-feature-title">${h(scenario.label)}</div>
              <div class="ops-progress"><span style="width:${Math.min(100, Number(scenario.progress) || 0)}%"></span></div>
              <div class="ops-inline-meta"><span>${h(scenario.events_done)}/${h(scenario.events_total)} événements</span><span>reste ${minutes(scenario.remaining)}</span><span>objectif ${h(scenario.objectives?.punctuality ?? "—")} %</span></div>
              <div class="ops-panel-actions"><button class="ops-btn" data-ops-tab="scenarios">SUIVRE LE SCÉNARIO</button><button class="ops-btn danger" data-ops-cmd="finish_scenario">CLÔTURER</button></div>
            ` : `
              <div class="ops-empty">Aucun scénario actif. Choisissez une situation pour transformer l'exploitation en exercice évalué.</div>
              <div class="ops-panel-actions"><button class="ops-btn accent" data-ops-tab="scenarios">OUVRIR LES SCÉNARIOS</button></div>
            `}
          </div>
        </div>
        <div class="ops-panel">
          <div class="ops-panel-head"><h3>CELLULE DE CRISE</h3>${crisis ? `<span class="pill crit">ACTIVE</span>` : `<span class="pill ok">NORMALE</span>`}</div>
          <div class="ops-panel-body">
            ${crisis ? `
              <div class="ops-feature-title">${h(crisis.label)}</div>
              <div class="ops-inline-meta"><span>${h(crisis.target_label)}</span><span>${Math.round(crisis.progress || 0)} % checklist</span><span>${minutes(crisis.elapsed)}</span></div>
              <div class="ops-progress crit"><span style="width:${Math.min(100, Number(crisis.progress) || 0)}%"></span></div>
              <div class="ops-panel-actions"><button class="ops-btn danger" data-ops-tab="crisis">OUVRIR LA CHECKLIST</button></div>
            ` : `
              <div class="ops-empty">Aucune procédure de crise active. Les checklists sont disponibles dans l'onglet CRISE.</div>
              <div class="ops-panel-actions"><button class="ops-btn" data-ops-tab="crisis">PRÉPARER UNE CRISE</button></div>
            `}
          </div>
        </div>
      </div>
      <div class="ops-grid-2">
        <div class="ops-panel">
          <div class="ops-panel-head"><h3>RÉGULATION PRÉDICTIVE</h3><span class="pill ${conflicts.length ? "warn" : "ok"}">${conflicts.length} conflit(s)</span></div>
          <div class="ops-panel-body">
            ${conflicts.length ? conflicts.slice(0, 4).map(conflictCard).join("") : `<div class="ops-empty compact">Aucun rapprochement prédit sur les 20 prochaines minutes.</div>`}
            <div class="ops-panel-actions"><button class="ops-btn" data-ops-tab="marey">GRAPHIQUE DE MARCHE</button></div>
          </div>
        </div>
        <div class="ops-panel">
          <div class="ops-panel-head"><h3>INFORMATION VOYAGEURS</h3><span class="pill ${plan.mode === "NORMAL" ? "ok" : plan.mode === "SUSPENDED" ? "crit" : "warn"}">${h(PLAN_LABELS[plan.mode] || plan.label)}</span></div>
          <div class="ops-panel-body">
            <div class="ops-inline-meta"><span>${activeMessages.length} message(s) actif(s)</span><span>${routeCount} itinéraire(s) enclenché(s)</span></div>
            ${plan.note ? `<div class="ops-note">${h(plan.note)}</div>` : `<div class="ops-empty compact">Aucune note de plan de transport.</div>`}
            <div class="ops-panel-actions"><button class="ops-btn" data-ops-tab="passenger">OUVRIR L'INFORMATION</button><button class="ops-btn" data-ops-tab="signals">SIGNALISATION</button></div>
          </div>
        </div>
      </div>
      <div class="ops-panel">
        <div class="ops-panel-head"><h3>ACCÈS RAPIDES</h3><span class="ops-subtle">${h(snapshot.session?.name || "Ligne H — session")}</span></div>
        <div class="ops-quick-grid">
          <button class="ops-quick" data-ops-tab="scenarios"><strong>SCÉNARIOS</strong><span>Objectifs et débriefing</span></button>
          <button class="ops-quick" data-ops-tab="crisis"><strong>CRISE</strong><span>Checklists et sécurité</span></button>
          <button class="ops-quick" data-ops-tab="signals"><strong>SIGNALISATION</strong><span>Itinéraires et signaux</span></button>
          <button class="ops-quick" data-ops-tab="editor"><strong>ÉDITEUR</strong><span>Créer une situation</span></button>
          <button class="ops-quick" data-ops-tab="passenger"><strong>VOYAGEURS</strong><span>Plan et annonces</span></button>
          <button class="ops-quick" data-ops-tab="depot"><strong>DÉPÔT</strong><span>Maintenance du parc</span></button>
          <button class="ops-quick" data-ops-tab="roles"><strong>POSTES</strong><span>Rôles et session partagée</span></button>
        </div>
      </div>
    </div>`;
}

function statCard(label, value, tone, note) {
  return `<div class="ops-kpi"><div class="ops-kpi-label">${label}</div><div class="ops-kpi-value ${tone}">${value}</div><div class="ops-kpi-note">${note}</div></div>`;
}

function conflictCard(conflict) {
  return `<div class="ops-conflict ${conflict.severity === "CRITIQUE" ? "crit" : "warn"}">
    <span class="ops-conflict-icon">${conflict.severity === "CRITIQUE" ? "!" : "△"}</span>
    <div><strong>${h(conflict.trains?.join(" · "))}</strong><span>${h(conflict.station)} · écart ${minutes(conflict.gap)} / cible ${minutes(conflict.target)}</span></div>
  </div>`;
}

function renderScenarios() {
  const info = ops();
  const active = info.scenario;
  const catalog = info.scenario_catalog || [];
  const history = info.scenario_history || [];
  return `<div class="ops-page">
    ${sectionHead("SCÉNARIOS D'EXPLOITATION", "Lancez une situation, suivez ses objectifs et obtenez un débriefing noté.",
      `<button class="ops-btn accent" data-ops-tab="editor">+ CRÉER UN SCÉNARIO</button>`) }
    ${active ? renderActiveScenario(active) : `<div class="ops-callout">Aucun scénario actif. Le lancement applique les réglages et injecte les événements au fil de la simulation.</div>`}
    <div class="ops-card-grid scenarios">
      ${catalog.map((scenario) => scenarioCard(scenario, active)).join("") || `<div class="ops-empty">Catalogue indisponible.</div>`}
    </div>
    ${history.length ? `<div class="ops-panel" style="margin-top:14px"><div class="ops-panel-head"><h3>DÉBRIEFINGS RÉCENTS</h3></div><div class="ops-scroll-list">${history.map(debriefCard).join("")}</div></div>` : ""}
  </div>`;
}

function scenarioCard(scenario, active) {
  const objectives = scenario.objectives || {};
  const running = active?.id === scenario.id;
  return `<article class="ops-card ${running ? "active" : ""}">
    <div class="ops-card-head"><div><h3>${h(scenario.label)}</h3><div class="ops-card-sub">${scenario.custom ? "PERSONNALISÉ" : "CATALOGUE"} · ${minutes(scenario.duration)}</div></div>${running ? `<span class="pill warn">EN COURS</span>` : `<span class="pill muted">${h(scenario.event_count || 0)} ÉVÉNEMENT(S)</span>`}</div>
    <p class="ops-card-copy">${h(scenario.description)}</p>
    <div class="ops-objective-chips"><span>Ponctualité ≥ ${h(objectives.punctuality ?? "—")} %</span><span>Régularité ≥ ${h(objectives.regularity ?? "—")} %</span><span>Incidents ≥ ${h(objectives.incidents ?? "—")} %</span></div>
    <div class="ops-card-actions">
      <button class="ops-btn ${running ? "ghost" : "accent"}" data-ops-start-scenario="${h(scenario.id)}" ${active ? "disabled" : ""}>${running ? "EN COURS" : "LANCER"}</button>
      ${scenario.custom ? `<button class="ops-btn" data-ops-edit-scenario="${h(scenario.id)}">ÉDITER</button><button class="ops-btn danger" data-ops-delete-scenario="${h(scenario.id)}">SUPPR.</button>` : ""}
    </div>
  </article>`;
}

function renderActiveScenario(active) {
  return `<div class="ops-panel active-panel">
    <div class="ops-panel-head"><h3>SCÉNARIO ACTIF · ${h(active.label)}</h3><span class="pill warn">${Math.round(active.progress || 0)} %</span></div>
    <div class="ops-panel-body">
      <p class="ops-card-copy">${h(active.description)}</p>
      <div class="ops-progress"><span style="width:${Math.min(100, Number(active.progress) || 0)}%"></span></div>
      <div class="ops-inline-meta"><span>${h(active.events_done)}/${h(active.events_total)} événement(s) injecté(s)</span><span>reste ${minutes(active.remaining)}</span><span>objectif ponctualité ${h(active.objectives?.punctuality ?? "—")} %</span></div>
      <div class="ops-card-actions"><button class="ops-btn danger" data-ops-cmd="finish_scenario">CLÔTURER ET ÉVALUER</button><button class="ops-btn ghost" data-ops-tab="editor">CRÉER UN AUTRE SCÉNARIO</button></div>
    </div>
  </div>`;
}

function debriefCard(debrief) {
  return `<div class="ops-debrief">
    <div class="ops-debrief-head"><div><strong>${h(debrief.label)}</strong><span>${h(debrief.started)} → ${h(debrief.ended)} · ${h(debrief.reason)}</span></div><div class="ops-grade">${h(debrief.grade)}<small>${h(debrief.score)}/100</small></div></div>
    <div class="ops-debrief-objectives">${(debrief.objectives || []).map((row) => `<span class="ops-objective ${row.ok ? "ok" : "danger"}">${h(row.label)} · ${fmtNumber(row.actual, 1)} ${h(row.unit)} <small>cible ${h(row.target)}</small></span>`).join("")}</div>
    ${(debrief.notes || []).length ? `<ul class="ops-notes">${debrief.notes.map((note) => `<li>${h(note)}</li>`).join("")}</ul>` : ""}
    <div class="ops-table-wrap"><table class="ops-table compact"><thead><tr><th>Indicateur</th><th>Valeur</th></tr></thead><tbody>
      <tr><td>Ponctualité</td><td>${h(debrief.metrics?.punctuality)} %</td></tr>
      <tr><td>Régularité</td><td>${h(debrief.metrics?.regularity)} %</td></tr>
      <tr><td>Incidents traités</td><td>${h(debrief.metrics?.resolved)} / ${h(debrief.metrics?.incidents)}</td></tr>
      <tr><td>Retard moyen</td><td>${minutes(debrief.metrics?.avg_delay)}</td></tr>
    </tbody></table></div>
  </div>`;
}

function renderCrisis() {
  const info = ops();
  const active = info.crisis;
  const types = info.crisis_types || [];
  const selected = types.find((type) => type.id === state.crisisKind) || types[0];
  if (selected && state.crisisKind !== selected.id) {
    state.crisisKind = selected.id;
    state.crisisTarget = defaultCrisisTarget(selected.id);
  }
  const targets = crisisTargets(selected);
  if (!targets.some((target) => String(target.id) === String(state.crisisTarget))) {
    state.crisisTarget = targets[0]?.id || "";
  }
  return `<div class="ops-page">
    ${sectionHead("CELLULE DE CRISE", "Une check-list obligatoire encadre chaque procédure ; toutes les étapes doivent être validées avant la clôture.")}
    ${active ? renderCrisisActive(active) : `
      <div class="ops-crisis-grid">
        <div class="ops-card-grid crisis-cards">
          ${types.map((type) => `<button class="ops-crisis-kind ${state.crisisKind === type.id ? "selected" : ""}" data-ops-crisis-kind="${h(type.id)}">
            <span class="pill ${type.severity === "CRITIQUE" ? "crit" : "warn"}">${h(type.severity)}</span>
            <strong>${h(type.label)}</strong><span>${h(type.description)}</span><em>${type.steps?.length || 0} étapes</em>
          </button>`).join("")}
        </div>
        <div class="ops-panel">
          <div class="ops-panel-head"><h3>DÉCLENCHER</h3><span class="pill crit">ACTION SENSIBLE</span></div>
          <div class="ops-panel-body">
            <div class="ops-field"><label>Cible de l'intervention</label><select class="ops-select" data-ops-field="crisisTarget">${targets.map((target) => `<option value="${h(target.id)}" ${String(state.crisisTarget) === String(target.id) ? "selected" : ""}>${h(target.label)}</option>`).join("")}</select></div>
            <div class="ops-note">${h(selected?.description || "Sélectionnez une procédure.")}</div>
            <button class="ops-btn danger wide" data-ops-cmd="start_crisis" data-ops-args='${JSON.stringify({ kind: state.crisisKind, target: state.crisisTarget })}'>DÉCLENCHER LA CRISE</button>
          </div>
        </div>
      </div>
    `}
    ${(info.crisis_history || []).length ? `<div class="ops-panel" style="margin-top:14px"><div class="ops-panel-head"><h3>HISTORIQUE DES CRISES</h3></div><div class="ops-scroll-list">${info.crisis_history.map((item) => `<div class="ops-history-row"><strong>${h(item.label)}</strong><span>${h(item.target)}</span><span>${h(item.started)} → ${h(item.ended)} · ${minutes(item.duration)}</span><span class="pill ok">CLÔTURÉE</span></div>`).join("")}</div></div>` : ""}
  </div>`;
}

function crisisTargets(profile) {
  if (!profile) return [];
  if (profile.scope === "station") return stations().map((station) => ({ id: station.id, label: station.name }));
  if (profile.scope === "segment") return segments().map((segment) => ({ id: segment.id, label: `${segment.from} → ${segment.to} · ${segment.length} m` }));
  return trains().filter((train) => !["GARAGE", "MAINTENANCE", "WITHDRAWN"].includes(train.state))
    .map((train) => ({ id: train.id, label: `${train.id} · ${train.state_label || train.state} · ${train.next_station?.name || "—"}` }));
}

function renderCrisisActive(crisis) {
  const done = crisis.steps?.filter((step) => step.done).length || 0;
  return `<div class="ops-panel crisis-active">
    <div class="ops-panel-head"><div><h3>${h(crisis.label)}</h3><span class="ops-subtle">${h(crisis.target_label)} · ${h(crisis.started_clock)}</span></div><span class="pill crit">${Math.round(crisis.progress || 0)} % · ${minutes(crisis.elapsed)}</span></div>
    <div class="ops-panel-body">
      ${crisis.target_missing ? `<div class="ops-callout">La cible ${h(crisis.target_label)} n'est plus en service : vérifiez la rame ou la section avant de clôturer la crise.</div>` : ""}
      <div class="ops-progress crit"><span style="width:${Math.min(100, Number(crisis.progress) || 0)}%"></span></div>
      <div class="ops-inline-meta"><span>${done}/${crisis.steps?.length || 0} étapes validées</span><span>${h(crisis.description)}</span></div>
      <div class="ops-checklist">${(crisis.steps || []).map((step, index) => `<label class="ops-step ${step.done ? "done" : ""}">
        <input type="checkbox" data-ops-crisis-step="${h(step.id)}" ${step.done ? "checked" : ""}>
        <span class="ops-step-index">${String(index + 1).padStart(2, "0")}</span>
        <span class="ops-step-label">${h(step.label)}</span>
        <span class="ops-step-time">${h(step.clock || "—")}</span>
      </label>`).join("")}</div>
      <div class="ops-card-actions">
        <button class="ops-btn danger" data-ops-cmd="finish_crisis" ${crisis.complete ? "" : "disabled"}>CLÔTURER LA CRISE</button>
        <button class="ops-btn ghost" data-ops-tab="signals">VOIR LES ITINÉRAIRES</button>
        <span class="ops-note">${crisis.complete ? "Toutes les étapes sont validées ; la clôture lève les mesures de sécurité." : "Validez toutes les étapes pour autoriser la clôture."}</span>
      </div>
    </div>
  </div>`;
}

function renderMarey() {
  const info = ops();
  const marey = info.marey || {};
  const lines = marey.lines || [];
  const conflicts = marey.conflicts || [];
  const platforms = marey.platforms || [];
  return `<div class="ops-page">
    ${sectionHead("GRAPHIQUE DE MARCHE", "Projection temps / distance sur 20 minutes. Les conflits sont calculés depuis les plans de mission.",
      `<span class="pill accent">CIBLE ${fmtNumber(marey.target, 0)} s</span>`)}
    <div class="ops-marey-layout">
      <div class="ops-panel ops-chart-panel">
        <div class="ops-panel-head"><h3>TRAINS EN LIGNE · ${lines.length}</h3><span class="ops-subtle">temps simulé →</span></div>
        <canvas id="ops-marey" class="ops-marey" aria-label="Graphique de marche des trains"></canvas>
        <div class="ops-legend"><span><i class="ops-legend-line ok"></i>à l'heure</span><span><i class="ops-legend-line warn"></i>retard &gt; 60 s</span><span><i class="ops-legend-line danger"></i>retard &gt; 3 min</span><span><i class="ops-legend-line station"></i>station</span></div>
      </div>
      <div class="ops-panel">
        <div class="ops-panel-head"><h3>CONFLITS PRÉDITS</h3><span class="pill ${conflicts.length ? "warn" : "ok"}">${conflicts.length}</span></div>
        <div class="ops-scroll-list">${conflicts.length ? conflicts.map((conflict) => `<div class="ops-conflict ${conflict.severity === "CRITIQUE" ? "crit" : "warn"}">
          <span class="ops-conflict-icon">${conflict.severity === "CRITIQUE" ? "!" : "△"}</span>
          <div><strong>${h(conflict.trains?.join(" · "))}</strong><span>${h(conflict.station)} · écart ${minutes(conflict.gap)} / cible ${minutes(conflict.target)}</span></div>
        </div>`).join("") : `<div class="ops-empty compact">Aucun rapprochement sous 52 % de l'intervalle cible.</div>`}</div>
        <div class="ops-panel-head sub"><h3>INTERVALLES MINIMAUX</h3></div>
        <div class="ops-scroll-list">${platforms.slice(0, 8).map((platform) => `<div class="ops-history-row"><strong>${h(platform.station)}</strong><span>voie ${h(platform.direction)}</span><span>min ${minutes(platform.min)}</span><span class="ops-mini-bars">${(platform.gaps || []).map((gap) => `<i class="${gap < marey.target * 0.7 ? "danger" : "ok"}" style="height:${Math.min(100, 28 + (gap / Math.max(1, marey.target)) * 70)}%"></i>`).join("")}</span></div>`).join("") || `<div class="ops-empty compact">Plans insuffisants pour calculer les intervalles.</div>`}</div>
      </div>
    </div>
  </div>`;
}

function drawMarey(canvas, marey) {
  if (!canvas || !canvas.isConnected) return;
  const rect = canvas.getBoundingClientRect();
  const width = Math.max(420, Math.round(rect.width || 760));
  const height = Math.max(260, Math.round(rect.height || 350));
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  canvas.width = width * dpr;
  canvas.height = height * dpr;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, width, height);
  const pad = { l: 46, r: 18, t: 18, b: 32 };
  const w = width - pad.l - pad.r;
  const hgt = height - pad.t - pad.b;
  const now = Number(marey.now) || 0;
  const horizon = Number(marey.horizon) || now + 1200;
  const lineKm = Number(marey.line_km) || 1;
  const x = (t) => pad.l + ((Number(t) - now) / Math.max(1, horizon - now)) * w;
  const y = (km) => pad.t + hgt - (Number(km) / lineKm) * hgt;
  const stationRows = stations();
  ctx.fillStyle = "#0d141a";
  ctx.fillRect(pad.l, pad.t, w, hgt);
  ctx.strokeStyle = "rgba(46,63,78,0.7)";
  ctx.lineWidth = 1;
  ctx.font = "9px 'Cascadia Mono', Consolas, monospace";
  for (let i = 0; i <= 4; i += 1) {
    const px = pad.l + (i / 4) * w;
    ctx.beginPath(); ctx.moveTo(px, pad.t); ctx.lineTo(px, pad.t + hgt); ctx.stroke();
    ctx.fillStyle = "#5f7382";
    ctx.textAlign = i === 0 ? "left" : i === 4 ? "right" : "center";
    const t = now + (i / 4) * (horizon - now);
    ctx.fillText(new Date((currentStore?.sim?.start ? new Date(currentStore.sim.start).getTime() : 0) + t * 1000).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" }), px, height - 11);
  }
  stationRows.forEach((station, index) => {
    const py = y(station.km);
    ctx.strokeStyle = "rgba(59,79,96,0.38)";
    ctx.beginPath(); ctx.moveTo(pad.l, py); ctx.lineTo(pad.l + w, py); ctx.stroke();
    if (index % 2 === 0 || station.is_terminus) {
      ctx.fillStyle = "#6a7b89";
      ctx.textAlign = "right";
      ctx.fillText(station.code || station.name.slice(0, 4), pad.l - 6, py + 3);
    }
  });
  ctx.fillStyle = "#4b5a67";
  ctx.textAlign = "left";
  ctx.fillText("DISTANCE", 4, pad.t + 4);
  for (const line of marey.lines || []) {
    const points = (line.points || []).filter((point) => point.t >= now - 2).sort((a, b) => a.t - b.t);
    if (points.length < 2) continue;
    const color = line.delay >= 180 ? "#e0605a" : line.delay >= 60 ? "#e3a93e" : "#55c0dd";
    ctx.strokeStyle = color;
    ctx.lineWidth = 1.6;
    ctx.beginPath();
    points.forEach((point, index) => {
      const px = x(point.t); const py = y(point.km);
      if (index === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
    });
    ctx.stroke();
    const last = points[points.length - 1];
    ctx.fillStyle = color;
    ctx.beginPath(); ctx.arc(x(last.t), y(last.km), 2.3, 0, Math.PI * 2); ctx.fill();
    ctx.font = "8px 'Cascadia Mono', Consolas, monospace";
    ctx.fillText(line.id, x(last.t) + 4, y(last.km) + 2);
  }
  for (const conflict of marey.conflicts || []) {
    const station = stationRows.find((item) => item.id === conflict.station_id || item.name === conflict.station);
    if (!station) continue;
    ctx.fillStyle = "#ff5a52";
    ctx.beginPath(); ctx.arc(x(now + 30), y(station.km), 3.2, 0, Math.PI * 2); ctx.fill();
  }
  if (!(marey.lines || []).length) {
    ctx.fillStyle = "#5f7382"; ctx.textAlign = "center"; ctx.font = "11px 'Segoe UI', sans-serif";
    ctx.fillText("Aucune projection de marche disponible.", pad.l + w / 2, pad.t + hgt / 2);
  }
}

function renderSignals() {
  const info = ops();
  const routes = info.routes || [];
  const summary = info.signal_summary || {};
  const signals = info.signals || [];
  const conflicts = info.route_conflicts || [];
  return `<div class="ops-page">
    ${sectionHead("SIGNALISATION ET ITINÉRAIRES", "Enclenchement des itinéraires de terminus et de communication. Un itinéraire occupé ne peut être ni enclenché ni libéré.")}
    <div class="ops-signal-kpis">
      <span class="pill ok">VERT ${h(summary.GREEN ?? 0)}</span>
      <span class="pill warn">JAUNE ${h(summary.YELLOW ?? 0)}</span>
      <span class="pill crit">ROUGE ${h(summary.RED ?? 0)}</span>
      <span class="pill accent">${routes.filter((route) => route.state === "SET").length} ENCLENCHÉ(S)</span>
      ${conflicts.length ? `<span class="pill danger">${conflicts.length} INCOMPATIBILITÉ(S)</span>` : ""}
    </div>
    <div class="ops-panel">
      <div class="ops-panel-head"><h3>TABLEAU DES ITINÉRAIRES</h3><span class="ops-subtle">enclenchement / déverrouillage</span></div>
      <div class="ops-table-wrap"><table class="ops-table"><thead><tr><th>Itinéraire</th><th>Zone</th><th>Aiguillages</th><th>État</th><th>Occupation</th><th>Action</th></tr></thead><tbody>
        ${routes.map((route) => `<tr>
          <td><strong>${h(route.label)}</strong><span class="ops-cell-sub">${h(route.id)} · sens ${route.direction || "double"}</span></td>
          <td class="mono">${fmtNumber(route.km0, 3)}–${fmtNumber(route.km1, 3)} km</td>
          <td class="mono">${(route.switches || []).join(" · ")}</td>
          <td><span class="pill ${route.state === "SET" ? "warn" : route.state === "OCCUPIED" ? "crit" : "ok"}">${STATE_LABELS[route.state] || h(route.state)}</span></td>
          <td>${route.occupants?.length ? `<span class="mono tone-danger">${route.occupants.map(h).join(" · ")}</span>` : `<span class="dim">libre</span>`}</td>
          <td class="ops-actions-cell">${route.state === "SET"
            ? `<button class="ops-btn tiny" data-ops-cmd="route_action" data-ops-args='${JSON.stringify({ route: route.id, kind: "RELEASE" })}'>LIBÉRER</button>`
            : `<button class="ops-btn tiny accent" data-ops-cmd="route_action" data-ops-args='${JSON.stringify({ route: route.id, kind: "SET" })}' ${route.occupied ? "disabled" : ""}>ENCLENCHER</button>`}</td>
        </tr>`).join("") || `<tr><td colspan="6" class="ops-empty compact">Aucun itinéraire disponible.</td></tr>`}
      </tbody></table></div>
    </div>
    <div class="ops-panel" style="margin-top:14px">
      <div class="ops-panel-head"><h3>ASPECTS DES SIGNAUX</h3><span class="ops-subtle">${signals.length} signaux · mise à jour moteur</span></div>
      <div class="ops-signal-list">${signals.slice(0, 72).map((signal) => `<div class="ops-signal"><i class="ops-aspect ${String(signal.aspect || "").toLowerCase()}"></i><span class="mono">${h(signal.id)}</span><span>voie ${h(signal.dir)}</span><span>${h(ASPECT_LABELS[signal.aspect] || signal.aspect)}</span></div>`).join("") || `<div class="ops-empty compact">Signaux indisponibles.</div>`}</div>
    </div>
  </div>`;
}

function renderEditor() {
  if (!state.draft) state.draft = defaultDraft();
  const draft = state.draft;
  const scenarioId = draft.id || "nouveau";
  return `<div class="ops-page">
    ${sectionHead("ÉDITEUR DE SCÉNARIOS", "Composez une situation et ses événements. Les scénarios personnalisés sont conservés dans la sauvegarde courante.",
      `<button class="ops-btn" data-ops-new-scenario>+ NOUVEAU</button>`)}
    <div class="ops-editor-layout">
      <div class="ops-panel">
        <div class="ops-panel-head"><h3>${draft.id ? "MODIFIER" : "NOUVEAU"} SCÉNARIO</h3><span class="pill">${h(scenarioId)}</span></div>
        <div class="ops-panel-body ops-form">
          <div class="ops-field"><label>Nom du scénario</label><input class="ops-input" data-ops-field="editor.label" value="${h(draft.label)}" placeholder="Ex. Panne de signalisation au nord"></div>
          <div class="ops-field"><label>Description</label><textarea class="ops-input ops-textarea" data-ops-field="editor.description" placeholder="Décrivez la situation et les attendus.">${h(draft.description)}</textarea></div>
          <div class="ops-form-row three">
            <div class="ops-field"><label>Durée (s)</label><input class="ops-input" type="number" min="120" max="7200" step="30" data-ops-field="editor.duration" value="${h(draft.duration)}"></div>
            <div class="ops-field"><label>Intervalle cible (s)</label><input class="ops-input" type="number" min="90" max="600" step="5" data-ops-field="editor.headway" value="${h(draft.headway)}"></div>
            <div class="ops-field"><label>Affluence</label><select class="ops-select" data-ops-field="editor.crowd"><option value="low" ${draft.crowd === "low" ? "selected" : ""}>Faible</option><option value="normal" ${draft.crowd === "normal" ? "selected" : ""}>Normale</option><option value="high" ${draft.crowd === "high" ? "selected" : ""}>Forte</option></select></div>
          </div>
          <div class="ops-form-row three">
            <div class="ops-field"><label>Objectif ponctualité (%)</label><input class="ops-input" type="number" min="50" max="100" data-ops-field="editor.objectives.punctuality" value="${h(draft.objectives.punctuality)}"></div>
            <div class="ops-field"><label>Objectif régularité (%)</label><input class="ops-input" type="number" min="50" max="100" data-ops-field="editor.objectives.regularity" value="${h(draft.objectives.regularity)}"></div>
            <div class="ops-field"><label>Incidents traités (%)</label><input class="ops-input" type="number" min="0" max="100" data-ops-field="editor.objectives.incidents" value="${h(draft.objectives.incidents)}"></div>
          </div>
          <div class="ops-subhead"><h3>ÉVÉNEMENTS</h3><span>${draft.events.length} / 30</span></div>
          <div class="ops-event-list">${draft.events.map((event, index) => renderEventRow(event, index)).join("") || `<div class="ops-empty compact">Aucun événement. Ajoutez au moins une situation.</div>`}</div>
          <div class="ops-card-actions"><button class="ops-btn" data-ops-add-event>+ AJOUTER UN ÉVÉNEMENT</button><button class="ops-btn accent" data-ops-save-scenario>ENREGISTRER LE SCÉNARIO</button></div>
        </div>
      </div>
      <div class="ops-panel">
        <div class="ops-panel-head"><h3>BIBLIOTHÈQUE PERSONNALISÉE</h3><span class="pill">${(ops().scenario_catalog || []).filter((s) => s.custom).length}</span></div>
        <div class="ops-scroll-list">${(ops().scenario_catalog || []).filter((scenario) => scenario.custom).map((scenario) => `<div class="ops-library-row"><div><strong>${h(scenario.label)}</strong><span>${minutes(scenario.duration)} · ${h(scenario.event_count || 0)} événement(s)</span></div><button class="ops-btn tiny" data-ops-edit-scenario="${h(scenario.id)}">ÉDITER</button><button class="ops-btn tiny accent" data-ops-start-scenario="${h(scenario.id)}" ${ops().scenario ? "disabled" : ""}>LANCER</button><button class="ops-btn tiny danger" data-ops-delete-scenario="${h(scenario.id)}">SUPPR.</button></div>`).join("") || `<div class="ops-empty compact">Aucun scénario personnalisé enregistré.</div>`}</div>
        <div class="ops-panel-head sub"><h3>AIDE</h3></div>
        <div class="ops-panel-body"><div class="ops-note">Les événements se déclenchent à l'instant indiqué depuis le lancement. Une cible <span class="mono">auto</span> laisse le moteur choisir une station, une section ou une rame cohérente. Les objectifs sont évalués à la clôture.</div></div>
      </div>
    </div>
  </div>`;
}

function renderEventRow(event, index) {
  const type = event.type || "incident";
  return `<div class="ops-event-row">
    <div class="ops-event-number">${String(index + 1).padStart(2, "0")}</div>
    <div class="ops-field"><label>Instant (s)</label><input class="ops-input" type="number" min="0" step="15" data-ops-event-index="${index}" data-ops-event-field="at" value="${h(event.at)}"></div>
    <div class="ops-field"><label>Type</label><select class="ops-select" data-ops-event-index="${index}" data-ops-event-field="type">${EVENT_TYPES.map(([value, label]) => `<option value="${value}" ${type === value ? "selected" : ""}>${label}</option>`).join("")}</select></div>
    <div class="ops-field"><label>Paramètre</label>${eventParameterInput(event, index)}</div>
    <div class="ops-field"><label>Cible</label><input class="ops-input" data-ops-event-index="${index}" data-ops-event-field="target" value="${h(event.target || "auto")}" placeholder="auto / S01 / IT05"></div>
    <button class="ops-event-delete" data-ops-delete-event="${index}" title="Supprimer l'événement">✕</button>
  </div>`;
}

function eventParameterInput(event, index) {
  const type = event.type || "incident";
  const attrs = `data-ops-event-index="${index}" data-ops-event-field`;
  if (type === "incident") {
    return `<select class="ops-select" ${attrs}="incident">${Object.entries(INCIDENT_LABELS).map(([value, label]) => `<option value="${value}" ${event.incident === value ? "selected" : ""}>${label}</option>`).join("")}</select>`;
  }
  if (type === "crisis") {
    return `<select class="ops-select" ${attrs}="crisis">${Object.entries(CRISIS_LABELS).map(([value, label]) => `<option value="${value}" ${event.crisis === value ? "selected" : ""}>${label}</option>`).join("")}</select>`;
  }
  if (type === "restriction") {
    return `<input class="ops-input" type="number" min="20" max="80" step="5" ${attrs}="kmh" value="${h(event.kmh ?? 40)}" placeholder="km/h">`;
  }
  if (type === "headway") {
    return `<input class="ops-input" type="number" min="90" max="600" step="5" ${attrs}="seconds" value="${h(event.seconds ?? 170)}" placeholder="secondes">`;
  }
  if (type === "station_access") {
    return `<select class="ops-select" ${attrs}="access"><option value="OPEN" ${event.access === "OPEN" ? "selected" : ""}>Ouvrir</option><option value="RESTRICTED" ${event.access === "RESTRICTED" ? "selected" : ""}>Restreindre</option><option value="CLOSED" ${event.access === "CLOSED" ? "selected" : ""}>Fermer</option></select>`;
  }
  return `<input class="ops-input" ${attrs}="text" value="${h(event.text || "")}" placeholder="Message voyageurs">`;
}

function renderPassenger() {
  const info = ops();
  const plan = info.passenger?.plan || { mode: "NORMAL", label: "Service normal", note: "" };
  const messages = info.passenger?.messages || [];
  if (!state.planNoteTouched && plan.note) state.planNote = plan.note;
  if (state.infoText && state.infoText.length > 280) state.infoText = state.infoText.slice(0, 280);
  return `<div class="ops-page">
    ${sectionHead("INFORMATION VOYAGEURS", "Le plan de transport et les messages sont diffusés dans le journal et les communications.")}
    <div class="ops-panel">
      <div class="ops-panel-head"><h3>PLAN DE TRANSPORT</h3><span class="pill ${plan.mode === "NORMAL" ? "ok" : plan.mode === "SUSPENDED" ? "crit" : "warn"}">${h(PLAN_LABELS[plan.mode] || plan.label)}</span></div>
      <div class="ops-panel-body">
        <div class="ops-plan-grid">${Object.entries(PLAN_LABELS).map(([mode, label]) => `<button class="ops-plan-card ${plan.mode === mode ? "active" : ""}" data-ops-plan="${mode}"><strong>${label}</strong><span>${mode === "NORMAL" ? "Référence de service" : mode === "DEGRADED" ? "Retards et adaptations" : mode === "PARTIAL" ? "Desserte limitée" : "Circulation interrompue"}</span></button>`).join("")}</div>
        <div class="ops-form-row"><div class="ops-field"><label>Note de contexte (facultative)</label><input class="ops-input" data-ops-field="planNote" value="${h(state.planNote)}" placeholder="Ex. Incident à Gare Centrale, report sur la ligne 2."></div><div class="ops-field ops-align-end"><button class="ops-btn accent" data-ops-cmd="service_plan" data-ops-args='${JSON.stringify({ mode: plan.mode, note: state.planNote })}'>APPLIQUER LE PLAN</button></div></div>
      </div>
    </div>
    <div class="ops-grid-2" style="margin-top:14px">
      <div class="ops-panel">
        <div class="ops-panel-head"><h3>NOUVEAU MESSAGE</h3><span class="pill info">DIFFUSION</span></div>
        <div class="ops-panel-body ops-form">
          <div class="ops-form-row"><div class="ops-field"><label>Cible</label><select class="ops-select" data-ops-field="infoTarget"><option value="line" ${state.infoTarget === "line" ? "selected" : ""}>Toute la ligne</option>${stations().map((station) => `<option value="${h(station.id)}" ${state.infoTarget === station.id ? "selected" : ""}>${h(station.name)}</option>`).join("")}</select></div><div class="ops-field"><label>Niveau</label><select class="ops-select" data-ops-field="infoLevel">${Object.entries(LEVEL_LABELS).map(([value, label]) => `<option value="${value}" ${state.infoLevel === value ? "selected" : ""}>${label}</option>`).join("")}</select></div></div>
          <div class="ops-field"><label>Message voyageurs</label><textarea class="ops-input ops-textarea" maxlength="280" data-ops-field="infoText" placeholder="Saisissez une information claire et actionnable.">${h(state.infoText)}</textarea><span class="ops-char"><span class="ops-char-count">${state.infoText.length}</span>/280</span></div>
          <div class="ops-template-row"><button class="ops-btn tiny" data-ops-template="Trafic perturbé : des retards sont à prévoir. Nous vous prions de nous excuser.">TRAFIC PERTURBÉ</button><button class="ops-btn tiny" data-ops-template="Station momentanément fermée. Reportez-vous aux lignes alternatives et aux agents présents.">STATION FERMÉE</button><button class="ops-btn tiny" data-ops-template="Évacuation en cours. Suivez les consignes des agents et éloignez-vous des quais.">ÉVACUATION</button><button class="ops-btn tiny" data-ops-template="Le service reprend progressivement. Merci de votre compréhension.">REPRISE</button></div>
          <button class="ops-btn accent wide" data-ops-publish>DIFFUSER LE MESSAGE</button>
        </div>
      </div>
      <div class="ops-panel">
        <div class="ops-panel-head"><h3>MESSAGES ACTIFS</h3><span class="pill ${messages.length ? "warn" : "ok"}">${messages.length}</span></div>
        <div class="ops-scroll-list">${messages.length ? messages.map((message) => `<div class="ops-message ${String(message.level || "").toLowerCase()}"><div class="ops-message-head"><span class="pill ${message.level === "CRITIQUE" ? "crit" : message.level === "ATTENTION" ? "warn" : "info"}">${h(message.level)}</span><span class="mono">${h(message.clock)}</span><span class="spacer"></span><button class="ops-btn tiny ghost" data-ops-retract="${h(message.id)}">RETIRER</button></div><p>${h(message.text)}</p><span class="ops-cell-sub">${h(message.target_label)} · ${h(message.plan)}</span></div>`).join("") : `<div class="ops-empty compact">Aucun message voyageurs actif.</div>`}</div>
      </div>
    </div>
  </div>`;
}

function renderDepot() {
  const info = ops();
  const maintenance = info.maintenance || {};
  const fleet = maintenance.trains || [];
  const jobs = maintenance.jobs || [];
  const slots = maintenance.slots || [];
  const activeJobs = jobs.filter((job) => job.status === "EN COURS");
  const maintainable = fleet.filter((row) => row.maintainable);
  if (!state.jobTrain || !maintainable.some((row) => row.id === state.jobTrain)) {
    state.jobTrain = maintainable[0]?.id || "";
  }
  return `<div class="ops-page">
    ${sectionHead("DÉPÔT ET MAINTENANCE", "Disponibilité du parc, interventions et occupation des voies de garage.")}
    <div class="ops-kpis">
      ${statCard("Disponibilité", `${fmtNumber(maintenance.availability, 1)} %`, toneFor(100 - (maintenance.availability || 0), 8, 20), `${maintenance.available}/${maintenance.fleet} rames serviceables`)}
      ${statCard("Interventions", fmtNumber(activeJobs.length, 0), activeJobs.length ? "warn" : "ok", `${jobs.length} au total`)}
      ${statCard("Échéances", fmtNumber(maintenance.due, 0), maintenance.due ? "warn" : "ok", "visites à planifier")}
      ${statCard("Voie maintenance", slots.filter((slot) => slot.kind === "maintenance" && slot.state !== "FREE").length ? "OCCUPÉE" : "LIBRE", slots.some((slot) => slot.kind === "maintenance" && slot.train_id) ? "warn" : "ok", "MA1")}
    </div>
    <div class="ops-grid-2">
      <div class="ops-panel">
        <div class="ops-panel-head"><h3>LANCER UNE INTERVENTION</h3><span class="ops-subtle">rame au dépôt</span></div>
        <div class="ops-panel-body ops-form">
          <div class="ops-form-row"><div class="ops-field"><label>Rame disponible</label><select class="ops-select" data-ops-field="jobTrain">${maintainable.length ? maintainable.map((row) => `<option value="${h(row.id)}" ${state.jobTrain === row.id ? "selected" : ""}>${h(row.id)} · ${h(row.state)} · ${h(row.odometer_km)} km</option>`).join("") : `<option value="">Aucune rame au dépôt</option>`}</select></div><div class="ops-field"><label>Intervention</label><select class="ops-select" data-ops-field="jobKind">${Object.entries(MAINTENANCE_LABELS).map(([value, label]) => `<option value="${value}" ${state.jobKind === value ? "selected" : ""}>${label}</option>`).join("")}</select></div></div>
          <button class="ops-btn accent wide" data-ops-maintenance ${maintainable.length ? "" : "disabled"}>OUVRIR L'INTERVENTION</button>
        </div>
        <div class="ops-panel-head sub"><h3>INTERVENTIONS EN COURS</h3></div>
        <div class="ops-scroll-list">${activeJobs.length ? activeJobs.map((job) => `<div class="ops-job"><div class="ops-job-head"><strong>${h(job.train)} · ${h(job.label)}</strong><span class="mono">${minutes(job.remaining)}</span></div><div class="ops-progress"><span style="width:${Math.min(100, Number(job.progress) || 0)}%"></span></div><div class="ops-inline-meta"><span>${h(job.slot)}</span><span>${h(job.started)}</span><button class="ops-btn tiny danger" data-ops-cmd="maintenance_cancel" data-ops-args='${JSON.stringify({ job: job.id })}'>ANNULER</button></div></div>`).join("") : `<div class="ops-empty compact">Aucune intervention en cours.</div>`}</div>
      </div>
      <div class="ops-panel">
        <div class="ops-panel-head"><h3>VOIES DU DÉPÔT</h3><span class="pill">${slots.length}</span></div>
        <div class="ops-slots">${slots.map((slot) => `<div class="ops-slot ${slot.state === "FREE" ? "free" : slot.kind === "maintenance" ? "maint" : "occupied"}"><span class="mono">${h(slot.id)}</span><strong>${h(slot.train_id || "LIBRE")}</strong><span>${h(slot.kind === "maintenance" ? "MAINTENANCE" : slot.state)}</span></div>`).join("")}</div>
        <div class="ops-panel-head sub"><h3>DERNIÈRES INTERVENTIONS</h3></div>
        <div class="ops-scroll-list">${jobs.filter((job) => job.status !== "EN COURS").slice(0, 6).map((job) => `<div class="ops-history-row"><strong>${h(job.train)} · ${h(job.label)}</strong><span>${h(job.ended || "—")}</span><span class="pill ok">${h(job.status)}</span></div>`).join("") || `<div class="ops-empty compact">Aucun historique.</div>`}</div>
      </div>
    </div>
    <div class="ops-panel" style="margin-top:14px">
      <div class="ops-panel-head"><h3>ÉTAT DU PARC</h3><span class="ops-subtle">kilométrage et échéance de visite</span></div>
      <div class="ops-table-wrap tall"><table class="ops-table"><thead><tr><th>Rame</th><th>État</th><th>Voie</th><th>Kilométrage</th><th>Prochaine visite</th><th>Disponibilité</th></tr></thead><tbody>
        ${fleet.map((row) => `<tr><td class="mono">${h(row.id)}</td><td>${h(row.state)}</td><td class="mono">${h(row.yard_slot || "—")}</td><td>${fmtNumber(row.odometer_km, 1)} km</td><td>${fmtNumber(row.next_due_km, 1)} km${row.due ? ` <span class="pill warn">À PLANIFIER</span>` : ""}</td><td>${row.job ? `<span class="pill info">EN INTERVENTION</span>` : row.maintainable ? `<span class="pill muted">AU DÉPÔT</span>` : `<span class="pill ok">SERVICE</span>`}</td></tr>`).join("")}
      </tbody></table></div>
    </div>
  </div>`;
}

function renderRoles(snapshot) {
  const defs = roleDefs();
  const clients = snapshot.clients || state.clients || [];
  const activity = ops().role_activity || [];
  return `<div class="ops-page">
    ${sectionHead("POSTES DE TRAVAIL", "Chaque navigateur connecté choisit un poste. Les commandes sont contrôlées par le moteur selon le rôle.")}
    <div class="ops-role-grid">${defs.map((role) => `<button class="ops-role-card ${state.role === role.id ? "active" : ""}" data-ops-role="${h(role.id)}"><div class="ops-role-top"><span class="pill ${role.id === "PCC" ? "accent" : role.id === "INSTRUCTOR" ? "crit" : role.id === "MAINTENANCE" ? "ok" : role.id === "INFO" ? "info" : "warn"}">${h(role.id)}</span>${state.role === role.id ? `<span class="ops-current">POSTE ACTUEL</span>` : ""}</div><strong>${h(role.label)}</strong><span>${h(role.description)}</span><em>${role.id === "PCC" ? "Toutes les commandes" : role.id === "INSTRUCTOR" ? "Scénarios, crises, débriefing" : role.id === "MAINTENANCE" ? "Dépôt et réarmement" : role.id === "INFO" ? "Plan et messages" : "Stations et sécurité locale"}</em></button>`).join("")}</div>
    <div class="ops-grid-2" style="margin-top:14px">
      <div class="ops-panel">
        <div class="ops-panel-head"><h3>SESSION PARTAGÉE</h3><span class="pill accent">${clients.length || 1} CONNEXION(S)</span></div>
        <div class="ops-scroll-list">${clients.length ? clients.map((client) => `<div class="ops-history-row"><strong>${h(roleLabel(client.role))}</strong><span class="mono">navigateur ${h(client.id)}</span>${client.id === state.clientId ? `<span class="pill ok">VOUS</span>` : `<span class="pill muted">CONNECTÉ</span>`}</div>`).join("") : `<div class="ops-empty compact">Un seul poste est connecté pour le moment.</div>`}</div>
        <div class="ops-panel-body"><div class="ops-note">Ouvrez l'application dans un second navigateur pour simuler un autre poste. Le rôle est mémorisé côté serveur pour chaque connexion ; les scénarios, crises et l'état de ligne sont partagés.</div></div>
      </div>
      <div class="ops-panel">
        <div class="ops-panel-head"><h3>JOURNAL DES AFFECTATIONS</h3><span class="ops-subtle">traçabilité</span></div>
        <div class="ops-scroll-list">${activity.length ? activity.slice().reverse().map((entry) => `<div class="ops-history-row"><span class="mono">${h(entry.clock)}</span><strong>${h(roleLabel(entry.role))}</strong><span>${h(entry.text)}</span></div>`).join("") : `<div class="ops-empty compact">Aucune affectation enregistrée.</div>`}</div>
      </div>
    </div>
  </div>`;
}
