/* Palette de commandes, recherche globale et dispositions du poste. */

import { escapeHtml } from "./format.js";
import { transport } from "./transport.js";

const LAYOUTS = {
  standard: { label: "Standard", hint: "Poste complet" },
  compact: { label: "Compacte", hint: "Rail gauche masqué, dock réduit" },
  analysis: { label: "Analyse", hint: "Dock agrandi pour les courbes" },
  supervision: { label: "Supervision", hint: "Vue ligne et alarmes prioritaires" },
};
const LAYOUT_KEY = "pcc.layout";
const LAYOUT_CLASSES = Object.keys(LAYOUTS).map((name) => `layout-${name}`);

const OPS_TABS = [
  ["overview", "Synthèse", "Vue d'ensemble du centre d'exploitation"],
  ["scenarios", "Scénarios", "Lancer, suivre et débriefer un scénario"],
  ["crisis", "Crise", "Ouvrir une procédure et sa checklist"],
  ["marey", "Marey", "Graphique de marche et conflits prévus"],
  ["signals", "Signalisation", "Itinéraires, signaux et enclenchements"],
  ["editor", "Éditeur", "Composer un scénario personnalisé"],
  ["passenger", "Voyageurs", "Plan de transport et information voyageurs"],
  ["depot", "Dépôt", "Maintenance, disponibilité et garages"],
  ["roles", "Postes", "Rôles, postes connectés et journal partagé"],
];

let overlay = null;
let input = null;
let resultsNode = null;
let footerLayout = null;
let statusBadge = null;
let context = null;
let rows = [];
let selected = 0;
let previousFocus = null;
let searchQuery = "";
let activeLayout = "standard";

/* --------------------------------------------------------------- Dispositions */
function storedLayout() {
  try {
    const value = window.localStorage.getItem(LAYOUT_KEY);
    if (Object.prototype.hasOwnProperty.call(LAYOUTS, value)) return value;
  } catch {
    /* Utiliser la disposition active si le stockage local est indisponible. */
  }
  return activeLayout;
}

export function currentLayout() {
  return storedLayout();
}

export function setLayout(name) {
  const value = Object.prototype.hasOwnProperty.call(LAYOUTS, name) ? name : "standard";
  activeLayout = value;
  if (typeof document === "undefined") return value;
  document.body.classList.remove(...LAYOUT_CLASSES);
  document.body.classList.add(`layout-${value}`);
  document.body.dataset.layout = value;
  try {
    window.localStorage.setItem(LAYOUT_KEY, value);
  } catch {
    /* Un stockage local désactivé ne doit pas empêcher de travailler. */
  }
  updateLayoutLabels();
  window.dispatchEvent(new CustomEvent("pcc-layout", { detail: { layout: value } }));
  return value;
}

export function applySavedLayout() {
  if (typeof document === "undefined") return "standard";
  const value = setLayout(storedLayout());
  installStatusBadge();
  return value;
}

function updateLayoutLabels() {
  const value = storedLayout();
  if (footerLayout) footerLayout.textContent = LAYOUTS[value].label;
  if (statusBadge) statusBadge.textContent = `Ctrl K · ${LAYOUTS[value].label}`;
}

function installStatusBadge() {
  if (statusBadge || typeof document === "undefined") return;
  const bar = document.getElementById("statusbar");
  if (!bar) return;
  statusBadge = document.createElement("span");
  statusBadge.id = "palette-status";
  statusBadge.className = "palette-status";
  statusBadge.title = "Palette de commandes (Ctrl K) et disposition courante";
  const hint = document.getElementById("hint-label");
  bar.insertBefore(statusBadge, hint || null);
  const separator = document.createElement("span");
  separator.className = "sep";
  bar.insertBefore(separator, statusBadge);
  updateLayoutLabels();
}

/* --------------------------------------------------------------------- Données */
function commandList(store, actions) {
  const safe = (fn) => (typeof fn === "function" ? fn : null);
  const paused = Boolean(store?.sim?.paused);
  const items = [];
  const add = (id, label, meta, group, run, keywords = []) => {
    items.push({ id, label, meta, group, run, keywords });
  };

  for (const [tab, label, meta] of OPS_TABS) {
    add(
      `ops-${tab}`,
      `Centre d'exploitation — ${label}`,
      meta,
      "COMMANDES",
      safe(actions?.openOperations) ? () => actions.openOperations(tab) : null,
      ["exploitation", "centre", "ops", tab, label],
    );
  }
  add("dashboard", "Tableau de bord", "Indicateurs et courbes d'exploitation", "COMMANDES",
    safe(actions?.openDashboard), ["indicateurs", "kpi", "courbes"]);
  add("cameras", "Mur de caméras", "Quais, tunnels et dépôt", "COMMANDES",
    safe(actions?.openCameras), ["caméras", "vidéo", "surveillance", "tunnels"]);
  add("telecommand", "Pupitre central de télécommandes", "Rames, stations et ligne", "COMMANDES",
    safe(actions?.openTelecommand), ["télécommande", "commande", "rame", "station"]);
  add("saves", "Sauvegardes", "Charger ou enregistrer une session", "COMMANDES",
    safe(actions?.openSaves), ["sauvegarde", "charger", "session"]);
  add("session", "Nouvelle session", "Choisir un mode ou une configuration", "COMMANDES",
    safe(actions?.openSession), ["session", "mode", "recommencer"]);
  add("help", "Aide et raccourcis", "Consulter les principes du simulateur", "COMMANDES",
    safe(actions?.openHelp), ["aide", "raccourcis", "documentation"]);
  add("pause", paused ? "Reprendre la simulation" : "Mettre la simulation en pause",
    "Barre d'espace", "COMMANDES",
    () => transport.command("pause", { paused: !paused }), ["pause", "reprise", "temps"]);
  for (const speed of [1, 2, 5, 10]) {
    add(`speed-${speed}`, `Vitesse de simulation ×${speed}`, `Régler le temps sur ×${speed}`, "COMMANDES",
      async () => {
        if (store?.sim?.paused) await transport.command("pause", { paused: false });
        await transport.command("set_speed", { value: speed });
      }, ["vitesse", "temps", "accélération", `x${speed}`]);
  }
  add("follow", "Suivre la rame sélectionnée", "Recentrer le synoptique", "COMMANDES",
    safe(actions?.toggleFollow), ["suivi", "follow", "rame", "synoptique"]);
  add("fit", "Ajuster le synoptique", "Afficher toute la ligne", "COMMANDES",
    safe(actions?.fitSynoptic), ["ajuster", "zoom", "ligne"]);
  add("clear", "Désélectionner l'élément courant", "Fermer la fiche active", "COMMANDES",
    safe(actions?.clearSelection), ["sélection", "fermer", "fiche"]);
  for (const [name, definition] of Object.entries(LAYOUTS)) {
    add(`layout-${name}`, `Disposition — ${definition.label}`, definition.hint, "COMMANDES",
      () => setLayout(name), ["disposition", "layout", "écran", name, definition.label]);
  }
  return items;
}

function matches(text, query) {
  return String(text || "").toLocaleLowerCase("fr-FR").includes(query);
}

function buildRows(store, actions) {
  const query = searchQuery.trim().toLocaleLowerCase("fr-FR");
  const output = [];
  const commands = commandList(store, actions).filter((item) => {
    if (!query) return true;
    return matches(item.label, query) || matches(item.meta, query)
      || item.keywords.some((word) => matches(word, query));
  }).slice(0, query ? 9 : 40);
  if (commands.length) {
    output.push({ section: "COMMANDES" });
    for (const item of commands) output.push({ kind: "command", section: "COMMANDES", item });
  }

  const trains = (store?.trains || [])
    .filter((train) => !query || matches(train.id, query) || matches(train.mission, query)
      || matches(train.state_label, query) || matches(train.next_station?.name, query))
    .sort((a, b) => {
      const aSelected = a.id === context?.ui?.selection?.id ? 0 : 1;
      const bSelected = b.id === context?.ui?.selection?.id ? 0 : 1;
      return aSelected - bSelected || a.id.localeCompare(b.id);
    })
    .slice(0, 6);
  if (trains.length) {
    output.push({ section: "RAMES" });
    for (const train of trains) {
      output.push({
        kind: "train", section: "RAMES",
        label: `Rame ${train.id}`,
        meta: `${train.state_label || train.state} · ${train.mission || "sans mission"} · ${train.next_station?.name || "—"}`,
        run: () => actions?.selectEntity?.({ type: "train", id: train.id }, true),
      });
    }
  }

  const stations = (store?.line?.stations || [])
    .filter((station) => !query || matches(station.name, query) || matches(station.code, query))
    .slice(0, 5);
  if (stations.length) {
    output.push({ section: "STATIONS" });
    for (const station of stations) {
      output.push({
        kind: "station", section: "STATIONS",
        label: station.name,
        meta: `${station.code} · ${station.is_terminus ? "terminus" : "station"} · affluence ${Math.round(station.crowd || 0)} %`,
        run: () => actions?.selectEntity?.({ type: "station", id: station.id }, true),
      });
    }
  }

  const incidents = (store?.openIncidents?.() || [])
    .filter((incident) => !query || matches(incident.id, query) || matches(incident.title, query)
      || matches(incident.origin, query) || matches(incident.origin_label, query))
    .slice(0, 4);
  if (incidents.length) {
    output.push({ section: "INCIDENTS" });
    for (const incident of incidents) {
      output.push({
        kind: "incident", section: "INCIDENTS",
        label: incident.title || incident.label || incident.id,
        meta: `${incident.id} · ${incident.severity} · ${incident.state}`,
        run: () => actions?.selectEntity?.({ type: "incident", id: incident.id }, true),
      });
    }
  }

  const equipment = (store?.equipmentList?.() || [])
    .filter((item) => item.state && item.state !== "OK")
    .filter((item) => !query || matches(item.id, query) || matches(item.label, query)
      || matches(item.station, query) || matches(item.type, query))
    .slice(0, 4);
  if (equipment.length) {
    output.push({ section: "ÉQUIPEMENTS" });
    for (const item of equipment) {
      output.push({
        kind: "equipment", section: "ÉQUIPEMENTS",
        label: item.label || item.id,
        meta: `${item.id} · ${item.station || "ligne"} · ${item.state}`,
        run: () => actions?.selectEntity?.({ type: "equipment", id: item.id }, true),
      });
    }
  }

  return output;
}

function ensureSelection() {
  if (!rows.length) {
    selected = 0;
    return;
  }
  if (rows[selected]?.kind) return;
  const next = rows.findIndex((row, index) => index >= selected && row.kind);
  const first = rows.findIndex((row) => row.kind);
  selected = next >= 0 ? next : Math.max(0, first);
}

/* ------------------------------------------------------------------ Rendu DOM */
function iconFor(kind) {
  return {
    command: "⌘", train: "▣", station: "◉", incident: "!", equipment: "⚙",
  }[kind] || "·";
}

function sectionLabel(section) {
  return `<div class="palette-section">${escapeHtml(section)}</div>`;
}

function rowHtml(row, index) {
  if (!row.kind) return sectionLabel(row.section);
  const item = row.item || row;
  const meta = item.meta ? `<span class="palette-item-meta">${escapeHtml(item.meta)}</span>` : "";
  return `<button class="palette-item ${index === selected ? "selected" : ""}" data-palette-index="${index}" type="button">
    <span class="palette-icon ${escapeHtml(row.kind)}">${iconFor(row.kind)}</span>
    <span class="palette-text"><span class="palette-label">${escapeHtml(item.label)}</span>${meta}</span>
    <span class="palette-enter">↵</span>
  </button>`;
}

function renderResults() {
  if (!resultsNode) return;
  rows = buildRows(context?.store, context?.actions);
  const actionable = rows.filter((row) => row.kind);
  if (!actionable.length) {
    resultsNode.innerHTML = `<div class="palette-empty"><strong>Aucun résultat</strong>
      <span>Essayez un identifiant de rame, une station, un incident ou une commande.</span></div>`;
    return;
  }
  if (selected >= rows.length) selected = rows.length - 1;
  if (selected < 0) selected = 0;
  ensureSelection();
  resultsNode.innerHTML = rows.map((row, index) => rowHtml(row, index)).join("");
  const active = resultsNode.querySelector(`[data-palette-index="${selected}"]`);
  if (active) active.scrollIntoView({ block: "nearest" });
}

function openOverlay() {
  if (!overlay) {
    overlay = document.createElement("div");
    overlay.id = "command-palette";
    overlay.className = "palette-overlay";
    overlay.hidden = true;
    overlay.innerHTML = `
      <div class="palette-panel" role="dialog" aria-modal="true" aria-label="Palette de commandes">
        <div class="palette-head">
          <div class="palette-title">PALETTE DE COMMANDES <span>PCC</span></div>
          <div class="palette-head-note">Recherche globale · rame, station, incident, équipement</div>
          <button class="palette-close" type="button" title="Fermer (Échap)">✕</button>
        </div>
        <div class="palette-search">
          <span class="palette-search-mark" aria-hidden="true">⌕</span>
          <input id="palette-input" type="search" autocomplete="off" spellcheck="false"
            placeholder="Rechercher une commande, une rame, une station…" aria-label="Rechercher">
          <span class="palette-kbd">ÉCHAP</span>
        </div>
        <div class="palette-results" id="palette-results"></div>
        <div class="palette-foot">
          <span><span class="palette-kbd">↑</span><span class="palette-kbd">↓</span> naviguer</span>
          <span><span class="palette-kbd">↵</span> ouvrir</span>
          <span class="palette-foot-layout">Disposition <strong id="palette-layout-name">Standard</strong></span>
          <span class="spacer"></span>
          <span class="palette-hint">Ctrl K</span>
        </div>
      </div>`;
    document.body.appendChild(overlay);
    input = overlay.querySelector("#palette-input");
    resultsNode = overlay.querySelector("#palette-results");
    footerLayout = overlay.querySelector("#palette-layout-name");
    overlay.addEventListener("mousedown", (event) => {
      if (event.target === overlay) closePalette();
    });
    overlay.querySelector(".palette-close").addEventListener("click", closePalette);
    input.addEventListener("input", () => {
      searchQuery = input.value;
      selected = 0;
      renderResults();
    });
    resultsNode.addEventListener("click", (event) => {
      const button = event.target.closest("[data-palette-index]");
      if (!button) return;
      selected = Number(button.dataset.paletteIndex);
      runSelected();
    });
    resultsNode.addEventListener("mousemove", (event) => {
      const button = event.target.closest("[data-palette-index]");
      if (!button || Number(button.dataset.paletteIndex) === selected) return;
      selected = Number(button.dataset.paletteIndex);
      resultsNode.querySelectorAll(".palette-item").forEach((node) => {
        node.classList.toggle("selected", Number(node.dataset.paletteIndex) === selected);
      });
    });
  }
  searchQuery = "";
  selected = 0;
  previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  installStatusBadge();
  updateLayoutLabels();
  overlay.hidden = false;
  document.body.classList.add("palette-open");
  input.value = "";
  renderResults();
  window.requestAnimationFrame(() => {
    input.focus();
    input.select();
  });
}

function handlePaletteKey(event) {
  if (!isPaletteOpen()) return;
  if (event.key === "Escape") {
    event.preventDefault();
    event.stopPropagation();
    closePalette();
    return;
  }
  if (event.key === "ArrowDown" || event.key === "ArrowUp") {
    event.preventDefault();
    event.stopPropagation();
    if (!rows.some((row) => row.kind)) return;
    const step = event.key === "ArrowDown" ? 1 : -1;
    for (let attempt = 1; attempt <= rows.length; attempt += 1) {
      let next = selected + step;
      if (next >= rows.length) next = 0;
      if (next < 0) next = rows.length - 1;
      if (rows[next]?.kind) {
        selected = next;
        break;
      }
    }
    resultsNode.querySelectorAll(".palette-item").forEach((node) => {
      node.classList.toggle("selected", Number(node.dataset.paletteIndex) === selected);
    });
    const active = resultsNode.querySelector(`[data-palette-index="${selected}"]`);
    if (active) active.scrollIntoView({ block: "nearest" });
  } else if (event.key === "Enter") {
    event.preventDefault();
    event.stopPropagation();
    runSelected();
  }
}

function runSelected() {
  const row = rows[selected];
  if (!row?.kind) return;
  const action = row.item?.run || row.run;
  if (typeof action !== "function") return;
  closePalette();
  try {
    const result = action();
    if (result && typeof result.catch === "function") result.catch(() => {});
  } catch (error) {
    console.error("[pcc] palette", error);
  }
}

/* ---------------------------------------------------------------------- API */
export function openPalette(store, ui, actions) {
  context = { store, ui, actions: actions || {} };
  openOverlay();
}

export function closePalette() {
  if (!overlay || overlay.hidden) return;
  overlay.hidden = true;
  document.body.classList.remove("palette-open");
  if (previousFocus && previousFocus.isConnected) previousFocus.focus();
  previousFocus = null;
}

export function isPaletteOpen() {
  return Boolean(overlay && !overlay.hidden);
}

/* Raccourci global. L'agent principal peut aussi appeler openPalette depuis
   son propre gestionnaire clavier ; le premier qui traite l'événement gagne. */
if (typeof document !== "undefined") {
  document.addEventListener("keydown", handlePaletteKey, true);
  document.addEventListener("keydown", (event) => {
    if ((event.ctrlKey || event.metaKey) && event.key.toLocaleLowerCase() === "k") {
      if (!context) return;
      event.preventDefault();
      event.stopPropagation();
      if (isPaletteOpen()) closePalette();
      else openPalette(context.store, context.ui, context.actions);
    }
  }, true);

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", applySavedLayout, { once: true });
  } else {
    applySavedLayout();
  }
}
