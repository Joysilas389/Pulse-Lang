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

import html
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs

from .errors import PulseError
from .interpreter import Interpreter, NeedInput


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


CSS = """
body{font-family:system-ui,sans-serif;max-width:640px;margin:0 auto;padding:16px;background:#f6f7f9;color:#1d2330}
h1{font-size:1.25rem;margin:0 0 12px} h2{font-size:1.05rem;margin:0 0 10px}
.card{background:#fff;border:1px solid #dde1e7;border-radius:10px;padding:14px;margin-bottom:14px}
pre{white-space:pre-wrap;word-break:break-word;margin:0;font-size:.85rem}
label{display:block;margin:10px 0 4px;font-weight:600}
input,select,textarea{width:100%;box-sizing:border-box;padding:10px;font-size:1rem;border:1px solid #c4cad3;border-radius:8px}
.row{display:flex;gap:8px;align-items:center} .row input{flex:1} .unit{color:#5b6472;min-width:3em}
button{padding:11px 16px;font-size:1rem;border-radius:8px;border:0;background:#2456c7;color:#fff;margin-top:12px}
button.secondary{background:#e4e8ee;color:#1d2330} button.reject{background:#b3261e}
.private{font-size:.75rem;background:#fde7e4;color:#8a1c12;padding:2px 6px;border-radius:6px;margin-left:6px}
.error{border-color:#e6a19b;background:#fff5f4} .muted{color:#5b6472;font-size:.85rem}
"""


def esc(x) -> str:
    return html.escape(str(x), quote=True)


def page_start(title: str, user: dict | None = None) -> list:
    out = [f"<!DOCTYPE html><html><head><meta charset='utf-8'>"
           f"<meta name='viewport' content='width=device-width, initial-scale=1'>"
           f"<title>{esc(title)}</title><style>{CSS}</style></head><body>",
           f"<h1>Pulse app: {esc(title)}</h1>"]
    if user:
        out.append(f"<p class='muted'>Signed in as <b>{esc(user['name'])}</b> ({esc(user['role'])}) "
                   "<form method='post' action='/logout' style='display:inline'>"
                   "<button class='secondary' style='margin:0 0 0 8px;padding:4px 10px'>Sign out</button></form></p>")
    return out


def render_login(title: str, error: str | None = None) -> str:
    out = page_start(title)
    out.append("<div class='card'><h2>Sign in</h2>")
    if error:
        out.append(f"<p class='muted' style='color:#b3261e'>{esc(error)}</p>")
    out.append("<form method='post' action='/login'><label for='name'>Name</label><input id='name' name='name' required>"
               "<label for='pin'>PIN</label><input id='pin' name='pin' type='password' inputmode='numeric' required>"
               "<button>Sign in</button></form></div></body></html>")
    return "".join(out)


def render(title: str, lines: list, need, error, user: dict | None = None) -> str:
    out = page_start(title, user)
    if lines:
        out.append("<div class='card'><h2>Output</h2><pre>" + esc("\n".join(lines)) + "</pre></div>")
    if error:
        out.append("<div class='card error'><h2>Stopped by Pulse</h2><pre>" + esc(error) + "</pre>"
                   "<form method='post' action='/back'><button class='secondary'>Go back and change my last answer</button></form></div>")
    elif need is not None and need.kind == "form":
        spec = need.spec
        out.append(f"<div class='card'><h2>New {esc(spec['class'])}</h2><form method='post' action='/answer'>"
                   "<input type='hidden' name='kind' value='form'>")
        for f in spec["fields"]:
            badge = "<span class='private'>private</span>" if f["confidential"] else ""
            opt = " <span class='muted'>(optional)</span>" if f["optional"] else ""
            out.append(f"<label for='f_{esc(f['name'])}'>{esc(f['name'])}{badge}{opt}</label>")
            if f["kind"] == "bool":
                out.append(f"<select id='f_{esc(f['name'])}' name='f_{esc(f['name'])}'>"
                           "<option value=''></option><option>yes</option><option>no</option></select>")
            else:
                mode = "decimal" if f["kind"] in ("quantity", "number") else "text"
                req = "" if f["optional"] else " required"
                out.append(f"<div class='row'><input id='f_{esc(f['name'])}' name='f_{esc(f['name'])}' "
                           f"inputmode='{mode}'{req}><span class='unit'>{esc(f['unit'])}</span></div>")
        out.append("<button>Continue</button></form></div>")
    elif need is not None and need.kind in ("choose", "pick"):
        spec = need.spec
        out.append(f"<div class='card'><h2>{esc(spec['question'])}</h2><form method='post' action='/answer'>"
                   f"<input type='hidden' name='kind' value='{need.kind}'>")
        for i, o in enumerate(spec["options"]):
            value = o if need.kind == "choose" else str(i)
            out.append(f"<button name='value' value='{esc(value)}' style='display:block;width:100%;text-align:left'>"
                       f"{esc(o)}</button>")
        out.append("</form></div>")
    elif need is not None and need.kind == "confirm":
        spec = need.spec
        out.append(f"<div class='card'><h2>{esc(spec['role'])}: please review</h2>"
                   f"<p><b>Proposed:</b> {esc(spec['value'])}</p><p><b>Reason:</b> {esc(spec['trace'])}</p>"
                   "<form method='post' action='/answer'><input type='hidden' name='kind' value='confirm'>"
                   + ("" if spec.get("user") else "<label for='name'>Your name</label><input id='name' name='name' required>") +
                   "<label for='note'>Note (needed if you reject)</label><textarea id='note' name='note' rows='2'></textarea>"
                   "<div class='row'><button name='decision' value='approve'>Approve</button>"
                   "<button class='reject' name='decision' value='reject'>Reject</button></div></form></div>")
    else:
        out.append("<div class='card'><h2>Finished</h2><p class='muted'>The program has run to the end. "
                   "Anything it saved is now stored.</p></div>")
    out.append("<form method='post' action='/reset'><button class='secondary'>Start a new task</button></form>")
    out.append("</body></html>")
    return "".join(out)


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
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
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
