"""Point d'entrée du moteur Python.

Lancement :  python -m engine --port 0 --data-dir <dossier>
Le moteur affiche sur stdout une ligne JSON {"event":"ready", ...} dès qu'il écoute.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import secrets
import sys
import traceback

from .config import preset_config
from .demo import ensure_demo
from .persistence import Storage
from .server import SimServer
from .simulation import Simulation


def parse_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Moteur de simulation PCC — Ligne H")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--token", default=None)
    parser.add_argument("--data-dir", default=None)
    parser.add_argument("--mode", default="free")
    parser.add_argument("--config", default=None, help="JSON des paramètres de session")
    parser.add_argument("--load", default=None, help="Identifiant de sauvegarde à charger")
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--seed-demo", action="store_true",
                        help="Crée la sauvegarde de démonstration si la base est vide")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    data_dir = args.data_dir or os.environ.get("PCC_DATA_DIR") or os.path.join(os.getcwd(), "data")
    os.makedirs(data_dir, exist_ok=True)
    token = args.token or os.environ.get("PCC_TOKEN") or secrets.token_urlsafe(18)
    try:
        storage = Storage(os.path.join(data_dir, "pcc.db"))
        if args.seed_demo and not storage.has_any():
            ensure_demo(storage, data_dir)
        if args.load:
            payload = storage.load(int(args.load))
            if not payload:
                print(json.dumps({"event": "error", "error": "sauvegarde introuvable"}), flush=True)
                return 2
            sim = Simulation.import_state(payload, data_dir)
            sim.paused = False
        else:
            overrides = json.loads(args.config) if args.config else None
            cfg = preset_config(args.mode, overrides)
            if args.seed is not None:
                cfg.seed = args.seed
            sim = Simulation(cfg, data_dir)
        server = SimServer(sim, storage, args.port, token, args.host, data_dir)
        try:
            asyncio.run(server.run())
        except KeyboardInterrupt:
            pass
        return 0
    except Exception as exc:  # pragma: no cover
        traceback.print_exc()
        print(json.dumps({"event": "error", "error": str(exc)}), flush=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
