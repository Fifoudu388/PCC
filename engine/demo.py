"""Création de la sauvegarde de démonstration au premier lancement."""
from __future__ import annotations

from .config import preset_config
from .simulation import Simulation


def ensure_demo(storage, data_dir: str) -> bool:
    if storage.has_any():
        return False
    cfg = preset_config("disrupted")
    cfg.seed = 424242
    sim = Simulation(cfg, data_dir)
    sim.paused = False
    # 15 minutes d'exploitation simulées pour obtenir un trafic établi,
    # des retards réels et des alarmes cohérentes.
    for _ in range(int(900 / 0.25)):
        sim.step(0.25)
    sim.pending_save = False
    sim.paused = False
    storage.save("Découverte — Ligne H", cfg.mode, sim.export_state(),
                 sim.clock, sim.operating_day)
    return True
