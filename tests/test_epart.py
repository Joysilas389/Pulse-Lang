"""v2.16: `pulse serve` serves a program's own pages from a web folder, and ePart (the live
partograph use case) works end to end through its api functions."""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pulse.service import find_web, web_file  # noqa: E402

EPART = os.path.join(ROOT, "examples", "usecases", "epart")


class WebFolder(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="pulse-web-")
        self.web = os.path.join(self.dir, "web")
        os.makedirs(os.path.join(self.web, "js"))
        for name, text in {"index.html": "<h1>hi</h1>", "js/app.js": "let x = 1;", ".secret": "no",
                           "notes.exe": "no"}.items():
            with open(os.path.join(self.web, name), "w", encoding="utf-8") as fh:
                fh.write(text)
        with open(os.path.join(self.dir, "outside.html"), "w", encoding="utf-8") as fh:
            fh.write("outside")
        with open(os.path.join(self.dir, "prog.pulse"), "w", encoding="utf-8") as fh:
            fh.write("api function ok(): Number { return 1; }\n")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_serves_files_inside_the_folder_only(self):
        self.assertEqual(web_file(self.web, "/")[0], b"<h1>hi</h1>")
        self.assertEqual(web_file(self.web, "/js/app.js?v=2"), (b"let x = 1;", "text/javascript; charset=utf-8"))
        for bad in ("/../outside.html", "/js/../../outside.html", "/.secret", "/notes.exe", "/missing.html", "/js"):
            self.assertIsNone(web_file(self.web, bad), bad)

    def test_the_web_folder_next_to_the_program_is_found(self):
        prog = os.path.join(self.dir, "prog.pulse")
        self.assertEqual(find_web(prog, None), os.path.join(self.dir, "web"))
        self.assertIsNone(find_web(prog, os.path.join(self.dir, "nope")))
        os.remove(os.path.join(self.web, "index.html"))
        self.assertIsNone(find_web(prog, None))


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class EPartService(unittest.TestCase):
    """Starts `pulse serve` on a copy of ePart and drives it like the page does."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix="pulse-epart-")
        for name in ("epart.pulse", "staff.csv"):
            shutil.copy(os.path.join(EPART, name), cls.dir)
        shutil.copytree(os.path.join(EPART, "web"), os.path.join(cls.dir, "web"))
        cls.port = free_port()
        env = dict(os.environ, PYTHONPATH=ROOT, PULSE_REGISTRY=tempfile.mkdtemp(prefix="pulse-epart-reg-"))
        env.pop("ANTHROPIC_API_KEY", None)
        cls.log = tempfile.TemporaryFile()
        cls.proc = subprocess.Popen([sys.executable, "-m", "pulse", "serve", "epart.pulse", "--staff", "staff.csv",
                                     "--port", str(cls.port)], cwd=cls.dir, env=env, stdout=cls.log,
                                    stderr=subprocess.STDOUT)
        deadline = time.time() + 60
        while time.time() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", cls.port), timeout=0.3):
                    return
            except OSError:
                time.sleep(0.2)
        cls.tearDownClass()
        raise RuntimeError("pulse serve did not start")

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        try:
            cls.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            cls.proc.kill()
        cls.log.close()
        shutil.rmtree(cls.dir, ignore_errors=True)

    def get(self, path, accept="text/html"):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", headers={"Accept": accept})
        with urllib.request.urlopen(req, timeout=30) as res:
            return res.status, res.headers, res.read().decode("utf-8")

    def call(self, fn, args, user="Akua", pin="1111"):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/{fn}", data=json.dumps(args).encode(),
                                     headers={"X-Pulse-User": user, "X-Pulse-Pin": pin}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=60) as res:
                return res.status, json.loads(res.read())
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read())

    def test_the_page_its_files_and_the_explorer(self):
        status, headers, body = self.get("/")
        self.assertEqual(status, 200)
        self.assertIn("ePart", body)
        self.assertIn("default-src 'self'", headers["Content-Security-Policy"])
        self.assertIn("Partograph", self.get("/partograph.js", "*/*")[2])
        self.assertIn("API functions", self.get("/explorer")[2])
        self.assertIn('"pulse_api"', self.get("/api", "application/json")[2])
        self.assertEqual(self.get("/static/bootstrap.min.css", "text/css")[0], 200)

    def test_a_labour_from_admission_to_a_call_for_the_obstetrician(self):
        clock = 29_000_000
        _, labour = self.call("sample_labour", {"name": "distress"})
        woman = labour["result"]
        woman["admitted_at"] = clock - 400
        _, admitted = self.call("admit", {"labour": woman})
        lid = admitted["result"]
        _, obs = self.call("sample_assessments", {"name": "distress"})
        levels = []
        for o in obs["result"]:
            status, reply = self.call("record", {"labour": lid, "snapshot": o, "clock": clock - 400 + o["at"]["value"] + 1})
            self.assertEqual(status, 200, reply)
            levels.append(reply["result"]["level"])
        self.assertEqual(levels[0], "normal")
        self.assertEqual(levels[-1], "danger")

        _, calls = self.call("calls", {"clock": clock})
        keys = {c["key"] for c in calls["result"] if c["labour"] == lid}
        self.assertEqual(keys, {"meconium", "fhr_distress"})          # each danger sign called once

        _, chart = self.call("chart", {"labour": lid, "clock": clock})
        self.assertEqual(len(chart["result"]["obs"]), len(obs["result"]))
        self.assertIn("Akua (Midwife)", chart["result"]["recorded_by"][0])

        # a midwife cannot close a call; the obstetrician can, and it does not come back while closed
        ref = calls["result"][0]["ref"]
        self.assertEqual(self.call("acknowledge", {"call": ref, "note": "seen"})[0], 403)
        status, done = self.call("acknowledge", {"call": ref, "note": "seen, theatre booked"}, "Mensah", "2222")
        self.assertEqual(status, 200, done)
        self.assertFalse(done["result"]["open"])

    def test_pulse_refuses_bad_values_and_strangers(self):
        self.assertEqual(self.call("board", {"clock": 1}, "Akua", "0000")[0], 401)
        _, labour = self.call("sample_labour", {"name": "normal"})
        woman = labour["result"]
        woman["admitted_at"] = 1000
        lid = self.call("admit", {"labour": woman})[1]["result"]
        status, reply = self.call("record", {"labour": lid, "snapshot": {"at": 30, "exam": True, "dilatation": 14}, "clock": 1100})
        self.assertEqual(status, 400, reply)
        self.assertIn("Obs.dilatation = 14 cm is outside the allowed range", reply["message"])
        status, reply = self.call("record", {"labour": lid, "snapshot": {"at": 600}, "clock": 1100})
        self.assertIn("future", reply["message"])


if __name__ == "__main__":
    unittest.main()
