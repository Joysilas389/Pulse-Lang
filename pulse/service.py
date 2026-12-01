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

Requests are handled one at a time, and each call is one transaction on the saved records.
The server listens on 127.0.0.1 unless told otherwise. It speaks plain HTTP: put it behind
HTTPS (for example a reverse proxy) before any data leaves the machine.
"""
from __future__ import annotations

import base64
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

from .errors import PulseError
from .interpreter import Interpreter
from .web import CSP, foot, head, static_file

MAX_BODY = 1_000_000

# HTTP status for each error kind; anything else is 400.
STATUS = {"NameError": 404, "Unauthorized": 401, "Forbidden": 403, "ModelError": 502,
          "PhysiologicalLimit": 422, "SafetyViolation": 422, "SafetyCage": 422, "LoopLimit": 422}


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


def handle(interp, staff, name: str, raw: bytes, user_name=None, pin=None) -> tuple[int, dict]:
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


def make_handler(interp, staff, title: str = "Pulse API", web: str | None = None):
    class Handler(BaseHTTPRequestHandler):
        server_version = "Pulse"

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
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                return self.reply(413, {"ok": False, "error": "DataError", "message": "request body too large"})
            name = self.path[len("/api/"):].split("?")[0]
            user, pin = credentials(self.headers)
            code, body = handle(interp, staff, name, self.rfile.read(length), user, pin)
            print(f"  POST /api/{name} -> {code}" + (f" ({user})" if user and code != 401 else ""), flush=True)
            self.reply(code, body)

    return Handler


def serve(interp, staff, host: str = "127.0.0.1", port: int = 8080, title: str = "Pulse API",
          web: str | None = None) -> None:
    funcs = interp.api_functions()
    server = HTTPServer((host, port), make_handler(interp, staff, title, web))
    shown = "127.0.0.1" if host in ("0.0.0.0", "") else host
    print(f"Pulse API running at http://{shown}:{port}/api  ({len(funcs)} function(s))")
    if web:
        print(f"Your pages ({os.path.relpath(web)}/): open http://{shown}:{port}/ in a browser. "
              f"Try the functions at http://{shown}:{port}/explorer")
    else:
        print(f"Open http://{shown}:{port}/ in a browser to try them.")
    for f in funcs:
        roles = f"  [for {', '.join(f['roles'])}]" if f["roles"] else ""
        params = ", ".join(f"{k}: {v}" for k, v in f["params"].items())
        print(f"  POST {f['url']}  ({params}) -> {f['returns']}{roles}")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()
