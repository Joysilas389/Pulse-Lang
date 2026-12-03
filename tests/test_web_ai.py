"""Argon in the browser: Ask AI and the coding agent without the SDK, threads or sockets.

Claude over plain HTTPS (ClaudeHTTPConversation, also used on computers without the SDK); what is
sent from a web page (the browser header, never the key in a message); and the agent driven by
callbacks instead of a thread, the way the browser runs it, approvals included."""
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pulse import llm  # noqa: E402
from pulse.argon import agent as agent_mod  # noqa: E402
from pulse.argon import webapp  # noqa: E402

KEY = "sk-ant-test-not-a-real-key"


def reply(content, stop="end_turn"):
    return {"content": content, "stop_reason": stop,
            "usage": {"input_tokens": 10, "output_tokens": 5, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}}


class FakeAnthropic(BaseHTTPRequestHandler):
    replies: list = []
    seen: list = []

    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeAnthropic.seen.append((self.path, dict(self.headers), body))
        status, data = FakeAnthropic.replies.pop(0)
        out = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


class Env(unittest.TestCase):
    def setUp(self):
        self.env_backup = dict(os.environ)
        os.environ.pop("ANTHROPIC_AUTH_TOKEN", None)
        os.environ["ANTHROPIC_API_KEY"] = KEY

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self.env_backup)


class ClaudeOverHTTPS(Env):
    def test_the_request_matches_the_sdk_call(self):
        conv = llm.ClaudeHTTPConversation("claude-opus-5-5", "be careful", [llm.Tool("t", "a tool", {"type": "object"})], "medium", 1000)
        conv.add_user("hi")
        url, headers, data = conv.request()
        body = json.loads(data)
        self.assertEqual(url, "https://api.anthropic.com/v1/messages")
        self.assertEqual(headers["x-api-key"], KEY)
        self.assertEqual(headers["anthropic-version"], llm.ANTHROPIC_VERSION)
        self.assertEqual(headers["anthropic-beta"], llm.FALLBACK_BETA)
        self.assertNotIn("anthropic-dangerous-direct-browser-access", headers)
        self.assertEqual(body["fallbacks"], "default")
        self.assertEqual(body["output_config"], {"effort": "medium"})
        self.assertEqual(body["cache_control"], {"type": "ephemeral"})
        self.assertEqual(body["system"][0]["cache_control"], {"type": "ephemeral"})
        self.assertEqual(body["tools"][0]["input_schema"], {"type": "object"})
        self.assertNotIn("temperature", body)
        haiku = llm.ClaudeHTTPConversation("claude-haiku-5-5", "s", [])
        haiku.add_user("x")
        h, b = haiku.request()[1], json.loads(haiku.request()[2])
        self.assertNotIn("anthropic-beta", h)
        self.assertNotIn("fallbacks", b)
        self.assertNotIn("tools", b)

    def test_from_a_web_page_it_says_so(self):
        with mock.patch.object(llm, "IN_BROWSER", True):
            conv = llm.ClaudeProvider("claude-opus-5-5").conversation("s", [])
            self.assertIsInstance(conv, llm.ClaudeHTTPConversation)      # no SDK in the browser
            conv.add_user("x")
            self.assertEqual(conv.request()[1]["anthropic-dangerous-direct-browser-access"], "true")
            os.environ.pop("ANTHROPIC_API_KEY")
            with self.assertRaises(llm.LLMError) as cm:
                llm.ClaudeProvider("claude-opus-5-5").conversation("s", [])
            self.assertIn("Set key", str(cm.exception))
            self.assertNotIn("export", str(cm.exception))

    def test_a_round_trip_with_tools_and_errors(self):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeAnthropic)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            os.environ["ANTHROPIC_BASE_URL"] = f"http://127.0.0.1:{srv.server_address[1]}"
            FakeAnthropic.seen = []
            FakeAnthropic.replies = [
                (200, reply([{"type": "thinking", "thinking": "", "signature": "sig"},
                             {"type": "text", "text": "Reading it."},
                             {"type": "tool_use", "id": "tu_1", "name": "read_file", "input": {"path": "a.pulse"}}], "tool_use")),
                (200, reply([{"type": "text", "text": "Done."}])),
                (401, {"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}}),
            ]
            conv = llm.ClaudeHTTPConversation("claude-opus-5-5", "s", [])
            conv.add_user("read a.pulse")
            t = conv.step()
            self.assertEqual((t.text, t.stop, t.calls[0].name, t.calls[0].args), ("Reading it.", "tools", "read_file", {"path": "a.pulse"}))
            self.assertEqual(t.usage["input"], 10)
            conv.add_results([("tu_1", "file text", False)])
            self.assertEqual(conv.step().text, "Done.")
            sent = FakeAnthropic.seen[1][2]["messages"]
            self.assertEqual(sent[1]["content"][0]["type"], "thinking")     # kept exactly as it came back
            self.assertEqual(sent[2]["content"][0], {"type": "tool_result", "tool_use_id": "tu_1", "content": "file text", "is_error": False})
            conv.add_user("again")
            with self.assertRaises(llm.LLMError) as cm:
                conv.step()
            self.assertIn("key was rejected", str(cm.exception))
            self.assertNotIn(KEY, str(cm.exception))
        finally:
            srv.shutdown()
            srv.server_close()


class AgentInTheBrowser(Env):
    """The agent with no thread: each model call is a request whose answer comes back later."""

    def setUp(self):
        super().setUp()
        self.dir = tempfile.mkdtemp(prefix="pulse-webai-")
        webapp.start(os.path.join(self.dir, "Pulse Projects"))
        self.app = webapp._app
        self.pending = []
        p1 = mock.patch.object(agent_mod, "THREADS", False)
        p2 = mock.patch.object(llm, "browser_fetch", lambda url, h, data, method, done: self.pending.append((url, h, data, done)))
        p1.start(), p2.start()
        self.addCleanup(p1.stop)
        self.addCleanup(p2.stop)

    def tearDown(self):
        for s in list(self.app._agents().values()):
            s.close()
        self.app._agents().clear()
        shutil.rmtree(self.dir, ignore_errors=True)
        super().tearDown()

    def answer(self, data, status=200):
        url, h, body, done = self.pending.pop(0)
        done(status, json.dumps(data))
        return json.loads(body)

    def test_a_turn_runs_on_callbacks_and_the_page_never_waits(self):
        conv = llm.ClaudeHTTPConversation("claude-opus-5-5", "s", agent_mod.TOOLS)
        s = agent_mod.AgentSession(self.app, "claude", None, conv=conv)
        self.app._agents()[s.id] = s
        self.assertFalse(hasattr(s, "thread"))
        s.send("write dose.pulse")
        self.assertTrue(s.busy)
        self.assertEqual(len(self.pending), 1)                     # the request went out; send() returned
        first = self.answer(reply([{"type": "tool_use", "id": "a", "name": "write_file", "input": {
            "path": "dose.pulse", "content": "function dose(kg w): mg { return w * 15 mg/kg; }\n"}}], "tool_use"))
        self.assertEqual(first["messages"][0]["content"], "write dose.pulse")
        self.assertEqual(len(self.pending), 1)                     # the tool ran; the next call is out
        s.send("also add a test")                                  # arrives while it works
        second = self.answer(reply([{"type": "text", "text": "Written."}]))
        self.assertEqual(second["messages"][-1]["content"][0]["type"], "tool_result")
        self.assertEqual(len(self.pending), 1)                     # the message became the next turn
        self.answer(reply([{"type": "text", "text": "Test added."}]))
        self.assertFalse(s.busy)
        events, _ = s.read(0)
        self.assertEqual([e["text"] for e in events if e["type"] == "assistant"], ["Written.", "Test added."])
        self.assertIn("dose.pulse", s.changes)
        r = self.app.agent_poll(s.id, 0)                           # answers at once in the browser
        self.assertFalse(r["busy"])

    def test_errors_and_stop_end_the_turn(self):
        conv = llm.ClaudeHTTPConversation("claude-opus-5-5", "s", agent_mod.TOOLS)
        s = agent_mod.AgentSession(self.app, "claude", None, conv=conv)
        s.send("go")
        self.answer({"type": "error", "error": {"message": "nope"}}, status=401)
        self.assertFalse(s.busy)
        self.assertIn("key was rejected", s.last_error)
        s.send("go again")
        url, h, body, done = self.pending.pop(0)
        done(0, "could not reach api.anthropic.com from this browser")
        self.assertIn("could not reach", s.last_error)
        s.send("third")
        s.stop()
        self.answer(reply([{"type": "text", "text": "late"}]))
        self.assertFalse(s.busy)
        self.assertEqual(s.read(0)[0][-2]["text"], "Stopped.")

    def test_approvals_come_back_as_a_message(self):
        conv = llm.ClaudeHTTPConversation("claude-opus-5-5", "s", agent_mod.TOOLS)
        s = agent_mod.AgentSession(self.app, "claude", None, conv=conv)
        with self.assertRaises(agent_mod.ToolProblem) as cm:
            s._ask("install", "Install library x", "detail")
        self.assertIn("approval", str(cm.exception))
        action = [e for e in s.read(0)[0] if e["type"] == "action"][-1]
        self.assertEqual(s.summary()["state"], "waiting")
        s.decide(action["id"], True)
        self.assertEqual(len(self.pending), 1)                     # the answer started a turn
        body = json.loads(self.pending[0][2])
        self.assertIn("approved: Install library x", body["messages"][-1]["content"])
        self.assertTrue(s._ask("install", "Install library x", "detail"))   # the same call again goes ahead
        self.assertEqual(s.decide(action["id"], False), {"error": "that request has already been answered"})

    def test_tools_that_need_processes_work_or_explain(self):
        s = agent_mod.AgentSession(self.app, "claude", None, conv=llm.ScriptedConversation([]))
        s.t_write_file("t.pulse", 'api function dose(kg w): mg { return w * 15 mg/kg; }\ntest "x" { assert dose(2 kg) == 30 mg; }\n')
        self.assertIn("1 passed", s.t_run_tests("t.pulse"))
        self.assertIn("output", s.t_simulate("t.pulse"))
        self.assertIn("HTTP 200", s.t_preview("t.pulse", "api", calls=[{"function": "dose", "args": {"w": "2 kg"}}]))
        for fn in (lambda: s.t_debug("t.pulse", 1, []), lambda: s.t_git_commit("m"), lambda: s.t_preview("t.pulse", "app")):
            with self.assertRaises(agent_mod.ToolProblem):
                fn()


if __name__ == "__main__":
    unittest.main()
