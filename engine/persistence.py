"""Sauvegardes locales SQLite (parties, rapports, autosauvegarde)."""
from __future__ import annotations

import json
import os
import sqlite3
from contextlib import closing
from datetime import datetime


class Storage:
    def __init__(self, path: str) -> None:
        self.path = path
        directory = os.path.dirname(os.path.abspath(path))
        os.makedirs(directory, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with closing(self._connect()) as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    clock TEXT,
                    day INTEGER DEFAULT 1,
                    payload TEXT NOT NULL,
                    autosave INTEGER DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS reports (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_name TEXT,
                    day INTEGER,
                    created_at TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_sessions_updated ON sessions(updated_at);
            """)
            conn.commit()

    # -- sessions -------------------------------------------------------
    def save(self, name: str, mode: str, payload: dict, clock: str,
             day: int = 1, session_id: int | None = None,
             autosave: bool = False) -> int:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        data = json.dumps(payload, ensure_ascii=False)
        with closing(self._connect()) as conn:
            if autosave:
                row = conn.execute("SELECT id FROM sessions WHERE autosave=1").fetchone()
                if row:
                    conn.execute(
                        "UPDATE sessions SET name=?, mode=?, updated_at=?, clock=?, day=?, payload=? "
                        "WHERE id=?", (name, mode, now, clock, day, data, row["id"]))
                    conn.commit()
                    return int(row["id"])
                cur = conn.execute(
                    "INSERT INTO sessions(name, mode, created_at, updated_at, clock, day, payload, autosave) "
                    "VALUES (?,?,?,?,?,?,?,1)", (name, mode, now, now, clock, day, data))
                conn.commit()
                return int(cur.lastrowid)
            if session_id:
                conn.execute(
                    "UPDATE sessions SET name=?, mode=?, updated_at=?, clock=?, day=?, payload=?, autosave=0 "
                    "WHERE id=?", (name, mode, now, clock, day, data, session_id))
                conn.commit()
                return session_id
            cur = conn.execute(
                "INSERT INTO sessions(name, mode, created_at, updated_at, clock, day, payload, autosave) "
                "VALUES (?,?,?,?,?,?,?,0)", (name, mode, now, now, clock, day, data))
            conn.commit()
            new_id = int(cur.lastrowid)
        # Limite de 25 parties manuelles.
        with closing(self._connect()) as conn:
            conn.execute("""DELETE FROM sessions WHERE autosave=0 AND id NOT IN (
                              SELECT id FROM sessions WHERE autosave=0
                              ORDER BY updated_at DESC LIMIT 25)""")
            conn.commit()
        return new_id

    def autosave(self, sim) -> int:
        payload = sim.export_state()
        return self.save("Sauvegarde automatique", sim.mode, payload, sim.clock,
                         sim.operating_day, autosave=True)

    def list_sessions(self) -> list[dict]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT id, name, mode, created_at, updated_at, clock, day, autosave "
                "FROM sessions ORDER BY autosave DESC, updated_at DESC").fetchall()
            return [dict(row) for row in rows]

    def load(self, session_id: int) -> dict | None:
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT payload FROM sessions WHERE id=?", (session_id,)).fetchone()
            if not row:
                return None
            return json.loads(row["payload"])

    def delete(self, session_id: int) -> bool:
        with closing(self._connect()) as conn:
            cur = conn.execute("DELETE FROM sessions WHERE id=?", (session_id,))
            conn.commit()
            changed = cur.rowcount
        return changed > 0

    def has_any(self) -> bool:
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT COUNT(*) AS n FROM sessions").fetchone()
            return bool(row and row["n"])

    # -- rapports -------------------------------------------------------
    def save_report(self, session_name: str, day: int, report: dict) -> None:
        with closing(self._connect()) as conn:
            conn.execute(
                "INSERT INTO reports(session_name, day, created_at, payload) VALUES (?,?,?,?)",
                (session_name, day, datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                 json.dumps(report, ensure_ascii=False)))
            conn.commit()

    def list_reports(self, limit: int = 20) -> list[dict]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT id, session_name, day, created_at, payload FROM reports "
                "ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
            result = []
            for row in rows:
                item = dict(row)
                try:
                    item["report"] = json.loads(item.pop("payload"))
                except Exception:
                    item["report"] = {}
                result.append(item)
            return result
