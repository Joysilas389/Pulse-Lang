"""Build Argon in the browser (the GitHub Pages site) into a folder.

    python tools/build_web.py [--out _site] [--pyodide FOLDER]

The site is Argon's own page and scripts, web/shim.js and web/worker.js (which answer the page's
API calls inside the browser, in a background worker), a zip of Pulse itself (pulse/, docs/, registry/), and Pyodide, Python
compiled to WebAssembly. Pyodide comes from its official npm package at a pinned version and
is checked against the package's published SHA-512 before use; --pyodide uses an already
unpacked copy instead.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PYODIDE_VERSION = "0.27.7"
PYODIDE_SHA512 = "RUSVJlhQdfWfgO9hVHCiXoG+nVZQRS5D9FzgpLJ/VcgGBLSAKoPL8kTiOikxbHQm1kRISeWUBdulEgO26qpSRA=="
PYODIDE_FILES = ["pyodide.mjs", "pyodide.js", "pyodide.asm.js", "pyodide.asm.wasm", "python_stdlib.zip",
                 "pyodide-lock.json"]
SKIP_DIRS = {"__pycache__", ".pytest_cache"}


def fetch_pyodide(dest: str) -> None:
    """npm pack the pinned Pyodide, check its SHA-512, and unpack the files the site needs."""
    tmp = tempfile.mkdtemp(prefix="pyodide-")
    try:
        subprocess.run(["npm", "pack", f"pyodide@{PYODIDE_VERSION}", "--silent"], cwd=tmp, check=True,
                       shell=(os.name == "nt"))
        tgz = os.path.join(tmp, f"pyodide-{PYODIDE_VERSION}.tgz")
        with open(tgz, "rb") as fh:
            digest = base64.b64encode(hashlib.sha512(fh.read()).digest()).decode()
        if digest != PYODIDE_SHA512:
            sys.exit(f"build_web: pyodide-{PYODIDE_VERSION}.tgz does not match its published SHA-512; stopping")
        with tarfile.open(tgz) as tar:
            for name in PYODIDE_FILES:
                member = tar.getmember("package/" + name)
                src = tar.extractfile(member)
                if src is None:
                    continue
                with open(os.path.join(dest, name), "wb") as out:
                    shutil.copyfileobj(src, out)
        with open(os.path.join(dest, "README.txt"), "w", encoding="utf-8") as fh:
            fh.write(f"Pyodide {PYODIDE_VERSION} (https://pyodide.org), Mozilla Public License 2.0.\n"
                     f"From the npm package pyodide@{PYODIDE_VERSION}, integrity sha512-{PYODIDE_SHA512}\n")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def bundle(path: str) -> int:
    """pulse/, docs/ and registry/ in one zip, unpacked inside the browser."""
    n = 0
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for top in ("pulse", "docs", "registry"):
            for folder, dirs, files in os.walk(os.path.join(ROOT, top)):
                dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
                for f in sorted(files):
                    if f.endswith((".pyc", ".db")):
                        continue
                    full = os.path.join(folder, f)
                    z.write(full, os.path.relpath(full, ROOT).replace(os.sep, "/"))
                    n += 1
    return n


def page(static_index: str) -> str:
    """Argon's index.html with the browser additions: the shim before Argon's scripts, the
    manifest and icons so it can be installed, and the loading screen's style."""
    html = static_index
    head = ('<link rel="manifest" href="manifest.json">\n<meta name="theme-color" content="#14b8a6">\n'
            '<link rel="apple-touch-icon" href="icon-192.png">\n<link rel="stylesheet" href="web.css">\n')
    html = html.replace("</head>", head + "</head>", 1)
    first = re.search(r'<script src="argon\.js"></script>', html)
    if not first:
        sys.exit("build_web: Argon's index.html has no argon.js script tag")
    html = html[:first.start()] + '<script src="shim.js"></script>\n' + html[first.start():]
    return html


def build(out: str, pyodide_dir: str | None = None) -> None:
    if os.path.isdir(out):
        shutil.rmtree(out)
    os.makedirs(os.path.join(out, "pyodide"))
    static = os.path.join(ROOT, "pulse", "argon", "static")
    for f in os.listdir(static):
        if f != "index.html":
            shutil.copy2(os.path.join(static, f), os.path.join(out, f))
    with open(os.path.join(static, "index.html"), encoding="utf-8") as fh:
        index = page(fh.read())
    with open(os.path.join(out, "index.html"), "w", encoding="utf-8") as fh:
        fh.write(index)
    web = os.path.join(ROOT, "web")
    for f in ("shim.js", "worker.js", "web.css"):
        shutil.copy2(os.path.join(web, f), os.path.join(out, f))
    stamp = time.strftime("%Y%m%d%H%M%S")
    with open(os.path.join(web, "sw.js"), encoding="utf-8") as fh:
        sw = fh.read().replace("argon-BUILD", f"argon-{stamp}")
    with open(os.path.join(out, "sw.js"), "w", encoding="utf-8") as fh:
        fh.write(sw)
    icons = os.path.join(ROOT, "pulse", "argon", "icons")
    shutil.copy2(os.path.join(icons, "argon.png"), os.path.join(out, "icon-192.png"))
    shutil.copy2(os.path.join(icons, "argon.png"), os.path.join(out, "icon-512.png"))
    shutil.copy2(os.path.join(icons, "argon.svg"), os.path.join(out, "icon.svg"))
    sys.path.insert(0, ROOT)
    from pulse import __version__
    with open(os.path.join(out, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump({"name": "Argon: the Pulse IDE", "short_name": "Argon", "start_url": "./", "scope": "./",
                   "display": "standalone", "background_color": "#0f1720", "theme_color": "#14b8a6",
                   "description": f"Write, check and run Pulse {__version__} in your browser",
                   "icons": [{"src": "icon-192.png", "sizes": "192x192", "type": "image/png"},
                             {"src": "icon-512.png", "sizes": "512x512", "type": "image/png"},
                             {"src": "icon.svg", "sizes": "any", "type": "image/svg+xml"}]}, fh, indent=1)
    n = bundle(os.path.join(out, "pulse-bundle.zip"))
    if pyodide_dir:
        for name in PYODIDE_FILES:
            src = os.path.join(pyodide_dir, name)
            if os.path.isfile(src):
                shutil.copy2(src, os.path.join(out, "pyodide", name))
    else:
        fetch_pyodide(os.path.join(out, "pyodide"))
    open(os.path.join(out, ".nojekyll"), "w").close()       # GitHub Pages: serve every file as it is
    print(f"Built Argon for the browser in {out}: Pulse {__version__} ({n} files), Pyodide {PYODIDE_VERSION}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Build Argon in the browser (the GitHub Pages site)")
    ap.add_argument("--out", default="_site")
    ap.add_argument("--pyodide", help="an unpacked Pyodide folder to use instead of downloading it")
    ns = ap.parse_args()
    build(os.path.abspath(ns.out), ns.pyodide)
