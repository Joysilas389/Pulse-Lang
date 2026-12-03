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
        self.name = os.path.basename(path)
        self.sealer = None
        self._x("BEGIN")
        try:
            self._setup_encryption(passphrase)
        except StoreError:
            self._x("ROLLBACK")
            self.db.close()
            raise

    def _x(self, sql: str, params: tuple = ()):
        """Run one statement; returns a cursor (fetchone / fetchall / iteration)."""
        return self.db.execute(sql, params)

    def _setup_encryption(self, passphrase: str | None) -> None:
        meta = dict(self._x("SELECT k, v FROM meta").fetchall())
        has_records = self._x("SELECT COUNT(*) FROM records").fetchone()[0] > 0
        if "salt" in meta:
            if passphrase is None:
                raise StoreError(f"{self.name} is encrypted: open it with "
                                 f"records(\"...\", encrypted: true) and set PULSE_DB_KEY")
            self.sealer = Sealer(passphrase, bytes.fromhex(meta["salt"]))
            if not hmac.compare_digest(self.sealer.check_value(), meta["check"]):
                raise StoreError("wrong PULSE_DB_KEY for this file")
        elif passphrase is not None:
            if has_records:
                raise StoreError(f"{self.name} already holds records without encryption; "
                                 "start a new file for encrypted records")
            salt = os.urandom(16)
            self.sealer = Sealer(passphrase, salt)
            self._x("INSERT INTO meta (k, v) VALUES ('salt', ?), ('check', ?)",
                            (salt.hex(), self.sealer.check_value()))

    def _seal(self, text: str) -> str:
        return self.sealer.seal(text) if self.sealer else text

    def _open(self, stored: str) -> str:
        return self.sealer.open(stored) if self.sealer else stored

    @property
    def encrypted(self) -> bool:
        return self.sealer is not None

    # ---- transactions ---------------------------------------------------------
    ORDER = "rowid"

    def lock_doses(self):
        """Hold the write lock until commit, so two calls can't both read the same dose
        history and both pass a limit."""
        if self.db.in_transaction:
            self._x("COMMIT")
        try:
            self._x("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as e:
            raise StoreError(f"{self.name} is busy with another dose decision; try again ({e})")

    def commit(self):
        self._x("COMMIT")
        self.db.close()

    def rollback(self):
        try:
            if self.db.in_transaction:          # a busy BEGIN IMMEDIATE leaves none to undo
                self._x("ROLLBACK")
        finally:
            self.db.close()

    # ---- records --------------------------------------------------------------
    def new_id(self, cls: str) -> str:
        row = self._x("SELECT n FROM counters WHERE class = ?", (cls,)).fetchone()
        n = (row[0] if row else 0) + 1
        self._x("INSERT OR REPLACE INTO counters (class, n) VALUES (?, ?)", (cls, n))
        return f"{cls}/{n}"

    def _put_record(self, rid, cls, stored, version, now):
        # an upsert keeps the row (and its rowid), so find() lists records in the order
        # they were first saved, as with PostgreSQL
        self._x("INSERT INTO records (id, class, data, version, updated) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT (id) DO UPDATE SET class = excluded.class, data = excluded.data, "
                "version = excluded.version, updated = excluded.updated", (rid, cls, stored, version, now))

    def _current(self, rid):
        return self._x("SELECT version, data FROM records WHERE id = ?", (rid,)).fetchone()

    def save(self, rid: str, cls: str, data: dict, by: str | None) -> int:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        text = json.dumps(data, sort_keys=True)
        row = self._current(rid)
        if row and self._open(row[1]) == text:
            return row[0]                      # unchanged: no new version
        version = (row[0] + 1) if row else 1
        stored = self._seal(text)
        self._put_record(rid, cls, stored, version, now)
        self._x("INSERT INTO versions (id, version, data, saved_at, saved_by) VALUES (?, ?, ?, ?, ?)",
                        (rid, version, self._seal(text), now, by))
        return version

    def history(self, rid: str) -> list:
        """[(version, saved_at, saved_by, data)] of one record, oldest first."""
        rows = self._x("SELECT version, saved_at, saved_by, data FROM versions WHERE id = ? ORDER BY version",
                               (rid,)).fetchall()
        return [(v, at, by, json.loads(self._open(d))) for v, at, by, d in rows]

    def find(self, cls: str) -> list:
        rows = self._x(f"SELECT id, data FROM records WHERE class = ? ORDER BY {self.ORDER}", (cls,)).fetchall()
        return [(rid, json.loads(self._open(data))) for rid, data in rows]

    def versions(self, rid: str) -> int:
        row = self._x("SELECT MAX(version) FROM versions WHERE id = ?", (rid,)).fetchone()
        return row[0] or 0

    # ---- doses ---------------------------------------------------------------
    def add_dose(self, source, patient, value, units: dict, at: float, by, trace):
        self._x("INSERT INTO doses (source, patient, value, units, at, signed_by, trace) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (source, patient, value, json.dumps(units), at, by, trace))

    def doses(self) -> list:
        rows = self._x("SELECT source, patient, value, units, at, signed_by, trace FROM doses ORDER BY seq")
        return [{"source": r[0], "patient": r[1], "value": r[2], "units": json.loads(r[3]), "at": r[4],
                 "by": r[5], "trace": r[6]} for r in rows.fetchall()]

    # ---- audit ---------------------------------------------------------------
    def append_audit(self, entry: dict):
        self._lock_audit()
        row = self._x("SELECT hash FROM audit ORDER BY seq DESC LIMIT 1").fetchone()
        prev = row[0] if row else "0" * 64
        body = json.dumps(entry, sort_keys=True, default=str)
        h = hashlib.sha256((prev + body).encode()).hexdigest()
        self._x("INSERT INTO audit (entry, prev, hash) VALUES (?, ?, ?)", (body, prev, h))

    def _lock_audit(self):
        pass                                   # SQLite: one writer at a time already

    def verify_audit(self) -> bool:
        prev = "0" * 64
        for body, p, h in self._x("SELECT entry, prev, hash FROM audit ORDER BY seq"):
            if p != prev or hashlib.sha256((prev + body).encode()).hexdigest() != h:
                return False
            prev = h
        return True


# ---- PostgreSQL (v1.8) -----------------------------------------------------------
#
#   records("postgres://pulse@db.hospital.local:5432/ward")
#
# The password comes from the PULSE_DB_PASSWORD environment variable, never from the code.
# Connections to another computer must use TLS with a verified certificate (set
# PULSE_DB_CA to the hospital's CA file if it uses its own). On the same computer
# (localhost) TLS is used when the server offers it, and sslmode=disable turns it off.
# Tables are named pulse_records, pulse_audit, ... so they never clash with a hospital's
# own tables. Several computers can share one database: record numbers, versions and the
# audit chain are taken under row or table locks inside each run's transaction.

PG_TABLES = ("records", "versions", "doses", "audit", "counters", "meta")
PG_SCHEMA = [
    "CREATE TABLE IF NOT EXISTS records  (id TEXT PRIMARY KEY, class TEXT NOT NULL, data TEXT NOT NULL, "
    "version INTEGER NOT NULL, updated TEXT NOT NULL, seq BIGSERIAL)",
    "CREATE TABLE IF NOT EXISTS versions (id TEXT NOT NULL, version INTEGER NOT NULL, data TEXT NOT NULL, "
    "saved_at TEXT NOT NULL, saved_by TEXT, PRIMARY KEY (id, version))",
    "CREATE TABLE IF NOT EXISTS doses    (seq BIGSERIAL PRIMARY KEY, source TEXT NOT NULL, patient TEXT, "
    "value DOUBLE PRECISION NOT NULL, units TEXT NOT NULL, at DOUBLE PRECISION NOT NULL, signed_by TEXT, trace TEXT)",
    "CREATE TABLE IF NOT EXISTS audit    (seq BIGSERIAL PRIMARY KEY, entry TEXT NOT NULL, prev TEXT NOT NULL, "
    "hash TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS counters (class TEXT PRIMARY KEY, n INTEGER NOT NULL)",
    "CREATE TABLE IF NOT EXISTS meta     (k TEXT PRIMARY KEY, v TEXT NOT NULL)",
]
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", ""}


def is_postgres(target: str) -> bool:
    return target.startswith(("postgres://", "postgresql://"))


def parse_pg_url(url: str) -> dict:
    """postgres://user@host:port/db?sslmode=... -> connection settings (no password allowed)."""
    from urllib.parse import parse_qs, unquote, urlsplit
    u = urlsplit(url)
    if u.password is not None:
        raise StoreError("the database password must not be written in the program: "
                         "set PULSE_DB_PASSWORD instead")
    db = unquote(u.path.lstrip("/"))
    if not db or not u.username:
        raise StoreError(f"'{safe_url(url)}' needs a user and a database, e.g. postgres://pulse@localhost/ward")
    try:
        port = u.port or 5432
    except ValueError:
        raise StoreError(f"'{safe_url(url)}' has a port that is not a number")
    q = {k: v[-1] for k, v in parse_qs(u.query).items()}
    mode = q.get("sslmode", "prefer" if (u.hostname or "") in LOCAL_HOSTS else "verify-full")
    if mode not in ("disable", "prefer", "require", "verify-full"):
        raise StoreError(f"sslmode must be verify-full, require, prefer or disable, not '{mode}'")
    if mode == "prefer" and (u.hostname or "") not in LOCAL_HOSTS:
        raise StoreError("connections to another computer must be encrypted: use sslmode=verify-full (the default)")
    if mode == "disable" and (u.hostname or "") not in LOCAL_HOSTS:
        raise StoreError("connections to another computer must be encrypted: remove sslmode=disable "
                         "(patient data would cross the network readable)")
    return {"user": unquote(u.username), "host": u.hostname or "localhost", "port": port,
            "database": db, "sslmode": mode}


def safe_url(url: str) -> str:
    """The URL without any password and query, for messages and the audit log."""
    from urllib.parse import urlsplit
    u = urlsplit(url)
    host = u.hostname or ""
    if u.port:
        host += f":{u.port}"
    user = f"{u.username}@" if u.username else ""
    return f"{u.scheme}://{user}{host}{u.path}"


class PgStore(Store):
    ORDER = "seq"

    def __init__(self, url: str, passphrase: str | None = None):
        try:
            import pg8000.dbapi as pg
        except ImportError:
            raise StoreError("PostgreSQL needs the pg8000 package: pip install pg8000 "
                             "(SQLite files need nothing extra)")
        self._pg = pg
        cfg = parse_pg_url(url)
        ssl_context = None if cfg["sslmode"] == "prefer" else False   # prefer: TLS if the server offers it
        if cfg["sslmode"] in ("require", "verify-full"):
            import ssl
            ssl_context = ssl.create_default_context(cafile=os.environ.get("PULSE_DB_CA") or None)
            if cfg["sslmode"] == "require":
                ssl_context.check_hostname = False
                ssl_context.verify_mode = ssl.CERT_NONE
        self.path = url
        self.name = safe_url(url)
        try:
            self.db = pg.connect(user=cfg["user"], host=cfg["host"], port=cfg["port"], database=cfg["database"],
                                 password=os.environ.get("PULSE_DB_PASSWORD"), ssl_context=ssl_context,
                                 timeout=15, application_name="pulse")
        except Exception as e:      # pg8000 raises several kinds; none of them carry the password
            msg = _pg_message(e)
            if os.environ.get("PULSE_DB_PASSWORD") is None and ("NoneType" in msg or "password" in msg):
                msg = "the server needs a password: set PULSE_DB_PASSWORD in the terminal (never in the code)"
            raise StoreError(f"cannot connect to {self.name}: {msg}")
        self.sealer = None
        try:
            # computers starting together on a new database would race to create the tables
            self._x("SELECT pg_advisory_xact_lock(7419001)")
            for stmt in PG_SCHEMA:
                self._x(stmt)
            self.db.commit()                     # tables exist for everyone from now on
            self._setup_encryption(passphrase)
        except StoreError:
            self.db.rollback()
            self.db.close()
            raise
        except self._pg.Error as e:
            self.db.rollback()
            self.db.close()
            raise StoreError(f"cannot set up {self.name}: {_pg_message(e)}")

    def _x(self, sql: str, params: tuple = ()):
        import re
        sql = re.sub(r"\b(%s)\b" % "|".join(PG_TABLES), r"pulse_\1", sql).replace("?", "%s")
        cur = self.db.cursor()
        try:
            cur.execute(sql, params)
        except self._pg.Error as e:
            raise StoreError(f"database error on {self.name}: {_pg_message(e)}")
        return cur

    def lock_doses(self):
        self._x("SELECT pg_advisory_xact_lock(7419002)")    # released at commit or rollback

    def _setup_encryption(self, passphrase):
        # Two computers starting at once must not both create a salt.
        self._x("LOCK TABLE meta IN SHARE ROW EXCLUSIVE MODE")
        super()._setup_encryption(passphrase)

    def commit(self):
        try:
            self.db.commit()
        finally:
            self.db.close()

    def rollback(self):
        try:
            self.db.rollback()
        finally:
            self.db.close()

    def new_id(self, cls: str) -> str:
        n = self._x("INSERT INTO counters (class, n) VALUES (?, 1) "
                    "ON CONFLICT (class) DO UPDATE SET n = counters.n + 1 RETURNING n", (cls,)).fetchone()[0]
        return f"{cls}/{n}"

    def _current(self, rid):
        return self._x("SELECT version, data FROM records WHERE id = ? FOR UPDATE", (rid,)).fetchone()

    def _put_record(self, rid, cls, stored, version, now):
        self._x("INSERT INTO records (id, class, data, version, updated) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT (id) DO UPDATE SET class = EXCLUDED.class, data = EXCLUDED.data, "
                "version = EXCLUDED.version, updated = EXCLUDED.updated", (rid, cls, stored, version, now))

    def _lock_audit(self):
        # keeps the hash chain a single line when several computers write at once
        self._x("LOCK TABLE audit IN EXCLUSIVE MODE")


def _pg_message(e) -> str:
    if e.args and isinstance(e.args[0], dict):
        d = e.args[0]
        return d.get("M") or str(d)
    return str(e) or type(e).__name__


def open_store(target: str, passphrase: str | None = None) -> Store:
    """records("ward.db") opens SQLite; records("postgres://...") opens PostgreSQL."""
    return PgStore(target, passphrase) if is_postgres(target) else Store(target, passphrase)
