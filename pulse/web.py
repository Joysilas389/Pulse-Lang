"""Shared look for the pages Pulse serves (`pulse app` and `pulse serve`): Bootstrap 5.

Bootstrap's files ship inside Pulse (pulse/static/), so the pages work offline (Termux, a ward
with no internet) and never load code from another site. Every page sends a Content Security
Policy that allows only its own files.
"""
from __future__ import annotations

import html
import os

STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
FILES = {
    "/static/bootstrap.min.css": ("bootstrap/bootstrap.min.css", "text/css; charset=utf-8"),
    "/static/bootstrap.bundle.min.js": ("bootstrap/bootstrap.bundle.min.js", "text/javascript; charset=utf-8"),
    "/static/pulse.css": ("pulse.css", "text/css; charset=utf-8"),
    "/static/pulse-api.js": ("pulse-api.js", "text/javascript; charset=utf-8"),
}
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
       "connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'self' http://127.0.0.1:* http://localhost:*")


def esc(x) -> str:
    return html.escape(str(x), quote=True)


def static_file(path: str):
    """(bytes, content type) for one of Pulse's page files, or None."""
    entry = FILES.get(path.split("?")[0])
    if entry is None:
        return None
    try:
        with open(os.path.join(STATIC, entry[0]), "rb") as fh:
            return fh.read(), entry[1]
    except OSError:
        return None


ICON = ("<svg width='22' height='22' viewBox='0 0 24 24' fill='none' stroke='currentColor' stroke-width='2.4' "
        "stroke-linecap='round' stroke-linejoin='round' aria-hidden='true'><path d='M3 12h4l2-6 4 12 2-6h6'/></svg>")


def head(title: str, subtitle: str = "", user: dict | None = None, signout: bool = False) -> list:
    """The top of a page: Bootstrap, the navigation bar, and an opening <main>."""
    who = ""
    if user:
        who = (f"<div class='d-flex align-items-center gap-2 ms-auto'>"
               f"<span class='navbar-text text-white small'>Signed in as <b>{esc(user['name'])}</b>"
               f" <span class='badge rounded-pill text-bg-light'>{esc(user['role'])}</span></span>"
               + ("<form method='post' action='/logout' class='m-0'><button class='btn btn-sm btn-outline-light'>"
                  "Sign out</button></form>" if signout else "") + "</div>")
    return [
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>",
        "<meta name='viewport' content='width=device-width, initial-scale=1'>",
        f"<title>{esc(title)}</title>",
        "<link rel='stylesheet' href='/static/bootstrap.min.css'><link rel='stylesheet' href='/static/pulse.css'>",
        "</head><body class='bg-body-tertiary d-flex flex-column min-vh-100'>",
        "<nav class='navbar navbar-dark bg-pulse shadow-sm'><div class='container-md'>",
        f"<span class='navbar-brand d-flex align-items-center gap-2 fw-semibold'>{ICON}<span>{esc(title)}</span>"
        + (f"<small class='fw-normal opacity-75 d-none d-sm-inline'>{esc(subtitle)}</small>" if subtitle else "")
        + "</span>",
        who, "</div></nav>",
        "<main class='container-md py-4 flex-grow-1'>",
    ]


def foot(extra_js: str = "") -> str:
    return ("</main><footer class='py-3 text-center small text-body-secondary border-top bg-body'>"
            "Made with Pulse: units, patient privacy and AI safety are checked before anything runs."
            "</footer><script src='/static/bootstrap.bundle.min.js'></script>"
            + (f"<script src='{extra_js}'></script>" if extra_js else "") + "</body></html>")
