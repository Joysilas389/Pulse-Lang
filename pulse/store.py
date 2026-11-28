"""Saved records for Pulse programs: `records("ward.db")`, `save(obj)`, `find(Class)`.

Records live in a SQLite file (SQLite ships with Python, including in Termux). Every save
keeps the earlier version, every dose given is stored so schedules work across runs, and
the audit log is appended to the same file with its hash chain continuing from run to run.

One run of a program is one transaction: if the program stops with an error, or is waiting
for a person in `pulse app`, nothing it wrote is kept.

Note: the file holds confidential data as written. Protect it like any patient record
(device encryption, file permissions); Pulse does not encrypt it.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS records  (id TEXT PRIMARY KEY, class TEXT NOT NULL, data TEXT NOT NULL,
                                     version INTEGER NOT NULL, updated TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS versions (id TEXT NOT NULL, version INTEGER NOT NULL, data TEXT NOT NULL,
                                     saved_at TEXT NOT NULL, saved_by TEXT, PRIMARY KEY (id, version));
CREATE TABLE IF NOT EXISTS doses    (seq INTEGER PRIMARY KEY AUTOINCREMENT, source TEXT NOT NULL,
                                     patient TEXT, value REAL NOT NULL, units TEXT NOT NULL,
                                     at REAL NOT NULL, signed_by TEXT, trace TEXT);
CREATE TABLE IF NOT EXISTS audit    (seq INTEGER PRIMARY KEY AUTOINCREMENT, entry TEXT NOT NULL,
                                     prev TEXT NOT NULL, hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS counters (class TEXT PRIMARY KEY, n INTEGER NOT NULL);
"""


class StoreError(Exception):
    pass


class Store:
    def __init__(self, path: str):
        try:
            self.db = sqlite3.connect(path, isolation_level=None)
            self.db.executescript(SCHEMA)
        except sqlite3.Error as e:
            raise StoreError(f"cannot open {path}: {e}")
        self.path = path
        self.db.execute("BEGIN")

    # ---- transactions ---------------------------------------------------------
    def commit(self):
        self.db.execute("COMMIT")
        self.db.close()

    def rollback(self):
        try:
            self.db.execute("ROLLBACK")
        finally:
            self.db.close()

    # ---- records --------------------------------------------------------------
    def new_id(self, cls: str) -> str:
        row = self.db.execute("SELECT n FROM counters WHERE class = ?", (cls,)).fetchone()
        n = (row[0] if row else 0) + 1
        self.db.execute("INSERT OR REPLACE INTO counters (class, n) VALUES (?, ?)", (cls, n))
        return f"{cls}/{n}"

    def save(self, rid: str, cls: str, data: dict, by: str | None) -> int:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        text = json.dumps(data, sort_keys=True)
        row = self.db.execute("SELECT version, data FROM records WHERE id = ?", (rid,)).fetchone()
        if row and row[1] == text:
            return row[0]                      # unchanged: no new version
        version = (row[0] + 1) if row else 1
        self.db.execute("INSERT OR REPLACE INTO records (id, class, data, version, updated) VALUES (?, ?, ?, ?, ?)",
                        (rid, cls, text, version, now))
        self.db.execute("INSERT INTO versions (id, version, data, saved_at, saved_by) VALUES (?, ?, ?, ?, ?)",
                        (rid, version, text, now, by))
        return version

    def find(self, cls: str) -> list:
        rows = self.db.execute("SELECT id, data FROM records WHERE class = ? ORDER BY rowid", (cls,)).fetchall()
        return [(rid, json.loads(data)) for rid, data in rows]

    def versions(self, rid: str) -> int:
        row = self.db.execute("SELECT MAX(version) FROM versions WHERE id = ?", (rid,)).fetchone()
        return row[0] or 0

    # ---- doses ---------------------------------------------------------------
    def add_dose(self, source, patient, value, units: dict, at: float, by, trace):
        self.db.execute("INSERT INTO doses (source, patient, value, units, at, signed_by, trace) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (source, patient, value, json.dumps(units), at, by, trace))

    def doses(self) -> list:
        rows = self.db.execute("SELECT source, patient, value, units, at, signed_by, trace FROM doses ORDER BY seq")
        return [{"source": r[0], "patient": r[1], "value": r[2], "units": json.loads(r[3]), "at": r[4],
                 "by": r[5], "trace": r[6]} for r in rows.fetchall()]

    # ---- audit ---------------------------------------------------------------
    def append_audit(self, entry: dict):
        row = self.db.execute("SELECT hash FROM audit ORDER BY seq DESC LIMIT 1").fetchone()
        prev = row[0] if row else "0" * 64
        body = json.dumps(entry, sort_keys=True, default=str)
        h = hashlib.sha256((prev + body).encode()).hexdigest()
        self.db.execute("INSERT INTO audit (entry, prev, hash) VALUES (?, ?, ?)", (body, prev, h))

    def verify_audit(self) -> bool:
        prev = "0" * 64
        for body, p, h in self.db.execute("SELECT entry, prev, hash FROM audit ORDER BY seq"):
            if p != prev or hashlib.sha256((prev + body).encode()).hexdigest() != h:
                return False
            prev = h
        return True
