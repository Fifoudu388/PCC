"""Modele d'une rame automatique : cinematique, etats, plan de mission."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from .network import TRAIN_LENGTH_M

# Etats de circulation
RUNNING = "RUNNING"
DWELL = "DWELL"
TURNBACK = "TURNBACK"
STOPPED = "STOPPED"
GARAGE = "GARAGE"
MAINTENANCE = "MAINTENANCE"
WITHDRAWN = "WITHDRAWN"
IMMOBILIZED = "IMMOBILIZED"

STATE_LABELS = {
    RUNNING: "EN CIRCULATION",
    DWELL: "À QUAI",
    TURNBACK: "EN RETOURNEMENT",
    STOPPED: "ARRÊT – CANTON OCCUPÉ",
    GARAGE: "EN GARAGE",
    MAINTENANCE: "EN MAINTENANCE",
    WITHDRAWN: "HORS SERVICE",
    IMMOBILIZED: "IMMOBILISÉE",
}


@dataclass
class Train:
    id: str
    idx_fleet: int
    dir: int = 1
    phys: float = 0.0                     # position (km depuis terminus sud)
    speed: float = 0.0                    # m/s
    state: str = GARAGE
    mission: str = ""
    destination: str = ""
    service_no: int = 0
    service_kind: str = "COMMERCIAL"   # COMMERCIAL | EMPTY | TEST
    service_from: str | None = None    # parcours sur mesure
    service_to: str | None = None
    service_complete: bool = False
    evacuation: str | None = None      # TUNNEL quand une évacuation est en cours
    prev_station: str | None = None
    next_idx: int | None = None
    plan: list = field(default_factory=list)
    delay: float = 0.0
    dwell_left: float = 0.0
    dwell_base: float = 20.0
    turnback_left: float = 0.0
    hold_until: float = 0.0
    hold_reason: str = ""
    load: float = 0.15
    doors: str = "CLOSED"                 # CLOSED | OPEN
    tech: dict = field(default_factory=lambda: {
        "traction": "OK", "doors": "OK", "comms": "OK", "braking": "OK", "hvac": "OK",
    })
    speed_factor: float = 1.0
    dwell_extra: float = 0.0
    blocked: bool = False
    speed_override: float | None = None
    drive_mode: str = "AUTO"             # AUTO | MANUAL | DEGRADED
    skip_station: str | None = None      # non-arrêt demandé par le PCC
    pcc_stop: bool = False               # arrêt d'urgence télécommandé
    pcc_stop_reason: str = ""
    odometer: float = 0.0
    trips: int = 0
    passengers: int = 0
    passengers_carried: int = 0
    waiting_authority: bool = False
    waiting_schedule: bool = False
    pending_turnback: bool = False
    history: list = field(default_factory=list)
    withdrawn: bool = False
    op_state: str = "OK"                  # OK | DEGRADED | FAULT
    yard_slot: str | None = None
    created_at: float = 0.0
    last_arrival: float | None = None
    last_departure: float | None = None
    scheduled_departure: float | None = None
    actual_departure: float | None = None
    total_delay_samples: int = 0

    # -- helpers ------------------------------------------------------------
    @property
    def sign(self) -> int:
        """Sens de parcours : +1 vers le nord (voie 1), -1 vers le sud (voie 2)."""
        return 1 if self.dir == 1 else -1

    @property
    def position_m(self) -> float:
        return self.phys * 1000.0

    @property
    def state_label(self) -> str:
        return STATE_LABELS.get(self.state, self.state)

    @property
    def in_service(self) -> bool:
        return self.state not in (GARAGE, MAINTENANCE, WITHDRAWN)

    def add_history(self, t: float, text: str, kind: str = "info") -> None:
        self.history.append({"t": t, "text": text, "kind": kind})
        if len(self.history) > 40:
            del self.history[:-40]

    def to_dict(self, stations: dict, current_time: str, sim_t: float) -> dict:
        nxt = stations.get(self.next_idx) if self.next_idx is not None else None
        prev = stations.get(self.prev_station) if self.prev_station else None
        nxt = nxt.to_dict() if nxt is not None else None
        prev = prev.to_dict() if prev is not None else None
        plan_head = self.plan[0] if self.plan else None
        return {
            "id": self.id,
            "mission": self.mission,
            "destination": self.destination,
            "service_no": self.service_no,
            "service_kind": self.service_kind,
            "service_from": self.service_from,
            "service_to": self.service_to,
            "service_complete": self.service_complete,
            "boarding": self.service_kind == "COMMERCIAL",
            "evacuation": self.evacuation,
            "at_station": self.state in (DWELL, TURNBACK) and self.prev_station is not None,
            "dir": self.dir,
            "phys": round(self.phys, 4),
            "speed": round(self.speed * 3.6, 1),
            "state": self.state,
            "state_label": self.state_label,
            "op_state": self.op_state,
            "delay": round(self.delay, 0),
            "dwell_left": round(self.dwell_left, 1) if self.state == DWELL else 0,
            "turnback_left": round(self.turnback_left, 1) if self.state == TURNBACK else 0,
            "load": round(self.load, 3),
            "passengers": self.passengers,
            "doors": self.doors,
            "tech": self.tech,
            "prev_station": prev,
            "next_station": nxt,
            "next_idx": self.next_idx,
            "planned_departure": plan_head["dep"] if plan_head else None,
            "scheduled_departure": self.scheduled_departure,
            "actual_departure": self.actual_departure,
            "hold_until": self.hold_until if self.hold_until > sim_t else None,
            "hold_reason": self.hold_reason or None,
            "waiting_authority": self.waiting_authority,
            "waiting_schedule": self.waiting_schedule,
            "blocked": self.blocked,
            "odometer": round(self.odometer / 1000.0, 1),
            "trips": self.trips,
            "passengers_carried": self.passengers_carried,
            "speed_factor": round(self.speed_factor, 2),
            "drive_mode": self.drive_mode,
            "skip_station": self.skip_station,
            "pcc_stop": self.pcc_stop,
            "pcc_stop_reason": self.pcc_stop_reason or None,
            "yard_slot": self.yard_slot,
            "withdrawn": self.withdrawn,
            "history": self.history[-12:],
            "plan": self.plan[:40],
            "faults": [k for k, v in self.tech.items() if v != "OK"],
        }

    # -- circulation --------------------------------------------------------
    def step(self, dt: float, sim, leader_gap: float, next_station, limit_kmh: int) -> list[dict]:
        """Avance la rame de dt secondes simulees. Retourne les evenements bruts."""
        events: list[dict] = []
        t = sim.sim_seconds

        if self.state in (GARAGE, MAINTENANCE, WITHDRAWN):
            self.speed = 0.0
            return events
        if self.pcc_stop and self.state != IMMOBILIZED:
            # Arrêt d'urgence télécommandé : freinage immédiat puis maintien
            # de la rame à l'arrêt jusqu'à l'autorisation de reprise.
            if self.state == RUNNING:
                self.speed = max(0.0, self.speed - 1.4 * dt)
                self.phys += self.sign * self.speed * dt / 1000.0
                self.odometer += self.speed * dt
                if self.speed <= 0.05:
                    self.speed = 0.0
                    self.state = STOPPED
                    self.waiting_authority = True
                    events.append({"kind": "train_pcc_stopped", "train": self.id})
            else:
                self.speed = 0.0
                self.waiting_authority = self.state == DWELL
            return events
        if self.state == IMMOBILIZED:
            self.speed = 0.0
            self.dwell_left = max(0.0, self.dwell_left - dt)
            return events

        if self.state == TURNBACK:
            self.speed = 0.0
            self.turnback_left -= dt
            if self.turnback_left <= 0:
                previous = self.dir
                self.dir = 3 - self.dir
                terminus = sim.net.north if previous == 1 else sim.net.south
                self.phys = terminus.km
                self.next_idx = terminus.idx + self.sign
                self.state = DWELL
                self.dwell_base = 20.0
                self.dwell_left = 20.0
                self.doors = "OPEN"
                self.trips += 1
                self.pending_turnback = False
                sim.begin_trip(self, t, initial_delay=max(0.0, self.delay), first_dwell=self.dwell_left)
                self.add_history(t, "Retournement terminé, nouvelle mission", "ok")
                events.append({"kind": "train_turnback_done", "train": self.id})
            return events

        if self.state == DWELL:
            self.speed = 0.0
            if self.service_complete:
                # Parcours sur mesure terminé : la rame reste à quai et attend
                # une nouvelle instruction PCC (nouveau service ou retrait).
                self.waiting_authority = False
                self.waiting_schedule = False
                self.dwell_left = 0.0
                return events
            self.dwell_left = max(0.0, self.dwell_left - dt)
            if self.dwell_left > 0:
                self.waiting_authority = False
                self.waiting_schedule = False
                return events
            station_now = sim.net.station(self.prev_station) if self.prev_station else None
            if station_now is not None and not self.withdrawn:
                earliest = sim.departure_not_before(station_now, self.dir)
                if t < earliest and self.delay < 180:
                    self.waiting_schedule = True
                    self.waiting_authority = False
                    return events
            if t < self.hold_until:
                self.waiting_authority = True
                self.waiting_schedule = False
                return events
            if leader_gap < sim.min_departure_gap:
                self.waiting_authority = True
                self.waiting_schedule = False
                return events
            if self.blocked:
                self.waiting_authority = True
                self.waiting_schedule = False
                return events
            self.waiting_authority = False
            self.waiting_schedule = False
            self._depart(sim, t, events)
            return events

        if self.state == STOPPED:
            self.speed = 0.0
            if self.blocked:
                return events
            if leader_gap > sim.min_departure_gap * 1.5:
                self.state = RUNNING
                self.add_history(t, "Autorisation de mouvement reçue", "ok")
                events.append({"kind": "train_resumed", "train": self.id})
            return events

        # --- RUNNING ---
        if self.blocked:
            self.state = STOPPED
            self.speed = 0.0
            self.add_history(t, "Arrêt : condition de sécurité", "warn")
            return events
        if next_station is None:
            return events

        target_km = next_station.km
        dist_to_stop = (target_km - self.phys) * self.sign * 1000.0
        if dist_to_stop <= 2.0 and self.speed < 1.8:
            self.phys = target_km
            self.speed = 0.0
            self._arrive_station(sim, t, next_station, events)
            return events

        mode_factor = {"MANUAL": 0.88, "DEGRADED": 0.72}.get(self.drive_mode, 1.0)
        vmax = min(limit_kmh / 3.6, 22.2) * self.speed_factor * mode_factor
        if self.speed_override:
            vmax = min(vmax, self.speed_override / 3.6)
        vmax *= sim.global_speed_factor

        gap_limit = leader_gap - 25.0
        v_sep = math.sqrt(max(0.0, 2 * 1.05 * max(0.0, gap_limit))) if gap_limit < 900 else vmax
        v_brake = math.sqrt(max(0.0, 2 * 1.05 * max(0.0, dist_to_stop - 1.5)))
        v_target = min(vmax, v_sep, v_brake)

        if self.speed < v_target:
            self.speed = min(v_target, self.speed + 1.0 * dt)
        else:
            self.speed = max(v_target, self.speed - 1.15 * dt)
        if self.speed < 0.05:
            self.speed = 0.0
            if leader_gap < 120 and dist_to_stop > 8:
                self.state = STOPPED
                self.waiting_authority = True
                events.append({"kind": "train_held_signal", "train": self.id})
                return events

        self.phys += self.sign * self.speed * dt / 1000.0
        self.odometer += self.speed * dt
        return events

    # -- etapes -------------------------------------------------------------
    def _arrive_station(self, sim, t: float, station, events: list[dict]) -> None:
        self.state = DWELL
        self.doors = "OPEN"
        self.skip_station = None
        self.waiting_authority = False
        self.last_arrival = t
        self.prev_station = station.id
        planned = None
        if self.plan and self.plan[0]["station"] == station.id:
            planned = self.plan.pop(0)
        if planned:
            self.delay = t - planned["arr"]
            self.scheduled_departure = planned["dep"]
        else:
            self.scheduled_departure = t + station.dwell
        self.total_delay_samples += 1
        dwell = station.dwell + sim.dwell_extra_for(station) + self.dwell_extra
        if self.tech.get("doors") == "FAULT":
            dwell += 25
        elif self.tech.get("doors") == "ISOLATED":
            dwell += 8
        if station.is_terminus:
            dwell += 10
        dwell += {"MANUAL": 4.0, "DEGRADED": 8.0}.get(self.drive_mode, 0.0)
        # Régulation automatique du temps d'arrêt (ATO) : une rame en retard
        # réduit son arrêt, une rame en avance le laisse s'écouler.
        if self.delay > 20:
            dwell -= min(12.0, (self.delay - 20) * 0.30)
        elif self.delay < -20:
            dwell += 6.0
        dwell = max(12.0, dwell)
        if not sim.station_is_served(station):
            dwell = 3.0
            self.doors = "CLOSED"
        elif sim.psd_closed(station, self.dir):
            # Portes palières condamnées ou en défaut : sans échange voyageurs.
            dwell = 3.0
            self.doors = "CLOSED"
        self.dwell_base = dwell
        self.dwell_left = dwell
        self.load = sim.compute_load(self, station)
        self.passengers = int(self.load * sim.capacity)
        if self.service_kind == "COMMERCIAL":
            self.passengers_carried += int(self.load * sim.capacity * 0.25)
        else:
            # Rame vide ou en essai : aucun échange voyageurs.
            dwell = 3.0
            self.doors = "CLOSED"
            self.load = 0.0
            self.passengers = 0
        custom_end = bool(self.service_to and station.id == self.service_to)
        if custom_end:
            # Fin de parcours : la rame reste à quai, portes fermées, sans
            # échange voyageurs jusqu'à une nouvelle instruction PCC.
            self.service_complete = True
            self.next_idx = None
            dwell = 25.0
            self.doors = "CLOSED"
            self.destination = station.code
            self.load = 0.0
            self.passengers = 0
            self.add_history(t, f"Fin de service sur mesure à {station.name}", "ok")
        self.next_idx = self.next_idx if custom_end else station.idx + self.sign
        self.pending_turnback = station.is_terminus and not custom_end
        if not custom_end and station.is_terminus and (self.next_idx < 0 or self.next_idx > sim.net.last_idx):
            self.next_idx = station.idx - self.sign
        self.add_history(t, f"Arrivée {station.name} — retard {self.delay:+.0f} s",
                         "warn" if self.delay > 60 else "info")
        events.append({"kind": "train_arrived", "train": self.id, "station": station.id,
                       "delay": self.delay})
        sim.on_train_arrival(self, station, t)

    def _depart(self, sim, t: float, events: list[dict]) -> None:
        if self.service_complete:
            return
        station = sim.net.station(self.prev_station) if self.prev_station else None
        self.actual_departure = t
        self.last_departure = t
        self.doors = "CLOSED"
        if self.plan and station and self.plan[0]["station"] == station.id:
            self.plan.pop(0)
        if station and station.is_terminus and self.pending_turnback:
            self.state = TURNBACK
            penalty = sim.turnback_penalty(station, self.dir)
            self.turnback_left = 55.0 + penalty
            self.phys = station.km + self.sign * 0.055
            self.add_history(t, f"Retournement en cours ({self.turnback_left:.0f} s)", "info")
            events.append({"kind": "train_turnback_start", "train": self.id,
                           "station": station.id, "duration": self.turnback_left})
            sim.on_train_turnback(self, station, t)
            return
        self.state = RUNNING
        self.trips += 1
        if self.next_idx is None or not (0 <= self.next_idx <= sim.net.last_idx):
            candidate = (station.idx + self.sign) if station else 0
            self.next_idx = max(0, min(sim.net.last_idx, candidate))
        nxt = sim.net.stations[self.next_idx]
        self.add_history(t, f"Départ {station.name if station else ''} → {nxt.name if nxt else ''}", "info")
        events.append({"kind": "train_departed", "train": self.id,
                       "station": station.id if station else None,
                       "next": nxt.id if nxt else None})
        sim.on_train_departure(self, station, t)
