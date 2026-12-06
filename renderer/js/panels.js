/* Rendu des panneaux : bandeau, rails, bandeau bas, sélection. */

import {
  escapeHtml, fmtDelay, fmtDelayShort, delayClass, simClockFrom,
  fmtNumber, fmtSeconds, severityTone, stateTone,
} from "./format.js";

const EQUIP_TYPES = {
  escalator: "Escalier mécanique", lift: "Ascenseur", psd: "Portes palières",
  info: "Affichage voyageurs", power: "Poste de traction",
  comms: "Nœud de communication", switch: "Aiguillage",
};

const JOURNAL_KINDS = {
  info: "INFO", warn: "ATTENTION", error: "ERREUR", alarm: "ALARME",
  traffic: "TRAFIC", regulation: "RÉGULATION", system: "SYSTÈME",
  communication: "MESSAGE", incident: "INCIDENT", station: "STATION",
  maintenance: "MAINT.", infrastructure: "INFRA", formation: "FORMATION",
  exploitation: "EXPLOIT.", supervision: "SUPERV.", energy: "ÉNERGIE", voie: "VOIE",
};

const alarmOrder = { CRITIQUE: 0, DEFAUT: 1, ATTENTION: 2, INFO: 3 };

function chip(label, value, cls = "") {
  return `<div class="top-kpi ${cls === "state" ? "state" : ""}">
    <span class="k-label">${escapeHtml(label)}</span>
    <span class="k-value ${cls === "state" ? "" : cls}">${value}</span>
  </div>`;
}

function setHtml(container, html) {
  if (!container) return;
  const top = container.scrollTop;
  container.innerHTML = html;
  container.scrollTop = top;
}

export function renderTopbar(store, ui) {
  const sim = store.sim;
  const kpi = store.kpi;
  if (!sim) return;
  document.getElementById("sim-clock").textContent = sim.clock;
  document.getElementById("sim-date").textContent = sim.date;
  document.getElementById("sim-day").textContent = `JOUR ${sim.day}`;
  const phase = document.getElementById("phase-badge");
  phase.textContent = sim.phase_label;
  if (sim.finished) {
    phase.textContent = "SERVICE TERMINÉ";
    phase.style.color = "var(--warn)";
    phase.style.borderColor = "rgba(227,169,62,0.4)";
    phase.style.background = "rgba(227,169,62,0.1)";
  } else {
    phase.style.color = "";
    phase.style.borderColor = "";
    phase.style.background = "";
  }

  const stateClass = kpi.overall === "NORMAL" ? "ok" : kpi.overall === "DEGRADE" ? "warn" : "danger";
  const punct = kpi.punctuality ?? 100;
  const reg = kpi.regularity ?? 100;
  document.getElementById("top-kpis").innerHTML = [
    chip("État ligne", `<span style="color:var(--${stateClass === "ok" ? "ok" : stateClass === "warn" ? "warn" : "danger"})">${escapeHtml(kpi.overall_label || "—")}</span>`, "state"),
    chip("Rames en ligne", `${kpi.in_service ?? 0}<small>/ ${kpi.fleet ?? 0}</small>`),
    chip("Retards", `${kpi.late ?? 0}<small>rame(s)</small>`, kpi.late > 0 ? "warn" : ""),
    chip("Incidents", `${kpi.incidents ?? 0}`, kpi.critical_incidents ? "danger" : ""),
    chip("Régularité", `${fmtNumber(reg, 1)}<small>%</small>`, reg < 80 ? "warn" : reg < 60 ? "danger" : ""),
    chip("Ponctualité", `${fmtNumber(punct, 1)}<small>%</small>`, punct < 80 ? "warn" : ""),
    chip("Intervalle", `${Math.round(kpi.headway ?? 0)}<small>s</small>`),
    chip("Alarmes", `${kpi.alarms ?? 0}`, kpi.alarms > 5 ? "warn" : ""),
  ].join("");

  document.querySelectorAll(".speed-btn").forEach((btn) => {
    const speed = Number(btn.dataset.speed);
    const active = speed === 0 ? sim.paused : (!sim.paused && Number(sim.speed) === speed);
    btn.classList.toggle("active", active);
  });
  const real = document.getElementById("real-clock");
  if (real) {
    const now = new Date();
    real.textContent = `${String(now.getHours()).padStart(2, "0")}:${String(now.getMinutes()).padStart(2, "0")}:${String(now.getSeconds()).padStart(2, "0")}`;
  }
}

export function renderLeftRail(store, ui) {
  const kpi = store.kpi;
  if (!store.snapshot) return;
  document.getElementById("mode-label").textContent = store.modeLabel().toUpperCase();
  const fleet = store.trains.filter((t) => t.state !== "GARAGE" && t.state !== "MAINTENANCE").length;
  document.getElementById("fleet-count").textContent = `${kpi.in_service ?? 0} / ${kpi.fleet ?? 0}`;
  void fleet;

  document.getElementById("mini-kpis").innerHTML = `
    <div class="mini-kpi"><div class="mk-label">Intervalle moyen</div>
      <div class="mk-value">${Math.round(kpi.headway ?? 0)}<small> s</small></div></div>
    <div class="mini-kpi"><div class="mk-label">Cible / requis</div>
      <div class="mk-value">${kpi.target_headway ?? "—"}<small> s · ${kpi.trains_required ?? "—"} rames</small></div></div>
    <div class="mini-kpi"><div class="mk-label">Retard moyen</div>
      <div class="mk-value ${(kpi.avg_delay ?? 0) > 180 ? "danger" : (kpi.avg_delay ?? 0) > 60 ? "warn" : "ok"}">${(kpi.avg_delay ?? 0) > 0 ? "+" : ""}${Math.round(kpi.avg_delay ?? 0)}<small> s</small></div></div>
    <div class="mini-kpi"><div class="mk-label">Dispo. installations</div>
      <div class="mk-value ${(kpi.equipment_availability ?? 100) < 96 ? "warn" : "ok"}">${fmtNumber(kpi.equipment_availability ?? 100, 1)}<small> %</small></div></div>
    <div class="mini-kpi"><div class="mk-label">Régularité</div>
      <div class="mk-value ${(kpi.regularity ?? 100) < 80 ? "warn" : "ok"}">${fmtNumber(kpi.regularity ?? 100, 1)}<small> %</small></div></div>
    <div class="mini-kpi"><div class="mk-label">Voyageurs à bord</div>
      <div class="mk-value">${fmtNumber(kpi.passengers ?? 0)}</div></div>
  `;

  const list = store.queryTrains(ui.trainFilter);
  const container = document.getElementById("train-list");
  if (!list.length) {
    setHtml(container, `<div class="empty-state"><strong>Aucune rame</strong>Modifiez le filtre de recherche.</div>`);
    return;
  }
  setHtml(container, list.map((train) => {
    const depot = ["GARAGE", "MAINTENANCE"].includes(train.state);
    const selected = ui.selection.type === "train" && ui.selection.id === train.id;
    const cls = delayClass(train.delay);
    const loadPct = Math.min(100, Math.round((train.load ?? 0) * 100));
    const loadCls = loadPct > 95 ? "sat" : loadPct > 75 ? "high" : "";
    return `<div class="train-row ${selected ? "selected" : ""} ${depot ? "depot" : ""}" data-open="train:${train.id}">
      <div class="tr-id">${train.id}<span class="dir">${train.dir === 1 ? "N" : "S"}</span></div>
      <div class="tr-delay ${cls}">${fmtDelayShort(train.delay)} s</div>
      <div class="tr-mission">${escapeHtml(train.mission || "—")} · ${escapeHtml(train.destination || "—")}</div>
      <div class="tr-state">${escapeHtml(train.state_label)}</div>
      <div class="tr-load"><span class="${loadCls}" style="width:${loadPct}%"></span></div>
    </div>`;
  }).join(""));
}

export function renderRightRail(store, ui) {
  const alarms = store.alarms;
  const incidents = store.incidents;
  const active = alarms.filter((a) => a.state === "ACTIVE" || a.state === "ACKED");
  const openIncidents = incidents.filter((i) => !["RÉSOLU", "CLÔTURÉ"].includes(i.state));

  const alarmCount = document.getElementById("alarm-count");
  alarmCount.textContent = active.length;
  alarmCount.classList.toggle("alert", active.some((a) => a.priority === "CRITIQUE" && a.state === "ACTIVE"));
  const incCount = document.getElementById("incident-count");
  incCount.textContent = openIncidents.length;
  incCount.classList.toggle("alert", openIncidents.some((i) => i.severity === "CRITIQUE"));

  const filter = ui.alarmFilter;
  let shown = alarms;
  if (filter === "active") shown = alarms.filter((a) => a.state === "ACTIVE" || a.state === "ACKED");
  else if (filter !== "all") shown = alarms.filter((a) => a.priority === filter);

  const alarmList = document.getElementById("alarm-list");
  if (!shown.length) {
    setHtml(alarmList, `<div class="empty-state"><strong>Aucune alarme</strong>La supervision ne signale aucune anomalie pour ce filtre.</div>`);
  } else {
    setHtml(alarmList, shown.slice(0, 80).map((alarm) => {
      const p = (alarm.priority || "INFO").toLowerCase();
      const isActive = alarm.state === "ACTIVE" || alarm.state === "ACKED";
      return `<div class="alarm-item p-${p} ${alarm.state === "ACKED" ? "acked" : ""}">
        <div class="alarm-head">
          <span class="code">${escapeHtml(alarm.code)}</span>
          <span class="alarm-state-tag ${alarm.state}">${alarm.state}</span>
          <span class="time">${escapeHtml(alarm.raised)}</span>
        </div>
        <div class="alarm-text">${escapeHtml(alarm.description)}</div>
        <div class="alarm-origin">${escapeHtml(alarm.origin)} · ${escapeHtml(alarm.priority_label || "")}</div>
        <div class="alarm-actions">
          ${alarm.state === "ACTIVE" ? `<button class="btn tiny" data-cmd="ack_alarm" data-args='${JSON.stringify({ alarm: alarm.id })}'>ACQUITTER</button>` : ""}
          ${alarm.state === "ACKED" ? `<span class="dim" style="font-size:9px">Acquittée — condition non résolue</span>` : ""}
          ${alarm.incident && isActive ? `<button class="btn tiny ghost" data-open="incident:${alarm.incident}">INCIDENT</button>` : ""}
          ${alarm.state === "RESOLVED" ? `<button class="btn tiny ghost" data-cmd="archive_alarm" data-args='${JSON.stringify({ alarm: alarm.id })}'>ARCHIVER</button>` : ""}
        </div>
      </div>`;
    }).join(""));
  }

  const incidentList = document.getElementById("incident-list");
  if (!incidents.length) {
    setHtml(incidentList, `<div class="empty-state"><strong>Aucun incident</strong>Le réseau fonctionne sans anomalie enregistrée.</div>`);
  } else {
    setHtml(incidentList, incidents.map((inc) => {
      const closed = ["RÉSOLU", "CLÔTURÉ"].includes(inc.state);
      return `<div class="incident-card ${(inc.severity || "INFO").toLowerCase()} ${closed ? "closed" : ""}" data-open="incident:${inc.id}">
        <div class="ic-head">
          <span class="ic-id">${escapeHtml(inc.id)}</span>
          <span class="pill ${severityTone(inc.severity)}" style="height:15px;font-size:8px">${escapeHtml(inc.severity)}</span>
          <span class="ic-time">${escapeHtml(inc.created)}</span>
        </div>
        <div class="ic-title">${escapeHtml(inc.title)}</div>
        <div class="ic-meta">
          <span class="ic-state ${(inc.state || "").replace(/\s/g, "_")}">${escapeHtml(inc.state)}</span>
          <span>${escapeHtml(inc.origin)}</span>
          ${inc.train ? `<span>${escapeHtml(inc.train)}</span>` : ""}
        </div>
      </div>`;
    }).join(""));
  }
}

export function renderJournal(store) {
  const rows = [...store.journal].reverse();
  const container = document.getElementById("dock-journal");
  if (!rows.length) {
    setHtml(container, `<div class="empty-state"><strong>Journal vide</strong>Les événements d'exploitation apparaîtront ici.</div>`);
    return;
  }
  setHtml(container, `<table class="tbl">
    <thead><tr><th style="width:74px">Heure</th><th style="width:96px">Type</th><th style="width:150px">Source</th><th>Événement</th></tr></thead>
    <tbody>${rows.slice(0, 80).map((entry) => {
      const kind = entry.kind || "info";
      return `<tr class="kind-${kind === "warn" ? "warn" : kind === "error" ? "error" : kind === "alarm" ? "alarm" : kind === "traffic" ? "traffic" : kind === "regulation" ? "regulation" : ""}">
        <td class="mono">${escapeHtml(entry.clock)}</td>
        <td class="kind">${escapeHtml(JOURNAL_KINDS[kind] || kind.toUpperCase())}</td>
        <td class="src">${escapeHtml(entry.source)}</td>
        <td class="txt">${escapeHtml(entry.text)}</td>
      </tr>`;
    }).join("")}</tbody></table>`);
}

export function renderComms(store) {
  const container = document.getElementById("dock-comms");
  const messages = store.comms;
  if (!messages.length) {
    setHtml(container, `<div class="empty-state"><strong>Aucune communication</strong>Les échanges avec les stations, la maintenance et les systèmes apparaîtront ici.</div>`);
    return;
  }
  setHtml(container, `<div class="msg-list">${messages.slice(0, 40).map((msg) => {
    const p = (msg.priority || "INFO").toLowerCase();
    const canReply = msg.options?.length && msg.status !== "ANSWERED";
    return `<div class="msg-card p-${msg.priority || "INFO"} ${msg.status === "ANSWERED" ? "answered" : ""}">
      <div class="msg-head">
        <span class="msg-source">${escapeHtml(msg.source)}</span>
        <span class="msg-role">${escapeHtml(msg.role || "")}</span>
        <span class="pill ${p}" style="height:15px;font-size:8px">${escapeHtml(msg.priority)}</span>
        <span class="msg-time">${escapeHtml(msg.clock)}</span>
      </div>
      <div class="msg-text">${escapeHtml(msg.text)}</div>
      ${canReply ? `<div class="msg-actions">${msg.options.map((opt) => `
        <button class="btn tiny" data-cmd="comms_reply" data-args='${JSON.stringify({ message: msg.id, option: opt.id })}'>${escapeHtml(opt.label)}</button>
      `).join("")}</div>` : ""}
      ${msg.reply ? `<div class="msg-reply">Réponse PCC : ${escapeHtml(msg.reply)}</div>` : ""}
    </div>`;
  }).join("")}</div>`);
}

export function renderEquipment(store, ui) {
  const container = document.getElementById("dock-equipment");
  const kpi = store.kpi;
  const stations = store.line?.stations ?? [];
  const all = store.equipmentList();
  const query = (ui.inputs.equipFilter || "").toLowerCase().trim();
  const rows = all.filter((eq) =>
    !query || eq.id.toLowerCase().includes(query) ||
    (eq.label || "").toLowerCase().includes(query) ||
    (eq.station || "").toLowerCase().includes(query) ||
    (EQUIP_TYPES[eq.type] || "").toLowerCase().includes(query));

  setHtml(container, `<div class="equip-layout">
    <div class="equip-toolbar">
      <input class="input" data-ui-input="equipFilter" placeholder="Filtrer par équipement, station, type…" value="${escapeHtml(ui.inputs.equipFilter || "")}">
      <span class="dim" style="font-size:9.5px">${rows.length} équipement(s) · disponibilité ${fmtNumber(kpi.equipment_availability ?? 100, 2)} %</span>
      <span class="spacer"></span>
      <span class="dim" style="font-size:9px">${stations.length} stations supervisées</span>
    </div>
    <div class="equip-table-wrap">
      <table class="tbl compact">
        <thead><tr><th>Équipement</th><th>Station</th><th>Type</th><th>État</th><th style="width:120px">Action</th></tr></thead>
        <tbody>${rows.map((eq) => `<tr>
          <td class="mono">${escapeHtml(eq.id)}</td>
          <td>${escapeHtml(eq.station || "—")}</td>
          <td>${escapeHtml(EQUIP_TYPES[eq.type] || eq.type)}</td>
          <td><span class="state-chip ${eq.state}">${eq.state}</span></td>
          <td>${eq.type === "switch"
            ? `<button class="btn tiny ghost" data-open="equipment:${eq.id}">FICHE</button>`
            : eq.state !== "OK"
              ? `<button class="btn tiny" data-cmd="equipment_action" data-args='${JSON.stringify({ equipment: eq.id, action: "dispatch" })}'>INTERVENIR</button>`
              : `<button class="btn tiny ghost" data-open="equipment:${eq.id}">FICHE</button>`}</td>
        </tr>`).join("")}</tbody>
      </table>
    </div>
  </div>`);
}

export function renderRegulation(store, ui) {
  const container = document.getElementById("dock-regulation");
  const kpi = store.kpi;
  const segments = store.line?.segments ?? [];
  const restricted = segments.filter((s) => s.limit !== s.nominal_limit);
  const stations = store.line?.stations ?? [];
  const target = kpi.target_headway ?? store.config.headway ?? 170;
  const headwayValue = ui.inputs.headway ?? target;
  const selectedStation = ui.inputs.accessStation ?? stations[0]?.id ?? "";
  const selectedSegment = ui.inputs.restrSegment ?? String(segments[0]?.idx ?? 0);
  const kmhValue = ui.inputs.restrKmh ?? 40;
  const reserve = store.trains.filter((t) => t.state === "GARAGE" || t.state === "MAINTENANCE");

  setHtml(container, `<div class="reg-layout">
    <div class="reg-card">
      <h4>Intervalle de régulation</h4>
      <div class="body">
        <div class="reg-line"><span class="lbl">Cible actuelle</span><span class="val">${kpi.target_headway ?? "—"} s</span></div>
        <div class="reg-line"><span class="lbl">Intervalle moyen mesuré</span><span class="val">${Math.round(kpi.headway ?? 0)} s</span></div>
        <div class="reg-line"><span class="lbl">Cycle théorique</span><span class="val">${Math.round((kpi.cycle_time ?? 0) / 60)} min</span></div>
        <div class="reg-line"><span class="lbl">Rames nécessaires</span><span class="val">${kpi.trains_required ?? "—"}</span></div>
        <div class="reg-inline">
          <input class="input" type="number" min="90" max="600" step="5" data-ui-input="headway" value="${escapeHtml(headwayValue)}">
          <button class="btn" data-cmd="set_headway" data-input="headway:seconds">APPLIQUER</button>
        </div>
        <div class="reg-note">Réduire l'intervalle exige davantage de rames. Un intervalle trop court dégrade la régularité si le parc est insuffisant.</div>
      </div>
    </div>

    <div class="reg-card">
      <h4>Rames de réserve</h4>
      <div class="body">
        <div class="reg-line"><span class="lbl">Disponibles au dépôt</span><span class="val">${reserve.length}</span></div>
        ${reserve.slice(0, 4).map((t) => `<div class="restriction-row"><span class="mono">${t.id}</span><span class="dim">${escapeHtml(t.state_label)}</span>
          <span class="spacer"></span>
          <button class="btn tiny" data-cmd="insert_reserve" data-args='${JSON.stringify({ train: t.id })}'>METTRE EN SERVICE</button></div>`).join("") || `<div class="reg-note">Aucune rame de réserve disponible.</div>`}
      </div>
    </div>

    <div class="reg-card">
      <h4>Restrictions de vitesse</h4>
      <div class="body">
        ${restricted.length ? restricted.map((s) => `<div class="restriction-row">
          <span class="mono">${escapeHtml(s.from)}–${escapeHtml(s.to)}</span>
          <span class="dim">${s.limit} km/h</span>
          <span class="spacer"></span>
          <button class="btn tiny ghost" data-cmd="clear_restriction" data-args='${JSON.stringify({ segment: s.idx })}'>LEVER</button>
        </div>`).join("") : `<div class="reg-note">Aucune restriction active sur la ligne.</div>`}
        <div class="reg-inline" style="margin-top:4px">
          <select class="select" style="flex:1;height:24px;font-size:10px" data-ui-input="restrSegment">
            ${segments.map((s) => `<option value="${s.idx}" ${String(s.idx) === String(selectedSegment) ? "selected" : ""}>${escapeHtml(s.from)} → ${escapeHtml(s.to)}</option>`).join("")}
          </select>
          <input class="input" type="number" min="20" max="80" step="5" value="${escapeHtml(kmhValue)}" data-ui-input="restrKmh" style="width:62px">
          <button class="btn tiny" data-cmd="set_restriction" data-input="restrSegment:segment" data-input2="restrKmh:kmh">APPLIQUER</button>
        </div>
      </div>
    </div>

    <div class="reg-card">
      <h4>Accès aux stations</h4>
      <div class="body">
        <div class="reg-inline">
          <select class="select" style="flex:1;height:24px;font-size:10px" data-ui-input="accessStation">
            ${stations.map((s) => `<option value="${s.id}" ${s.id === selectedStation ? "selected" : ""}>${escapeHtml(s.name)} — ${s.access}</option>`).join("")}
          </select>
        </div>
        <div class="reg-inline">
          <button class="btn tiny" data-cmd="station_access" data-input="accessStation:station" data-fixed='{"state":"OPEN"}'>OUVRIR</button>
          <button class="btn tiny warn" data-cmd="station_access" data-input="accessStation:station" data-fixed='{"state":"RESTRICTED"}'>RESTREINDRE</button>
          <button class="btn tiny danger" data-cmd="station_access" data-input="accessStation:station" data-fixed='{"state":"CLOSED"}'>FERMER</button>
        </div>
        <div class="reg-note">La fermeture suspend la desserte : les rames traversent la station sans ouverture des portes.</div>
      </div>
    </div>

    <div class="reg-card">
      <h4>Régulation immédiate</h4>
      <div class="body">
        <div class="reg-note">Retarder un départ ou retirer une rame s'effectue depuis la fiche de la rame ou du synoptique.</div>
        <div class="reg-inline">
          <button class="btn tiny ghost" data-cmd="ack_all">ACQUITTER TOUTES LES ALARMES</button>
        </div>
        <div class="reg-line"><span class="lbl">Rames en service</span><span class="val">${kpi.in_service ?? 0} / ${kpi.fleet ?? 0}</span></div>
        <div class="reg-line"><span class="lbl">Rames immobilisées</span><span class="val">${kpi.immobilized ?? 0}</span></div>
      </div>
    </div>

    <div class="reg-card">
      <h4>Régulation automatique (ATO)</h4>
      <div class="body">
        <div class="reg-line"><span class="lbl">Espacement minimal au départ</span><span class="val">${Math.round((kpi.target_headway ?? 170) * 0.88)} s</span></div>
        <div class="reg-line"><span class="lbl">Marge horaire interstation</span><span class="val">+9 %</span></div>
        <div class="reg-line"><span class="lbl">Réduction d'arrêt si retard</span><span class="val">jusqu'à 12 s</span></div>
        <div class="reg-note">Le pilotage automatique ajuste les temps d'arrêt et respecte l'intervalle cible ; le PCC conserve la priorité sur les décisions de régulation.</div>
      </div>
    </div>
  </div>`);
}

export function renderFocus(store, ui) {
  const strip = document.getElementById("focus-strip");
  const sel = ui.selection;
  if (!sel.type) {
    strip.innerHTML = `<span class="focus-empty">Sélectionnez une rame, une station ou un équipement sur le synoptique.</span>`;
    return;
  }
  if (sel.type === "train") {
    const train = store.train(sel.id);
    if (!train) { strip.innerHTML = `<span class="focus-empty">Rame introuvable.</span>`; return; }
    const loadPct = Math.min(100, Math.round((train.load ?? 0) * 100));
    strip.innerHTML = `
      <span class="pill accent">${escapeHtml(train.id)}</span>
      <div class="focus-item"><span class="fk">Mission</span><span class="fv">${escapeHtml(train.mission || "—")} → ${escapeHtml(train.destination || "—")}</span></div>
      <div class="focus-item"><span class="fk">État</span><span class="fv">${escapeHtml(train.state_label)}</span></div>
      <div class="focus-item"><span class="fk">Retard</span><span class="fv ${delayClass(train.delay)}">${fmtDelay(train.delay)}</span></div>
      <div class="focus-item"><span class="fk">Vitesse</span><span class="fv">${Math.round(train.speed)} km/h</span></div>
      <div class="focus-item"><span class="fk">Charge</span><span class="fv">${loadPct} %</span></div>
      <div class="focus-item"><span class="fk">Prochaine</span><span class="fv">${escapeHtml(train.next_station?.name || "—")}</span></div>
      <span class="focus-sep"></span>
      <button class="btn tiny" data-open="train:${train.id}">FICHE COMPLÈTE</button>
      <button class="btn tiny ghost" data-cmd="train_action" data-args='${JSON.stringify({ train: train.id, action: "hold", seconds: 60 })}'>RETARDER 60 s</button>
      <button class="btn tiny ghost" id="focus-follow">SUIVRE</button>
      <button class="btn tiny ghost" id="focus-clear">✕</button>`;
  } else if (sel.type === "station") {
    const station = store.station(sel.id);
    if (!station) { strip.innerHTML = `<span class="focus-empty">Station introuvable.</span>`; return; }
    const defects = station.equipment.filter((e) => e.state !== "OK").length;
    strip.innerHTML = `
      <span class="pill accent">${escapeHtml(station.code)}</span>
      <span class="focus-title">${escapeHtml(station.name)}</span>
      <div class="focus-item"><span class="fk">Affluence</span><span class="fv">${Math.round(station.crowd)} %</span></div>
      <div class="focus-item"><span class="fk">Arrêt théorique</span><span class="fv">${station.dwell} s</span></div>
      <div class="focus-item"><span class="fk">Accès</span><span class="fv">${station.access}</span></div>
      <div class="focus-item"><span class="fk">Équipements</span><span class="fv">${station.equipment.length} · ${defects} défaut(s)</span></div>
      <span class="focus-sep"></span>
      <button class="btn tiny" data-open="station:${station.id}">FICHE STATION</button>
      <button class="btn tiny ghost" id="focus-clear">✕</button>`;
  } else if (sel.type === "equipment") {
    const eq = store.equipment(sel.id);
    if (!eq) { strip.innerHTML = `<span class="focus-empty">Équipement introuvable.</span>`; return; }
    strip.innerHTML = `
      <span class="pill ${eq.state === "OK" ? "ok" : "danger"}">${escapeHtml(eq.id)}</span>
      <span class="focus-title">${escapeHtml(eq.label)}</span>
      <div class="focus-item"><span class="fk">Type</span><span class="fv">${escapeHtml(EQUIP_TYPES[eq.type] || eq.type)}</span></div>
      <div class="focus-item"><span class="fk">État</span><span class="fv">${eq.state}</span></div>
      <span class="focus-sep"></span>
      <button class="btn tiny" data-open="equipment:${eq.id}">FICHE ÉQUIPEMENT</button>
      <button class="btn tiny ghost" id="focus-clear">✕</button>`;
  }
}

export function renderDockStatus(store) {
  const node = document.getElementById("dock-status");
  if (!node || !store.sim) return;
  node.textContent = `${store.sim.clock} · ${store.line?.station_count ?? store.config.station_count ?? "—"} stations · ${store.trains.length} rames`;
}

export function renderDockCounts(store) {
  const commsCount = document.getElementById("comms-count");
  const pending = store.pendingComms().length;
  commsCount.textContent = pending;
  commsCount.classList.toggle("alert", pending > 0);
  const alarmCount = document.getElementById("alarm-count");
  if (alarmCount) {
    alarmCount.classList.toggle("alert", store.alarms.some((a) => a.priority === "CRITIQUE" && a.state === "ACTIVE"));
  }
}

export function renderAll(store, ui) {
  renderTopbar(store, ui);
  renderLeftRail(store, ui);
  renderRightRail(store, ui);
  renderFocus(store, ui);
  renderDockStatus(store);
  renderDockCounts(store);
}

export function renderActiveDock(store, ui) {
  if (ui.dock === "journal") renderJournal(store);
  else if (ui.dock === "comms") renderComms(store);
  else if (ui.dock === "regulation") renderRegulation(store, ui);
  else if (ui.dock === "equipment") renderEquipment(store, ui);
}

export { EQUIP_TYPES, alarmOrder, JOURNAL_KINDS };
