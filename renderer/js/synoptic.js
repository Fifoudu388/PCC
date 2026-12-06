/* Synoptique ferroviaire interactif (SVG). */

import { clamp, fmtDelay, fmtDelayShort } from "./format.js";

const NS = "http://www.w3.org/2000/svg";
const X0 = 112;
const X1 = 1762;
const Y1 = 262;
const Y2 = 342;
const VB_W = 1880;
const VB_H = 480;
const DEPOT_TOP = 388;
const DEPOT_BOTTOM = 476;

function el(tag, attrs = {}, text) {
  const node = document.createElementNS(NS, tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value != null) node.setAttribute(key, value);
  }
  if (text != null) node.textContent = text;
  return node;
}

export class Synoptic {
  constructor(svg, { onSelect } = {}) {
    this.svg = svg;
    this.onSelect = onSelect || (() => {});
    this.line = null;
    this.stations = new Map();
    this.signals = new Map();
    this.switches = new Map();
    this.trainEls = new Map();
    this.slotEls = new Map();
    this.selection = { type: null, id: null };
    this.follow = false;
    this.layers = { labels: true, signals: true, details: true, depot: true };
    this.view = { k: 1, x: 0, y: 0 };
    this.drag = null;
    this.dragMoved = false;
    this._bindPointer();
  }

  x(km) { return X0 + (km / (this.line.length_m / 1000)) * (X1 - X0); }

  build(line) {
    this.line = line;
    this.svg.innerHTML = "";
    this.stations.clear();
    this.signals.clear();
    this.switches.clear();
    this.trainEls.clear();
    this.slotEls.clear();

    this.viewport = el("g", { id: "viewport" });
    this.svg.appendChild(this.viewport);

    const grid = el("g", { class: "layer" });
    for (let gx = 0; gx <= VB_W; gx += 80) {
      grid.appendChild(el("line", { x1: gx, y1: 0, x2: gx, y2: VB_H, stroke: "rgba(38,54,68,0.16)", "stroke-width": 0.5 }));
    }
    for (let gy = 0; gy <= VB_H; gy += 40) {
      grid.appendChild(el("line", { x1: 0, y1: gy, x2: VB_W, y2: gy, stroke: "rgba(38,54,68,0.16)", "stroke-width": 0.5 }));
    }
    this.viewport.appendChild(grid);

    this.viewport.appendChild(el("text", { class: "syn-caption", x: X0, y: 28 }, "SYNOPTIQUE DE LIGNE — DOUBLE VOIE"));
    this.viewport.appendChild(el("text", { class: "syn-caption", x: X1, y: 28, "text-anchor": "end" },
      `CANTONS ET SIGNAUX — ${line.station_count} STATIONS`));

    this.buildTurnbacks();
    this.buildDepot();
    this.buildRails();
    this.gSignals = el("g", { class: "layer" });
    this.viewport.appendChild(this.gSignals);
    this.buildSignals();
    this.gStations = el("g", {});
    this.viewport.appendChild(this.gStations);
    this.buildStations();
    this.gSwitches = el("g", {});
    this.viewport.appendChild(this.gSwitches);
    this.buildSwitches();
    this.gSections = el("g", {});
    this.viewport.appendChild(this.gSections);
    this.buildSections();
    this.gDetails = el("g", { class: "layer" });
    this.viewport.appendChild(this.gDetails);
    this.buildDetails();
    this.gTrains = el("g", {});
    this.viewport.appendChild(this.gTrains);

    this.applyLayers();
    this.applyView();
  }

  buildRails() {
    const rail = el("g", {});
    for (const y of [Y1, Y2]) {
      rail.appendChild(el("line", { x1: X0 - 46, y1: y, x2: X1 + 46, y2: y, class: "rail-bed" }));
      rail.appendChild(el("line", { x1: X0 - 46, y1: y, x2: X1 + 46, y2: y, class: "rail-line" }));
      rail.appendChild(el("line", {
        x1: X0 - 46, y1: y + 4, x2: X1 + 46, y2: y + 4,
        stroke: "#2b3e4a", "stroke-width": 0.9, "stroke-dasharray": "1 7",
      }));
    }
    // Sens de circulation
    for (let px = X0 + 120; px < X1; px += 320) {
      rail.appendChild(el("path", { class: "rail-direction", d: `M${px} ${Y1 - 15} l8 4 l-8 4 z`, opacity: 0.55 }));
      rail.appendChild(el("path", { class: "rail-direction", d: `M${px + 40} ${Y2 + 15} l-8 4 l8 4 z`, opacity: 0.55 }));
    }
    this.viewport.appendChild(el("text", { class: "syn-note", x: X0 - 44, y: Y1 - 34 }, "VOIE 1 — DIRECTION NORD"));
    this.viewport.appendChild(el("text", { class: "syn-note", x: X0 - 44, y: Y2 + 46 }, "VOIE 2 — DIRECTION SUD"));
    this.viewport.appendChild(rail);

    // Repères kilométriques
    const km = el("g", { class: "layer" });
    const totalKm = Math.round(this.line.length_m / 1000);
    for (let k = 1; k < totalKm; k++) {
      const px = this.x(k);
      km.appendChild(el("line", { x1: px, y1: Y2 + 26, x2: px, y2: Y2 + 32, class: "km-tick" }));
      if (k % 2 === 0) {
        km.appendChild(el("text", { x: px, y: Y2 + 42, class: "km-label", "text-anchor": "middle" }, `${k}`));
      }
    }
    this.viewport.appendChild(km);
  }

  buildTurnbacks() {
    const g = el("g", {});
    const north = el("path", {
      d: `M ${X1} ${Y1} C ${X1 + 62} ${Y1}, ${X1 + 62} ${Y2}, ${X1} ${Y2}`,
      class: "turnback-path", "data-turnback": "1",
    });
    const south = el("path", {
      d: `M ${X0} ${Y1} C ${X0 - 62} ${Y1}, ${X0 - 62} ${Y2}, ${X0} ${Y2}`,
      class: "turnback-path", "data-turnback": "-1",
    });
    g.appendChild(north);
    g.appendChild(south);
    g.appendChild(el("text", { class: "turnback-label", x: X1 + 68, y: Y1 - 8, "text-anchor": "end" }, "RETOURNEMENT NORD"));
    g.appendChild(el("text", { class: "turnback-label", x: X0 - 68, y: Y2 + 22 }, "RETOURNEMENT SUD"));
    this.turnbackEls = { 1: north, "-1": south };
    this.viewport.appendChild(g);
  }

  buildDepot() {
    this.gDepot = el("g", { class: "depot" });
    const left = X1 - 470;
    const right = X1 + 56;
    this.gDepot.appendChild(el("rect", { x: left, y: DEPOT_TOP, width: right - left, height: DEPOT_BOTTOM - DEPOT_TOP, class: "depot-frame", rx: 2 }));
    this.gDepot.appendChild(el("text", { class: "depot-title", x: left + 10, y: DEPOT_TOP + 15 }, "CENTRE DE MAINTENANCE — DÉPÔT NORD"));
    const slots = this.line.depot;
    const roadTop = DEPOT_TOP + 24;
    const gap = (DEPOT_BOTTOM - roadTop - 6) / Math.max(1, slots.length - 1);
    slots.forEach((slot, i) => {
      const y = roadTop + i * gap;
      const g = el("g", { class: "depot-slot" });
      g.appendChild(el("line", { x1: left + 88, y1: y, x2: right - 12, y2: y, class: "depot-road" }));
      g.appendChild(el("text", { class: "depot-label", x: left + 10, y: y + 3 }, `${slot.id} · ${slot.kind === "maintenance" ? "MAINT" : "GARAGE"}`));
      this.gDepot.appendChild(g);
      this.slotEls.set(slot.id, { y, left: left + 96, right: right - 14, g });
    });
    this.depotDyn = el("g", {});
    this.gDepot.appendChild(this.depotDyn);
    this.viewport.appendChild(this.gDepot);
  }

  buildSignals() {
    for (const sig of this.line.signals) {
      const y = sig.dir === 1 ? Y1 - 13 : Y2 + 13;
      const c = el("circle", { cx: this.x(sig.km), cy: y, r: 2.4, class: `signal ${sig.aspect}` });
      c.appendChild(el("title", {}, `${sig.id} — ${sig.dir === 1 ? "voie 1" : "voie 2"} — ${sig.aspect}`));
      this.gSignals.appendChild(c);
      this.signals.set(sig.id, c);
    }
  }

  buildStations() {
    const count = this.line.stations.length;
    this.line.stations.forEach((station, index) => {
      const px = this.x(station.km);
      const g = el("g", {
        class: `station interactive${station.is_terminus ? " terminus" : ""}`,
        "data-station": station.id,
      });
      const title = el("title", {}, `${station.name} (${station.code}) — affluence ${Math.round(station.crowd)} %`);
      g.appendChild(title);
      // Zone de clic large : la plaque seule (7 px) est difficile à viser.
      g.appendChild(el("rect", {
        x: px - 13, y: Y1 - 25, width: 26, height: (Y2 - Y1) + 50,
        class: "station-hit", rx: 1,
      }));
      g.appendChild(el("rect", {
        x: px - 3.5, y: Y1 - 23, width: 7, height: (Y2 - Y1) + 46,
        class: `station-plate${station.is_terminus ? " terminus" : ""}`, rx: 1,
      }));
      g.appendChild(el("line", { x1: px - 15, y1: Y1 - 23, x2: px + 15, y2: Y1 - 23, stroke: station.is_terminus ? "#70a0b8" : "#3d5666", "stroke-width": 1 }));
      g.appendChild(el("line", { x1: px - 15, y1: Y2 + 23, x2: px + 15, y2: Y2 + 23, stroke: station.is_terminus ? "#70a0b8" : "#3d5666", "stroke-width": 1 }));

      const anchor = index > count - 6 ? "end" : "start";
      const tier = index % 2 === 0 ? 30 : 54;
      const name = el("text", {
        class: `station-name${station.is_terminus ? " terminus" : ""}`,
        x: index > count - 6 ? -5 : 5,
        y: Y1 - tier,
        transform: `translate(${px}, 0) rotate(-45)`,
        "text-anchor": anchor,
      }, station.name);
      g.appendChild(name);

      const code = el("text", {
        class: "station-code", x: px, y: Y2 + 38, "text-anchor": "middle",
      }, station.code);
      g.appendChild(code);

      // Affluence
      g.appendChild(el("rect", { x: px + 9, y: Y2 + 14, width: 3.4, height: 28, class: "station-crowd-bg" }));
      const crowd = el("rect", { x: px + 9, y: Y2 + 14, width: 3.4, height: 10, class: "station-crowd" });
      g.appendChild(crowd);

      // Équipement en défaut
      const defect = el("circle", { cx: px - 10, cy: Y2 + 30, r: 2.6, class: "station-equip defect", display: "none" });
      g.appendChild(defect);
      const security = el("circle", { cx: px + 10, cy: Y1 - 27, r: 3.2, class: "station-security", display: "none" });
      g.appendChild(security);

      this.gStations.appendChild(g);
      this.stations.set(station.id, { g, crowd, defect, title, name, security });
    });
  }

  buildSwitches() {
    for (const sw of this.line.switches) {
      const px = this.x(sw.km);
      const py = Y1;
      const g = el("g", { class: "interactive", "data-equipment": `EQ-${sw.id}` });
      const title = el("title", {}, `${sw.name} — état ${sw.state}`);
      g.appendChild(title);
      g.appendChild(el("circle", { cx: px, cy: py, r: 10, class: "switch-hit" }));
      const shape = el("polygon", {
        points: `${px},${py - 5} ${px + 5},${py} ${px},${py + 5} ${px - 5},${py}`,
        class: `switch-shape ${sw.state}`,
      });
      shape.style.pointerEvents = "none";
      g.appendChild(shape);
      const label = el("text", { class: "switch-label", x: px, y: py - 10, "text-anchor": "middle" }, sw.id);
      label.style.pointerEvents = "none";
      g.appendChild(label);
      this.gSwitches.appendChild(g);
      this.switches.set(sw.id, { g, shape, label, title, state: sw.state });
    }
  }

  buildSections() {
    this.sectionEls = new Map();
    for (const seg of this.line.segments) {
      const a = this.x(seg.km0);
      const b = this.x(seg.km1);
      const top = el("line", { x1: a, y1: Y1, x2: b, y2: Y1, class: "section-band" });
      const bottom = el("line", { x1: a, y1: Y2, x2: b, y2: Y2, class: "section-band" });
      const label = el("text", {
        x: (a + b) / 2, y: (Y1 + Y2) / 2 - 4, "text-anchor": "middle",
        class: "section-tag",
      }, "");
      this.gSections.appendChild(top);
      this.gSections.appendChild(bottom);
      this.gSections.appendChild(label);
      this.sectionEls.set(seg.id, { top, bottom, label, mode: "" });
    }
  }

  buildDetails() {
    for (const seg of this.line.segments) {
      const mid = (seg.km0 + seg.km1) / 2;
      const text = el("text", {
        class: "segment-label", x: this.x(mid), y: (Y1 + Y2) / 2 + 3, "text-anchor": "middle",
      }, `${Math.round(seg.length * 1000)} m · ${seg.limit}`);
      this.gDetails.appendChild(text);
    }
  }

  applyLayers() {
    this.gDepot?.classList.toggle("layer-hidden", !this.layers.depot);
    this.gSignals?.classList.toggle("layer-hidden", !this.layers.signals);
    this.gDetails?.classList.toggle("layer-hidden", !this.layers.details);
    for (const { name, result } of this.stations.values()) {
      name.classList.toggle("layer-hidden", !this.layers.labels);
      // code et affluence restent visibles
    }
  }

  setLayer(name, visible) {
    this.layers[name] = visible;
    if (name === "depot") this.gDepot?.classList.toggle("layer-hidden", !visible);
    if (name === "signals") this.gSignals?.classList.toggle("layer-hidden", !visible);
    if (name === "details") this.gDetails?.classList.toggle("layer-hidden", !visible);
    if (name === "labels") {
      for (const { g } of this.stations.values()) {
        const nameEl = g.querySelector(".station-name");
        if (nameEl) nameEl.style.display = visible ? "" : "none";
      }
    }
  }

  setSelection(selection) {
    this.selection = selection || { type: null, id: null };
    for (const [id, { g }] of this.stations) {
      g.classList.toggle("selected", this.selection.type === "station" && this.selection.id === id);
    }
    for (const [id, g] of this.trainEls) {
      g.classList.toggle("selected", this.selection.type === "train" && this.selection.id === id);
    }
  }

  setFollow(enabled) {
    this.follow = enabled;
    for (const g of this.trainEls.values()) g.classList.remove("followed");
    if (enabled && this.selection.type === "train") {
      this.trainEls.get(this.selection.id)?.classList.add("followed");
    }
  }

  _trainGroup(id) {
    let g = this.trainEls.get(id);
    if (g) return g;
    g = el("g", { class: "train", "data-train": id });
    const title = el("title", {});
    g.appendChild(title);
    g.appendChild(el("rect", { class: "train-halo", x: -33, y: -13, width: 66, height: 26, rx: 3 }));
    g.appendChild(el("rect", { class: "train-body", x: -27, y: -9, width: 54, height: 18, rx: 2 }));
    g.appendChild(el("text", { class: "train-label", x: -22, y: 3 }, id));
    g.appendChild(el("text", { class: "train-delay", x: 25, y: 3, "text-anchor": "end" }, ""));
    this.gTrains.appendChild(g);
    this.trainEls.set(id, g);
    return g;
  }

  update(snapshot, prev, now, receivedAt) {
    if (!snapshot?.line) return;
    if (!this.line || this.line.station_count !== snapshot.line.station_count || this.line.length_m !== snapshot.line.length_m) {
      this.build(snapshot.line);
    }
    const alpha = Math.min(1, Math.max(0, (now - receivedAt) / 230));
    const prevById = new Map((prev?.trains ?? []).map((t) => [t.id, t]));
    const depotTrains = snapshot.line.depot.filter((s) => s.train_id);
    const shown = new Set();

    for (const train of snapshot.trains) {
      const inDepot = ["GARAGE", "MAINTENANCE"].includes(train.state);
      const g = this._trainGroup(train.id);
      g.style.display = inDepot ? "none" : "";
      if (inDepot) continue;
      shown.add(train.id);

      let km = train.phys;
      const before = prevById.get(train.id);
      if (before && before.dir === train.dir && Math.abs(train.phys - before.phys) < 0.8) {
        km = before.phys + (train.phys - before.phys) * alpha;
      }
      const px = clamp(this.x(km), X0 - 44, X1 + 44);
      const py = train.state === "TURNBACK" ? (Y1 + Y2) / 2 : (train.dir === 1 ? Y1 : Y2);
      g.setAttribute("transform", `translate(${px} ${py})`);

      const body = g.querySelector(".train-body");
      const label = g.querySelector(".train-label");
      const delay = g.querySelector(".train-delay");
      const halo = g.querySelector(".train-halo");
      const arrow = g.querySelector(".train-arrow");
      body.setAttribute("class", "train-body");
      label.setAttribute("class", "train-label");
      if (train.state === "IMMOBILIZED") { body.classList.add("IMMOBILIZED"); g.classList.add("immobilized"); } else g.classList.remove("immobilized");
      if (train.state === "STOPPED") body.classList.add("STOPPED");
      if (train.state === "TURNBACK") body.classList.add("TURNBACK");
      if (train.delay > 180) { body.classList.add("verylate"); label.classList.add("verylate"); }
      else if (train.delay > 60) { body.classList.add("late"); label.classList.add("late"); }
      if ((train.faults || []).length) body.classList.add("degraded");
      if (train.service_kind === "EMPTY") body.classList.add("EMPTY");
      if (train.service_kind === "TEST") body.classList.add("TEST");
      if (train.evacuation) body.classList.add("EVACUATION");
      delay.textContent = Math.abs(train.delay) < 10 ? "0" : fmtDelayShort(train.delay);
      delay.setAttribute("x", train.dir === 1 ? 25 : -25);
      delay.setAttribute("text-anchor", train.dir === 1 ? "end" : "start");

      if (arrow) arrow.remove();
      const arrowPath = el("path", {
        class: "train-arrow",
        d: train.dir === 1 ? "M29 -4 L35 0 L29 4 Z" : "M-29 -4 L-35 0 L-29 4 Z",
      });
      arrowPath.style.pointerEvents = "none";
      g.appendChild(arrowPath);

      g.querySelector("title").textContent =
        `${train.id} · mission ${train.mission || "—"} → ${train.destination || "—"}\n` +
        `${train.state_label} · ${Math.round(train.speed)} km/h · retard ${fmtDelay(train.delay)}\n` +
        `Mode ${train.drive_mode || "AUTO"} · prochaine station : ${train.next_station?.name || "—"}\n` +
        `Charge ${Math.round(train.load * 100)} %` +
        `${train.service_kind && train.service_kind !== "COMMERCIAL" ? ` — service ${train.service_kind}` : ""}` +
        `${train.evacuation ? " — ÉVACUATION TUNNEL" : ""}` +
        `${train.pcc_stop ? " — ARRÊT PCC ACTIF" : ""}${train.skip_station ? " — non-arrêt demandé" : ""}`;

      g.classList.toggle("selected", this.selection.type === "train" && this.selection.id === train.id);
      g.classList.toggle("followed", this.follow && this.selection.type === "train" && this.selection.id === train.id);
      g.classList.toggle("pcc-stop", Boolean(train.pcc_stop));
      g.classList.toggle("skip", Boolean(train.skip_station));
      g.classList.toggle("evacuation", Boolean(train.evacuation));
      g.classList.toggle("empty-service", train.service_kind === "EMPTY");
      g.classList.toggle("test-service", train.service_kind === "TEST");
      halo.setAttribute("class", "train-halo");
      void label;
    }

    for (const [id, g] of this.trainEls) {
      if (!shown.has(id)) g.style.display = "none";
    }

    // Dépôt
    this.depotDyn.innerHTML = "";
    for (const slot of snapshot.line.depot) {
      if (!slot.train_id) continue;
      const geo = this.slotEls.get(slot.id);
      if (!geo) continue;
      const tg = el("g", { class: "interactive", "data-train": slot.train_id });
      tg.appendChild(el("rect", {
        x: geo.left, y: geo.y - 5, width: Math.min(150, geo.right - geo.left), height: 10,
        rx: 1.5, class: "depot-train-box",
      }));
      tg.appendChild(el("text", {
        x: geo.left + 6, y: geo.y + 3, class: "depot-train-text",
      }, slot.train_id));
      this.depotDyn.appendChild(tg);
    }

    // Stations
    for (const station of snapshot.line.stations) {
      const entry = this.stations.get(station.id);
      if (!entry) continue;
      entry.crowd.setAttribute("height", Math.max(1, (station.crowd / 100) * 28));
      entry.crowd.setAttribute("y", Y2 + 14 + (28 - Math.max(1, (station.crowd / 100) * 28)));
      entry.crowd.setAttribute("class", `station-crowd${station.crowd > 85 ? " crit" : station.crowd > 65 ? " warn" : ""}`);
      const defects = (station.equipment || []).filter((e) => e.state !== "OK").length;
      entry.defect.setAttribute("display", defects ? "" : "none");
      entry.title.textContent = `${station.name} (${station.code}) — affluence ${Math.round(station.crowd)} %\n` +
        `Arrêt théorique ${station.dwell} s · ${defects} équipement(s) en défaut\n` +
        `Accès ${station.access} · PSD V1 ${station.systems?.psd1 || "AUTO"} · PSD V2 ${station.systems?.psd2 || "AUTO"}\n` +
        `${station.security && station.security !== "NORMAL" ? `SÉCURITÉ : ${station.security}` : "Sécurité normale"}`;
      entry.security.setAttribute("display", station.security && station.security !== "NORMAL" ? "" : "none");
    }

    // Signaux
    for (const sig of snapshot.line.signals) {
      const node = this.signals.get(sig.id);
      if (node && node.getAttribute("class") !== `signal ${sig.aspect}`) {
        node.setAttribute("class", `signal ${sig.aspect}`);
      }
    }

    // Sections en voie unique / fermeture / évacuation tunnel
    const evacSegments = new Set();
    for (const train of snapshot.trains) {
      if (!train.evacuation) continue;
      const seg = this.line.segments.find((s) => s.km0 <= train.phys && train.phys <= s.km1);
      if (seg) evacSegments.add(seg.id);
    }
    for (const seg of snapshot.line.segments) {
      const entry = this.sectionEls?.get(seg.id);
      if (!entry) continue;
      const mode = seg.closed ? "CLOSED" : seg.single_track ? "SINGLE" : "";
      const evac = evacSegments.has(seg.id);
      const key = `${mode}:${evac ? 1 : 0}`;
      if (entry.mode !== key) {
        entry.mode = key;
        const cls = `section-band ${mode}${evac ? " EVAC" : ""}`.trim();
        entry.top.setAttribute("class", cls);
        entry.bottom.setAttribute("class", cls);
        entry.label.textContent = evac ? "ÉVACUATION" : seg.closed ? "FERMÉE" : seg.single_track ? "VOIE UNIQUE" : "";
        entry.label.setAttribute("class", `section-tag ${mode}${evac ? " EVAC" : ""}`.trim());
      }
    }

    // Aiguillages
    for (const sw of snapshot.line.switches) {
      const entry = this.switches.get(sw.id);
      if (!entry) continue;
      if (entry.state !== sw.state || entry.defect !== Boolean(sw.defect)) {
        entry.state = sw.state;
        entry.defect = Boolean(sw.defect);
        entry.shape.setAttribute("class", `switch-shape ${sw.defect ? "DEFECT" : sw.state}`);
        entry.title.textContent = `${sw.name} — état ${sw.state}` +
          `${sw.defect ? " · défaut infrastructure" : ""}`;
      }
    }

    // Suivi
    if (this.follow && this.selection.type === "train") {
      const train = snapshot.trains.find((t) => t.id === this.selection.id);
      if (train && !["GARAGE", "MAINTENANCE"].includes(train.state)) {
        const px = this.x(train.phys);
        const py = train.dir === 1 ? Y1 : Y2;
        this.view.x = 940 - this.view.k * px;
        this.view.y = 240 - this.view.k * py;
        this._clampView();
        this.applyView();
      }
    }
  }

  // -- navigation --------------------------------------------------------
  applyView() {
    if (!this.viewport) return;
    const { k, x, y } = this.view;
    this.viewport.setAttribute("transform", `translate(${x} ${y}) scale(${k})`);
  }

  _clampView() {
    const { k } = this.view;
    this.view.x = clamp(this.view.x, 1680 - VB_W * k, 200);
    this.view.y = clamp(this.view.y, 400 - VB_H * k, 130);
  }

  _svgPoint(clientX, clientY) {
    const pt = this.svg.createSVGPoint();
    pt.x = clientX;
    pt.y = clientY;
    return pt.matrixTransform(this.svg.getScreenCTM().inverse());
  }

  zoomAt(factor, clientX, clientY) {
    const before = this.view.k;
    const after = clamp(before * factor, 0.9, 7);
    if (after === before) return;
    const point = this._svgPoint(clientX, clientY);
    this.view.x = point.x - (after / before) * (point.x - this.view.x);
    this.view.y = point.y - (after / before) * (point.y - this.view.y);
    this.view.k = after;
    this._clampView();
    this.applyView();
  }

  zoomBy(factor) {
    const rect = this.svg.getBoundingClientRect();
    this.zoomAt(factor, rect.left + rect.width / 2, rect.top + rect.height / 2);
  }

  fit() {
    this.view = { k: 1, x: 0, y: 0 };
    this.applyView();
  }

  focusKm(km, k = 2.6) {
    const px = this.x(km);
    this.view.k = k;
    this.view.x = 940 - k * px;
    this.view.y = 240 - k * ((Y1 + Y2) / 2);
    this._clampView();
    this.applyView();
  }

  viewPart(part) {
    const total = this.line.length_m / 1000;
    if (part === "sud") this.focusKm(total * 0.12, 2.8);
    else if (part === "nord") this.focusKm(total * 0.88, 2.8);
    else this.focusKm(total * 0.5, 2.4);
  }

  focusTrain(id) {
    const g = this.trainEls.get(id);
    if (!g) return;
    const match = /translate\(([-\d.]+) ([-\d.]+)\)/.exec(g.getAttribute("transform") || "");
    if (!match) return;
    const px = Number(match[1]);
    const py = Number(match[2]);
    this.view.k = Math.max(this.view.k, 2.2);
    this.view.x = 940 - this.view.k * px;
    this.view.y = 240 - this.view.k * py;
    this._clampView();
    this.applyView();
  }

  // -- interactions ------------------------------------------------------
  _bindPointer() {
    this.svg.addEventListener("click", (event) => {
      if (this.dragMoved) { this.dragMoved = false; return; }
      // Si le pointeur a été capturé pendant un déplacement, le navigateur
      // redirige le clic vers le SVG : on retombe sur la cible du pointerdown.
      const target = event.target === this.svg && this.downTarget ? this.downTarget : event.target;
      this.downTarget = null;
      const train = target.closest?.("[data-train]");
      const station = target.closest?.("[data-station]");
      const equipment = target.closest?.("[data-equipment]");
      if (train) this.onSelect({ type: "train", id: train.dataset.train });
      else if (station) this.onSelect({ type: "station", id: station.dataset.station });
      else if (equipment) this.onSelect({ type: "equipment", id: equipment.dataset.equipment });
      else this.onSelect({ type: null, id: null });
    });

    this.svg.addEventListener("wheel", (event) => {
      event.preventDefault();
      this.zoomAt(event.deltaY < 0 ? 1.18 : 1 / 1.18, event.clientX, event.clientY);
    }, { passive: false });

    this.svg.addEventListener("pointerdown", (event) => {
      if (event.button !== 0) return;
      this.drag = {
        x: event.clientX, y: event.clientY,
        startX: this.view.x, startY: this.view.y, moved: false,
        captured: false, pointerId: event.pointerId,
      };
      this.dragMoved = false;
      this.downTarget = event.target;
      // Pas de capture ici : elle retargerait le clic vers le SVG et
      // empêcherait l'ouverture des fiches. On capture au premier glissement.
    });

    this.svg.addEventListener("pointermove", (event) => {
      if (!this.drag) return;
      // Pointeur relâché hors du SVG sans capture : ne pas laisser un
      // déplacement fantôme actif au survol suivant.
      if (event.buttons === 0) {
        this.drag = null;
        this.dragMoved = false;
        this.downTarget = null;
        this.svg.parentElement?.classList.remove("dragging");
        return;
      }
      const dx = event.clientX - this.drag.x;
      const dy = event.clientY - this.drag.y;
      if (Math.abs(dx) + Math.abs(dy) > 4) {
        this.drag.moved = true;
        this.dragMoved = true;
        this.svg.parentElement.classList.add("dragging");
      }
      if (!this.drag.moved) return;
      if (!this.drag.captured && this.svg.setPointerCapture) {
        try { this.svg.setPointerCapture(this.drag.pointerId); this.drag.captured = true; } catch { /* pointeur déjà relâché */ }
      }
      const matrix = this.svg.getScreenCTM();
      if (!matrix) return;
      const scale = matrix.a || 1;
      this.view.x = this.drag.startX + dx / scale;
      this.view.y = this.drag.startY + dy / scale;
      this._clampView();
      this.applyView();
    });

    const end = () => {
      this.drag = null;
      this.svg.parentElement?.classList.remove("dragging");
      setTimeout(() => { this.dragMoved = false; this.downTarget = null; }, 0);
    };
    this.svg.addEventListener("pointerup", end);
    this.svg.addEventListener("pointercancel", end);
    // Filet de sécurité : un relâchement hors du SVG doit aussi terminer le drag.
    window.addEventListener("pointerup", end);
    window.addEventListener("pointercancel", end);
    window.addEventListener("blur", end);

    this.svg.addEventListener("dblclick", () => this.fit());
  }
}
