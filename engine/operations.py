"""Centre d'exploitation : scénarios, crises, itinéraires, information,
maintenance et postes de travail.

Le module ne remplace pas le moteur de circulation : il l'orchestre. Toutes
les actions qui modifient la ligne passent par les commandes existantes de
``Simulation`` afin de conserver les mêmes règles de sécurité, le journal, les
alarmes et la persistance.
"""
from __future__ import annotations

import copy
import math
from datetime import datetime

from .fleet import GARAGE, MAINTENANCE, WITHDRAWN

# Types d'incidents pouvant être ciblés par un scénario.
TRAIN_INCIDENTS = {"door_fault", "traction_defect", "comms_lost",
                   "passenger_alarm", "immobilization", "flat_wheel"}
STATION_INCIDENTS = {"escalator_fault", "lift_fault", "psd_fault", "crowding",
                     "access_incident"}
SEGMENT_INCIDENTS = {"power_anomaly", "signal_anomaly", "track_obstruction"}
SWITCH_INCIDENTS = {"switch_failure"}

EVENT_TYPES = {"incident", "restriction", "headway", "info", "station_access",
               "crisis"}
INFO_LEVELS = {"INFO", "ATTENTION", "CRITIQUE"}
PLAN_MODES = {"NORMAL", "DEGRADED", "PARTIAL", "SUSPENDED"}

# Rôles : le serveur attribue un rôle par client WebSocket. Le PCC conserve
# toutes les autorisations ; les autres postes disposent d'un périmètre métier.
ROLE_DEFS = {
    "PCC": {
        "label": "PCC — régulation",
        "description": "Commande complète de la ligne, des rames et de la régulation.",
        "color": "accent",
    },
    "STATION": {
        "label": "Chef de station",
        "description": "Accès, portes palières, systèmes de station et alertes locales.",
        "color": "warn",
    },
    "MAINTENANCE": {
        "label": "Maintenance",
        "description": "Équipements, réarmement des rames, dépôt et interventions.",
        "color": "ok",
    },
    "INFO": {
        "label": "Information voyageurs",
        "description": "Annonces, plan de transport dégradé et messages voyageurs.",
        "color": "info",
    },
    "INSTRUCTOR": {
        "label": "Formateur",
        "description": "Scénarios, crises, débriefing et pilotage pédagogique.",
        "color": "crit",
    },
}

# Scénarios livrés avec le simulateur. Les événements sont relatifs au début.
BUILTIN_SCENARIOS = {
    "pointe": {
        "id": "pointe", "label": "Pointe sous tension",
        "description": "Affluence, défaut de porte et restriction de vitesse pendant la pointe.",
        "duration": 900, "headway": 165, "crowd": "normal",
        "objectives": {"punctuality": 88, "regularity": 82, "incidents": 70},
        "events": [
            {"at": 120, "type": "incident", "incident": "crowding", "target": "GAR"},
            {"at": 260, "type": "incident", "incident": "door_fault", "target": "auto"},
            {"at": 480, "type": "restriction", "target": "auto", "kmh": 40},
            {"at": 630, "type": "info", "level": "ATTENTION",
             "text": "Trafic ralenti : adaptation des temps de parcours en cours."},
        ],
    },
    "tunnel": {
        "id": "tunnel", "label": "Évacuation tunnel",
        "description": "Une rame est arrêtée en interstation : sécuriser, évacuer, rétablir.",
        "duration": 900, "headway": 180, "crowd": "normal",
        "objectives": {"punctuality": 75, "regularity": 70, "incidents": 60},
        "events": [
            {"at": 90, "type": "crisis", "crisis": "tunnel", "target": "auto"},
            {"at": 240, "type": "info", "level": "CRITIQUE",
             "text": "Évacuation en cours dans le tunnel. Circulation interrompue localement."},
        ],
    },
    "signal": {
        "id": "signal", "label": "Signalisation dégradée",
        "description": "Anomalie de signalisation puis obstacle sur la voie : itinéraires et délais.",
        "duration": 960, "headway": 175, "crowd": "normal",
        "objectives": {"punctuality": 82, "regularity": 78, "incidents": 75},
        "events": [
            {"at": 90, "type": "incident", "incident": "signal_anomaly", "target": "auto"},
            {"at": 360, "type": "incident", "incident": "track_obstruction", "target": "auto"},
            {"at": 540, "type": "info", "level": "ATTENTION",
             "text": "Intervention en voie : certains trains sont retenus en amont."},
        ],
    },
    "stade": {
        "id": "stade", "label": "Sortie de stade",
        "description": "Affluence exceptionnelle à Grand Stade et accès à réguler.",
        "duration": 1080, "headway": 150, "crowd": "high",
        "objectives": {"punctuality": 85, "regularity": 80, "incidents": 70},
        "events": [
            {"at": 150, "type": "incident", "incident": "crowding", "target": "GST"},
            {"at": 300, "type": "station_access", "target": "GST", "access": "RESTRICTED"},
            {"at": 720, "type": "headway", "seconds": 170},
        ],
    },
}

# Procédures de crise. Chaque étape est une preuve d'action, pas un simple
# commentaire : la clôture exige toutes les étapes obligatoires.
CRISIS_DEFS = {
    "station_fire": {
        "label": "Incendie en station", "scope": "station", "severity": "CRITIQUE",
        "description": "Alerte incendie, évacuation de la station et sécurisation des accès.",
        "steps": [
            {"id": "alerte", "label": "Déclencher l'alerte et fermer la station"},
            {"id": "evac", "label": "Lancer l'évacuation des quais et couloirs"},
            {"id": "psd", "label": "Vérifier la condamnation des portes palières"},
            {"id": "secours", "label": "Engager les secours et sécuriser les accès"},
            {"id": "compte", "label": "Confirmer l'évacuation complète et le bilan humain"},
            {"id": "journal", "label": "Consigner la chronologie et informer l'exploitation"},
        ],
    },
    "tunnel": {
        "label": "Évacuation tunnel", "scope": "train", "severity": "CRITIQUE",
        "description": "Rame immobilisée entre deux stations, évacuation par la voie.",
        "steps": [
            {"id": "protection", "label": "Protéger la section et arrêter les rames voisines"},
            {"id": "evac", "label": "Déclencher l'évacuation tunnel"},
            {"id": "acces", "label": "Ouvrir les accès de secours et guider les voyageurs"},
            {"id": "compte", "label": "Compter les voyageurs évacués et vérifier la rame"},
            {"id": "reprise", "label": "Libérer la section et autoriser la reprise"},
            {"id": "journal", "label": "Consigner l'événement et informer les voyageurs"},
        ],
    },
    "obstruction": {
        "label": "Obstacle sur la voie", "scope": "segment", "severity": "CRITIQUE",
        "description": "Section fermée, intervention voie et reprise progressive.",
        "steps": [
            {"id": "fermeture", "label": "Fermer la section et retenir les rames"},
            {"id": "canton", "label": "Vérifier l'absence de rame engagée dans le canton"},
            {"id": "intervention", "label": "Engager l'intervention voie et sécuriser la zone"},
            {"id": "degagement", "label": "Confirmer le dégagement de l'obstacle"},
            {"id": "essai", "label": "Effectuer une reconnaissance avant réouverture"},
            {"id": "reouverture", "label": "Rétablir la circulation et informer le PCC"},
        ],
    },
    "power": {
        "label": "Défaut d'alimentation", "scope": "segment", "severity": "DEFAUT",
        "description": "Restriction traction, isolement et retour à la normale.",
        "steps": [
            {"id": "restriction", "label": "Appliquer la restriction de vitesse"},
            {"id": "isolement", "label": "Faire isoler la zone par l'équipe traction"},
            {"id": "verif", "label": "Vérifier la continuité d'alimentation"},
            {"id": "levee", "label": "Lever la restriction et contrôler la reprise"},
            {"id": "journal", "label": "Consigner l'intervention et les impacts"},
        ],
    },
    "crowd": {
        "label": "Affluence de crise", "scope": "station", "severity": "ATTENTION",
        "description": "Saturation d'un quai : réguler les accès et renforcer l'information.",
        "steps": [
            {"id": "restriction", "label": "Restreindre l'accès au quai"},
            {"id": "information", "label": "Diffuser une consigne voyageurs"},
            {"id": "flux", "label": "Établir un sens de circulation et un point de comptage"},
            {"id": "renfort", "label": "Demander un renfort agent de station"},
            {"id": "levee", "label": "Rouvrir progressivement après décrue"},
        ],
    },
}

# Commandes autorisées par rôle. Le détail des actions de maintenance est
# contrôlé plus finement dans ``allowed()``.
ROLE_COMMANDS = {
    "PCC": "*",
    "INSTRUCTOR": {"pause", "set_speed", "ack_alarm", "ack_all", "archive_alarm",
                   "comms_reply", "incident_action", "get_reports", "list_saves",
                   "ops"},
    "STATION": {"pause", "set_speed", "station_access", "station_system",
                "station_announcement", "station_emergency", "station_clear_emergency",
                "ack_alarm", "ack_all", "archive_alarm", "comms_reply",
                "incident_action", "ops", "list_saves"},
    "MAINTENANCE": {"pause", "set_speed", "train_action", "equipment_action",
                    "ack_alarm", "ack_all", "archive_alarm", "comms_reply",
                    "incident_action", "ops", "list_saves"},
    "INFO": {"pause", "set_speed", "station_announcement", "ack_alarm", "ack_all",
             "comms_reply", "ops", "list_saves"},
}

OPS_ACTIONS = {
    "start_scenario": {"PCC", "INSTRUCTOR"},
    "finish_scenario": {"PCC", "INSTRUCTOR"},
    "start_crisis": {"PCC", "INSTRUCTOR"},
    "crisis_step": {"PCC", "INSTRUCTOR"},
    "finish_crisis": {"PCC", "INSTRUCTOR"},
    "route_action": {"PCC", "INSTRUCTOR"},
    "save_scenario": {"PCC", "INSTRUCTOR"},
    "delete_scenario": {"PCC", "INSTRUCTOR"},
    "publish_info": {"PCC", "INFO", "INSTRUCTOR"},
    "retract_info": {"PCC", "INFO", "INSTRUCTOR"},
    "service_plan": {"PCC", "INFO", "INSTRUCTOR"},
    "maintenance_start": {"PCC", "MAINTENANCE"},
    "maintenance_cancel": {"PCC", "MAINTENANCE"},
}

MAINTENANCE_ACTIONS = {"restart_traction", "isolate_door", "reset_comms",
                       "reset_train", "send_depot"}


def _clock(sim) -> str:
    return sim.clock


def _safe_float(value, default=0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


class OperationsCenter:
    """État agrégé des fonctions d'exploitation avancées."""

    def __init__(self, sim) -> None:
        self.sim = sim
        self.active_scenario: dict | None = None
        self.scenario_history: list[dict] = []
        self.custom_scenarios: dict[str, dict] = {}
        self.custom_counter = 0
        self.crisis: dict | None = None
        self.crisis_history: list[dict] = []
        self.locked_routes: set[str] = set()
        self.route_since: dict[str, dict] = {}
        self.info_messages: list[dict] = []
        self.info_counter = 0
        self.service_plan = {
            "mode": "NORMAL", "label": "Service normal", "note": "",
            "updated": _clock(sim), "updated_t": sim.sim_seconds,
        }
        self.maintenance_jobs: list[dict] = []
        self.maintenance_counter = 0
        self.last_maintenance: dict[str, dict] = {}
        self.role_activity: list[dict] = []
        self.routes = self._build_routes()
        self.role_activity.append({
            "clock": _clock(sim), "role": "PCC",
            "text": "Prise de service du poste de commande centralisé",
        })

    # ------------------------------------------------------------------
    # Rôles et autorisations
    # ------------------------------------------------------------------
    def role_defs(self) -> list[dict]:
        return [{"id": key, **value} for key, value in ROLE_DEFS.items()]

    def note_role(self, role: str, text: str = "") -> None:
        role = role.upper() if role else "PCC"
        definition = ROLE_DEFS.get(role, ROLE_DEFS["PCC"])
        self.role_activity.append({
            "clock": _clock(self.sim), "role": role,
            "text": text or f"Poste {definition['label']} connecté",
        })
        self.role_activity = self.role_activity[-40:]

    def allowed(self, role: str | None, cmd: str, args: dict | None = None) -> bool:
        if not role:
            return True
        role = role.upper()
        if role not in ROLE_DEFS:
            return False
        allowed = ROLE_COMMANDS.get(role, set())
        if allowed != "*" and cmd not in allowed:
            return False
        if cmd == "ops":
            action = (args or {}).get("action", "")
            if action not in OPS_ACTIONS:
                return role in {"PCC", "INSTRUCTOR"}
            return role in OPS_ACTIONS[action]
        if cmd == "train_action" and role == "MAINTENANCE":
            return (args or {}).get("action") in MAINTENANCE_ACTIONS
        return True

    # ------------------------------------------------------------------
    # Cycle
    # ------------------------------------------------------------------
    def tick(self, dt: float) -> None:
        self._tick_scenario()
        self._tick_crisis()
        self._tick_maintenance()

    def _tick_scenario(self) -> None:
        scenario = self.active_scenario
        if not scenario:
            return
        now = self.sim.sim_seconds
        while scenario["event_index"] < len(scenario["events"]):
            event = scenario["events"][scenario["event_index"]]
            if now < scenario["started_t"] + event["at"]:
                break
            scenario["event_index"] += 1
            try:
                self._apply_scenario_event(event, scenario)
            except Exception as exc:  # pragma: no cover - garde-fou moteur
                self.sim.log("error", "system",
                             f"Scénario {scenario['label']} : événement ignoré ({exc})")
        if now >= scenario["ends_t"]:
            self.finish_scenario(reason="Durée du scénario atteinte")

    def _tick_crisis(self) -> None:
        crisis = self.crisis
        if not crisis:
            return
        if crisis.get("target_type") == "train":
            train = self.sim.trains.get(crisis["target_id"])
            if train is None or not train.in_service:
                crisis["target_missing"] = True
        crisis["elapsed"] = round(self.sim.sim_seconds - crisis["started_t"], 0)

    def _tick_maintenance(self) -> None:
        now = self.sim.sim_seconds
        for job in list(self.maintenance_jobs):
            if job["status"] != "EN COURS":
                continue
            if now >= job["ends_t"]:
                self._complete_maintenance(job)

    # ------------------------------------------------------------------
    # Scénarios
    # ------------------------------------------------------------------
    def scenario_catalog(self) -> list[dict]:
        rows = []
        for scenario in list(BUILTIN_SCENARIOS.values()) + list(self.custom_scenarios.values()):
            rows.append(self._scenario_public(scenario))
        return rows

    def _scenario_public(self, scenario: dict) -> dict:
        data = copy.deepcopy(scenario)
        data.setdefault("custom", scenario.get("id", "").startswith("CUSTOM-"))
        data["event_count"] = len(data.get("events", []))
        # Le catalogue doit conserver les événements des scénarios personnalisés
        # pour que l'éditeur puisse les recharger. Les scénarios du catalogue
        # restent résumés : leurs événements ne sont pas divulgués à l'avance.
        if not data.get("custom"):
            data.pop("events", None)
        return data

    def _find_scenario(self, scenario_id: str) -> dict | None:
        return BUILTIN_SCENARIOS.get(scenario_id) or self.custom_scenarios.get(scenario_id)

    def start_scenario(self, scenario: str) -> dict:
        if self.active_scenario:
            return {"ok": False, "error": "Un scénario est déjà en cours"}
        definition = self._find_scenario(scenario)
        if not definition:
            return {"ok": False, "error": "Scénario inconnu"}
        events = sorted(copy.deepcopy(definition.get("events", [])),
                        key=lambda item: _safe_float(item.get("at")))
        duration = max(120, min(7200, int(definition.get("duration", 900))))
        now = self.sim.sim_seconds
        base_headway = self.sim.cfg.headway
        base_crowd = self.sim.cfg.crowd_profile
        self.active_scenario = {
            "id": definition["id"], "label": definition["label"],
            "description": definition.get("description", ""),
            "started_t": now, "started_clock": _clock(self.sim),
            "ends_t": now + duration, "duration": duration,
            "event_index": 0, "events": events,
            "created_incidents": [], "base_headway": base_headway,
            "base_crowd": base_crowd,
            "objectives": copy.deepcopy(definition.get("objectives", {})),
            "custom": definition.get("id", "").startswith("CUSTOM-"),
        }
        if definition.get("headway"):
            self.sim.cmd_set_headway(definition["headway"])
        if definition.get("crowd"):
            self.sim.cfg.crowd_profile = definition["crowd"]
        self.sim.log("info", "formation",
                     f"Scénario « {definition['label']} » démarré — {duration // 60} min")
        self.sim.comms.create("FORMATION", "exploitation", "INFO",
                              f"Scénario « {definition['label']} » lancé. "
                              f"Objectifs : ponctualité {self.active_scenario['objectives'].get('punctuality', 85)} %, "
                              "sécurité et traitement des incidents.")
        self.sim.emit("scenario_started", self._scenario_public(self.active_scenario))
        return {"ok": True, "scenario": self._scenario_public(self.active_scenario)}

    def _resolve_event_target(self, event: dict) -> dict:
        kind = event.get("type")
        target = str(event.get("target") or "auto")
        if kind == "restriction":
            return {"segment": self._pick_segment(target)}
        if kind == "station_access":
            return {"station": self._pick_station(target)}
        if kind == "incident":
            incident = event.get("incident")
            if incident in TRAIN_INCIDENTS:
                return {"train": self._pick_train(target)}
            if incident in STATION_INCIDENTS:
                return {"station": self._pick_station(target)}
            if incident in SEGMENT_INCIDENTS:
                return {"segment": self._pick_segment(target)}
            if incident in SWITCH_INCIDENTS:
                return {"switch": self._pick_switch(target)}
        if kind == "crisis":
            return {"target": target}
        return {}

    def _pick_train(self, target: str = "auto"):
        if target and target != "auto":
            train = self.sim.trains.get(target)
            if train and train.in_service:
                return train
        candidates = [t for t in self.sim.trains.values() if t.in_service]
        if not candidates:
            return None
        candidates.sort(key=lambda t: t.phys)
        return candidates[len(candidates) // 2]

    def _pick_station(self, target: str = "auto"):
        if target and target != "auto":
            station = self.sim.net.by_id.get(target)
            if station:
                return station
        candidates = [s for s in self.sim.net.stations
                      if s.access_state != "CLOSED" and s.security == "NORMAL"]
        if not candidates:
            return None
        candidates.sort(key=lambda s: s.crowd, reverse=True)
        return candidates[min(1, len(candidates) - 1)]

    def _pick_segment(self, target: str = "auto"):
        if target and target != "auto":
            segment = next((s for s in self.sim.net.segments
                            if s.id == target or str(s.idx) == target), None)
            if segment:
                return segment
        candidates = [s for s in self.sim.net.segments if not s.closed and not s.single_track]
        return candidates[len(candidates) // 2] if candidates else None

    def _pick_switch(self, target: str = "auto"):
        if target and target != "auto":
            switch = next((s for s in self.sim.net.switches if s.id == target), None)
            if switch:
                return switch
        return self.sim.net.switches[0] if self.sim.net.switches else None

    def _apply_scenario_event(self, event: dict, scenario: dict) -> None:
        kind = event.get("type")
        if kind == "incident":
            target = self._resolve_event_target(event)
            if not any(target.values()):
                return
            incident = self.sim.incidents.create(event.get("incident"), **target)
            if incident:
                scenario["created_incidents"].append(incident.id)
                self.sim.log("info", "formation",
                             f"Scénario {scenario['label']} : incident {incident.id} injecté")
            return
        if kind == "restriction":
            segment = self._resolve_event_target(event).get("segment")
            if segment:
                self.sim.cmd_set_restriction(segment.idx, event.get("kmh", 40))
            return
        if kind == "headway":
            self.sim.cmd_set_headway(event.get("seconds", self.sim.cfg.headway))
            return
        if kind == "station_access":
            station = self._resolve_event_target(event).get("station")
            if station:
                self.sim.cmd_station_access(station.id, event.get("access", "RESTRICTED"))
            return
        if kind == "info":
            self.publish_info(target="line", level=event.get("level", "INFO"),
                              text=event.get("text", "Information d'exploitation."))
            return
        if kind == "crisis":
            crisis = event.get("crisis", "obstruction")
            target = event.get("target", "auto")
            if target == "auto":
                if CRISIS_DEFS.get(crisis, {}).get("scope") == "train":
                    train = self._pick_tunnel_train()
                    target = train.id if train else ""
                elif CRISIS_DEFS.get(crisis, {}).get("scope") == "segment":
                    segment = self._pick_segment("auto")
                    target = segment.id if segment else ""
                else:
                    station = self._pick_station("auto")
                    target = station.id if station else ""
            self.start_crisis(crisis, target, auto=True)

    def finish_scenario(self, reason: str = "Clôture par le formateur") -> dict:
        scenario = self.active_scenario
        if not scenario:
            return {"ok": False, "error": "Aucun scénario en cours"}
        debrief = self._build_debrief(scenario, reason)
        self.scenario_history.insert(0, debrief)
        self.scenario_history = self.scenario_history[:20]
        self.sim.cmd_set_headway(scenario.get("base_headway") or self.sim.cfg.headway)
        self.sim.cfg.crowd_profile = scenario.get("base_crowd", "normal")
        self.active_scenario = None
        self.sim.log("info", "formation",
                     f"Scénario « {scenario['label']} » clos — score {debrief['score']}/100")
        self.sim.emit("scenario_finished", debrief)
        return {"ok": True, "debrief": debrief}

    def _build_debrief(self, scenario: dict, reason: str) -> dict:
        kpi = self.sim.kpis()
        objectives = scenario.get("objectives", {})
        created = [self.sim.incidents.find(i) for i in scenario.get("created_incidents", [])]
        created = [i for i in created if i]
        resolved = [i for i in created if i.state in ("RÉSOLU", "CLÔTURÉ")]
        incident_pct = 100.0 if not created else 100.0 * len(resolved) / len(created)
        open_critical = sum(1 for i in self.sim.incidents.active()
                            if i.severity in ("CRITIQUE", "DEFAUT"))
        safety_ok = not any(t.evacuation for t in self.sim.trains.values()) and not self.crisis
        punct_target = _safe_float(objectives.get("punctuality"), 85)
        reg_target = _safe_float(objectives.get("regularity"), 80)
        incident_target = _safe_float(objectives.get("incidents"), 70)
        objectives_rows = [
            {"key": "punctuality", "label": "Ponctualité", "actual": kpi["punctuality"],
             "target": punct_target, "unit": "%", "ok": kpi["punctuality"] >= punct_target,
             "weight": 35},
            {"key": "regularity", "label": "Régularité", "actual": kpi["regularity"],
             "target": reg_target, "unit": "%", "ok": kpi["regularity"] >= reg_target,
             "weight": 25},
            {"key": "incidents", "label": "Incidents traités", "actual": round(incident_pct, 1),
             "target": incident_target, "unit": "%", "ok": incident_pct >= incident_target,
             "weight": 20},
            {"key": "safety", "label": "Situation sécurisée", "actual": 100 if safety_ok else 0,
             "target": 100, "unit": "%", "ok": safety_ok, "weight": 20},
        ]
        score = sum(row["weight"] * (100.0 if row["ok"] else max(0.0, min(100.0, row["actual"])))
                    for row in objectives_rows) / 100.0
        elapsed = max(0.0, self.sim.sim_seconds - scenario["started_t"])
        coverage = min(1.0, elapsed / max(1.0, float(scenario.get("duration", 900))))
        if coverage < 1.0:
            score *= coverage
        score = max(0.0, min(100.0, round(score, 1)))
        grade = "A" if score >= 90 else "B" if score >= 78 else "C" if score >= 65 else "D" if score >= 50 else "E"
        notes = []
        if coverage < 1.0:
            notes.append(f"Scénario clos après {round(coverage * 100)} % de sa durée : score ajusté sur la couverture réelle.")
        if not safety_ok:
            notes.append("Une évacuation ou une crise restait active à la clôture.")
        if open_critical:
            notes.append(f"{open_critical} incident(s) critique(s) encore ouvert(s).")
        if kpi["regularity"] < reg_target:
            notes.append("Régularité insuffisante : agir plus tôt sur les départs et les retournements.")
        if incident_pct < incident_target:
            notes.append("Des incidents déclenchés par le scénario n'ont pas été résolus.")
        if not notes:
            notes.append("Objectifs principaux atteints ; poursuivre la surveillance de l'intervalle.")
        return {
            "scenario_id": scenario["id"], "label": scenario["label"],
            "reason": reason, "started": scenario["started_clock"],
            "ended": _clock(self.sim),
            "duration": round(self.sim.sim_seconds - scenario["started_t"], 0),
            "score": score, "grade": grade, "objectives": objectives_rows,
            "metrics": {
                "punctuality": kpi["punctuality"], "regularity": kpi["regularity"],
                "avg_delay": kpi["avg_delay"], "incidents": len(created),
                "resolved": len(resolved), "open_critical": open_critical,
                "headway": kpi["headway"], "target_headway": kpi["target_headway"],
                "coverage": round(coverage * 100, 1),
            },
            "notes": notes,
            "actions": self.sim.stats.actions[-12:],
        }

    # ------------------------------------------------------------------
    # Crises
    # ------------------------------------------------------------------
    def _pick_tunnel_train(self):
        candidates = []
        for train in self.sim.trains.values():
            if not train.in_service or train.state in ("DWELL", "TURNBACK"):
                continue
            nearest = min(abs(train.phys - st.km) * 1000 for st in self.sim.net.stations)
            if nearest >= 120:
                candidates.append((nearest, train))
        candidates.sort(key=lambda item: item[0], reverse=True)
        return candidates[0][1] if candidates else None

    def start_crisis(self, kind: str, target: str = "", auto: bool = False) -> dict:
        if self.crisis:
            return {"ok": False, "error": "Une crise est déjà active"}
        definition = CRISIS_DEFS.get(kind)
        if not definition:
            return {"ok": False, "error": "Procédure de crise inconnue"}
        scope = definition["scope"]
        target_obj = None
        prior_access = None
        if scope == "train":
            train = self._pick_train(target)
            if not train:
                return {"ok": False, "error": "Aucune rame disponible en interstation"}
            target_obj = train
            nearest = min(abs(train.phys - st.km) * 1000 for st in self.sim.net.stations)
            if nearest < 100:
                spare = self._pick_tunnel_train()
                if not spare:
                    return {"ok": False, "error": "Aucune rame à plus de 100 m d'un quai"}
                train = spare
                target_obj = train
            result = self.sim.cmd_train_action(train.id, "tunnel_evacuation")
            if not result.get("ok"):
                return result
            target_id = train.id
            target_label = f"Rame {train.id} en tunnel"
        elif scope == "segment":
            segment = self._pick_segment(target)
            if segment is None:
                return {"ok": False, "error": "Section inconnue"}
            target_obj = segment
            target_id = segment.id
            a = self.sim.net.by_id[segment.from_id]
            b = self.sim.net.by_id[segment.to_id]
            target_label = f"Section {a.name}–{b.name}"
            if kind == "power":
                self.sim.cmd_set_restriction(segment.idx, 40)
                self.sim.incidents.create("power_anomaly", segment=segment, seeded=True)
            else:
                self.sim.cmd_line_section(segment.idx, "CLOSED")
                self.sim.incidents.create("track_obstruction", segment=segment, seeded=True)
        else:
            station = self._pick_station(target)
            if station is None:
                return {"ok": False, "error": "Station inconnue"}
            target_obj = station
            target_id = station.id
            target_label = station.name
            # Mémoriser l'accès avant l'effet de la crise : une affluence
            # forcée en RESTRICTED ne doit pas devenir l'état à restaurer.
            prior_access = station.access_state
            if kind == "station_fire":
                self.sim.cmd_station_emergency(station.id, "FIRE")
            elif kind == "crowd":
                self.sim.cmd_station_access(station.id, "RESTRICTED")
                self.sim.incidents.create("crowding", station=station, seeded=True)
        now = self.sim.sim_seconds
        self.crisis = {
            "id": f"CRI-{int(now):05d}", "kind": kind, "label": definition["label"],
            "description": definition["description"], "severity": definition["severity"],
            "scope": scope, "target_type": scope, "target_id": target_id,
            "target_label": target_label, "started_t": now,
            "started_clock": _clock(self.sim), "elapsed": 0,
            "steps": [{"id": step["id"], "label": step["label"],
                       "required": True, "done": False, "clock": None}
                      for step in definition["steps"]],
            "prior_access": prior_access,
            "auto": auto, "target_missing": False,
        }
        self.sim.log("error" if definition["severity"] == "CRITIQUE" else "warn",
                     "crise", f"{definition['label']} — {target_label}")
        self.sim.comms.create("CELLULE DE CRISE", "exploitation",
                              "CRITIQUE" if definition["severity"] == "CRITIQUE" else "ATTENTION",
                              f"{definition['label']} : {target_label}. "
                              "Ouvrez la checklist de crise et sécurisez la zone.")
        self.sim.emit("crisis_started", self._crisis_public())
        return {"ok": True, "crisis": self._crisis_public()}

    def crisis_step(self, step: str, done: bool = True) -> dict:
        crisis = self.crisis
        if not crisis:
            return {"ok": False, "error": "Aucune crise active"}
        row = next((item for item in crisis["steps"] if item["id"] == step), None)
        if not row:
            return {"ok": False, "error": "Étape inconnue"}
        row["done"] = bool(done)
        row["clock"] = _clock(self.sim) if row["done"] else None
        self.sim.log("info", "crise",
                     f"{crisis['label']} — étape {'validée' if row['done'] else 'rouverte'} : {row['label']}")
        self.sim.emit("crisis_updated", self._crisis_public())
        return {"ok": True, "crisis": self._crisis_public()}

    def finish_crisis(self) -> dict:
        crisis = self.crisis
        if not crisis:
            return {"ok": False, "error": "Aucune crise active"}
        missing = [step["label"] for step in crisis["steps"] if not step["done"]]
        if missing:
            return {"ok": False,
                    "error": f"{len(missing)} étape(s) obligatoire(s) restent à valider : {missing[0]}"}
        kind = crisis["kind"]
        target_id = crisis["target_id"]
        # La levée des mesures de sécurité doit réussir avant de clore la crise.
        if kind == "station_fire":
            result = self.sim.cmd_station_clear_emergency(target_id)
        elif kind == "crowd":
            restore = crisis.get("prior_access")
            result = self.sim.cmd_station_access(
                target_id, restore if restore in ("OPEN", "RESTRICTED", "CLOSED") else "OPEN")
        elif kind == "tunnel":
            result = self.sim.cmd_train_action(target_id, "end_tunnel_evacuation")
        elif kind == "power":
            segment = next((s for s in self.sim.net.segments if s.id == target_id), None)
            result = self.sim.cmd_clear_restriction(segment.idx) if segment else {"ok": False, "error": "Section inconnue"}
        else:
            segment = next((s for s in self.sim.net.segments if s.id == target_id), None)
            result = self.sim.cmd_line_section(segment.idx, "NORMAL") if segment else {"ok": False, "error": "Section inconnue"}
        if not result.get("ok"):
            return result
        summary = {
            "id": crisis["id"], "label": crisis["label"], "target": crisis["target_label"],
            "started": crisis["started_clock"], "ended": _clock(self.sim),
            "duration": round(self.sim.sim_seconds - crisis["started_t"], 0),
            "steps": len(crisis["steps"]), "incidents_open": len(self.sim.incidents.active()),
        }
        self.crisis_history.insert(0, summary)
        self.crisis_history = self.crisis_history[:12]
        self.crisis = None
        self.sim.log("info", "crise",
                     f"{crisis['label']} — crise clôturée, mesures de sécurité levées")
        self.sim.comms.create("CELLULE DE CRISE", "exploitation", "INFO",
                              f"{crisis['label']} : retour à la normale autorisé. "
                              "Les incidents restant ouverts sont à traiter au PCC.")
        self.sim.emit("crisis_finished", summary)
        return {"ok": True, "summary": summary}

    def _crisis_public(self) -> dict | None:
        if not self.crisis:
            return None
        crisis = copy.deepcopy(self.crisis)
        crisis["progress"] = round(
            100.0 * sum(1 for step in crisis["steps"] if step["done"])
            / max(1, len(crisis["steps"])), 0)
        crisis["complete"] = all(step["done"] for step in crisis["steps"])
        return crisis

    # ------------------------------------------------------------------
    # Itinéraires et signalisation
    # ------------------------------------------------------------------
    def _build_routes(self) -> list[dict]:
        net = self.sim.net
        last = net.last_idx
        north = net.stations[last]
        south = net.stations[0]
        mid = net.stations[last // 2]
        return [
            {"id": "RT-N-ENT", "label": "Entrée terminus nord", "direction": 2,
             "km0": net.stations[last - 1].km, "km1": north.km,
             "switches": ["A01", "A06"], "conflicts": ["RT-N-SOR", "RT-N-RET"]},
            {"id": "RT-N-SOR", "label": "Sortie terminus nord", "direction": 1,
             "km0": north.km, "km1": net.stations[last - 1].km,
             "switches": ["A01", "A02"], "conflicts": ["RT-N-ENT", "RT-N-RET"]},
            {"id": "RT-N-RET", "label": "Retournement nord", "direction": 0,
             "km0": north.km - 0.12, "km1": north.km + 0.2,
             "switches": ["A01", "A02"], "conflicts": ["RT-N-ENT", "RT-N-SOR"]},
            {"id": "RT-S-ENT", "label": "Entrée terminus sud", "direction": 1,
             "km0": south.km, "km1": net.stations[1].km,
             "switches": ["A03", "A04"], "conflicts": ["RT-S-SOR", "RT-S-RET"]},
            {"id": "RT-S-SOR", "label": "Sortie terminus sud", "direction": 2,
             "km0": net.stations[1].km, "km1": south.km,
             "switches": ["A03"], "conflicts": ["RT-S-ENT", "RT-S-RET"]},
            {"id": "RT-S-RET", "label": "Retournement sud", "direction": 0,
             "km0": south.km - 0.2, "km1": south.km + 0.12,
             "switches": ["A03", "A04"], "conflicts": ["RT-S-ENT", "RT-S-SOR"]},
            {"id": "RT-CEN", "label": "Communication centrale", "direction": 0,
             "km0": mid.km - 0.45, "km1": mid.km + 0.45,
             "switches": ["A05"], "conflicts": []},
            {"id": "RT-DEP", "label": "Accès dépôt nord", "direction": 0,
             "km0": north.km - 0.45, "km1": north.km - 0.12,
             "switches": ["A06"], "conflicts": []},
        ]

    def _route_public(self, route: dict) -> dict:
        occupants = []
        for train in self.sim.trains.values():
            if not train.in_service:
                continue
            if not route["km0"] <= train.phys <= route["km1"]:
                continue
            if route["direction"] and train.dir != route["direction"]:
                continue
            occupants.append(train.id)
        locked = route["id"] in self.locked_routes
        return {
            **route,
            "occupied": bool(occupants), "occupants": occupants,
            "state": "OCCUPIED" if occupants else "SET" if locked else "FREE",
            "since": self.route_since.get(route["id"], {}).get("clock"),
        }

    def route_action(self, route: str, action: str) -> dict:
        item = next((r for r in self.routes if r["id"] == route), None)
        if not item:
            return {"ok": False, "error": "Itinéraire inconnu"}
        value = (action or "").upper()
        public = self._route_public(item)
        if value == "SET":
            if public["occupied"]:
                return {"ok": False,
                        "error": f"Itinéraire occupé par {', '.join(public['occupants'])} : enclenchement impossible"}
            conflicts = [r for r in self.routes
                         if r["id"] in item["conflicts"] and r["id"] in self.locked_routes]
            if conflicts:
                return {"ok": False,
                        "error": f"Itinéraire incompatible déjà enclenché : {conflicts[0]['label']}"}
            self.locked_routes.add(route)
            self.route_since[route] = {"clock": _clock(self.sim),
                                       "t": self.sim.sim_seconds}
            self.sim.log("info", "signalisation", f"{item['label']} — itinéraire enclenché")
            self.sim.emit("route_changed", self._route_public(item))
            return {"ok": True, "route": self._route_public(item)}
        if value in ("RELEASE", "FREE"):
            if public["occupied"]:
                return {"ok": False,
                        "error": "Itinéraire occupé : le déverrouillage est interdit"}
            self.locked_routes.discard(route)
            self.route_since.pop(route, None)
            self.sim.log("info", "signalisation", f"{item['label']} — itinéraire libéré")
            self.sim.emit("route_changed", self._route_public(item))
            return {"ok": True, "route": self._route_public(item)}
        return {"ok": False, "error": "Action d'itinéraire inconnue"}

    # ------------------------------------------------------------------
    # Éditeur de scénarios
    # ------------------------------------------------------------------
    def save_scenario(self, scenario: dict) -> dict:
        if not isinstance(scenario, dict):
            return {"ok": False, "error": "Définition de scénario invalide"}
        name = str(scenario.get("label") or scenario.get("name") or "").strip()[:80]
        if len(name) < 3:
            return {"ok": False, "error": "Le nom du scénario doit contenir au moins 3 caractères"}
        try:
            duration = max(120, min(7200, int(scenario.get("duration", 900))))
        except (TypeError, ValueError):
            return {"ok": False, "error": "Durée invalide"}
        events = scenario.get("events") or []
        if not isinstance(events, list) or len(events) > 30:
            return {"ok": False, "error": "Le scénario doit contenir au plus 30 événements"}
        clean_events = []
        for index, event in enumerate(events):
            if not isinstance(event, dict) or event.get("type") not in EVENT_TYPES:
                return {"ok": False, "error": f"Événement {index + 1} : type invalide"}
            try:
                at = max(0, min(duration, int(event.get("at", 0))))
            except (TypeError, ValueError):
                return {"ok": False, "error": f"Événement {index + 1} : instant invalide"}
            row = {"at": at, "type": event["type"]}
            for key in ("target", "incident", "crisis", "text", "access", "level", "kmh", "seconds"):
                if event.get(key) not in (None, ""):
                    row[key] = event[key]
            if row["type"] == "incident" and not row.get("incident"):
                return {"ok": False, "error": f"Événement {index + 1} : incident manquant"}
            if row["type"] == "crisis" and not row.get("crisis"):
                return {"ok": False, "error": f"Événement {index + 1} : crise manquante"}
            clean_events.append(row)
        identifier = str(scenario.get("id") or "")
        if not identifier.startswith("CUSTOM-") or identifier not in self.custom_scenarios:
            self.custom_counter += 1
            identifier = f"CUSTOM-{self.custom_counter:03d}"
        try:
            headway = max(90, min(600, int(_safe_float(scenario.get("headway"), 175))))
        except (TypeError, ValueError, OverflowError):
            return {"ok": False, "error": "Intervalle invalide"}
        objectives = scenario.get("objectives") or {}
        try:
            punctuality = max(50, min(100, int(objectives.get("punctuality", 85))))
            regularity = max(50, min(100, int(objectives.get("regularity", 80))))
            incidents = max(0, min(100, int(objectives.get("incidents", 70))))
        except (TypeError, ValueError):
            return {"ok": False, "error": "Objectifs invalides"}
        definition = {
            "id": identifier, "label": name,
            "description": str(scenario.get("description") or "")[:300],
            "duration": duration,
            "headway": headway,
            "crowd": scenario.get("crowd") if scenario.get("crowd") in ("low", "normal", "high") else "normal",
            "objectives": {"punctuality": punctuality, "regularity": regularity,
                           "incidents": incidents},
            "events": clean_events,
            "custom": True, "updated": _clock(self.sim),
        }
        self.custom_scenarios[identifier] = definition
        self.sim.log("info", "formation",
                     f"Scénario personnalisé « {name} » enregistré ({len(clean_events)} événement(s))")
        self.sim.emit("scenario_saved", self._scenario_public(definition))
        return {"ok": True, "scenario": self._scenario_public(definition)}

    def delete_scenario(self, scenario: str) -> dict:
        if scenario not in self.custom_scenarios:
            return {"ok": False, "error": "Seuls les scénarios personnalisés peuvent être supprimés"}
        if self.active_scenario and self.active_scenario["id"] == scenario:
            return {"ok": False, "error": "Ce scénario est en cours"}
        self.custom_scenarios.pop(scenario, None)
        self.sim.log("info", "formation", f"Scénario personnalisé {scenario} supprimé")
        return {"ok": True}

    # ------------------------------------------------------------------
    # Information voyageurs et plan de transport
    # ------------------------------------------------------------------
    def publish_info(self, target: str = "line", level: str = "INFO",
                     text: str = "") -> dict:
        message = str(text or "").strip()
        if not message:
            return {"ok": False, "error": "Message vide"}
        if len(message) > 280:
            return {"ok": False, "error": "Message limité à 280 caractères"}
        level = (level or "INFO").upper()
        if level not in INFO_LEVELS:
            return {"ok": False, "error": "Niveau de message invalide"}
        station = self.sim.net.by_id.get(target) if target not in ("line", "all") else None
        if target not in ("line", "all") and station is None:
            return {"ok": False, "error": "Station cible inconnue"}
        self.info_counter += 1
        row = {
            "id": f"MSG-{self.info_counter:04d}", "target": target,
            "target_label": "Toute la ligne" if target in ("line", "all") else station.name,
            "level": level, "text": message, "clock": _clock(self.sim),
            "t": self.sim.sim_seconds, "active": True,
            "plan": self.service_plan["mode"],
        }
        self.info_messages.insert(0, row)
        self.info_messages = self.info_messages[:80]
        if station:
            station.pa_message = message
            station.systems["info"] = "MESSAGE"
        self.sim.log("info", "communication",
                     f"Information voyageurs ({row['target_label']}, {level}) : {message}")
        self.sim.comms.create("INFORMATION VOYAGEURS", "information voyageurs",
                              "ATTENTION" if level != "INFO" else "INFO", message)
        self.sim.emit("passenger_info", row)
        return {"ok": True, "message": row}

    def retract_info(self, message: str) -> dict:
        row = next((m for m in self.info_messages if m["id"] == message), None)
        if not row:
            return {"ok": False, "error": "Message inconnu"}
        row["active"] = False
        station = self.sim.net.by_id.get(row["target"]) if row["target"] not in ("line", "all") else None
        if station and station.pa_message == row["text"]:
            station.pa_message = ""
            if station.systems.get("info") == "MESSAGE":
                station.systems["info"] = "NORMAL"
        self.sim.log("info", "communication", f"Message {message} retiré")
        return {"ok": True}

    def set_service_plan(self, mode: str, note: str = "") -> dict:
        value = (mode or "NORMAL").upper()
        if value not in PLAN_MODES:
            return {"ok": False, "error": "Plan de transport inconnu"}
        labels = {
            "NORMAL": "Service normal", "DEGRADED": "Service dégradé",
            "PARTIAL": "Desserte partielle", "SUSPENDED": "Trafic suspendu",
        }
        self.service_plan = {
            "mode": value, "label": labels[value],
            "note": str(note or "")[:240],
            "updated": _clock(self.sim), "updated_t": self.sim.sim_seconds,
        }
        self.sim.log("warn" if value != "NORMAL" else "info", "communication",
                     f"Plan de transport : {labels[value]}")
        self.sim.comms.create("EXPLOITATION", "exploitation",
                              "CRITIQUE" if value == "SUSPENDED" else "ATTENTION"
                              if value != "NORMAL" else "INFO",
                              f"Plan de transport : {labels[value]}. {self.service_plan['note']}".strip())
        self.sim.emit("service_plan", self.service_plan)
        return {"ok": True, "plan": self.service_plan}

    # ------------------------------------------------------------------
    # Maintenance et dépôt
    # ------------------------------------------------------------------
    def _maintenance_slot(self):
        return next((slot for slot in self.sim.net.depot_slots
                     if slot.kind == "maintenance"), None)

    def _job_for(self, train_id: str) -> dict | None:
        return next((job for job in self.maintenance_jobs
                     if job["train"] == train_id and job["status"] == "EN COURS"), None)

    def start_maintenance(self, train: str, kind: str = "PREVENTIVE") -> dict:
        tr = self.sim.trains.get(train)
        if not tr:
            return {"ok": False, "error": "Rame inconnue"}
        if self._job_for(train):
            return {"ok": False, "error": "Une intervention est déjà en cours sur cette rame"}
        if tr.state not in (GARAGE, MAINTENANCE):
            return {"ok": False,
                    "error": "La rame doit être au dépôt ; retirez-la du service avant intervention"}
        slot = self._maintenance_slot()
        if slot and slot.train_id not in (None, train):
            return {"ok": False,
                    "error": f"Voie de maintenance occupée par {slot.train_id}"}
        value = (kind or "PREVENTIVE").upper()
        durations = {"PREVENTIVE": 180, "REPAIR": 240, "CLEANING": 90}
        if value not in durations:
            return {"ok": False, "error": "Type d'intervention inconnu"}
        old_slot = tr.yard_slot
        if slot:
            slot.train_id = train
            slot.state = "MAINT"
        tr.state = MAINTENANCE
        tr.speed = 0.0
        tr.speed_override = None
        tr.pcc_stop = False
        tr.blocked = False
        tr.evacuation = None
        tr.yard_slot = slot.id if slot else "MA1"
        if old_slot and old_slot != tr.yard_slot:
            old = next((s for s in self.sim.net.depot_slots if s.id == old_slot), None)
            if old and old.train_id == train:
                old.train_id = None
                old.state = "FREE"
        self.maintenance_counter += 1
        job = {
            "id": f"MNT-{self.maintenance_counter:03d}", "train": train,
            "kind": value, "label": {"PREVENTIVE": "Visite préventive",
                                     "REPAIR": "Réparation", "CLEANING": "Nettoyage"}[value],
            "started_t": self.sim.sim_seconds, "started": _clock(self.sim),
            "ends_t": self.sim.sim_seconds + durations[value],
            "duration": durations[value], "status": "EN COURS",
            "slot": slot.id if slot else "MA1",
        }
        self.maintenance_jobs.insert(0, job)
        self.sim.log("info", "maintenance",
                     f"{train} — {job['label']} démarrée sur {job['slot']}")
        self.sim.comms.create("MAINTENANCE", "technique", "INFO",
                              f"{train} : {job['label']} en cours sur {job['slot']} "
                              f"({durations[value] // 60} min).")
        self.sim.emit("maintenance_job", job)
        return {"ok": True, "job": self._job_public(job)}

    def cancel_maintenance(self, job_id: str) -> dict:
        job = next((j for j in self.maintenance_jobs if j["id"] == job_id), None)
        if not job or job["status"] != "EN COURS":
            return {"ok": False, "error": "Intervention active introuvable"}
        self._complete_maintenance(job, cancelled=True)
        return {"ok": True}

    def _job_public(self, job: dict) -> dict:
        remaining = max(0, round(job["ends_t"] - self.sim.sim_seconds, 0))
        return {**job, "remaining": remaining,
                "progress": round(100 * (1 - remaining / max(1, job["duration"])), 0)}

    def _complete_maintenance(self, job: dict, cancelled: bool = False) -> None:
        tr = self.sim.trains.get(job["train"])
        job["status"] = "ANNULÉ" if cancelled else "TERMINÉ"
        job["ended"] = _clock(self.sim)
        job["ended_t"] = self.sim.sim_seconds
        slot = self._maintenance_slot()
        if slot and slot.train_id == job["train"]:
            slot.train_id = None
            slot.state = "FREE"
        if tr:
            if not cancelled:
                tr.tech = {"traction": "OK", "doors": "OK", "comms": "OK",
                           "braking": "OK", "hvac": "OK"}
                tr.speed_factor = 1.0
                tr.dwell_extra = 0.0
                tr.op_state = "OK"
                tr.doors = "CLOSED"
                tr.service_complete = False
                tr.withdrawn = False
                tr.pcc_stop = False
                tr.pcc_stop_reason = ""
                tr.evacuation = None
                self.last_maintenance[tr.id] = {
                    "clock": _clock(self.sim), "kind": job["kind"],
                    "odometer_km": round(tr.odometer / 1000.0, 1),
                }
            tr.state = GARAGE
            tr.yard_slot = None
            free_slot = next((s for s in self.sim.net.depot_slots
                              if s.kind == "garage" and s.train_id is None), None)
            if free_slot:
                free_slot.train_id = tr.id
                free_slot.state = "OCCUPIED"
                tr.yard_slot = free_slot.id
            tr.phys = self.sim.net.north.km - 0.35
            tr.dir = 2
        self.sim.log("info" if not cancelled else "warn", "maintenance",
                     f"{job['train']} — {job['label']} {'terminée' if not cancelled else 'annulée'}")
        self.sim.emit("maintenance_done", job)

    def maintenance_snapshot(self) -> dict:
        rows = []
        due = 0
        for tr in sorted(self.sim.trains.values(), key=lambda t: t.id):
            job = self._job_for(tr.id)
            last = self.last_maintenance.get(tr.id)
            odometer = round(tr.odometer / 1000.0, 1)
            next_due = round((last.get("odometer_km", 0.0) if last else 0.0) + 180.0, 1)
            is_due = odometer >= next_due and tr.state in (GARAGE, MAINTENANCE)
            if is_due:
                due += 1
            rows.append({
                "id": tr.id, "state": tr.state, "yard_slot": tr.yard_slot,
                "odometer_km": odometer, "next_due_km": next_due, "due": is_due,
                "op_state": tr.op_state, "job": job["id"] if job else None,
                "last_maintenance": last,
                "maintainable": tr.state in (GARAGE, MAINTENANCE) and not job,
            })
        jobs = [self._job_public(job) for job in self.maintenance_jobs[:30]]
        active_jobs = sum(1 for job in self.maintenance_jobs if job["status"] == "EN COURS")
        serviceable = sum(1 for tr in self.sim.trains.values()
                          if tr.in_service or tr.state == GARAGE)
        return {
            "jobs": jobs, "trains": rows, "due": due,
            "active_jobs": active_jobs,
            "available": serviceable, "fleet": len(self.sim.trains),
            "availability": round(100.0 * serviceable / max(1, len(self.sim.trains)), 1),
            "slots": [slot.to_dict() for slot in self.sim.net.depot_slots],
        }

    # ------------------------------------------------------------------
    # Graphique de marche et conflits
    # ------------------------------------------------------------------
    def marey_snapshot(self) -> dict:
        now = self.sim.sim_seconds
        horizon = now + 1200
        line_km = self.sim.net.north.km
        lines = []
        station_plan: dict[tuple[str, int], dict[str, float]] = {}
        for train in self.sim.trains.values():
            if not train.in_service:
                continue
            points = [{"t": round(now, 1), "km": round(train.phys, 3),
                       "station": train.prev_station, "current": True}]
            seen = set()
            for stop in train.plan[:16]:
                arr = _safe_float(stop.get("arr"), now)
                if arr < now + 2 or arr > horizon:
                    continue
                station_id = stop.get("station")
                if not station_id or station_id in seen:
                    continue
                seen.add(station_id)
                st = self.sim.net.by_id.get(station_id)
                if not st:
                    continue
                points.append({"t": round(arr, 1), "km": round(st.km, 3),
                               "station": station_id})
                station_plan.setdefault((station_id, train.dir), {})[train.id] = arr
            if len(points) >= 2:
                lines.append({
                    "id": train.id, "dir": train.dir,
                    "delay": round(train.delay, 0),
                    "service": train.service_kind,
                    "points": points[-12:],
                })
        conflicts = []
        for (station_id, direction), arrivals in station_plan.items():
            ordered = sorted(arrivals.items(), key=lambda item: item[1])
            for (train_a, time_a), (train_b, time_b) in zip(ordered, ordered[1:]):
                gap = time_b - time_a
                if gap >= self.sim.cfg.headway * 0.52:
                    continue
                station = self.sim.net.by_id.get(station_id)
                conflicts.append({
                    "station": station.name if station else station_id,
                    "station_id": station_id, "direction": direction,
                    "trains": [train_a, train_b], "gap": round(gap, 0),
                    "target": self.sim.cfg.headway,
                    "severity": "CRITIQUE" if gap < 45 else "ATTENTION",
                })
        conflicts.sort(key=lambda item: item["gap"])
        platform_gaps = []
        for (station_id, direction), arrivals in station_plan.items():
            ordered = sorted(arrivals.values())
            gaps = [round(b - a, 0) for a, b in zip(ordered, ordered[1:])]
            if gaps:
                station = self.sim.net.by_id.get(station_id)
                platform_gaps.append({
                    "station": station.name if station else station_id,
                    "station_id": station_id, "direction": direction,
                    "gaps": gaps[:6], "min": min(gaps),
                })
        return {
            "now": round(now, 0), "horizon": round(horizon, 0),
            "line_km": round(line_km, 2), "target": self.sim.cfg.headway,
            "lines": lines, "conflicts": conflicts[:10],
            "platforms": platform_gaps[:18],
        }

    # ------------------------------------------------------------------
    # Instantané et persistance
    # ------------------------------------------------------------------
    def snapshot(self) -> dict:
        scenario = self.active_scenario
        scenario_public = None
        if scenario:
            scenario_public = {
                "id": scenario["id"], "label": scenario["label"],
                "description": scenario["description"],
                "started": scenario["started_clock"],
                "ends_t": round(scenario["ends_t"], 0),
                "remaining": max(0, round(scenario["ends_t"] - self.sim.sim_seconds, 0)),
                "progress": round(100 * (self.sim.sim_seconds - scenario["started_t"])
                                  / max(1, scenario["duration"]), 0),
                "events_done": scenario["event_index"],
                "events_total": len(scenario["events"]),
                "objectives": scenario["objectives"],
            }
        routes = [self._route_public(route) for route in self.routes]
        return {
            "scenario": scenario_public,
            "scenario_catalog": self.scenario_catalog(),
            "scenario_history": self.scenario_history[:6],
            "crisis": self._crisis_public(),
            "crisis_types": [
                {"id": key, "label": value["label"], "scope": value["scope"],
                 "severity": value["severity"], "description": value["description"],
                 "steps": value["steps"]}
                for key, value in CRISIS_DEFS.items()
            ],
            "crisis_history": self.crisis_history[:6],
            "routes": routes,
            "route_conflicts": [
                {"route": route["id"], "conflicts": route["conflicts"]}
                for route in self.routes if route["id"] in self.locked_routes
            ],
            "signals": self.sim.net.signals,
            "signal_summary": {
                aspect: sum(1 for sig in self.sim.net.signals if sig["aspect"] == aspect)
                for aspect in ("GREEN", "YELLOW", "RED")
            },
            "passenger": {
                "plan": self.service_plan,
                "messages": [m for m in self.info_messages if m["active"]][:20],
                "history": self.info_messages[:20],
            },
            "maintenance": self.maintenance_snapshot(),
            "marey": self.marey_snapshot(),
            "roles": self.role_defs(),
            "role_activity": self.role_activity[-12:],
            "custom_count": len(self.custom_scenarios),
        }

    def export(self) -> dict:
        return {
            "active_scenario": self.active_scenario,
            "scenario_history": self.scenario_history,
            "custom_scenarios": self.custom_scenarios,
            "custom_counter": self.custom_counter,
            "crisis": self.crisis,
            "crisis_history": self.crisis_history,
            "locked_routes": sorted(self.locked_routes),
            "route_since": self.route_since,
            "info_messages": self.info_messages[:80],
            "info_counter": self.info_counter,
            "service_plan": self.service_plan,
            "maintenance_jobs": self.maintenance_jobs[:40],
            "maintenance_counter": self.maintenance_counter,
            "last_maintenance": self.last_maintenance,
            "role_activity": self.role_activity[-40:],
        }

    def import_data(self, data: dict | None) -> None:
        if not data:
            return
        self.active_scenario = data.get("active_scenario")
        self.scenario_history = data.get("scenario_history", [])
        self.custom_scenarios = data.get("custom_scenarios", {})
        self.custom_counter = data.get("custom_counter", len(self.custom_scenarios))
        self.crisis = data.get("crisis")
        self.crisis_history = data.get("crisis_history", [])
        self.locked_routes = set(data.get("locked_routes", []))
        self.route_since = data.get("route_since", {})
        self.info_messages = data.get("info_messages", [])
        self.info_counter = data.get("info_counter", 0)
        self.service_plan = data.get("service_plan", self.service_plan)
        self.maintenance_jobs = data.get("maintenance_jobs", [])
        self.maintenance_counter = data.get("maintenance_counter", 0)
        self.last_maintenance = data.get("last_maintenance", {})
        self.role_activity = data.get("role_activity", self.role_activity)
