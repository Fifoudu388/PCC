/* Mur de caméras : quais, tunnels et dépôt, alimenté par l'état temps réel. */

import { escapeHtml } from "./format.js";

let root = null;
let currentStore = null;
let unsub = null;
let scheduled = false;
let signature = "";
let state = { filter: "all", page: 0, selected: null };

const FILTERS = [
  ["all", "TOUTES"],
  ["station", "STATIONS"],
  ["tunnel", "TUNNELS"],
  ["depot", "DÉPÔT"],
];

function camList(store) {
  return store?.line?.cameras ?? [];
}

function filteredCams(store) {
  const list = camList(store);
  if (state.filter === "all") return list;
  return list.filter((cam) => cam.kind === state.filter);
}

function pageSize() {
  return window.innerWidth < 720 ? 8 : 6;
}

function stationTrains(store, station, voie) {
  if (!station) return [];
  return store.trains
    .filter((t) => !["GARAGE", "MAINTENANCE", "WITHDRAWN"].includes(t.state))
    .filter((t) => t.dir === voie)
    .map((t) => ({ train: t, dist: Math.abs((t.phys ?? 0) - station.km) }))
    .filter((entry) => entry.dist < 0.55 || entry.train.prev_station === station.id)
    .sort((a, b) => a.dist - b.dist)
    .map((entry) => entry.train);
}

function people(count, seed, yBase, color = "#93a9b8") {
  let out = "";
  for (let i = 0; i < count; i += 1) {
    const x = 16 + ((i * 47 + seed * 31) % 286);
    const y = yBase - ((i * 13 + seed * 7) % 10);
    const s = 0.85 + ((i + seed) % 3) * 0.12;
    out += `<g transform="translate(${x} ${y}) scale(${s})" opacity="${0.62 + (i % 4) * 0.08}">
      <circle cx="0" cy="-13" r="3.1" fill="${color}"/>
      <path d="M-3 -9 Q0 -11 3 -9 L4.2 -1 L-4.2 -1 Z" fill="${color}"/>
      <path d="M-2.2 -2 L-3.4 9 M2.2 -2 L3.4 9" stroke="${color}" stroke-width="1.6" stroke-linecap="round"/>
    </g>`;
  }
  return out;
}

function trainWindows(x, y, w, h, load, uid) {
  let out = "";
  const n = 5;
  const step = w / n;
  for (let i = 0; i < n; i += 1) {
    const wx = x + i * step + 5;
    const ww = step - 10;
    out += `<rect x="${wx}" y="${y}" width="${ww}" height="${h}" rx="1.5" fill="#2f5664" opacity="0.82"
      class="cam-window cam-window-${uid}-${i}"/>`;
    out += `<rect x="${wx + 2}" y="${y + 2}" width="${ww - 4}" height="${h - 4}" rx="1" fill="#112027"/>`;
    const riders = Math.max(0, Math.round(load * 7));
    for (let k = 0; k < riders; k += 1) {
      const px = wx + 4 + ((k * 7 + i * 3) % Math.max(4, ww - 8));
      out += `<circle cx="${px}" cy="${y + h - 3}" r="1.8" fill="#b4c8d4" opacity="0.75"/>`;
    }
  }
  return out;
}

function stationScene(store, cam) {
  const station = store.station(cam.station);
  if (!station) return `<rect width="320" height="180" fill="#05090c"/>`;
  const uid = cam.id.replace(/[^A-Za-z0-9]/g, "");
  const voie = cam.voie;
  const trains = stationTrains(store, station, voie);
  const train = trains[0] || null;
  const security = station.security && station.security !== "NORMAL";
  const closed = station.access === "CLOSED" || security;
  const crowd = closed ? 0 : station.crowd || 0;
  const riders = closed ? 0 : Math.min(13, Math.round(crowd / 7.2));
  const psdState = station.systems?.[`psd${voie}`] || "AUTO";
  const psdFault = (station.equipment || []).some(
    (e) => e.type === "psd" && e.meta?.voie === voie && e.state === "DEFECT");
  const psdClosed = psdState === "CLOSED" || psdFault;
  const doorsOpen = train && train.doors === "OPEN" && !psdClosed && !closed;
  const approach = train && train.state !== "DWELL";
  const rel = train ? Math.max(0, Math.min(1, (train.phys - (station.km - 0.55)) / 1.1)) : 0.5;
  const trainX = approach ? -70 + rel * 140 : 22;
  const trainW = approach ? 260 : 276;
  const load = train ? Math.min(1, Math.max(0, train.load || 0)) : 0;

  const psdPanels = [0, 1, 2, 3].map((i) => {
    const x = 24 + i * 69;
    const open = doorsOpen && (i === 1 || i === 2);
    return `<g>
      <rect x="${x}" y="54" width="64" height="66" rx="2" fill="#0b141a"
        stroke="${psdClosed ? "#e0605a" : "#3d5c6c"}" stroke-width="1.2" opacity="${open ? 0.16 : 0.38}"/>
      <rect x="${x + 3}" y="57" width="58" height="60" fill="url(#glass${uid})" opacity="${open ? 0.06 : 0.3}"/>
      <line x1="${x + 32}" y1="55" x2="${x + 32}" y2="119" stroke="#2b4350" stroke-width="1"/>
      ${psdClosed ? `<path d="M${x + 26} 78 L${x + 38} 96 M${x + 38} 78 L${x + 26} 96" stroke="#e0605a" stroke-width="2"/>` : ""}
    </g>`;
  }).join("");

  const trainBody = train
    ? `<g opacity="${approach ? 0.82 : 0.97}" class="${approach ? "cam-train-moving" : "cam-train-docked"}">
        <rect x="${trainX}" y="68" width="${trainW}" height="48" rx="7" fill="#c7d6de" stroke="#6e8b9c" stroke-width="1"/>
        <rect x="${trainX + 4}" y="72" width="${trainW - 8}" height="40" rx="4" fill="#8ea9b8"/>
        ${trainWindows(trainX + 8, 77, trainW - 16, 19, load, uid)}
        <rect x="${trainX + 6}" y="100" width="${trainW - 12}" height="4" rx="1" fill="#e3a93e" opacity="0.85"/>
        <circle cx="${trainX + 9}" cy="93" r="2.1" fill="${train.dir === 1 ? "#fff3ba" : "#e0605a"}"/>
        <circle cx="${trainX + trainW - 9}" cy="93" r="2.1" fill="${train.dir === 1 ? "#e0605a" : "#fff3ba"}"/>
        <text x="${trainX + 10}" y="115" font-size="6.5" fill="#dbeaf2" font-family="monospace">${escapeHtml(train.id)}</text>
      </g>`
    : "";

  const barriers = security
    ? `<rect x="0" y="120" width="320" height="8" fill="#e0605a" opacity="0.5"/>
       <path d="M12 122 L44 122 M28 114 L28 130" stroke="#ff7b73" stroke-width="4"/>
       <path d="M276 122 L308 122 M292 114 L292 130" stroke="#ff7b73" stroke-width="4"/>`
    : "";

  return `<svg viewBox="0 0 320 180" preserveAspectRatio="xMidYMid slice" role="img" aria-label="${escapeHtml(cam.label)}">
    <defs>
      <linearGradient id="wall${uid}" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0" stop-color="#101a21"/><stop offset="1" stop-color="#060c10"/>
      </linearGradient>
      <linearGradient id="glass${uid}" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0" stop-color="#8fd4e7" stop-opacity="0.5"/><stop offset="1" stop-color="#2c5d70" stop-opacity="0.12"/>
      </linearGradient>
      <radialGradient id="glow${uid}" cx="0.5" cy="0" r="0.8">
        <stop offset="0" stop-color="#f4e2aa" stop-opacity="0.22"/><stop offset="1" stop-color="#f4e2aa" stop-opacity="0"/>
      </radialGradient>
    </defs>
    <rect width="320" height="180" fill="#05090c"/>
    <rect width="320" height="124" fill="url(#wall${uid})"/>
    <rect x="0" y="0" width="320" height="52" fill="url(#glow${uid})"/>
    <rect x="96" y="18" width="128" height="18" rx="1" fill="#0a1218" stroke="#2b4655"/>
    <text x="160" y="30" text-anchor="middle" font-size="8.5" letter-spacing="1.4" fill="#b8d3df"
      font-family="monospace">${escapeHtml(station.name)}</text>
    <text x="160" y="41" text-anchor="middle" font-size="5.2" letter-spacing="1" fill="#587180"
      font-family="monospace">QUAI ${voie} · DIRECTION ${voie === 1 ? "NORD" : "SUD"}</text>
    <rect x="18" y="50" width="284" height="75" rx="2" fill="#070d12" stroke="#203642"/>
    ${trainBody}
    ${psdPanels}
    <rect x="0" y="124" width="320" height="56" fill="#17242c"/>
    <path d="M0 130 L320 130 L320 180 L0 180 Z" fill="#1c2b34"/>
    <circle cx="64" cy="42" r="17" fill="#f3e3b6" opacity="0.06"/>
    <circle cx="160" cy="42" r="17" fill="#f3e3b6" opacity="0.06"/>
    <circle cx="256" cy="42" r="17" fill="#f3e3b6" opacity="0.06"/>
    <line x1="0" y1="130" x2="320" y2="130" stroke="#e3a93e" stroke-width="2" opacity="0.8"/>
    <path d="M0 136 L320 136" stroke="#b58b36" stroke-width="0.8" stroke-dasharray="5 5" opacity="0.5"/>
    <path d="M0 180 L320 180 M40 136 L10 180 M120 136 L90 180 M200 136 L190 180 M280 136 L290 180"
      stroke="#263843" stroke-width="0.7" opacity="0.55"/>
    ${people(riders, cam.voie + (station.idx || 0), 176, security ? "#c0ccd3" : "#b7cedb")}
    ${train && doorsOpen ? `<g opacity="0.65">${people(Math.min(5, Math.round(load * 5)), 9, 120, "#c6d7e0")}</g>` : ""}
    ${barriers}
    <g opacity="0.5">
      <rect x="8" y="138" width="14" height="28" fill="#22323c"/>
      <text x="15" y="154" text-anchor="middle" font-size="5" fill="#6f8794" font-family="monospace">SORTIE</text>
    </g>
    <rect x="0" y="0" width="320" height="180" fill="none" stroke="#000" stroke-width="16" opacity="0.22"/>
  </svg>`;
}

function tunnelScene(store, cam) {
  const seg = (store.line?.segments ?? []).find((s) => s.id === cam.segment);
  if (!seg) return `<rect width="320" height="180" fill="#05090c"/>`;
  const from = store.station(seg.from);
  const to = store.station(seg.to);
  const inside = store.trains.filter((t) => t.in_service && t.phys >= seg.km0 && t.phys <= seg.km1);
  const evac = inside.find((t) => t.evacuation);
  const train = evac || inside[0];
  const rel = train ? (train.phys - seg.km0) / Math.max(0.001, seg.km1 - seg.km0) : 0.5;
  const x = 55 + rel * 210;
  const uid = cam.id.replace(/[^A-Za-z0-9]/g, "");
  const single = seg.single_track;
  const closed = seg.closed;
  const beam = train ? `<path d="M8 96 L${Math.max(30, x - 45)} 116 L${Math.max(30, x - 45)} 86 Z" fill="url(#beam${uid})"/>` : "";
  const trainBody = train
    ? `<g class="${evac ? "cam-evac-train" : "cam-tunnel-train"}">
        <ellipse cx="${x}" cy="104" rx="50" ry="28" fill="#05090c" opacity="0.7"/>
        <rect x="${x - 47}" y="82" width="94" height="42" rx="9" fill="#c3d4dd" stroke="#7693a3"/>
        <rect x="${x - 43}" y="86" width="86" height="34" rx="6" fill="#90aab8"/>
        ${trainWindows(x - 40, 90, 80, 15, train.load || 0, uid)}
        <circle cx="${x - 36}" cy="112" r="3" fill="#fff2b0"/>
        <circle cx="${x + 36}" cy="112" r="3" fill="#e0605a"/>
        <text x="${x}" y="126" text-anchor="middle" font-size="6.5" fill="#d4e5ee" font-family="monospace">${escapeHtml(train.id)}</text>
      </g>`
    : `<g opacity="0.6"><text x="160" y="108" text-anchor="middle" font-size="7" fill="#4c6877" font-family="monospace">TUNNEL LIBRE</text></g>`;
  const evacOverlay = evac
    ? `<g class="cam-evac">
        <rect width="320" height="180" fill="#e0605a" opacity="0.18"/>
        <path d="M22 154 L56 154 M38 138 L38 168 M264 154 L298 154 M280 138 L280 168"
          stroke="#ff8a82" stroke-width="4" class="cam-strobe"/>
        ${people(5, 12, 152, "#ffb0aa")}
        <text x="160" y="38" text-anchor="middle" font-size="10" letter-spacing="2" fill="#ffb4ad"
          font-family="monospace">ÉVACUATION EN COURS</text>
      </g>`
    : "";
  return `<svg viewBox="0 0 320 180" preserveAspectRatio="xMidYMid slice" role="img" aria-label="${escapeHtml(cam.label)}">
    <defs>
      <radialGradient id="tun${uid}" cx="0.5" cy="0.52" r="0.7">
        <stop offset="0" stop-color="#102029"/><stop offset="1" stop-color="#030609"/>
      </radialGradient>
      <linearGradient id="beam${uid}" x1="0" y1="0" x2="1" y2="0">
        <stop offset="0" stop-color="#f7e6a5" stop-opacity="0.28"/><stop offset="1" stop-color="#f7e6a5" stop-opacity="0"/>
      </linearGradient>
    </defs>
    <rect width="320" height="180" fill="#020508"/>
    <ellipse cx="160" cy="98" rx="158" ry="86" fill="url(#tun${uid})"/>
    <g stroke="#1e3341" fill="none">
      <ellipse cx="160" cy="98" rx="148" ry="80" stroke-width="5" opacity="0.7"/>
      <ellipse cx="160" cy="98" rx="128" ry="68" stroke-width="3" opacity="0.55"/>
      <ellipse cx="160" cy="98" rx="106" ry="55" stroke-width="2" opacity="0.45"/>
      <ellipse cx="160" cy="98" rx="83" ry="42" stroke-width="1.4" opacity="0.35"/>
    </g>
    <path d="M18 146 L302 146 M18 157 L302 157" stroke="#3f5360" stroke-width="2"/>
    <path d="M18 151 L302 151" stroke="#1c2b34" stroke-width="3"/>
    <path d="M0 180 L302 157 L302 146 L0 158 Z" fill="#0a1218" opacity="0.9"/>
    <path d="M0 180 L55 158 L55 148 L0 159 Z" fill="#111d24"/>
    ${[0, 1, 2, 3, 4].map((i) => `<g opacity="${0.28 + i * 0.1}">
      <circle cx="${45 + i * 58}" cy="${52 + (i % 2) * 4}" r="3.2" fill="#f0dda0"/>
      <rect x="${40 + i * 58}" y="${50 + (i % 2) * 4}" width="10" height="2" fill="#f0dda0" opacity="0.35"/>
    </g>`).join("")}
    ${beam}
    ${trainBody}
    ${evacOverlay}
    ${single ? `<rect x="0" y="0" width="320" height="180" fill="#e3a93e" opacity="0.06"/>
      <text x="10" y="18" font-size="7" fill="#e3a93e" font-family="monospace">VUT · ALTERNANCE DES SENS</text>` : ""}
    ${closed ? `<rect x="0" y="0" width="320" height="180" fill="#e0605a" opacity="0.1"/>
      <text x="10" y="18" font-size="7" fill="#ff8a82" font-family="monospace">SECTION FERMÉE</text>` : ""}
    <text x="160" y="172" text-anchor="middle" font-size="5.4" fill="#526b79" font-family="monospace">
      ${escapeHtml(from?.code || seg.from)} → ${escapeHtml(to?.code || seg.to)} · ${seg.length} m
    </text>
    <rect x="0" y="0" width="320" height="180" fill="none" stroke="#000" stroke-width="16" opacity="0.25"/>
  </svg>`;
}

function depotScene(store, cam) {
  const slots = store.line?.depot ?? [];
  const trains = new Map(store.trains.filter((t) => t.yard_slot).map((t) => [t.yard_slot, t]));
  return `<svg viewBox="0 0 320 180" preserveAspectRatio="xMidYMid slice" role="img" aria-label="${escapeHtml(cam.label)}">
    <rect width="320" height="180" fill="#080f14"/>
    <rect x="8" y="8" width="304" height="164" fill="#0d171d" stroke="#263c49"/>
    <text x="18" y="22" font-size="7" letter-spacing="1.5" fill="#8fa8b6" font-family="monospace">DÉPÔT NORD · VUES GARAGES</text>
    ${slots.map((slot, i) => {
      const y = 38 + i * 24;
      const train = trains.get(slot.id);
      return `<g>
        <line x1="22" y1="${y + 8}" x2="298" y2="${y + 8}" stroke="#2a414d" stroke-width="8"/>
        <line x1="22" y1="${y + 8}" x2="298" y2="${y + 8}" stroke="#3d5b69" stroke-width="1" stroke-dasharray="5 4"/>
        ${train ? `<rect x="60" y="${y + 1}" width="196" height="14" rx="3" fill="#b9ccd6" stroke="#6d8b9b"/>
          ${trainWindows(66, y + 4, 184, 7, train.load || 0, `dep${i}`)}
          <text x="70" y="${y + 20}" font-size="6" fill="#d3e4ec" font-family="monospace">${escapeHtml(train.id)}</text>` : ""}
        <text x="24" y="${y + 20}" font-size="6" fill="#5d7887" font-family="monospace">${escapeHtml(slot.id)}</text>
      </g>`;
    }).join("")}
    <rect x="0" y="0" width="320" height="180" fill="none" stroke="#000" stroke-width="14" opacity="0.22"/>
  </svg>`;
}

function badgesFor(store, cam) {
  const out = [];
  if (cam.kind === "station") {
    const st = store.station(cam.station);
    if (!st) return out;
    if (st.security && st.security !== "NORMAL") out.push([`SÉCURITÉ ${st.security}`, "crit"]);
    if (st.access === "CLOSED") out.push(["ACCÈS FERMÉ", "crit"]);
    else if (st.access === "RESTRICTED") out.push(["ACCÈS RESTREINT", "warn"]);
    if (st.crowd > 85) out.push([`AFFLUENCE ${Math.round(st.crowd)} %`, "warn"]);
    const psd = st.systems?.[`psd${cam.voie}`] || "AUTO";
    if (psd !== "AUTO") out.push([`PSD V${cam.voie} ${psd}`, "warn"]);
    const train = stationTrains(store, st, cam.voie)[0];
    if (train) out.push([train.state === "DWELL" ? `${train.id} À QUAI` : `${train.id} EN APPROCHE`, "ok"]);
  } else if (cam.kind === "tunnel") {
    const seg = (store.line?.segments ?? []).find((s) => s.id === cam.segment);
    if (!seg) return out;
    if (seg.closed) out.push(["SECTION FERMÉE", "crit"]);
    if (seg.single_track) out.push(["VOIE UNIQUE", "warn"]);
    const inside = store.trains.filter((t) => t.in_service && t.phys >= seg.km0 && t.phys <= seg.km1);
    if (inside.some((t) => t.evacuation)) out.push(["ÉVACUATION", "crit"]);
    else if (inside.length) out.push([`${inside.length} RAME(S)`, "ok"]);
  }
  return out;
}

function feedHtml(store, cam) {
  const scene = cam.kind === "station" ? stationScene(store, cam)
    : cam.kind === "tunnel" ? tunnelScene(store, cam) : depotScene(store, cam);
  const badges = badgesFor(store, cam);
  return `<div class="cam-frame">
    ${scene}
    <div class="cam-scan"></div>
    <div class="cam-osd top"><span>${escapeHtml(cam.id)}</span><span class="cam-rec">● REC</span></div>
    <div class="cam-osd bottom">
      <span>${escapeHtml(cam.label)}</span>
      <span>${escapeHtml(store.sim?.clock || "--:--:--")} · ${escapeHtml(cam.sub || "")}</span>
    </div>
    <div class="cam-badges">${badges.map(([label, tone]) => `<span class="cam-badge ${tone}">${escapeHtml(label)}</span>`).join("")}</div>
  </div>`;
}

function cameraMeta(store, cam) {
  if (cam.kind === "station") {
    const st = store.station(cam.station);
    if (!st) return "";
    const train = stationTrains(store, st, cam.voie)[0];
    return `<div class="cam-kv"><span>Station</span><strong>${escapeHtml(st.name)}</strong></div>
      <div class="cam-kv"><span>Quai</span><strong>Voie ${cam.voie} · ${cam.voie === 1 ? "nord" : "sud"}</strong></div>
      <div class="cam-kv"><span>Affluence</span><strong class="${st.crowd > 85 ? "tone-danger" : ""}">${Math.round(st.crowd)} %</strong></div>
      <div class="cam-kv"><span>Accès</span><strong>${escapeHtml(st.access)}</strong></div>
      <div class="cam-kv"><span>PSD V${cam.voie}</span><strong>${escapeHtml(st.systems?.[`psd${cam.voie}`] || "AUTO")}</strong></div>
      <div class="cam-kv"><span>Rame visible</span><strong>${train ? `${escapeHtml(train.id)} · ${train.passengers} voy.` : "aucune"}</strong></div>`;
  }
  if (cam.kind === "tunnel") {
    const seg = (store.line?.segments ?? []).find((s) => s.id === cam.segment);
    if (!seg) return "";
    const inside = store.trains.filter((t) => t.in_service && t.phys >= seg.km0 && t.phys <= seg.km1);
    return `<div class="cam-kv"><span>Section</span><strong>${escapeHtml(seg.from)} → ${escapeHtml(seg.to)}</strong></div>
      <div class="cam-kv"><span>Longueur</span><strong>${Math.round(seg.length * 1000)} m</strong></div>
      <div class="cam-kv"><span>Limite</span><strong>${seg.limit} km/h</strong></div>
      <div class="cam-kv"><span>Mode</span><strong>${seg.closed ? "FERMÉE" : seg.single_track ? "VOIE UNIQUE" : "NORMAL"}</strong></div>
      <div class="cam-kv"><span>Rames engagées</span><strong>${inside.length ? inside.map((t) => t.id).join(", ") : "aucune"}</strong></div>
      <div class="cam-kv"><span>Évacuation</span><strong class="${inside.some((t) => t.evacuation) ? "tone-danger" : ""}">${inside.some((t) => t.evacuation) ? "EN COURS" : "aucune"}</strong></div>`;
  }
  const slots = store.line?.depot ?? [];
  const used = slots.filter((s) => s.train_id);
  return `<div class="cam-kv"><span>Voies</span><strong>${slots.length}</strong></div>
    <div class="cam-kv"><span>Rames garées</span><strong>${used.length}</strong></div>
    <div class="cam-kv"><span>Libres</span><strong>${slots.length - used.length}</strong></div>
    <div class="cam-kv"><span>Occupation</span><strong>${used.map((s) => s.train_id).join(", ") || "aucune"}</strong></div>`;
}

function updateWall(store, all, pageCams, selected, pages) {
  const clock = store.sim?.clock || "--:--:--";
  const live = root.querySelector(".cam-wall-live");
  if (live) live.innerHTML = `<span class="dot"></span> LIVE ${escapeHtml(clock)}`;
  const sections = store.kpi?.closed_sections ?? 0;
  const single = store.kpi?.single_track ?? 0;
  const evac = store.kpi?.tunnel_evacuations ?? 0;
  const counters = {
    sections: [sections, `${sections} section(s) fermée(s)`],
    single: [single, `${single} voie(s) unique(s)`],
    evac: [evac, `${evac} évacuation(s)`],
  };
  for (const [key, [value, text]] of Object.entries(counters)) {
    const node = root.querySelector(`[data-counter="${key}"]`);
    if (!node) continue;
    node.textContent = text;
    node.classList.toggle("crit", value > 0 && key !== "single");
    node.classList.toggle("warn", value > 0 && key === "single");
  }
  if (selected) {
    const feed = root.querySelector(".cam-detail-feed");
    if (feed) feed.innerHTML = feedHtml(store, selected);
    const meta = root.querySelector(".cam-detail-meta");
    if (meta) meta.innerHTML = cameraMeta(store, selected);
  } else {
    for (const btn of root.querySelectorAll(".cam-grid .cam-feed[data-cam]")) {
      const cam = pageCams.find((c) => c.id === btn.dataset.cam)
        || all.find((c) => c.id === btn.dataset.cam);
      if (cam) btn.innerHTML = feedHtml(store, cam);
    }
  }
  const strip = root.querySelector(".cam-filmstrip");
  if (strip && selected) {
    for (const thumb of strip.querySelectorAll(".cam-thumb[data-cam]")) {
      const cam = all.find((c) => c.id === thumb.dataset.cam);
      if (cam) thumb.innerHTML = feedHtml(store, cam);
    }
  }
  const pageLabel = root.querySelector(".cam-page");
  if (pageLabel && !selected) pageLabel.textContent = `${state.page + 1} / ${pages} · ${all.length} caméras`;
}

function paint(store) {
  if (!root || !store?.line) return;
  const active = document.activeElement;
  if (active && root.contains(active) && active.tagName === "SELECT") return;
  const all = filteredCams(store);
  const size = pageSize();
  const pages = Math.max(1, Math.ceil(all.length / size));
  state.page = Math.max(0, Math.min(state.page, pages - 1));
  const pageCams = all.slice(state.page * size, state.page * size + size);
  const selected = state.selected ? all.find((c) => c.id === state.selected) || camList(store).find((c) => c.id === state.selected) : null;
  const clock = store.sim?.clock || "--:--:--";
  const evac = store.kpi?.tunnel_evacuations ?? 0;
  const sections = store.kpi?.closed_sections ?? 0;
  const single = store.kpi?.single_track ?? 0;
  const sig = [state.filter, state.page, size, pages, selected?.id || "",
    ...pageCams.map((c) => c.id)].join("|");
  if (sig === signature && root.querySelector(".cam-wall")) {
    updateWall(store, all, pageCams, selected, pages);
    return;
  }
  signature = sig;

  root.innerHTML = `<div class="cam-wall">
    <header class="cam-wall-head">
      <div>
        <div class="cam-wall-title">MUR DE CAMÉRAS — LIGNE H</div>
        <div class="cam-wall-sub">Supervision des quais, tunnels et dépôt · ${all.length} caméras disponibles</div>
      </div>
      <div class="cam-wall-live"><span class="dot"></span> LIVE ${clock}</div>
      <div class="cam-wall-alerts">
        <span class="cam-counter ${sections ? "crit" : ""}" data-counter="sections">${sections} section(s) fermée(s)</span>
        <span class="cam-counter ${single ? "warn" : ""}" data-counter="single">${single} voie(s) unique(s)</span>
        <span class="cam-counter ${evac ? "crit" : ""}" data-counter="evac">${evac} évacuation(s)</span>
      </div>
      <div class="spacer"></div>
      <select class="select cam-jump" id="cam-jump" title="Aller à une caméra">
        <option value="">Aller à une caméra…</option>
        ${camList(store).map((c) => `<option value="${c.id}" ${selected?.id === c.id ? "selected" : ""}>${escapeHtml(c.label)}</option>`).join("")}
      </select>
      <button class="btn ghost tiny" data-fullscreen title="Plein écran">PLEIN ÉCRAN</button>
      <button class="btn ghost tiny" data-close title="Fermer (Échap)">✕</button>
    </header>
    <div class="cam-toolbar">
      <div class="cam-filters">
        ${FILTERS.map(([id, label]) => `<button class="cam-filter ${state.filter === id ? "active" : ""}" data-filter="${id}">${label}</button>`).join("")}
      </div>
      <div class="spacer"></div>
      ${selected ? `<span class="cam-page">${escapeHtml(selected.id)}</span>` : `<span class="cam-page">${state.page + 1} / ${pages} · ${all.length} caméras</span>`}
      ${selected ? `<button class="btn tiny ghost" data-back>← RETOUR AU MUR</button>` : `
        <button class="btn tiny ghost" data-page="-1" ${state.page === 0 ? "disabled" : ""}>←</button>
        <button class="btn tiny ghost" data-page="1" ${state.page >= pages - 1 ? "disabled" : ""}>→</button>`}
    </div>
    ${selected ? `
      <div class="cam-detail">
        <div class="cam-detail-feed">${feedHtml(store, selected)}</div>
        <aside class="cam-detail-side">
          <div class="cam-detail-title">${escapeHtml(selected.label)}</div>
          <div class="cam-detail-sub">${escapeHtml(selected.sub || "")}</div>
          <div class="cam-kv"><span>Caméra</span><strong>${escapeHtml(selected.id)}</strong></div>
          <div class="cam-detail-meta">${cameraMeta(store, selected)}</div>
          <div class="cam-detail-actions">
            <button class="btn tiny" data-prev>← PRÉCÉDENTE</button>
            <button class="btn tiny" data-next>SUIVANTE →</button>
          </div>
          <div class="reg-note">Flux synthétique temps réel : rames, voyageurs, affluence et perturbations sont issus du moteur de simulation.</div>
        </aside>
      </div>
      <div class="cam-filmstrip">
        ${all.slice(Math.max(0, all.findIndex((c) => c.id === selected.id) - 4),
          Math.max(0, all.findIndex((c) => c.id === selected.id) - 4) + 9)
          .map((c) => `<button class="cam-thumb ${c.id === selected.id ? "active" : ""}" data-cam="${c.id}">
            ${feedHtml(store, c)}</button>`).join("")}
      </div>` : `
      <div class="cam-grid">
        ${pageCams.map((cam) => `<button class="cam-feed" data-cam="${cam.id}" title="Ouvrir ${escapeHtml(cam.label)}">
          ${feedHtml(store, cam)}
        </button>`).join("") || `<div class="empty-state"><strong>Aucune caméra</strong>Ce filtre ne contient aucun flux.</div>`}
      </div>
      <footer class="cam-wall-foot">
        <span>Cliquez sur un flux pour l'agrandir · les images sont des vues de supervision simulées</span>
        <span class="spacer"></span>
        <span>${all.length} caméras · page ${state.page + 1}/${pages}</span>
      </footer>`}
  </div>`;
}

function schedule(store) {
  if (!root || scheduled) return;
  scheduled = true;
  requestAnimationFrame(() => {
    scheduled = false;
    paint(store);
  });
}

function onClick(event) {
  const close = event.target.closest("[data-close]");
  if (close) { closeCameras(); return; }
  const filter = event.target.closest("[data-filter]");
  if (filter) { state.filter = filter.dataset.filter; state.page = 0; state.selected = null; paint(currentStore); return; }
  const page = event.target.closest("[data-page]");
  if (page) { state.page += Number(page.dataset.page); state.selected = null; paint(currentStore); return; }
  const cam = event.target.closest("[data-cam]");
  if (cam) { state.selected = cam.dataset.cam; paint(currentStore); return; }
  const back = event.target.closest("[data-back]");
  if (back) { state.selected = null; paint(currentStore); return; }
  if (event.target.closest("[data-fullscreen]")) {
    // Le plein écran porte sur l'hôte stable : le mur est reconstruit à
    // chaque snapshot et sortirait sinon du mode plein écran.
    if (root?.requestFullscreen) root.requestFullscreen().catch(() => {});
    return;
  }
  if (event.target.closest("[data-prev]") || event.target.closest("[data-next]")) {
    const list = filteredCams(currentStore);
    const index = list.findIndex((c) => c.id === state.selected);
    if (index < 0) return;
    const delta = event.target.closest("[data-prev]") ? -1 : 1;
    const next = list[(index + delta + list.length) % list.length];
    if (next) { state.selected = next.id; paint(currentStore); }
  }
}

function onChange(event) {
  if (event.target.id !== "cam-jump") return;
  if (event.target.value) {
    state.selected = event.target.value;
    event.target.blur();
    paint(currentStore);
  }
}

export function openCameras(store) {
  closeCameras();
  currentStore = store;
  root = document.createElement("div");
  root.className = "cam-wall-overlay";
  document.body.appendChild(root);
  root.addEventListener("click", onClick);
  root.addEventListener("change", onChange);
  unsub = store.on("snapshot", () => schedule(store));
  paint(store);
}

export function closeCameras() {
  if (unsub) unsub();
  unsub = null;
  if (root) root.remove();
  root = null;
  currentStore = null;
  scheduled = false;
  signature = "";
  state = { ...state, selected: null, page: 0 };
}

export function isCameraWallOpen() {
  return Boolean(root);
}
