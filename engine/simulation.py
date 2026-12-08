"""Moteur de simulation : exploitation d'une ligne de metro automatique."""
from __future__ import annotations

import math
import random
import time as _time
from datetime import datetime, timedelta
from collections import deque

from .config import Config, CROWD_PROFILES, PHASES
from .network import Network, TRAIN_LENGTH_M
from .fleet import (Train, RUNNING, DWELL, TURNBACK, STOPPED, GARAGE,
                    MAINTENANCE, WITHDRAWN, IMMOBILIZED)
from .alarms import AlarmManager
from .comms import CommsManager
from .incidents import IncidentManager
from .operations import OperationsCenter
from .stats import StatsCollector

CAPACITY = 560
SIM_DT = 0.25               # pas de simulation (s)
SERVICE_END_GRACE = 25 * 60

# Horaires : marge de marche et temps de retournement modélisés dans le plan.
PLAN_MARGIN = 1.05
TURNBACK_BASE = 55.0
POST_TURNBACK_DWELL = 20.0
TERMINUS_EXTRA_DWELL = 10.0
SERVICE_FIRST_INSERTION = 30.0

# Systèmes de station télécommandables depuis le PCC.
STATION_SYSTEM_STATES = {
    "psd1": ("AUTO", "OPEN", "CLOSED"),
    "psd2": ("AUTO", "OPEN", "CLOSED"),
    "escalators": ("NORMAL", "STOP"),
    "lifts": ("NORMAL", "STOP"),
    "lighting": ("NORMAL", "ECO", "NIGHT"),
    "hvac": ("NORMAL", "ECO", "OFF"),
    "info": ("NORMAL", "MESSAGE", "OFF"),
}

SYSTEM_LABELS = {
    "psd1": "Portes palières voie 1", "psd2": "Portes palières voie 2",
    "escalators": "Escaliers mécaniques", "lifts": "Ascenseurs",
    "lighting": "Éclairage", "hvac": "Climatisation", "info": "Information voyageurs",
}


def trapezoid_speed(dist_m: float, elapsed: float, vmax: float,
                    accel: float = 1.0, brake: float = 1.05) -> float:
    """Vitesse d'un profil trapézoïdal à l'instant ``elapsed`` (m/s)."""
    dist_m = max(dist_m, 1.0)
    elapsed = max(0.0, elapsed)
    da = vmax * vmax / (2 * accel)
    db = vmax * vmax / (2 * brake)
    if da + db <= dist_m:
        t_acc = vmax / accel
        t_cruise = (dist_m - da - db) / vmax
        if elapsed <= t_acc:
            return accel * elapsed
        if elapsed <= t_acc + t_cruise:
            return vmax
        return max(0.0, brake * (t_acc + t_cruise + vmax / brake - elapsed))
    vpk = math.sqrt(2 * dist_m * accel * brake / (accel + brake))
    t_acc = vpk / accel
    t_dec = vpk / brake
    if elapsed <= t_acc:
        return accel * elapsed
    return max(0.0, brake * (t_acc + t_dec - elapsed))


class Simulation:
    def __init__(self, cfg: Config, data_dir: str = "data") -> None:
        self.cfg = cfg
        self.data_dir = data_dir
        self.rng = random.Random(cfg.seed)
        self.net = Network(cfg.station_count)
        self.start_dt = cfg.start_dt()
        end_h, end_m = (int(x) for x in cfg.day_end.split(":"))
        self.end_dt = self.start_dt.replace(hour=end_h, minute=end_m, second=0)
        if self.end_dt <= self.start_dt:
            self.end_dt += timedelta(days=1)
        self.sim_seconds = 0.0
        self.speed = 1
        self.paused = True
        self.day_finished = False
        self.report = None
        self.seq = 0
        self.started_at = _time.time()
        self.capacity = CAPACITY
        self.min_departure_gap = 95.0
        self.global_speed_factor = 1.0
        self.tick_count = 0
        self.operating_day = 1
        self.mode = cfg.mode
        self.training_notes: list[dict] = []

        self.trains: dict[str, Train] = {}
        self.traffic: dict[str, float] = {}
        self.last_departures: dict[str, float] = {}
        self.headways: dict[str, deque] = {}
        self.journal: deque = deque(maxlen=400)
        self.events_out: deque = deque(maxlen=600)
        self.planned_insertions: list[dict] = []
        self.withdrawal_plan: list[dict] = []
        self._last_condition_scan = 0.0
        self._last_autosave = 0.0
        self._alarm_keys_active: set[str] = set()
        self._headway_log: dict[str, float] = {}
        self.pending_save = None

        self.alarms = AlarmManager(self)
        self.comms = CommsManager(self)
        self.incidents = IncidentManager(self)
        self.stats = StatsCollector(self)
        self.ops = OperationsCenter(self)

        self._create_fleet()
        self._setup_service()
        self.log("info", "system", f"Session initialisée — mode {self.mode}")
        self.paused = False

    # ------------------------------------------------------------------
    # Horloge et phases
    # ------------------------------------------------------------------
    @property
    def now(self) -> datetime:
        return self.start_dt + timedelta(seconds=self.sim_seconds)

    @property
    def clock(self) -> str:
        return self.now.strftime("%H:%M:%S")

    @property
    def date_str(self) -> str:
        return self.now.strftime("%d/%m/%Y")

    @property
    def day_elapsed(self) -> float:
        return max(0.0, self.sim_seconds)

    def phase(self) -> tuple[str, str]:
        tod = self.now.time()
        for key, label, start, end in PHASES:
            if start <= tod < end:
                return key, label
        return "off_peak", "EXPLOITATION"

    def phase_multiplier(self) -> float:
        key, _ = self.phase()
        profile = CROWD_PROFILES.get(self.cfg.crowd_profile, CROWD_PROFILES["normal"])
        factor = profile["base"]
        if key in ("morning_peak", "evening_peak"):
            factor = profile["peak"]
        elif key in ("startup", "evening"):
            factor *= 0.72
        elif key in ("shutdown", "preparation"):
            factor *= 0.25
        if key in ("morning_peak", "evening_peak") and self.cfg.difficulty == "exigeant":
            factor *= 1.12
        return factor

    # ------------------------------------------------------------------
    # Flotte et mise en service
    # ------------------------------------------------------------------
    def _create_fleet(self) -> None:
        n = self.cfg.fleet_size
        for k in range(n):
            tid = f"M{k + 1:03d}"
            train = Train(id=tid, idx_fleet=k,
                          tech={"traction": "OK", "doors": "OK", "comms": "OK",
                                "braking": "OK", "hvac": "OK"})
            self.trains[tid] = train
        reserve = list(self.trains.values())[self.cfg.in_service:]
        slots = [s for s in self.net.depot_slots if s.kind == "garage"]
        for train in reserve:
            train.state = GARAGE
            train.phys = self.net.north.km - 0.35
            train.dir = 2
            train.mission = ""
        for train, slot in zip(reserve, slots):
            slot.train_id = train.id
            slot.state = "OCCUPIED"
            train.yard_slot = slot.id

    def _setup_service(self) -> None:
        cfg = self.cfg
        service_trains = list(self.trains.values())[:cfg.in_service]
        auto = cfg.auto_service and cfg.mode in ("full_day", "custom")
        if auto:
            # Mise en service alternée nord/sud : chaque sens reçoit une rame
            # tous les ``headway`` secondes, l'alternance évite d'attendre un
            # demi-tour complet avant d'ouvrir le sens opposé.
            interval = max(60.0, float(cfg.headway))
            for k, train in enumerate(service_trains):
                terminus = "north" if k % 2 == 0 else "south"
                self.planned_insertions.append({
                    "time": SERVICE_FIRST_INSERTION + k * interval / 2.0,
                    "train": train.id, "terminus": terminus,
                    "label": f"Mise en service — terminus {terminus}",
                })
            self.log("info", "exploitation",
                     f"Mise en service progressive : {len(self.planned_insertions)} rames, "
                     f"un départ toutes les {interval / 2:.0f} s en alternance nord/sud")
        else:
            timeline, cycle = self._cycle_timeline()
            count = max(1, len(service_trains))
            for k, train in enumerate(service_trains):
                self._place_train_at_phase(train, (k + 0.5) * cycle / count, timeline)
            self.stats.service_started = True
            self.log("info", "exploitation",
                     f"{cfg.in_service} rames en ligne — intervalle cible {cfg.headway} s")
            self.log("info", "exploitation",
                     f"Prise de service équilibrée : cycle théorique {cycle:.0f} s, "
                     f"intervalle moyen {cycle / count:.0f} s")

        # Etat initial selon le mode.
        if cfg.mode == "disrupted":
            self._seed_disrupted()
        elif cfg.mode == "incident":
            self._seed_incident_mode()
        elif cfg.mode == "training":
            self._seed_training()
        elif cfg.demo:
            self._seed_demo()

    def _cycle_timeline(self) -> tuple[list[dict], float]:
        """Décrit un cycle complet (aller, retournement, retour) en secondes.

        Chaque entrée est un intervalle ``run``, ``dwell`` ou ``turnback``. La
        grille sert à répartir les rames à la prise de service : les phases sont
        espacées d'un cycle / nombre de rames, donc les intervalles restent
        réguliers dès la première minute, retournements compris.
        """
        timeline: list[dict] = []
        stations = self.net.stations
        last = self.net.last_idx
        t = 0.0

        # Aller nord : départ du terminus sud à t = 0.
        for i in range(last):
            seg = self.net.segment_between(i, i + 1)
            run = max(1.0, seg.run_time if seg else 60.0) * PLAN_MARGIN
            timeline.append({"kind": "run", "dir": 1, "from": i, "to": i + 1,
                             "start": t, "end": t + run})
            t += run
            if i + 1 == last:
                dwell = stations[i + 1].dwell + TERMINUS_EXTRA_DWELL
                timeline.append({"kind": "dwell", "dir": 1, "station": i + 1,
                                 "start": t, "end": t + dwell, "pre_turnback": True})
                t += dwell
                timeline.append({"kind": "turnback", "station": i + 1, "from_dir": 1,
                                 "start": t, "end": t + TURNBACK_BASE})
                t += TURNBACK_BASE
                timeline.append({"kind": "dwell", "dir": 2, "station": i + 1,
                                 "start": t, "end": t + POST_TURNBACK_DWELL,
                                 "pre_turnback": False})
                t += POST_TURNBACK_DWELL
            else:
                dwell = stations[i + 1].dwell + 2
                timeline.append({"kind": "dwell", "dir": 1, "station": i + 1,
                                 "start": t, "end": t + dwell, "pre_turnback": False})
                t += dwell

        # Retour sud depuis le terminus nord.
        for i in range(last, 0, -1):
            seg = self.net.segment_between(i, i - 1)
            run = max(1.0, seg.run_time if seg else 60.0) * PLAN_MARGIN
            timeline.append({"kind": "run", "dir": 2, "from": i, "to": i - 1,
                             "start": t, "end": t + run})
            t += run
            if i - 1 == 0:
                dwell = stations[i - 1].dwell + TERMINUS_EXTRA_DWELL
                timeline.append({"kind": "dwell", "dir": 2, "station": i - 1,
                                 "start": t, "end": t + dwell, "pre_turnback": True})
                t += dwell
                timeline.append({"kind": "turnback", "station": i - 1, "from_dir": 2,
                                 "start": t, "end": t + TURNBACK_BASE})
                t += TURNBACK_BASE
                timeline.append({"kind": "dwell", "dir": 1, "station": i - 1,
                                 "start": t, "end": t + POST_TURNBACK_DWELL,
                                 "pre_turnback": False})
                t += POST_TURNBACK_DWELL
            else:
                dwell = stations[i - 1].dwell + 2
                timeline.append({"kind": "dwell", "dir": 2, "station": i - 1,
                                 "start": t, "end": t + dwell, "pre_turnback": False})
                t += dwell
        return timeline, t

    def _place_train_at_phase(self, train: Train, phase: float,
                              timeline: list[dict]) -> None:
        """Positionne une rame sur le cycle théorique à la phase demandée."""
        cycle = timeline[-1]["end"] if timeline else 1.0
        phase = phase % cycle
        entry = timeline[-1]
        for item in timeline:
            if item["start"] <= phase < item["end"]:
                entry = item
                break
        now = self.sim_seconds
        elapsed = max(0.0, phase - entry["start"])
        remaining = max(0.0, entry["end"] - phase)

        train.withdrawn = False
        train.blocked = False
        train.hold_until = 0.0
        train.speed_override = None
        train.op_state = "OK"
        train.speed_factor = 1.0
        train.dwell_extra = 0.0
        train.delay = 0.0
        train.service_no = train.idx_fleet + 1
        train.pending_turnback = False

        if entry["kind"] == "run":
            i0, i1 = entry["from"], entry["to"]
            station0 = self.net.stations[i0]
            station1 = self.net.stations[i1]
            duration = max(0.001, entry["end"] - entry["start"])
            fraction = min(1.0, max(0.0, elapsed / duration))
            train.dir = entry["dir"]
            train.phys = station0.km + fraction * (station1.km - station0.km)
            train.prev_station = station0.id
            train.next_idx = i1
            train.state = RUNNING
            train.doors = "CLOSED"
            train.dwell_left = 0.0
            train.speed = self._initial_speed(train, station0, station1, elapsed)
            train.mission = self.mission_code(train)
            train.destination = self.net.terminus_for(train.dir).code
            self.begin_trip(train, now - elapsed, first_dwell=0.0)
            if train.plan:
                train.plan.pop(0)          # la station de départ est déjà franchie
            train.scheduled_departure = train.plan[0]["dep"] if train.plan else None
            key = f"{station0.id}:{train.dir}"
            previous = self.last_departures.get(key)
            if previous is None or now - elapsed > previous:
                self.last_departures[key] = now - elapsed
            train.add_history(now, f"En ligne entre {station0.name} et {station1.name}", "info")
        elif entry["kind"] == "dwell":
            station = self.net.stations[entry["station"]]
            train.dir = entry["dir"]
            train.phys = station.km
            train.prev_station = station.id
            train.state = DWELL
            train.doors = "OPEN"
            train.dwell_left = remaining
            train.dwell_base = station.dwell + (
                TERMINUS_EXTRA_DWELL if entry.get("pre_turnback") else 0)
            train.speed = 0.0
            if entry.get("pre_turnback"):
                # Arrêt au terminus avant retournement : pas encore de plan.
                train.pending_turnback = True
                train.next_idx = station.idx - train.sign
                train.plan = []
                train.scheduled_departure = now + remaining
            else:
                train.next_idx = station.idx + train.sign
                self.begin_trip(train, now - elapsed,
                                first_dwell=remaining + elapsed)
            train.mission = self.mission_code(train)
            train.destination = self.net.terminus_for(train.dir).code
            train.load = self.compute_load(train, station)
            train.passengers = int(train.load * self.capacity)
            train.add_history(now, f"À quai {station.name}", "info")
        else:
            station = self.net.stations[entry["station"]]
            train.dir = entry["from_dir"]
            train.phys = station.km
            train.prev_station = station.id
            train.next_idx = station.idx - train.sign
            train.state = TURNBACK
            train.turnback_left = remaining
            train.doors = "CLOSED"
            train.speed = 0.0
            train.plan = []
            train.mission = self.mission_code(train)
            train.destination = self.net.terminus_for(train.dir).code
            train.add_history(now, f"Retournement en cours — {station.name}", "info")

    def _initial_speed(self, train: Train, station0, station1, elapsed: float) -> float:
        """Vitesse cohérente avec la phase de marche (profil trapézoïdal)."""
        dist = abs(station1.km - station0.km) * 1000.0
        limit = min(self.net.speed_limit_between(station0.km, station1.km) / 3.6, 22.2)
        limit *= train.speed_factor
        nominal = trapezoid_speed(dist, elapsed, max(1.0, limit))
        remaining = abs((station1.km - train.phys) * 1000.0)
        braking = math.sqrt(max(0.0, 2 * 1.05 * max(0.0, remaining - 2.0)))
        return max(0.0, min(nominal, braking, limit))

    def _place_train(self, train: Train, k: int) -> None:
        """Compatibilité : place une rame sur la grille de cycle."""
        timeline, cycle = self._cycle_timeline()
        self._place_train_at_phase(
            train, (k + 0.5) * cycle / max(1, self.cfg.in_service), timeline)

    def mission_code(self, train: Train) -> str:
        service = train.service_no or (train.idx_fleet + 1)
        if train.service_kind == "TEST":
            return f"TEST{service:02d}"
        suffix = f"{'N' if train.dir == 1 else 'S'}"
        if train.service_kind == "EMPTY":
            suffix += "V"
        return f"H{service:02d}{suffix}"

    def service_destination(self, train: Train) -> str:
        if train.service_to:
            station = self.net.by_id.get(train.service_to)
            if station:
                return station.code
        return self.net.terminus_for(train.dir).code

    def _insert_train(self, train: Train, silent: bool = False,
                      terminus: str = "north") -> bool:
        """Fait entrer une rame en service commercial depuis un terminus."""
        if train.state not in (GARAGE, MAINTENANCE, WITHDRAWN):
            return False
        station = self.net.south if terminus == "south" else self.net.north
        train.dir = 1 if terminus == "south" else 2
        train.next_idx = 1 if terminus == "south" else self.net.last_idx - 1
        train.prev_station = station.id
        train.phys = station.km
        train.state = DWELL
        train.dwell_base = 25.0
        train.dwell_left = 35.0
        train.doors = "OPEN"
        train.withdrawn = False
        train.blocked = False
        train.speed = 0.0
        train.delay = 0.0
        train.service_no = (train.idx_fleet + 1)
        train.service_kind = "COMMERCIAL"
        train.service_from = None
        train.service_to = None
        train.service_complete = False
        train.evacuation = None
        train.mission = self.mission_code(train)
        train.destination = self.net.terminus_for(train.dir).code
        train.yard_slot = None
        for slot in self.net.depot_slots:
            if slot.train_id == train.id:
                slot.train_id = None
                slot.state = "FREE"
        self.begin_trip(train, self.sim_seconds, first_dwell=train.dwell_left)
        self.stats.service_started = True
        train.add_history(self.sim_seconds, f"Entrée en service commercial — {station.name}", "ok")
        self.journal.append({"t": self.sim_seconds, "clock": self.clock, "kind": "traffic",
                             "source": "EXPLOITATION",
                             "text": f"{train.id} — entrée en service commercial à {station.name} "
                                     f"(mission {train.mission})"})
        if not silent:
            self.comms.create("EXPLOITATION", "système", "INFO",
                              f"{train.id} : mise en service effective à {station.name}, "
                              f"mission {train.mission}.")
            self.emit("train_inserted", {"train": train.id})
        return True

    def _send_to_depot(self, train: Train) -> None:
        slot = next((s for s in self.net.depot_slots if s.train_id is None and s.kind == "garage"), None)
        train.state = GARAGE if slot else WITHDRAWN
        train.withdrawn = True
        train.speed = 0.0
        train.doors = "CLOSED"
        train.evacuation = None
        train.service_kind = "COMMERCIAL"
        train.service_from = None
        train.service_to = None
        train.service_complete = False
        train.pcc_stop = False
        train.pcc_stop_reason = ""
        if slot:
            slot.train_id = train.id
            slot.state = "OCCUPIED"
            train.yard_slot = slot.id
            train.phys = self.net.north.km - 0.35
        train.add_history(self.sim_seconds, "Retrait du service — acheminée au dépôt", "warn")
        self.journal.append({"t": self.sim_seconds, "clock": self.clock, "kind": "traffic",
                             "source": "EXPLOITATION",
                             "text": f"{train.id} — retirée du service commercial"})
        self.emit("train_withdrawn", {"train": train.id})

    # -- scénarios initiaux ---------------------------------------------
    def _seed_disrupted(self) -> None:
        trains = [t for t in self.trains.values() if t.in_service]
        if len(trains) >= 6:
            bad = trains[3]
            bad.speed_factor = 0.62
            bad.op_state = "DEGRADED"
            bad.tech["traction"] = "DEFECT"
            bad.delay = 145
            bad.add_history(self.sim_seconds, "Défaut de traction signalé avant la prise de service", "warn")
            self.incidents.create("traction_defect", train=bad, seeded=True)
            blocked = trains[9]
            blocked.delay = 95
        seg = self.net.segments[len(self.net.segments) // 2]
        seg.restriction = 40
        self.incidents.create("power_anomaly", segment=seg, seeded=True)
        st = self.net.stations[6]
        st.crowd = 88
        self.incidents.create("crowding", station=st, seeded=True)
        self.comms.create("RÉGULATION", "exploitation", "ATTENTION",
                          "Prise de service sur un réseau déjà perturbé : une rame dégradée, "
                          "une restriction de vitesse et une affluence forte sont signalées.")
        self.log("warn", "exploitation", "Mode horaires perturbés : retards et anomalies présents à la prise de service")

    def _seed_incident_mode(self) -> None:
        trains = [t for t in self.trains.values() if t.in_service]
        if len(trains) >= 8:
            imm = trains[4]
            imm.state = IMMOBILIZED
            imm.speed = 0.0
            imm.blocked = True
            imm.tech["doors"] = "FAULT"
            imm.op_state = "FAULT"
            imm.dwell_left = 900
            imm.add_history(self.sim_seconds, "Immobilisation : porte bloquée, voyageur signalé", "error")
            self.incidents.create("immobilization", train=imm, seeded=True)
            self.incidents.create("door_fault", train=trains[11], seeded=True)
        sw = next((s for s in self.net.switches if s.kind == "turnback"), None)
        if sw:
            sw.state = "DEFECT"
            sw.penalty = 80
            self.incidents.create("switch_failure", switch=sw, seeded=True)
        self.comms.create("SUPERVISION", "technique", "CRITIQUE",
                          "Deux incidents majeurs en cours sur la ligne. Priorité : dégager la rame immobilisée.")
        self.log("error", "exploitation", "Mode incidents : rame immobilisée, retournement nord dégradé")

    def _seed_training(self) -> None:
        self.comms.create("FORMATEUR", "système", "INFO",
                          "Bienvenue en mode entraînement. Les alertes expliquent les conséquences de vos choix. "
                          "Commencez par consulter la liste des rames et la régularité.")
        self.training_notes.append({"t": self.sim_seconds, "text": "Session d'entraînement démarrée"})
        self.log("info", "formation", "Mode entraînement actif — aides contextuelles disponibles")

    def _seed_demo(self) -> None:
        self.comms.create("PCC", "système", "INFO",
                          "Sauvegarde de démonstration chargée. Le trafic est établi, "
                          "les alarmes actives sont visibles dans le panneau de droite.")
        self.log("info", "system", "Données de démonstration initialisées")

    # ------------------------------------------------------------------
    # Horaires / missions
    # ------------------------------------------------------------------
    def begin_trip(self, train: Train, t: float, initial_delay: float = 0.0,
                    first_dwell: float | None = None) -> None:
        """Construit le plan de mission à partir de la station courante.

        ``train.next_idx`` désigne la station à venir : l'indice courant est donc
        ``next_idx - sign``. Le plan doit démarrer sur cette station, sinon il est
        décalé d'un arrêt et les retards deviennent incohérents dès le départ.
        """
        idx = train.next_idx
        if idx is None or idx < 0 or idx > self.net.last_idx:
            idx = self.net.index_of.get(train.prev_station or self.net.north.id,
                                        self.net.last_idx)
        current_idx = idx - train.sign
        if not 0 <= current_idx <= self.net.last_idx:
            current_idx = self.net.index_of.get(
                train.prev_station or self.net.north.id,
                min(max(current_idx, 0), self.net.last_idx))
        station = self.net.stations[current_idx]
        end_idx = self.net.index_of.get(train.service_to) if train.service_to else None
        plan = self._build_plan(station, current_idx, train.dir, t, initial_delay,
                                first_dwell, end_idx=end_idx)
        train.plan = plan
        train.mission = self.mission_code(train)
        train.destination = self.service_destination(train)
        train.scheduled_departure = plan[0]["dep"] if plan else None

    def _build_plan(self, from_station, from_idx: int, direction: int,
                    start_t: float, initial_delay: float = 0.0,
                    first_dwell: float | None = None,
                    end_idx: int | None = None) -> list[dict]:
        plan: list[dict] = []
        t = start_t
        margin = PLAN_MARGIN  # marge horaire de régulation
        dwell = from_station.dwell + 2 if first_dwell is None else first_dwell
        dep = t + dwell
        sign = 1 if direction == 1 else -1
        stop_idx = end_idx if end_idx is not None else (self.net.last_idx if sign == 1 else 0)
        plan.append({"station": from_station.id, "idx": from_idx,
                     "arr": t - initial_delay, "dep": dep - initial_delay})
        idx = from_idx
        cursor = dep
        while 0 <= idx + sign <= self.net.last_idx:
            if (sign == 1 and idx + sign > stop_idx) or (sign == -1 and idx + sign < stop_idx):
                break
            nxt = self.net.stations[idx + sign]
            seg = self.net.segment_between(idx, idx + sign)
            arr = cursor + ((seg.run_time * margin) if seg else 60.0)
            plan.append({"station": nxt.id, "idx": idx + sign,
                         "arr": arr - initial_delay,
                         "dep": arr + nxt.dwell + 2 - initial_delay})
            cursor = arr + nxt.dwell + 2
            idx += sign
        return plan

    def nominal_cycle_time(self) -> float:
        one_way = sum(s.run_time for s in self.net.segments) + sum(s.dwell for s in self.net.stations)
        return 2 * one_way + 2 * 55

    def trains_required(self) -> int:
        return max(4, math.ceil(self.nominal_cycle_time() / max(60, self.cfg.headway)))

    # ------------------------------------------------------------------
    # Boucle de simulation
    # ------------------------------------------------------------------
    def tick(self, real_dt: float) -> None:
        if self.paused or self.day_finished:
            return
        real_dt = min(0.5, max(0.001, real_dt))
        total = real_dt * self.speed
        substeps = max(1, min(160, int(math.ceil(total / SIM_DT))))
        dt = total / substeps
        for _ in range(substeps):
            self.step(dt)
        self.global_speed_factor = 1.0
        self.tick_count += 1

    def step(self, dt: float) -> None:
        self.sim_seconds += dt
        self._update_crowds(dt)
        self._process_service_plan()
        self.incidents.tick(dt)
        self.comms.tick(dt)
        self.ops.tick(dt)
        self._move_trains(dt)
        self._update_signals()
        self.stats.sample(dt)
        self._scan_conditions()
        if self.sim_seconds - self._last_autosave > 90:
            self._last_autosave = self.sim_seconds
            self.pending_save = True
        if self.cfg.mode in ("full_day", "custom", "training") and not self.day_finished:
            if self.now >= self.end_dt:
                self._finish_day()

    def _process_service_plan(self) -> None:
        if self.planned_insertions:
            due = [p for p in self.planned_insertions if p["time"] <= self.sim_seconds]
            for item in due:
                train = self.trains.get(item["train"])
                self.planned_insertions.remove(item)
                if train and train.state in (GARAGE, MAINTENANCE):
                    self._insert_train(train, terminus=item.get("terminus", "north"))
        # Retraits de fin de service
        departure_deadline = (self.end_dt - self.start_dt).total_seconds() - 22 * 60
        if (self.cfg.mode in ("full_day", "custom")
                and self.sim_seconds >= departure_deadline
                and not self.withdrawal_plan):
            active = [t for t in self.trains.values() if t.in_service]
            for k, train in enumerate(active):
                if k < max(0, len(active) - 4):
                    self.withdrawal_plan.append({"time": self.sim_seconds + k * 75.0,
                                                 "train": train.id})
            self.log("warn", "exploitation",
                     "Fin de service : retrait progressif des rames programmé")
            self.comms.create("EXPLOITATION", "exploitation", "ATTENTION",
                              "Fin de service : les rames sont retirées progressivement. "
                              "Assurez les dernières missions jusqu'aux terminus.")
        if self.withdrawal_plan:
            due = [p for p in self.withdrawal_plan if p["time"] <= self.sim_seconds]
            for item in due:
                self.withdrawal_plan.remove(item)
                train = self.trains.get(item["train"])
                if train and train.in_service and not train.withdrawn:
                    train.withdrawn = True
                    train.add_history(self.sim_seconds, "Retrait demandé — terminus nord", "warn")
                    self.log("info", "traffic", f"{train.id} — retrait de fin de service demandé")

    def _update_crowds(self, dt: float) -> None:
        mult = self.phase_multiplier()
        hour = self.now.hour + self.now.minute / 60
        for st in self.net.stations:
            base = 10 + 26 * st.crowd_weight * mult
            if st.kind == "correspondance":
                base *= 1.15
            if st.kind == "evenement":
                base *= 1.15 + 0.35 * math.sin(self.sim_seconds / 900 + st.idx)
            if st.access_state == "RESTRICTED":
                base *= 0.7
            elif st.access_state == "CLOSED" or st.security != "NORMAL":
                base = 0.0
            if st.systems.get("escalators") == "STOP" or st.systems.get("lifts") == "STOP":
                base *= 1.07
            if st.systems.get("hvac") == "OFF":
                base *= 1.04
            if self.incidents.has("crowding", station=st):
                base *= 1.32
            target = max(0.0, min(100.0, base + self.rng.gauss(0, 1.5)))
            st.crowd += (target - st.crowd) * min(1.0, dt / 45.0)
            st.crowd = max(0.0, min(100.0, st.crowd))
            st.dwell_penalty = max(0.0, (st.crowd - 55) / 10.0) * 2.4

    def departure_not_before(self, station, direction: int) -> float:
        """Régulation par intervalle : espacement minimal au départ d'un quai."""
        prev = self.last_departures.get(f"{station.id}:{direction}")
        if prev is None:
            return 0.0
        return prev + self.cfg.headway * 0.88

    def dwell_extra_for(self, station) -> float:
        if station.access_state == "CLOSED":
            return 0.0
        return station.dwell_penalty

    def station_is_served(self, station) -> bool:
        return station.access_state != "CLOSED" and station.security == "NORMAL"

    def psd_closed(self, station, direction: int) -> bool:
        if station.systems.get(f"psd{direction}") == "CLOSED":
            return True
        eq = next((e for e in station.equipment
                   if e.type == "psd" and e.meta.get("voie") == direction), None)
        return bool(eq and eq.state == "DEFECT")

    def boarding_allowed(self, station, direction: int) -> bool:
        return self.station_is_served(station) and not self.psd_closed(station, direction)

    def compute_load(self, train: Train, station) -> float:
        if train.service_kind != "COMMERCIAL":
            return 0.0
        if not self.boarding_allowed(station, train.dir):
            return train.load
        alight = 0.28 + 0.25 * (1 - train.load)
        stay = max(0.0, train.load - alight)
        boarding = (station.crowd / 100.0) * 0.62 * self.phase_multiplier() ** 0.5
        boarding *= 0.55 if train.dir == 1 else 0.48
        load = stay + boarding + self.rng.gauss(0, 0.02)
        return max(0.02, min(1.18, load))

    # ------------------------------------------------------------------
    # Circulation
    # ------------------------------------------------------------------
    def _move_trains(self, dt: float) -> None:
        gaps = self._leader_gaps()
        # Sections évacuées : plus aucune rame ne peut entrer, et celles qui
        # seraient dans le même tunnel sont retenues.
        evac_segments: set[str] = set()
        for train in self.trains.values():
            if train.evacuation and train.in_service:
                seg = self.net.segment_at(train.phys)
                if seg:
                    evac_segments.add(seg.id)
        # Réservation de la voie unique : le sens déjà engagé garde la priorité.
        for seg in self.net.segments:
            if not seg.single_track:
                seg.single_dir = None
                continue
            occupants = [t for t in self.trains.values()
                         if t.in_service and seg.km0 < t.phys < seg.km1]
            if occupants:
                seg.single_dir = occupants[0].dir
            elif seg.single_dir is not None:
                near = any(t.in_service and seg.km0 - 0.35 <= t.phys <= seg.km1 + 0.35
                           for t in self.trains.values())
                if not near:
                    seg.single_dir = None

        for train in self.trains.values():
            if train.state in (GARAGE, MAINTENANCE, WITHDRAWN):
                continue
            self._maybe_skip(train)
            next_station = (self.net.stations[train.next_idx]
                            if train.next_idx is not None and 0 <= train.next_idx <= self.net.last_idx
                            else None)
            limit = self.net.speed_limit_between(train.phys, next_station.km if next_station else train.phys)
            gap = gaps.get(train.id, 10000.0)

            approach = None
            if next_station is not None and train.prev_station:
                prev = self.net.by_id.get(train.prev_station)
                if prev is not None:
                    approach = self.net.segment_between(prev.idx, next_station.idx)
            if approach is None:
                approach = self.net.segment_at(train.phys)
            if approach is not None and train.state not in (TURNBACK, IMMOBILIZED):
                if train.sign == 1:
                    entry_dist = (approach.km0 - train.phys) * 1000.0
                else:
                    entry_dist = (train.phys - approach.km1) * 1000.0
                outside = entry_dist >= -0.5
                if approach.id in evac_segments and train.evacuation != "TUNNEL":
                    gap = 0.0
                if approach.closed and outside:
                    gap = 0.0
                if approach.single_track:
                    if outside:
                        if approach.single_dir is None and entry_dist <= 400:
                            approach.single_dir = train.dir
                        if approach.single_dir != train.dir:
                            gap = 0.0
                    else:
                        # Section déjà engagée : ne jamais réserver le sens
                        # d'une rame à l'autre. Si deux sens s'y trouvent
                        # (activation tardive), la seconde rame s'arrête.
                        if approach.single_dir is None:
                            approach.single_dir = train.dir
                        elif approach.single_dir != train.dir:
                            gap = 0.0

            if next_station is not None and train.state in (RUNNING, DWELL, STOPPED):
                seg = self.net.segment_at((train.phys + next_station.km) / 2.0)
                if seg and self.incidents.is_segment_blocked(seg.id):
                    gap = 0.0
            events = train.step(dt, self, gap, next_station, limit)
            for ev in events:
                self._handle_train_event(ev)

    def _maybe_skip(self, train: Train) -> None:
        """Applique un non-arrêt lorsque la rame approche de la station visée."""
        target = train.skip_station
        if not target or train.state != RUNNING or train.next_idx is None:
            return
        if not 0 <= train.next_idx <= self.net.last_idx:
            train.skip_station = None
            return
        station = self.net.stations[train.next_idx]
        if station.id != target:
            train.skip_station = None
            return
        if station.is_terminus:
            train.skip_station = None
            return
        distance = (station.km - train.phys) * train.sign * 1000.0
        if not 60.0 < distance <= 420.0:
            return
        if not 0 <= station.idx + train.sign <= self.net.last_idx:
            return
        following = self.net.stations[station.idx + train.sign]
        train.next_idx = following.idx
        train.skip_station = None
        if train.plan and train.plan[0]["station"] == station.id:
            train.plan.pop(0)
            train.scheduled_departure = train.plan[0]["dep"] if train.plan else None
        train.add_history(self.sim_seconds, f"Passage sans arrêt à {station.name} (ordre PCC)", "warn")
        self.log("warn", "regulation", f"{train.id} — passage sans arrêt à {station.name}")
        self.stats.record_action(f"Non-arrêt {station.name} ({train.id})")
        self.emit("train_skipped", {"train": train.id, "station": station.id})

    def _leader_gaps(self) -> dict[str, float]:
        gaps: dict[str, float] = {}
        for direction in (1, 2):
            group = [t for t in self.trains.values()
                     if t.in_service and t.dir == direction and t.state != TURNBACK
                     and t.state not in (GARAGE, MAINTENANCE, WITHDRAWN)]
            group.sort(key=lambda t: -t.phys if direction == 1 else t.phys)
            prev = None
            for train in group:
                if prev is None:
                    gaps[train.id] = 10000.0
                else:
                    if direction == 1:
                        gap = (prev.phys - train.phys) * 1000.0 - TRAIN_LENGTH_M
                    else:
                        gap = (train.phys - prev.phys) * 1000.0 - TRAIN_LENGTH_M
                    gaps[train.id] = max(0.0, gap)
                prev = train
        return gaps

    def _handle_train_event(self, ev: dict) -> None:
        kind = ev.get("kind")
        if kind == "train_arrived":
            station = self.net.station(ev["station"])
            train = self.trains[ev["train"]]
            if not self.station_is_served(station):
                train.dwell_left = 0.0
                train.doors = "CLOSED"
                train.add_history(self.sim_seconds, f"{station.name} : desserte suspendue", "warn")
        elif kind == "train_held_signal":
            train = self.trains[ev["train"]]
            if self.sim_seconds - getattr(train, "_held_since", -999) > 90:
                train._held_since = self.sim_seconds
                self.log("warn", "traffic", f"{train.id} — arrêt sur canton occupé")
        elif kind == "train_turnback_start":
            train = self.trains[ev["train"]]
            if train.withdrawn:
                self._send_to_depot(train)
        elif kind == "train_turnback_done":
            train = self.trains[ev["train"]]
            if train.withdrawn:
                self._send_to_depot(train)

    def turnback_penalty(self, station, direction: int) -> float:
        sw = next((s for s in self.net.switches if s.terminus_dir == direction and s.kind == "turnback"), None)
        if not sw:
            return 0.0
        if sw.state == "DEFECT":
            return sw.penalty or 80.0
        if sw.state == "LOCAL":
            return 35.0
        return 0.0

    def _update_signals(self) -> None:
        for direction, blocks in self.net.blocks.items():
            occupancy = [False] * len(blocks)
            for train in self.trains.values():
                if train.dir != direction or not train.in_service:
                    continue
                for block in blocks:
                    if block.km0 <= train.phys <= block.km1:
                        occupancy[block.idx] = True
                        break
            for sig in self.net.signals:
                if sig["dir"] != direction:
                    continue
                idx = sig["block"]
                if occupancy[idx]:
                    sig["aspect"] = "RED"
                elif idx + 1 < len(occupancy) and occupancy[idx + 1]:
                    sig["aspect"] = "YELLOW"
                else:
                    sig["aspect"] = "GREEN"

    # ------------------------------------------------------------------
    # Evénements rame
    # ------------------------------------------------------------------
    def on_train_arrival(self, train: Train, station, t: float) -> None:
        self.stats.record_arrival(train, station, t)
        if train.delay > 180:
            self.log("warn", "traffic",
                     f"{train.id} — retard {train.delay:+.0f} s à {station.name}")
        if station.is_terminus:
            self.log("info", "traffic",
                     f"{train.id} — arrivée terminus {station.name} ({train.delay:+.0f} s)")

    def on_train_departure(self, train: Train, station, t: float) -> None:
        if station is None:
            return
        key = f"{station.id}:{train.dir}"
        prev = self.last_departures.get(key)
        if prev is not None:
            headway = t - prev
            bucket = self.headways.setdefault(key, deque(maxlen=8))
            bucket.append(headway)
            self.stats.record_headway(train.dir, station.id, headway)
            target = self.cfg.headway
            last_log = self._headway_log.get(key, -9999)
            if (abs(headway - target) > target * 0.55 and headway < 1800
                    and self.sim_seconds - last_log > 600):
                self._headway_log[key] = self.sim_seconds
                self.log("info", "traffic",
                         f"Intervalle irrégulier à {station.name} : {headway:.0f} s (cible {target} s)")
        self.last_departures[key] = t

    def on_train_turnback(self, train: Train, station, t: float) -> None:
        self.log("info", "traffic", f"{train.id} — retournement à {station.name}")

    # ------------------------------------------------------------------
    # Conditions permanentes / alarmes
    # ------------------------------------------------------------------
    def _scan_conditions(self) -> None:
        if self.sim_seconds - self._last_condition_scan < 4:
            return
        self._last_condition_scan = self.sim_seconds
        # Interventions maintenance : remise en service à l'échéance annoncée.
        for eq in self.net.equipment:
            eta = eq.meta.get("intervention")
            if eta is None or self.sim_seconds < eta:
                continue
            eq.meta.pop("intervention", None)
            eq.history.append({"t": self.sim_seconds, "text": "Intervention terminée"})
            locked_psd = False
            if eq.station_id:
                st = self.net.station(eq.station_id)
                if eq.type == "psd" and eq.meta.get("voie") in (1, 2):
                    system = f"psd{eq.meta['voie']}"
                    if st.security != "NORMAL":
                        # La sécurité reste prioritaire : PSD condamnées et verrouillées.
                        st.systems[system] = "CLOSED"
                        locked_psd = True
                    else:
                        st.systems[system] = "AUTO"
                elif eq.type == "escalator":
                    st.systems["escalators"] = "NORMAL"
                elif eq.type == "lift":
                    st.systems["lifts"] = "NORMAL"
            self.incidents.resolve_for_equipment(eq)
            eq.state = "OFFLINE" if locked_psd else "OK"
            self.log("info", "maintenance",
                     f"{eq.label} — intervention terminée, équipement remis en service")
        for sw in self.net.switches:
            eq = next((e for e in self.net.equipment if e.id == f"EQ-{sw.id}"), None)
            if not eq:
                continue
            desired = ("DEFECT" if (sw.defect or sw.state == "DEFECT")
                       else "NORMAL" if sw.state == "NORMAL" else "MAINT")
            if eq.state != desired:
                eq.state = desired
        for train in self.trains.values():
            if not train.in_service:
                continue
            key = f"delay:{train.id}"
            if train.delay > 240:
                self.alarms.raise_alarm(
                    "ALM-TR-021", "DEFAUT", f"{train.id}",
                    f"Retard de {train.delay / 60:.0f} min sur la mission {train.mission}",
                    key=key)
            elif train.delay < 100:
                self.alarms.resolve_key(key)
            if train.tech["comms"] == "LOST":
                self.alarms.raise_alarm("ALM-TR-014", "ATTENTION", train.id,
                                        "Perte de liaison radio avec la rame", key=f"comms:{train.id}")
            else:
                self.alarms.resolve_key(f"comms:{train.id}")
            self.alarms.resolve_key(f"hold:{train.id}")
        for train in self.trains.values():
            if train.pcc_stop:
                self.alarms.raise_alarm("ALM-TR-030", "ATTENTION", train.id,
                                        f"Arrêt PCC actif — {train.pcc_stop_reason or 'reprise non autorisée'}",
                                        key=f"pccstop:{train.id}")
            else:
                self.alarms.resolve_key(f"pccstop:{train.id}")
            if train.evacuation:
                self.alarms.raise_alarm("ALM-TR-040", "CRITIQUE", train.id,
                                        "Évacuation tunnel en cours — section interdite",
                                        key=f"evac:{train.id}")
            else:
                self.alarms.resolve_key(f"evac:{train.id}")
        for seg in self.net.segments:
            closed_key = f"section-closed:{seg.id}"
            single_key = f"section-single:{seg.id}"
            if seg.closed:
                self.alarms.raise_alarm("ALM-IF-062", "CRITIQUE", seg.id,
                                        f"Section {seg.from_id}–{seg.to_id} fermée à toute circulation",
                                        key=closed_key)
                self.alarms.resolve_key(single_key)
            elif seg.single_track:
                self.alarms.raise_alarm("ALM-IF-063", "ATTENTION", seg.id,
                                        f"Voie unique {seg.from_id}–{seg.to_id} — alternance des sens",
                                        key=single_key)
                self.alarms.resolve_key(closed_key)
            else:
                self.alarms.resolve_key(closed_key)
                self.alarms.resolve_key(single_key)
        for station in self.net.stations:
            key = f"crowd:{station.id}"
            if station.crowd > 92:
                self.alarms.raise_alarm("ALM-ST-002", "ATTENTION", station.name,
                                        f"Affluence très forte ({station.crowd:.0f} %)",
                                        key=key)
            elif station.crowd < 72:
                self.alarms.resolve_key(key)
            for direction in (1, 2):
                psd_key = f"psd:{station.id}:{direction}"
                if self.psd_closed(station, direction):
                    self.alarms.raise_alarm("ALM-ST-031", "ATTENTION", station.name,
                                            f"Portes palières voie {direction} condamnées",
                                            key=psd_key)
                else:
                    self.alarms.resolve_key(psd_key)
            sec_key = f"security:{station.id}"
            if station.security != "NORMAL":
                self.alarms.raise_alarm("ALM-ST-050", "CRITIQUE", station.name,
                                        f"Mode sécurité : {station.security}", key=sec_key)
            else:
                self.alarms.resolve_key(sec_key)
        active_incidents = self.incidents.active()
        for inc in active_incidents:
            if inc.severity in ("CRITIQUE", "DEFAUT"):
                self.alarms.raise_alarm(inc.alarm_code, inc.severity, inc.origin_label,
                                        inc.title, key=f"inc:{inc.id}", incident_id=inc.id)

    # ------------------------------------------------------------------
    # Journal / evenements
    # ------------------------------------------------------------------
    def log(self, kind: str, source: str, text: str) -> None:
        entry = {"t": round(self.sim_seconds, 1), "clock": self.clock, "kind": kind,
                 "source": source, "text": text}
        self.journal.append(entry)
        self.events_out.append({"seq": self.seq, "type": "journal", "payload": entry})
        self.seq += 1

    def emit(self, event_type: str, payload: dict) -> None:
        self.events_out.append({"seq": self.seq, "type": event_type, "payload": payload})
        self.seq += 1

    def drain_events(self) -> list[dict]:
        events = list(self.events_out)
        self.events_out.clear()
        return events

    # ------------------------------------------------------------------
    # Commandes PCC
    # ------------------------------------------------------------------
    def command(self, cmd: str, args: dict, role: str | None = None) -> dict:
        if role and not self.ops.allowed(role, cmd, args):
            return {"ok": False,
                    "error": f"Commande non autorisée pour le poste {role}"}
        handler = getattr(self, f"cmd_{cmd}", None)
        if not handler:
            return {"ok": False, "error": f"Commande inconnue : {cmd}"}
        try:
            result = handler(**args) if args else handler()
            if result is None:
                result = {"ok": True}
            if "ok" not in result:
                result["ok"] = True
            return result
        except TypeError as exc:
            return {"ok": False, "error": f"Paramètres invalides : {exc}"}
        except Exception as exc:  # pragma: no cover - sécurité
            self.log("error", "system", f"Erreur commande {cmd} : {exc}")
            return {"ok": False, "error": str(exc)}

    def cmd_set_speed(self, value: float) -> dict:
        allowed = [1, 2, 5, 10]
        value = min(allowed, key=lambda v: abs(v - float(value)))
        self.speed = value
        self.log("info", "system", f"Vitesse de simulation : ×{value}")
        return {"ok": True, "speed": self.speed}

    def cmd_pause(self, paused: bool = True) -> dict:
        self.paused = bool(paused)
        self.log("info", "system", "Simulation en pause" if self.paused else "Simulation reprise")
        return {"ok": True, "paused": self.paused}

    def cmd_reset(self) -> dict:
        return {"ok": False, "error": "Utilisez « Nouvelle session » pour réinitialiser la simulation."}

    def cmd_train_action(self, train: str, action: str, seconds: float | None = None,
                         kmh: float | None = None, mode: str | None = None,
                         text: str | None = None) -> dict:
        tr = self.trains.get(train)
        if not tr:
            return {"ok": False, "error": "Rame inconnue"}
        if action == "emergency_stop":
            if not tr.in_service:
                return {"ok": False, "error": "Rame hors service"}
            if tr.evacuation:
                return {"ok": False, "error": "Évacuation tunnel en cours : terminez l'évacuation"}
            tr.pcc_stop = True
            tr.pcc_stop_reason = "Arrêt d'urgence PCC"
            tr.add_history(self.sim_seconds, "Arrêt d'urgence demandé par le PCC", "error")
            self.log("error", "regulation", f"{train} — arrêt d'urgence PCC")
            self.stats.record_action(f"Arrêt d'urgence {train}")
            self.comms.create("RÉGULATION", "exploitation", "CRITIQUE",
                              f"{train} : arrêt d'urgence demandé depuis le PCC. "
                              "Reprise sur autorisation du poste de commande.")
            return {"ok": True, "pcc_stop": True}
        if action == "resume":
            if tr.evacuation:
                return {"ok": False, "error": "Évacuation tunnel en cours : terminez l'évacuation"}
            if not tr.pcc_stop:
                return {"ok": False, "error": "Aucun arrêt PCC actif"}
            tr.pcc_stop = False
            tr.pcc_stop_reason = ""
            if tr.state == STOPPED:
                tr.state = RUNNING
                tr.blocked = False
            tr.add_history(self.sim_seconds, "Reprise de circulation autorisée par le PCC", "ok")
            self.log("info", "regulation", f"{train} — reprise de circulation autorisée")
            self.stats.record_action(f"Reprise de circulation {train}")
            return {"ok": True, "pcc_stop": False}
        if action == "drive_mode":
            value = (mode or "AUTO").upper()
            if value not in ("AUTO", "MANUAL", "DEGRADED"):
                return {"ok": False, "error": "Mode de conduite invalide"}
            if value != "AUTO" and not tr.in_service:
                return {"ok": False, "error": "Rame hors service"}
            tr.drive_mode = value
            label = {"AUTO": "pilotage automatique", "MANUAL": "conduite manuelle supervisée",
                     "DEGRADED": "marche dégradée"}[value]
            tr.add_history(self.sim_seconds, f"Mode de conduite : {label}", "info")
            self.log("info", "regulation", f"{train} — mode de conduite {value}")
            self.stats.record_action(f"Mode {value} sur {train}")
            return {"ok": True, "drive_mode": value}
        if action == "close_doors":
            if tr.state != DWELL:
                return {"ok": False, "error": "Fermeture des portes possible uniquement à quai"}
            tr.doors = "CLOSED"
            tr.dwell_left = min(tr.dwell_left, 1.5)
            tr.add_history(self.sim_seconds, "Fermeture des portes commandée", "info")
            self.log("info", "regulation", f"{train} — fermeture des portes commandée à quai")
            return {"ok": True, "dwell_left": round(tr.dwell_left, 1)}
        if action == "open_doors":
            if tr.state != DWELL:
                return {"ok": False, "error": "Ouverture des portes possible uniquement à quai"}
            station_now = self.net.station(tr.prev_station) if tr.prev_station else None
            if station_now is None or not self.boarding_allowed(station_now, tr.dir):
                return {"ok": False, "error": "Desserte suspendue : ouverture interdite"}
            tr.doors = "OPEN"
            tr.dwell_left = max(tr.dwell_left, 6.0)
            tr.add_history(self.sim_seconds, "Réouverture des portes commandée", "info")
            self.log("info", "regulation", f"{train} — réouverture des portes à quai")
            return {"ok": True}
        if action == "skip_next":
            if tr.state not in (RUNNING, DWELL):
                return {"ok": False, "error": "Non-arrêt possible en circulation ou à quai"}
            if tr.next_idx is None or not 0 <= tr.next_idx <= self.net.last_idx:
                return {"ok": False, "error": "Aucune station suivante"}
            station = self.net.stations[tr.next_idx]
            if station.is_terminus:
                return {"ok": False, "error": "Le terminus ne peut pas être supprimé"}
            if tr.state == RUNNING:
                distance = (station.km - tr.phys) * tr.sign * 1000.0
                if distance <= 60.0:
                    return {"ok": False, "error": "Trop proche de la station : non-arrêt impossible"}
            tr.skip_station = station.id
            tr.add_history(self.sim_seconds, f"Non-arrêt programmé à {station.name}", "warn")
            self.log("warn", "regulation", f"{train} — non-arrêt programmé à {station.name}")
            self.stats.record_action(f"Non-arrêt {station.name} ({train})")
            return {"ok": True, "station": station.id}
        if action == "clear_skip":
            tr.skip_station = None
            tr.add_history(self.sim_seconds, "Non-arrêt annulé", "info")
            return {"ok": True}
        if action == "announce":
            message = (text or "").strip()
            if not message:
                return {"ok": False, "error": "Message vide"}
            message = message[:160]
            tr.add_history(self.sim_seconds, f"Annonce voyageurs : {message}", "info")
            self.comms.create(f"PCC · {train}", "information voyageurs", "INFO", message)
            self.log("info", "communication", f"{train} — annonce voyageurs diffusée")
            return {"ok": True}
        if action == "reset_train":
            if tr.evacuation:
                return {"ok": False, "error": "Évacuation tunnel en cours : terminez l'évacuation"}
            if tr.pcc_stop:
                return {"ok": False, "error": "Arrêt PCC actif : utilisez la reprise de circulation"}
            tr.pcc_stop = False
            tr.pcc_stop_reason = ""
            tr.speed_override = None
            tr.drive_mode = "AUTO"
            if tr.state == STOPPED:
                tr.state = RUNNING
            tr.add_history(self.sim_seconds, "Réarmement des automatismes effectué", "ok")
            self.log("info", "maintenance", f"{train} — réarmement des automatismes")
            self.stats.record_action(f"Réarmement {train}")
            return {"ok": True}
        if action == "hold":
            if tr.state not in (DWELL, TURNBACK):
                return {"ok": False, "error": "Retardement possible uniquement à quai ou en retournement"}
            sec = max(15, min(600, float(seconds or 60)))
            tr.hold_until = max(tr.hold_until, self.sim_seconds + sec)
            tr.hold_reason = "Retardement PCC"
            self.log("info", "regulation", f"{train} — départ retardé de {sec:.0f} s")
            self.stats.record_action(f"Retardement du départ {train} ({sec:.0f} s)")
            self._train_note(tr, f"Départ retardé de {sec:.0f} s sur décision PCC")
            return {"ok": True, "hold_until": tr.hold_until}
        if action == "release":
            tr.hold_until = 0
            tr.hold_reason = ""
            self.log("info", "regulation", f"{train} — retardement levé")
            return {"ok": True}
        if action in ("withdraw", "send_depot"):
            if not tr.in_service:
                return {"ok": False, "error": "Rame déjà hors service"}
            if tr.evacuation:
                return {"ok": False, "error": "Évacuation tunnel en cours : terminez l'évacuation"}
            tr.withdrawn = True
            tr.add_history(self.sim_seconds, "Retrait du service demandé par le PCC", "warn")
            self.log("warn", "regulation", f"{train} — retrait du service demandé")
            self.stats.record_action(f"Retrait du service {train}")
            self.comms.create("EXPLOITATION", "exploitation", "ATTENTION",
                              f"{train} : retrait du service demandé. Acheminement vers le terminus nord.")
            return {"ok": True}
        if action == "isolate_door":
            if tr.tech["doors"] not in ("FAULT", "ISOLATED"):
                return {"ok": False, "error": "Aucun défaut de porte à isoler"}
            tr.tech["doors"] = "ISOLATED"
            tr.dwell_extra = 6
            tr.add_history(self.sim_seconds, "Porte isolée — poursuite du service", "warn")
            self.incidents.action_for_train(tr, "isolate_door")
            self.stats.record_action(f"Isolation d'une porte sur {train}")
            self.log("info", "maintenance", f"{train} — porte isolée, service maintenu")
            return {"ok": True}
        if action == "reset_comms":
            if tr.tech["comms"] != "LOST":
                return {"ok": False, "error": "Aucune perte de communication active"}
            tr.tech["comms"] = "OK"
            tr.add_history(self.sim_seconds, "Liaison rétablie après réinitialisation", "ok")
            self.incidents.resolve_for_train(tr, "comms_lost")
            self.log("info", "maintenance", f"{train} — liaison de communication rétablie")
            return {"ok": True}
        if action == "restart_traction":
            if tr.state == IMMOBILIZED or tr.tech["traction"] == "DEFECT":
                success = self.rng.random() < 0.55
                if success:
                    tr.tech["traction"] = "OK"
                    tr.op_state = "OK"
                    tr.speed_factor = 1.0
                    tr.state = DWELL
                    tr.blocked = False
                    tr.dwell_left = 35
                    tr.add_history(self.sim_seconds, "Redémarrage accepté — rame opérationnelle", "ok")
                    self.incidents.resolve_for_train(tr, "traction_defect")
                    self.incidents.resolve_for_train(tr, "immobilization")
                    self.log("info", "maintenance", f"{train} — redémarrage réussi")
                else:
                    tr.add_history(self.sim_seconds, "Redémarrage refusé — défaut persistant", "error")
                    self.log("warn", "maintenance", f"{train} — redémarrage refusé, défaut persistant")
                self.stats.record_action(f"Tentative de redémarrage {train} : {'succès' if success else 'échec'}")
                return {"ok": True, "success": success}
            return {"ok": False, "error": "Aucun défaut de traction actif"}
        if action == "passenger_alarm_ack":
            if tr.state == IMMOBILIZED:
                tr.dwell_left = max(0.0, tr.dwell_left - 120)
                tr.add_history(self.sim_seconds, "Alarme voyageur prise en compte", "info")
                self.incidents.action_for_train(tr, "ack_passenger_alarm")
                self.log("info", "regulation", f"{train} — alarme voyageur traitée, reprise en cours")
                return {"ok": True}
            return {"ok": False, "error": "Aucune alarme voyageur active"}
        if action == "slow_order":
            tr.speed_override = max(20, min(80, float(kmh or 40)))
            tr.add_history(self.sim_seconds, f"Ordre de marche à {tr.speed_override:.0f} km/h", "warn")
            self.log("info", "regulation", f"{train} — ordre de marche à {tr.speed_override:.0f} km/h")
            return {"ok": True}
        if action == "clear_slow_order":
            tr.speed_override = None
            return {"ok": True}
        if action == "tunnel_evacuation":
            if not tr.in_service:
                return {"ok": False, "error": "Rame hors service"}
            if tr.evacuation:
                return {"ok": False, "error": "Évacuation déjà en cours"}
            nearest = min(abs(tr.phys - st.km) * 1000.0 for st in self.net.stations)
            if tr.state in (DWELL, TURNBACK) or nearest < 100:
                return {"ok": False,
                        "error": "Rame à quai ou trop proche d'une station : utilisez l'évacuation de station"}
            tr.evacuation = "TUNNEL"
            tr.state = IMMOBILIZED
            tr.blocked = True
            tr.pcc_stop = True
            tr.pcc_stop_reason = "Évacuation tunnel"
            tr.speed = 0.0
            tr.doors = "CLOSED"
            tr.load = 0.0
            tr.passengers = 0
            tr.dwell_left = 3600
            tr.waiting_authority = True
            tr.add_history(self.sim_seconds, "Évacuation tunnel déclenchée par le PCC", "error")
            self.alarms.raise_alarm("ALM-TR-040", "CRITIQUE", tr.id,
                                    "Évacuation tunnel en cours — circulation interrompue",
                                    key=f"evac:{tr.id}")
            self.log("error", "regulation",
                     f"{train} — évacuation tunnel déclenchée entre deux stations")
            self.comms.create("RÉGULATION", "exploitation", "CRITIQUE",
                              f"{train} : évacuation tunnel en cours. Circulation interrompue dans le tunnel. "
                              "Équipes d'intervention et information voyageurs engagées.")
            self.stats.record_action(f"Évacuation tunnel {train}")
            self.emit("train_evacuation", {"train": train, "mode": "TUNNEL"})
            return {"ok": True, "evacuation": "TUNNEL"}
        if action == "end_tunnel_evacuation":
            if tr.evacuation != "TUNNEL":
                return {"ok": False, "error": "Aucune évacuation tunnel active"}
            tr.evacuation = None
            tr.blocked = False
            tr.pcc_stop = False
            tr.pcc_stop_reason = ""
            tr.state = STOPPED
            tr.speed = 0.0
            tr.dwell_left = 0
            tr.waiting_authority = True
            tr.doors = "CLOSED"
            self.alarms.resolve_key(f"evac:{tr.id}")
            tr.add_history(self.sim_seconds, "Évacuation tunnel terminée — rame vide", "ok")
            self.log("info", "regulation",
                     f"{train} — évacuation tunnel terminée, reprise du mouvement autorisée")
            self.comms.create("RÉGULATION", "exploitation", "ATTENTION",
                              f"{train} : évacuation terminée. La rame est vide et peut rejoindre le terminus.")
            self.stats.record_action(f"Fin d'évacuation tunnel {train}")
            return {"ok": True}
        if action == "normal_service":
            if not tr.in_service:
                return {"ok": False, "error": "Rame hors service : utilisez une mise en service"}
            if tr.evacuation:
                return {"ok": False, "error": "Évacuation tunnel en cours : terminez l'évacuation"}
            if tr.state != DWELL or not tr.prev_station:
                return {"ok": False, "error": "Service normal modifiable uniquement à quai"}
            station = self.net.station(tr.prev_station)
            tr.service_kind = "COMMERCIAL"
            tr.service_from = None
            tr.service_to = None
            tr.service_complete = False
            tr.speed_override = None
            tr.destination = self.net.terminus_for(tr.dir).code
            tr.doors = "OPEN" if self.boarding_allowed(station, tr.dir) else "CLOSED"
            tr.dwell_left = max(15.0, tr.dwell_left)
            if station.is_terminus:
                tr.pending_turnback = True
                tr.next_idx = station.idx - tr.sign
                tr.plan = []
                tr.scheduled_departure = self.sim_seconds + tr.dwell_left
            else:
                tr.next_idx = station.idx + tr.sign
                self.begin_trip(tr, self.sim_seconds, first_dwell=tr.dwell_left)
            tr.mission = self.mission_code(tr)
            tr.add_history(self.sim_seconds, "Retour au service commercial normal", "ok")
            self.log("info", "regulation", f"{train} — retour au service commercial normal")
            self.stats.record_action(f"Service normal rétabli {train}")
            return {"ok": True}
        return {"ok": False, "error": f"Action rame inconnue : {action}"}

    def cmd_insert_reserve(self, train: str | None = None) -> dict:
        candidates = [t for t in self.trains.values() if t.state in (GARAGE, MAINTENANCE)]
        if not candidates:
            return {"ok": False, "error": "Aucune rame de réserve disponible au dépôt"}
        tr = self.trains.get(train) if train else candidates[0]
        if not tr or tr.state not in (GARAGE, MAINTENANCE):
            return {"ok": False, "error": "Rame indisponible pour une mise en service"}
        self._insert_train(tr)
        self.stats.record_action(f"Insertion de la rame de réserve {tr.id}")
        self.log("info", "regulation", f"{tr.id} — rame de réserve insérée")
        return {"ok": True, "train": tr.id}

    def cmd_train_service(self, train: str, kind: str = "COMMERCIAL",
                          start: str | None = None, end: str | None = None) -> dict:
        """Programme un service sur mesure : commercial, vide ou essai."""
        tr = self.trains.get(train)
        if not tr:
            return {"ok": False, "error": "Rame inconnue"}
        value = (kind or "COMMERCIAL").upper()
        if value not in ("COMMERCIAL", "EMPTY", "TEST"):
            return {"ok": False, "error": "Type de service invalide"}
        if not start or not end:
            return {"ok": False, "error": "Sélectionnez une station de départ et une station d'arrivée"}
        start_st = self.net.by_id.get(start)
        end_st = self.net.by_id.get(end)
        if not start_st or not end_st:
            return {"ok": False, "error": "Station de départ ou d'arrivée inconnue"}
        if start_st.id == end_st.id:
            return {"ok": False, "error": "Le départ et l'arrivée doivent être différents"}
        sign = 1 if end_st.idx > start_st.idx else -1
        inactive = tr.state in (GARAGE, MAINTENANCE, WITHDRAWN)
        if not inactive:
            if tr.evacuation:
                return {"ok": False, "error": "Évacuation tunnel en cours : terminez l'évacuation"}
            if tr.pcc_stop:
                return {"ok": False, "error": "Arrêt PCC actif : autorisez la reprise avant de changer de service"}
            if tr.state != DWELL or tr.prev_station != start_st.id:
                return {"ok": False,
                        "error": f"La rame doit être à quai à {start_st.name} pour prendre ce service"}
        else:
            if any(t.id != tr.id and t.in_service and t.state == DWELL
                   and t.prev_station == start_st.id for t in self.trains.values()):
                return {"ok": False,
                        "error": f"Quai de {start_st.name} déjà occupé par une rame en service"}
            for slot in self.net.depot_slots:
                if slot.train_id == tr.id:
                    slot.train_id = None
                    slot.state = "FREE"
            tr.withdrawn = False
            tr.blocked = False
            tr.pcc_stop = False
            tr.pcc_stop_reason = ""
            tr.evacuation = None
            tr.yard_slot = None
            tr.delay = 0.0
            tr.speed = 0.0
            tr.load = 0.0
            tr.passengers = 0
            tr.service_no = tr.idx_fleet + 1
            self.stats.service_started = True

        tr.dir = sign
        tr.phys = start_st.km
        tr.prev_station = start_st.id
        tr.next_idx = start_st.idx + sign
        tr.state = DWELL
        tr.pending_turnback = False
        tr.service_complete = False
        tr.service_kind = value
        tr.service_from = start_st.id
        tr.service_to = end_st.id
        tr.skip_station = None
        tr.speed_override = 60 if value == "TEST" else None
        tr.dwell_left = 35.0 if inactive else max(15.0, tr.dwell_left)
        tr.dwell_base = tr.dwell_left
        tr.doors = ("OPEN" if value == "COMMERCIAL"
                    and self.boarding_allowed(start_st, sign) else "CLOSED")
        if value != "COMMERCIAL":
            tr.load = 0.0
            tr.passengers = 0
        tr.plan = []
        self.begin_trip(tr, self.sim_seconds, first_dwell=tr.dwell_left)
        tr.mission = self.mission_code(tr)
        tr.destination = end_st.code
        label = {"COMMERCIAL": "commercial", "EMPTY": "hors voyageurs",
                 "TEST": "essai"}[value]
        tr.add_history(self.sim_seconds,
                       f"Service {label} programmé : {start_st.name} → {end_st.name}", "ok")
        self.log("info", "regulation",
                 f"{train} — service {label} : {start_st.name} → {end_st.name} ({tr.mission})")
        self.comms.create("RÉGULATION", "exploitation", "INFO",
                          f"{train} : service {label} programmé de {start_st.name} à {end_st.name}.")
        self.stats.record_action(f"Service {label} {train} : {start_st.name} → {end_st.name}")
        if inactive:
            self.emit("train_inserted", {"train": tr.id})
        return {"ok": True, "train": tr.id, "mission": tr.mission,
                "service_kind": value, "from": start_st.id, "to": end_st.id}

    def cmd_line_section(self, section: int | str, mode: str = "NORMAL") -> dict:
        """Rétrécissement (voie unique) ou fermeture d'une section interstation."""
        seg = None
        try:
            seg = next((s for s in self.net.segments if s.idx == int(section)), None)
        except (TypeError, ValueError):
            seg = next((s for s in self.net.segments if s.id == section), None)
        if seg is None:
            return {"ok": False, "error": "Section inconnue"}
        value = (mode or "NORMAL").upper()
        if value not in ("NORMAL", "SINGLE", "CLOSED"):
            return {"ok": False, "error": "Mode de section invalide"}
        if value == "SINGLE":
            inside = [t for t in self.trains.values()
                      if t.in_service and seg.km0 < t.phys < seg.km1]
            if len({t.dir for t in inside}) > 1:
                return {"ok": False,
                        "error": "Section occupée dans les deux sens : attendez son dégagement"}
        seg.single_track = value == "SINGLE"
        seg.closed = value == "CLOSED"
        seg.single_dir = None
        labels = {"NORMAL": "circulation normale rétablie",
                  "SINGLE": "voie unique — alternance des deux sens",
                  "CLOSED": "section fermée à toute circulation"}
        a = self.net.by_id[seg.from_id]
        b = self.net.by_id[seg.to_id]
        self.log("error" if value == "CLOSED" else "warn" if value == "SINGLE" else "info",
                 "infrastructure", f"{a.name}–{b.name} — {labels[value]}")
        self.stats.record_action(f"Section {seg.id} : {value}")
        self.comms.create("INFRASTRUCTURE", "technique",
                          "CRITIQUE" if value == "CLOSED" else "ATTENTION" if value == "SINGLE" else "INFO",
                          f"Section {a.name}–{b.name} : {labels[value]}.")
        return {"ok": True, "section": seg.id, "mode": value}

    def cmd_set_headway(self, seconds: float) -> dict:
        value = max(90, min(600, float(seconds)))
        self.cfg.headway = int(value)
        self.log("info", "regulation", f"Intervalle cible porté à {int(value)} s")
        self.stats.record_action(f"Intervalle cible réglé à {int(value)} s")
        self.comms.create("EXPLOITATION", "exploitation", "INFO",
                          f"Intervalle de régulation cible : {int(value)} s.")
        return {"ok": True, "headway": self.cfg.headway,
                "required": self.trains_required()}

    def cmd_station_access(self, station: str, state: str) -> dict:
        st = self.net.station(station)
        if state not in ("OPEN", "RESTRICTED", "CLOSED"):
            return {"ok": False, "error": "État d'accès invalide"}
        if st.security != "NORMAL" and state == "OPEN":
            return {"ok": False, "error": "Mode sécurité actif : levez l'alerte avant de rouvrir"}
        st.access_state = state
        label = {"OPEN": "ouvert", "RESTRICTED": "accès restreint", "CLOSED": "fermé"}[state]
        self.log("warn" if state != "OPEN" else "info", "station",
                 f"{st.name} — accès {label}")
        self.stats.record_action(f"{st.name} : accès {label}")
        self.comms.create(st.name, "agent de station", "ATTENTION" if state != "OPEN" else "INFO",
                          f"Accès {label} pris en compte. Information voyageurs diffusée.")
        return {"ok": True}

    def cmd_station_system(self, station: str, system: str, state: str) -> dict:
        """Télécommande d'un système de station (PSD, escaliers, CVC, etc.)."""
        st = self.net.station(station)
        allowed = STATION_SYSTEM_STATES.get(system)
        if not allowed:
            return {"ok": False, "error": "Système de station inconnu"}
        value = (state or "").upper()
        if value not in allowed:
            return {"ok": False, "error": "État invalide pour ce système"}
        if system in ("psd1", "psd2") and value != "CLOSED" and st.security != "NORMAL":
            return {"ok": False, "error": "Mode sécurité actif : PSD verrouillées"}
        st.systems[system] = value
        if system in ("psd1", "psd2"):
            voie = 1 if system == "psd1" else 2
            eq = next((e for e in st.equipment
                       if e.type == "psd" and e.meta.get("voie") == voie), None)
            if eq:
                if value == "CLOSED" and eq.state == "OK":
                    eq.state = "OFFLINE"
                elif value in ("AUTO", "OPEN") and eq.state == "OFFLINE":
                    eq.state = "OK"
        if system in ("escalators", "lifts"):
            etype = "escalator" if system == "escalators" else "lift"
            eq = next((e for e in st.equipment if e.type == etype), None)
            if eq:
                if value == "STOP" and eq.state == "OK":
                    eq.state = "OFFLINE"
                elif value == "NORMAL" and eq.state == "OFFLINE":
                    eq.state = "OK"
        label = SYSTEM_LABELS.get(system, system)
        self.log("warn" if value not in ("AUTO", "NORMAL", "OPEN", "MESSAGE") else "info",
                 "station", f"{st.name} — {label} : {value}")
        self.stats.record_action(f"{st.name} : {label} → {value}")
        return {"ok": True, "system": system, "state": value}

    def cmd_station_announcement(self, station: str, text: str,
                                 channel: str = "PA") -> dict:
        """Diffusion d'une annonce voyageurs depuis le PCC."""
        st = self.net.station(station)
        message = (text or "").strip()
        if not message:
            return {"ok": False, "error": "Message vide"}
        message = message[:200]
        st.pa_message = message
        st.systems["info"] = "MESSAGE"
        self.comms.create(st.name, "information voyageurs", "INFO",
                          f"Annonce PCC ({channel}) : {message}")
        self.log("info", "communication", f"{st.name} — annonce {channel} diffusée")
        self.stats.record_action(f"Annonce voyageurs à {st.name}")
        return {"ok": True}

    def cmd_station_emergency(self, station: str, kind: str = "EVACUATION") -> dict:
        """Déclenche un mode sécurité : évacuation, incendie ou sûreté."""
        st = self.net.station(station)
        value = (kind or "EVACUATION").upper()
        labels = {"EVACUATION": "Évacuation", "FIRE": "Alerte incendie",
                  "SECURITY": "Alerte sûreté"}
        if value not in labels:
            return {"ok": False, "error": "Type d'alerte inconnu"}
        if st.security == "NORMAL":
            st.access_before_security = st.access_state
        st.security = value
        st.access_state = "CLOSED"
        st.systems["info"] = "MESSAGE"
        for voie, system in ((1, "psd1"), (2, "psd2")):
            st.systems[system] = "CLOSED"
            eq = next((e for e in st.equipment
                       if e.type == "psd" and e.meta.get("voie") == voie), None)
            if eq and eq.state == "OK":
                eq.state = "OFFLINE"
        self.alarms.raise_alarm("ALM-ST-050", "CRITIQUE", st.name,
                                f"{labels[value]} — station fermée, desserte suspendue",
                                key=f"security:{st.id}")
        self.log("error", "station", f"{st.name} — {labels[value].lower()} déclenchée depuis le PCC")
        self.comms.create(st.name, "agent de station", "CRITIQUE",
                          f"{labels[value]} : accès condamnés, évacuation des quais en cours.")
        self.stats.record_action(f"{labels[value]} à {st.name}")
        return {"ok": True, "security": value}

    def cmd_station_clear_emergency(self, station: str) -> dict:
        st = self.net.station(station)
        st.security = "NORMAL"
        st.access_state = (st.access_before_security
                           if st.access_before_security in ("OPEN", "RESTRICTED", "CLOSED")
                           else "OPEN")
        st.access_before_security = "OPEN"
        if st.systems.get("info") == "MESSAGE":
            st.systems["info"] = "NORMAL"
        self.alarms.resolve_key(f"security:{st.id}")
        self.log("info", "station", f"{st.name} — alerte de sécurité levée, accès rouverts")
        self.comms.create(st.name, "agent de station", "INFO",
                          "Fin d'alerte : station rouverte, desserte reprise.")
        self.stats.record_action(f"Levée d'alerte à {st.name}")
        return {"ok": True}

    def cmd_switch_control(self, switch: str, mode: str = "NORMAL") -> dict:
        """Bascule un aiguillage entre commande centrale et commande locale."""
        sw = next((s for s in self.net.switches if s.id == switch), None)
        if not sw:
            return {"ok": False, "error": "Aiguillage inconnu"}
        value = (mode or "NORMAL").upper()
        if value not in ("NORMAL", "LOCAL"):
            return {"ok": False, "error": "Mode d'aiguillage invalide"}
        if sw.defect or sw.state == "DEFECT":
            return {"ok": False,
                    "error": "Aiguillage en défaut : intervention infrastructure requise"}
        sw.state = value
        sw.penalty = 35.0 if value == "LOCAL" else 0.0
        self.log("warn" if value == "LOCAL" else "info", "infrastructure",
                 f"{sw.name} — commande {'locale' if value == 'LOCAL' else 'centrale'}")
        self.stats.record_action(f"{sw.id} : commande {value}")
        return {"ok": True, "state": value}

    def cmd_set_restriction(self, segment: int, kmh: float) -> dict:
        seg = next((s for s in self.net.segments if s.idx == int(segment)), None)
        if not seg:
            return {"ok": False, "error": "Canton inconnu"}
        seg.restriction = max(20, min(seg.limit_kmh, float(kmh)))
        self.log("warn", "infrastructure",
                 f"Restriction de vitesse {seg.restriction:.0f} km/h sur {seg.from_id}–{seg.to_id}")
        self.stats.record_action(f"Restriction {seg.restriction:.0f} km/h sur {seg.id}")
        return {"ok": True}

    def cmd_clear_restriction(self, segment: int) -> dict:
        seg = next((s for s in self.net.segments if s.idx == int(segment)), None)
        if not seg:
            return {"ok": False, "error": "Canton inconnu"}
        seg.restriction = None
        self.log("info", "infrastructure", f"Restriction levée sur {seg.from_id}–{seg.to_id}")
        return {"ok": True}

    def cmd_equipment_action(self, equipment: str, action: str) -> dict:
        if equipment.startswith("EQ-"):
            return {"ok": False,
                    "error": "Aiguillage : utilisez la commande centrale ou locale"}
        eq = next((e for e in self.net.equipment if e.id == equipment), None)
        if not eq:
            return {"ok": False, "error": "Équipement inconnu"}
        if action == "dispatch":
            if eq.state == "OK":
                return {"ok": False, "error": "Équipement sans défaut"}
            eq.meta["intervention"] = self.sim_seconds + 90
            self.log("info", "maintenance",
                     f"Intervention demandée sur {eq.label} ({eq.id})")
            self.stats.record_action(f"Intervention sur {eq.id}")
            self.comms.create("MAINTENANCE", "technique", "INFO",
                              f"Intervention programmée sur {eq.label}. Délai estimé : 1 min 30.")
            return {"ok": True, "eta": 90}
        if action == "reset":
            if eq.type == "psd" and eq.station_id:
                st = self.net.station(eq.station_id)
                if st.security != "NORMAL":
                    return {"ok": False, "error": "Mode sécurité actif : PSD verrouillées"}
            eq.state = "OK"
            if eq.station_id:
                st = self.net.station(eq.station_id)
                if eq.type == "psd" and eq.meta.get("voie") in (1, 2):
                    st.systems[f"psd{eq.meta['voie']}"] = "AUTO"
                elif eq.type == "escalator":
                    st.systems["escalators"] = "NORMAL"
                elif eq.type == "lift":
                    st.systems["lifts"] = "NORMAL"
            eq.history.append({"t": self.sim_seconds, "text": "Réarmement effectué"})
            self.incidents.resolve_for_equipment(eq)
            self.log("info", "maintenance", f"{eq.label} — réarmement effectué")
            return {"ok": True}
        return {"ok": False, "error": "Action inconnue"}

    # -- alarmes / incidents / communications ---------------------------
    def cmd_ack_alarm(self, alarm: str) -> dict:
        ok = self.alarms.ack(alarm)
        return {"ok": ok, "error": None if ok else "Alarme introuvable"}

    def cmd_ack_all(self) -> dict:
        count = self.alarms.ack_all()
        return {"ok": True, "count": count}

    def cmd_archive_alarm(self, alarm: str) -> dict:
        ok = self.alarms.archive(alarm)
        return {"ok": ok}

    def cmd_incident_action(self, incident: str, action: str) -> dict:
        return self.incidents.action(incident, action)

    def cmd_comms_reply(self, message: str, option: str) -> dict:
        return self.comms.reply(message, option)

    def cmd_train_note(self, train: str, text: str) -> dict:
        tr = self.trains.get(train)
        if not tr:
            return {"ok": False, "error": "Rame inconnue"}
        tr.add_history(self.sim_seconds, text[:120], "info")
        return {"ok": True}

    def _train_note(self, train: Train, text: str) -> None:
        train.add_history(self.sim_seconds, text, "info")

    def cmd_mark_read(self, message: str) -> dict:
        self.comms.mark_read(message)
        return {"ok": True}

    def cmd_ops(self, action: str, scenario: dict | str | None = None,
                kind: str | None = None, target: str | None = None,
                step: str | None = None, done: bool = True,
                route: str | None = None, message: str | None = None,
                level: str = "INFO", text: str | None = None,
                mode: str | None = None, note: str | None = None,
                train: str | None = None, job: str | None = None,
                reason: str | None = None) -> dict:
        """Point d'entrée unique du centre d'exploitation."""
        value = (action or "").strip().lower()
        if value == "start_scenario":
            return self.ops.start_scenario(str(scenario or ""))
        if value == "finish_scenario":
            return self.ops.finish_scenario(reason or "Clôture par le formateur")
        if value == "start_crisis":
            return self.ops.start_crisis(str(kind or ""), str(target or ""))
        if value == "crisis_step":
            return self.ops.crisis_step(str(step or ""), bool(done))
        if value == "finish_crisis":
            return self.ops.finish_crisis()
        if value == "route_action":
            return self.ops.route_action(str(route or ""), str(kind or ""))
        if value == "save_scenario":
            return self.ops.save_scenario(scenario if isinstance(scenario, dict) else {})
        if value == "delete_scenario":
            return self.ops.delete_scenario(str(scenario or ""))
        if value == "publish_info":
            return self.ops.publish_info(str(target or "line"), level, str(text or ""))
        if value == "retract_info":
            return self.ops.retract_info(str(message or ""))
        if value == "service_plan":
            return self.ops.set_service_plan(str(mode or "NORMAL"), str(note or ""))
        if value == "maintenance_start":
            return self.ops.start_maintenance(str(train or ""), str(kind or "PREVENTIVE"))
        if value == "maintenance_cancel":
            return self.ops.cancel_maintenance(str(job or ""))
        return {"ok": False, "error": f"Action d'exploitation inconnue : {action}"}

    # ------------------------------------------------------------------
    # KPI / snapshot
    # ------------------------------------------------------------------
    def active_trains(self) -> list[Train]:
        return [t for t in self.trains.values() if t.in_service]

    def kpis(self) -> dict:
        active = [t for t in self.trains.values() if t.in_service]
        available = [t for t in self.trains.values() if t.state in (GARAGE, MAINTENANCE)
                     or t.in_service]
        immobilized = [t for t in self.trains.values() if t.state in (IMMOBILIZED, WITHDRAWN)]
        delayed = [t for t in active if t.delay > 60]
        avg_delay = sum(t.delay for t in active) / len(active) if active else 0.0
        headway = self.stats.average_headway() or self.cfg.headway
        punct = self.stats.punctuality()
        regularity = self.stats.regularity(self.cfg.headway)
        equip = [e for e in self.net.equipment]
        eq_ok = sum(1 for e in equip if e.state == "OK")
        active_incidents = self.incidents.active()
        critical = sum(1 for i in active_incidents if i.severity in ("CRITIQUE", "DEFAUT"))
        if critical:
            overall, overall_label = "PERTURBE", "EXPLOITATION PERTURBÉE"
        elif active_incidents or self.alarms.active_count() > 2:
            overall, overall_label = "DEGRADE", "EXPLOITATION DÉGRADÉE"
        else:
            overall, overall_label = "NORMAL", "EXPLOITATION NORMALE"
        return {
            "in_service": len(active),
            "available": len(available),
            "immobilized": len(immobilized),
            "late": len(delayed),
            "avg_delay": round(avg_delay, 0),
            "headway": round(headway, 0),
            "target_headway": self.cfg.headway,
            "trains_required": self.trains_required(),
            "punctuality": round(punct, 1),
            "regularity": round(regularity, 1),
            "incidents": len(active_incidents),
            "critical_incidents": critical,
            "alarms": self.alarms.active_count(),
            "equipment_availability": round(100 * eq_ok / max(1, len(equip)), 2),
            "overall": overall,
            "overall_label": overall_label,
            "cycle_time": round(self.nominal_cycle_time(), 0),
            "passengers": sum(t.passengers for t in active),
            "km": round(sum(t.odometer for t in active) / 1000.0, 1),
            "fleet": len(self.trains),
            "single_track": sum(1 for s in self.net.segments if s.single_track),
            "closed_sections": sum(1 for s in self.net.segments if s.closed),
            "tunnel_evacuations": sum(1 for t in self.trains.values() if t.evacuation),
            "empty_trains": sum(1 for t in active if t.service_kind == "EMPTY"),
            "test_trains": sum(1 for t in active if t.service_kind == "TEST"),
        }

    def snapshot(self) -> dict:
        stations_by_idx = {st.idx: st for st in self.net.stations}
        station_lookup = {st.id: st for st in self.net.stations}
        trains = [t.to_dict(stations_by_idx, self.clock, self.sim_seconds)
                  for t in sorted(self.trains.values(), key=lambda x: x.id)]
        phase_key, phase_label = self.phase()
        return {
            "type": "snapshot",
            "seq": self.seq,
            "sim": {
                "t": round(self.sim_seconds, 1),
                "clock": self.clock,
                "start": self.start_dt.isoformat(),
                "date": self.date_str,
                "day": self.operating_day,
                "phase": phase_key,
                "phase_label": phase_label,
                "speed": self.speed,
                "paused": self.paused,
                "mode": self.mode,
                "finished": self.day_finished,
                "punctuality": round(self.stats.punctuality(), 1),
            },
            "line": self.net.to_dict(),
            "config": self.cfg.to_dict(),
            "trains": trains,
            "kpi": self.kpis(),
            "alarms": self.alarms.to_list(),
            "incidents": self.incidents.to_list(),
            "comms": self.comms.to_list(),
            "journal": list(self.journal)[-60:],
            "history": self.stats.history[-160:],
            "training": self.training_notes[-6:],
            "ops": self.ops.snapshot(),
            "report": self.report,
            "saves": [],
        }

    # ------------------------------------------------------------------
    # Fin de journee
    # ------------------------------------------------------------------
    def _finish_day(self) -> None:
        self.day_finished = True
        self.paused = True
        self.report = self.stats.build_report()
        self.log("info", "exploitation", "Fin de la journée d'exploitation — bilan généré")
        self.emit("day_finished", {"report": self.report})

    def new_day(self) -> dict:
        """Poursuit l'exploitation avec une nouvelle journée (même flotte)."""
        self.report = None
        self.day_finished = False
        self.operating_day += 1
        self.sim_seconds = 0.0
        self.start_dt = self.end_dt
        self.end_dt = self.start_dt + timedelta(days=1)
        self.paused = False
        for train in self.trains.values():
            if train.state in (GARAGE, MAINTENANCE):
                train.withdrawn = False
        self.stats.reset_day()
        self.log("info", "system", f"Journée d'exploitation {self.operating_day} démarrée")
        return {"ok": True}

    # ------------------------------------------------------------------
    # Sauvegarde / restauration
    # ------------------------------------------------------------------
    def export_state(self) -> dict:
        return {
            "version": 1,
            "cfg": self.cfg.to_dict(),
            "sim_seconds": self.sim_seconds,
            "start_dt": self.start_dt.isoformat(),
            "end_dt": self.end_dt.isoformat(),
            "speed": self.speed,
            "paused": self.paused,
            "operating_day": self.operating_day,
            "day_finished": self.day_finished,
            "seq": self.seq,
            "trains": {tid: {
                "id": t.id, "idx_fleet": t.idx_fleet, "dir": t.dir, "phys": t.phys,
                "speed": t.speed, "state": t.state, "mission": t.mission,
                "destination": t.destination, "service_no": t.service_no,
                "prev_station": t.prev_station, "next_idx": t.next_idx,
                "plan": t.plan, "delay": t.delay, "dwell_left": t.dwell_left,
                "dwell_base": t.dwell_base, "turnback_left": t.turnback_left,
                "hold_until": t.hold_until, "load": t.load, "doors": t.doors,
                "tech": t.tech, "speed_factor": t.speed_factor,
                "dwell_extra": t.dwell_extra, "blocked": t.blocked,
                "odometer": t.odometer, "trips": t.trips, "passengers": t.passengers,
                "passengers_carried": t.passengers_carried, "history": t.history,
                "withdrawn": t.withdrawn, "op_state": t.op_state,
                "yard_slot": t.yard_slot, "hold_reason": t.hold_reason,
                "drive_mode": t.drive_mode, "skip_station": t.skip_station,
                "pcc_stop": t.pcc_stop, "pcc_stop_reason": t.pcc_stop_reason,
                "service_kind": t.service_kind, "service_from": t.service_from,
                "service_to": t.service_to, "service_complete": t.service_complete,
                "evacuation": t.evacuation,
            } for tid, t in self.trains.items()},
            "stations": {st.id: {"crowd": st.crowd, "access": st.access_state,
                                 "access_before_security": st.access_before_security,
                                 "dwell_penalty": st.dwell_penalty,
                                 "systems": dict(st.systems), "security": st.security,
                                 "pa_message": st.pa_message}
                         for st in self.net.stations},
            "equipment": {e.id: {"state": e.state, "meta": e.meta}
                          for e in self.net.equipment},
            "segments": {s.id: {"restriction": s.restriction,
                                "single_track": s.single_track,
                                "closed": s.closed} for s in self.net.segments},
            "switches": {s.id: {"state": s.state, "penalty": s.penalty,
                                 "defect": s.defect} for s in self.net.switches},
            "depot": [{"id": s.id, "train_id": s.train_id, "state": s.state}
                      for s in self.net.depot_slots],
            "alarms": self.alarms.export(),
            "comms": self.comms.export(),
            "incidents": self.incidents.export(),
            "stats": self.stats.export(),
            "ops": self.ops.export(),
            "planned_insertions": self.planned_insertions,
            "withdrawal_plan": self.withdrawal_plan,
            "last_departures": {k: v for k, v in self.last_departures.items()},
            "journal": list(self.journal)[-120:],
        }

    @staticmethod
    def import_state(data: dict, data_dir: str = "data") -> "Simulation":
        cfg = Config.from_dict(data["cfg"])
        sim = Simulation.__new__(Simulation)
        sim.__init_from_state__(data, data_dir)
        return sim

    def __init_from_state__(self, data: dict, data_dir: str) -> None:
        cfg = Config.from_dict(data["cfg"])
        self.cfg = cfg
        self.data_dir = data_dir
        self.rng = random.Random(cfg.seed + int(data.get("sim_seconds", 0)))
        self.net = Network(cfg.station_count)
        self.start_dt = datetime.fromisoformat(data["start_dt"])
        self.end_dt = datetime.fromisoformat(data["end_dt"])
        self.sim_seconds = data["sim_seconds"]
        self.speed = data.get("speed", 1)
        self.paused = data.get("paused", True)
        self.operating_day = data.get("operating_day", 1)
        self.day_finished = data.get("day_finished", False)
        self.report = None
        self.seq = data.get("seq", 0)
        self.started_at = _time.time()
        self.capacity = CAPACITY
        self.min_departure_gap = 95.0
        self.global_speed_factor = 1.0
        self.tick_count = 0
        self.mode = cfg.mode
        self.training_notes = []
        self.trains = {}
        for tid, td in data["trains"].items():
            train = Train(id=tid, idx_fleet=td.get("idx_fleet", 0))
            for key in ("dir", "phys", "speed", "state", "mission", "destination",
                        "service_no", "prev_station", "next_idx", "plan", "delay",
                        "dwell_left", "dwell_base", "turnback_left", "hold_until",
                        "load", "doors", "tech", "speed_factor", "dwell_extra",
                        "blocked", "odometer", "trips", "passengers",
                        "passengers_carried", "withdrawn", "op_state", "yard_slot",
                        "hold_reason", "drive_mode", "skip_station", "pcc_stop",
                        "pcc_stop_reason", "history", "service_kind", "service_from",
                        "service_to", "service_complete", "evacuation"):
                if key in td:
                    setattr(train, key, td[key])
            self.trains[tid] = train
        for sid, sd in data.get("stations", {}).items():
            st = self.net.by_id.get(sid)
            if st:
                st.crowd = sd.get("crowd", st.crowd)
                st.access_state = sd.get("access", "OPEN")
                st.access_before_security = sd.get("access_before_security", "OPEN")
                st.dwell_penalty = sd.get("dwell_penalty", 0.0)
                st.systems.update(sd.get("systems") or {})
                st.security = sd.get("security", "NORMAL")
                st.pa_message = sd.get("pa_message", "")
        for eid, ed in data.get("equipment", {}).items():
            eq = next((e for e in self.net.equipment if e.id == eid), None)
            if eq:
                eq.state = ed.get("state", "OK")
                eq.meta = ed.get("meta", {})
        for sid, sd in data.get("segments", {}).items():
            seg = next((s for s in self.net.segments if s.id == sid), None)
            if seg:
                seg.restriction = sd.get("restriction")
                seg.single_track = bool(sd.get("single_track", False))
                seg.closed = bool(sd.get("closed", False))
                seg.single_dir = None
        for sid, sd in data.get("switches", {}).items():
            sw = next((s for s in self.net.switches if s.id == sid), None)
            if sw:
                sw.state = sd.get("state", "NORMAL")
                sw.penalty = sd.get("penalty", 0.0)
                sw.defect = bool(sd.get("defect", sd.get("state") == "DEFECT"))
        for sd in data.get("depot", []):
            slot = next((s for s in self.net.depot_slots if s.id == sd["id"]), None)
            if slot:
                slot.train_id = sd.get("train_id")
                slot.state = sd.get("state", "FREE")
        self.traffic = {}
        self.last_departures = data.get("last_departures", {})
        self.headways = {}
        self.journal = deque(data.get("journal", []), maxlen=400)
        self.events_out = deque(maxlen=600)
        self.planned_insertions = data.get("planned_insertions", [])
        self.withdrawal_plan = data.get("withdrawal_plan", [])
        self._last_condition_scan = self.sim_seconds
        self._last_autosave = self.sim_seconds
        self._alarm_keys_active = set()
        self._headway_log = {}
        self.pending_save = None
        self.alarms = AlarmManager(self)
        self.alarms.import_data(data.get("alarms", {}))
        self.comms = CommsManager(self)
        self.comms.import_data(data.get("comms", {}))
        self.incidents = IncidentManager(self)
        self.incidents.import_data(data.get("incidents", {}))
        self.stats = StatsCollector(self)
        self.stats.import_data(data.get("stats", {}))
        self.ops = OperationsCenter(self)
        self.ops.import_data(data.get("ops"))

    def save_payload(self) -> dict:
        return self.export_state()
