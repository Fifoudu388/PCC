"""Serveur temps réel : boucle de simulation + WebSocket + sauvegardes."""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
import traceback

from . import __version__, ws
from .config import MODE_PRESETS, preset_config
from .persistence import Storage
from .simulation import Simulation

PROTOCOL_VERSION = 1
SNAPSHOT_INTERVAL = 0.2


class Client:
    __slots__ = ("id", "writer", "lock", "connected", "role")

    def __init__(self, client_id: int, writer: asyncio.StreamWriter) -> None:
        self.id = client_id
        self.writer = writer
        self.lock = asyncio.Lock()
        self.connected = True
        self.role = "PCC"

    async def send(self, payload: dict) -> None:
        if not self.connected:
            return
        data = ws.encode_frame(json.dumps(payload, ensure_ascii=False).encode())
        async with self.lock:
            try:
                self.writer.write(data)
                await self.writer.drain()
            except Exception:
                self.connected = False


class SimServer:
    def __init__(self, sim: Simulation, storage: Storage, port: int = 0,
                 token: str = "", host: str = "127.0.0.1",
                 data_dir: str = "data") -> None:
        self.sim = sim
        self.storage = storage
        self.port = port
        self.token = token
        self.host = host
        self.data_dir = data_dir
        self.clients: dict[int, Client] = {}
        self._client_seq = 0
        self.session_id: int | None = None
        self.session_name = "Ligne H — Session"
        self._stop = asyncio.Event()
        self._report_saved = False
        self._started = time.time()
        self._last_snapshot = 0.0
        self._autosave_busy = False

    # ------------------------------------------------------------------
    async def run(self) -> None:
        server = await asyncio.start_server(self._handle_client, self.host, self.port)
        self.port = server.sockets[0].getsockname()[1]
        self._print_ready()
        ticker = asyncio.create_task(self._tick_loop())
        try:
            async with server:
                await server.serve_forever()
        finally:
            ticker.cancel()

    def _print_ready(self) -> None:
        print(json.dumps({
            "event": "ready", "port": self.port, "token": self.token,
            "protocol": PROTOCOL_VERSION, "pid": os.getpid(),
        }), flush=True)

    def stop(self) -> None:
        self._stop.set()

    # ------------------------------------------------------------------
    async def _handle_client(self, reader: asyncio.StreamReader,
                             writer: asyncio.StreamWriter) -> None:
        path = await ws.handshake(reader, writer, self.token)
        if path is None:
            return
        self._client_seq += 1
        client = Client(self._client_seq, writer)
        self.clients[client.id] = client
        try:
            await client.send(self.hello())
            await client.send(self.client_state(client))
            await client.send(self.snapshot_payload())
            while True:
                opcode, data = await ws.read_frame(reader)
                if opcode == 0x8:
                    break
                if opcode == 0x9:
                    writer.write(ws.encode_frame(data, 0xA))
                    await writer.drain()
                    continue
                if opcode != 0x1:
                    continue
                try:
                    message = json.loads(data.decode())
                except Exception:
                    continue
                await self.handle_message(client, message)
        except (asyncio.IncompleteReadError, ConnectionError, ws.WSError):
            pass
        except Exception as exc:  # pragma: no cover
            traceback.print_exc()
            self.sim.log("error", "system", f"Erreur client : {exc}")
        finally:
            client.connected = False
            self.clients.pop(client.id, None)
            try:
                writer.close()
            except Exception:
                pass

    async def handle_message(self, client: Client, message: dict) -> None:
        mtype = message.get("type")
        if mtype == "command":
            result = await self.execute_command(message.get("cmd", ""),
                                               message.get("args") or {},
                                               role=client.role)
            result["type"] = "command_result"
            result["id"] = message.get("id")
            await client.send(result)
            if result.get("refresh"):
                await self.broadcast(self.snapshot_payload())
        elif mtype == "set_role":
            await self.set_client_role(client, message.get("role"))
        elif mtype == "ping":
            await client.send({"type": "pong", "t": time.time()})
        elif mtype == "sync":
            await client.send(self.snapshot_payload())

    # ------------------------------------------------------------------
    def client_state(self, client: Client) -> dict:
        return {
            "type": "client_state", "client": client.id, "role": client.role,
            "roles": self.sim.ops.role_defs(),
            "clients": [{"id": item.id, "role": item.role}
                        for item in self.clients.values() if item.connected],
        }

    async def set_client_role(self, client: Client, role: str) -> None:
        value = str(role or "").upper()
        if value not in {item["id"] for item in self.sim.ops.role_defs()}:
            await client.send({"type": "client_state", "client": client.id,
                               "role": client.role, "error": "Poste inconnu"})
            return
        client.role = value
        self.sim.ops.note_role(value)
        self.sim.log("info", "poste", f"Poste {value} connecté à la session partagée")
        await client.send(self.client_state(client))
        await self.broadcast(self.snapshot_payload())

    def hello(self) -> dict:
        return {
            "type": "hello",
            "protocol": PROTOCOL_VERSION,
            "server": {"pid": os.getpid(), "started": self._started,
                       "version": __version__},
            "modes": [
                {"id": key, "label": value["label"],
                 "description": value["description"]}
                for key, value in MODE_PRESETS.items()
            ],
            "presets": {
                key: {k: v for k, v in value.items() if k not in ("label", "description")}
                for key, value in MODE_PRESETS.items()
            },
            "config": self.sim.cfg.to_dict(),
            "roles": self.sim.ops.role_defs(),
            "session": {"id": self.session_id, "name": self.session_name},
            "saves": self.storage.list_sessions(),
            "reports": self.storage.list_reports(8),
            "trains_required": self.sim.trains_required(),
            "cycle_time": round(self.sim.nominal_cycle_time(), 0),
        }

    def snapshot_payload(self) -> dict:
        snapshot = self.sim.snapshot()
        snapshot["events"] = self.sim.drain_events()
        snapshot["server_time"] = time.time()
        snapshot["session"] = {"id": self.session_id, "name": self.session_name}
        snapshot["clients"] = [{"id": item.id, "role": item.role}
                               for item in self.clients.values() if item.connected]
        return snapshot

    async def broadcast(self, payload: dict) -> None:
        dead = []
        for client in list(self.clients.values()):
            if not client.connected:
                dead.append(client.id)
                continue
            await client.send(payload)
        for cid in dead:
            self.clients.pop(cid, None)

    # ------------------------------------------------------------------
    async def _tick_loop(self) -> None:
        last = time.monotonic()
        while not self._stop.is_set():
            now = time.monotonic()
            dt = min(0.25, now - last)
            last = now
            try:
                self.sim.tick(dt)
            except Exception as exc:  # pragma: no cover
                traceback.print_exc()
                self.sim.log("error", "system", f"Erreur moteur : {exc}")
            if now - self._last_snapshot >= SNAPSHOT_INTERVAL:
                self._last_snapshot = now
                await self.broadcast(self.snapshot_payload())
            await self._maybe_autosave()
            await self._maybe_report()
            await asyncio.sleep(0.04)

    async def _maybe_autosave(self) -> None:
        if not self.sim.pending_save or self._autosave_busy:
            return
        self.sim.pending_save = False
        self._autosave_busy = True
        try:
            payload = self.sim.export_state()
            await asyncio.to_thread(
                self.storage.save, "Sauvegarde automatique", self.sim.mode,
                payload, self.sim.clock, self.sim.operating_day, None, True)
        except Exception as exc:
            self.sim.log("error", "system", f"Échec de la sauvegarde automatique : {exc}")
        finally:
            self._autosave_busy = False

    async def _maybe_report(self) -> None:
        if not self.sim.report or self._report_saved:
            return
        self._report_saved = True
        try:
            await asyncio.to_thread(self.storage.save_report, self.session_name,
                                    self.sim.operating_day, self.sim.report)
        except Exception as exc:
            self.sim.log("error", "system", f"Échec d'enregistrement du bilan : {exc}")

    # ------------------------------------------------------------------
    async def execute_command(self, cmd: str, args: dict,
                              role: str = "PCC") -> dict:
        try:
            if not self.sim.ops.allowed(role, cmd, args):
                return {"ok": False,
                        "error": f"Action non autorisée pour le poste {role}"}
            if cmd == "list_saves":
                return {"ok": True, "saves": self.storage.list_sessions(),
                        "reports": self.storage.list_reports(12)}
            if cmd == "save_game":
                name = (args.get("name") or "Partie PCC").strip()[:60]
                payload = self.sim.export_state()
                session_id = await asyncio.to_thread(
                    self.storage.save, name, self.sim.mode, payload,
                    self.sim.clock, self.sim.operating_day, self.session_id, False)
                self.session_id = session_id
                self.session_name = name
                self.sim.log("info", "system", f"Partie sauvegardée : {name}")
                return {"ok": True, "saves": self.storage.list_sessions(),
                        "session": {"id": self.session_id, "name": self.session_name}}
            if cmd == "delete_save":
                ok = await asyncio.to_thread(self.storage.delete, int(args.get("id", 0)))
                if ok and self.session_id == int(args.get("id", 0)):
                    self.session_id = None
                return {"ok": ok, "saves": self.storage.list_sessions()}
            if cmd == "load_game":
                session_id = int(args.get("id", 0))
                payload = await asyncio.to_thread(self.storage.load, session_id)
                if not payload:
                    return {"ok": False, "error": "Sauvegarde introuvable"}
                sim = await asyncio.to_thread(Simulation.import_state, payload, self.data_dir)
                if args.get("paused", True):
                    sim.paused = True
                sim.pending_save = False
                self.sim = sim
                self.session_id = session_id
                row = next((s for s in self.storage.list_sessions() if s["id"] == session_id), None)
                self.session_name = row["name"] if row else "Partie chargée"
                self._report_saved = False
                self.sim.log("info", "system", f"Session chargée : {self.session_name}")
                self.sim.emit("session_loaded", {"name": self.session_name})
                await self.broadcast(self.snapshot_payload())
                return {"ok": True, "refresh": True,
                        "session": {"id": self.session_id, "name": self.session_name}}
            if cmd == "new_session":
                mode = args.get("mode") or "free"
                options = args.get("options") or {}
                cfg = preset_config(mode, options)
                cfg.seed = int(args.get("seed") or (time.time() * 1000) % 2_000_000_000)
                sim = await asyncio.to_thread(Simulation, cfg, self.data_dir)
                self.sim = sim
                self.session_id = None
                self.session_name = args.get("name") or MODE_PRESETS.get(mode, MODE_PRESETS["free"])["label"]
                self._report_saved = False
                self.sim.log("info", "system", f"Nouvelle session : {self.session_name}")
                self.sim.emit("session_loaded", {"name": self.session_name})
                await self.broadcast(self.snapshot_payload())
                return {"ok": True, "refresh": True, "config": cfg.to_dict(),
                        "mode_label": MODE_PRESETS.get(mode, {}).get("label", mode)}
            if cmd == "new_day":
                result = self.sim.new_day()
                self._report_saved = True
                self.sim.pending_save = True
                return result
            if cmd == "set_crowd_profile":
                self.sim.cfg.crowd_profile = args.get("profile", "normal")
                return {"ok": True}
            if cmd == "get_reports":
                return {"ok": True, "reports": self.storage.list_reports(20)}
            if cmd == "pause":
                return self.sim.command("pause", {"paused": args.get("paused", True)},
                                        role=role)
            return self.sim.command(cmd, args, role=role)
        except Exception as exc:
            traceback.print_exc()
            return {"ok": False, "error": f"Erreur interne : {exc}"}
