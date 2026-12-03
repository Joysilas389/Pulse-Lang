"""Live preview of a Pulse web app: `pulse app` (a page with forms) or `pulse serve` (a JSON API).

Argon starts the real server on a free port on this device, so what you (or the coding agent) see
is exactly what users will see. The agent's previews run in its private copy of the project with
the AI keys removed, so a preview never calls a paid model; `consult()` answers come from a mock
file when one is given.
"""
from __future__ import annotations

import html
import http.cookiejar
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

AI_KEYS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "OPENAI_API_KEY", "GEMINI_API_KEY", "OPENROUTER_API_KEY",
           "GROQ_API_KEY", "DEEPSEEK_API_KEY", "MISTRAL_API_KEY", "TOGETHER_API_KEY", "PULSE_AGENT_API_KEY")


class PreviewError(Exception):
    pass


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Preview:
    """One running `pulse app` / `pulse serve` process."""

    def __init__(self, root: str, rel: str, mode: str, env: dict, mock: str | None = None, timeout: float = 45):
        if mode not in ("app", "api"):
            raise PreviewError("mode is 'app' (a web page) or 'api' (api functions)")
        full = os.path.join(root, *rel.split("/"))
        if not os.path.isfile(full) or not rel.endswith(".pulse"):
            raise PreviewError(f"{rel} is not a .pulse file of the project")
        self.rel, self.mode, self.port = rel, mode, free_port()
        self.root_dir = os.path.dirname(full)
        args = [sys.executable, "-m", "pulse", "app" if mode == "app" else "serve", full, "--port", str(self.port)]
        if mock:
            args += ["--mock", mock]
        staff = os.path.join(os.path.dirname(full), "staff.csv")
        if os.path.isfile(staff):   # the usual place for the staff list: staff-only pages and functions work
            args += ["--staff", staff]
        self.log = tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace")   # never fills up a pipe
        self.proc = subprocess.Popen(args, cwd=os.path.dirname(full), env=env, stdin=subprocess.DEVNULL,
                                     stdout=self.log, stderr=subprocess.STDOUT)
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar), _NoRedirect())
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.proc.poll() is not None:
                out = self.output().strip()
                raise PreviewError(out[-3000:] or f"the server stopped (exit code {self.proc.returncode})")
            try:
                with socket.create_connection(("127.0.0.1", self.port), timeout=0.3):
                    return
            except OSError:
                time.sleep(0.15)
        log = self.output().strip()
        self.stop()
        raise PreviewError(f"the server did not start within {timeout:.0f} seconds" + (f":\n{log[-1500:]}" if log else ""))

    @property
    def url(self) -> str:
        if self.mode == "api" and os.path.isfile(os.path.join(self.root_dir, "web", "index.html")):
            return f"http://127.0.0.1:{self.port}/"          # the program has its own pages
        return f"http://127.0.0.1:{self.port}/" + ("api" if self.mode == "api" else "")

    def output(self) -> str:
        try:
            self.log.seek(0)
            return self.log.read()[-20000:]
        except (OSError, ValueError):
            return ""

    def alive(self) -> bool:
        return self.proc.poll() is None

    def stop(self) -> None:
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        try:
            self.log.close()
        except OSError:
            pass

    # ---- requests ---------------------------------------------------------------------------
    def request(self, method: str, path: str, form: dict | None = None, body: dict | None = None,
                headers: dict | None = None) -> tuple:
        data, h = None, dict(headers or {})
        if form is not None:
            data = urllib.parse.urlencode(form).encode()
            h["Content-Type"] = "application/x-www-form-urlencoded"
        elif body is not None:
            data = json.dumps(body).encode()
            h["Content-Type"] = "application/json"
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, headers=h, method=method)
        for _ in range(3):                      # follow the app's 303 redirects back to the page
            try:
                with self.opener.open(req, timeout=20) as r:
                    return r.status, r.read().decode("utf-8", "replace")
            except urllib.error.HTTPError as e:
                if e.code in (301, 302, 303) and e.headers.get("Location"):
                    req = urllib.request.Request(f"http://127.0.0.1:{self.port}{e.headers['Location']}", method="GET")
                    continue
                return e.code, e.read().decode("utf-8", "replace")
            except (urllib.error.URLError, OSError) as e:
                raise PreviewError(f"the server did not answer: {getattr(e, 'reason', e)}")
        raise PreviewError("too many redirects")

    def api_list(self) -> list:
        code, text = self.request("GET", "/api")
        try:
            data = json.loads(text)
        except ValueError:
            raise PreviewError(f"GET /api answered HTTP {code}: {text[:300]}")
        return data.get("pulse_api", data) if isinstance(data, dict) else data

    def call(self, function: str, args: dict, user: str = "", pin: str = "") -> tuple:
        h = {"X-Pulse-User": user, "X-Pulse-Pin": pin} if user else {}
        return self.request("POST", "/api/" + urllib.parse.quote(function), body=args or {}, headers=h)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


# ---- reading the app's page as text -----------------------------------------------------------
class _PageText(HTMLParser):
    BLOCK = {"p", "div", "h1", "h2", "h3", "pre", "label", "form", "br", "li", "tr"}

    def __init__(self):
        super().__init__()
        self.out: list = []
        self.kind = None
        self.fields: list = []
        self.buttons: list = []
        self.skip = 0
        self._button = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("style", "script", "title"):
            self.skip += 1
        if tag in self.BLOCK:
            self.out.append("\n")
        if tag == "input" and a.get("type") == "hidden" and a.get("name") == "kind":
            self.kind = a.get("value")
        elif tag in ("input", "select", "textarea") and a.get("name") and a.get("type") != "hidden":
            self.fields.append(a["name"])
            self.out.append(f"[{a['name']}]")
        elif tag == "button":
            self._button = {"name": a.get("name"), "value": a.get("value"), "text": ""}

    def handle_endtag(self, tag):
        if tag in ("style", "script", "title"):
            self.skip -= 1
        if tag == "button" and self._button is not None:
            self.buttons.append(self._button)
            self.out.append(f" <button: {self._button['text'].strip()}> ")
            self._button = None
        if tag in self.BLOCK:
            self.out.append("\n")

    def handle_data(self, data):
        if self.skip:
            return
        if self._button is not None:
            self._button["text"] += data
            return
        self.out.append(data)


def read_page(page: str) -> dict:
    p = _PageText()
    p.feed(page)
    text = "".join(p.out)
    lines = [ln.strip() for ln in html.unescape(text).splitlines()]
    text = "\n".join(ln for ln in lines if ln)
    return {"text": text, "kind": p.kind, "fields": p.fields, "buttons": p.buttons}


def agent_env(env: dict) -> dict:
    """The environment for the agent's previews: no AI keys, so nothing paid is ever called."""
    env = dict(env)
    for k in AI_KEYS:
        env.pop(k, None)
    return env


def walk_app(pv: Preview, answers: list) -> str:
    """Open the app's page, give it each answer in turn, and report every page as text."""
    out = []
    code, page = pv.request("GET", "/")
    view = read_page(page)
    out.append(f"--- page (HTTP {code})\n{view['text']}")
    for i, ans in enumerate(answers or []):
        kind = view["kind"]
        if kind == "form":
            if not isinstance(ans, dict):
                out.append(f"answer {i + 1}: the page asks for a form; give an object of field: value")
                break
            form = {"kind": "form", **{"f_" + str(k).removeprefix("f_"): str(v) for k, v in ans.items()}}
        elif kind in ("choose", "pick"):
            value = ans.get("value") if isinstance(ans, dict) else ans
            if kind == "pick" and not str(value).isdigit():
                opts = [b["text"].strip() for b in view["buttons"] if b.get("name") == "value"]
                value = str(opts.index(value)) if value in opts else value
            form = {"kind": kind, "value": str(value)}
        elif kind == "confirm":
            a = ans if isinstance(ans, dict) else {"approve": bool(ans)}
            form = {"kind": "confirm", "decision": "approve" if a.get("approve", True) else "reject",
                    "name": a.get("name", "Preview"), "note": a.get("note", "")}
        else:
            out.append(f"answer {i + 1} was not used: the page asks nothing more")
            break
        code, page = pv.request("POST", "/answer", form=form)
        view = read_page(page)
        out.append(f"--- after answer {i + 1} (HTTP {code})\n{view['text']}")
    return "\n".join(out)


def walk_api(pv: Preview, calls: list) -> str:
    out = []
    try:
        listing = pv.api_list()
        out.append("api functions: " + json.dumps(listing)[:3000])
    except PreviewError as e:
        out.append(str(e))
    for c in calls or []:
        if not isinstance(c, dict) or not c.get("function"):
            out.append('each call needs {"function": NAME, "args": {...}}')
            continue
        code, text = pv.call(str(c["function"]), c.get("args") or {}, c.get("user", ""), c.get("pin", ""))
        out.append(f"POST /api/{c['function']} {json.dumps(c.get('args') or {})} -> HTTP {code}\n{text[:4000]}")
    return "\n".join(out)
