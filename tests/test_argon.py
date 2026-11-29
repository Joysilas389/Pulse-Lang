"""Pulse libraries, the simulator engine and the Argon IDE server (v1.9)."""
import hashlib
import http.client
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pulse import CompileErrors, compile_source  # noqa: E402
from pulse import packages as P  # noqa: E402
from pulse.argon.simulate import simulate  # noqa: E402

REGISTRY = os.path.join(ROOT, "registry")


def quiet(*a):
    pass


class Libraries(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.old_reg = os.environ.get("PULSE_REGISTRY")
        os.environ["PULSE_REGISTRY"] = REGISTRY

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)
        if self.old_reg is None:
            os.environ.pop("PULSE_REGISTRY", None)
        else:
            os.environ["PULSE_REGISTRY"] = self.old_reg

    def compile(self, src):
        path = os.path.join(self.dir, "main.pulse")
        return compile_source(src, path)

    def test_registry_index_matches_files(self):
        with open(os.path.join(REGISTRY, "index.json"), encoding="utf-8") as fh:
            index = json.load(fh)
        for name, pkg in index["packages"].items():
            for ver, entry in pkg["versions"].items():
                for rel, digest in entry["files"].items():
                    with open(os.path.join(REGISTRY, "packages", name, ver, rel), "rb") as fh:
                        self.assertEqual(hashlib.sha256(fh.read()).hexdigest(), digest, f"{name}/{rel}")

    def test_install_import_remove(self):
        P.init_project(self.dir)
        P.install(self.dir, "fluids", out=quiet)
        with open(os.path.join(REGISTRY, "index.json"), encoding="utf-8") as fh:
            latest = json.load(fh)["packages"]["fluids"]["latest"]
        self.assertEqual(P.read_manifest(self.dir)["dependencies"], {"fluids": latest})
        from pulse import run_source
        out = []
        run_source("import fluids;\necho maintenance_rate(14 kg);\necho deficit(10 kg, 5 percent);",
                   out=out.append, path=os.path.join(self.dir, "main.pulse"))
        self.assertEqual(out, ["48 mL/h", "500 mL"])
        P.remove(self.dir, "fluids", out=quiet)
        with self.assertRaises(CompileErrors) as cm:
            self.compile("import fluids;")
        self.assertEqual(cm.exception.diags[0].kind, "ImportError")
        self.assertIn("pulse install fluids", cm.exception.diags[0].hint)

    def test_install_all_from_manifest(self):
        P.write_manifest(self.dir, {"name": "x", "version": "0.1.0", "dependencies": {"gcs": "1.0.0", "bmi": "*"}})
        P.install_all(self.dir, out=quiet)
        self.assertEqual(sorted(P.installed(self.dir)), ["bmi", "gcs"])

    def test_library_tests_pass(self):
        from pulse.interpreter import Interpreter
        for name in ("fluids", "gcs", "bmi"):
            path = os.path.join(REGISTRY, "packages", name, "1.0.0", f"{name}_test.pulse")
            with open(path, encoding="utf-8") as fh:
                prog, syms, _ = compile_source(fh.read(), path)
            results = list(Interpreter(syms, out=quiet).run_tests(prog))
            self.assertTrue(results)
            self.assertEqual([e for _, e in results if e is not None], [], name)

    def test_unknown_library(self):
        with self.assertRaises(P.PackageError) as cm:
            P.install(self.dir, "fluid", out=quiet)
        self.assertIn("fluids", str(cm.exception))      # did you mean

    def _registry_copy(self):
        reg = os.path.join(self.dir, "reg")
        shutil.copytree(REGISTRY, reg)
        os.environ["PULSE_REGISTRY"] = reg
        return reg

    def test_tampered_file_refused(self):
        reg = self._registry_copy()
        with open(os.path.join(reg, "packages", "gcs", "1.0.0", "gcs.pulse"), "a") as fh:
            fh.write("\n// changed\n")
        proj = os.path.join(self.dir, "p")
        os.makedirs(proj)
        with self.assertRaises(P.PackageError) as cm:
            P.install(proj, "gcs", out=quiet)
        self.assertIn("checksum", str(cm.exception))
        self.assertEqual(P.installed(proj), {})

    def _lib(self, name, code, files=None):
        folder = os.path.join(self.dir, "src_" + name)
        os.makedirs(folder)
        with open(os.path.join(folder, name + ".pulse"), "w") as fh:
            fh.write(code)
        with open(os.path.join(folder, "pulse-lib.json"), "w") as fh:
            json.dump({"name": name, "version": "1.0.0", "files": files or [name + ".pulse"]}, fh)
        return folder

    def test_library_from_folder(self):
        folder = self._lib("apgar", "function int apgar(int a, int b, int c, int d, int e) { return a + b + c + d + e; }")
        P.install(self.dir, folder, out=quiet)
        from pulse import run_source
        out = []
        run_source("import apgar;\necho apgar(2, 2, 1, 2, 2);", out=out.append, path=os.path.join(self.dir, "m.pulse"))
        self.assertEqual(out, ["9"])

    def test_library_must_pass_checks(self):
        folder = self._lib("leaky", 'class P { confidential String name; }\nfunction void f(P p) { print(p.name); }')
        with self.assertRaises(P.PackageError) as cm:
            P.install(self.dir, folder, out=quiet)
        self.assertIn("PHILeak", str(cm.exception))
        self.assertEqual(P.installed(self.dir), {})

    def test_library_may_not_run_statements(self):
        folder = self._lib("noisy", 'echo "hi";')
        with self.assertRaises(P.PackageError):
            P.install(self.dir, folder, out=quiet)

    def test_library_files_are_restricted(self):
        folder = self._lib("evil", "const int X = 1;", files=["evil.pulse", "../escape.pulse"])
        with self.assertRaises(P.PackageError):
            P.install(self.dir, folder, out=quiet)
        folder2 = self._lib("pyish", "const int X = 1;", files=["pyish.pulse", "run.py"])
        with self.assertRaises(P.PackageError):
            P.install(self.dir, folder2, out=quiet)

    def test_internet_registry_must_be_https(self):
        with self.assertRaises(P.PackageError):
            P._fetch("http://example.com/registry", "index.json")


class Simulator(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "sim.pulse")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_nothing_real_is_touched(self):
        src = """class P { confidential String name; kg weight; }
var p = new P(name: "Ama", weight: 12 kg);
var n = p.name;
write_text("out.txt", "hello");
append_text("out.txt", " world");
echo read_text("out.txt");
records("ward.db");
save(p);
echo find(P).length;
alert("check fluids", level: "warning");
http_get("https://example.com");"""
        r = simulate(self.path, src)
        self.assertEqual(r["output"][:2], ["hello world", "1"])
        self.assertEqual(r["alerts"][0]["level"], "warning")
        self.assertEqual(r["files"], [{"name": "out.txt", "preview": "hello world"}])
        self.assertIn("web services", r["stopped"]["message"])
        vals = {v["name"]: v["value"] for v in r["variables"]}
        self.assertEqual(vals["n"], "<confidential>")
        self.assertIn("<redacted>", vals["p"])
        self.assertNotIn("Ama", json.dumps(r))
        self.assertFalse(os.path.exists(os.path.join(self.dir, "out.txt")))
        self.assertFalse(os.path.exists(os.path.join(self.dir, "ward.db")))

    def test_existing_database_is_copied_not_changed(self):
        from pulse import run_source
        prog = 'class C { kg weight; }\nrecords("w.db");\nsave(new C(weight: 3 kg));\necho find(C).length;'
        out = []
        run_source(prog, out=out.append, path=self.path)
        before = os.path.getmtime(os.path.join(self.dir, "w.db"))
        r = simulate(self.path, prog)
        self.assertEqual(r["output"], ["2"])                      # sees the real record plus its own
        self.assertEqual(os.path.getmtime(os.path.join(self.dir, "w.db")), before)
        out = []
        run_source('class C { kg weight; }\nrecords("w.db");\necho find(C).length;', out=out.append, path=self.path)
        self.assertEqual(out, ["1"])                              # the real file still has one

    def test_compile_errors_reported(self):
        r = simulate(self.path, "echo 5 mg + 3 mL;")
        self.assertFalse(r["ok"])
        self.assertEqual(r["problems"][0]["kind"], "UnitError")

    def test_asking_a_person_stops_with_note(self):
        r = simulate(self.path, 'class C { kg weight; }\nvar c = form(C);')
        self.assertIn("asks a person", r["stopped"]["message"])


class ArgonServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from http.server import ThreadingHTTPServer
        from pulse.argon.server import Argon, make_handler
        cls.dir = tempfile.mkdtemp()
        with open(os.path.join(cls.dir, "ward.pulse"), "w") as fh:
            fh.write('kg w = 16 kg;\necho "Dose: " + w * 15 mg/kg;\n')
        cls.app = Argon(cls.dir)
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(cls.app))
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.old_reg = os.environ.get("PULSE_REGISTRY")
        os.environ["PULSE_REGISTRY"] = REGISTRY

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        for t in cls.app.terminals.values():
            t.close()
        shutil.rmtree(cls.dir, ignore_errors=True)
        shutil.rmtree(cls.app.bin, ignore_errors=True)
        if cls.old_reg is None:
            os.environ.pop("PULSE_REGISTRY", None)
        else:
            os.environ["PULSE_REGISTRY"] = cls.old_reg

    def call(self, route, body=None, token=True, host="127.0.0.1", origin=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        headers = {"Host": host if ":" in host or host != "127.0.0.1" else f"127.0.0.1:{self.port}"}
        if origin is not None:
            headers["Origin"] = origin
        if token:
            headers["X-Argon-Token"] = self.app.token
        if body is not None:
            headers["Content-Type"] = "application/json"
            c.request("POST", "/api/" + route, json.dumps(body), headers)
        else:
            c.request("GET", "/api/" + route, headers=headers)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, (json.loads(data) if data and r.getheader("Content-Type", "").startswith("application/json") else data)

    def test_editor_tool_routes(self):
        src = 'kg w = 16 kg;\necho "Dose: " + w * 15 mg/kg;\n'
        st, r = self.call("nav/definition", {"path": "ward.pulse", "content": src, "line": 2, "col": 17})
        self.assertEqual((st, r["loc"]["line"]), (200, 1))
        st, r = self.call("nav/references", {"path": "ward.pulse", "content": src, "line": 1, "col": 4})
        self.assertEqual(len(r["refs"]), 2)
        st, r = self.call("nav/fixes", {"path": "ward.pulse", "content": "kg w = 1 kgg;\n"})
        self.assertEqual(r["problems"][0]["fixes"][0]["new"], "kg")
        st, r = self.call("debug/cmd", {"id": "nope", "cmd": "continue"})
        self.assertEqual(st, 400)                     # a plain message, not a crash
        self.assertIn("ended", r["error"])
        if shutil.which("git"):
            st, r = self.call("git/status", {})
            self.assertEqual(st, 200)
            self.assertIn("repo", r)

    def test_token_required(self):
        self.assertEqual(self.call("tree", token=False)[0], 401)

    def test_other_hosts_refused(self):
        self.assertEqual(self.call("tree", host="evil.example")[0], 403)

    def test_other_websites_refused(self):
        own = f"http://127.0.0.1:{self.port}"
        self.assertEqual(self.call("tree", origin=own)[0], 200)
        for bad in ("https://evil.example", "null", f"http://127.0.0.1:{self.port + 1}",
                    f"http://evil.example:{self.port}", f"https://127.0.0.1:{self.port}"):
            self.assertEqual(self.call("tree", origin=bad)[0], 403, bad)
            self.assertEqual(self.call("file", {"path": "x.pulse", "content": "x"}, origin=bad)[0], 403, bad)
        self.assertFalse(os.path.exists(os.path.join(self.app.root, "x.pulse")))

    def test_page_served(self):
        c = http.client.HTTPConnection("127.0.0.1", self.port)
        c.request("GET", "/")
        r = c.getresponse()
        body = r.read()
        self.assertEqual(r.status, 200)
        self.assertIn(b"Argon", body)
        self.assertIn("frame-ancestors 'none'", r.getheader("Content-Security-Policy"))
        # both output panels have a Copy button wired up
        self.assertIn(b'id="run-copy"', body)
        self.assertIn(b'id="term-copy"', body)
        c.request("GET", "/argon.js")
        js = c.getresponse().read()
        self.assertIn(b'copyPane("#term-out"', js)
        self.assertIn(b'copyPane("#run-out"', js)

    def test_paths_stay_inside_project(self):
        self.assertEqual(self.call("file?path=../../etc/passwd")[0], 403)
        self.assertEqual(self.call("file", {"path": "../outside.txt", "content": "x"})[0], 403)
        self.assertEqual(self.call("delete", {"path": ""})[0], 400)

    def test_files_round_trip(self):
        st, r = self.call("new", {"path": "notes/a.pulse", "kind": "file"})
        self.assertEqual(st, 200)
        self.assertEqual(self.call("file", {"path": "notes/a.pulse", "content": "echo 1;"})[0], 200)
        self.assertEqual(self.call("file?path=notes/a.pulse")[1]["content"], "echo 1;")
        self.assertEqual(self.call("rename", {"from": "notes/a.pulse", "to": "notes/b.pulse"})[0], 200)
        names = [c["name"] for c in self.call("tree")[1]["children"]]
        self.assertIn("notes", names)
        self.assertEqual(self.call("delete", {"path": "notes"})[0], 200)

    def test_check_and_outline(self):
        st, r = self.call("check", {"path": "ward.pulse", "content": "echo 5 mg + 3 mL;"})
        self.assertEqual(r["problems"][0]["kind"], "UnitError")
        st, r = self.call("check", {"path": "ward.pulse", "content": "class Child { confidential String name; kg weight; }\nfunction mg dose(Child c) { return c.weight * 15 mg/kg; }"})
        self.assertEqual(r["problems"], [])
        self.assertEqual(r["outline"]["classes"][0]["fields"][0], {"name": "name", "type": "Text", "confidential": True})
        self.assertEqual(r["outline"]["functions"][0]["name"], "dose")

    def test_simulate(self):
        st, r = self.call("simulate", {"path": "ward.pulse", "content": 'kg w = 16 kg;\necho "Dose: " + w * 15 mg/kg;'})
        self.assertTrue(r["ok"])
        self.assertEqual(r["output"], ["Dose: 240 mg"])

    def test_simulate_timeout(self):
        from pulse.argon import server
        old = server.SIM_TIMEOUT
        server.SIM_TIMEOUT = 2
        try:
            st, r = self.call("simulate", {"path": "ward.pulse", "content": "while (true) { }"})
        finally:
            server.SIM_TIMEOUT = old
        self.assertFalse(r["ok"])
        self.assertIn(r["stopped"]["kind"], ("Timeout", "LoopLimit"))

    def test_doc(self):
        st, r = self.call("doc", {"path": "ward.pulse", "content": "class C { confidential String name; }"})
        self.assertIn("- `C.name`", r["markdown"])

    def test_libraries(self):
        st, r = self.call("libs")
        self.assertIn("gcs", r["available"])
        st, r = self.call("libs/install", {"name": "gcs"})
        self.assertEqual(st, 200)
        st, r = self.call("libs")
        self.assertIn("gcs", r["installed"])
        self.assertIn("gcs_total", r["names"])
        st, r = self.call("check", {"path": "ward.pulse", "content": "import gcs;\necho gcs_severity(gcs_total(3, 4, 5));"})
        self.assertEqual(r["problems"], [])
        self.assertEqual(self.call("libs/remove", {"name": "gcs"})[0], 200)

    def test_docs_list(self):
        st, r = self.call("docs")
        ids = [d["id"] for d in r["docs"]]
        self.assertIn("docs/SPEC.md", ids)
        st, r = self.call("docs/page", {"id": "docs/../../etc/passwd"})
        self.assertEqual(st, 404)

    @unittest.skipIf(os.name == "nt", "pty terminal is for Linux, Termux and macOS")
    def test_terminal(self):
        st, r = self.call("term/start", {})
        tid = r["id"]
        self.call("term/write", {"id": tid, "data": "pulse version\n"})
        text, since = "", 0
        deadline = time.time() + 15
        while time.time() < deadline and "pulse 2." not in text:
            st, r = self.call("term/read", {"id": tid, "since": since})
            text += r["data"]
            since = r["next"]
        self.call("term/close", {"id": tid})
        self.assertIn("pulse 2.", text)


    @unittest.skipIf(os.name == "nt", "pty terminal is for Linux, Termux and macOS")
    def test_terminal_skips_personal_startup_files(self):
        home = tempfile.mkdtemp()
        with open(os.path.join(home, ".bashrc"), "w") as fh:
            fh.write('echo "STARTUP-FILE-RAN"\n')
        old = os.environ.get("HOME")
        os.environ["HOME"] = home
        try:
            st, r = self.call("term/start", {})
        finally:
            os.environ["HOME"] = old
        tid = r["id"]
        self.call("term/write", {"id": tid, "data": "echo READY-$((40+2))\n"})
        text, since, deadline = "", 0, time.time() + 15
        while time.time() < deadline and "READY-42" not in text:
            st, r = self.call("term/read", {"id": tid, "since": since})
            text += r["data"]
            since = r["next"]
        self.call("term/close", {"id": tid})
        shutil.rmtree(home, ignore_errors=True)
        self.assertIn("READY-42", text)
        self.assertNotIn("STARTUP-FILE-RAN", text)

    @unittest.skipIf(os.name == "nt", "pty terminal is for Linux, Termux and macOS")
    def test_run_window_shows_only_program_output(self):
        with open(os.path.join(self.dir, "ask.pulse"), "w") as fh:
            fh.write('class Child { kg weight; }\nvar c = form(Child);\necho "Dose: " + c.weight * 15 mg/kg;\n')
        st, r = self.call("run/start", {"path": "ask.pulse", "what": "run"})
        self.assertEqual(r["command"], "pulse run ask.pulse")
        tid, text, since, code = r["id"], "", 0, None
        deadline = time.time() + 20
        answered = False
        while time.time() < deadline:
            st, r = self.call("term/read", {"id": tid, "since": since})
            text += r["data"]
            since = r["next"]
            if "weight (kg)" in text and not answered:
                self.call("term/write", {"id": tid, "data": "16 kg\n"})
                answered = True
            if r["closed"]:
                code = r["code"]
                break
        self.assertIn("Dose: 240 mg", text)
        self.assertEqual(code, 0)
        self.assertNotIn("$ ", text.split("Enter a new Child")[0])      # no shell prompt before the program


if __name__ == "__main__":
    unittest.main()
