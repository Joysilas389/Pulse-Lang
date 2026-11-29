"""v2.4: the Argon coding agent and the library life cycle.

pulse lib new / lib check / publish / retire; the model services (keys stay on the server);
both wire formats (Claude through the SDK, OpenAI-compatible over HTTP); and the agent session:
Pulse-only writes into a private copy, every change checked, accept/reject, approvals."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pulse import packages as P  # noqa: E402
from pulse import llm  # noqa: E402


def quiet(*a):
    pass


class Temp(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="pulse-v24-")
        self.env_backup = dict(os.environ)

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self.env_backup)
        shutil.rmtree(self.dir, ignore_errors=True)


# ---- library life cycle ---------------------------------------------------------------------
class LibraryLifeCycle(Temp):
    def setUp(self):
        super().setUp()
        self.proj = os.path.join(self.dir, "clinic")
        os.makedirs(self.proj)
        P.init_project(self.proj)
        self.reg = os.path.join(self.dir, "reg")
        os.makedirs(os.path.join(self.reg, "packages"))
        P.build_index(self.reg)
        os.environ["PULSE_REGISTRY"] = self.reg

    def test_new_check_install_remove(self):
        folder = P.new_library(os.path.join(self.proj, "libs"), "apgar", "Apgar score")
        self.assertEqual(P.check_library(folder), [])
        P.install(self.proj, folder, out=quiet)
        self.assertIn("apgar", P.installed(self.proj))
        P.remove(self.proj, "apgar", out=quiet)
        self.assertNotIn("apgar", P.installed(self.proj))

    def test_check_finds_failing_tests_and_statements(self):
        folder = P.new_library(os.path.join(self.proj, "libs"), "apgar", "Apgar score")
        with open(os.path.join(folder, "apgar_test.pulse"), "a") as fh:
            fh.write('test "wrong" { assert 1 == 2; }\n')
        with open(os.path.join(folder, "apgar.pulse"), "a") as fh:
            fh.write('echo "runs on import";\n')
        problems = "\n".join(P.check_library(folder))
        self.assertIn("tests failed", problems)
        self.assertIn("may only declare things", problems)

    def test_publish_then_install_from_registry(self):
        folder = P.new_library(os.path.join(self.proj, "libs"), "apgar", "Apgar score")
        P.publish(folder, self.reg, out=quiet)
        self.assertIn("apgar", P.available())
        with self.assertRaises(P.PackageError) as cm:                  # versions never change
            P.publish(folder, self.reg, out=quiet)
        self.assertIn("0.1.1", str(cm.exception))
        P.install(self.proj, "apgar", out=quiet)
        self.assertEqual(P.installed(self.proj)["apgar"]["version"], "0.1.0")

    def test_broken_library_is_not_published(self):
        folder = P.new_library(os.path.join(self.proj, "libs"), "apgar", "Apgar score")
        with open(os.path.join(folder, "apgar.pulse"), "w") as fh:
            fh.write("kg x = 3 kgg;\n")
        with self.assertRaises(P.PackageError):
            P.publish(folder, self.reg, out=quiet)
        self.assertFalse(os.path.exists(os.path.join(self.reg, "packages", "apgar")))

    def test_retire_version_and_library(self):
        folder = P.new_library(os.path.join(self.proj, "libs"), "apgar", "Apgar score")
        P.publish(folder, self.reg, out=quiet)
        meta_path = os.path.join(folder, P.LIB_MANIFEST)
        meta = json.load(open(meta_path))
        meta["version"] = "0.2.0"
        json.dump(meta, open(meta_path, "w"))
        P.publish(folder, self.reg, out=quiet)
        P.retire("apgar@0.2.0", "wrong 5-minute score", "apgar2", self.reg, out=quiet)
        P.install(self.proj, "apgar", out=quiet)                          # skips the retired 0.2.0
        self.assertEqual(P.installed(self.proj)["apgar"]["version"], "0.1.0")
        lines = []
        P.install(self.proj, "apgar@0.2.0", out=lines.append)             # by name: works, with a warning
        self.assertTrue(any("retired" in ln and "apgar2" in ln for ln in lines), lines)
        P.retire("apgar", "replaced by apgar2", None, self.reg, out=quiet)
        with self.assertRaises(P.PackageError) as cm:
            P.install(self.proj, "apgar", out=quiet)
        self.assertIn("retired", str(cm.exception))
        P.retire("apgar", "", None, self.reg, undo=True, out=quiet)
        P.retire("apgar@0.2.0", "", None, self.reg, undo=True, out=quiet)
        P.install(self.proj, "apgar", out=quiet)
        self.assertEqual(P.installed(self.proj)["apgar"]["version"], "0.2.0")
        with self.assertRaises(P.PackageError):
            P.retire("apgar", "  ", None, self.reg, out=quiet)           # a reason is required

    def test_cli(self):
        env = dict(os.environ, PYTHONPATH=ROOT)
        run = lambda *a: subprocess.run([sys.executable, "-m", "pulse", *a], cwd=self.proj, env=env,
                                        capture_output=True, text=True)
        r = run("lib", "new", "gcs", "-d", "Glasgow Coma Scale")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(run("lib", "check", "libs/gcs").returncode, 0)
        self.assertEqual(run("publish", "libs/gcs").returncode, 0)
        r = run("retire", "gcs@0.1.0", "--reason", "test")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("retired", run("libs").stdout)


# ---- model services ---------------------------------------------------------------------------
class Providers(Temp):
    def test_keys_never_leave_the_server(self):
        os.environ["OPENAI_API_KEY"] = "sk-test-SECRET-123"
        info = json.dumps(llm.provider_info())
        self.assertNotIn("SECRET", info)
        openai = next(p for p in llm.provider_info() if p["id"] == "openai")
        self.assertTrue(openai["has_key"])

    def test_missing_key_says_how_to_set_it(self):
        os.environ.pop("GROQ_API_KEY", None)
        with self.assertRaises(llm.LLMError) as cm:
            llm.make_provider("groq", "some-model")
        self.assertIn("export GROQ_API_KEY", str(cm.exception))

    def test_internet_service_must_use_https(self):
        with self.assertRaises(llm.LLMError):
            llm._http_json("http://example.com/v1/chat/completions", {}, None)

    def test_scripted_provider_needs_the_environment(self):
        os.environ.pop("PULSE_AGENT_SCRIPT", None)
        with self.assertRaises(llm.LLMError):
            llm.make_provider("script", "/etc/passwd")


class FakeOpenAI(BaseHTTPRequestHandler):
    replies: list = []
    seen: list = []

    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeOpenAI.seen.append((self.path, self.headers.get("Authorization"), body))
        out = json.dumps(FakeOpenAI.replies.pop(0)).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


class OpenAIWire(Temp):
    def test_tool_round_trip(self):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeOpenAI)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            FakeOpenAI.seen = []
            FakeOpenAI.replies = [
                {"choices": [{"finish_reason": "tool_calls", "message": {"content": None, "tool_calls": [
                    {"id": "call_1", "type": "function", "function": {"name": "read_file", "arguments": "{\"path\": \"a.pulse\"}"}}]}}]},
                {"choices": [{"finish_reason": "stop", "message": {"content": "done"}}]},
            ]
            os.environ["PULSE_AGENT_BASE_URL"] = f"http://127.0.0.1:{srv.server_address[1]}/v1"
            os.environ["PULSE_AGENT_API_KEY"] = "local-key"
            conv = llm.make_provider("custom", "tiny").conversation("SYS", [llm.Tool("read_file", "read", {"type": "object"})])
            conv.add_user("hi")
            t = conv.step()
            self.assertEqual((t.stop, t.calls[0].name, t.calls[0].args), ("tools", "read_file", {"path": "a.pulse"}))
            conv.add_results([("call_1", "1| kg w = 1 kg;", False)])
            t = conv.step()
            self.assertEqual((t.stop, t.text), ("end", "done"))
            path, auth, body = FakeOpenAI.seen[1]
            self.assertEqual(path, "/v1/chat/completions")
            self.assertEqual(auth, "Bearer local-key")
            self.assertEqual(body["messages"][0], {"role": "system", "content": "SYS"})
            self.assertEqual(body["messages"][2]["tool_calls"][0]["id"], "call_1")
            self.assertEqual(body["messages"][3], {"role": "tool", "tool_call_id": "call_1", "content": "1| kg w = 1 kg;"})
            self.assertEqual(body["tools"][0]["function"]["name"], "read_file")
        finally:
            srv.shutdown()


class ClaudeWire(unittest.TestCase):
    def test_request_shape(self):
        class Block:
            def __init__(self, **kw):
                self.__dict__.update(kw)

        class Messages:
            def __init__(self):
                self.calls = []

            def create(self, **kw):
                self.calls.append(kw)
                if len(self.calls) == 1:
                    return Block(stop_reason="tool_use", content=[
                        Block(type="thinking", thinking=""), Block(type="text", text="Reading."),
                        Block(type="tool_use", id="tu_1", name="read_file", input={"path": "a.pulse"})])
                return Block(stop_reason="end_turn", content=[Block(type="text", text="Done.")])

        class Client:
            def __init__(self):
                self.beta = Block(messages=Messages())

        client = Client()
        conv = llm.ClaudeConversation(client, "claude-opus-5-5", "SYS", [llm.Tool("read_file", "read", {"type": "object"})])
        conv.add_user("hi")
        t = conv.step()
        self.assertEqual((t.stop, t.text, t.calls[0].id), ("tools", "Reading.", "tu_1"))
        conv.add_results([("tu_1", "file text", False)])
        self.assertEqual(conv.step().text, "Done.")
        first, second = client.beta.messages.calls
        self.assertEqual(first["model"], "claude-opus-5-5")
        self.assertEqual(first["fallbacks"], "default")
        self.assertIn("server-side-fallback-2026-07-01", first["betas"])
        self.assertEqual(first["system"][0]["cache_control"], {"type": "ephemeral"})
        self.assertNotIn("thinking", first)                       # adaptive by default; never disabled
        assistant = second["messages"][1]
        self.assertEqual(assistant["role"], "assistant")
        self.assertEqual(assistant["content"][0].type, "thinking")   # the reply is passed back unchanged
        self.assertEqual(second["messages"][2]["content"][0],
                         {"type": "tool_result", "tool_use_id": "tu_1", "content": "file text", "is_error": False})


# ---- the agent session -------------------------------------------------------------------------
class AgentSessions(Temp):
    def setUp(self):
        super().setUp()
        from pulse.argon.server import Argon
        self.proj = os.path.join(self.dir, "clinic")
        os.makedirs(self.proj)
        with open(os.path.join(self.proj, "pulse.json"), "w") as fh:
            fh.write('{"name": "clinic", "version": "0.1.0", "dependencies": {}}')
        with open(os.path.join(self.proj, "ward.pulse"), "w") as fh:
            fh.write("kg w = 16 kg;\necho w;\n")
        self.app = Argon(self.proj)

    def tearDown(self):
        for s in list(self.app._agents().values()):
            s.close()
        shutil.rmtree(self.app.bin, ignore_errors=True)
        super().tearDown()

    def start(self, turns, mode="review", task="go", on_action=None):
        path = os.path.join(self.dir, "script.json")
        with open(path, "w") as fh:
            json.dump(turns, fh)
        os.environ["PULSE_AGENT_SCRIPT"] = path
        aid = self.app.agent_start("script", "", mode, task)["id"]
        s = self.app.agent(aid)
        events, since, deadline = [], 0, time.time() + 60
        while time.time() < deadline:
            r = self.app.agent_poll(aid, since)
            since = r["next"]
            for e in r["events"]:
                events.append(e)
                if e["type"] == "action" and on_action:
                    on_action(s, e)
            if not r["busy"] and any(e["type"] == "status" and e["state"] == "idle" for e in events) and not r["events"]:
                break
        return s, events

    @staticmethod
    def call(tool, **args):
        return {"name": tool, "args": args}

    def test_review_mode_changes_nothing_until_accepted(self):
        s, ev = self.start([
            {"calls": [self.call("write_file", path="dose.pulse", content="function mg dose(kg w) { return w * 15 mgg/kg; }\n")]},
            {"calls": [self.call("edit_file", path="dose.pulse", old_text="mgg/kg", new_text="mg/kg"),
                       self.call("edit_file", path="ward.pulse", old_text="echo w;", new_text="echo w * 2;")]},
            {"calls": [self.call("finish", summary="done")]}])
        tool_out = [e["summary"] for e in ev if e["type"] == "tool_done"]
        self.assertIn("UnitError", tool_out[0])                        # the checker's verdict went back
        self.assertIn("passes every Pulse check", tool_out[1])
        self.assertFalse(os.path.exists(os.path.join(self.proj, "dose.pulse")))
        self.assertEqual(open(os.path.join(self.proj, "ward.pulse")).read(), "kg w = 16 kg;\necho w;\n")
        changes = {c["path"]: c for c in self.app.agent_changes(s.id)["changes"]}
        self.assertEqual(set(changes), {"dose.pulse", "ward.pulse"})
        self.assertIn("+echo w * 2;", changes["ward.pulse"]["diff"])
        self.app.agent_review(s.id, "accept", "dose.pulse")
        self.app.agent_review(s.id, "reject", "ward.pulse")
        self.assertTrue(os.path.exists(os.path.join(self.proj, "dose.pulse")))
        self.assertEqual(open(os.path.join(self.proj, "ward.pulse")).read(), "kg w = 16 kg;\necho w;\n")
        self.assertTrue(any(e["type"] == "artifact" and e["kind"] == "walkthrough" for e in ev))

    def test_pulse_only_and_inside_the_project(self):
        s, ev = self.start([{"calls": [
            self.call("write_file", path="hack.py", content="import os"),
            self.call("write_file", path="../outside.pulse", content="echo 1;"),
            self.call("read_file", path="../../etc/passwd"),
            self.call("write_file", path="pulse_modules/x/x.pulse", content="echo 1;"),
            self.call("delete_file", path="pulse.json"),
            self.call("nonexistent_tool")]}])
        done = [e for e in ev if e["type"] == "tool_done"]
        self.assertTrue(all(not e["ok"] for e in done), done)
        self.assertFalse(os.path.exists(os.path.join(self.dir, "outside.pulse")))
        self.assertEqual(self.app.agent_changes(s.id)["changes"], [])

    def test_auto_mode_applies_only_clean_changes(self):
        s, ev = self.start([{"calls": [
            self.call("write_file", path="good.pulse", content="kg w = 1 kg;\necho w;\n"),
            self.call("write_file", path="bad.pulse", content="kg w = 1 kgg;\n")]}], mode="auto")
        self.assertTrue(os.path.exists(os.path.join(self.proj, "good.pulse")))
        self.assertFalse(os.path.exists(os.path.join(self.proj, "bad.pulse")))
        st = {c["path"]: c["status"] for c in self.app.agent_changes(s.id)["changes"]}
        self.assertEqual(st, {"good.pulse": "accepted", "bad.pulse": "pending"})

    def test_editor_changes_are_not_overwritten_silently(self):
        s, ev = self.start([{"calls": [self.call("edit_file", path="ward.pulse", old_text="echo w;", new_text="echo w + 1 kg;")]}])
        with open(os.path.join(self.proj, "ward.pulse"), "w") as fh:
            fh.write("kg w = 16 kg;\necho \"mine\";\n")
        r = self.app.agent_review(s.id, "accept", "ward.pulse")
        self.assertIn("changed in the editor", r["results"][0]["error"])
        self.assertIn("mine", open(os.path.join(self.proj, "ward.pulse")).read())
        r = self.app.agent_review(s.id, "accept", "ward.pulse", force=True)
        self.assertTrue(r["results"][0].get("ok"))

    def test_tests_simulate_debug_and_libraries(self):
        os.environ["PULSE_REGISTRY"] = os.path.join(self.dir, "reg")     # never the real registry
        os.makedirs(os.path.join(self.dir, "reg", "packages"))
        P.build_index(os.path.join(self.dir, "reg"))
        s, ev = self.start([
            {"calls": [self.call("library_new", name="apgar", description="Apgar score")]},
            {"calls": [self.call("library_check", folder="libs/apgar"),
                       self.call("run_tests", path="libs/apgar/apgar_test.pulse"),
                       self.call("simulate", path="ward.pulse"),
                       self.call("debug", path="ward.pulse", line=2, expressions=["w * 2"])]},
            {"calls": [self.call("library_install", spec="libs/apgar")]},
            {"calls": [self.call("library_publish", folder="libs/apgar")]},
            {"calls": [self.call("finish", summary="ok")]}], on_action=lambda s, e: s.decide(e["id"], True))
        out = {e["name"]: e for e in ev if e["type"] == "tool_done"}
        self.assertTrue(out["library_check"]["ok"], out["library_check"])
        self.assertIn("1 passed", out["run_tests"]["summary"])
        self.assertIn("16 kg", out["simulate"]["summary"])
        self.assertIn("w * 2 = 32 kg", out["debug"]["summary"])
        self.assertTrue(out["library_install"]["ok"], out["library_install"])
        self.assertIn("apgar", P.installed(self.proj))
        actions = [e["kind"] for e in ev if e["type"] == "action"]
        self.assertEqual(actions, ["install", "publish"])
        self.assertTrue(out["library_publish"]["ok"], out["library_publish"])
        self.assertTrue(os.path.isdir(os.path.join(self.dir, "reg", "packages", "apgar", "0.1.0")))
        st = {c["path"]: c["status"] for c in self.app.agent_changes(s.id)["changes"]}
        self.assertEqual(set(st.values()), {"accepted"})              # approving the install accepted them

    def test_declined_action_and_stop(self):
        s, ev = self.start([{"calls": [self.call("library_remove", name="bmi")]}, {"text": "ok"}],
                           on_action=lambda s, e: s.decide(e["id"], False))
        done = [e for e in ev if e["type"] == "tool_done"][0]
        self.assertIn("said no", done["summary"])


class AgentRoutes(unittest.TestCase):
    def test_providers_route_hides_keys(self):
        from pulse.argon.server import Argon
        d = tempfile.mkdtemp()
        old = os.environ.get("MISTRAL_API_KEY")
        os.environ["MISTRAL_API_KEY"] = "mk-SECRET-xyz"
        try:
            app = Argon(d)
            self.assertNotIn("SECRET", json.dumps(app.agent_providers()))
            shutil.rmtree(app.bin, ignore_errors=True)
        finally:
            if old is None:
                os.environ.pop("MISTRAL_API_KEY", None)
            else:
                os.environ["MISTRAL_API_KEY"] = old
            shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
