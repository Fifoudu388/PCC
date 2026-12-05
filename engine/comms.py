"""Communications PCC : messages contextuels et réponses opérateur."""
from __future__ import annotations

from datetime import timedelta

NEW = "NEW"
READ = "READ"
ANSWERED = "ANSWERED"


class Message:
    __slots__ = ("id", "t", "clock", "source", "role", "priority", "text",
                 "incident_id", "options", "reply", "status", "followup")

    def __init__(self, mid, t, clock, source, role, priority, text,
                 incident_id=None, options=None, followup=None):
        self.id = mid
        self.t = t
        self.clock = clock
        self.source = source
        self.role = role
        self.priority = priority
        self.text = text
        self.incident_id = incident_id
        self.options = options or []
        self.reply = None
        self.status = NEW
        self.followup = followup

    def to_dict(self) -> dict:
        return {
            "id": self.id, "t": round(self.t, 1), "clock": self.clock,
            "source": self.source, "role": self.role, "priority": self.priority,
            "text": self.text, "incident": self.incident_id,
            "options": self.options, "reply": self.reply, "status": self.status,
        }


class CommsManager:
    def __init__(self, sim) -> None:
        self.sim = sim
        self.messages: list[Message] = []
        self.counter = 0
        self.pending: list[dict] = []

    def _clock(self, t: float | None = None) -> str:
        t = self.sim.sim_seconds if t is None else t
        return (self.sim.start_dt + timedelta(seconds=t)).strftime("%H:%M:%S")

    def create(self, source: str, role: str, priority: str, text: str,
               incident_id: str | None = None, options: list | None = None,
               delay: float = 0.0) -> Message:
        if delay > 0:
            self.pending.append({
                "at": self.sim.sim_seconds + delay, "source": source, "role": role,
                "priority": priority, "text": text, "incident_id": incident_id,
                "options": options,
            })
            return None  # type: ignore[return-value]
        self.counter += 1
        msg = Message(f"MSG{self.counter:04d}", self.sim.sim_seconds, self._clock(),
                      source, role, priority, text, incident_id, options)
        self.messages.append(msg)
        if len(self.messages) > 400:
            del self.messages[:-300]
        self.sim.emit("comms", msg.to_dict())
        return msg

    def tick(self, dt: float) -> None:
        if not self.pending:
            return
        due = [p for p in self.pending if p["at"] <= self.sim.sim_seconds]
        for item in due:
            self.pending.remove(item)
            self.create(item["source"], item["role"], item["priority"],
                        item["text"], item["incident_id"], item["options"])

    def find(self, message_id: str) -> Message | None:
        return next((m for m in self.messages if m.id == message_id), None)

    def mark_read(self, message_id: str) -> bool:
        msg = self.find(message_id)
        if msg and msg.status == NEW:
            msg.status = READ
            return True
        return False

    def reply(self, message_id: str, option_id: str) -> dict:
        msg = self.find(message_id)
        if not msg:
            return {"ok": False, "error": "Message introuvable"}
        if msg.status == ANSWERED:
            return {"ok": False, "error": "Ce message a déjà reçu une réponse"}
        option = next((o for o in msg.options if o["id"] == option_id), None)
        if not option:
            return {"ok": False, "error": "Réponse inconnue pour ce message"}
        msg.status = ANSWERED
        msg.reply = option["label"]
        self.sim.log("info", "communication",
                     f"Réponse à {msg.source} : {option['label']}")
        effect = option.get("effect") or {}
        self._apply_effect(effect)
        if option.get("followup"):
            self.create(msg.source, msg.role, "INFO", option["followup"],
                        incident_id=msg.incident_id, delay=20)
        return {"ok": True, "reply": option["label"]}

    def _apply_effect(self, effect: dict) -> None:
        if not effect:
            return
        if "incident_action" in effect:
            inc_id, act = effect["incident_action"]
            self.sim.incidents.action(inc_id, act)
        if "station_access" in effect:
            self.sim.cmd_station_access(effect["station"], effect["station_access"])
        if "equipment" in effect:
            self.sim.cmd_equipment_action(effect["equipment"],
                                          effect.get("action", "dispatch"))
        if "train_action" in effect:
            self.sim.cmd_train_action(train=effect["train"],
                                      action=effect["train_action"],
                                      seconds=effect.get("seconds"))
        if "headway" in effect:
            self.sim.cmd_set_headway(effect["headway"])

    def to_list(self) -> list[dict]:
        ordered = sorted(self.messages, key=lambda m: -m.t)
        unread = [m for m in ordered if m.status != ANSWERED and m.options]
        rest = [m for m in ordered if not (m.status != ANSWERED and m.options)]
        return [m.to_dict() for m in (unread + rest)[:90]]

    def pending_count(self) -> int:
        return sum(1 for m in self.messages if m.status == NEW)

    def export(self) -> dict:
        return {"counter": self.counter,
                "messages": [{"id": m.id, "t": m.t, "clock": m.clock, "source": m.source,
                              "role": m.role, "priority": m.priority, "text": m.text,
                              "incident_id": m.incident_id, "options": m.options,
                              "reply": m.reply, "status": m.status}
                             for m in self.messages],
                "pending": self.pending}

    def import_data(self, data: dict) -> None:
        self.counter = data.get("counter", 0)
        self.pending = data.get("pending", [])
        self.messages = []
        for md in data.get("messages", []):
            msg = Message(md["id"], md["t"], md["clock"], md["source"], md["role"],
                          md["priority"], md["text"], md.get("incident_id"),
                          md.get("options"))
            msg.reply = md.get("reply")
            msg.status = md.get("status", NEW)
            self.messages.append(msg)
