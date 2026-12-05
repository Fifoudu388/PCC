/* Fenêtres de détail et tableaux de bord. */

import {
  escapeHtml, fmtDelay, fmtNumber, simClockFrom, delayClass, severityTone,
} from "./format.js";
import { EQUIP_TYPES } from "./panels.js";
import { transport } from "./transport.js";
import { drawLineChart } from "./charts.js";

let overlay = null;
let current = null;
let savesState = { saves: [], reports: [] };
let lastRefresh = 0;

function createModal(opts) {
  closeModal();
  overlay = document.createElement("div");
  overlay.className = "modal-overlay";
  overlay.innerHTML = `
    <div class="modal ${opts.wide ? "wide" : ""} ${opts.narrow ? "narrow" : ""}" role="dialog" aria-modal="true">
      <div class="modal-head">
        <div>
          <div class="mh-title">${escapeHtml(opts.title || "")}</div>
          ${opts.subtitle ? `<div class="mh-sub">${escapeHtml(opts.subtitle)}</div>` : ""}
        </div>
        <div class="spacer"></div>
        ${opts.extraHead || ""}
        <button class="modal-close" title="Fermer (Échap)">✕</button>
      </div>
      <div class="modal-body"></div>
      ${opts.footer ? `<div class="modal-foot">${opts.footer}</div>` : ""}
    </div>`;
  document.getElementById("modal-root").appendChild(overlay);
  const modal = overlay.querySelector(".modal");
  const body = overlay.querySelector(".modal-body");
  overlay.addEventListener("mousedown", (event) => {
    if (event.target === overlay) closeModal();
  });
  overlay.querySelector(".modal-close").addEventListener("click", closeModal);
  return { overlay, modal, body };
}

export function closeModal() {
  if (overlay) overlay.remove();
  overlay = null;
  current = null;
}

export function isOpen() { return Boolean(overlay); }

export function closeDialog() { closeModal(); }

export function refreshDialogs(store, ui, now = performance.now()) {
  if (!current || !current.live || !current.render) return;
  if (now - lastRefresh < 650) return;
  lastRefresh = now;
  const scrollTop = current.body.scrollTop;
  if (!current.body.isConnected) return;
  current.body.innerHTML = current.render(store, ui);
  current.body.scrollTop = scrollTop;
  current.after?.(store, ui, current.body);
}

function setLive(render, after) {
  current.render = render;
  current.after = after;
  current.live = true;
}

/* ---------------------------------------------------------------- Rame */
export function openTrain(store, ui, id) {
  const m = createModal({ title: `Rame ${id}`, subtitle: "Fiche de supervision du matériel roulant", wide: true });
  current = { key: `train:${id}`, body: m.body, live: true, modal: m.modal };
  const render = (s, u) => trainHtml(s, u, id);
  m.body.innerHTML = render(store, ui);
  setLive(render);
}

function trainHtml(store, ui, id) {
  const train = store.train(id);
  if (!train) {
    return `<div class="empty-state"><strong>Rame indisponible</strong>Cette rame n'est plus supervisée.</div>`;
  }
  const start = store.startIso();
  const plan = (train.plan || []).slice(0, 14);
  const faultChip = (key, label) => {
    const state = train.tech?.[key] || "OK";
    const cls = state === "OK" ? "ok" : state === "ISOLATED" ? "warn" : "danger";
    return `<span class="pill ${cls}" style="height:17px;font-size:8.5px">${escapeHtml(label)} ${state}</span>`;
  };
  const actions = [];
  if (!["GARAGE", "MAINTENANCE", "WITHDRAWN"].includes(train.state)) {
    actions.push(`<button class="btn tiny" data-cmd="train_action" data-args='${JSON.stringify({ train: id, action: "hold", seconds: 60 })}'>RETARDER 60 s</button>`);
    actions.push(`<button class="btn tiny ghost" data-cmd="train_action" data-args='${JSON.stringify({ train: id, action: "hold", seconds: 180 })}'>RETARDER 3 MIN</button>`);
    if (train.hold_until) {
      actions.push(`<button class="btn tiny ok" data-cmd="train_action" data-args='${JSON.stringify({ train: id, action: "release" })}'>LEVER LE RETARDEMENT</button>`);
    }
    if (train.state === "IMMOBILIZED" || (train.faults || []).includes("traction")) {
      actions.push(`<button class="btn tiny warn" data-cmd="train_action" data-args='${JSON.stringify({ train: id, action: "restart_traction" })}'>TENTER UN REDÉMARRAGE</button>`);
    }
    if ((train.faults || []).includes("doors")) {
      actions.push(`<button class="btn tiny" data-cmd="train_action" data-args='${JSON.stringify({ train: id, action: "isolate_door" })}'>ISOLER LA PORTE</button>`);
    }
    if ((train.faults || []).includes("comms")) {
      actions.push(`<button class="btn tiny" data-cmd="train_action" data-args='${JSON.stringify({ train: id, action: "reset_comms" })}'>RÉINITIALISER LA LIAISON</button>`);
    }
    actions.push(`<button class="btn tiny danger" data-cmd="train_action" data-args='${JSON.stringify({ train: id, action: "withdraw" })}'>RETIRER DU SERVICE</button>`);
  } else {
    actions.push(`<button class="btn tiny ok" data-cmd="insert_reserve" data-args='${JSON.stringify({ train: id })}'>METTRE EN SERVICE</button>`);
  }

  const planRows = plan.map((stop) => {
    const station = store.station(stop.station);
    return `<div class="plan-row">
      <span class="st">${escapeHtml(station?.name || stop.station)}</span>
      <span class="tm">${stop.arr != null ? simClockFrom(start, stop.arr) : "—"}</span>
      <span class="tm">${stop.dep != null ? simClockFrom(start, stop.dep) : "—"}</span>
      <span class="tm">${stop.idx === train.next_idx ? "→" : ""}</span>
    </div>`;
  }).join("") || `<div class="reg-note">Aucun horaire actif (rame hors service).</div>`;

  const history = (train.history || []).slice(-10).reverse().map((h) =>
    `<div class="history-item ${h.kind || ""}"><span class="ht">${simClockFrom(start, h.t)}</span><span class="hx">${escapeHtml(h.text)}</span></div>`
  ).join("") || `<div class="reg-note">Aucun événement enregistré.</div>`;

  return `
    <div class="detail-grid">
      <div>
        <div class="detail-section">
          <h4>Synthèse d'exploitation</h4>
          <div class="detail-rows">
            <div class="detail-row"><span class="dl">État de circulation</span><span class="dv text">${escapeHtml(train.state_label)}</span></div>
            <div class="detail-row"><span class="dl">Mission commerciale</span><span class="dv">${escapeHtml(train.mission || "—")} · ${escapeHtml(train.destination || "—")}</span></div>
            <div class="detail-row"><span class="dl">Sens</span><span class="dv text">${train.dir === 1 ? "Voie 1 — direction nord" : "Voie 2 — direction sud"}</span></div>
            <div class="detail-row"><span class="dl">Position kilométrique</span><span class="dv">${fmtNumber(train.phys, 2)} km</span></div>
            <div class="detail-row"><span class="dl">Vitesse</span><span class="dv">${Math.round(train.speed)} km/h</span></div>
            <div class="detail-row"><span class="dl">Prochaine station</span><span class="dv text">${escapeHtml(train.next_station?.name || "—")}</span></div>
            <div class="detail-row"><span class="dl">Station précédente</span><span class="dv text">${escapeHtml(train.prev_station?.name || "—")}</span></div>
            <div class="detail-row"><span class="dl">Retard</span><span class="dv ${delayClass(train.delay)}">${fmtDelay(train.delay)}</span></div>
            <div class="detail-row"><span class="dl">Départ théorique</span><span class="dv">${train.planned_departure != null ? simClockFrom(start, train.planned_departure) : "—"}</span></div>
            <div class="detail-row"><span class="dl">Départ réel</span><span class="dv">${train.actual_departure != null ? simClockFrom(start, train.actual_departure) : "—"}</span></div>
            <div class="detail-row"><span class="dl">Charge estimée</span><span class="dv">${Math.round((train.load || 0) * 100)} % · ${train.passengers} voyageurs</span></div>
            <div class="detail-row"><span class="dl">Retardement PCC</span><span class="dv">${train.hold_until ? "ACTIF" : "aucun"}</span></div>
          </div>
          <div class="detail-actions">${actions.join("")}</div>
        </div>
        <div class="detail-section" style="margin-top:10px">
          <h4>Horaires de la mission en cours</h4>
          <div class="plan-list">
            <div class="plan-row" style="color:var(--text-3);font-size:8.5px;text-transform:uppercase;letter-spacing:.06em">
              <span>Station</span><span class="tm">ARR</span><span class="tm">DÉP</span><span class="tm"></span>
            </div>
            ${planRows}
          </div>
        </div>
      </div>
      <div>
        <div class="detail-section">
          <h4>État technique</h4>
          <div class="detail-rows">
            <div class="detail-row"><span class="dl">Traction</span><span class="dv text">${faultChip("traction", "TRACTION")}</span></div>
            <div class="detail-row"><span class="dl">Portes</span><span class="dv text">${faultChip("doors", "PORTES")}</span></div>
            <div class="detail-row"><span class="dl">Communication</span><span class="dv text">${faultChip("comms", "LIAISON")}</span></div>
            <div class="detail-row"><span class="dl">Freinage</span><span class="dv text">${faultChip("braking", "FREIN")}</span></div>
            <div class="detail-row"><span class="dl">Climatisation</span><span class="dv text">${faultChip("hvac", "CVC")}</span></div>
            <div class="detail-row"><span class="dl">Facteur de vitesse</span><span class="dv">${Math.round((train.speed_factor || 1) * 100)} %</span></div>
            <div class="detail-row"><span class="dl">Odomètre</span><span class="dv">${fmtNumber(train.odometer, 1)} km</span></div>
            <div class="detail-row"><span class="dl">Dessertes effectuées</span><span class="dv">${train.trips}</span></div>
            <div class="detail-row"><span class="dl">Voyageurs transportés</span><span class="dv">${fmtNumber(train.passengers_carried)}</span></div>
            <div class="detail-row"><span class="dl">Emplacement dépôt</span><span class="dv">${escapeHtml(train.yard_slot || "—")}</span></div>
          </div>
        </div>
        <div class="detail-section" style="margin-top:10px">
          <h4>Historique de la rame</h4>
          <div class="history-list">${history}</div>
        </div>
      </div>
    </div>`;
}

/* -------------------------------------------------------------- Station */
export function openStation(store, ui, id) {
  const m = createModal({ title: "Station", subtitle: "Supervision des quais et des équipements", wide: true });
  current = { key: `station:${id}`, body: m.body, live: true, modal: m.modal };
  const render = (s, u) => stationHtml(s, u, id);
  m.body.innerHTML = render(store, ui);
  setLive(render);
}

function stationHtml(store, ui, id) {
  const station = store.station(id);
  if (!station) return `<div class="empty-state"><strong>Station introuvable</strong></div>`;
  const defects = station.equipment.filter((e) => e.state !== "OK");
  const trains = store.trains.filter((t) => (t.next_station?.id === id || t.prev_station?.id === id) && !["GARAGE", "MAINTENANCE"].includes(t.state));
  const incidents = store.incidents.filter((i) => i.station === id && !["RÉSOLU", "CLÔTURÉ"].includes(i.state));
  const equipmentRows = station.equipment.map((eq) => `<tr>
    <td class="mono">${escapeHtml(eq.id)}</td>
    <td>${escapeHtml(EQUIP_TYPES[eq.type] || eq.type)}</td>
    <td><span class="state-chip ${eq.state}">${eq.state}</span></td>
    <td>${eq.state !== "OK" ? `<button class="btn tiny" data-cmd="equipment_action" data-args='${JSON.stringify({ equipment: eq.id, action: "dispatch" })}'>INTERVENIR</button>` : ""}</td>
  </tr>`).join("");

  return `
    <div class="detail-grid">
      <div>
        <div class="detail-section">
          <h4>État de la station</h4>
          <div class="detail-rows">
            <div class="detail-row"><span class="dl">Code</span><span class="dv">${escapeHtml(station.code)}</span></div>
            <div class="detail-row"><span class="dl">Position</span><span class="dv">${fmtNumber(station.km, 2)} km · ${escapeHtml(station.kind)}</span></div>
            <div class="detail-row"><span class="dl">Affluence</span><span class="dv ${station.crowd > 85 ? "tone-danger" : station.crowd > 65 ? "tone-warn" : "tone-ok"}">${Math.round(station.crowd)} %</span></div>
            <div class="detail-row"><span class="dl">Allongement d'arrêt</span><span class="dv">+${fmtNumber(station.dwell_penalty, 1)} s</span></div>
            <div class="detail-row"><span class="dl">Arrêt théorique</span><span class="dv">${station.dwell} s</span></div>
            <div class="detail-row"><span class="dl">Accès</span><span class="dv">${escapeHtml(station.access)}</span></div>
            <div class="detail-row"><span class="dl">Équipements en défaut</span><span class="dv ${defects.length ? "tone-danger" : "tone-ok"}">${defects.length} / ${station.equipment.length}</span></div>
            <div class="detail-row"><span class="dl">Rames à proximité</span><span class="dv">${trains.length}</span></div>
          </div>
          <div class="detail-actions">
            <button class="btn tiny ok" data-cmd="station_access" data-args='${JSON.stringify({ station: id, state: "OPEN" })}'>ACCÈS OUVERT</button>
            <button class="btn tiny warn" data-cmd="station_access" data-args='${JSON.stringify({ station: id, state: "RESTRICTED" })}'>ACCÈS RESTREINT</button>
            <button class="btn tiny danger" data-cmd="station_access" data-args='${JSON.stringify({ station: id, state: "CLOSED" })}'>FERMER LA STATION</button>
          </div>
        </div>
        <div class="detail-section" style="margin-top:10px">
          <h4>Rames à proximité</h4>
          <div class="history-list">${trains.length ? trains.map((t) => `
            <div class="history-item"><span class="ht">${t.id}</span>
              <span class="hx">${escapeHtml(t.state_label)} · ${escapeHtml(t.mission)} · retard ${fmtDelay(t.delay)}</span>
              <span class="spacer"></span>
              <button class="btn tiny ghost" data-open="train:${t.id}">FICHE</button>
            </div>`).join("") : `<div class="reg-note">Aucune rame à quai ou en approche.</div>`}
          </div>
        </div>
        <div class="detail-section" style="margin-top:10px">
          <h4>Incidents en cours</h4>
          <div class="history-list">${incidents.length ? incidents.map((inc) => `
            <div class="history-item"><span class="ht">${escapeHtml(inc.id)}</span>
              <span class="hx">${escapeHtml(inc.title)} — ${escapeHtml(inc.state)}</span>
              <span class="spacer"></span>
              <button class="btn tiny ghost" data-open="incident:${inc.id}">TRAITER</button>
            </div>`).join("") : `<div class="reg-note">Aucun incident actif sur la station.</div>`}
          </div>
        </div>
      </div>
      <div>
        <div class="detail-section">
          <h4>Équipements supervisés</h4>
          <table class="tbl compact" style="margin-top:2px">
            <thead><tr><th>ID</th><th>Type</th><th>État</th><th></th></tr></thead>
            <tbody>${equipmentRows}</tbody>
          </table>
        </div>
        <div class="detail-section" style="margin-top:10px">
          <h4>Communications liées</h4>
          <div class="history-list">${
            store.comms.filter((msg) => msg.source === station.name).slice(0, 6).map((msg) => `
              <div class="history-item"><span class="ht">${escapeHtml(msg.clock)}</span>
                <span class="hx">${escapeHtml(msg.text)}</span></div>`).join("")
            || `<div class="reg-note">Aucune communication récente.</div>`}
          </div>
        </div>
      </div>
    </div>`;
}

/* ------------------------------------------------------------ Équipement */
export function openEquipment(store, ui, id) {
  const m = createModal({ title: "Équipement", subtitle: "Fiche technique et historique", wide: true });
  current = { key: `equipment:${id}`, body: m.body, live: true, modal: m.modal };
  const render = (s) => equipmentHtml(s, id);
  m.body.innerHTML = render(store);
  setLive(render);
}

function equipmentHtml(store, id) {
  const eq = store.equipment(id);
  if (!eq) return `<div class="empty-state"><strong>Équipement introuvable</strong></div>`;
  const station = eq.station_id ? store.station(eq.station_id) : null;
  const incidents = store.incidents.filter((i) => i.equipment === id || i.switch === id.replace(/^EQ-/, ""));
  const isSwitch = eq.type === "switch";
  return `
    <div class="detail-grid">
      <div>
        <div class="detail-section">
          <h4>Identification</h4>
          <div class="detail-rows">
            <div class="detail-row"><span class="dl">Identifiant</span><span class="dv">${escapeHtml(eq.id)}</span></div>
            <div class="detail-row"><span class="dl">Désignation</span><span class="dv text">${escapeHtml(eq.label)}</span></div>
            <div class="detail-row"><span class="dl">Type</span><span class="dv text">${escapeHtml(EQUIP_TYPES[eq.type] || eq.type)}</span></div>
            <div class="detail-row"><span class="dl">Station</span><span class="dv text">${escapeHtml(station?.name || "—")}</span></div>
            <div class="detail-row"><span class="dl">État</span><span class="dv"><span class="state-chip ${eq.state}">${eq.state}</span></span></div>
            <div class="detail-row"><span class="dl">Position</span><span class="dv">${station ? fmtNumber(station.km, 2) + " km" : "—"}</span></div>
          </div>
          <div class="detail-actions">
            ${eq.state !== "OK"
              ? `<button class="btn tiny warn" data-cmd="equipment_action" data-args='${JSON.stringify({ equipment: eq.id, action: "dispatch" })}'>ENGAGER UNE INTERVENTION</button>
                 <button class="btn tiny ok" data-cmd="equipment_action" data-args='${JSON.stringify({ equipment: eq.id, action: "reset" })}'>RÉARMER</button>`
              : `<span class="dim" style="font-size:9.5px">Équipement disponible — aucun défaut signalé.</span>`}
          </div>
        </div>
      </div>
      <div>
        <div class="detail-section">
          <h4>Incidents liés</h4>
          <div class="history-list">${incidents.length ? incidents.map((inc) => `
            <div class="history-item ${inc.severity === "CRITIQUE" ? "error" : ""}">
              <span class="ht">${escapeHtml(inc.id)}</span>
              <span class="hx">${escapeHtml(inc.title)} · ${escapeHtml(inc.state)}</span>
              <span class="spacer"></span>
              <button class="btn tiny ghost" data-open="incident:${inc.id}">VOIR</button>
            </div>`).join("") : `<div class="reg-note">Aucun incident rattaché à cet équipement.</div>`}
          </div>
        </div>
        <div class="detail-section" style="margin-top:10px">
          <h4>Informations de supervision</h4>
          <div class="detail-rows">
            <div class="detail-row"><span class="dl">Surveillance</span><span class="dv">${isSwitch ? "Commande centralisée" : "Supervision permanente"}</span></div>
            <div class="detail-row"><span class="dl">Dernier défaut</span><span class="dv">${eq.state !== "OK" ? "en cours" : "aucun"}</span></div>
            <div class="detail-row"><span class="dl">Impact exploitation</span><span class="dv">${eq.state !== "OK" ? (eq.type === "psd" ? "arrêts prolongés" : eq.type === "switch" ? "retournements allongés" : "affluence et information") : "aucun"}</span></div>
          </div>
        </div>
      </div>
    </div>`;
}

/* -------------------------------------------------------------- Incident */
export function openIncident(store, ui, id) {
  const m = createModal({ title: id, subtitle: "Traitement d'un incident d'exploitation", wide: true });
  current = { key: `incident:${id}`, body: m.body, live: true, modal: m.modal };
  const render = (s) => incidentHtml(s, id);
  m.body.innerHTML = render(store);
  setLive(render);
}

function incidentHtml(store, id) {
  const inc = store.incident(id);
  if (!inc) return `<div class="empty-state"><strong>Incident introuvable</strong>La chronologie peut avoir été purgée.</div>`;
  const closed = ["RÉSOLU", "CLÔTURÉ"].includes(inc.state);
  const actions = (inc.actions || []).map((act) =>
    `<button class="btn tiny" data-cmd="incident_action" data-args='${JSON.stringify({ incident: id, action: act.id })}'
       title="${escapeHtml(act.hint || "")}">${escapeHtml(act.label.toUpperCase())}</button>`).join("");
  const log = (inc.log || []).slice(-10).map((entry) =>
    `<div class="history-item"><span class="ht">${escapeHtml(entry.clock)}</span><span class="hx">${escapeHtml(entry.text)}</span></div>`).join("");
  return `
    <div class="detail-grid">
      <div>
        <div class="detail-section">
          <h4>Situation</h4>
          <div class="detail-rows">
            <div class="detail-row"><span class="dl">Gravité</span><span class="dv text"><span class="pill ${severityTone(inc.severity)}" style="height:17px">${escapeHtml(inc.severity)}</span></span></div>
            <div class="detail-row"><span class="dl">État</span><span class="dv text">${escapeHtml(inc.state)}</span></div>
            <div class="detail-row"><span class="dl">Catégorie</span><span class="dv text">${escapeHtml(inc.category)}</span></div>
            <div class="detail-row"><span class="dl">Origine</span><span class="dv text">${escapeHtml(inc.origin)}</span></div>
            <div class="detail-row"><span class="dl">Ouverture</span><span class="dv">${escapeHtml(inc.created)}</span></div>
            <div class="detail-row"><span class="dl">Dernière action</span><span class="dv">${escapeHtml(inc.updated)}</span></div>
          </div>
          <div class="detail-rows">
            <div class="detail-row" style="display:block;border:none;padding-top:4px">
              <span class="dl" style="display:block;margin-bottom:4px">Description</span>
              <span class="dv text" style="display:block;text-align:left;line-height:1.5">${escapeHtml(inc.description)}</span>
            </div>
            <div class="detail-row" style="display:block;border:none">
              <span class="dl" style="display:block;margin-bottom:4px">Impact sur l'exploitation</span>
              <span class="dv text" style="display:block;text-align:left;line-height:1.5;color:var(--warn)">${escapeHtml(inc.impact)}</span>
            </div>
          </div>
          ${closed ? `<div class="detail-actions"><span class="pill ok">INCIDENT CLÔTURÉ</span>
            <span class="dim" style="font-size:9.5px">${escapeHtml(inc.resolution || "")}</span></div>`
            : `<div class="detail-actions">${actions}</div>`}
        </div>
        ${inc.pedagogic ? `<div class="detail-section" style="margin-top:10px"><h4>Conseil de formation</h4><div class="detail-rows"><div class="reg-note">${escapeHtml(inc.pedagogic)}</div></div></div>` : ""}
      </div>
      <div>
        <div class="detail-section">
          <h4>Chronologie du traitement</h4>
          <div class="history-list">${log || `<div class="reg-note">Aucune action enregistrée.</div>`}</div>
        </div>
        <div class="detail-section" style="margin-top:10px">
          <h4>Actions engagées</h4>
          <div class="history-list">${(inc.taken || []).length ? inc.taken.map((act) =>
            `<div class="history-item"><span class="ht">${escapeHtml(act.clock)}</span><span class="hx">${escapeHtml(act.label || act.action)}</span></div>`).join("")
            : `<div class="reg-note">Aucune décision PCC pour l'instant.</div>`}</div>
        </div>
        ${inc.train ? `<div class="detail-section" style="margin-top:10px"><h4>Rame concernée</h4>
          <div class="detail-actions"><button class="btn tiny" data-open="train:${inc.train}">OUVRIR LA FICHE ${escapeHtml(inc.train)}</button></div></div>` : ""}
      </div>
    </div>`;
}

/* ------------------------------------------------------------ Tableau de bord */
export function openDashboard(store, ui) {
  const m = createModal({ title: "Tableau de bord d'exploitation", subtitle: "Indicateurs de régularité et de disponibilité", wide: true });
  current = { key: "dashboard", body: m.body, live: true, modal: m.modal };
  const render = (s, u) => dashboardHtml(s);
  m.body.innerHTML = render(store);
  setLive(render, (s) => drawDashboardCharts(s));
  drawDashboardCharts(store);
}

function dashboardHtml(store) {
  const kpi = store.kpi;
  const punct = kpi.punctuality ?? 100;
  const reg = kpi.regularity ?? 100;
  const tone = (v, a = 90, b = 70) => (v >= a ? "ok" : v >= b ? "warn" : "danger");
  const card = (label, value, note, cls = "") => `<div class="dash-kpi">
    <div class="dk-label">${label}</div>
    <div class="dk-value ${cls}">${value}</div>
    <div class="dk-note">${note}</div>
  </div>`;
  return `
    <div class="dash-kpis">
      ${card("Rames en ligne", `${kpi.in_service ?? 0}`, `${kpi.fleet ?? 0} rames au parc`, "")}
      ${card("Rames immobilisées", `${kpi.immobilized ?? 0}`, "hors service ou en atelier", kpi.immobilized ? "warn" : "")}
      ${card("Retard moyen", `${kpi.avg_delay > 0 ? "+" : ""}${Math.round(kpi.avg_delay ?? 0)} s`, `${kpi.late ?? 0} rame(s) au-delà de 60 s`, kpi.avg_delay > 180 ? "danger" : kpi.avg_delay > 60 ? "warn" : "ok")}
      ${card("Ponctualité", `${fmtNumber(punct, 1)} %`, "arrivées à ±60 s", tone(punct, 95, 85).replace("warn", "warn"))}
      ${card("Régularité", `${fmtNumber(reg, 1)} %`, `intervalle cible ${kpi.target_headway ?? "—"} s`, tone(reg, 85, 65))}
      ${card("Intervalle moyen", `${Math.round(kpi.headway ?? 0)} s`, `${kpi.trains_required ?? "—"} rames nécessaires`, "")}
      ${card("Incidents ouverts", `${kpi.incidents ?? 0}`, `${kpi.critical_incidents ?? 0} critique(s)`, kpi.critical_incidents ? "danger" : "")}
      ${card("Disponibilité", `${fmtNumber(kpi.equipment_availability ?? 100, 1)} %`, "installations supervisées", (kpi.equipment_availability ?? 100) < 96 ? "warn" : "ok")}
      ${card("Alarmes actives", `${kpi.alarms ?? 0}`, "acquittement PCC requis", kpi.alarms > 5 ? "warn" : "")}
      ${card("Kilométrage", `${fmtNumber(kpi.km ?? 0, 1)} km`, "parcours cumulé du parc", "")}
      ${card("Voyageurs à bord", `${fmtNumber(kpi.passengers ?? 0)}`, "estimation temps réel", "")}
      ${card("État de la ligne", `${escapeHtml(kpi.overall_label || "—")}`, `cycle ${Math.round((kpi.cycle_time ?? 0) / 60)} min`, kpi.overall === "NORMAL" ? "ok" : kpi.overall === "DEGRADE" ? "warn" : "danger")}
    </div>
    <div class="dash-charts">
      <div class="chart-box"><h4>Ponctualité (%)</h4><canvas id="chart-punct"></canvas></div>
      <div class="chart-box"><h4>Régularité (%)</h4><canvas id="chart-reg"></canvas></div>
      <div class="chart-box"><h4>Retard moyen (s)</h4><canvas id="chart-delay"></canvas></div>
      <div class="chart-box"><h4>Intervalle moyen (s)</h4><canvas id="chart-headway"></canvas></div>
    </div>
    <div class="dash-table">
      <div class="detail-section">
        <h4>Derniers incidents</h4>
        <table class="tbl compact"><thead><tr><th>ID</th><th>Heure</th><th>Gravité</th><th>Incident</th><th>État</th></tr></thead>
        <tbody>${store.incidents.slice(0, 8).map((inc) => `<tr>
          <td class="mono">${escapeHtml(inc.id)}</td><td class="mono">${escapeHtml(inc.created)}</td>
          <td><span class="pill ${severityTone(inc.severity)}" style="height:15px;font-size:8px">${escapeHtml(inc.severity)}</span></td>
          <td>${escapeHtml(inc.title)}</td><td>${escapeHtml(inc.state)}</td></tr>`).join("")
          || `<tr><td colspan="5" class="dim">Aucun incident enregistré.</td></tr>`}</tbody></table>
      </div>
    </div>`;
}

function drawDashboardCharts(store) {
  const history = store.history || [];
  const labels = history.map((h) => h.clock);
  const opts = (key, color, unit = "", yMin = 0, yMax) => ({
    values: history.map((h) => h[key]),
    labels, color, unit, yMin, yMax,
  });
  drawLineChart(document.getElementById("chart-punct"), opts("punctuality", "#3ec08c", "", 0, 100));
  drawLineChart(document.getElementById("chart-reg"), opts("regularity", "#55c0dd", "", 0, 100));
  drawLineChart(document.getElementById("chart-delay"), opts("delay", "#e3a93e", "", 0));
  drawLineChart(document.getElementById("chart-headway"), opts("headway", "#5d9fd6", "", 0));
}

/* ------------------------------------------------------------- Session */
export function openSession(store, ui) {
  const modes = store.hello?.modes ?? [];
  const config = store.config || {};
  const m = createModal({
    title: "Nouvelle session d'exploitation",
    subtitle: "Choix du mode et des paramètres de la ligne",
    wide: true,
  });
  current = { key: "session", body: m.body, live: false, modal: m.modal };
  m.body.innerHTML = `
    <div class="mode-grid">
      ${modes.map((mode) => `<button class="mode-card ${mode.id === (config.mode || "free") ? "active" : ""}" data-mode="${mode.id}">
        <div class="mc-title">${escapeHtml(mode.label)}</div>
        <div class="mc-desc">${escapeHtml(mode.description)}</div>
      </button>`).join("")}
    </div>
    <div class="detail-section" style="margin-top:12px">
      <h4>Paramètres de la session</h4>
      <div class="detail-rows" style="padding:10px">
        <div class="row-fields three">
          <div class="field"><label>Nom de la session</label><input class="input" id="sess-name" value="Ligne H — ${escapeHtml(new Date().toLocaleDateString("fr-FR"))}"></div>
          <div class="field"><label>Nombre de stations</label>
            <select class="select" id="sess-stations">${[20, 21, 22, 23, 24, 25].map((n) => `<option ${n === (config.station_count || 22) ? "selected" : ""}>${n}</option>`).join("")}</select></div>
          <div class="field"><label>Rames au parc</label><input class="input" id="sess-fleet" type="number" min="15" max="28" value="${config.fleet_size || 24}"></div>
          <div class="field"><label>Rames en service</label><input class="input" id="sess-service" type="number" min="8" max="28" value="${config.in_service || 22}"></div>
          <div class="field"><label>Intervalle cible (s)</label><input class="input" id="sess-headway" type="number" min="90" max="600" step="5" value="${config.headway || 170}"></div>
          <div class="field"><label>Affluence</label><select class="select" id="sess-crowd">
            <option value="low" ${config.crowd_profile === "low" ? "selected" : ""}>Faible</option>
            <option value="normal" ${config.crowd_profile === "normal" ? "selected" : ""}>Normale</option>
            <option value="high" ${config.crowd_profile === "high" ? "selected" : ""}>Forte</option>
          </select></div>
          <div class="field"><label>Fréquence des incidents</label><select class="select" id="sess-incidents">
            <option value="0.5">Très faible</option>
            <option value="0.8">Faible</option>
            <option value="0.9">Modérée</option>
            <option value="1" ${config.incident_rate == 1 ? "selected" : ""}>Normale</option>
            <option value="1.1">Soutenue</option>
            <option value="1.2">Élevée</option>
            <option value="1.6">Très élevée</option>
            <option value="2.4">Intensive</option>
          </select></div>
          <div class="field"><label>Difficulté</label><select class="select" id="sess-difficulty">
            <option value="facile" ${config.difficulty === "facile" ? "selected" : ""}>Facile</option>
            <option value="standard" ${(config.difficulty || "standard") === "standard" ? "selected" : ""}>Standard</option>
            <option value="exigeant" ${config.difficulty === "exigeant" ? "selected" : ""}>Exigeant</option>
          </select></div>
          <div class="field"><label>Début de service</label><input class="input" id="sess-start" type="time" value="${config.day_start || "05:30"}"></div>
        </div>
        <div class="reg-note" id="sess-note" style="margin-top:8px">La session démarre immédiatement. Une sauvegarde automatique est réalisée pendant l'exploitation.</div>
        <div style="display:flex;gap:8px;margin-top:12px">
          <button class="btn primary" id="sess-start-btn">PRENDRE LE SERVICE</button>
          <button class="btn ghost" id="sess-cancel">ANNULER</button>
        </div>
      </div>
    </div>`;

  let selectedMode = config.mode || "free";
  const fieldMap = {
    station_count: "#sess-stations", fleet_size: "#sess-fleet", in_service: "#sess-service",
    headway: "#sess-headway", crowd_profile: "#sess-crowd", incident_rate: "#sess-incidents",
    difficulty: "#sess-difficulty", day_start: "#sess-start",
  };
  const applyPreset = (modeId) => {
    const preset = store.hello?.presets?.[modeId];
    if (!preset) return;
    for (const [key, selector] of Object.entries(fieldMap)) {
      const input = m.body.querySelector(selector);
      if (input && preset[key] != null) input.value = preset[key];
    }
  };
  m.body.querySelectorAll(".mode-card").forEach((card) => {
    card.addEventListener("click", () => {
      m.body.querySelectorAll(".mode-card").forEach((c) => c.classList.remove("active"));
      card.classList.add("active");
      selectedMode = card.dataset.mode;
      applyPreset(selectedMode);
    });
  });
  m.body.querySelector("#sess-cancel").addEventListener("click", closeModal);
  m.body.querySelector("#sess-start-btn").addEventListener("click", async () => {
    const inService = Number(m.body.querySelector("#sess-service").value);
    const fleet = Number(m.body.querySelector("#sess-fleet").value);
    const options = {
      station_count: Number(m.body.querySelector("#sess-stations").value),
      fleet_size: Math.max(fleet, inService),
      in_service: Math.min(inService, Math.max(fleet, inService)),
      headway: Number(m.body.querySelector("#sess-headway").value),
      crowd_profile: m.body.querySelector("#sess-crowd").value,
      incident_rate: Number(m.body.querySelector("#sess-incidents").value) || 1,
      difficulty: m.body.querySelector("#sess-difficulty").value,
      day_start: m.body.querySelector("#sess-start").value || "05:30",
    };
    const name = m.body.querySelector("#sess-name").value.trim();
    const btn = m.body.querySelector("#sess-start-btn");
    btn.disabled = true;
    btn.textContent = "DÉMARRAGE…";
    const res = await transport.command("new_session", { mode: selectedMode, options, name });
    btn.disabled = false;
    btn.textContent = "PRENDRE LE SERVICE";
    if (!res.ok) {
      window.dispatchEvent(new CustomEvent("pcc-toast", { detail: { tone: "danger", title: "Session non démarrée", text: res.error } }));
      return;
    }
    closeModal();
    window.dispatchEvent(new CustomEvent("pcc-toast", { detail: { tone: "ok", title: "Prise de service", text: `${name} — ${res.mode_label || selectedMode}` } }));
  });
}

/* ------------------------------------------------------------ Sauvegardes */
export function openSaves(store, ui) {
  const m = createModal({ title: "Sauvegardes et bilans", subtitle: "Parties locales enregistrées sur ce poste", wide: true });
  current = { key: "saves", body: m.body, live: false, modal: m.modal };

  const paint = () => {
    m.body.innerHTML = `
      <div class="detail-section">
        <h4>Sauvegarder la partie en cours</h4>
        <div class="detail-rows" style="padding:10px">
          <div class="reg-inline">
            <input class="input" id="save-name" placeholder="Nom de la sauvegarde" style="flex:1" value="Ligne H — ${escapeHtml(store.sim?.date || "")} ${escapeHtml(store.sim?.clock || "")}">
            <button class="btn primary" id="save-btn">SAUVEGARDER</button>
          </div>
          <div class="reg-note">La sauvegarde automatique est actualisée pendant l'exploitation. Les données restent sur ce poste (SQLite).</div>
        </div>
      </div>
      <div class="detail-section" style="margin-top:10px">
        <h4>Parties enregistrées</h4>
        ${savesState.saves.length ? savesState.saves.map((save) => `
          <div class="save-row">
            <div>
              <div class="sv-name">${escapeHtml(save.name)} ${save.autosave ? `<span class="pill muted" style="height:14px;font-size:8px">AUTO</span>` : ""}</div>
              <div class="sv-meta">${escapeHtml(save.mode)} · jour ${save.day} · ${escapeHtml(save.clock || "—")} · ${escapeHtml(save.updated_at)}</div>
            </div>
            <div class="dim" style="font-size:9px">${escapeHtml(save.clock || "")}</div>
            <div class="dim" style="font-size:9px">${save.autosave ? "auto" : "manuelle"}</div>
            <div class="sv-actions">
              <button class="btn tiny" data-load="${save.id}">CHARGER</button>
              <button class="btn tiny ghost" data-delete="${save.id}">✕</button>
            </div>
          </div>`).join("") : `<div class="empty-state"><strong>Aucune sauvegarde</strong>Enregistrez la partie en cours pour la reprendre plus tard.</div>`}
      </div>
      <div class="detail-section" style="margin-top:10px">
        <h4>Bilans de journée enregistrés</h4>
        ${savesState.reports?.length ? savesState.reports.map((rep, index) => `
          <div class="save-row" style="grid-template-columns:1fr 110px 90px 80px">
            <div><div class="sv-name">Bilan jour ${rep.day} — ${escapeHtml(rep.session_name || "")}</div>
              <div class="sv-meta">${escapeHtml(rep.created_at)} · ponctualité ${fmtNumber(rep.report?.punctuality, 1)} %</div></div>
            <div class="dim" style="font-size:9px">${escapeHtml(rep.report?.grade || "—")}</div>
            <div class="dim" style="font-size:9px">${rep.report?.incidents ?? 0} incident(s)</div>
            <div class="sv-actions"><button class="btn tiny" data-report="${index}">CONSULTER</button></div>
          </div>`).join("") : `<div class="empty-state"><strong>Aucun bilan</strong>Les bilans sont générés en fin de journée d'exploitation.</div>`}
      </div>`;

    m.body.querySelector("#save-btn").addEventListener("click", async () => {
      const name = m.body.querySelector("#save-name").value.trim() || "Partie PCC";
      const btn = m.body.querySelector("#save-btn");
      btn.disabled = true;
      const res = await transport.command("save_game", { name });
      btn.disabled = false;
      if (res.ok) {
        savesState.saves = res.saves || savesState.saves;
        paint();
        window.dispatchEvent(new CustomEvent("pcc-toast", { detail: { tone: "ok", title: "Partie sauvegardée", text: name } }));
      } else {
        window.dispatchEvent(new CustomEvent("pcc-toast", { detail: { tone: "danger", title: "Sauvegarde impossible", text: res.error } }));
      }
    });

    m.body.querySelectorAll("[data-load]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        btn.disabled = true;
        const res = await transport.command("load_game", { id: Number(btn.dataset.load), paused: false });
        btn.disabled = false;
        if (res.ok) {
          closeModal();
          window.dispatchEvent(new CustomEvent("pcc-toast", { detail: { tone: "ok", title: "Partie chargée", text: res.session?.name || "" } }));
        } else {
          window.dispatchEvent(new CustomEvent("pcc-toast", { detail: { tone: "danger", title: "Chargement impossible", text: res.error } }));
        }
      });
    });
    m.body.querySelectorAll("[data-delete]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const res = await transport.command("delete_save", { id: Number(btn.dataset.delete) });
        if (res.ok) {
          savesState.saves = res.saves || [];
          paint();
        }
      });
    });
    m.body.querySelectorAll("[data-report]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const rep = savesState.reports[Number(btn.dataset.report)];
        if (rep) openReport(rep.report);
      });
    });
  };

  paint();
  transport.command("list_saves").then((res) => {
    if (res.ok) {
      savesState.saves = res.saves || [];
      savesState.reports = res.reports || [];
      paint();
    }
  });
}

/* ----------------------------------------------------------------- Bilan */
export function openReport(report) {
  if (!report) return;
  const m = createModal({ title: `Bilan d'exploitation — jour ${report.day ?? ""}`, subtitle: "Rapport de fin de journée", wide: true });
  current = { key: "report", body: m.body, live: false, modal: m.modal };
  const row = (label, value) => `<div class="detail-row"><span class="dl">${label}</span><span class="dv">${value}</span></div>`;
  m.body.innerHTML = `
    <div class="report-summary">
      <div class="report-header">
        <div class="rh-label">Note d'exploitation</div>
        <div class="report-grade">${escapeHtml(report.grade || "—")}</div>
        <div class="rh-day">${escapeHtml(report.date || "")}<br>${escapeHtml(report.start || "")} → ${escapeHtml(report.end || "")}</div>
      </div>
      <div class="detail-section">
        <h4>Indicateurs de la journée</h4>
        <div class="detail-rows">
          ${row("Ponctualité", `${fmtNumber(report.punctuality, 1)} %`)}
          ${row("Régularité", `${fmtNumber(report.regularity, 1)} %`)}
          ${row("Retard moyen", `${fmtNumber(report.avg_delay, 0)} s`)}
          ${row("Retard maximal", `${fmtNumber(report.max_delay, 0)} s`)}
          ${row("Intervalle moyen", `${fmtNumber(report.avg_headway, 0)} s`)}
          ${row("Rames en service", `${report.in_service} / ${report.fleet}`)}
          ${row("Kilométrage parcouru", `${fmtNumber(report.km, 1)} km`)}
          ${row("Voyageurs transportés", fmtNumber(report.passengers))}
          ${row("Incidents", `${report.incidents} (${report.incidents_resolved} traités)`)}
          ${row("Disponibilité installations", `${fmtNumber(report.equipment_availability, 2)} %`)}
        </div>
      </div>
    </div>
    <div class="detail-grid" style="margin-top:12px">
      <div class="detail-section">
        <h4>Incidents marquants</h4>
        <div class="history-list">${(report.incident_list || []).length ? report.incident_list.map((inc) =>
          `<div class="history-item"><span class="ht">${escapeHtml(inc.created)}</span><span class="hx">${escapeHtml(inc.title)} — ${escapeHtml(inc.severity)} (${escapeHtml(inc.id)})</span></div>`).join("")
          : `<div class="reg-note">Aucun incident sur la journée.</div>`}</div>
      </div>
      <div class="detail-section">
        <h4>Décisions PCC</h4>
        <div class="history-list">${(report.actions || []).length ? report.actions.slice(-14).map((act) =>
          `<div class="history-item"><span class="ht">${escapeHtml(act.clock)}</span><span class="hx">${escapeHtml(act.text)}</span></div>`).join("")
          : `<div class="reg-note">Aucune décision de régulation enregistrée.</div>`}</div>
      </div>
    </div>
    <div class="detail-section" style="margin-top:12px">
      <h4>Stations les plus impactées</h4>
      <table class="tbl compact"><thead><tr><th>Station</th><th>Arrivées</th><th>Retard moyen</th><th>% hors tolérance</th></tr></thead>
      <tbody>${(report.stations || []).map((st) => `<tr><td>${escapeHtml(st.station)}</td><td class="mono">${st.samples}</td>
        <td class="mono">${fmtNumber(st.avg_delay, 0)} s</td><td class="mono">${fmtNumber(st.late_pct, 1)} %</td></tr>`).join("")
        || `<tr><td colspan="4" class="dim">Aucune donnée de fiabilité disponible.</td></tr>`}</tbody></table>
    </div>
    <div class="reg-note" style="margin-top:10px">${(report.notes || []).map(escapeHtml).join(" · ")}</div>`;
}

/* ------------------------------------------------------------------ Aide */
export function openHelp() {
  const m = createModal({ title: "Aide du poste de commande", subtitle: "Prise en main, raccourcis et principes de simulation", wide: true });
  current = { key: "help", body: m.body, live: false, modal: m.modal };
  m.body.innerHTML = `
    <div class="help-grid">
      <div>
        <h4>Prise de service</h4>
        <div class="help-line"><span>Choisir le mode et démarrer</span><span class="mono">SESSION</span></div>
        <div class="help-line"><span>Vérifier alarmes et équipements</span><span class="mono">Panneau droit · ÉQUIPEMENTS</span></div>
        <div class="help-line"><span>Surveiller les rames</span><span class="mono">Rail gauche / synoptique</span></div>
        <div class="help-line"><span>Réguler l'intervalle</span><span class="mono">RÉGULATION</span></div>
        <div class="help-line"><span>Traiter un incident</span><span class="mono">Fiche incident</span></div>
        <div class="help-line"><span>Clôturer la journée</span><span class="mono">Bilan automatique</span></div>
        <h4 style="margin-top:14px">Raccourcis</h4>
        <div class="help-line"><span>Pause / reprise</span><span class="kbd">Espace</span></div>
        <div class="help-line"><span>Vitesse ×1 / ×2 / ×5 / ×10</span><span><span class="kbd">1</span> <span class="kbd">2</span> <span class="kbd">5</span> <span class="kbd">0</span></span></div>
        <div class="help-line"><span>Suivre la rame sélectionnée</span><span class="kbd">F</span></div>
        <div class="help-line"><span>Fermer une fenêtre</span><span class="kbd">Échap</span></div>
      </div>
      <div>
        <h4>Principes de simulation</h4>
        <p class="reg-note" style="font-size:10.5px;line-height:1.6">
          Chaque rame suit une mission commerciale et un horaire. Les temps de parcours sont calculés
          par un profil d'accélération et de freinage sur chaque interstation. Les arrêts s'allongent
          avec l'affluence et les défauts de portes. L'espacement est garanti par un canton de sécurité
          et une régulation automatique d'intervalle. Les retards se propagent aux rames suivantes.
        </p>
        <p class="reg-note" style="font-size:10.5px;line-height:1.6;margin-top:8px">
          Les incidents sont générés selon leur contexte : une rame immobilisée bloque le canton,
          un aiguillage défaillant allonge les retournements, une restriction de vitesse augmente
          les temps de parcours. Acquitter une alarme ne résout rien : il faut traiter la cause.
        </p>
        <h4 style="margin-top:14px">Sauvegarde</h4>
        <p class="reg-note" style="font-size:10.5px;line-height:1.6">
          Les parties sont stockées localement en SQLite. Une sauvegarde automatique est actualisée
          en cours d'exploitation ; les bilans de journée sont conservés séparément.
        </p>
      </div>
    </div>
    <div class="help-note">
      Simulateur indépendant et fictif. Les noms de stations, la topologie, les incidents et les
      procédures sont pédagogiques et ne reproduisent aucun système réel d'exploitation ferroviaire.
    </div>`;
}
