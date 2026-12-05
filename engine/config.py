"""Configuration du simulateur PCC.

Toutes les valeurs sont fictives et pedagogiques : la ligne, les installations
et les procedures ne reproduisent aucun systeme reel d'exploitation.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime, time as dtime

# ---------------------------------------------------------------------------
# Ligne maitresse (25 stations). Les variantes 20/22/24 utilisent un prefixe.
# (nom, code, type, temps d'arret nominal s, poids d'affluence)
# ---------------------------------------------------------------------------
MASTER_STATIONS: list[tuple[str, str, str, int, float]] = [
    ("CITADELLE",        "CIT", "terminus",      35, 0.9),
    ("LES TANNERIES",    "TAN", "normal",        20, 0.6),
    ("RÉPUBLIQUE",       "REP", "correspondance",25, 1.0),
    ("GAMBETTA",         "GAM", "normal",        20, 0.7),
    ("JEAN MOULIN",      "JMO", "normal",        20, 0.7),
    ("HÔTEL DE VILLE",   "HDV", "correspondance",25, 1.1),
    ("OPÉRA",            "OPE", "normal",        22, 0.9),
    ("GARE CENTRALE",    "GAR", "correspondance",28, 1.3),
    ("LIBERTÉ",          "LIB", "normal",        20, 0.7),
    ("PORTE DE L'EST",   "PDE", "normal",        20, 0.6),
    ("PARC DES EXPOSITIONS", "PEX", "evenement", 24, 0.8),
    ("BELLEVUE",         "BLV", "normal",        20, 0.7),
    ("SAINT-JEAN",       "STJ", "normal",        20, 0.6),
    ("LES HALLES",       "HAL", "normal",        22, 0.8),
    ("MONTAIGNE",        "MON", "normal",        20, 0.7),
    ("RIVES DU LAC",     "RDL", "normal",        20, 0.6),
    ("CITÉ UNIVERSITAIRE", "CUV", "normal",      22, 0.9),
    ("HORIZON",          "HOR", "normal",        20, 0.8),
    ("LES ATELIERS",     "ATL", "normal",        20, 0.5),
    ("GRAND STADE",      "GST", "evenement",     26, 1.0),
    ("PARVIS NORD",      "PVN", "normal",        20, 0.7),
    ("CITÉ NOUVELLE",    "CIN", "terminus",      35, 0.8),
    ("LA PLAINE",        "PLA", "normal",        20, 0.5),
    ("VAL FLEURI",       "VFL", "normal",        20, 0.6),
    ("PORTE DU NORD",    "PDN", "terminus",      35, 0.7),
]

# Interstations (m) : 24 valeurs, entre la station i et i+1.
MASTER_GAPS_M: list[int] = [
    820, 640, 900, 720, 880, 560, 700, 980, 1120, 760, 840, 620,
    740, 900, 1060, 780, 660, 1140, 820, 720, 960, 780, 700, 900,
]

# Vitesses limites par interstation (km/h) : courbes, ouvrages, etc.
MASTER_LIMITS_KMH: list[int] = [
    70, 60, 75, 70, 80, 55, 70, 75, 80, 70, 75, 65,
    70, 75, 80, 70, 60, 80, 75, 65, 80, 70, 65, 75,
]


@dataclass
class Config:
    """Parametres d'une session de simulation."""

    mode: str = "free"
    station_count: int = 22
    fleet_size: int = 22
    in_service: int = 20
    headway: int = 170                  # intervalle cible (s)
    crowd_profile: str = "normal"        # low | normal | high
    incident_rate: float = 1.0           # multiplicateur de frequence
    difficulty: str = "standard"
    day_start: str = "05:30"
    day_end: str = "00:30"
    seed: int = 20261204
    auto_service: bool = True
    demo: bool = False

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict) -> "Config":
        base = Config()
        for key in base.to_dict():
            if key in d and d[key] is not None:
                setattr(base, key, d[key])
        base.station_count = max(20, min(25, int(base.station_count)))
        base.fleet_size = max(8, min(28, int(base.fleet_size)))
        base.in_service = max(4, min(base.fleet_size, int(base.in_service)))
        base.headway = max(90, min(600, int(base.headway)))
        base.incident_rate = max(0.0, min(4.0, float(base.incident_rate)))
        return base

    def start_dt(self) -> datetime:
        h, m = (int(x) for x in self.day_start.split(":"))
        return datetime(2026, 12, 4, h, m, 0)


MODE_PRESETS: dict[str, dict] = {
    "free": dict(
        label="Exploitation libre",
        description="Service en cours, toutes les rames en ligne, incidents aléatoires. Aucun objectif imposé.",
        **{"in_service": 22, "fleet_size": 24, "incident_rate": 1.0, "headway": 170,
           "day_start": "08:00", "day_end": "00:30", "auto_service": False},
    ),
    "full_day": dict(
        label="Journée complète",
        description="Prise de service à 05:30, mise en service progressive, pointes, fin de service et bilan.",
        **{"in_service": 22, "fleet_size": 24, "incident_rate": 0.9, "headway": 170,
           "day_start": "05:30", "day_end": "00:30", "auto_service": True},
    ),
    "incident": dict(
        label="Mode incidents",
        description="Deux incidents majeurs déjà en cours et un trafic dégradé à rétablir.",
        **{"in_service": 19, "fleet_size": 24, "incident_rate": 1.2, "headway": 190,
           "day_start": "07:45", "day_end": "00:30", "auto_service": False},
    ),
    "training": dict(
        label="Entraînement",
        description="Situations guidées avec explications des conséquences de chaque décision.",
        **{"in_service": 22, "fleet_size": 24, "incident_rate": 0.8, "headway": 175,
           "day_start": "07:30", "day_end": "00:30", "auto_service": False},
    ),
    "disrupted": dict(
        label="Horaires perturbés",
        description="Le réseau démarre avec des retards, une rame dégradée et une restriction de vitesse.",
        **{"in_service": 20, "fleet_size": 24, "incident_rate": 1.1, "headway": 195,
           "day_start": "08:12", "day_end": "00:30", "auto_service": False},
    ),
    "custom": dict(
        label="Personnalisation",
        description="Tous les paramètres sont configurables avant la prise de service.",
        **{"in_service": 20, "fleet_size": 24, "incident_rate": 1.0, "headway": 180,
           "day_start": "06:00", "day_end": "00:30", "auto_service": True},
    ),
}


def preset_config(mode: str, overrides: dict | None = None) -> Config:
    """Construit une Config a partir d'un preset de mode."""
    cfg = Config(mode=mode)
    preset = MODE_PRESETS.get(mode, MODE_PRESETS["free"])
    for key, value in preset.items():
        if key in ("label", "description"):
            continue
        if hasattr(cfg, key):
            setattr(cfg, key, value)
    if overrides:
        for key, value in overrides.items():
            if hasattr(cfg, key) and value is not None:
                setattr(cfg, key, value)
    cfg.station_count = max(20, min(25, int(cfg.station_count)))
    cfg.fleet_size = max(8, min(28, int(cfg.fleet_size)))
    cfg.in_service = max(4, min(cfg.fleet_size, int(cfg.in_service)))
    return cfg


# Profils d'affluence horaire (multiplicateur de voyageurs).
CROWD_PROFILES: dict[str, dict] = {
    "low":    {"base": 0.55, "peak": 1.15},
    "normal": {"base": 1.00, "peak": 1.85},
    "high":   {"base": 1.30, "peak": 2.30},
}

# Phases de la journee d'exploitation.
PHASES = [
    ("preparation", "PRÉPARATION", dtime(0, 0), dtime(5, 30)),
    ("startup", "MISE EN SERVICE", dtime(5, 30), dtime(6, 30)),
    ("morning_peak", "POINTE DU MATIN", dtime(6, 30), dtime(9, 30)),
    ("off_peak", "HEURE CREUSE", dtime(9, 30), dtime(16, 30)),
    ("evening_peak", "POINTE DU SOIR", dtime(16, 30), dtime(19, 30)),
    ("evening", "SERVICE DU SOIR", dtime(19, 30), dtime(22, 30)),
    ("shutdown", "FIN DE SERVICE", dtime(22, 30), dtime(23, 59, 59)),
]
