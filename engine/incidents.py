"""Incidents d'exploitation : contexte, impacts réels, actions et clôture."""
from __future__ import annotations

from datetime import timedelta

from .fleet import IMMOBILIZED, DWELL, RUNNING, STOPPED

NEW = "NOUVEAU"
ANALYSIS = "EN_ANALYSE"
WORKING = "EN_TRAITEMENT"
RESOLVED = "RÉSOLU"
CLOSED = "CLÔTURÉ"

SEVERITY_ORDER = {"CRITIQUE": 0, "DEFAUT": 1, "ATTENTION": 2, "INFO": 3}


TYPE_DEFS = {
    "door_fault": {
        "category": "MATÉRIEL ROULANT", "severity": "DEFAUT", "alarm": "ALM-TR-011",
        "label": "Défaut de porte", "auto": None,
        "impact": "Arrêts prolongés (+15 s) et risque de retard sur la mission.",
        "actions": [
            {"id": "isolate_door", "label": "Isoler la porte", "hint": "+6 s d'arrêt, service maintenu"},
            {"id": "withdraw_train", "label": "Retirer la rame", "hint": "acheminement au dépôt"},
            {"id": "ack", "label": "Prendre en compte"},
        ],
    },
    "traction_defect": {
        "category": "MATÉRIEL ROULANT", "severity": "DEFAUT", "alarm": "ALM-TR-007",
        "label": "Défaut de traction", "auto": None,
        "impact": "Vitesse limitée à 65 % — retards croissants.",
        "actions": [
            {"id": "restart_traction", "label": "Tenter un redémarrage", "hint": "probabilité de succès 55 %"},
            {"id": "withdraw_train", "label": "Retirer la rame", "hint": "supprime la cause du retard"},
            {"id": "ack", "label": "Maintenir en service dégradé"},
        ],
    },
    "comms_lost": {
        "category": "MATÉRIEL ROULANT", "severity": "ATTENTION", "alarm": "ALM-TR-014",
        "label": "Perte de liaison rame", "auto": 300,
        "impact": "Supervision dégradée de la rame, circulation maintenue.",
        "actions": [
            {"id": "reset_comms", "label": "Réinitialiser la liaison"},
            {"id": "ack", "label": "Prendre en compte"},
        ],
    },
    "passenger_alarm": {
        "category": "MATÉRIEL ROULANT", "severity": "ATTENTION", "alarm": "ALM-TR-018",
        "label": "Alarme voyageur", "auto": 240,
        "impact": "Rame immobilisée à quai, arrêts prolongés et retards en cascade.",
        "actions": [
            {"id": "ack_passenger", "label": "Acquitter après vérification", "hint": "réduit l'immobilisation"},
            {"id": "dispatch_agent", "label": "Envoyer un agent à quai"},
        ],
    },
    "immobilization": {
        "category": "MATÉRIEL ROULANT", "severity": "CRITIQUE", "alarm": "ALM-TR-001",
        "label": "Rame immobilisée", "auto": None,
        "impact": "Blocage du canton, retards en cascade sur la direction concernée.",
        "actions": [
            {"id": "restart_traction", "label": "Tenter un redémarrage", "hint": "probabilité de succès 55 %"},
            {"id": "tow_train", "label": "Dégager la rame vers le dépôt", "hint": "libère la voie en 90 s"},
            {"id": "secure", "label": "Sécuriser et maintenir l'immobilisation"},
        ],
    },
    "flat_wheel": {
        "category": "MATÉRIEL ROULANT", "severity": "DEFAUT", "alarm": "ALM-TR-024",
        "label": "Anomalie de roulement", "auto": 900,
        "impact": "Ordre de marche limité à 45 km/h.",
        "actions": [
            {"id": "withdraw_train", "label": "Retirer la rame"},
            {"id": "ack", "label": "Maintenir avec limitation"},
        ],
    },
    "escalator_fault": {
        "category": "STATION", "severity": "ATTENTION", "alarm": "ALM-ST-011",
        "label": "Escalier mécanique indisponible", "auto": 900,
        "impact": "Réduction de la capacité d'évacuation du quai, affluence aggravée.",
        "actions": [
            {"id": "dispatch_repair", "label": "Envoyer un technicien", "hint": "remise en service sous 2 min"},
            {"id": "restrict_access", "label": "Restreindre l'accès au quai"},
            {"id": "ack", "label": "Prendre en compte"},
        ],
    },
    "lift_fault": {
        "category": "STATION", "severity": "ATTENTION", "alarm": "ALM-ST-012",
        "label": "Ascenseur hors service", "auto": 1200,
        "impact": "Accessibilité dégradée, information voyageurs obligatoire.",
        "actions": [
            {"id": "dispatch_repair", "label": "Envoyer un technicien"},
            {"id": "restrict_access", "label": "Restreindre l'accès"},
            {"id": "ack", "label": "Prendre en compte"},
        ],
    },
    "psd_fault": {
        "category": "STATION", "severity": "DEFAUT", "alarm": "ALM-ST-014",
        "label": "Portes palières en défaut", "auto": 600,
        "impact": "Arrêts prolongés (+10 s) et risque de non-desserte.",
        "actions": [
            {"id": "dispatch_repair", "label": "Envoyer un technicien"},
            {"id": "restrict_access", "label": "Restreindre l'accès au quai"},
            {"id": "ack", "label": "Prendre en compte"},
        ],
    },
    "crowding": {
        "category": "STATION", "severity": "ATTENTION", "alarm": "ALM-ST-002",
        "label": "Affluence exceptionnelle", "auto": 600,
        "impact": "Temps d'arrêt allongés, risque de retard et de saturation.",
        "actions": [
            {"id": "restrict_access", "label": "Restreindre l'accès", "hint": "réduit l'affluence de 30 %"},
            {"id": "reinforce_info", "label": "Renforcer l'information voyageurs"},
            {"id": "ack", "label": "Prendre en compte"},
        ],
    },
    "switch_failure": {
        "category": "INFRASTRUCTURE", "severity": "CRITIQUE", "alarm": "ALM-IF-031",
        "label": "Défaut d'aiguillage", "auto": None,
        "impact": "Retournements allongés (+80 s), intervalle dégradé au terminus.",
        "actions": [
            {"id": "local_mode", "label": "Passer l'aiguillage en mode local", "hint": "pénalité réduite à 35 s"},
            {"id": "dispatch_repair", "label": "Envoyer une équipe infrastructure"},
            {"id": "ack", "label": "Prendre en compte"},
        ],
    },
    "power_anomaly": {
        "category": "INFRASTRUCTURE", "severity": "CRITIQUE", "alarm": "ALM-IF-041",
        "label": "Anomalie d'alimentation traction", "auto": None,
        "impact": "Restriction de vitesse 40 km/h sur un canton.",
        "actions": [
            {"id": "dispatch_repair", "label": "Envoyer une équipe traction"},
            {"id": "ack", "label": "Maintenir la restriction"},
        ],
    },
    "signal_anomaly": {
        "category": "INFRASTRUCTURE", "severity": "DEFAUT", "alarm": "ALM-IF-052",
        "label": "Anomalie de signalisation", "auto": 480,
        "impact": "Restriction de vitesse 50 km/h sur le canton concerné.",
        "actions": [
            {"id": "dispatch_repair", "label": "Envoyer une équipe signalisation"},
            {"id": "ack", "label": "Prendre en compte"},
        ],
    },
    "track_obstruction": {
        "category": "INFRASTRUCTURE", "severity": "CRITIQUE", "alarm": "ALM-IF-061",
        "label": "Obstacle sur la voie", "auto": None,
        "impact": "Canton bloqué : les rames sont retenues en amont.",
        "actions": [
            {"id": "intervene_track", "label": "Engager une intervention voie", "hint": "dégagement sous 2 min"},
            {"id": "secure", "label": "Maintenir le canton fermé"},
        ],
    },
    "access_incident": {
        "category": "STATION", "severity": "ATTENTION", "alarm": "ALM-ST-021",
        "label": "Anomalie d'accès", "auto": 480,
        "impact": "Accès restreint, affluence concentrée sur les autres accès.",
        "actions": [
            {"id": "restrict_access", "label": "Restreindre l'accès"},
            {"id": "close_station", "label": "Fermer l'accès principal"},
            {"id": "ack", "label": "Prendre en compte"},
        ],
    },
}


class Incident:
    def __init__(self, inc_id: str, type_id: str, definition: dict, clock: str,
                 sim_t: float) -> None:
        self.id = inc_id
        self.type = type_id
        self.category = definition["category"]
        self.severity = definition["severity"]
        self.alarm_code = definition["alarm"]
        self.label = definition["label"]
        self.impact = definition["impact"]
        self.actions = definition["actions"]
        self.created_t = sim_t
        self.created_clock = clock
        self.updated_clock = clock
        self.state = NEW
        self.title = definition["label"]
        self.description = ""
        self.train_id: str | None = None
        self.station_id: str | None = None
        self.switch_id: str | None = None
        self.segment_id: str | None = None
        self.equipment_id: str | None = None
        self.origin_label = ""
        self.resolve_at: float | None = None
        self.taken: list[dict] = []
        self.log: list[dict] = []
        self.effects: dict = {}
        self.pedagogic: str | None = None
        self.seeded = False
        self.resolved_clock: str | None = None
        self.resolution = ""

    def add_log(self, clock: str, text: str) -> None:
        self.log.append({"clock": clock, "text": text})
        self.updated_clock = clock

    def to_dict(self) -> dict:
        return {
            "id": self.id, "type": self.type, "category": self.category,
            "severity": self.severity, "label": self.label, "title": self.title,
            "description": self.description, "state": self.state,
            "impact": self.impact, "created": self.created_clock,
            "updated": self.updated_clock, "origin": self.origin_label,
            "train": self.train_id, "station": self.station_id,
            "switch": self.switch_id, "segment": self.segment_id,
            "equipment": self.equipment_id, "actions": self.actions,
            "taken": self.taken, "log": self.log[-10:],
            "pedagogic": self.pedagogic, "alarm_code": self.alarm_code,
            "resolved": self.resolved_clock, "resolution": self.resolution,
        }


class IncidentManager:
    def __init__(self, sim) -> None:
        self.sim = sim
        self.incidents: list[Incident] = []
        self.counter = 100
        self.blocked_segments: set[str] = set()
        self._last_spawn_check = sim.sim_seconds

    # -- utilitaires ----------------------------------------------------
    def _clock(self) -> str:
        return self.sim.clock

    def active(self) -> list[Incident]:
        return [i for i in self.incidents if i.state not in (RESOLVED, CLOSED)]

    def find(self, inc_id: str) -> Incident | None:
        return next((i for i in self.incidents if i.id == inc_id), None)

    def has(self, type_id: str, station=None, train=None) -> bool:
        for inc in self.active():
            if inc.type != type_id:
                continue
            if station is not None and inc.station_id != station.id:
                continue
            if train is not None and inc.train_id != train.id:
                continue
            return True
        return False

    def is_segment_blocked(self, seg_id: str | None) -> bool:
        return seg_id in self.blocked_segments if seg_id else False

    # -- cycle de vie ---------------------------------------------------
    def tick(self, dt: float) -> None:
        now = self.sim.sim_seconds
        for inc in list(self.active()):
            if inc.resolve_at and now >= inc.resolve_at:
                self._resolve(inc, "Conditions de retour à la normale")
        # Procédure d'office : une situation critique non traitée ne doit pas
        # bloquer indéfiniment l'exploitation.
        for inc in list(self.active()):
            age = now - inc.created_t
            if inc.type == "immobilization" and not inc.taken and age > 420:
                self.sim.log("warn", "exploitation",
                             f"{inc.id} — dégagement d'office de la rame engagé (défaut non traité)")
                self.action(inc.id, "tow_train")
            elif inc.type == "track_obstruction" and not inc.taken and age > 600:
                self.sim.log("warn", "exploitation",
                             f"{inc.id} — intervention voie d'office engagée")
                self.action(inc.id, "intervene_track")
            elif inc.type == "door_fault" and not inc.taken and age > 300:
                self.sim.log("warn", "maintenance",
                             f"{inc.id} — isolation d'office de la porte défaillante")
                self.action(inc.id, "isolate_door")
            elif inc.type == "traction_defect" and not inc.taken and age > 600:
                self.sim.log("warn", "exploitation",
                             f"{inc.id} — retrait d'office de la rame dégradée")
                self.action(inc.id, "withdraw_train")
        if len(self.active()) >= 6:
            return
        base = 1.9 * self.sim.cfg.incident_rate
        factor = {"facile": 0.65, "standard": 1.0, "exigeant": 1.5}.get(
            self.sim.cfg.difficulty, 1.0)
        if self.sim.phase()[0] in ("morning_peak", "evening_peak"):
            factor *= 1.15
        p = base * factor * dt / 3600.0
        if self.sim.rng.random() < p:
            self._spawn_random()

    # -- generation -----------------------------------------------------
    def _spawn_random(self) -> None:
        sim = self.sim
        choices: list[tuple[str, float]] = [
            ("door_fault", 1.0), ("traction_defect", 0.55), ("comms_lost", 0.42),
            ("passenger_alarm", 0.5), ("immobilization", 0.2), ("flat_wheel", 0.22),
            ("escalator_fault", 0.6), ("lift_fault", 0.4), ("psd_fault", 0.45),
            ("crowding", 0.55), ("switch_failure", 0.18), ("power_anomaly", 0.12),
            ("signal_anomaly", 0.25), ("track_obstruction", 0.09), ("access_incident", 0.3),
        ]
        active_types = {i.type for i in self.active()}
        trains = [t for t in sim.trains.values() if t.in_service and t.state != IMMOBILIZED]
        stations = [s for s in sim.net.stations if s.access_state != "CLOSED"]
        if not trains:
            choices = [(t, w) for t, w in choices if t in ("escalator_fault", "lift_fault",
                                                           "psd_fault", "crowding",
                                                           "signal_anomaly", "access_incident")]
        weighted = [(t, w * (0.35 if t in active_types else 1.0)) for t, w in choices]
        total = sum(w for _, w in weighted)
        r = sim.rng.uniform(0, total)
        chosen = weighted[-1][0]
        for t, w in weighted:
            r -= w
            if r <= 0:
                chosen = t
                break
        try:
            if chosen in ("door_fault", "traction_defect", "comms_lost",
                          "passenger_alarm", "immobilization", "flat_wheel"):
                candidates = [t for t in trains if not self.has(chosen, train=t)]
                if not candidates:
                    return
                train = sim.rng.choice(candidates)
                if chosen == "passenger_alarm":
                    candidates = [t for t in candidates if t.state in (DWELL, RUNNING)]
                    if not candidates:
                        return
                    train = sim.rng.choice(candidates)
                self.create(chosen, train=train)
            elif chosen in ("escalator_fault", "lift_fault", "psd_fault"):
                eq_type = {"escalator_fault": "escalator", "lift_fault": "lift",
                           "psd_fault": "psd"}[chosen]
                eqs = [e for e in sim.net.equipment if e.type == eq_type and e.state == "OK"
                       and not any(i.equipment_id == e.id for i in self.active())]
                if not eqs:
                    return
                self.create(chosen, equipment=sim.rng.choice(eqs))
            elif chosen == "crowding":
                candidates = [s for s in stations if not self.has("crowding", station=s)]
                if not candidates:
                    return
                self.create("crowding", station=sim.rng.choice(candidates))
            elif chosen == "switch_failure":
                candidates = [s for s in sim.net.switches
                              if s.state == "NORMAL" and not any(i.switch_id == s.id for i in self.active())]
                if not candidates:
                    return
                self.create("switch_failure", switch=sim.rng.choice(candidates))
            elif chosen in ("power_anomaly", "signal_anomaly", "track_obstruction"):
                candidates = [s for s in sim.net.segments
                              if s.id not in self.blocked_segments
                              and not any(i.segment_id == s.id for i in self.active())]
                if not candidates:
                    return
                self.create(chosen, segment=sim.rng.choice(candidates))
            elif chosen == "access_incident":
                st = sim.rng.choice(stations)
                self.create("access_incident", station=st)
        except Exception as exc:  # pragma: no cover
            sim.log("error", "system", f"Génération d'incident interrompue : {exc}")

    def create(self, type_id: str, train=None, station=None, switch=None,
               segment=None, equipment=None, seeded: bool = False) -> Incident | None:
        definition = TYPE_DEFS.get(type_id)
        if not definition:
            return None
        self.counter += 1
        inc = Incident(f"INC-{self.counter:04d}", type_id, definition,
                       self._clock(), self.sim.sim_seconds)
        inc.seeded = seeded
        if train is not None:
            inc.train_id = train.id
            inc.origin_label = f"Rame {train.id}"
        if station is not None:
            inc.station_id = station.id
            inc.origin_label = f"Station {station.name}"
        if switch is not None:
            inc.switch_id = switch.id
            inc.origin_label = switch.name
        if segment is not None:
            inc.segment_id = segment.id
            inc.origin_label = f"Canton {segment.from_id}–{segment.to_id}"
        if equipment is not None:
            inc.equipment_id = equipment.id
            inc.origin_label = f"{equipment.label}"
            if equipment.station_id:
                inc.station_id = equipment.station_id
                station = self.sim.net.by_id.get(equipment.station_id)
        self.incidents.append(inc)
        if len(self.incidents) > 160:
            self.incidents = self.incidents[-140:]
        handler = getattr(self, f"_apply_{type_id}", None)
        if handler:
            try:
                handler(inc, train=train, station=station, switch=switch,
                        segment=segment, equipment=equipment)
            except Exception as exc:  # pragma: no cover
                self.sim.log("error", "system", f"Application incident {type_id} : {exc}")
        inc.add_log(self._clock(), "Incident enregistré")
        self.sim.log("warn" if inc.severity in ("ATTENTION", "INFO") else "error",
                     "incident", f"{inc.id} — {inc.title}")
        self.sim.alarms.raise_alarm(inc.alarm_code, inc.severity, inc.origin_label,
                                    inc.title, key=f"inc:{inc.id}", incident_id=inc.id)
        self.sim.emit("incident", inc.to_dict())
        if self.sim.mode == "training":
            self.sim.training_notes.append({
                "t": self.sim.sim_seconds,
                "text": f"{inc.title} : {inc.impact} Choisissez une action dans la fiche incident.",
            })
        return inc

    # -- application des effets -----------------------------------------
    def _apply_door_fault(self, inc, train=None, **_) -> None:
        train.tech["doors"] = "FAULT"
        train.dwell_extra = 15
        train.op_state = "DEGRADED"
        inc.title = f"Défaut de porte sur {train.id}"
        inc.description = (f"La rame {train.id} signale un défaut de fermeture sur une porte. "
                           "Les temps d'arrêt sont allongés et la rame est en service dégradé.")
        inc.effects = {"dwell_extra": 15}
        train.add_history(self.sim.sim_seconds, "Défaut de porte — arrêts prolongés", "warn")
        self.sim.comms.create("SYSTÈME", "système", "DEFAUT",
                              f"{train.id} : défaut de porte détecté. Temps d'arrêt majoré. "
                              "Une isolation ou un retrait sont possibles.",
                              incident_id=inc.id,
                              options=[
                                  {"id": "ack", "label": "Prendre en compte",
                                   "effect": {"incident_action": [inc.id, "ack"]}},
                                  {"id": "isolate", "label": "Isoler la porte",
                                   "effect": {"incident_action": [inc.id, "isolate_door"]}},
                                  {"id": "withdraw", "label": "Retirer la rame du service",
                                   "effect": {"incident_action": [inc.id, "withdraw_train"]},
                                   "followup": "Retrait de la rame demandé. Acheminement vers le terminus nord."},
                              ])
        if train.delay > 45:
            inc.impact += f" Retard actuel : {train.delay:.0f} s."

    def _apply_traction_defect(self, inc, train=None, **_) -> None:
        train.tech["traction"] = "DEFECT"
        train.speed_factor = 0.65
        train.op_state = "DEGRADED"
        inc.title = f"Traction dégradée sur {train.id}"
        inc.description = (f"La rame {train.id} ne délivre que 65 % de sa puissance de traction. "
                           "Les temps de parcours augmentent et le retard se cumule.")
        inc.effects = {"speed_factor": 0.35}
        train.add_history(self.sim.sim_seconds, "Traction dégradée — vitesse réduite", "warn")
        self.sim.comms.create("SYSTÈME", "système", "DEFAUT",
                              f"{train.id} : défaut de traction. Vitesse limitée à 65 %. "
                              "Le retard va s'accentuer sur les missions suivantes.",
                              incident_id=inc.id,
                              options=[
                                  {"id": "ack", "label": "Maintenir en service dégradé",
                                   "effect": {"incident_action": [inc.id, "ack"]}},
                                  {"id": "wd", "label": "Retirer la rame",
                                   "effect": {"incident_action": [inc.id, "withdraw_train"]},
                                   "followup": "Retrait demandé. Une rame de réserve peut être insérée depuis le dépôt."},
                              ])

    def _apply_comms_lost(self, inc, train=None, **_) -> None:
        train.tech["comms"] = "LOST"
        inc.title = f"Perte de liaison avec {train.id}"
        inc.description = ("La liaison de supervision de la rame est interrompue. "
                           "La circulation se poursuit en mode autonome.")
        inc.resolve_at = self.sim.sim_seconds + 300
        train.add_history(self.sim.sim_seconds, "Perte de liaison de supervision", "warn")
        self.sim.comms.create("SYSTÈME", "système", "ATTENTION",
                              f"{train.id} : perte de la liaison de supervision. "
                              "La rame poursuit sa mission ; réinitialisation possible.",
                              incident_id=inc.id,
                              options=[
                                  {"id": "reset", "label": "Réinitialiser la liaison",
                                   "effect": {"incident_action": [inc.id, "reset_comms"]}},
                                  {"id": "ack", "label": "Surveiller la rame",
                                   "effect": {"incident_action": [inc.id, "ack"]}},
                              ])

    def _apply_passenger_alarm(self, inc, train=None, **_) -> None:
        train.state = IMMOBILIZED
        train.speed = 0.0
        train.dwell_left = 240
        train.blocked = False
        inc.title = f"Alarme voyageur sur {train.id}"
        inc.description = ("Une alarme voyageur a été déclenchée à bord. "
                           "La rame est retenue à quai le temps de la vérification.")
        inc.resolve_at = self.sim.sim_seconds + 240
        station = self.sim.net.by_id.get(train.prev_station or "")
        inc.station_id = station.id if station else None
        train.add_history(self.sim.sim_seconds, "Alarme voyageur — rame retenue", "warn")
        self.sim.comms.create(station.name if station else "SYSTÈME", "agent de station",
                              "ATTENTION",
                              f"PCC, alarme voyageur signalée à bord du {train.id}. "
                              "Un agent se rend sur place.",
                              incident_id=inc.id,
                              options=[
                                  {"id": "ack", "label": "Acquitter après vérification",
                                   "effect": {"incident_action": [inc.id, "ack_passenger"]}},
                                  {"id": "agent", "label": "Envoyer un agent supplémentaire",
                                   "effect": {"incident_action": [inc.id, "dispatch_agent"]}},
                              ])

    def _apply_immobilization(self, inc, train=None, **_) -> None:
        train.state = IMMOBILIZED
        train.speed = 0.0
        train.blocked = True
        train.dwell_left = 900
        inc.title = f"Rame immobilisée : {train.id}"
        inc.description = ("La rame est immobilisée sur la voie. Le canton est occupé et "
                           "les rames suivantes sont retenues. Un dégagement est nécessaire.")
        train.add_history(self.sim.sim_seconds, "Immobilisation sur la voie", "error")
        self.sim.comms.create("SUPERVISION", "technique", "CRITIQUE",
                              f"{train.id} : immobilisation sur la voie. Le canton est bloqué. "
                              "Redémarrage ou dégagement vers le dépôt requis.",
                              incident_id=inc.id,
                              options=[
                                  {"id": "restart", "label": "Tenter un redémarrage",
                                   "effect": {"incident_action": [inc.id, "restart_traction"]}},
                                  {"id": "tow", "label": "Dégager la rame",
                                   "effect": {"incident_action": [inc.id, "tow_train"]}},
                              ])

    def _apply_flat_wheel(self, inc, train=None, **_) -> None:
        train.speed_override = 45
        train.op_state = "DEGRADED"
        inc.title = f"Anomalie de roulement sur {train.id}"
        inc.description = ("Une anomalie de roulement est détectée : ordre de marche "
                           "limité à 45 km/h jusqu'à l'atelier.")
        inc.resolve_at = self.sim.sim_seconds + 900
        train.add_history(self.sim.sim_seconds, "Ordre de marche 45 km/h", "warn")

    def _apply_equipment(self, inc, equipment=None, station=None, **_) -> None:
        equipment.state = "DEFECT"
        equipment.history.append({"t": self.sim.sim_seconds, "text": "Défaut détecté"})
        inc.title = f"{equipment.label} — défaut"
        inc.description = (f"L'équipement « {equipment.label} » de la station "
                           f"{station.name if station else ''} est signalé indisponible.")
        if equipment.type == "psd":
            station.dwell_penalty += 10
            inc.effects["dwell_penalty"] = 10
        inc.resolve_at = self.sim.sim_seconds + (TYPE_DEFS[inc.type]["auto"] or 900)
        label = station.name if station else "EXPLOITATION"
        self.sim.comms.create(label, "agent de station", inc.severity,
                              f"PCC, nous vous signalons un défaut sur « {equipment.label} ». "
                              "Une intervention est nécessaire.",
                              incident_id=inc.id,
                              options=[
                                  {"id": "tech", "label": "Envoyer un technicien",
                                   "effect": {"incident_action": [inc.id, "dispatch_repair"]},
                                   "followup": "Technicien en route. Remise en service prévue sous peu."},
                                  {"id": "ack", "label": "Prendre en compte",
                                   "effect": {"incident_action": [inc.id, "ack"]}},
                              ])

    def _apply_escalator_fault(self, inc, equipment=None, station=None, **_) -> None:
        self._apply_equipment(inc, equipment=equipment, station=station)

    def _apply_lift_fault(self, inc, equipment=None, station=None, **_) -> None:
        self._apply_equipment(inc, equipment=equipment, station=station)

    def _apply_psd_fault(self, inc, equipment=None, station=None, **_) -> None:
        self._apply_equipment(inc, equipment=equipment, station=station)

    def _apply_crowding(self, inc, station=None, **_) -> None:
        station.crowd = min(100.0, station.crowd + 22)
        inc.title = f"Affluence exceptionnelle à {station.name}"
        inc.description = (f"L'affluence atteint un niveau critique à {station.name}. "
                           "Les temps d'arrêt sont allongés et la régularité se dégrade.")
        inc.resolve_at = self.sim.sim_seconds + 600
        self.sim.comms.create(station.name, "agent de station", "ATTENTION",
                              "PCC, forte affluence sur les quais. Les temps de montée "
                              "augmentent. Demande d'instruction.",
                              incident_id=inc.id,
                              options=[
                                  {"id": "restrict", "label": "Restreindre l'accès",
                                   "effect": {"incident_action": [inc.id, "restrict_access"]}},
                                  {"id": "info", "label": "Renforcer l'information voyageurs",
                                   "effect": {"incident_action": [inc.id, "reinforce_info"]}},
                              ])

    def _apply_switch_failure(self, inc, switch=None, **_) -> None:
        switch.state = "DEFECT"
        switch.defect = True
        switch.penalty = 80
        inc.title = f"Défaut d'aiguillage : {switch.name}"
        inc.description = ("L'aiguillage ne répond plus en commande centralisée. "
                           "Les retournements sont allongés et l'intervalle au terminus se dégrade.")
        inc.effects = {"penalty": 80}
        self.sim.comms.create("INFRASTRUCTURE", "technique", "CRITIQUE",
                              f"{switch.name} : défaut de commande. Les retournements "
                              "sont allongés de 80 s. Mode local disponible.",
                              incident_id=inc.id,
                              options=[
                                  {"id": "local", "label": "Passer en mode local",
                                   "effect": {"incident_action": [inc.id, "local_mode"]}},
                                  {"id": "tech", "label": "Envoyer une équipe",
                                   "effect": {"incident_action": [inc.id, "dispatch_repair"]}},
                              ])

    def _apply_power_anomaly(self, inc, segment=None, **_) -> None:
        segment.restriction = 40
        inc.title = f"Alimentation traction : {segment.from_id}–{segment.to_id}"
        inc.description = ("Une anomalie d'alimentation est détectée. Une restriction "
                           "de vitesse à 40 km/h est appliquée sur le canton.")
        inc.effects = {"restriction": 40, "previous": None}
        self.sim.comms.create("ÉNERGIE", "technique", "CRITIQUE",
                              f"PCC, anomalie d'alimentation sur le canton "
                              f"{segment.from_id}–{segment.to_id}. Restriction 40 km/h appliquée. "
                              "Équipe traction sollicitée.",
                              incident_id=inc.id,
                              options=[
                                  {"id": "tech", "label": "Envoyer une équipe traction",
                                   "effect": {"incident_action": [inc.id, "dispatch_repair"]}},
                                  {"id": "ack", "label": "Maintenir la restriction",
                                   "effect": {"incident_action": [inc.id, "ack"]}},
                              ])

    def _apply_signal_anomaly(self, inc, segment=None, **_) -> None:
        segment.restriction = 50
        inc.title = f"Signalisation : {segment.from_id}–{segment.to_id}"
        inc.description = ("Anomalie de signalisation fictive sur le canton. "
                           "Restriction de vitesse 50 km/h et surveillance renforcée.")
        inc.effects = {"restriction": 50, "previous": None}
        inc.resolve_at = self.sim.sim_seconds + 480

    def _apply_track_obstruction(self, inc, segment=None, **_) -> None:
        self.blocked_segments.add(segment.id)
        inc.title = f"Obstacle sur la voie : {segment.from_id}–{segment.to_id}"
        inc.description = ("Un obstacle est signalé sur la voie. Le canton est fermé, "
                           "les rames sont retenues en amont.")
        inc.effects = {"blocked": segment.id}
        self.sim.comms.create("VOIE", "technique", "CRITIQUE",
                              f"Canton {segment.from_id}–{segment.to_id} : obstacle signalé. "
                              "Circulation interrompue dans le canton.",
                              incident_id=inc.id,
                              options=[
                                  {"id": "intervene", "label": "Engager une intervention voie",
                                   "effect": {"incident_action": [inc.id, "intervene_track"]}},
                                  {"id": "secure", "label": "Maintenir la fermeture",
                                   "effect": {"incident_action": [inc.id, "secure"]}},
                              ])

    def _apply_access_incident(self, inc, station=None, **_) -> None:
        station.access_state = "RESTRICTED"
        inc.title = f"Anomalie d'accès à {station.name}"
        inc.description = ("Un accès de la station est indisponible. L'affluence se reporte "
                           "sur les autres accès et les temps d'arrêt augmentent.")
        inc.effects = {"access": "RESTRICTED"}
        inc.resolve_at = self.sim.sim_seconds + 480
        self.sim.comms.create(station.name, "agent de station", "ATTENTION",
                              "PCC, un accès est indisponible. Nous avons restreint "
                              "l'accès au quai. Merci de confirmer la conduite à tenir.",
                              incident_id=inc.id,
                              options=[
                                  {"id": "restrict", "label": "Restreindre l'accès",
                                   "effect": {"incident_action": [inc.id, "restrict_access"]}},
                                  {"id": "close", "label": "Fermer l'accès principal",
                                   "effect": {"incident_action": [inc.id, "close_station"]}},
                              ])

    # -- actions --------------------------------------------------------
    def action(self, inc_id: str, action_id: str) -> dict:
        inc = self.find(inc_id)
        if not inc:
            return {"ok": False, "error": "Incident introuvable"}
        if inc.state in (RESOLVED, CLOSED):
            return {"ok": False, "error": "Incident déjà clôturé"}
        handler = getattr(self, f"_act_{action_id}", None)
        if not handler:
            return {"ok": False, "error": "Action inconnue"}
        if action_id != "ack":
            allowed = {a["id"] for a in inc.actions}
            if action_id not in allowed:
                return {"ok": False, "error": "Action non applicable à cet incident"}
        result = handler(inc)
        if result.get("ok"):
            inc.state = result.get("state", WORKING)
            inc.taken.append({"clock": self._clock(), "action": action_id,
                               "label": result.get("label", action_id)})
            inc.add_log(self._clock(), result.get("label", action_id))
            self.sim.stats.record_action(f"{inc.id} — {result.get('label', action_id)}")
            self.sim.emit("incident", inc.to_dict())
            if inc.state in (RESOLVED, CLOSED):
                self.sim.alarms.resolve_incident(inc.id)
        return result

    def _act_ack(self, inc) -> dict:
        return {"ok": True, "state": ANALYSIS, "label": "Incident pris en compte par le PCC"}

    def _act_isolate_door(self, inc) -> dict:
        train = self.sim.trains.get(inc.train_id or "")
        if not train:
            return {"ok": False, "error": "Rame introuvable"}
        train.tech["doors"] = "ISOLATED"
        train.dwell_extra = 6
        inc.resolve_at = self.sim.sim_seconds + 300
        train.add_history(self.sim.sim_seconds, "Porte isolée — service maintenu", "warn")
        return {"ok": True, "state": WORKING, "label": "Porte isolée, service maintenu (+6 s d'arrêt)"}

    def _act_withdraw_train(self, inc) -> dict:
        train = self.sim.trains.get(inc.train_id or "")
        if not train:
            return {"ok": False, "error": "Rame introuvable"}
        if not train.in_service:
            return {"ok": False, "error": "Rame déjà hors service"}
        train.withdrawn = True
        train.add_history(self.sim.sim_seconds, "Retrait du service demandé", "warn")
        inc.state = WORKING
        inc.resolve_at = self.sim.sim_seconds + 600
        return {"ok": True, "state": WORKING, "label": "Retrait de la rame demandé"}

    def _act_restart_traction(self, inc) -> dict:
        train = self.sim.trains.get(inc.train_id or "")
        if not train:
            return {"ok": False, "error": "Rame introuvable"}
        result = self.sim.cmd_train_action(train=train.id, action="restart_traction")
        if not result.get("ok"):
            return result
        if result.get("success"):
            return {"ok": True, "state": RESOLVED, "label": "Redémarrage réussi"}
        return {"ok": True, "state": WORKING, "label": "Redémarrage refusé — défaut persistant"}

    def _act_tow_train(self, inc) -> dict:
        train = self.sim.trains.get(inc.train_id or "")
        if not train:
            return {"ok": False, "error": "Rame introuvable"}
        train.blocked = False
        inc.resolve_at = self.sim.sim_seconds + 90
        inc.state = WORKING
        return {"ok": True, "state": WORKING, "label": "Dégagement de la rame engagé (90 s)"}

    def _act_secure(self, inc) -> dict:
        inc.state = WORKING
        return {"ok": True, "state": WORKING, "label": "Situation sécurisée, surveillance maintenue"}

    def _act_ack_passenger(self, inc) -> dict:
        train = self.sim.trains.get(inc.train_id or "")
        if not train:
            return {"ok": False, "error": "Rame introuvable"}
        inc.resolve_at = self.sim.sim_seconds + 60
        return {"ok": True, "state": WORKING, "label": "Alarme voyageur vérifiée, reprise imminente"}

    def _act_dispatch_agent(self, inc) -> dict:
        inc.resolve_at = min(inc.resolve_at or 1e9, self.sim.sim_seconds + 150)
        self.sim.comms.create("PCC", "exploitation", "INFO",
                              f"Agent envoyé à quai pour l'incident {inc.id}.")
        return {"ok": True, "state": WORKING, "label": "Agent envoyé à quai"}

    def _act_reset_comms(self, inc) -> dict:
        train = self.sim.trains.get(inc.train_id or "")
        if train:
            train.tech["comms"] = "OK"
            train.add_history(self.sim.sim_seconds, "Liaison réinitialisée", "ok")
        return {"ok": True, "state": RESOLVED, "label": "Liaison réinitialisée"}

    def _act_dispatch_repair(self, inc) -> dict:
        inc.resolve_at = self.sim.sim_seconds + 120
        return {"ok": True, "state": WORKING, "label": "Équipe technique engagée (2 min)"}

    def _act_local_mode(self, inc) -> dict:
        sw = next((s for s in self.sim.net.switches if s.id == inc.switch_id), None)
        if not sw:
            return {"ok": False, "error": "Aiguillage introuvable"}
        sw.defect = True
        sw.state = "LOCAL"
        sw.penalty = 35
        self.sim.log("warn", "infrastructure", f"{sw.name} — commande locale établie")
        return {"ok": True, "state": WORKING,
                "label": "Aiguillage en mode local, pénalité réduite à 35 s"}

    def _act_restrict_access(self, inc) -> dict:
        station = self.sim.net.by_id.get(inc.station_id or "")
        if not station:
            return {"ok": False, "error": "Station introuvable"}
        station.access_state = "RESTRICTED"
        station.crowd *= 0.75
        if inc.type == "crowding":
            inc.resolve_at = min(inc.resolve_at or 1e9, self.sim.sim_seconds + 180)
        return {"ok": True, "state": WORKING, "label": "Accès restreint, information voyageurs diffusée"}

    def _act_close_station(self, inc) -> dict:
        station = self.sim.net.by_id.get(inc.station_id or "")
        if not station:
            return {"ok": False, "error": "Station introuvable"}
        station.access_state = "CLOSED"
        station.crowd = 0
        self.sim.log("warn", "station", f"{station.name} — station fermée, desserte suspendue")
        return {"ok": True, "state": WORKING, "label": "Station fermée et desserte suspendue"}

    def _act_reinforce_info(self, inc) -> dict:
        station = self.sim.net.by_id.get(inc.station_id or "")
        if station:
            station.crowd *= 0.9
        if inc.type == "crowding":
            inc.resolve_at = min(inc.resolve_at or 1e9, self.sim.sim_seconds + 240)
        return {"ok": True, "state": WORKING, "label": "Information voyageurs renforcée"}

    def _act_intervene_track(self, inc) -> dict:
        inc.resolve_at = self.sim.sim_seconds + 120
        return {"ok": True, "state": WORKING, "label": "Intervention voie engagée (2 min)"}

    # -- resolution -----------------------------------------------------
    def _resolve(self, inc: Incident, reason: str) -> None:
        inc.state = RESOLVED
        inc.resolved_clock = self._clock()
        inc.resolution = reason
        inc.add_log(inc.resolved_clock, f"Clôture : {reason}")
        effects = inc.effects or {}
        train = self.sim.trains.get(inc.train_id or "")
        station = self.sim.net.by_id.get(inc.station_id or "")
        if inc.type in ("door_fault", "traction_defect") and train:
            if train.tech.get("doors") == "FAULT":
                train.tech["doors"] = "OK"
            train.dwell_extra = 0
            if train.tech.get("traction") == "DEFECT" and not train.withdrawn:
                train.tech["traction"] = "OK"
                train.speed_factor = 1.0
                train.op_state = "OK"
        if inc.type == "comms_lost" and train:
            train.tech["comms"] = "OK"
        if inc.type == "flat_wheel" and train:
            train.speed_override = None
            train.op_state = "OK"
        if inc.type == "passenger_alarm" and train and train.state == IMMOBILIZED:
            train.state = DWELL
            train.dwell_left = 15
        if inc.type == "immobilization" and train:
            if train.state == IMMOBILIZED:
                if inc.taken and inc.taken[-1]["action"] == "tow_train":
                    self.sim._send_to_depot(train)
                else:
                    train.state = DWELL
                    train.dwell_left = 30
                    train.blocked = False
            train.blocked = False
        if inc.type == "switch_failure" and inc.switch_id:
            sw = next((s for s in self.sim.net.switches if s.id == inc.switch_id), None)
            if sw:
                sw.state = "NORMAL"
                sw.penalty = 0.0
                sw.defect = False
        if inc.type in ("power_anomaly", "signal_anomaly") and inc.segment_id:
            seg = next((s for s in self.sim.net.segments if s.id == inc.segment_id), None)
            if seg:
                seg.restriction = None
        if inc.type == "track_obstruction" and inc.effects.get("blocked"):
            self.blocked_segments.discard(inc.effects["blocked"])
            inc.resolve_at = None
        if inc.equipment_id:
            eq = next((e for e in self.sim.net.equipment if e.id == inc.equipment_id), None)
            if eq:
                eq.state = "OK"
                eq.history.append({"t": self.sim.sim_seconds, "text": "Remis en service"})
            if inc.type == "psd_fault" and station:
                station.dwell_penalty = max(0.0, station.dwell_penalty - 10)
        if inc.type == "access_incident" and station:
            station.access_state = "OPEN"
        if inc.type == "crowding" and station:
            station.crowd = min(station.crowd, 62)
        self.sim.alarms.resolve_incident(inc.id)
        self.sim.stats.record_incident(inc, True)
        self.sim.log("info", "incident", f"{inc.id} — clôturé : {reason}")
        self.sim.comms.create(inc.origin_label, "système", "INFO",
                              f"Incident {inc.id} clôturé : {reason}.")
        self.sim.emit("incident", inc.to_dict())
        if self.sim.mode == "training":
            self.sim.training_notes.append({
                "t": self.sim.sim_seconds,
                "text": f"Incident {inc.id} clôturé. Les conditions de circulation reviennent progressivement à la normale.",
            })

    # -- aides pour les commandes rame ----------------------------------
    def action_for_train(self, train, action: str) -> None:
        for inc in self.active():
            if inc.train_id != train.id:
                continue
            if not any(a["id"] == action for a in inc.actions) and action != "isolate_door":
                continue
            inc.state = WORKING
            inc.taken.append({"clock": self._clock(), "action": action, "label": action})
            inc.add_log(self._clock(), "Action appliquée depuis la fiche rame")
            if action == "isolate_door":
                inc.resolve_at = self.sim.sim_seconds + 300

    def resolve_for_train(self, train, type_id: str) -> None:
        for inc in self.active():
            if inc.train_id == train.id and inc.type == type_id:
                self._resolve(inc, "Défaut traité sur la rame")

    def resolve_for_equipment(self, equipment) -> None:
        for inc in self.active():
            if inc.equipment_id == equipment.id:
                self._resolve(inc, "Équipement réarmé")

    # -- export ---------------------------------------------------------
    def to_list(self) -> list[dict]:
        ordered = sorted(self.incidents,
                         key=lambda i: (i.state in (RESOLVED, CLOSED),
                                        SEVERITY_ORDER.get(i.severity, 4),
                                        -i.created_t))
        return [i.to_dict() for i in ordered[:60]]

    def export(self) -> dict:
        return {
            "counter": self.counter,
            "blocked_segments": list(self.blocked_segments),
            "incidents": [{
                "id": i.id, "type": i.type, "state": i.state, "title": i.title,
                "description": i.description, "train_id": i.train_id,
                "station_id": i.station_id, "switch_id": i.switch_id,
                "segment_id": i.segment_id, "equipment_id": i.equipment_id,
                "origin_label": i.origin_label, "created_t": i.created_t,
                "created_clock": i.created_clock, "resolve_at": i.resolve_at,
                "taken": i.taken, "log": i.log, "effects": i.effects,
                "resolve_clock": i.resolved_clock, "resolution": i.resolution,
            } for i in self.incidents],
        }

    def import_data(self, data: dict) -> None:
        self.counter = data.get("counter", 100)
        self.blocked_segments = set(data.get("blocked_segments", []))
        self.incidents = []
        for d in data.get("incidents", []):
            definition = TYPE_DEFS.get(d["type"])
            if not definition:
                continue
            inc = Incident(d["id"], d["type"], definition, d["created_clock"],
                           d["created_t"])
            for key in ("state", "title", "description", "train_id", "station_id",
                        "switch_id", "segment_id", "equipment_id", "origin_label",
                        "resolve_at", "taken", "log", "effects", "resolution"):
                if key in d:
                    setattr(inc, key, d[key])
            inc.resolved_clock = d.get("resolve_clock")
            self.incidents.append(inc)
