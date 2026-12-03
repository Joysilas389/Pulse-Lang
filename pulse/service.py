"""`pulse serve` and `pulse call`: Pulse 'api function's for PHP, Java or any other language.

    POST /api/<name>    body: a JSON object of the function's parameters
                        reply: {"ok": true, "result": ...}
                           or  {"ok": false, "error": "<Kind>", "message": "...", "line": n}
    GET  /api           a list of the api functions, their parameters and the roles they need
    GET  /              your own pages, from a web folder (--web, or a folder called web/ next to
                        the program); without one, a page to try every api function
    GET  /explorer      the page to try every api function, also when there is a web folder

Staff sign in on each request with the headers X-Pulse-User and X-Pulse-Pin (or HTTP Basic
auth with the name and PIN), checked against the --staff CSV file used by `pulse app`.
An api function declared 'for "Doctor", "Nurse"' answers only those roles.

Each process handles one request at a time, and each call is one transaction on the saved
records. The server listens on 127.0.0.1 unless told otherwise.

Production (v2.21): `--workers N` runs N isolated copies of the program that share the port
(each request is handled by one of them; nothing is shared but the database and the audit
trail, which is locked while an entry is written). `--tls-cert/--tls-key` serve HTTPS.
`GET /health` answers 200 while the server is up, `GET /metrics` gives Prometheus counters,
`--log json` writes one JSON line per request, a slow client is dropped after 30 s, and
SIGTERM stops the server after the request in hand.
"""
from __future__ import annotations

import base64
import json
import os
import signal
import socket
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

from .errors import PulseError
from .interpreter import Interpreter
from .web import CSP, foot, head, static_file

MAX_BODY = 1_000_000
REQUEST_TIMEOUT = 30          # seconds a client may take to send its request


class Metrics:
    """Counters for GET /metrics. Each worker keeps its own and writes them to a shared folder,
    so whichever worker answers a scrape reports the totals of all of them."""
    def __init__(self, folder: str | None = None):
        import tempfile
        self.started = time.time()
        self.folder = folder or tempfile.mkdtemp(prefix="pulse-metrics-")
        self.by_status: dict = {}
        self.seconds = 0.0

    def add(self, code: int, seconds: float) -> None:
        self.by_status[code] = self.by_status.get(code, 0) + 1
        self.seconds += seconds
        tmp = os.path.join(self.folder, f"{os.getpid()}.tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"status": self.by_status, "seconds": self.seconds}, fh)
        os.replace(tmp, os.path.join(self.folder, f"{os.getpid()}.json"))

    def text(self) -> str:
        totals, seconds, workers = {}, 0.0, 0
        for name in os.listdir(self.folder):
            if not name.endswith(".json"):
                continue
            try:
                with open(os.path.join(self.folder, name), encoding="utf-8") as fh:
                    d = json.load(fh)
            except (OSError, ValueError):
                continue
            workers += 1
            seconds += d["seconds"]
            for c, n in d["status"].items():
                totals[int(c)] = totals.get(int(c), 0) + n
        lines = ["# TYPE pulse_requests_total counter"]
        lines += [f'pulse_requests_total{{status="{c}"}} {n}' for c, n in sorted(totals.items())]
        lines += ["# TYPE pulse_request_seconds_total counter", f"pulse_request_seconds_total {seconds:.6f}",
                  "# TYPE pulse_uptime_seconds gauge", f"pulse_uptime_seconds {time.time() - self.started:.0f}",
                  "# TYPE pulse_workers_reporting gauge", f"pulse_workers_reporting {workers}"]
        return "\n".join(lines) + "\n"

# HTTP status for each error kind; anything else is 400.
STATUS = {"NameError": 404, "Unauthorized": 401, "Forbidden": 403, "ModelError": 502,
          "PhysiologicalLimit": 422, "SafetyViolation": 422, "SafetyCage": 422, "LoopLimit": 422,
          "ContractViolation": 422, "LimitError": 422}


class NoPerson:
    """An api call has nobody to ask: form(), confirm(), choose() and pick() fail."""
    retry = False

    def __call__(self, kind, spec):
        raise PulseError("DataError", f"this call tried to ask a person ({kind}); api calls cannot")


def make_interpreter(prog, syms, model, out=None) -> Interpreter:
    """Run the program's top level once (e.g. records("ward.db")), then keep it for api calls."""
    interp = Interpreter(syms, out=out or (lambda s: print(s, flush=True)), model=model, ask=NoPerson())
    interp.run(prog)
    return interp


def authorize(interp: Interpreter, name: str, staff: dict | None, user_name: str | None, pin: str | None):
    """The signed-in user for this call, or a PulseError (Unauthorized / Forbidden)."""
    from .app import check_pin
    mi = interp.syms.functions.get(name)
    if mi is None or not mi.decl.api:
        raise PulseError("NameError", f"there is no api function '{name}'",
                         hint="GET /api lists them")
    user = None
    if user_name:
        entry = (staff or {}).get(user_name.strip().lower())
        if entry is None or not check_pin(entry, pin or ""):
            raise PulseError("Unauthorized", "name or PIN not recognised")
        user = {"name": entry["name"], "role": entry["role"], "department": entry.get("department", "")}
    roles = mi.decl.api_roles
    if roles:
        if user is None:
            raise PulseError("Unauthorized", f"'{name}' needs a signed-in {' or '.join(roles)}",
                             hint="send the headers X-Pulse-User and X-Pulse-Pin")
        if user["role"] not in roles:
            raise PulseError("Forbidden", f"'{name}' is only for {' or '.join(roles)}, not {user['role']}")
    return user


def error_reply(err: PulseError) -> tuple[int, dict]:
    d = err.diag
    body = {"ok": False, "error": d.kind, "message": d.message}
    if d.line:
        body["line"] = d.line
    if d.hint:
        body["hint"] = d.hint
    return STATUS.get(d.kind, 400), body


# Refusal messages that come from the program's own text (contracts, limits, roles), never from
# the request: only these are copied into the audit trail. Others (a DataError quotes the bad
# input, which may be a patient's name) are recorded by kind alone.
SAFE_MESSAGES = {"ContractViolation", "LimitError", "PhysiologicalLimit", "Unauthorized", "Forbidden", "NameError"}


def handle(interp, staff, name: str, raw: bytes, user_name=None, pin=None) -> tuple[int, dict]:
    trail = getattr(interp, "trail", None)
    if trail is not None:            # the call is on record before anything runs
        try:
            trail.append("api_request", {"function": name, "user": user_name or ""})
        except OSError as err:
            return 503, {"ok": False, "error": "AuditUnavailable",
                         "message": f"the audit trail can't be written ({err.strerror}); nothing was done"}
    code, body = _handle(interp, staff, name, raw, user_name, pin)
    if trail is not None:            # every answer, refusals included, goes into the audit trail
        detail = {"function": name, "status": code, "user": user_name or ""}
        if not body.get("ok"):
            detail["error"] = body["error"]
            if body["error"] in SAFE_MESSAGES:
                detail["message"] = body["message"]
        trail.append("api_result", detail)
    return code, body


def _handle(interp, staff, name: str, raw: bytes, user_name=None, pin=None) -> tuple[int, dict]:
    try:
        user = authorize(interp, name, staff, user_name, pin)
        try:
            data = json.loads(raw.decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError) as err:
            raise PulseError("DataError", f"the request body is not valid JSON: {err}")
        result = interp.call_api(name, data, user)
        return 200, {"ok": True, "result": result}
    except PulseError as err:
        return error_reply(err)
    except Exception as err:            # a bug in Pulse itself: say so without details
        print(f"  internal error in {name}: {type(err).__name__}: {err}", file=sys.stderr, flush=True)
        return 500, {"ok": False, "error": "InternalError", "message": "Pulse failed unexpectedly; see the server log"}


def credentials(headers) -> tuple[str | None, str | None]:
    user, pin = headers.get("X-Pulse-User"), headers.get("X-Pulse-Pin")
    auth = headers.get("Authorization") or ""
    if not user and auth.startswith("Basic "):
        try:
            user, _, pin = base64.b64decode(auth[6:]).decode("utf-8").partition(":")
        except (ValueError, UnicodeDecodeError):
            pass
    return user, pin


def explorer_page(title: str) -> str:
    out = head(title, "Pulse API")
    out.append("<div class='d-flex flex-wrap align-items-baseline gap-2 mb-1'><h1 class='h4 m-0'>API functions</h1>"
               "<span id='count' class='badge rounded-pill text-bg-secondary'></span></div>"
               "<p class='text-body-secondary small'>Programs call these with <code>POST /api/&lt;function&gt;</code> and a "
               "JSON body; <code>GET /api</code> lists them. Every input is checked like Pulse code, units included.</p>"
               "<div id='signin' class='card border-0 shadow-sm mb-3 d-none'><div class='card-body'>"
               "<div class='fw-semibold mb-2'>Staff sign-in <span class='text-body-secondary small fw-normal'>"
               "(for functions that need a role)</span></div><div class='row g-2'>"
               "<div class='col-sm'><input id='user' class='form-control' placeholder='Name' autocomplete='username'></div>"
               "<div class='col-sm'><input id='pin' class='form-control' type='password' placeholder='PIN' "
               "inputmode='numeric' autocomplete='current-password'></div></div></div></div>"
               "<div id='functions'></div>")
    return "".join(out) + foot("/static/pulse-api.js")


WEB_TYPES = {".html": "text/html; charset=utf-8", ".htm": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
             ".mjs": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".json": "application/json",
             ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
             ".ico": "image/x-icon", ".webp": "image/webp", ".woff2": "font/woff2", ".woff": "font/woff", ".txt": "text/plain; charset=utf-8",
             ".webmanifest": "application/manifest+json"}


def web_file(web: str | None, path: str):
    """(bytes, content type) of a file in the web folder for a GET path, or None. Only files inside
    the folder, of the types above, and never hidden files, are served."""
    if not web:
        return None
    rel = path.split("?")[0].split("#")[0]
    if rel in ("", "/"):
        rel = "/index.html"
    parts = [p for p in rel.split("/") if p]
    if not parts or any(p.startswith(".") or "\\" in p for p in parts):
        return None
    full = os.path.realpath(os.path.join(web, *parts))
    root = os.path.realpath(web)
    if not full.startswith(root + os.sep) or not os.path.isfile(full):
        return None
    ctype = WEB_TYPES.get(os.path.splitext(full)[1].lower())
    if ctype is None:
        return None
    with open(full, "rb") as fh:
        return fh.read(), ctype


def find_web(program: str, given: str | None) -> str | None:
    """The web folder to serve: --web, or else a folder called web/ next to the program."""
    if given:
        return given if os.path.isdir(given) else None
    near = os.path.join(os.path.dirname(os.path.abspath(program)), "web")
    return near if os.path.isfile(os.path.join(near, "index.html")) else None


def make_handler(interp, staff, title: str = "Pulse API", json_log: bool = False, web: str | None = None):
    metrics = Metrics()
    from . import __version__

    class Handler(BaseHTTPRequestHandler):
        server_version = "Pulse"
        timeout = REQUEST_TIMEOUT

        def log_message(self, *args):
            pass

        def reply(self, code: int, body: dict):
            data = (json.dumps(body, ensure_ascii=False, indent=1) + "\n").encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def page(self, code: int, data: bytes, ctype: str, cache: str = "no-store"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", cache)
            self.send_header("X-Content-Type-Options", "nosniff")
            if ctype.startswith("text/html"):
                self.send_header("Content-Security-Policy", CSP)
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            path = self.path.split("?")[0].rstrip("/")
            if path == "/health":
                return self.reply(200, {"ok": True, "status": "up", "pulse": __version__, "pid": os.getpid()})
            if path == "/metrics":
                return self.page(200, metrics.text().encode(), "text/plain; version=0.0.4")
            asset = static_file(self.path)
            if asset is not None:
                return self.page(200, asset[0], asset[1], "max-age=86400")
            wants_page = "text/html" in (self.headers.get("Accept") or "")
            if self.path.split("?")[0].rstrip("/") == "/explorer":
                return self.page(200, explorer_page(title).encode("utf-8"), "text/html; charset=utf-8")
            if web and not self.path.startswith("/api") and (self.path.rstrip("/") != "" or wants_page):
                mine = web_file(web, self.path)
                if mine is not None:
                    return self.page(200, mine[0], mine[1])
            # a browser opening the address gets a page to try every function; programs get JSON
            if self.path.rstrip("/") == "" and wants_page:
                return self.page(200, explorer_page(title).encode("utf-8"), "text/html; charset=utf-8")
            if self.path.rstrip("/") in ("", "/api"):
                return self.reply(200, {"ok": True, "pulse_api": interp.api_functions()})
            self.reply(404, {"ok": False, "error": "NameError", "message": "not found; GET /api lists the functions"})

        def do_POST(self):
            if not self.path.startswith("/api/"):
                return self.reply(404, {"ok": False, "error": "NameError", "message": "use POST /api/<function>"})
            started = time.time()
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if length < 0 or length > MAX_BODY:
                metrics.add(413, 0.0)
                return self.reply(413, {"ok": False, "error": "DataError",
                                        "message": f"the request body must be 0 to {MAX_BODY} bytes"})
            name = self.path[len("/api/"):].split("?")[0]
            user, pin = credentials(self.headers)
            try:
                code, body = handle(interp, staff, name, self.rfile.read(length), user, pin)
            except Exception as err:            # never let one request take the worker down
                code, body = 500, {"ok": False, "error": "InternalError", "message": type(err).__name__}
            took = time.time() - started
            metrics.add(code, took)
            if json_log:                        # no request values: they may be patient data
                print(json.dumps({"time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "pid": os.getpid(),
                                  "function": name, "status": code, "user": user if code != 401 else None,
                                  "ms": round(took * 1000, 1)}), flush=True)
            else:
                print(f"  POST /api/{name} -> {code}" + (f" ({user})" if user and code != 401 else ""), flush=True)
            self.reply(code, body)

    return Handler


class _Server(HTTPServer):
    request_queue_size = 128          # connections waiting to be accepted (HTTPServer's default is 5)


def serve(interp, staff, host: str = "127.0.0.1", port: int = 8080, title: str = "Pulse API",
          workers: int = 1, tls: tuple | None = None, json_log: bool = False,
          web: str | None = None) -> None:
    funcs = interp.api_functions()
    handler = make_handler(interp, staff, title, json_log, web)
    server = _Server((host, port), handler)
    scheme = "http"
    if tls:
        import ssl
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(tls[0], tls[1])
        server.socket = ctx.wrap_socket(server.socket, server_side=True)
        scheme = "https"
    shown = "127.0.0.1" if host in ("0.0.0.0", "") else host
    print(f"Pulse API running at {scheme}://{shown}:{port}/api  ({len(funcs)} function(s), {workers} worker(s))")
    if web:
        print(f"Your pages ({os.path.relpath(web)}/): open {scheme}://{shown}:{port}/ in a browser. "
              f"Try the functions at {scheme}://{shown}:{port}/explorer")
    else:
        print(f"Open {scheme}://{shown}:{port}/ in a browser to try them.")
    print("Health: /health  Metrics: /metrics")
    for f in funcs:
        roles = f"  [for {', '.join(f['roles'])}]" if f["roles"] else ""
        params = ", ".join(f"{k}: {v}" for k, v in f["params"].items())
        print(f"  POST {f['url']}  ({params}) -> {f['returns']}{roles}")
    print("Press Ctrl+C to stop.", flush=True)
    if workers > 1 and hasattr(os, "fork"):
        return _prefork(server, workers)
    _run(server)


def _run(server) -> None:
    import threading

    def stop(*_):                       # finish the request in hand, then leave serve_forever
        threading.Thread(target=server.shutdown, daemon=True).start()
    signal.signal(signal.SIGTERM, stop)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


def _prefork(server, workers: int) -> None:
    """N isolated worker processes accept on the one listening socket; a worker that dies is
    replaced, and SIGTERM or Ctrl+C stops them all."""
    children: dict = {}
    # several workers wake for one connection; the losers must not block in accept(), or they
    # never see a shutdown request
    server.socket.setblocking(False)

    def spawn():
        pid = os.fork()
        if pid == 0:                    # the worker: its own copy of the program and its state
            signal.signal(signal.SIGINT, signal.SIG_IGN)
            _run(server)
            os._exit(0)
        children[pid] = True

    for _ in range(workers):
        spawn()
    stopping = False

    def stop(*_):
        nonlocal stopping
        stopping = True
        for pid in list(children):
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    while children:
        try:
            pid, _ = os.wait()
        except ChildProcessError:
            break
        except InterruptedError:
            continue
        children.pop(pid, None)
        if not stopping:
            print(f"pulse: worker {pid} stopped; starting another", file=sys.stderr, flush=True)
            spawn()
    server.server_close()
    print("Stopped.")
