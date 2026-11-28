# PostgreSQL with Pulse

SQLite (`records("ward.db")`) needs nothing extra and is right for one computer or phone.
Use PostgreSQL when several computers in a clinic or hospital must share one set of records.

```pulse
records("postgres://pulse@db.clinic.local/clinic", encrypted: true);
```

Everything else (`save`, `find`, `versions_of`, doses, the audit log, `pulse serve`) works
the same as with SQLite.

## What Pulse does for safety

| Risk | What Pulse does |
| :--- | :--- |
| Password left in the code or in git | A password inside the address does not compile (`SecretInCode`). Pulse reads it from `PULSE_DB_PASSWORD`. |
| Someone reads the network traffic | Connections to another computer must use TLS, and the server's certificate is checked (`verify-full`). Turning TLS off is refused unless the database is on the same computer. |
| A database administrator, or a stolen backup, shows patient names | With `encrypted: true` record contents are encrypted with `PULSE_DB_KEY` **before** they leave Pulse. The server only ever stores scrambled text. |
| Records changed behind Pulse's back | Encrypted records carry a check; a changed record is refused. The audit log is a hash chain (`verify_audit()`). |
| Two computers writing at once | Record numbers, versions and the audit chain are taken under database locks, so numbers never repeat and the chain stays a single line. |
| A run stops half way | One run (or one api call) is one transaction: nothing it wrote is kept. |
| Clashing with a hospital's own tables | Pulse's tables are all named `pulse_...` (`pulse_records`, `pulse_audit`, ...). |

## Address

```
postgres://USER@HOST[:PORT]/DATABASE[?sslmode=MODE]
```

| sslmode | Meaning | Allowed for |
| :--- | :--- | :--- |
| `verify-full` (default for another computer) | encrypted, certificate and host name checked | any server |
| `require` | encrypted, certificate not checked | any server (use only on a trusted network) |
| `prefer` (default on the same computer) | encrypted if the server offers it | localhost only |
| `disable` | not encrypted | localhost only |

If the hospital uses its own certificate authority, point Pulse at its certificate:
`export PULSE_DB_CA=/path/to/hospital-ca.crt`.

## Settings (in the terminal, never in code)

```sh
export PULSE_DB_PASSWORD='the database password'   # if the server asks for one
export PULSE_DB_KEY='a long phrase only you know'   # with encrypted: true
export PULSE_DB_CA=/path/to/ca.crt                   # only for a private certificate authority
```

Lose `PULSE_DB_KEY` and encrypted records cannot be read by anyone, including you. Keep it
somewhere safe (a password manager), separately from the database backups.

## Try it on Termux

```sh
pip install pg8000                       # the small PostgreSQL driver Pulse uses
pkg install postgresql
mkdir -p $PREFIX/var/lib/postgresql
initdb $PREFIX/var/lib/postgresql
pg_ctl -D $PREFIX/var/lib/postgresql -l $PREFIX/var/lib/postgresql/log start
createuser pulse
createdb -O pulse clinic
export PULSE_DB_KEY='your own long phrase'
pulse run examples/postgres/shared_clinic.pulse
```

On a phone the database is on the same device, so no password or TLS is needed. Stop it
with `pg_ctl -D $PREFIX/var/lib/postgresql stop`.

## Checklist for a real clinic or hospital server

1. **Never open port 5432 to the internet.** Allow only the clinic's computers (firewall,
   and `listen_addresses` / `pg_hba.conf` on the server).
2. **TLS on** (`ssl = on`) with a proper certificate; keep Pulse's default `verify-full`.
3. **A separate database user for Pulse** with a long random password, owning only the
   clinic database. Don't use the `postgres` superuser.
4. **Use `encrypted: true`** so names and notes are unreadable on the server and in backups.
5. **Backups every day** (`pg_dump`), stored away from the server, and a restore tested at
   least once. Store `PULSE_DB_KEY` separately from the backups.
6. **Keep PostgreSQL updated** with security releases.
7. **Check the audit log** regularly: `echo verify_audit();`.
8. The encryption in Pulse uses only Python's standard library and has not had an
   independent audit. For real patient data also use disk encryption on the server.
