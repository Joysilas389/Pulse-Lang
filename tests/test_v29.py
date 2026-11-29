"""v2.9: Argon as an app. Shortcuts on Windows, macOS, Linux and Termux; an app-mode Argon that is
reused when opened again and stops by itself after its window is closed."""
import json
import os
import shutil
import stat
import struct
import sys
import tempfile
import threading
import time
import unittest
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pulse.argon import launcher, server  # noqa: E402


class Home(unittest.TestCase):
    """Every test gets its own home folder, so nothing touches the real one."""

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="pulse-v29-")
        self.saved = {k: os.environ.get(k) for k in ("HOME", "USERPROFILE", "PULSE_HOME", "XDG_DATA_HOME")}
        os.environ["HOME"] = os.environ["USERPROFILE"] = self.home
        os.environ["PULSE_HOME"] = os.path.join(self.home, ".pulse")
        os.environ.pop("XDG_DATA_HOME", None)

    def tearDown(self):
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.home, ignore_errors=True)


class TestShortcuts(Home):
    def folder(self):
        return os.path.join(self.home, "My Pulse")

    def test_linux_app_menu_entry(self):
        made = launcher.install(self.folder(), sysname="Linux", out=lambda *_: None)
        entry = os.path.join(self.home, ".local", "share", "applications", "pulse-argon.desktop")
        self.assertIn(entry, made)
        with open(entry, encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("Name=Argon", text)
        self.assertIn("Terminal=false", text)
        self.assertIn('"--app" ' + launcher.desktop_escape(self.folder()), text)
        self.assertIn(os.path.join("icons", "argon.png"), text)
        self.assertTrue(os.path.isfile(os.path.join(self.folder(), "welcome.pulse")))
        self.assertEqual(launcher.uninstall(sysname="Linux", out=lambda *_: None), [entry])
        self.assertFalse(os.path.exists(entry))
        self.assertTrue(os.path.isdir(self.folder()))           # projects are never removed

    def test_desktop_quoting(self):
        self.assertEqual(launcher.desktop_escape('a "b" $c `d` 100%'), '"a \\"b\\" \\$c \\`d\\` 100%%"')

    def test_macos_app_bundle(self):
        made = launcher.install(self.folder(), sysname="Darwin", out=lambda *_: None)
        app = os.path.join(self.home, "Applications", "Argon.app")
        self.assertEqual(made, [app])
        with open(os.path.join(app, "Contents", "Info.plist"), encoding="utf-8") as fh:
            plist = fh.read()
        self.assertIn("<string>Argon</string>", plist)
        self.assertIn("argon.icns", plist)
        with open(os.path.join(app, "Contents", "Resources", "argon.icns"), "rb") as fh:
            data = fh.read()
        self.assertEqual(data[:4], b"icns")
        self.assertEqual(struct.unpack(">I", data[4:8])[0], len(data))
        self.assertEqual(data[8:12], b"ic08")
        script = os.path.join(app, "Contents", "MacOS", "Argon")
        with open(script, encoding="utf-8") as fh:
            body = fh.read()
        self.assertTrue(body.startswith("#!/bin/sh"))
        self.assertIn("--app", body)
        self.assertIn("'" + self.folder() + "'", body)          # the space in the folder is quoted
        if os.name != "nt":
            self.assertTrue(os.stat(script).st_mode & stat.S_IXUSR)
        launcher.uninstall(sysname="Darwin", out=lambda *_: None)
        self.assertFalse(os.path.exists(app))

    def test_termux_widget_shortcut(self):
        made = launcher.install(self.folder(), sysname="Termux", out=lambda *_: None)
        path = os.path.join(self.home, ".shortcuts", "Argon")
        self.assertEqual(made, [path])
        with open(path, encoding="utf-8") as fh:
            self.assertIn("--app", fh.read())
        launcher.uninstall(sysname="Termux", out=lambda *_: None)
        self.assertFalse(os.path.exists(path))

    def test_launch_script_finds_this_pulse(self):
        script = launcher.launch_script()
        with open(script, encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn(repr(ROOT), text)
        self.assertIn("from pulse.argon.server import cli", text)

    def test_windows_script_uses_environment_values(self):
        ps = launcher.windows_script()
        self.assertIn("CreateShortcut", ps)
        for var in ("$env:ARGON_TARGET", "$env:ARGON_ARGS", "$env:ARGON_DIR", "$env:ARGON_ICON"):
            self.assertIn(var, ps)
        self.assertIn("GetFolderPath('Desktop')", ps)
        self.assertIn("GetFolderPath('Programs')", ps)

    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_windows_shortcuts_really_made(self):
        made = launcher.install(self.folder(), sysname="Windows", out=lambda *_: None)
        try:
            self.assertTrue(made)
            for p in made:
                self.assertTrue(p.endswith("Argon.lnk") and os.path.isfile(p), p)
        finally:
            launcher.uninstall(sysname="Windows", out=lambda *_: None)
        for p in made:
            self.assertFalse(os.path.exists(p))

    def test_icons_ship(self):
        for n in ("argon.png", "argon.ico", "argon.svg"):
            self.assertTrue(os.path.isfile(os.path.join(launcher.ICONS, n)), n)
        with open(os.path.join(ROOT, "pyproject.toml"), encoding="utf-8") as fh:
            self.assertIn('"icons/*"', fh.read())


class TestAppMode(Home):
    def test_reused_then_stops_when_window_closed(self):
        folder = os.path.join(self.home, "proj")
        opened = []
        real_open, real_idle = launcher.open_window, server.IDLE_STOP
        launcher.open_window = lambda url: opened.append(url) or "test"
        server.IDLE_STOP = 8
        try:
            t = threading.Thread(target=server.main, args=(folder, 7790, True, True), daemon=True)
            t.start()
            url = None
            for _ in range(300):                 # slow CI machines take a while to start a server
                url = launcher.find_running(folder)
                if url:
                    break
                time.sleep(0.1)
            self.assertIsNotNone(url, "the app-mode Argon did not start")
            self.assertEqual(opened, [url])
            self.assertTrue(os.path.isfile(os.path.join(folder, "welcome.pulse")))
            if os.name != "nt":
                self.assertEqual(os.stat(launcher.state_path(folder)).st_mode & 0o777, 0o600)
            # opening it again shows the same Argon instead of starting a second one
            self.assertEqual(server.main(folder, 7790, True, True), 0)
            self.assertEqual(opened, [url, url])
            # the page's ping keeps it alive
            port, token = url.split(":")[2].split("/")[0], url.split("token=")[1]
            req = urllib.request.Request(f"http://127.0.0.1:{port}/api/ping", headers={"X-Argon-Token": token})
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(req, timeout=5) as r:
                self.assertEqual(json.loads(r.read()), {"ok": True})
            # with no page left it stops by itself and forgets its address
            t.join(timeout=40)
            self.assertFalse(t.is_alive(), "it did not stop after its window closed")
            self.assertFalse(os.path.exists(launcher.state_path(folder)))
            self.assertIsNone(launcher.find_running(folder))
        finally:
            launcher.open_window, server.IDLE_STOP = real_open, real_idle

    @unittest.skipIf(os.name == "nt", "symlinks need extra rights on Windows")
    def test_two_spellings_of_one_folder(self):
        real = os.path.join(self.home, "real")
        os.makedirs(real)
        link = os.path.join(self.home, "link")
        os.symlink(real, link)
        self.assertTrue(launcher.same_folder(real, link))
        self.assertEqual(launcher.state_path(real), launcher.state_path(link))
        self.assertFalse(launcher.same_folder(real, self.home))

    def test_stale_state_is_ignored(self):
        folder = os.path.join(self.home, "proj")
        os.makedirs(folder)
        launcher.write_state(folder, 1, "nothing-listens-here")
        self.assertIsNone(launcher.find_running(folder))
        launcher.clear_state(folder, "another-token")             # someone else's: kept
        self.assertTrue(os.path.exists(launcher.state_path(folder)))
        launcher.clear_state(folder, "nothing-listens-here")
        self.assertFalse(os.path.exists(launcher.state_path(folder)))


if __name__ == "__main__":
    unittest.main()
