# Running Pulse in production

This page is for running `pulse serve` for real users: a hospital system calling Pulse
`api` functions. Pulse is a research and teaching language and is not a certified medical
device (see [CLINICAL_DISCLAIMER.md](../CLINICAL_DISCLAIMER.md)). Clinical use also needs
IEC 62304 processes, validation and approval.

## The short version

```sh
pulse serve main.pulse --host 0.0.0.0 --workers 4 --staff staff.csv \
    --audit /data/trail.jsonl --tls-cert cert.pem --tls-key key.pem --log json
```

Or in a container, with the same settings from the environment:

```sh
docker build -t pulse .
docker run -p 8080:8080 -v $PWD/app:/app -v pulse-data:/data \
    -e PULSE_STAFF=/app/staff.csv -e PULSE_AUDIT=/data/trail.jsonl pulse /app/main.pulse
```

## What each part does

| Need | Setting | What happens |
| :--- | :--- | :--- |
| Many requests at once | `--workers N` / `PULSE_WORKERS` | N isolated copies of the program share the port; each request is handled by one of them. A worker that crashes is replaced. Nothing is shared but the database and the audit trail. (Linux, macOS and Termux; Windows runs one.) |
| HTTPS | `--tls-cert`, `--tls-key` / `PULSE_TLS_CERT`, `PULSE_TLS_KEY` | TLS 1.2 or newer. A reverse proxy (nginx, Caddy) in front also works. |
| Health checks | `GET /health` | `200 {"ok": true, "status": "up", "pulse": "2.21.0", "pid": ...}` |
| Metrics | `GET /metrics` | Prometheus counters per worker: requests by status, time spent, uptime. |
| Logs | `--log json` / `PULSE_LOG=json` | one JSON line per request: time, worker, function, status, user, milliseconds. Never the request's values, which may be patient data. |
| Audit trail | `--audit FILE` / `PULSE_AUDIT` | every call, before and after it runs; workers share it safely (the file is locked while an entry is written). |
| A trail no one can rewrite | `PULSE_AUDIT_KEY` | entries are chained with HMAC-SHA256. Keep the key out of the code and off the trail's machine if you can. |
| A trail no one can shorten | `FILE.head` | after every entry Pulse writes the last sequence number and hash to `FILE.head`. Copy it somewhere else (a log server, a backup) and check with `pulse audit --verify FILE --head COPY`: lines cut off the end are found. |
| Slow or broken clients | built in | a request must arrive within 30 s; bodies over 1 MB are refused (413); an unexpected error answers 500 without stopping the worker. |
| Shutdown | `SIGTERM` | each worker finishes the request in hand, then stops. |

## How fast is it

`python tools/bench.py` runs one workload, the patient monitor's state machine, on each
engine. On the machine that built v2.21:

| engine | startup | per round | vs Python |
| :--- | ---: | ---: | ---: |
| Python | 118 ms | 166 µs | 1× |
| Rust | 139 ms | 29 µs | 6× |
| C (-O2) | — | 6 ns | about 26,000× |

Startup (reading and checking the program) is paid once per process, not per request.
`pulse serve` runs `api` functions on the Python engine; the Rust engine runs `pulse run` and
`pulse test`, and C is for devices. For a high-traffic service, use more workers, and keep the
heavy traffic in Java or PHP, calling Pulse for the clinical decisions.

## Not yet

- `pulse serve` on the Rust engine.
- Signed library packages: libraries are checked by SHA-256 (`pulse audit` lists them), not
  signatures.
