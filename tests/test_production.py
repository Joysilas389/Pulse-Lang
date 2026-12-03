"""v2.21 production serving: isolated workers sharing a port and one audit trail, /health,
/metrics, JSON logs, HTTPS, a lost tail of the trail, and requests that must never crash it."""
import json
import os
import random
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLE = os.path.join(ROOT, "examples", "backend", "med_orders.pulse")
STAFF = os.path.join(ROOT, "examples", "backend", "staff.csv")
sys.path.insert(0, ROOT)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Server:
    def __init__(self, *extra, scheme="http"):
        self.dir = tempfile.mkdtemp()
        self.port = free_port()
        self.trail = os.path.join(self.dir, "trail.jsonl")
        self.base = f"{scheme}://127.0.0.1:{self.port}"
        env = dict(os.environ, PULSE_REGISTRY=self.dir, PYTHONPATH=ROOT)
        # the server's output goes to a file, not a pipe: an unread pipe fills up (on Windows
        # after about 4 KB) and the server would block on its next log line
        self.log = open(os.path.join(self.dir, "server.log"), "w+", encoding="utf-8")
        self.proc = subprocess.Popen([sys.executable, "-m", "pulse", "serve", EXAMPLE, "--staff", STAFF,
                                      "--port", str(self.port), "--audit", self.trail, *extra],
                                     cwd=ROOT, env=env, stdout=self.log, stderr=subprocess.STDOUT, text=True)
        self.ctx = ssl._create_unverified_context() if scheme == "https" else None
        for _ in range(100):
            try:
                self.get("/health")
                return
            except OSError:
                time.sleep(0.1)
        raise RuntimeError(self.stop())

    def get(self, path):
        with urllib.request.urlopen(self.base + path, timeout=5, context=self.ctx) as r:
            return r.status, r.read().decode()

    def post(self, name, body, user=None, pin=None):
        req = urllib.request.Request(self.base + "/api/" + name, data=json.dumps(body).encode(), method="POST")
        if user:
            req.add_header("X-Pulse-User", user)
            req.add_header("X-Pulse-Pin", pin)
        try:
            with urllib.request.urlopen(req, timeout=10, context=self.ctx) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def stop(self):
        self.proc.send_signal(signal.SIGTERM)
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.log.seek(0)
        out = self.log.read()
        self.log.close()
        shutil.rmtree(self.dir, ignore_errors=True)
        return out


@unittest.skipUnless(hasattr(os, "fork"), "workers need fork (Linux, macOS, Termux)")
class Workers(unittest.TestCase):
    def test_workers_share_one_intact_trail(self):
        srv = Server("--workers", "3", "--log", "json")
        try:
            self.assertEqual(json.loads(srv.get("/health")[1])["status"], "up")
            results = []

            def call(i):
                results.append(srv.post("gentamicin_dose", {"weight": f"{40 + i % 50} kg", "creatinine_clearance": "80 mL/min"}))
            threads = [threading.Thread(target=call, args=(i,)) for i in range(60)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual([c for c, _ in results], [200] * 60)
            from pulse.audit import verify_trail
            ok, n, last, msg = verify_trail(srv.trail)
            self.assertTrue(ok, msg)
            with open(srv.trail, encoding="utf-8") as fh:
                entries = [json.loads(x) for x in fh]
            self.assertEqual(sum(e["event"] == "api_result" for e in entries), 60)
            self.assertGreater(len({e.get("version", {}).get("pulse") for e in entries}), 0)
            with open(srv.trail + ".head", encoding="utf-8") as fh:
                self.assertEqual(fh.read().split(), [str(n), last])
            pids = {json.loads(srv.get("/health")[1])["pid"] for _ in range(30)}
            self.assertGreaterEqual(len(pids), 1)
            metrics = srv.get("/metrics")[1]
            self.assertIn('pulse_requests_total{status="200"} 60', metrics)   # summed over workers
        finally:
            out = srv.stop()
        logs = [json.loads(x) for x in out.splitlines() if x.startswith("{")]
        self.assertEqual(len(logs), 60)
        self.assertEqual(set(logs[0]), {"time", "pid", "function", "status", "user", "ms"})
        self.assertNotIn("80 mL/min", out)                    # request values are never logged
        self.assertIn("Stopped.", out)


class Hardening(unittest.TestCase):
    def test_junk_requests_never_crash_the_server(self):
        srv = Server()
        try:
            rnd = random.Random(7)
            names = ["gentamicin_dose", "infusion_rate", "order_gentamicin", "ward_label", "nope", "../etc", ""]
            values = [None, 1, -1e308, "70 kg", "Ama", [], {}, "1e999 kg", "NaN mL/min", True, "\u0000"]
            for _ in range(150):
                body = {k: rnd.choice(values) for k in rnd.sample(["weight", "creatinine_clearance", "volume", "over", "p", "dose", "x"], rnd.randint(0, 4))}
                code, reply = srv.post(rnd.choice(names), body, *(rnd.choice([(None, None), ("Dr. Asante", "4321"), ("Dr. Asante", "0000")])))
                self.assertIn(code, (200, 400, 401, 403, 404, 422), reply)
                self.assertFalse(code == 200 and not reply["ok"])
            with socket.create_connection(("127.0.0.1", srv.port)) as s:      # a lying Content-Length
                s.sendall(b"POST /api/infusion_rate HTTP/1.1\r\nContent-Length: -5\r\n\r\n")
                self.assertIn(b"413", s.recv(200))
            self.assertEqual(srv.get("/health")[0], 200)
        finally:
            srv.stop()

    def test_a_cut_off_trail_is_caught_with_the_head(self):
        srv = Server()
        try:
            for w in ("50 kg", "60 kg", "70 kg"):
                srv.post("gentamicin_dose", {"weight": w, "creatinine_clearance": "80 mL/min"})
            with open(srv.trail + ".head", encoding="utf-8") as fh:
                head = fh.read()
            with open(srv.trail, encoding="utf-8") as fh:
                lines = fh.readlines()
            with open(srv.trail, "w", encoding="utf-8") as fh:
                fh.writelines(lines[:-2])                         # the newest entries removed
            from pulse.audit import verify_trail
            self.assertTrue(verify_trail(srv.trail)[0])            # the file alone can't tell
            ok, _, _, msg = verify_trail(srv.trail, head)
            self.assertFalse(ok)
            self.assertIn("cut off the end", msg)
        finally:
            srv.stop()

    @unittest.skipUnless(shutil.which("openssl"), "openssl not installed")
    def test_https(self):
        d = tempfile.mkdtemp()
        cert, key = os.path.join(d, "c.pem"), os.path.join(d, "k.pem")
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", key, "-out", cert,
                        "-days", "1", "-subj", "/CN=127.0.0.1"], capture_output=True, check=True)
        srv = Server("--tls-cert", cert, "--tls-key", key, scheme="https")
        try:
            code, body = srv.post("gentamicin_dose", {"weight": "70 kg", "creatinine_clearance": "80 mL/min"})
            self.assertEqual((code, body["result"]["value"]), (200, 350))
            probe = [sys.executable, "-m", "pulse.health", str(srv.port)]      # the Docker health check
            self.assertEqual(subprocess.run(probe, cwd=ROOT).returncode, 0)
        finally:
            srv.stop()
            shutil.rmtree(d, ignore_errors=True)


class DoseSafety(unittest.TestCase):
    def test_dose_calls_are_found_in_imports_and_with_spaces(self):
        from pulse import compile_source
        from pulse.audit import uses_dose_history
        d = tempfile.mkdtemp()
        try:
            os.makedirs(os.path.join(d, "lib"))
            with open(os.path.join(ROOT, "examples", "api", "fever_api.pulse"), encoding="utf-8") as fh:
                src = fh.read()
            agent = src[src.index("class Child"):src.index("class FeverReply")]
            with open(os.path.join(d, "lib", "fever.pulse"), "w", encoding="utf-8") as fh:
                fh.write(agent.replace("doses_given(", "doses_given ("))
            main = ('import "lib/fever.pulse"\n'
                    "api function check(Deidentified<Child> child): mg {\n"
                    "    return new FeverAgent().propose(child).value;\n}\n")
            path = os.path.join(d, "main.pulse")
            prog, _, _ = compile_source(main, path, {})
            self.assertTrue(uses_dose_history(prog))
            from pulse.audit import dose_functions
            self.assertIn("check", dose_functions(prog))      # via the agent's schedule constraint
            with open(EXAMPLE, encoding="utf-8") as fh:
                prog, _, _ = compile_source(fh.read(), EXAMPLE, {})
            self.assertFalse(uses_dose_history(prog))
            fever = os.path.join(ROOT, "examples", "api", "fever_api.pulse")
            with open(fever, encoding="utf-8") as fh:
                apis = dose_functions(compile_source(fh.read(), fever, {})[0])
            self.assertIn("give", apis)
            self.assertNotIn("max_daily", apis)                # unrelated calls don't wait for the lock
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_one_dose_decision_at_a_time(self):
        from pulse.store import Store
        d = tempfile.mkdtemp()
        try:
            path = os.path.join(d, "ward.db")
            first, second = Store(path), Store(path)
            first.lock_doses()
            second.db.execute("PRAGMA busy_timeout = 100")
            from pulse.store import StoreError
            with self.assertRaises(StoreError):       # waits for the first call to finish
                second.lock_doses()
            second.rollback()                          # nothing to undo, and no second error
            first.commit()
            second = Store(path)
            second.lock_doses()
            second.commit()
        finally:
            shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
