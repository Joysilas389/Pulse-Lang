"""v2.3: editor tools.

Go to definition, find uses, rename and quick fixes (pulse.lang); the language server
(`pulse lsp`); the debugger (`pulse debug`, its JSON protocol and the VS Code adapter
`pulse dap`); and Argon's navigation, debugger and Git endpoints."""
import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pulse.lang import Analysis, apply_edits  # noqa: E402

SRC = """enum Triage { emergency, priority, queue }

class Child {
    confidential String name;
    kg weight limit 2 kg .. 80 kg;
    function String describe() { return "{this.weight}"; }
}

function mg dose(kg weight, mg/kg rate = 15 mg/kg) {
    return weight * rate;
}

var c = new Child(name: "Ama", weight: 16 kg);
var d = dose(c.weight, rate: 10 mg/kg);
foreach ([1, 2] as $i) { echo "{i} {d}"; }
echo c.describe();
Triage t = Triage.priority;
switch (t) { case emergency -> echo 1; case priority -> echo 2; case queue -> echo 3; }
"""

DBG = """class Child {
    confidential String name;
    kg weight;
}

function mg dose(kg weight) {
    var perKg = 15 mg/kg;
    return weight * perKg;
}

var c = new Child(name: "Ama Owusu", weight: 16 kg);
var total = 0 mg;
for (int i = 0; i < 2; i++) {
    total += dose(c.weight);
}
echo total;
"""


def env():
    e = dict(os.environ)
    e["PYTHONPATH"] = ROOT + (os.pathsep + e["PYTHONPATH"] if e.get("PYTHONPATH") else "")
    return e


class Folder(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="pulse-v23-")
        self.a = os.path.join(self.dir, "a.pulse")
        self.dbg = os.path.join(self.dir, "dbg.pulse")
        with open(self.a, "w") as fh:
            fh.write(SRC)
        with open(self.dbg, "w") as fh:
            fh.write(DBG)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)


# ---- pulse.lang ------------------------------------------------------------------------
class Navigation(Folder):
    def test_definition_of_a_variable(self):
        an = Analysis(SRC, self.a)
        loc = an.definition(self.a, 14, 14)            # the c in dose(c.weight ...)
        self.assertEqual((loc.line, loc.col), (13, 5))

    def test_definition_of_a_field_and_a_method(self):
        an = Analysis(SRC, self.a)
        self.assertEqual(an.definition(self.a, 14, 16).line, 5)    # c.weight
        self.assertEqual(an.definition(self.a, 16, 8).line, 6)     # c.describe()

    def test_named_argument_goes_to_the_parameter(self):
        an = Analysis(SRC, self.a)
        loc = an.definition(self.a, 14, 24)            # rate: in the call
        self.assertEqual(loc.line, 9)

    def test_references(self):
        an = Analysis(SRC, self.a)
        refs = an.references(self.a, 13, 5)
        self.assertEqual([(r.line, r.col) for r in refs], [(13, 5), (14, 14), (16, 6)])

    def test_loop_variable_with_dollar(self):
        an = Analysis(SRC, self.a)
        refs = an.references(self.a, 15, 22)           # $i
        self.assertEqual(len(refs), 2)

    def test_enum_value_references(self):
        an = Analysis(SRC, self.a)
        refs = an.references(self.a, 1, 28)            # priority
        self.assertGreaterEqual(len(refs), 3)

    def test_rename(self):
        an = Analysis(SRC, self.a)
        r = an.rename(self.a, 13, 5, "kid")
        new = apply_edits(SRC, r["edits"][an.path], "kid")
        self.assertIn("var kid = new Child", new)
        self.assertIn("dose(kid.weight", new)
        self.assertIn("echo kid.describe()", new)
        self.assertEqual(Analysis(new, self.a).diagnostics, [])

    def test_rename_refusals(self):
        an = Analysis(SRC, self.a)
        self.assertIn("reserved", an.rename(self.a, 13, 5, "class")["error"])
        self.assertIn("not a valid name", an.rename(self.a, 13, 5, "2x")["error"])
        self.assertIn("would cause", an.rename(self.a, 13, 5, "d")["error"])   # clashes with d

    def test_outline(self):
        names = [s.name for s in Analysis(SRC, self.a).outline()]
        self.assertEqual(names[:3], ["Triage", "Child", "dose"])


class QuickFixes(Folder):
    def fixes(self, src):
        an = Analysis(src, self.a)
        out = []
        for d in an.diagnostics:
            out += [f.as_dict() for f in an.quick_fixes(d)]
        return out

    def apply(self, src, fx):
        lines = src.split("\n")
        s = lines[fx["line"] - 1]
        lines[fx["line"] - 1] = s[:fx["col"] - 1] + fx["new"] + s[fx["end"] - 1:]
        return "\n".join(lines)

    def test_unit_typo(self):
        src = "kg w = 3 kgg;\necho w;\n"
        fx = self.fixes(src)
        self.assertEqual(fx[0]["new"], "kg")
        self.assertEqual(Analysis(self.apply(src, fx[0]), self.a).diagnostics, [])

    def test_missing_switch_case(self):
        src = "enum T { a, b, c }\nT t = T.a;\nswitch (t) { case a -> echo 1; }\n"
        fx = self.fixes(src)
        self.assertTrue(fx, "expected a fix for the missing cases")
        fixed = self.apply(src, fx[0])
        self.assertNotIn("MissingCase", [d.kind for d in Analysis(fixed, self.a).diagnostics])

    def test_print_leak_gets_pseudonymize(self):
        src = 'class P { confidential String name; }\nvar p = new P(name: "Ama");\necho p.name;\n'
        titles = [f["title"] for f in self.fixes(src)]
        self.assertTrue(any("pseudonymize" in t for t in titles), titles)


# ---- language server ----------------------------------------------------------------------
class LanguageServer(Folder):
    def setUp(self):
        super().setUp()
        self.p = subprocess.Popen([sys.executable, "-m", "pulse", "lsp"], cwd=ROOT, env=env(),
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

    def tearDown(self):
        if self.p.poll() is None:
            self.p.kill()
        self.p.stdout.close()
        self.p.stdin.close()
        self.p.wait()
        super().tearDown()

    def send(self, m):
        b = json.dumps(m).encode()
        self.p.stdin.write(b"Content-Length: %d\r\n\r\n" % len(b) + b)
        self.p.stdin.flush()

    def recv(self):
        h = {}
        while True:
            line = self.p.stdout.readline().decode().strip()
            if not line:
                break
            k, v = line.split(":", 1)
            h[k.lower()] = v.strip()
        return json.loads(self.p.stdout.read(int(h["content-length"])))

    def req(self, i, method, params):
        self.send({"jsonrpc": "2.0", "id": i, "method": method, "params": params})
        while True:
            m = self.recv()
            if m.get("id") == i:
                return m

    def test_session(self):
        from pulse.lsp import path_to_uri
        uri = path_to_uri(self.a)
        init = self.req(1, "initialize", {"capabilities": {}})
        caps = init["result"]["capabilities"]
        for cap in ("definitionProvider", "referencesProvider", "renameProvider", "codeActionProvider"):
            self.assertTrue(caps.get(cap), cap)
        self.send({"jsonrpc": "2.0", "method": "initialized", "params": {}})
        text = SRC.replace("c.describe()", "c.descrbe()")      # an error, but the code can still be read
        self.send({"jsonrpc": "2.0", "method": "textDocument/didOpen",
                   "params": {"textDocument": {"uri": uri, "languageId": "pulse", "version": 1, "text": text}}})
        td = {"uri": uri}
        d = self.req(2, "textDocument/definition", {"textDocument": td, "position": {"line": 13, "character": 13}})
        self.assertEqual(d["result"]["range"]["start"]["line"], 12)
        refs = self.req(3, "textDocument/references", {"textDocument": td, "position": {"line": 12, "character": 4},
                                                      "context": {"includeDeclaration": True}})
        self.assertEqual(len(refs["result"]), 3)
        r = self.req(4, "textDocument/rename", {"textDocument": td, "position": {"line": 12, "character": 4}, "newName": "kid"})
        self.assertEqual(len(r["result"]["changes"][uri]), 3)
        bad = self.req(5, "textDocument/rename", {"textDocument": td, "position": {"line": 12, "character": 4}, "newName": "class"})
        self.assertIn("error", bad)
        acts = self.req(6, "textDocument/codeAction", {"textDocument": td, "range": {"start": {"line": 15, "character": 0},
                        "end": {"line": 15, "character": 20}}, "context": {"diagnostics": []}})
        self.assertTrue(any("describe" in a["title"] for a in acts["result"]), acts)
        syms = self.req(7, "textDocument/documentSymbol", {"textDocument": td})
        self.assertIn("Child", [s["name"] for s in syms["result"]])
        self.req(8, "shutdown", None)
        self.send({"jsonrpc": "2.0", "method": "exit"})
        self.assertEqual(self.p.wait(10), 0)


# ---- debugger ----------------------------------------------------------------------------
class DebuggerJson(Folder):
    def test_breakpoint_step_variables_evaluate(self):
        p = subprocess.Popen([sys.executable, "-m", "pulse", "debug", self.dbg, "--json", "-b", "7"], cwd=self.dir,
                             env=env(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        events = []

        def ev():
            line = p.stdout.readline()
            if not line:
                self.fail("debugger ended early: " + p.stderr.read())
            e = json.loads(line)
            events.append(e)
            return e

        def cmd(c):
            p.stdin.write(json.dumps(c) + "\n")
            p.stdin.flush()

        try:
            self.assertEqual(ev()["event"], "started")
            st = ev()
            self.assertEqual((st["event"], st["line"]), ("stopped", 7))
            self.assertEqual([f["name"] for f in st["frames"]], ["dose", "program"])
            prog = {v["name"]: v["value"] for s in st["scopes"] if s["scope"] == "Program" for v in s["variables"]}
            self.assertNotIn("Ama", prog["c"])                    # confidential fields stay hidden
            cmd({"cmd": "evaluate", "expr": "weight * 2"})
            self.assertEqual(ev()["value"], "32 kg")
            cmd({"cmd": "evaluate", "expr": "c.name"})
            self.assertNotIn("Ama", ev()["value"])
            cmd({"cmd": "next"})
            self.assertEqual(ev()["line"], 8)
            cmd({"cmd": "breakpoints", "lines": []})
            self.assertEqual(ev()["event"], "breakpoints")
            cmd({"cmd": "continue"})
            while ev()["event"] != "exited":
                pass
            self.assertEqual(events[-1]["code"], 0)
        finally:
            p.kill()
            p.wait()
            p.stdout.close()
            p.stdin.close()
            p.stderr.close()

    def test_breakpoint_on_blank_line_moves_down(self):
        from pulse.debugger import Debugger, prepare
        prog, syms, interp, src, _ = prepare(self.dbg, None, lambda t: None, None)
        dbg = Debugger(interp, syms, self.dbg, lambda st: {"cmd": "continue"})
        dbg.prog_items = prog.items
        self.assertEqual(dbg.set_breakpoints([5, 7, 400]), [7, 7, None])


class DebugAdapter(Folder):
    def test_vscode_session(self):
        p = subprocess.Popen([sys.executable, "-m", "pulse", "dap"], cwd=ROOT, env=env(), stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        q = queue.Queue()
        seq = [0]

        def send(command, args=None):
            seq[0] += 1
            b = json.dumps({"seq": seq[0], "type": "request", "command": command, "arguments": args or {}}).encode()
            p.stdin.write(b"Content-Length: %d\r\n\r\n" % len(b) + b)
            p.stdin.flush()

        def reader():
            while True:
                h = {}
                while True:
                    line = p.stdout.readline()
                    if not line:
                        q.put(None)
                        return
                    line = line.decode().strip()
                    if not line:
                        break
                    k, v = line.split(":", 1)
                    h[k.lower()] = v.strip()
                q.put(json.loads(p.stdout.read(int(h["content-length"]))))

        def until(pred):
            while True:
                m = q.get(timeout=15)
                self.assertIsNotNone(m, "adapter ended early")
                if pred(m):
                    return m

        threading.Thread(target=reader, daemon=True).start()
        try:
            send("initialize", {"adapterID": "pulse"})
            until(lambda m: m.get("event") == "initialized")
            send("launch", {"program": self.dbg})
            until(lambda m: m.get("command") == "launch")
            send("setBreakpoints", {"source": {"path": self.dbg}, "breakpoints": [{"line": 7}, {"line": 400}]})
            bp = until(lambda m: m.get("command") == "setBreakpoints")
            self.assertEqual([b["verified"] for b in bp["body"]["breakpoints"]], [True, False])
            send("configurationDone")
            st = until(lambda m: m.get("event") == "stopped")
            self.assertEqual(st["body"]["reason"], "breakpoint")
            send("stackTrace", {"threadId": 1})
            stack = until(lambda m: m.get("command") == "stackTrace")
            self.assertEqual(stack["body"]["stackFrames"][0]["line"], 7)
            send("evaluate", {"expression": "weight / 1 kg", "frameId": 1})
            self.assertEqual(until(lambda m: m.get("command") == "evaluate")["body"]["result"], "16")
            send("setBreakpoints", {"source": {"path": self.dbg}, "breakpoints": []})
            until(lambda m: m.get("command") == "setBreakpoints")
            send("continue", {"threadId": 1})
            until(lambda m: m.get("event") == "terminated")
            send("disconnect")
            until(lambda m: m.get("command") == "disconnect")
            self.assertEqual(p.wait(10), 0)
        finally:
            if p.poll() is None:
                p.kill()
            p.wait()
            p.stdin.close()
            p.stdout.close()


# ---- Argon ------------------------------------------------------------------------------
class ArgonTools(Folder):
    def setUp(self):
        super().setUp()
        from pulse.argon.server import Argon
        self.app = Argon(self.dir)

    def tearDown(self):
        for s in list(getattr(self.app, "_debug", {}).values()):
            s.stop()
        shutil.rmtree(self.app.bin, ignore_errors=True)
        super().tearDown()

    def test_definition_references_rename(self):
        r = self.app.nav_definition("a.pulse", SRC, 14, 14)
        self.assertEqual((r["loc"]["file"], r["loc"]["line"]), ("a.pulse", 13))
        r = self.app.nav_references("a.pulse", SRC, 13, 5)
        self.assertEqual(len(r["refs"]), 3)
        self.assertTrue(r["refs"][0]["decl"])
        r = self.app.nav_rename("a.pulse", SRC, 13, 5, "kid")
        self.assertEqual(r["count"], 3)
        self.assertIn("var kid", r["files"]["a.pulse"])
        self.assertIn("error", self.app.nav_rename("a.pulse", SRC, 13, 5, "while"))

    def test_rename_across_files(self):
        with open(os.path.join(self.dir, "lib.pulse"), "w") as fh:
            fh.write("function mg half(mg x) { return x / 2; }\n")
        main = 'import "lib.pulse";\necho half(10 mg);\n'
        r = self.app.nav_rename("main.pulse", main, 2, 7, "halve")
        self.assertEqual(sorted(r["files"]), ["lib.pulse", "main.pulse"])
        self.assertIn("function mg halve", r["files"]["lib.pulse"])

    def test_fixes(self):
        r = self.app.nav_fixes("a.pulse", "kg w = 3 kgg;\n")
        self.assertEqual(r["problems"][0]["fixes"][0]["new"], "kg")

    def test_debug_session(self):
        did = self.app.debug_start("dbg.pulse", [7])["id"]
        since, seen, deadline = 0, [], time.time() + 20
        while time.time() < deadline:
            r = self.app.debug_poll(did, since)
            since = r["next"]
            for e in r["events"]:
                seen.append(e)
                if e["event"] == "stopped":
                    self.assertEqual(e["file"], "dbg.pulse")          # relative, so the page can open it
                    self.app.debug_cmd(did, {"cmd": "continue"})
            if r["closed"]:
                break
        kinds = [e["event"] for e in seen]
        self.assertEqual(kinds.count("stopped"), 2)                   # the loop calls dose twice
        self.assertIn({"event": "output", "text": "480 mg"}, seen)
        self.assertEqual(kinds[-1], "exited")

    def test_debug_rejects_unknown_commands(self):
        from pulse.argon.ide import ApiProblem
        did = self.app.debug_start("dbg.pulse", [])["id"]
        with self.assertRaises(ApiProblem):
            self.app.debug_cmd(did, {"cmd": "rm -rf"})

    @unittest.skipUnless(shutil.which("git"), "git is not installed")
    def test_git_flow(self):
        from pulse.argon.ide import ApiProblem
        os.environ.setdefault("GIT_AUTHOR_NAME", "Test")
        os.environ.setdefault("GIT_AUTHOR_EMAIL", "test@example.com")
        os.environ.setdefault("GIT_COMMITTER_NAME", "Test")
        os.environ.setdefault("GIT_COMMITTER_EMAIL", "test@example.com")
        self.assertEqual(self.app.git_status(), {"repo": False})
        st = self.app.git_init()
        self.assertTrue(st["repo"])
        self.assertEqual(sorted(f["path"] for f in st["files"]), ["a.pulse", "dbg.pulse"])
        st = self.app.git_stage(["a.pulse"])
        self.assertEqual({f["path"]: f["staged"] for f in st["files"]}, {"a.pulse": True, "dbg.pulse": False})
        self.assertIn("+enum Triage", self.app.git_diff("a.pulse", True)["diff"])
        self.assertIn("+class Child", self.app.git_diff("dbg.pulse", False)["diff"])   # new file
        st = self.app.git_unstage(["a.pulse"])
        self.assertFalse(any(f["staged"] for f in st["files"]))
        with self.assertRaises(ApiProblem):
            self.app.git_commit("   ")
        self.app.git_stage(["a.pulse", "dbg.pulse"])
        r = self.app.git_commit("First version")
        self.assertIn("First version", r["committed"])
        self.assertEqual(r["status"]["files"], [])
        self.assertEqual(self.app.git_log()["commits"][0]["subject"], "First version")
        with open(self.a, "a") as fh:
            fh.write("echo 1;\n")
        st = self.app.git_status()
        self.assertEqual([(f["path"], f["work"]) for f in st["files"]], [("a.pulse", "M")])
        with self.assertRaises(ApiProblem) as cm:
            self.app.git_push()
        self.assertIn("no remote", str(cm.exception))
        with self.assertRaises(Exception):              # outside the project folder
            self.app.git_stage(["../outside.txt"])


if __name__ == "__main__":
    unittest.main()
