"""Saved records for Pulse programs: `records("ward.db")`, `save(obj)`, `find(Class)`.

Records live in a SQLite file (SQLite ships with Python, including in Termux). Every save
keeps the earlier version, every dose given is stored so schedules work across runs, and
the audit log is appended to the same file with its hash chain continuing from run to run.

One run of a program is one transaction: if the program stops with an error, or is waiting
for a person in `pulse app`, nothing it wrote is kept.

With records("ward.db", encrypted: true) the contents of every record and every saved
version are encrypted with a key made from the passphrase in the PULSE_DB_KEY environment
variable (PBKDF2-SHA256, 200,000 rounds). The cipher is built from Python's standard library
only, so it works in Termux without extra packages: HMAC-SHA256 in counter mode for
secrecy, then HMAC-SHA256 over the result so any change to the file is detected
(encrypt-then-MAC). It has not been independently audited: for real patient data also use
device encryption, or a database with audited encryption such as SQLCipher.

Ids, class names, times, the dose table and the audit log stay readable, so schedules and
audits work; none of them contain names (Pulse's PHI checks keep names out of the log).
Without encryption the file holds confidential data as written.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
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
CREATE TABLE IF NOT EXISTS meta     (k TEXT PRIMARY KEY, v TEXT NOT NULL);
"""

KDF_ROUNDS = 200_000


class Sealer:
    """Encrypt-then-MAC with HMAC-SHA256 (counter-mode keystream) from the standard library."""

    _keys: dict = {}            # (passphrase digest, salt) -> key: derive once per process

    def __init__(self, passphrase: str, salt: bytes):
        cache_key = (hashlib.sha256(passphrase.encode("utf-8")).digest(), salt)
        key = Sealer._keys.get(cache_key)
        if key is None:
            key = hashlib.pbkdf2_hmac("sha256", passphrase.encode("utf-8"), salt, KDF_ROUNDS, dklen=64)
            Sealer._keys[cache_key] = key
        self.enc_key, self.mac_key = key[:32], key[32:]

    def check_value(self) -> str:
        return hmac.new(self.mac_key, b"pulse-records-key-check", hashlib.sha256).hexdigest()

    def _stream(self, nonce: bytes, n: int) -> bytes:
        out = bytearray()
        counter = 0
        while len(out) < n:
            out += hmac.new(self.enc_key, nonce + counter.to_bytes(8, "big"), hashlib.sha256).digest()
            counter += 1
        return bytes(out[:n])

    def seal(self, text: str) -> str:
        data = text.encode("utf-8")
        nonce = os.urandom(16)
        ct = bytes(a ^ b for a, b in zip(data, self._stream(nonce, len(data))))
        tag = hmac.new(self.mac_key, nonce + ct, hashlib.sha256).digest()
        return "enc1:" + base64.b64encode(nonce + ct + tag).decode("ascii")

    def open(self, stored: str) -> str:
        if not stored.startswith("enc1:"):
            raise StoreError("a record in this file is not encrypted: was it written without encrypted: true?")
        raw = base64.b64decode(stored[5:])
        nonce, ct, tag = raw[:16], raw[16:-32], raw[-32:]
        if not hmac.compare_digest(tag, hmac.new(self.mac_key, nonce + ct, hashlib.sha256).digest()):
            raise StoreError("a record has been changed outside Pulse (its check failed)")
        return bytes(a ^ b for a, b in zip(ct, self._stream(nonce, len(ct)))).decode("utf-8")


class StoreError(Exception):
    pass


class Store:
    def __init__(self, path: str, passphrase: str | None = None):
        try:
            self.db = sqlite3.connect(path, isolation_level=None)
            self.db.executescript(SCHEMA)
        except sqlite3.Error as e:
            raise StoreError(f"cannot open {path}: {e}")
        self.path = path
        self.sealer = None
        self.db.execute("BEGIN")
        try:
            self._setup_encryption(passphrase)
        except StoreError:
            self.db.execute("ROLLBACK")
            self.db.close()
            raise

    def _setup_encryption(self, passphrase: str | None) -> None:
        meta = dict(self.db.execute("SELECT k, v FROM meta").fetchall())
        has_records = self.db.execute("SELECT COUNT(*) FROM records").fetchone()[0] > 0
        if "salt" in meta:
            if passphrase is None:
                raise StoreError(f"{os.path.basename(self.path)} is encrypted: open it with "
                                 f"records(\"...\", encrypted: true) and set PULSE_DB_KEY")
            self.sealer = Sealer(passphrase, bytes.fromhex(meta["salt"]))
            if not hmac.compare_digest(self.sealer.check_value(), meta["check"]):
                raise StoreError("wrong PULSE_DB_KEY for this file")
        elif passphrase is not None:
            if has_records:
                raise StoreError(f"{os.path.basename(self.path)} already holds records without encryption; "
                                 "start a new file for encrypted records")
            salt = os.urandom(16)
            self.sealer = Sealer(passphrase, salt)
            self.db.execute("INSERT INTO meta (k, v) VALUES ('salt', ?), ('check', ?)",
                            (salt.hex(), self.sealer.check_value()))

    def _seal(self, text: str) -> str:
        return self.sealer.seal(text) if self.sealer else text

    def _open(self, stored: str) -> str:
        return self.sealer.open(stored) if self.sealer else stored

    @property
    def encrypted(self) -> bool:
        return self.sealer is not None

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
        if row and self._open(row[1]) == text:
            return row[0]                      # unchanged: no new version
        version = (row[0] + 1) if row else 1
        stored = self._seal(text)
        self.db.execute("INSERT OR REPLACE INTO records (id, class, data, version, updated) VALUES (?, ?, ?, ?, ?)",
                        (rid, cls, stored, version, now))
        self.db.execute("INSERT INTO versions (id, version, data, saved_at, saved_by) VALUES (?, ?, ?, ?, ?)",
                        (rid, version, self._seal(text), now, by))
        return version

    def history(self, rid: str) -> list:
        """[(version, saved_at, saved_by, data)] of one record, oldest first."""
        rows = self.db.execute("SELECT version, saved_at, saved_by, data FROM versions WHERE id = ? ORDER BY version",
                               (rid,)).fetchall()
        return [(v, at, by, json.loads(self._open(d))) for v, at, by, d in rows]

    def find(self, cls: str) -> list:
        rows = self.db.execute("SELECT id, data FROM records WHERE class = ? ORDER BY rowid", (cls,)).fetchall()
        return [(rid, json.loads(self._open(data))) for rid, data in rows]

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
