/* État applicatif : dernier instantané moteur + sélecteurs. */

export class Store {
  constructor(transport) {
    this.transport = transport;
    this.hello = null;
    this.snapshot = null;
    this.prev = null;
    this.connection = { state: "connecting", message: "Initialisation…" };
    this.receivedAt = 0;
    this._handlers = new Map();

    transport.on("hello", (hello) => {
      this.hello = hello;
      this.emit("hello", hello);
    });
    transport.on("snapshot", (snap) => this.apply(snap));
    transport.on("status", (status) => {
      this.connection = status;
      this.emit("status", status);
    });
  }

  on(event, fn) {
    if (!this._handlers.has(event)) this._handlers.set(event, new Set());
    this._handlers.get(event).add(fn);
    return () => this._handlers.get(event)?.delete(fn);
  }

  emit(event, data) {
    const set = this._handlers.get(event);
    if (set) for (const fn of set) {
      try { fn(data); } catch (err) { console.error("[pcc] store", event, err); }
    }
  }

  apply(snapshot) {
    this.prev = this.snapshot;
    this.snapshot = snapshot;
    this.receivedAt = performance.now();
    this.emit("snapshot", snapshot);
  }

  get line() { return this.snapshot?.line ?? null; }
  get sim() { return this.snapshot?.sim ?? null; }
  get kpi() { return this.snapshot?.kpi ?? {}; }
  get config() { return this.snapshot?.config ?? this.hello?.config ?? {}; }
  get trains() { return this.snapshot?.trains ?? []; }
  get alarms() { return this.snapshot?.alarms ?? []; }
  get incidents() { return this.snapshot?.incidents ?? []; }
  get comms() { return this.snapshot?.comms ?? []; }
  get journal() { return this.snapshot?.journal ?? []; }
  get history() { return this.snapshot?.history ?? []; }
  get equipmentAvailability() { return this.kpi.equipment_availability ?? 100; }

  train(id) { return this.trains.find((t) => t.id === id) ?? null; }
  station(id) { return this.line?.stations.find((s) => s.id === id) ?? null; }
  incident(id) { return this.incidents.find((i) => i.id === id) ?? null; }
  alarm(id) { return this.alarms.find((a) => a.id === id) ?? null; }

  equipment(id) {
    for (const station of this.line?.stations ?? []) {
      for (const eq of station.equipment) if (eq.id === id) return eq;
    }
    return this.switchEquipment(id);
  }

  switchEquipment(id) {
    const sw = (this.line?.switches ?? []).find((s) => `EQ-${s.id}` === id);
    if (!sw) return null;
    const defect = Boolean(sw.defect) || sw.state === "DEFECT";
    const state = defect ? "DEFECT" : sw.state === "LOCAL" ? "MAINT" : "OK";
    return {
      id, type: "switch", label: sw.name, station_id: null, state,
      meta: { switch: sw.id }, switch_state: sw.state, defect,
    };
  }

  equipmentList() {
    const rows = [];
    for (const station of this.line?.stations ?? []) {
      for (const eq of station.equipment) rows.push({ ...eq, station: station.name, stationId: station.id });
    }
    for (const sw of this.line?.switches ?? []) {
      rows.push({ ...this.switchEquipment(`EQ-${sw.id}`), station: "—", stationId: null });
    }
    return rows;
  }

  activeTrains() { return this.trains.filter((t) => !["GARAGE", "MAINTENANCE", "WITHDRAWN"].includes(t.state)); }
  lateTrains() { return this.activeTrains().filter((t) => t.delay > 60); }

  queryTrains(text) {
    const q = (text || "").trim().toLowerCase();
    const list = [...this.trains].sort((a, b) => a.id.localeCompare(b.id));
    if (!q) return list;
    return list.filter((t) =>
      t.id.toLowerCase().includes(q) ||
      (t.mission || "").toLowerCase().includes(q) ||
      (t.state_label || "").toLowerCase().includes(q) ||
      (t.next_station?.name || "").toLowerCase().includes(q));
  }

  pendingComms() { return this.comms.filter((m) => m.options?.length && m.status !== "ANSWERED"); }
  activeAlarms() { return this.alarms.filter((a) => a.state === "ACTIVE" || a.state === "ACKED"); }
  openIncidents() { return this.incidents.filter((i) => !["RÉSOLU", "CLÔTURÉ"].includes(i.state)); }

  modeLabel() {
    const mode = this.sim?.mode || this.hello?.config?.mode;
    return this.hello?.modes?.find((m) => m.id === mode)?.label || mode || "—";
  }

  startIso() {
    return this.sim?.start || this.hello?.config?.day_start || null;
  }
}
