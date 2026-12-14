"""Stockage SQLite (stdlib) : réglages, scénarios, comptes, appareils, sessions, journal, alertes, conso."""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from typing import Any, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL COLLATE NOCASE, pw_hash TEXT NOT NULL,
  role TEXT NOT NULL CHECK (role IN ('superadmin','admin','user')), disabled INTEGER NOT NULL DEFAULT 0,
  must_change INTEGER NOT NULL DEFAULT 1, created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS devices (
  id TEXT PRIMARY KEY, secret_hash TEXT NOT NULL, name TEXT NOT NULL, created_at REAL NOT NULL,
  last_seen REAL, revoked INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  device_id TEXT NOT NULL REFERENCES devices(id) ON DELETE CASCADE, created_at REAL NOT NULL,
  expires_at REAL NOT NULL, revoked INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS failures (kind TEXT NOT NULL, key TEXT NOT NULL, at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS failures_idx ON failures(kind, key, at);
CREATE TABLE IF NOT EXISTS scenarios (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, enabled INTEGER NOT NULL, days TEXT NOT NULL,
  plages TEXT NOT NULL, position INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS journal (
  id INTEGER PRIMARY KEY, kind TEXT NOT NULL, planned_at REAL, executed_at REAL NOT NULL,
  zone INTEGER, requested REAL, read_desired REAL, read_comfort REAL, zone_mode_before INTEGER,
  zone_mode_after INTEGER, result TEXT NOT NULL, message TEXT, requests INTEGER NOT NULL DEFAULT 0,
  actor TEXT);
CREATE TABLE IF NOT EXISTS alerts (
  id INTEGER PRIMARY KEY, at REAL NOT NULL, kind TEXT NOT NULL, level TEXT NOT NULL, message TEXT NOT NULL,
  value REAL);
CREATE TABLE IF NOT EXISTS energy (
  type INTEGER NOT NULL, start_utc INTEGER NOT NULL, hours INTEGER NOT NULL, value REAL NOT NULL,
  PRIMARY KEY (type, start_utc));
CREATE TABLE IF NOT EXISTS pressure (at REAL PRIMARY KEY, bar REAL NOT NULL);
"""

# Migrations successives (PRAGMA user_version). 1.0.0 = version 0 ; jamais de perte de données.
MIGRATIONS = [
    # 1 -> mapac-server 1.1.0 : tarifs d'électricité versionnés, index pour la purge à 10 ans
    """
    CREATE TABLE IF NOT EXISTS tariffs (
      id INTEGER PRIMARY KEY, name TEXT NOT NULL, effective_from TEXT NOT NULL UNIQUE,
      subscription REAL, default_price REAL, periods TEXT NOT NULL, created_at REAL NOT NULL,
      updated_by TEXT);
    CREATE INDEX IF NOT EXISTS journal_at_idx ON journal(executed_at);
    CREATE INDEX IF NOT EXISTS alerts_at_idx ON alerts(at);
    CREATE INDEX IF NOT EXISTS energy_start_idx ON energy(start_utc);
    """,
    # 2 -> mapac-server 1.2.0 : offres pleines/creuses/vertes, scénarios réglables jour par jour
    "ALTER TABLE tariffs ADD COLUMN categories TEXT",
    # 3 -> mapac-server 1.2.5 : relevés de température intérieure / extérieure
    """
    CREATE TABLE IF NOT EXISTS temperatures (
      at REAL PRIMARY KEY, indoor REAL, outdoor REAL, setpoint REAL, plant_mode INTEGER);
    """,
    # 4 -> mapac-server 1.2.6 : état de marche de la PAC (répartition des tranches de 2 h)
    "ALTER TABLE temperatures ADD COLUMN running INTEGER",
    # 5 -> mapac-server 1.2.7 : nettoyage des lignes énergie de 1 h (voir Controller.migrate_energy_v127)
    "SELECT 5",
    # 6 -> mapac-server 1.2.8 : relecture des 48 dernières heures après correction de l'ancrage (Controller.migrate_energy_v128)
    "SELECT 6",
]



def _migrate_v2(db: sqlite3.Connection) -> None:
    """Conversion des données 1.1.0 (appelée dans la transaction de la migration 2)."""
    from .costs import convert_legacy
    for r in db.execute("SELECT id, name, periods, default_price FROM tariffs").fetchall():
        conv = convert_legacy(r[1], json.loads(r[2] or "[]"), r[3])
        db.execute("UPDATE tariffs SET categories=? WHERE id=?", (json.dumps(conv), r[0]))
    for r in db.execute("SELECT id, days, plages FROM scenarios").fetchall():
        plages = json.loads(r[2])
        if isinstance(plages, list):  # 1.1.0 : mêmes plages pour tous les jours choisis
            schedule = {str(d): plages for d in json.loads(r[1])}
            db.execute("UPDATE scenarios SET plages=? WHERE id=?", (json.dumps(schedule), r[0]))


PY_STEPS = {2: _migrate_v2}
SCHEMA_VERSION = len(MIGRATIONS)


class Store:
    def __init__(self, path: str):
        self.path = path
        if not os.path.exists(path):
            os.close(os.open(path, os.O_WRONLY | os.O_CREAT, 0o600))
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._lock:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA foreign_keys=ON")
            self._db.executescript(SCHEMA)
            self.migrate()

    def migrate(self) -> int:
        """Applique les migrations manquantes, chacune dans une transaction. Renvoie la version finale."""
        with self._lock:
            v = self._db.execute("PRAGMA user_version").fetchone()[0]
            for i in range(v, SCHEMA_VERSION):
                self._db.execute("BEGIN")
                try:
                    for stmt in [x for x in MIGRATIONS[i].split(";") if x.strip()]:
                        self._db.execute(stmt)
                    if i + 1 in PY_STEPS:
                        PY_STEPS[i + 1](self._db)
                    self._db.execute(f"PRAGMA user_version = {i + 1}")
                    self._db.execute("COMMIT")
                except Exception:
                    self._db.execute("ROLLBACK")
                    raise
            return self._db.execute("PRAGMA user_version").fetchone()[0]

    def schema_version(self) -> int:
        return self.one("PRAGMA user_version")[0]

    def close(self) -> None:
        self._db.close()

    def q(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    def one(self, sql: str, args: tuple = ()) -> Optional[sqlite3.Row]:
        rows = self.q(sql, args)
        return rows[0] if rows else None

    def x(self, sql: str, args: tuple = ()) -> int:
        with self._lock:
            cur = self._db.execute(sql, args)
            return cur.lastrowid if cur.lastrowid else cur.rowcount

    # --- clé/valeur JSON ---
    def get(self, key: str, default: Any = None) -> Any:
        row = self.one("SELECT v FROM kv WHERE k=?", (key,))
        return json.loads(row["v"]) if row else default

    def put(self, key: str, value: Any) -> None:
        self.x("INSERT INTO kv(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
               (key, json.dumps(value)))

    def delete(self, key: str) -> None:
        self.x("DELETE FROM kv WHERE k=?", (key,))

    # --- échecs (limitation des tentatives) ---
    def add_failure(self, kind: str, key: str, now: Optional[float] = None) -> None:
        now = now or time.time()
        self.x("INSERT INTO failures(kind,key,at) VALUES(?,?,?)", (kind, key, now))
        self.x("DELETE FROM failures WHERE at < ?", (now - 86400,))

    def count_failures(self, kind: str, key: str, window: float, now: Optional[float] = None) -> int:
        now = now or time.time()
        row = self.one("SELECT COUNT(*) c FROM failures WHERE kind=? AND key=? AND at>=?", (kind, key, now - window))
        return int(row["c"]) if row else 0

    def clear_failures(self, kind: str, key: str) -> None:
        self.x("DELETE FROM failures WHERE kind=? AND key=?", (kind, key))
