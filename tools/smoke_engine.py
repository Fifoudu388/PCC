"""Test de fumée du moteur empaqueté (PyInstaller).

Lance l'exécutable comme le fait Electron, attend la ligne JSON
``{"event":"ready"}``, ouvre une vraie liaison WebSocket avec le jeton,
vérifie hello + snapshot + une commande, puis arrête le processus.

Utilisation :
    python tools/smoke_engine.py dist-engine
    python tools/smoke_engine.py dist-engine/pcc-engine.exe --report build/engine-smoke.json

Le code de sortie est 0 uniquement si toutes les vérifications passent.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.ws import WSClient  # noqa: E402


def resolve_engine(value: str) -> Path:
    path = Path(value)
    candidates = [path]
    if path.is_dir() or not path.suffix:
        candidates.extend([path / "pcc-engine", path / "pcc-engine.exe",
                           Path(str(path) + ".exe")])
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    raise FileNotFoundError(f"moteur introuvable : {value}")


async def wait_for_ready(proc: asyncio.subprocess.Process, timeout: float) -> dict:
    deadline = time.monotonic() + timeout
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(f"aucune ligne ready après {timeout:.0f} s")
        try:
            raw = await asyncio.wait_for(proc.stdout.readline(), remaining)
        except asyncio.TimeoutError as exc:
            raise TimeoutError(f"aucune ligne ready après {timeout:.0f} s") from exc
        if not raw:
            stderr = b""
            if proc.stderr is not None:
                stderr = await proc.stderr.read()
            tail = stderr.decode("utf-8", "replace")[-2000:]
            raise RuntimeError(f"le moteur s'est arrêté avant ready : {tail}")
        text = raw.decode("utf-8", "replace").strip()
        if not text:
            continue
        try:
            message = json.loads(text)
        except json.JSONDecodeError:
            continue
        if message.get("event") == "error":
            raise RuntimeError(f"moteur : {message.get('error')}")
        if message.get("event") == "ready":
            return message


async def scenario(binary: Path, timeout: float) -> dict:
    data_dir = Path(tempfile.mkdtemp(prefix="pcc-smoke-"))
    started = time.monotonic()
    proc = await asyncio.create_subprocess_exec(
        str(binary),
        "--host", "127.0.0.1",
        "--port", "0",
        "--data-dir", str(data_dir),
        "--mode", "free",
        "--seed", "424242",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    client = None
    try:
        ready = await wait_for_ready(proc, timeout)
        ready_ms = round((time.monotonic() - started) * 1000)
        client = await WSClient.connect("127.0.0.1", ready["port"], ready["token"])

        hello = await client.recv(15)
        if hello.get("type") != "hello":
            raise RuntimeError(f"première trame inattendue : {hello.get('type')}")
        # Le serveur envoie aussi client_state (rôle et postes connectés) entre
        # hello et le premier snapshot : on ignore les trames informatives.
        snapshot = None
        seen = []
        for _ in range(8):
            message = await client.recv(15)
            seen.append(message.get("type"))
            if message.get("type") == "snapshot":
                snapshot = message
                break
        if snapshot is None:
            raise RuntimeError(f"snapshot absent après hello : {seen}")

        await client.send({"type": "command", "id": 7, "cmd": "set_speed",
                           "args": {"value": 1}})
        command = None
        for _ in range(8):
            message = await client.recv(15)
            if message.get("type") == "command_result" and message.get("id") == 7:
                command = message
                break
        if command is None:
            raise RuntimeError("aucun command_result pour set_speed")
        if not command.get("ok"):
            raise RuntimeError(f"commande refusée : {command.get('error')}")

        return {
            "ok": True,
            "binary": str(binary),
            "pid": ready.get("pid"),
            "port": ready.get("port"),
            "protocol": ready.get("protocol"),
            "readyMs": ready_ms,
            "hello": True,
            "trains": len(snapshot.get("trains") or []),
            "mode": (snapshot.get("sim") or {}).get("mode"),
            "commandOk": True,
        }
    finally:
        if client is not None:
            try:
                await client.close()
            except Exception:
                pass
        if proc.returncode is None:
            proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), 10)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
        shutil.rmtree(data_dir, ignore_errors=True)


async def main_async(args: argparse.Namespace) -> dict:
    try:
        binary = resolve_engine(args.engine)
        report = await scenario(binary, args.timeout)
        report["elapsedMs"] = report.pop("readyMs")
        return report
    except Exception as exc:  # noqa: BLE001 - le rapport doit rester lisible
        return {"ok": False, "error": str(exc), "engine": args.engine}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Test de fumée du moteur PCC empaqueté")
    parser.add_argument("engine", nargs="?", default="dist-engine",
                        help="exécutable ou dossier produit par PyInstaller")
    parser.add_argument("--timeout", type=float, default=120.0,
                        help="délai d'attente du message ready (s)")
    parser.add_argument("--report", default=None,
                        help="fichier JSON où écrire le rapport")
    args = parser.parse_args(argv)

    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    report = asyncio.run(main_async(args))
    text = json.dumps(report, ensure_ascii=False, indent=2)
    print(text)
    if args.report:
        target = Path(args.report)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text + "\n", encoding="utf-8")
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
