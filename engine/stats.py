"""Indicateurs d'exploitation, historiques et bilan de journee."""
from __future__ import annotations

import statistics
from collections import deque


class StatsCollector:
    def __init__(self, sim) -> None:
        self.sim = sim
        self.arrival_delays: deque = deque(maxlen=400)
        self.headway_samples: deque = deque(maxlen=200)
        self.history: list[dict] = []
        self.actions: list[dict] = []
        self.incidents_log: list[dict] = []
        self._last_sample = -999.0
        self.max_delay = 0.0
        self.day_start_t = sim.sim_seconds
        self.service_started = False
        self.stations_delays: dict[str, list] = {}

    def record_arrival(self, train, station, t: float) -> None:
        self.arrival_delays.append(round(train.delay, 1))
        self.stations_delays.setdefault(station.id, []).append(round(train.delay, 1))
        self.max_delay = max(self.max_delay, train.delay)

    def record_headway(self, direction: int, station_id: str, headway: float) -> None:
        if 20 < headway < 1800:
            self.headway_samples.append(headway)

    def record_action(self, text: str) -> None:
        self.actions.append({"t": round(self.sim.sim_seconds, 1),
                             "clock": self.sim.clock, "text": text})
        if len(self.actions) > 200:
            del self.actions[:-150]

    def record_incident(self, incident, resolved: bool) -> None:
        self.incidents_log.append({
            "id": incident.id, "type": incident.type, "title": incident.title,
            "severity": incident.severity, "created": incident.created_clock,
            "resolved": incident.resolved_clock, "resolved_ok": resolved,
            "impact": incident.impact,
        })
        if len(self.incidents_log) > 120:
            del self.incidents_log[:-100]

    # -- indicateurs ----------------------------------------------------
    def punctuality(self) -> float:
        if not self.arrival_delays:
            return 100.0
        ok = sum(1 for d in self.arrival_delays if d <= 60)
        return 100.0 * ok / len(self.arrival_delays)

    def average_delay(self) -> float:
        if not self.arrival_delays:
            return 0.0
        return statistics.fmean(self.arrival_delays)

    def average_headway(self) -> float:
        if not self.headway_samples:
            return 0.0
        recent = list(self.headway_samples)[-40:]
        return statistics.fmean(recent)

    def regularity(self, target: float) -> float:
        recent = [h for h in list(self.headway_samples)[-20:] if h < target * 2.4]
        if len(recent) < 3:
            return 100.0
        try:
            stdev = statistics.pstdev(recent)
        except statistics.StatisticsError:
            return 100.0
        return max(0.0, min(100.0, 100.0 * (1 - 1.7 * stdev / max(60.0, target))))

    def sample(self, dt: float) -> None:
        if self.sim.sim_seconds - self._last_sample < 20:
            return
        self._last_sample = self.sim.sim_seconds
        active = [t for t in self.sim.trains.values() if t.in_service]
        avg_delay = statistics.fmean([t.delay for t in active]) if active else 0.0
        self.history.append({
            "t": round(self.sim.sim_seconds, 1),
            "clock": self.sim.clock,
            "punctuality": round(self.punctuality(), 1),
            "regularity": round(self.regularity(self.sim.cfg.headway), 1),
            "delay": round(avg_delay, 0),
            "headway": round(self.average_headway(), 0),
            "in_service": len(active),
            "incidents": len(self.sim.incidents.active()),
            "alarms": self.sim.alarms.active_count(),
            "crowd": round(statistics.fmean([s.crowd for s in self.sim.net.stations]), 1),
        })
        if len(self.history) > 600:
            del self.history[:-480]

    # -- bilan ----------------------------------------------------------
    def build_report(self) -> dict:
        sim = self.sim
        kpi = sim.kpis()
        active = [t for t in sim.trains.values() if t.in_service]
        incidents = self.incidents_log
        resolved = [i for i in incidents if i["resolved_ok"]]
        worst = sorted(incidents, key=lambda i: {"CRITIQUE": 0, "DEFAUT": 1,
                                                 "ATTENTION": 2, "INFO": 3}.get(i["severity"], 4))
        station_rows = []
        for st in sim.net.stations:
            samples = self.stations_delays.get(st.id, [])
            if not samples:
                continue
            late = sum(1 for d in samples if d > 60)
            station_rows.append({
                "station": st.name, "samples": len(samples),
                "avg_delay": round(statistics.fmean(samples), 0),
                "late_pct": round(100 * late / len(samples), 1),
            })
        station_rows.sort(key=lambda r: -r["late_pct"])
        punct = self.punctuality()
        grade = "A"
        if punct < 95:
            grade = "B"
        if punct < 88:
            grade = "C"
        if punct < 78:
            grade = "D"
        if punct < 65:
            grade = "E"
        return {
            "day": sim.operating_day,
            "mode": sim.mode,
            "date": sim.date_str,
            "generated_at": sim.clock,
            "start": sim.start_dt.strftime("%H:%M"),
            "end": sim.now.strftime("%H:%M"),
            "punctuality": round(punct, 1),
            "regularity": round(self.regularity(sim.cfg.headway), 1),
            "avg_delay": round(self.average_delay(), 0),
            "max_delay": round(self.max_delay, 0),
            "avg_headway": round(self.average_headway(), 0),
            "target_headway": sim.cfg.headway,
            "in_service": kpi["in_service"],
            "fleet": kpi["fleet"],
            "km": kpi["km"],
            "passengers": sim.stats.total_passengers(),
            "incidents": len(incidents),
            "incidents_resolved": len(resolved),
            "incidents_open": len(sim.incidents.active()),
            "alarms": sim.alarms.active_count(),
            "equipment_availability": kpi["equipment_availability"],
            "actions": self.actions[-40:],
            "incident_list": worst[:20],
            "stations": station_rows[:8],
            "grade": grade,
            "notes": [
                "Régularité calculée sur la dispersion des intervalles de départ.",
                "Ponctualité : arrivées à quai dans une tolérance de 60 s.",
                "Les incidents ouverts à la clôture restent à traiter.",
            ],
        }

    def total_passengers(self) -> int:
        return sum(t.passengers_carried for t in self.sim.trains.values())

    # -- sauvegarde -----------------------------------------------------
    def export(self) -> dict:
        return {
            "arrival_delays": list(self.arrival_delays),
            "headway_samples": list(self.headway_samples),
            "history": self.history[-480:],
            "actions": self.actions,
            "incidents_log": self.incidents_log,
            "max_delay": self.max_delay,
            "service_started": self.service_started,
            "stations_delays": {k: v[-60:] for k, v in self.stations_delays.items()},
        }

    def import_data(self, data: dict) -> None:
        self.arrival_delays = deque(data.get("arrival_delays", []), maxlen=400)
        self.headway_samples = deque(data.get("headway_samples", []), maxlen=200)
        self.history = data.get("history", [])
        self.actions = data.get("actions", [])
        self.incidents_log = data.get("incidents_log", [])
        self.max_delay = data.get("max_delay", 0.0)
        self.service_started = data.get("service_started", True)
        self.stations_delays = data.get("stations_delays", {})
        self._last_sample = self.sim.sim_seconds

    def reset_day(self) -> None:
        self.arrival_delays.clear()
        self.headway_samples.clear()
        self.history.clear()
        self.actions.clear()
        self.incidents_log.clear()
        self.stations_delays.clear()
        self.max_delay = 0.0
        self._last_sample = -999.0
