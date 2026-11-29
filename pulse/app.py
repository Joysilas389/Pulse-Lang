"""`pulse app file.pulse`: run a Pulse program as a simple web page.

The page shows everything the program prints. When the program calls form(Class),
the page shows a form for that class; when it calls confirm(proposal), the page
asks a person to approve or reject. Each time an answer arrives the program runs
again from the start with all answers so far, so every check (units, limits, the
safety cage) runs exactly as it does in `pulse run`. Model answers are cached for
the session so the AI is asked each question once.

Only the Python standard library is used, so it works in Termux. The server
listens on 127.0.0.1 (this device only) unless --host says otherwise.
"""
from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs

from .errors import PulseError
from .interpreter import Interpreter, NeedInput
from .web import CSP, esc, foot, head, static_file


class CachingProvider:
    """Asks the real provider once per question; replays tool calls so the audit log stays complete."""

    def __init__(self, make_base):
        self.make_base = make_base
        self.base = None
        self.cache: dict = {}

    def _base(self):
        if self.base is None:
            self.base = self.make_base()
        return self.base

    def name(self) -> str:
        return self._base().name()

    def ask(self, prompt, expect, tools=None):
        tools = tools or []
        key = json.dumps([prompt, expect.kind, expect.units, [t.name for t in tools]], sort_keys=True)
        if key in self.cache:
            raw, calls = self.cache[key]
            by_name = {t.name: t for t in tools}
            for name, data in calls:
                by_name[name].run(data)
            return raw
        calls = []

        def wrap(t):
            inner = t.run

            def run(data):
                calls.append((t.name, data))
                return inner(data)
            return type(t)(t.name, t.description, t.params, run)

        base = self._base()
        raw = base.ask(prompt, expect, [wrap(t) for t in tools]) if tools else base.ask(prompt, expect)
        self.cache[key] = (raw, calls)
        return raw


class ReplayAsker:
    """Gives the program the answers collected so far; asks the page for the next one."""

    def __init__(self, answers: list):
        self.answers = answers
        self.i = 0

    def __call__(self, kind, spec):
        if self.i < len(self.answers) and self.answers[self.i]["kind"] == kind:
            data = self.answers[self.i]["data"]
            self.i += 1
            return data
        raise NeedInput(kind, spec)


class Session:
    def __init__(self, prog, syms, src, path, sources, make_model, user: dict | None = None):
        self.prog, self.syms, self.src, self.path, self.sources = prog, syms, src, path, sources
        self.make_model = make_model
        self.user = user
        self.reset()

    def reset(self):
        self.answers: list = []
        self.model = CachingProvider(self.make_model)

    def run(self):
        lines: list = []
        interp = Interpreter(self.syms, out=lines.append, model=self.model, ask=ReplayAsker(self.answers),
                             user=self.user)
        try:
            interp.run(self.prog)
        except NeedInput as need:
            return lines, need, None
        except PulseError as e:
            text = e.diag.render(self.src, self.path, self.sources).replace(" error ", " runtime error ", 1)
            return lines, None, text
        return lines, None, None


def page_start(title: str, user: dict | None = None) -> list:
    return head(title, "Pulse app", user, signout=bool(user))


def render_login(title: str, error: str | None = None) -> str:
    out = page_start(title)
    out.append("<div class='row justify-content-center'><div class='col-sm-9 col-md-7'>"
               "<div class='card shadow-sm border-0'><div class='card-body p-4'>"
               "<h1 class='h4 mb-1'>Sign in</h1><p class='text-body-secondary small mb-4'>"
               "Use the name and PIN from your staff list.</p>")
    if error:
        out.append(f"<div class='alert alert-danger py-2' role='alert'>{esc(error)}</div>")
    out.append("<form method='post' action='/login'>"
               "<div class='mb-3'><label class='form-label' for='name'>Name</label>"
               "<input class='form-control form-control-lg' id='name' name='name' autocomplete='username' required></div>"
               "<div class='mb-4'><label class='form-label' for='pin'>PIN</label>"
               "<input class='form-control form-control-lg' id='pin' name='pin' type='password' inputmode='numeric' "
               "autocomplete='current-password' required></div>"
               "<button class='btn btn-primary btn-lg w-100'>Sign in</button></form>"
               "</div></div></div></div>")
    return "".join(out) + foot()


def _field(f: dict) -> str:
    name = esc(f["name"])
    badge = (" <span class='badge text-bg-danger-subtle text-danger-emphasis border border-danger-subtle'>"
             "private</span>") if f["confidential"] else ""
    opt = " <span class='text-body-secondary small fw-normal'>(optional)</span>" if f["optional"] else ""
    label = f"<label for='f_{name}' class='form-label fw-semibold'>{name}{badge}{opt}</label>"
    if f["kind"] == "bool":
        ctl = (f"<select class='form-select form-select-lg' id='f_{name}' name='f_{name}'>"
               "<option value=''>Choose...</option><option>yes</option><option>no</option></select>")
    else:
        mode = "decimal" if f["kind"] in ("quantity", "number") else "text"
        req = "" if f["optional"] else " required"
        ctl = (f"<input class='form-control form-control-lg' id='f_{name}' name='f_{name}' inputmode='{mode}' "
               f"autocomplete='off'{req}>")
        if f["unit"]:
            ctl = f"<div class='input-group input-group-lg'>{ctl}<span class='input-group-text unit'>{esc(f['unit'])}</span></div>"
    hint = ("<div class='form-text'>Kept confidential: never printed or sent without permission.</div>"
            if f["confidential"] else "")
    return f"<div class='mb-3'>{label}{ctl}{hint}</div>"


def render(title: str, lines: list, need, error, user: dict | None = None) -> str:
    out = page_start(title, user)
    if lines:
        out.append("<div class='card shadow-sm border-0 mb-4'><div class='card-header bg-body fw-semibold'>Output</div>"
                   "<div class='card-body'><pre class='output'>" + esc("\n".join(lines)) + "</pre></div></div>")
    if error:
        out.append("<div class='alert alert-danger shadow-sm' role='alert'><h2 class='h5 alert-heading'>Stopped by Pulse</h2>"
                   "<pre class='output mb-3'>" + esc(error) + "</pre>"
                   "<form method='post' action='/back' class='m-0'><button class='btn btn-outline-danger'>"
                   "Go back and change my last answer</button></form></div>")
    elif need is not None and need.kind == "form":
        spec = need.spec
        out.append(f"<div class='card shadow-sm border-0 mb-4'><div class='card-body p-4'>"
                   f"<h2 class='h5 mb-3'>New {esc(spec['class'])}</h2><form method='post' action='/answer'>"
                   "<input type='hidden' name='kind' value='form'>")
        out.extend(_field(f) for f in spec["fields"])
        out.append("<button class='btn btn-primary btn-lg w-100 mt-2'>Continue</button></form></div></div>")
    elif need is not None and need.kind in ("choose", "pick"):
        spec = need.spec
        out.append(f"<div class='card shadow-sm border-0 mb-4'><div class='card-body p-4'>"
                   f"<h2 class='h5 mb-3'>{esc(spec['question'])}</h2><form method='post' action='/answer'>"
                   f"<input type='hidden' name='kind' value='{need.kind}'><div class='list-group'>")
        for i, o in enumerate(spec["options"]):
            value = o if need.kind == "choose" else str(i)
            out.append(f"<button name='value' value='{esc(value)}' class='list-group-item list-group-item-action "
                       f"d-flex justify-content-between align-items-center'>{esc(o)}"
                       "<span class='text-body-secondary' aria-hidden='true'>&rsaquo;</span></button>")
        out.append("</div></form></div></div>")
    elif need is not None and need.kind == "confirm":
        spec = need.spec
        out.append(f"<div class='card shadow-sm border-warning mb-4'><div class='card-header text-bg-warning fw-semibold'>"
                   f"{esc(spec['role'])}: please review</div><div class='card-body p-4'>"
                   f"<dl class='row mb-3'><dt class='col-sm-3'>Proposed</dt><dd class='col-sm-9'>{esc(spec['value'])}</dd>"
                   f"<dt class='col-sm-3'>Reason</dt><dd class='col-sm-9 mb-0'>{esc(spec['trace'])}</dd></dl>"
                   "<form method='post' action='/answer'><input type='hidden' name='kind' value='confirm'>"
                   + ("" if spec.get("user") else
                      "<div class='mb-3'><label class='form-label fw-semibold' for='name'>Your name</label>"
                      "<input class='form-control form-control-lg' id='name' name='name' required></div>") +
                   "<div class='mb-3'><label class='form-label fw-semibold' for='note'>Note "
                   "<span class='text-body-secondary small fw-normal'>(needed if you reject)</span></label>"
                   "<textarea class='form-control' id='note' name='note' rows='2'></textarea></div>"
                   "<div class='d-flex gap-2'><button class='btn btn-success btn-lg flex-fill' name='decision' value='approve'>"
                   "Approve</button><button class='btn btn-danger btn-lg flex-fill' name='decision' value='reject'>"
                   "Reject</button></div></form></div></div>")
    else:
        out.append("<div class='alert alert-success shadow-sm' role='status'><h2 class='h5 alert-heading'>Finished</h2>"
                   "<p class='mb-0'>The program has run to the end. Anything it saved is now stored.</p></div>")
    out.append("<form method='post' action='/reset'><button class='btn btn-outline-secondary'>Start a new task</button></form>")
    return "".join(out) + foot()


def load_staff(path: str) -> dict:
    """name -> {"role", "pin" or "pin_sha256"} from a CSV with columns name, role, pin (or pin_sha256)."""
    import csv
    staff = {}
    with open(path, encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            row = {k.strip(): (v or "").strip() for k, v in row.items() if k}
            if row.get("name") and row.get("role"):
                staff[row["name"].lower()] = row
    return staff


def check_pin(entry: dict, pin: str) -> bool:
    import hashlib
    import hmac
    if entry.get("pin_sha256"):
        return hmac.compare_digest(hashlib.sha256(pin.encode()).hexdigest(), entry["pin_sha256"].lower())
    return bool(entry.get("pin")) and hmac.compare_digest(entry["pin"], pin)


def make_handler(new_session, title: str, staff: dict | None):
    import secrets
    sessions: dict = {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):       # keep the terminal quiet
            pass

        def session(self, create: bool = True):
            cookie = self.headers.get("Cookie") or ""
            for part in cookie.split(";"):
                k, _, v = part.strip().partition("=")
                if k == "pulse_session" and v in sessions:
                    return v, sessions[v]
            if not create:
                return None, None
            sid = secrets.token_urlsafe(24)
            sessions[sid] = new_session(None if staff is not None else {})
            return sid, sessions[sid]

        def send(self, code: int, body: str = "", location: str | None = None, sid: str | None = None):
            data = body.encode("utf-8")
            self.send_response(code)
            if location:
                self.send_header("Location", location)
            if sid:
                self.send_header("Set-Cookie", f"pulse_session={sid}; HttpOnly; SameSite=Strict; Path=/")
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", CSP)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            asset = static_file(self.path)
            if asset is not None:
                self.send_response(200)
                self.send_header("Content-Type", asset[1])
                self.send_header("Content-Length", str(len(asset[0])))
                self.send_header("Cache-Control", "max-age=86400")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(asset[0])
                return
            if self.path not in ("/", "/index.html"):
                return self.send(404, "not found")
            sid, session = self.session()
            if staff is not None and not session.user:
                return self.send(200, render_login(title), sid=sid)
            print("  page opened in the browser", flush=True)
            lines, need, error = session.run()
            self.send(200, render(title, lines, need, error, session.user or None), sid=sid)

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            form = {k: v[0] for k, v in parse_qs(self.rfile.read(length).decode("utf-8"), keep_blank_values=True).items()}
            sid, session = self.session()
            if self.path == "/login":
                entry = (staff or {}).get(form.get("name", "").strip().lower())
                if entry is None or not check_pin(entry, form.get("pin", "")):
                    return self.send(200, render_login(title, "Name or PIN not recognised."), sid=sid)
                session.user = {"name": entry["name"], "role": entry["role"], "department": entry.get("department", "")}
                session.reset()
            elif self.path == "/logout":
                sessions.pop(sid, None)
                return self.send(303, "", location="/")
            elif staff is not None and not session.user:
                return self.send(303, "", location="/", sid=sid)
            elif self.path == "/reset":
                session.reset()
            elif self.path == "/back":
                if session.answers:
                    session.answers.pop()
            elif self.path == "/answer":
                kind = form.get("kind")
                if kind == "form":
                    data = {k[2:]: v for k, v in form.items() if k.startswith("f_")}
                    session.answers.append({"kind": "form", "data": data})
                elif kind in ("choose", "pick"):
                    session.answers.append({"kind": kind, "data": form.get("value", "")})
                elif kind == "confirm":
                    session.answers.append({"kind": "confirm", "data": {
                        "approve": form.get("decision") == "approve",
                        "name": form.get("name", ""), "note": form.get("note", "")}})
            else:
                return self.send(404, "not found")
            self.send(303, "", location="/", sid=sid)

    return Handler


def serve(prog, syms, src, path, sources, make_model, host: str = "127.0.0.1", port: int = 8000,
          staff: dict | None = None) -> None:
    import os

    def new_session(user):
        return Session(prog, syms, src, path, sources, make_model, user or None)

    title = os.path.basename(path)
    server = HTTPServer((host, port), make_handler(new_session, title, staff))
    shown = "127.0.0.1" if host in ("127.0.0.1", "0.0.0.0", "") else host
    print(f"Pulse app running. Open  http://{shown}:{port}  in your browser.")
    print("Leave this running while you use the page. Press Ctrl+C here to stop it.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()
