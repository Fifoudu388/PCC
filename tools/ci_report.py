#!/usr/bin/env python3
"""Publie l'état du build Windows sur une branche CI.

Le dépôt étant privé, le workflow pousse ses logs, ses rapports de fumée et,
en cas de succès, l'installateur sur une branche ``ci/windows-<run>-<attempt>``.
Le dépôt local peut ensuite récupérer cette branche avec les identifiants
GitHub gérés par l'environnement, sans exposer de jeton.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CI = ROOT / "ci"
MAX_INSTALLER_BYTES = 95 * 1024 * 1024

STEP_ENV = {
    "install": "STEP_INSTALL",
    "electron_binary": "STEP_ELECTRON_BINARY",
    "pyinstaller": "STEP_PYINSTALLER",
    "tests": "STEP_TESTS",
    "engine_build": "STEP_ENGINE_BUILD",
    "engine_smoke": "STEP_ENGINE_SMOKE",
    "installer": "STEP_INSTALLER",
    "electron_smoke": "STEP_ELECTRON_SMOKE",
    "upload": "STEP_UPLOAD",
}


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def find_installer() -> Path | None:
    for candidate in sorted((ROOT / "dist").glob("*.exe")):
        if not candidate.name.lower().startswith("uninstall"):
            return candidate
    return None


def branch_name() -> str:
    run = env("GITHUB_RUN_ID", "local")
    attempt = env("GITHUB_RUN_ATTEMPT", "1")
    return env("CI_BRANCH") or f"ci/windows-{run}-{attempt}"


def run_url() -> str:
    explicit = env("CI_RUN_URL")
    if explicit:
        return explicit
    repo = env("GITHUB_REPOSITORY", "Fifoudu388/PCC")
    run = env("GITHUB_RUN_ID", "")
    return f"https://github.com/{repo}/actions/runs/{run}" if run else ""


def existing_status() -> dict:
    return read_json(CI / "status.json") or {}


def build_status(phase: str) -> dict:
    previous = existing_status()
    if previous.get("runId") != env("GITHUB_RUN_ID"):
        previous = {}
    installer = find_installer()
    payload = {
        "phase": phase,
        "status": env("JOB_STATUS", "running"),
        "repository": env("GITHUB_REPOSITORY", "Fifoudu388/PCC"),
        "runId": env("GITHUB_RUN_ID"),
        "runAttempt": env("GITHUB_RUN_ATTEMPT"),
        "runUrl": run_url(),
        "sha": env("GITHUB_SHA"),
        "ref": env("GITHUB_REF"),
        "ciBranch": branch_name(),
        "startedAt": previous.get("startedAt") or env("CI_STARTED_AT") or utc_now(),
        "updatedAt": utc_now(),
        "steps": {
            name: env(var) for name, var in STEP_ENV.items() if env(var)
        },
        "artifact": {
            "name": "pcc-ligne-h-windows",
            "retentionDays": 30,
        },
        "reports": {
            "engine": read_json(ROOT / "build" / "engine-smoke.json"),
            "electron": read_json(ROOT / "build" / "electron-smoke.json"),
        },
        "installer": None,
        "installerCommitted": False,
    }
    if installer and installer.is_file():
        payload["installer"] = {
            "file": installer.name,
            "size": installer.stat().st_size,
            "sha256": file_sha256(installer),
        }
    return payload


def clean_ci_outputs() -> None:
    for name in ("logs", "reports", "artifacts"):
        shutil.rmtree(CI / name, ignore_errors=True)


def write_reports() -> list[str]:
    reports_dir = CI / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)
    copied = []
    for name in ("engine-smoke.json", "electron-smoke.json"):
        source = ROOT / "build" / name
        if source.is_file():
            shutil.copy2(source, reports_dir / name)
            copied.append(name)
    return copied


def write_summary(status: dict, copied: list[str], installer_copied: bool) -> None:
    lines = [
        "# Build Windows PCC Ligne H",
        "",
        f"- Statut : **{status['status']}**",
        f"- Run : {status['runUrl'] or 'local'}",
        f"- Commit : `{status['sha']}`",
        f"- Artefact : `{status['artifact']['name']}`",
        f"- Rapports copiés : {', '.join(copied) if copied else 'aucun'}",
    ]
    if status.get("installer"):
        item = status["installer"]
        lines.append(
            f"- Installateur : `{item['file']}` ({item['size']} octets, "
            f"SHA-256 `{item['sha256']}`)"
        )
    lines.append(
        f"- Installateur copié dans la branche : {'oui' if installer_copied else 'non'}"
    )
    failed = [
        name for name, outcome in status["steps"].items()
        if outcome not in ("success", "skipped")
    ]
    if failed:
        lines.append(f"- Étapes en échec : {', '.join(failed)}")
    lines.append("")
    (CI / "summary.md").write_text("\n".join(lines), encoding="utf-8")


def git(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args], cwd=ROOT, text=True, capture_output=True, check=check
    )


def publish(branch: str) -> None:
    git("config", "user.name", "github-actions[bot]")
    git("config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com")
    git("checkout", "-B", branch)
    git("add", "-A", "ci")
    diff = git("diff", "--cached", "--quiet", check=False)
    if diff.returncode == 0:
        print("CI: aucun changement à publier")
        return
    message = (
        f"CI Windows {env('GITHUB_RUN_ID', 'local')} — "
        f"{env('JOB_STATUS', 'running')} [skip ci]"
    )
    git("commit", "-m", message)
    git("push", "--force", "origin", f"HEAD:{branch}")
    print(f"CI: état publié sur {branch}")


def publish_main() -> None:
    """Publie l'état compact sur main, seul ref accessible via cloud_git."""
    try:
        git("push", "origin", "HEAD:main")
        print("CI: état publié sur main")
    except subprocess.CalledProcessError as exc:
        print("CI: publication sur main impossible", file=sys.stderr)
        if exc.stdout:
            print(exc.stdout[-2000:], file=sys.stderr)
        if exc.stderr:
            print(exc.stderr[-2000:], file=sys.stderr)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Publie l'état du build Windows sur une branche CI"
    )
    parser.add_argument("phase", choices=("start", "final"))
    parser.add_argument("--dry-run", action="store_true", help="écrit sans git")
    parser.add_argument("--no-push", action="store_true", help="ne pousse pas")
    args = parser.parse_args(argv)

    CI.mkdir(parents=True, exist_ok=True)
    if args.phase == "start":
        clean_ci_outputs()
    status = build_status(args.phase)
    copied = write_reports()
    installer = find_installer()
    installer_copied = False

    (CI / "status.json").write_text(
        json.dumps(status, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    write_summary(status, copied, installer_copied)

    if args.dry_run or args.no_push:
        print(f"CI: fichiers écrits dans {CI} (publication ignorée)")
    else:
        try:
            publish(branch_name())
            if args.phase == "final":
                publish_main()
        except subprocess.CalledProcessError as exc:
            print("CI: publication impossible", file=sys.stderr)
            if exc.stdout:
                print(exc.stdout[-2000:], file=sys.stderr)
            if exc.stderr:
                print(exc.stderr[-2000:], file=sys.stderr)
            return 1

    if (
        args.phase == "final"
        and not args.dry_run
        and status["status"] == "success"
        and installer
        and installer.stat().st_size <= MAX_INSTALLER_BYTES
    ):
        target = CI / "artifacts" / installer.name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(installer, target)
        installer_copied = True
        status["installerCommitted"] = True
        status["installerPath"] = str(target.relative_to(ROOT)).replace("\\", "/")
        (CI / "status.json").write_text(
            json.dumps(status, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        write_summary(status, copied, installer_copied)
        if not (args.dry_run or args.no_push):
            try:
                publish(branch_name())
            except subprocess.CalledProcessError as exc:
                print("CI: publication de l'installateur impossible", file=sys.stderr)
                if exc.stdout:
                    print(exc.stdout[-2000:], file=sys.stderr)
                if exc.stderr:
                    print(exc.stderr[-2000:], file=sys.stderr)
                return 1

    print(
        json.dumps(
            {
                "phase": status["phase"],
                "status": status["status"],
                "runUrl": status["runUrl"],
                "ciBranch": status["ciBranch"],
                "installerCommitted": status["installerCommitted"],
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
