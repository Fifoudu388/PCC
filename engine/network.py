"""Modele du reseau ferroviaire fictif : stations, cantons, aiguillages, garages."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from .config import MASTER_STATIONS, MASTER_GAPS_M, MASTER_LIMITS_KMH

TRAIN_LENGTH_M = 52.0
PLATFORM_LENGTH_M = 78.0


def trapezoid_time(dist_m: float, vmax_ms: float, accel: float = 1.0, brake: float = 1.05) -> float:
    """Temps de parcours d'un canton avec profil trapezoidal."""
    dist_m = max(dist_m, 1.0)
    da = vmax_ms * vmax_ms / (2 * accel)
    db = vmax_ms * vmax_ms / (2 * brake)
    if da + db <= dist_m:
        return vmax_ms / accel + vmax_ms / brake + (dist_m - da - db) / vmax_ms
    vpk = math.sqrt(2 * dist_m * accel * brake / (accel + brake))
    return vpk / accel + vpk / brake


@dataclass
class Equipment:
    id: str
    type: str
    label: str
    station_id: str | None
    state: str = "OK"                # OK | DEFECT | OFFLINE | MAINT
    since: float = 0.0
    history: list = field(default_factory=list)
    meta: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "id": self.id, "type": self.type, "label": self.label,
            "station_id": self.station_id, "state": self.state,
            "since": self.since, "meta": self.meta,
        }


@dataclass
class Station:
    idx: int
    id: str
    code: str
    name: str
    km: float
    dwell: int
    kind: str
    crowd_weight: float
    crowd: float = 25.0              # 0..100
    dwell_penalty: float = 0.0
    access_state: str = "OPEN"       # OPEN | RESTRICTED | CLOSED
    equipment: list = field(default_factory=list)
    systems: dict = field(default_factory=lambda: {
        "psd1": "AUTO", "psd2": "AUTO", "escalators": "NORMAL",
        "lifts": "NORMAL", "lighting": "NORMAL", "hvac": "NORMAL",
        "info": "NORMAL",
    })
    security: str = "NORMAL"         # NORMAL | EVACUATION | FIRE | SECURITY
    access_before_security: str = "OPEN"
    pa_message: str = ""
    corridor: str = "central"

    @property
    def is_terminus(self) -> bool:
        return self.kind == "terminus"

    def to_dict(self) -> dict:
        return {
            "id": self.id, "idx": self.idx, "code": self.code, "name": self.name,
            "km": round(self.km, 1), "dwell": self.dwell, "kind": self.kind,
            "crowd": round(self.crowd, 1), "dwell_penalty": round(self.dwell_penalty, 1),
            "access": self.access_state, "is_terminus": self.is_terminus,
            "systems": dict(self.systems), "security": self.security,
            "pa_message": self.pa_message,
            "equipment": [e.to_dict() for e in self.equipment],
        }


@dataclass
class Segment:
    idx: int
    id: str
    from_id: str
    to_id: str
    km0: float
    km1: float
    limit_kmh: int
    run_time: float
    restriction: int | None = None    # vitesse imposee par une restriction
    single_track: bool = False        # voie unique : alternance des deux sens
    closed: bool = False              # section interdite a toute circulation
    single_dir: int | None = None     # sens autorise sur la voie unique (runtime)

    @property
    def length(self) -> float:
        return self.km1 - self.km0

    @property
    def effective_limit(self) -> int:
        limit = min(self.limit_kmh, self.restriction) if self.restriction else self.limit_kmh
        if self.single_track:
            limit = min(limit, 40)
        return limit

    def to_dict(self) -> dict:
        return {
            "idx": self.idx, "id": self.id, "from": self.from_id, "to": self.to_id,
            "km0": round(self.km0, 1), "km1": round(self.km1, 1),
            "length": round(self.length, 0), "limit": self.effective_limit,
            "nominal_limit": self.limit_kmh, "run_time": round(self.run_time, 1),
            "single_track": self.single_track, "closed": self.closed,
            "single_dir": self.single_dir,
        }


@dataclass
class Switch:
    id: str
    name: str
    kind: str            # turnback | crossover | depot
    km: float
    terminus_dir: int | None = None
    state: str = "NORMAL"    # NORMAL | DEFECT | LOCAL
    penalty: float = 0.0
    defect: bool = False     # défaut infrastructure persistant, indépendant du mode

    def to_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "kind": self.kind,
                "km": round(self.km, 1), "state": self.state,
                "defect": self.defect,
                "terminus_dir": self.terminus_dir, "penalty": self.penalty}


@dataclass
class DepotSlot:
    id: str
    name: str
    kind: str            # garage | maintenance
    train_id: str | None = None
    state: str = "FREE"  # FREE | OCCUPIED | RESERVED | MAINT

    def to_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "kind": self.kind,
                "train_id": self.train_id, "state": self.state}


@dataclass
class Block:
    id: str
    dir: int
    idx: int
    km0: float
    km1: float
    station_id: str | None

    def to_dict(self) -> dict:
        return {"id": self.id, "dir": self.dir, "idx": self.idx,
                "km0": round(self.km0, 1), "km1": round(self.km1, 1),
                "station": self.station_id}


class Network:
    """Reseau lineaire a deux voies, avec terminus, retournements et depot."""

    def __init__(self, station_count: int = 22) -> None:
        self.station_count = max(20, min(25, station_count))
        self.stations: list[Station] = []
        self.segments: list[Segment] = []
        self.switches: list[Switch] = []
        self.depot_slots: list[DepotSlot] = []
        self.signals: list[dict] = []
        self.blocks: dict[int, list[Block]] = {1: [], 2: []}
        self.equipment: list[Equipment] = []
        self._build()
        self._make_equipment()
        self.reindex()

    # -- construction -------------------------------------------------------
    def _build(self) -> None:
        km = 0.0
        for i in range(self.station_count):
            name, code, kind, dwell, weight = MASTER_STATIONS[i]
            station = Station(idx=i, id=f"S{i + 1:02d}", code=code, name=name,
                              km=km, dwell=dwell, kind=kind, crowd_weight=weight)
            station.corridor = ("sud" if i < 7 else ("central" if i < 15 else "nord"))
            self.stations.append(station)
            if i < self.station_count - 1:
                gap = MASTER_GAPS_M[i]
                limit = MASTER_LIMITS_KMH[i]
                seg = Segment(
                    idx=i, id=f"IT{i + 1:02d}",
                    from_id=station.id, to_id=f"S{i + 2:02d}",
                    km0=km, km1=km + gap, limit_kmh=limit,
                    run_time=trapezoid_time(gap, limit / 3.6),
                )
                self.segments.append(seg)
                km += gap
        self.length_m = km
        for st in self.stations:
            st.km = st.km / 1000.0
        for seg in self.segments:
            seg.km0 /= 1000.0
            seg.km1 /= 1000.0

        north = self.stations[-1]
        south = self.stations[0]
        self.switches = [
            Switch("A01", "Aiguille retournement nord", "turnback", north.km, terminus_dir=1),
            Switch("A02", "Aiguille arrière-gare nord", "turnback", north.km - 0.09, terminus_dir=1),
            Switch("A03", "Aiguille retournement sud", "turnback", south.km, terminus_dir=-1),
            Switch("A04", "Aiguille arrière-gare sud", "turnback", south.km + 0.09, terminus_dir=-1),
            Switch("A05", "Communication centrale", "crossover",
                   self.stations[self.station_count // 2].km, terminus_dir=None),
            Switch("A06", "Aiguille accès dépôt", "depot", north.km - 0.22, terminus_dir=1),
        ]
        self.depot_slots = [
            DepotSlot("G01", "Voie de garage 1", "garage"),
            DepotSlot("G02", "Voie de garage 2", "garage"),
            DepotSlot("G03", "Voie de garage 3", "garage"),
            DepotSlot("G04", "Voie de garage 4", "garage"),
            DepotSlot("MA1", "Voie de maintenance", "maintenance"),
        ]

        # Cantons : un par quai et deux par interstation.
        for direction in (1, 2):
            order = self.stations if direction == 1 else list(reversed(self.stations))
            blocks: list[Block] = []
            for i, st in enumerate(order):
                blocks.append(Block(f"C{direction}{st.id}", direction, len(blocks),
                                    st.km - PLATFORM_LENGTH_M / 2000,
                                    st.km + PLATFORM_LENGTH_M / 2000, st.id))
                if i < len(order) - 1:
                    nxt = order[i + 1]
                    mid = (st.km + nxt.km) / 2
                    blocks.append(Block(f"C{direction}{st.id}b", direction, len(blocks),
                                        st.km, mid, None))
                    blocks.append(Block(f"C{direction}{nxt.id}a", direction, len(blocks),
                                        mid, nxt.km, None))
            blocks.sort(key=lambda b: b.km0 if direction == 1 else -b.km0)
            for i, b in enumerate(blocks):
                b.idx = i
            self.blocks[direction] = blocks
            # Signaux à chaque limite de canton.
            for b in blocks:
                km_sig = b.km0 if direction == 1 else b.km1
                self.signals.append({
                    "id": f"SG{direction}{b.idx:02d}", "dir": direction,
                    "km": round(km_sig, 4), "block": b.idx, "aspect": "GREEN",
                })

    def _make_equipment(self) -> None:
        for st in self.stations:
            st.equipment = [
                Equipment(f"ESC-{st.code}-1", "escalator", "Escalier mécanique quai 1", st.id, meta={"quai": 1}),
                Equipment(f"ASC-{st.code}-1", "lift", "Ascenseur quai 2", st.id, meta={"quai": 2}),
                Equipment(f"PSD-{st.code}-1", "psd", "Portes palières voie 1", st.id, meta={"voie": 1}),
                Equipment(f"PSD-{st.code}-2", "psd", "Portes palières voie 2", st.id, meta={"voie": 2}),
                Equipment(f"SAI-{st.code}", "info", "Affichage voyageurs", st.id),
            ]
            self.equipment.extend(st.equipment)
        # Postes de traction et noeuds de communication.
        n = self.station_count
        for k, idx in enumerate([2, 6, 10, 14, 18, n - 2]):
            if idx >= n:
                continue
            st = self.stations[idx]
            eq = Equipment(f"PT-{k + 1:02d}", "power", "Poste de traction", st.id,
                           meta={"zone": st.corridor})
            self.equipment.append(eq)
        for k in range(0, n, 4):
            st = self.stations[k]
            self.equipment.append(Equipment(f"COM-{k // 4 + 1:02d}", "comms",
                                            "Noeud de communication", st.id))
        for sw in self.switches:
            self.equipment.append(Equipment(f"EQ-{sw.id}", "switch", sw.name, None,
                                            meta={"switch": sw.id}))

    # -- indexation ---------------------------------------------------------
    def reindex(self) -> None:
        self.by_id = {st.id: st for st in self.stations}
        self.index_of = {st.id: st.idx for st in self.stations}
        self.segment_by_from = {seg.from_id: seg for seg in self.segments}
        self.last_idx = self.station_count - 1
        self.north = self.stations[-1]
        self.south = self.stations[0]

    # -- requetes -----------------------------------------------------------
    def station(self, station_id: str) -> Station:
        return self.by_id[station_id]

    def next_index(self, idx: int, direction: int) -> int:
        return idx + direction

    def terminus_for(self, direction: int) -> Station:
        return self.stations[-1] if direction == 1 else self.stations[0]

    def segment_between(self, idx_a: int, idx_b: int) -> Segment | None:
        lo = min(idx_a, idx_b)
        return self.segments[lo] if 0 <= lo < len(self.segments) else None

    def segment_at(self, km: float) -> Segment | None:
        for seg in self.segments:
            if seg.km0 <= km <= seg.km1:
                return seg
        return self.segments[-1] if km > self.segments[-1].km1 else self.segments[0]

    def block_at(self, direction: int, km: float) -> Block | None:
        for block in self.blocks[direction]:
            if block.km0 <= km <= block.km1:
                return block
        return None

    def speed_limit_between(self, km0: float, km1: float) -> int:
        lo, hi = min(km0, km1), max(km0, km1)
        return min((seg.effective_limit for seg in self.segments
                    if seg.km1 >= lo and seg.km0 <= hi), default=80)

    # -- cameras ------------------------------------------------------------
    def cameras(self) -> list[dict]:
        """Cameras de supervision : quais, tunnels et depot."""
        cameras: list[dict] = []
        for st in self.stations:
            for voie, suffix, direction in ((1, "Q1", "nord"), (2, "Q2", "sud")):
                cameras.append({
                    "id": f"CAM-{st.code}-{suffix}", "kind": "station",
                    "station": st.id, "voie": voie, "corridor": st.corridor,
                    "label": f"{st.name} · Quai {voie}",
                    "sub": f"Voie {voie} — direction {direction}",
                })
        for seg in self.segments:
            a = self.by_id[seg.from_id]
            b = self.by_id[seg.to_id]
            cameras.append({
                "id": f"CAM-{seg.id}", "kind": "tunnel", "segment": seg.id,
                "km": round((seg.km0 + seg.km1) / 2, 3),
                "label": f"Tunnel {a.code}–{b.code}",
                "sub": f"Interstation {a.name} → {b.name}",
            })
        cameras.append({
            "id": "CAM-DEPOT", "kind": "depot", "label": "Dépôt nord · Garages",
            "sub": "Centre de maintenance — voies de garage",
        })
        return cameras

    # -- export -------------------------------------------------------------
    def to_dict(self) -> dict:
        return {
            "name": "LIGNE H — HORIZON",
            "length_m": round(self.length_m, 0),
            "station_count": self.station_count,
            "stations": [st.to_dict() for st in self.stations],
            "segments": [seg.to_dict() for seg in self.segments],
            "switches": [sw.to_dict() for sw in self.switches],
            "depot": [slot.to_dict() for slot in self.depot_slots],
            "signals": self.signals,
            "blocks": {str(d): [b.to_dict() for b in blocks] for d, blocks in self.blocks.items()},
            "turnbacks": {
                "north": {"km": round(self.north.km, 1), "switch": "A01"},
                "south": {"km": round(self.south.km, 1), "switch": "A03"},
            },
            "cameras": self.cameras(),
        }
