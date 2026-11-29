"""Argon as an app: a shortcut on the desktop / in the app menu that opens Argon in its own window.

    pulse argon --install [FOLDER]    add Argon to the Start menu and desktop (Windows), to
                                      Applications (macOS), to the app menu and desktop (Linux),
                                      or to the Termux:Widget list (Android)
    pulse argon --uninstall           take those shortcuts away again
    pulse argon --app [FOLDER]        what the shortcut runs: reuse the Argon already open for
                                      FOLDER, or start one with no terminal window and stop it a
                                      few minutes after its window is closed

FOLDER defaults to "Pulse Projects" in your home folder. Nothing here needs administrator
rights; everything goes into your own user folders.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import platform
import shlex
import shutil
import struct
import subprocess
import sys
import urllib.request
import webbrowser

ICONS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons")
NAME = "Argon"
COMMENT = "Argon, the Pulse IDE"
WELCOME = '''// Welcome to Argon. Press Run (or F5) to run this program.
kg weight = 16 kg;
print("Paracetamol dose: {weight * 15 mg/kg}");
'''


# ---- where things live ---------------------------------------------------------------------
def home() -> str:
    return os.path.expanduser("~")


def state_dir() -> str:
    return os.environ.get("PULSE_HOME") or os.path.join(home(), ".pulse")


def default_folder() -> str:
    return os.path.join(home(), "Pulse Projects")


def system() -> str:
    """Windows, Darwin (macOS), Linux, or Termux (Android)."""
    if "com.termux" in os.environ.get("PREFIX", ""):
        return "Termux"
    return platform.system()


def prepare_folder(folder: str) -> str:
    """Make the projects folder, with a first program in it the first time."""
    folder = os.path.abspath(os.path.expanduser(folder))
    if not os.path.isdir(folder):
        os.makedirs(folder)
        with open(os.path.join(folder, "welcome.pulse"), "w", encoding="utf-8") as fh:
            fh.write(WELCOME)
    return folder


# ---- one Argon per folder --------------------------------------------------------------------
def state_path(root: str) -> str:
    key = hashlib.sha256(os.path.normcase(os.path.realpath(os.path.abspath(root))).encode("utf-8")).hexdigest()[:16]
    return os.path.join(state_dir(), f"argon-{key}.json")


def write_state(root: str, port: int, token: str) -> None:
    """Remember the running Argon (port and token) so the shortcut can reopen it. Readable only by you."""
    os.makedirs(state_dir(), exist_ok=True)
    path = state_path(root)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump({"root": os.path.abspath(root), "port": port, "token": token, "pid": os.getpid()}, fh)


def clear_state(root: str, token: str | None = None) -> None:
    path = state_path(root)
    try:
        if token is not None:
            with open(path, encoding="utf-8") as fh:
                if json.load(fh).get("token") != token:
                    return                      # another Argon for this folder owns it now
        os.remove(path)
    except (OSError, ValueError):
        pass


def same_folder(a: str, b: str) -> bool:
    """True for two spellings of one folder (macOS /var vs /private/var, Windows short names)."""
    def norm(p):
        return os.path.normcase(os.path.realpath(os.path.abspath(p)))
    return bool(a) and norm(a) == norm(b)


def find_running(root: str) -> str | None:
    """The address of the Argon already open for this folder, or None."""
    try:
        with open(state_path(root), encoding="utf-8") as fh:
            st = json.load(fh)
        req = urllib.request.Request(f"http://127.0.0.1:{int(st['port'])}/api/info",
                                     headers={"X-Argon-Token": st["token"]})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # never via a proxy
        with opener.open(req, timeout=3) as r:
            info = json.loads(r.read())
        if not same_folder(info.get("root", ""), root):
            return None
        return f"http://127.0.0.1:{int(st['port'])}/#token={st['token']}"
    except (OSError, ValueError, KeyError, TypeError):
        return None


# ---- opening a window ------------------------------------------------------------------------
def app_browser() -> str | None:
    """A Chromium-based browser that can show Argon as an app window (no tabs or address bar)."""
    sysname = system()
    if sysname == "Windows":
        roots = [os.environ.get(k, "") for k in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
        rels = [r"Google\Chrome\Application\chrome.exe", r"Microsoft\Edge\Application\msedge.exe",
                r"BraveSoftware\Brave-Browser\Application\brave.exe", r"Chromium\Application\chrome.exe"]
        for r in roots:
            for rel in rels:
                p = os.path.join(r, rel)
                if r and os.path.isfile(p):
                    return p
        return None
    if sysname == "Darwin":
        for p in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                  "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                  "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
                  "/Applications/Chromium.app/Contents/MacOS/Chromium"):
            if os.path.isfile(p):
                return p
        return None
    if sysname == "Linux":
        for name in ("google-chrome", "google-chrome-stable", "microsoft-edge", "chromium", "chromium-browser",
                     "brave-browser"):
            p = shutil.which(name)
            if p:
                return p
    return None


def open_window(url: str) -> str:
    """Open Argon: as an app window where a Chromium browser is installed, else in the default browser."""
    quiet = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "stdin": subprocess.DEVNULL}
    try:
        if system() == "Termux" and shutil.which("termux-open-url"):
            subprocess.Popen(["termux-open-url", url], **quiet)
            return "termux"
        exe = app_browser()
        if exe:
            subprocess.Popen([exe, f"--app={url}", "--new-window"], **quiet)
            return "app"
        webbrowser.open(url)
        return "browser"
    except Exception:  # noqa: BLE001  (no browser at all: the address is printed instead)
        return "none"


# ---- shortcuts -------------------------------------------------------------------------------
def python_for_shortcut(windowless: bool) -> str:
    """The Python that runs Pulse. On Windows, pythonw.exe so no black console window appears."""
    exe = sys.executable
    if windowless and os.name == "nt":
        w = os.path.join(os.path.dirname(exe), "pythonw.exe")
        if os.path.isfile(w):
            return w
    return exe


def launch_script() -> str:
    """A small Python file the shortcut runs. It finds this copy of Pulse even when Pulse was set
    up with install.sh (no pip), where `python -m pulse` alone would not find it."""
    os.makedirs(state_dir(), exist_ok=True)
    path = os.path.join(state_dir(), "argon-launch.py")
    parent = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("# Starts Argon for its desktop shortcut (made by: pulse argon --install).\n"
                 "import sys\n"
                 f"sys.path.insert(0, {parent!r})\n"
                 "from pulse.argon.server import cli\n"
                 "sys.exit(cli(sys.argv[1:]))\n")
    return path


def launch_args(folder: str) -> list:
    return [launch_script(), "--app", folder]


def icns(png: bytes) -> bytes:
    """A macOS icon file holding one 256x256 PNG."""
    entry = b"ic08" + struct.pack(">I", len(png) + 8) + png
    return b"icns" + struct.pack(">I", len(entry) + 8) + entry


def desktop_escape(arg: str) -> str:
    """Quote one argument for the Exec line of a .desktop file."""
    out = arg.replace("\\", "\\\\").replace('"', '\\"').replace("`", "\\`").replace("$", "\\$")
    return '"' + out.replace("%", "%%") + '"'


def linux_desktop_dirs() -> tuple:
    data = os.environ.get("XDG_DATA_HOME") or os.path.join(home(), ".local", "share")
    desk = os.path.join(home(), "Desktop")
    try:
        r = subprocess.run(["xdg-user-dir", "DESKTOP"], capture_output=True, text=True, timeout=5)
        if r.returncode == 0 and r.stdout.strip() and r.stdout.strip() != home():
            desk = r.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return os.path.join(data, "applications"), desk


def windows_script() -> str:
    """PowerShell that makes Argon.lnk on the desktop and in the Start menu. Values come from
    environment variables, so no quoting of paths is needed."""
    return (
        "$ErrorActionPreference = 'Stop'\n"
        "$sh = New-Object -ComObject WScript.Shell\n"
        "$menu = [Environment]::GetFolderPath('Programs')\n"
        "if (-not $menu) { $menu = Join-Path $env:APPDATA 'Microsoft\\Windows\\Start Menu\\Programs' }\n"
        "$places = @([Environment]::GetFolderPath('Desktop'), $menu)\n"
        "foreach ($dir in $places) {\n"
        "  if (-not $dir) { continue }\n"
        "  if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Force $dir | Out-Null }\n"
        "  $lnk = $sh.CreateShortcut((Join-Path $dir 'Argon.lnk'))\n"
        "  $lnk.TargetPath = $env:ARGON_TARGET\n"
        "  $lnk.Arguments = $env:ARGON_ARGS\n"
        "  $lnk.WorkingDirectory = $env:ARGON_DIR\n"
        "  $lnk.IconLocation = $env:ARGON_ICON\n"
        "  $lnk.Description = 'Argon, the Pulse IDE'\n"
        "  $lnk.Save()\n"
        "  Write-Output (Join-Path $dir 'Argon.lnk')\n"
        "}\n")


def _windows_args(args: list) -> str:
    return subprocess.list2cmdline(args)


def install(folder: str | None = None, sysname: str | None = None, out=print) -> list:
    """Add the Argon shortcuts for this system. Returns the files made."""
    sysname = sysname or system()
    folder = prepare_folder(folder or default_folder())
    made = []
    if sysname == "Windows":
        target = python_for_shortcut(windowless=True)
        env = dict(os.environ, ARGON_TARGET=target, ARGON_ARGS=_windows_args(launch_args(folder)),
                   ARGON_DIR=folder, ARGON_ICON=os.path.join(ICONS, "argon.ico"))
        ps = shutil.which("powershell") or shutil.which("pwsh")
        if not ps:
            raise OSError("PowerShell was not found, so the shortcut could not be made")
        encoded = base64.b64encode(windows_script().encode("utf-16-le")).decode("ascii")
        r = subprocess.run([ps, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                            "-EncodedCommand", encoded], capture_output=True, text=True, env=env, timeout=120)
        made = [line.strip() for line in r.stdout.splitlines() if line.strip().endswith(".lnk")]
        if r.returncode != 0 or not made:
            raise OSError("making the shortcut failed: " + (r.stderr.strip() or r.stdout.strip() or "no output")[-500:])
    elif sysname == "Darwin":
        app = os.path.join(home(), "Applications", "Argon.app")
        contents = os.path.join(app, "Contents")
        os.makedirs(os.path.join(contents, "MacOS"), exist_ok=True)
        os.makedirs(os.path.join(contents, "Resources"), exist_ok=True)
        with open(os.path.join(ICONS, "argon.png"), "rb") as fh:
            png = fh.read()
        with open(os.path.join(contents, "Resources", "argon.icns"), "wb") as fh:
            fh.write(icns(png))
        with open(os.path.join(contents, "Info.plist"), "w", encoding="utf-8") as fh:
            fh.write(MAC_PLIST)
        script = os.path.join(contents, "MacOS", "Argon")
        cmd = " ".join(shlex.quote(a) for a in [python_for_shortcut(False), *launch_args(folder)])
        with open(script, "w", encoding="utf-8") as fh:
            fh.write(f"#!/bin/sh\n# Argon, the Pulse IDE (made by: pulse argon --install)\nexec {cmd} >/dev/null 2>&1\n")
        os.chmod(script, 0o755)
        made = [app]
    elif sysname == "Termux":
        sc = os.path.join(home(), ".shortcuts")
        os.makedirs(sc, exist_ok=True)
        path = os.path.join(sc, "Argon")
        cmd = " ".join(shlex.quote(a) for a in [python_for_shortcut(False), *launch_args(folder)])
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(f"#!/data/data/com.termux/files/usr/bin/sh\n# Argon, the Pulse IDE (Termux:Widget)\nexec {cmd}\n")
        os.chmod(path, 0o700)
        made = [path]
    else:                                   # Linux and other freedesktop systems
        apps, desk = linux_desktop_dirs()
        os.makedirs(apps, exist_ok=True)
        exec_line = " ".join(desktop_escape(a) for a in [python_for_shortcut(False), *launch_args(folder)])
        text = (f"[Desktop Entry]\nType=Application\nName={NAME}\nComment={COMMENT}\nExec={exec_line}\n"
                f"Icon={os.path.join(ICONS, 'argon.png')}\nTerminal=false\nCategories=Development;IDE;\n"
                "StartupNotify=true\n")
        for d in (apps, desk if os.path.isdir(desk) else None):
            if not d:
                continue
            p = os.path.join(d, "pulse-argon.desktop")
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(text)
            os.chmod(p, 0o755)
            made.append(p)
    for p in made:
        out(f"  made {p}")
    return made


def uninstall(sysname: str | None = None, out=print) -> list:
    """Remove the shortcuts install() made (your projects folder is left alone)."""
    sysname = sysname or system()
    gone = []
    if sysname == "Windows":
        ps = shutil.which("powershell") or shutil.which("pwsh")
        if ps:
            r = subprocess.run([ps, "-NoProfile", "-NonInteractive", "-Command",
                                "foreach ($d in @([Environment]::GetFolderPath('Desktop'), "
                                "[Environment]::GetFolderPath('Programs'), (Join-Path $env:APPDATA 'Microsoft\\Windows\\Start Menu\\Programs'))) "
                                "{ if (-not $d) { continue }; $p = Join-Path $d 'Argon.lnk'; "
                                "if (Test-Path $p) { Remove-Item $p; Write-Output $p } }"],
                               capture_output=True, text=True, timeout=60)
            gone = [line.strip() for line in r.stdout.splitlines() if line.strip()]
    elif sysname == "Darwin":
        app = os.path.join(home(), "Applications", "Argon.app")
        if os.path.isdir(app):
            shutil.rmtree(app)
            gone.append(app)
    elif sysname == "Termux":
        p = os.path.join(home(), ".shortcuts", "Argon")
        if os.path.isfile(p):
            os.remove(p)
            gone.append(p)
    else:
        apps, desk = linux_desktop_dirs()
        for d in (apps, desk):
            p = os.path.join(d, "pulse-argon.desktop")
            if os.path.isfile(p):
                os.remove(p)
                gone.append(p)
    for p in gone:
        out(f"  removed {p}")
    return gone


MAC_PLIST = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>Argon</string>
  <key>CFBundleDisplayName</key><string>Argon</string>
  <key>CFBundleIdentifier</key><string>dev.pulse-lang.argon</string>
  <key>CFBundleExecutable</key><string>Argon</string>
  <key>CFBundleIconFile</key><string>argon.icns</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>LSMinimumSystemVersion</key><string>10.13</string>
</dict>
</plist>
"""
