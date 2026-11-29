"""v2.6: AI inside the editor, the agent in the terminal, live preview, and what models cost.

Ask AI edits (checked by Pulse, retried once on new errors), suggestions as you type, the spending
meter and limit, the agent's preview tool (pulse app / pulse serve for real), the IDE's preview
routes, `pulse agent`, and token counts from both wire formats."""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pulse import llm  # noqa: E402

APP = """class Child {
    kg weight;
    int age;
}
var c = form(Child);
echo "Dose: " + (c.weight * 15 mg/kg);
"""
API = """api function max_daily(kg weight): mg {
    return weight * 60 mg/kg;
}
"""


def call(tool, **args):
    return {"name": tool, "args": args}


class Base(unittest.TestCase):
    def setUp(self):
        from pulse.argon.server import Argon
        self.env_backup = dict(os.environ)
        self.dir = tempfile.mkdtemp(prefix="pulse-v26-")
        os.environ["PULSE_REGISTRY"] = os.path.join(self.dir, "reg")     # never the real registry
        self.proj = os.path.join(self.dir, "clinic")
        os.makedirs(self.proj)
        files = {"pulse.json": '{"name": "clinic", "version": "0.1.0", "dependencies": {}}',
                 "ward.pulse": "kg w = 16 kg;\necho w;\n", "app.pulse": APP, "api.pulse": API}
        for name, text in files.items():
            with open(os.path.join(self.proj, name), "w") as fh:
                fh.write(text)
        self.app = Argon(self.proj)
        self.n = 0

    def tearDown(self):
        for s in list(self.app._agents().values()):
            s.close()
        self.app.preview_stop()
        shutil.rmtree(self.app.bin, ignore_errors=True)
        os.environ.clear()
        os.environ.update(self.env_backup)
        shutil.rmtree(self.dir, ignore_errors=True)

    def script(self, turns):
        self.n += 1
        path = os.path.join(self.dir, f"script{self.n}.json")
        with open(path, "w") as fh:
            json.dump(turns, fh)
        os.environ["PULSE_AGENT_SCRIPT"] = path

    def run_agent(self, turns, budget=None, on_action=None, timeout=60):
        self.script(turns)
        aid = self.app.agent_start("script", "", "review", "go", budget)["id"]
        s = self.app.agent(aid)
        events, since, deadline = [], 0, time.time() + timeout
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


# ---- prices and token counts -------------------------------------------------------------------
class Prices(unittest.TestCase):
    def test_known_and_unknown_prices(self):
        self.assertEqual(llm.price_of("claude", "claude-opus-5-5")[:2], (4.00, 20.00))
        self.assertEqual(llm.price_of("ollama", "qwen"), (0.0, 0.0, 0.0, 0.0))
        old = os.environ.pop("PULSE_AGENT_PRICE", None)
        try:
            self.assertIsNone(llm.price_of("openai", "some-model"))
            os.environ["PULSE_AGENT_PRICE"] = "1.5,6"
            self.assertEqual(llm.price_of("openai", "some-model")[:2], (1.5, 6.0))
        finally:
            os.environ.pop("PULSE_AGENT_PRICE", None)
            if old is not None:
                os.environ["PULSE_AGENT_PRICE"] = old
        cost = llm.cost_of({"input": 1_000_000, "output": 100_000, "cache_read": 1_000_000}, llm.PRICES["claude-opus-5-5"])
        self.assertAlmostEqual(cost, 4.0 + 2.0 + 0.2)
        self.assertIsNone(llm.cost_of({"input": 5}, None))


class Block:
    def __init__(self, **kw):
        self.__dict__.update(kw)


class FakeMessages:
    def __init__(self, text="ok"):
        self.calls, self.text = [], text

    def create(self, **kw):
        self.calls.append(kw)
        return Block(stop_reason="end_turn", content=[Block(type="text", text=self.text)],
                     usage=Block(input_tokens=100, output_tokens=20, cache_read_input_tokens=1000, cache_creation_input_tokens=0))


class ClaudeUsage(unittest.TestCase):
    def test_usage_and_plain_requests(self):
        client = Block(beta=Block(messages=FakeMessages()))
        conv = llm.ClaudeConversation(client, "claude-haiku-5-5", "SYS", [], effort="low", max_tokens=2048)
        conv.add_user("hi")
        t = conv.step()
        self.assertEqual(t.usage, {"input": 100, "output": 20, "cache_read": 1000, "cache_write": 0})
        sent = client.beta.messages.calls[0]
        self.assertNotIn("tools", sent)                 # no tools: none are sent
        self.assertNotIn("fallbacks", sent)             # Haiku has no server-side fallback
        self.assertEqual(sent["output_config"], {"effort": "low"})
        self.assertEqual(sent["max_tokens"], 2048)
        client = Block(beta=Block(messages=FakeMessages()))
        conv = llm.ClaudeConversation(client, "claude-opus-5-5", "SYS", [llm.Tool("x", "x", {"type": "object"})])
        conv.add_user("hi")
        conv.step()
        self.assertEqual(client.beta.messages.calls[0]["fallbacks"], "default")
        self.assertEqual(client.beta.messages.calls[0]["output_config"], {"effort": "high"})


class FakeOpenAI(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        out = json.dumps({"choices": [{"finish_reason": "stop", "message": {"content": "hi"}}],
                          "usage": {"prompt_tokens": 50, "completion_tokens": 7,
                                    "prompt_tokens_details": {"cached_tokens": 30}}}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


class OpenAIUsage(unittest.TestCase):
    def test_usage(self):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeOpenAI)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            p = llm.OpenAIProvider(f"http://127.0.0.1:{srv.server_address[1]}/v1", None, "tiny", "Local")
            conv = p.conversation("SYS", [])
            conv.add_user("hi")
            self.assertEqual(conv.step().usage, {"input": 20, "output": 7, "cache_read": 30})
        finally:
            srv.shutdown()


# ---- the agent: spending and preview -----------------------------------------------------------
class AgentSpending(Base):
    def test_usage_is_counted_and_shown(self):
        s, ev = self.run_agent([{"text": "hello", "usage": {"input": 1000, "output": 100}}], budget=2)
        usage = [e for e in ev if e["type"] == "usage"]
        self.assertEqual(usage[-1]["tokens"], 1100)
        self.assertEqual(usage[-1]["budget"], 2.0)
        row = self.app.agent_list()["agents"][0]
        self.assertEqual(row["spend"]["tokens"], 1100)
        self.assertEqual(self.app.ai_usage()["agents"]["tokens"], 1100)

    def test_limit_stops_and_can_be_raised(self):
        turns = [{"calls": [call("list_files")], "usage": {"input": 1_000_000, "output": 0}},
                 {"calls": [call("list_files")], "usage": {"input": 1_000_000, "output": 0}},
                 {"text": "done"}]
        self.script(turns)
        aid = self.app.agent_start("script", "", "review", "", 1)["id"]
        s = self.app.agent(aid)
        s.price = llm.PRICES["claude-opus-5-5"]        # $4 per million input tokens
        s.send("go")
        deadline = time.time() + 30
        while time.time() < deadline and not any(e["type"] == "limit" for e in s.events):
            time.sleep(0.05)
        limit = [e for e in s.events if e["type"] == "limit"]
        self.assertTrue(limit, s.events)
        self.assertAlmostEqual(limit[0]["cost"], 4.0)
        self.assertIn("Spending limit", self.app.agent_list()["agents"][0]["last"])
        self.assertEqual(self.app.agent_budget(aid, "")["budget"], None)          # no limit
        with self.assertRaises(Exception):
            self.app.agent_budget(aid, "lots")
        with self.assertRaises(Exception):
            self.app.agent_start("script", "", "review", "x", "much")

    def test_preview_tool_app_and_api(self):
        s, ev = self.run_agent([
            {"calls": [call("preview", path="app.pulse", mode="app", answers=[{"weight": "16", "age": "4"}]),
                       call("preview", path="api.pulse", mode="api", calls=[{"function": "max_daily", "args": {"weight": "16 kg"}}]),
                       call("preview", path="ward.pulse", mode="web")]},
            {"text": "ok"}], timeout=300)                 # starting servers is slow on some machines (macOS CI)
        done = [e for e in ev if e["type"] == "tool_done" and e["name"] == "preview"]
        self.assertIn("Dose: 240 mg", done[0]["summary"])
        self.assertIn("960", done[1]["summary"])
        self.assertFalse(done[2]["ok"] and "did not start" not in done[2]["summary"])
        arts = [e for e in ev if e["type"] == "artifact" and e["kind"] == "preview"]
        self.assertTrue(arts[0]["ok"] and arts[1]["ok"])

    def test_preview_never_gets_ai_keys(self):
        from pulse.argon.preview import agent_env
        env = agent_env({"ANTHROPIC_API_KEY": "sk-x", "OPENAI_API_KEY": "o", "PATH": "/bin"})
        self.assertEqual(env, {"PATH": "/bin"})


# ---- AI in the editor ---------------------------------------------------------------------------
class EditorAI(Base):
    def test_edit_is_checked_and_retried_on_new_errors(self):
        text = "kg w = 16 kg;\necho w;\n"
        start = text.index("echo")
        self.script([{"text": "```pulse\necho w * 2 kgg;\n```", "usage": {"input": 10, "output": 5}},
                     {"text": "```pulse\necho w * 2;\n```", "usage": {"input": 10, "output": 5}}])
        r = self.app.ai_edit("ward.pulse", text, start, len(text), "double it", "script")
        self.assertTrue(r["retried"])
        self.assertEqual(r["text"], "kg w = 16 kg;\necho w * 2;\n")
        self.assertEqual(r["check"]["errors"], 0)
        self.assertIn("+echo w * 2;", r["diff"])
        self.assertEqual(r["usage"]["editor"]["calls"], 2)
        self.assertEqual(open(os.path.join(self.proj, "ward.pulse")).read(), text)    # nothing saved

    def test_edit_needs_an_instruction_and_a_service(self):
        with self.assertRaises(Exception):
            self.app.ai_edit("ward.pulse", "x", 0, 0, " ", "script")
        with self.assertRaises(Exception):
            self.app.ai_edit("ward.pulse", "x", 0, 0, "do it", "")

    def test_suggestion(self):
        text = "kg w = 16 kg;\necho "
        self.script([{"text": "echo w * 2;"}])
        r = self.app.ai_complete("ward.pulse", text, len(text), "script")
        self.assertEqual(r["suggestion"], "w * 2;")                  # the repeated start is dropped
        self.script([{"text": "a\nb\nc\nd\ne\nf\ng\nh\ni\nj"}])
        r = self.app.ai_complete("ward.pulse", "", 0, "script")
        self.assertEqual(len(r["suggestion"].split("\n")), 8)

    def test_quick_model_for_claude(self):
        from pulse.argon import assist
        self.assertEqual(assist.QUICK_MODELS["claude"], "claude-haiku-5-5")


# ---- the IDE's preview ------------------------------------------------------------------------
class IdePreview(Base):
    def test_api_preview_routes(self):
        st = self.app.preview_start("api.pulse", "api")
        self.assertTrue(st["running"])
        self.assertEqual(self.app.preview_list()["functions"][0]["name"], "max_daily")
        r = self.app.preview_call("max_daily", {"weight": "16 kg"})
        self.assertEqual((r["status"], r["reply"]["result"]["value"]), (200, 960))
        r = self.app.preview_call("max_daily", {"weight": "110 cm"})
        self.assertFalse(r["reply"]["ok"])
        self.assertFalse(self.app.preview_stop()["running"])
        with self.assertRaises(Exception):
            self.app.preview_list()

    def test_broken_program_reports_why(self):
        with open(os.path.join(self.proj, "bad.pulse"), "w") as fh:
            fh.write("kg w = 1 kgg;\n")
        with self.assertRaises(Exception) as cm:
            self.app.preview_start("bad.pulse", "app")
        self.assertIn("did not start", str(cm.exception))

    def test_page_allows_local_frames_only(self):
        src = open(os.path.join(ROOT, "pulse", "argon", "server.py")).read()
        self.assertIn("frame-src http://127.0.0.1:* http://localhost:*", src)
        page = open(os.path.join(ROOT, "pulse", "argon", "static", "index.html")).read()
        for needle in ('id="btn-ai"', 'id="preview-view"', 'id="ag-limit"', 'id="ag-spend"', 'id="st-ai"', 'src="ai.js"'):
            self.assertIn(needle, page)


# ---- pulse agent in the terminal ------------------------------------------------------------------
class TerminalAgentTest(Base):
    def test_terminal_session(self):
        from pulse.argon.terminal_agent import run
        self.script([{"calls": [call("edit_file", path="ward.pulse", old_text="echo w;", new_text="echo w * 2;"),
                                call("library_remove", name="bmi")], "usage": {"input": 100, "output": 10}},
                     {"calls": [call("finish", summary="Doubled it.")]}])
        answers = iter(["n", "a", ""])
        lines = []
        code = run(self.proj, "double the echo", "script", None, False, 1.0,
                   inp=lambda prompt: (lines.append(prompt), next(answers))[1], out=lines.append)
        self.assertEqual(code, 0)
        self.assertEqual(open(os.path.join(self.proj, "ward.pulse")).read(), "kg w = 16 kg;\necho w * 2;\n")
        joined = "\n".join(map(str, lines))
        self.assertIn("Approve?", joined)
        self.assertIn("Doubled it.", joined)
        self.assertIn("accepted", joined)
        self.assertIn("110 tokens", joined)

    def test_cli_help_and_missing_key(self):
        env = {k: v for k, v in os.environ.items() if not k.endswith(("_API_KEY", "AUTH_TOKEN"))}
        env["PYTHONPATH"] = ROOT
        r = subprocess.run([sys.executable, "-m", "pulse", "agent", "--help"], capture_output=True, text=True, env=env)
        self.assertIn("--limit", r.stdout)
        r = subprocess.run([sys.executable, "-m", "pulse", "agent", "x", "--provider", "claude", "--dir", self.proj],
                           capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(r.returncode, 1)
        self.assertIn("ANTHROPIC_API_KEY", r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
