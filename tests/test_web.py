"""Argon in the browser: the Python side (pulse/argon/webapp.py) and the site build. The page itself,
with Pyodide, is tested in a real browser by .github/workflows/pages.yml (web/test_web.cjs)."""
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

from pulse.argon import webapp  # noqa: E402
import build_web  # noqa: E402


def call(method, route, body=None, query=None):
    return json.loads(webapp.handle(method, route, json.dumps(query or {}), json.dumps(body or {})))


class TestBridge(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix="pulse-web-")
        cls.root = os.path.join(cls.dir, "Pulse Projects")
        webapp.start(cls.root)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def test_first_start_makes_a_welcome_program(self):
        self.assertTrue(os.path.isfile(os.path.join(self.root, "welcome.pulse")))
        info = call("GET", "info")
        self.assertEqual(info["status"], 200)
        self.assertTrue(info["data"]["web"])

    def test_run_and_test_inside_the_page(self):
        r = call("POST", "run/start", {"path": "welcome.pulse", "what": "run"})
        out = call("POST", "term/read", {"id": r["data"]["id"], "since": 0})["data"]
        self.assertIn("Paracetamol dose: 240 mg", out["data"])
        self.assertTrue(out["closed"])
        self.assertEqual(out["code"], 0)
        call("POST", "file", {"path": "t.pulse", "content": 'test "x" { assert 1 kg == 1000 g; }\n'})
        r = call("POST", "run/start", {"path": "t.pulse", "what": "test"})
        self.assertIn("1 passed, 0 failed", call("POST", "term/read", {"id": r["data"]["id"], "since": 0})["data"]["data"])

    def test_errors_are_shown_not_crashed(self):
        call("POST", "file", {"path": "bad.pulse", "content": "kg x = 5 mL;\n"})
        r = call("POST", "run/start", {"path": "bad.pulse", "what": "run"})
        out = call("POST", "term/read", {"id": r["data"]["id"], "since": 0})["data"]
        self.assertIn("UnitError", out["data"])
        self.assertNotEqual(out["code"], 0)

    def test_simulator_runs_without_a_separate_process(self):
        import subprocess
        from unittest import mock
        with mock.patch.object(subprocess, "run", side_effect=OSError("emscripten does not support processes.")), \
             mock.patch.object(subprocess, "Popen", side_effect=OSError("emscripten does not support processes.")):
            r = call("POST", "simulate", {"path": "sim.pulse", "content": "echo 2 kg + 500 g;\n"})
            self.assertEqual(r["status"], 200, r)
            self.assertTrue(r["data"]["ok"])
            self.assertIn("2.5 kg", r["data"]["output"])
            bad = call("POST", "simulate", {"path": "sim.pulse", "content": "kg x = 5 mL;\n"})["data"]
            self.assertIn("UnitError", [p["kind"] for p in bad["problems"]])

    def test_file_read_with_a_query(self):
        r = call("GET", "file", query={"path": "welcome.pulse"})
        self.assertIn("Paracetamol", r["data"]["content"])
        self.assertEqual(call("GET", "file", query={"path": "../outside"})["status"], 403)

    def test_every_button_answers_in_the_browser(self):
        # what needs a computer says so, and how to get it; nothing is hidden or silent
        for route, body in (("git/status", {}), ("git/commit", {"message": "x"}), ("debug/start", {"path": "welcome.pulse"}),
                            ("preview/start", {"path": "welcome.pulse", "mode": "app"})):
            r = call("POST", route, body)
            self.assertEqual(r["status"], 400, route)
            self.assertIn("computer", r["data"]["error"], route)
        for route in ("agent/list", "preview/status", "ai/usage", "agent/providers"):
            self.assertEqual(call("POST", route, {})["status"], 200, route)

    def test_the_terminal_is_a_pulse_console(self):
        tid = call("POST", "term/start")["data"]["id"]
        call("POST", "term/write", {"id": tid, "data": "ls\nrun welcome.pulse\npulse check welcome.pulse\ngit status\ncat ../../etc/passwd\n"})
        out = call("POST", "term/read", {"id": tid, "since": 0})["data"]
        self.assertFalse(out["closed"])
        text = out["data"]
        self.assertIn("welcome.pulse", text)
        self.assertIn("Paracetamol dose: 240 mg", text)
        self.assertIn("verified OK", text)
        self.assertIn("git needs Argon on your computer", text)
        self.assertIn("outside your projects folder", text)
        self.assertEqual(call("POST", "term/read", {"id": tid, "since": out["next"]})["data"]["data"], "")

    def test_preview_calls_api_functions_inside_the_page(self):
        call("POST", "file", {"path": "api.pulse", "content": "api function dose(kg w): mg { return w * 15 mg/kg; }\n"})
        st = call("POST", "preview/start", {"path": "api.pulse", "mode": "api"})["data"]
        self.assertTrue(st["running"] and st["inline"])
        fns = call("POST", "preview/list")["data"]["functions"]
        self.assertEqual(fns[0]["name"], "dose")
        r = call("POST", "preview/call", {"function": "dose", "args": {"w": "16 kg"}})["data"]
        self.assertEqual((r["status"], r["reply"]["result"]), (200, {"value": 240, "unit": "mg"}))
        bad = call("POST", "preview/call", {"function": "dose", "args": {"w": "16 mL"}})["data"]
        self.assertFalse(bad["reply"]["ok"])
        call("POST", "preview/stop")

    def test_keys_typed_in_the_browser(self):
        env = "GROQ_API_KEY"
        saved = os.environ.pop(env, None)
        try:
            r = call("POST", "web/keys", {"env": env, "value": "gsk-test-value"})
            self.assertEqual(r["status"], 200)
            self.assertIn(env, r["data"]["set"])
            self.assertNotIn("gsk-test-value", json.dumps(r))                  # the page learns only the name
            groq = next(p for p in call("POST", "agent/providers")["data"]["providers"] if p["id"] == "groq")
            self.assertTrue(groq["has_key"])
            self.assertNotIn("gsk-test-value", json.dumps(groq))
            self.assertEqual(call("POST", "web/keys", {"env": "PATH", "value": "/x"})["status"], 400)
            self.assertEqual(call("POST", "web/keys", {"env": env, "value": "a\nb"})["status"], 400)
            call("POST", "web/keys", {"env": env, "value": ""})
            self.assertNotIn(env, os.environ)
        finally:
            if saved is not None:
                os.environ[env] = saved


class TestBuild(unittest.TestCase):
    def test_site_build_without_download(self):
        out = tempfile.mkdtemp(prefix="pulse-site-")
        fake = tempfile.mkdtemp(prefix="pyodide-")
        try:
            for name in build_web.PYODIDE_FILES:
                open(os.path.join(fake, name), "w").close()
            build_web.build(out, fake)
            with open(os.path.join(out, "index.html"), encoding="utf-8") as fh:
                html = fh.read()
            self.assertLess(html.index('src="shim.js"'), html.index('src="argon.js"'))
            self.assertTrue(os.path.isfile(os.path.join(out, "worker.js")))
            self.assertIn('rel="manifest"', html)
            with zipfile.ZipFile(os.path.join(out, "pulse-bundle.zip")) as z:
                names = set(z.namelist())
            self.assertIn("pulse/argon/webapp.py", names)
            self.assertIn("docs/guide/00-start-here.md", names)
            self.assertIn("registry/index.json", names)
            self.assertFalse([n for n in names if n.endswith(".pyc") or "__pycache__" in n])
            with open(os.path.join(out, "sw.js"), encoding="utf-8") as fh:
                sw = fh.read()
            self.assertNotIn("argon-BUILD", sw)
            for f in re.findall(r'"([\w./-]+\.(?:js|mjs|css|json|zip|png|wasm|html))"', sw):
                self.assertTrue(os.path.isfile(os.path.join(out, f)), f"the service worker lists a missing file: {f}")
            manifest = json.load(open(os.path.join(out, "manifest.json"), encoding="utf-8"))
            self.assertEqual(manifest["short_name"], "Argon")
            self.assertTrue(os.path.isfile(os.path.join(out, ".nojekyll")))
        finally:
            shutil.rmtree(out, ignore_errors=True)
            shutil.rmtree(fake, ignore_errors=True)

    def test_pyodide_is_pinned_and_checked(self):
        self.assertRegex(build_web.PYODIDE_VERSION, r"^\d+\.\d+\.\d+$")
        self.assertEqual(len(build_web.PYODIDE_SHA512), 88)


if __name__ == "__main__":
    unittest.main()
