"""Gestion des alarmes : acquittement distinct de la résolution."""
from __future__ import annotations

from datetime import timedelta

PRIORITIES = {"INFO": 1, "ATTENTION": 2, "DEFAUT": 3, "CRITIQUE": 4}
PRIORITY_LABELS = {"INFO": "Information", "ATTENTION": "Attention",
                   "DEFAUT": "Défaut", "CRITIQUE": "Critique"}

ACTIVE = "ACTIVE"
ACKED = "ACKED"
RESOLVED = "RESOLVED"
ARCHIVED = "ARCHIVED"


class Alarm:
    __slots__ = ("id", "code", "priority", "origin", "description", "state",
                 "raised_t", "raised_clock", "acked_t", "resolved_t", "incident_id",
                 "key", "history")

    def __init__(self, alarm_id: str, code: str, priority: str, origin: str,
                 description: str, raised_t: float, clock: str, key: str | None,
                 incident_id: str | None) -> None:
        self.id = alarm_id
        self.code = code
        self.priority = priority
        self.origin = origin
        self.description = description
        self.state = ACTIVE
        self.raised_t = raised_t
        self.raised_clock = clock
        self.acked_t = None
        self.resolved_t = None
        self.incident_id = incident_id
        self.key = key or f"{code}:{origin}"
        self.history = [{"t": raised_t, "clock": clock, "text": "Alarme apparue", "state": ACTIVE}]

    def to_dict(self) -> dict:
        return {
            "id": self.id, "code": self.code, "priority": self.priority,
            "priority_label": PRIORITY_LABELS.get(self.priority, self.priority),
            "origin": self.origin, "description": self.description,
            "state": self.state, "raised": self.raised_clock,
            "raised_t": self.raised_t,
            "acked": self.acked_t, "resolved": self.resolved_t,
            "incident": self.incident_id, "history": self.history[-8:],
        }


class AlarmManager:
    def __init__(self, sim) -> None:
        self.sim = sim
        self.alarms: list[Alarm] = []
        self.counter = 0

    # -- cycle de vie ---------------------------------------------------
    def _clock(self, t: float) -> str:
        return (self.sim.start_dt + timedelta(seconds=t)).strftime("%H:%M:%S")

    def raise_alarm(self, code: str, priority: str, origin: str, description: str,
                    key: str | None = None, incident_id: str | None = None) -> Alarm | None:
        k = key or f"{code}:{origin}"
        for alarm in self.alarms:
            if alarm.key == k and alarm.state in (ACTIVE, ACKED):
                return None
        self.counter += 1
        alarm = Alarm(f"AL{self.counter:04d}", code, priority, origin, description,
                      self.sim.sim_seconds, self._clock(self.sim.sim_seconds), k, incident_id)
        self.alarms.append(alarm)
        if len(self.alarms) > 600:
            del self.alarms[:-400]
        self.sim.journal.append({
            "t": self.sim.sim_seconds, "clock": alarm.raised_clock,
            "kind": "alarm", "source": f"{code} / {origin}",
            "text": f"Alarme {PRIORITY_LABELS.get(priority, priority)} : {description}",
        })
        self.sim.emit("alarm", alarm.to_dict())
        return alarm

    def find(self, alarm_id: str) -> Alarm | None:
        return next((a for a in self.alarms if a.id == alarm_id), None)

    def ack(self, alarm_id: str) -> bool:
        alarm = self.find(alarm_id)
        if not alarm or alarm.state != ACTIVE:
            return False
        alarm.state = ACKED
        alarm.acked_t = self._clock(self.sim.sim_seconds)
        alarm.history.append({"t": self.sim.sim_seconds, "clock": alarm.acked_t,
                              "text": "Acquittée par le PCC", "state": ACKED})
        self.sim.emit("alarm", alarm.to_dict())
        return True

    def ack_all(self) -> int:
        count = 0
        for alarm in self.alarms:
            if alarm.state == ACTIVE:
                alarm.state = ACKED
                alarm.acked_t = self._clock(self.sim.sim_seconds)
                alarm.history.append({"t": self.sim.sim_seconds, "clock": alarm.acked_t,
                                      "text": "Acquittée par le PCC", "state": ACKED})
                count += 1
        if count:
            self.sim.log("info", "supervision", f"{count} alarme(s) acquittée(s)")
        return count

    def resolve_key(self, key: str) -> int:
        count = 0
        for alarm in self.alarms:
            if alarm.key == key and alarm.state in (ACTIVE, ACKED):
                alarm.state = RESOLVED
                alarm.resolved_t = self._clock(self.sim.sim_seconds)
                alarm.history.append({"t": self.sim.sim_seconds, "clock": alarm.resolved_t,
                                      "text": "Condition de retour à la normale", "state": RESOLVED})
                count += 1
        return count

    def resolve_incident(self, incident_id: str) -> None:
        for alarm in self.alarms:
            if alarm.incident_id == incident_id and alarm.state in (ACTIVE, ACKED):
                alarm.state = RESOLVED
                alarm.resolved_t = self._clock(self.sim.sim_seconds)
                alarm.history.append({"t": self.sim.sim_seconds, "clock": alarm.resolved_t,
                                      "text": "Incident clôturé", "state": RESOLVED})

    def archive(self, alarm_id: str) -> bool:
        alarm = self.find(alarm_id)
        if not alarm:
            return False
        alarm.state = ARCHIVED
        return True

    def active_count(self) -> int:
        return sum(1 for a in self.alarms if a.state in (ACTIVE, ACKED))

    def unacked_count(self) -> int:
        return sum(1 for a in self.alarms if a.state == ACTIVE)

    def to_list(self) -> list[dict]:
        ordered = sorted(self.alarms, key=lambda a: (-PRIORITIES.get(a.priority, 0), -a.raised_t))
        active = [a for a in ordered if a.state in (ACTIVE, ACKED)]
        resolved = [a for a in ordered if a.state not in (ACTIVE, ACKED)]
        return [a.to_dict() for a in (active + resolved)[:120]]

    # -- sauvegarde -----------------------------------------------------
    def export(self) -> dict:
        return {"counter": self.counter,
                "alarms": [{"id": a.id, "code": a.code, "priority": a.priority,
                            "origin": a.origin, "description": a.description,
                            "state": a.state, "raised_t": a.raised_t,
                            "raised_clock": a.raised_clock, "acked_t": a.acked_t,
                            "resolved_t": a.resolved_t, "incident_id": a.incident_id,
                            "key": a.key, "history": a.history} for a in self.alarms]}

    def import_data(self, data: dict) -> None:
        self.counter = data.get("counter", 0)
        self.alarms = []
        for ad in data.get("alarms", []):
            alarm = Alarm(ad["id"], ad["code"], ad["priority"], ad["origin"],
                          ad["description"], ad["raised_t"], ad["raised_clock"],
                          ad.get("key"), ad.get("incident_id"))
            alarm.state = ad.get("state", ACTIVE)
            alarm.acked_t = ad.get("acked_t")
            alarm.resolved_t = ad.get("resolved_t")
            alarm.history = ad.get("history", alarm.history)
            self.alarms.append(alarm)
