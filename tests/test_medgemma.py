"""v2.24, MedGemma on a Hugging Face Space as the model behind consult(): no GPU on your side.
A local stand-in speaks the Space's Gradio HTTP API (/gradio_api/info, /gradio_api/call/chat and
its server-sent events), so these tests need no internet and no Hugging Face account."""
import json
import os
import subprocess
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
EXAMPLE = os.path.join(ROOT, "examples", "ai", "medgemma", "medgemma_triage.pulse")

from pulse import hfspace, model  # noqa: E402
from pulse.model import Expect, ModelError  # noqa: E402

# the 13 parameters of the real Space's `chat` endpoint, in order
PARAMS = [("text", False, None), ("files", True, None), ("history", True, None), ("model", True, "4b"),
          ("thinking", True, False), ("max_new_tokens", True, 2048), ("image_token_budget", True, 280),
          ("system_prompt", True, ""), ("temperature", True, 1.0), ("top_p", True, 0.95), ("top_k", True, 64),
          ("repetition_penalty", True, 1.0), ("lang", True, "en")]


class FakeSpace(BaseHTTPRequestHandler):
    replies: list = []          # what the "model" says, one entry per question; "!error text" fails
    seen: list = []             # (headers, data) of each question
    pending: dict = {}

    def log_message(self, *a):
        pass

    def send(self, status, body, ctype="application/json"):
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/gradio_api/info":
            info = {"named_endpoints": {"/chat": {"parameters": [
                {"parameter_name": n, "parameter_has_default": d, "parameter_default": v} for n, d, v in PARAMS]}}}
            return self.send(200, json.dumps(info))
        if self.path.startswith("/gradio_api/call/chat/"):
            reply = FakeSpace.pending.pop(self.path.rsplit("/", 1)[1], None)
            if reply is None:
                return self.send(404, "{}")
            if reply.startswith("!"):
                return self.send(200, f"event: error\ndata: {json.dumps(reply[1:] or None)}\n\n", "text/event-stream")
            events = []
            for i in range(1, 4):         # the answer grows, as the real Space streams it
                part = reply[: len(reply) * i // 3]
                events.append(f"event: generating\ndata: {json.dumps([{'reasoning': '', 'content': part}])}\n\n")
            events.append("event: heartbeat\ndata: null\n\n")
            events.append(f"event: complete\ndata: {json.dumps([{'reasoning': '', 'content': reply}])}\n\n")
            return self.send(200, "".join(events), "text/event-stream")
        self.send(404, "{}")

    def do_POST(self):
        if self.path != "/gradio_api/call/chat":
            return self.send(404, "{}")
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeSpace.seen.append((dict(self.headers), body["data"]))
        eid = f"e{len(FakeSpace.seen)}"
        FakeSpace.pending[eid] = FakeSpace.replies.pop(0)
        self.send(200, json.dumps({"event_id": eid}))


class MedGemmaTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeSpace)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        FakeSpace.replies, FakeSpace.seen, FakeSpace.pending = [], [], {}

    def provider(self, **kw):
        return hfspace.HFSpaceProvider(space=self.url, **kw)

    def run_example(self, *replies, token=None):
        FakeSpace.replies = list(replies)
        env = {k: v for k, v in os.environ.items() if k not in ("HF_TOKEN", "HUGGING_FACE_HUB_TOKEN")}
        env.update(PULSE_MODEL_PROVIDER="medgemma", PULSE_HF_SPACE=self.url)
        if token:
            env["HF_TOKEN"] = token
        r = subprocess.run([sys.executable, "-m", "pulse", "run", "--engine", "python", EXAMPLE], cwd=ROOT,
                           capture_output=True, text=True, env=env, timeout=60)
        return r.returncode, r.stdout + r.stderr

    # ---- the whole program, through `pulse run` ---------------------------------------
    def test_safe_answer_is_proposed_for_signoff(self):
        rc, out = self.run_example('Here is my answer:\n```json\n{"value": {"category": 1, "reason": '
                                   '"NEWS2 12 with shock"}, "reason": "red flags"}\n```', token="hf_test")
        self.assertEqual(rc, 0, out)
        self.assertIn("PROPOSED category 1", out)
        headers, data = FakeSpace.seen[0]
        self.assertEqual(headers.get("Authorization"), "Bearer hf_test")
        self.assertEqual(len(data), len(PARAMS))
        self.assertEqual(data[3], "4b")
        self.assertIn("JSON schema", data[7])                       # the system prompt
        self.assertNotIn("Kofi", data[0])                            # only de-identified data left the device
        self.assertNotIn("KBTH", data[0])
        self.assertIn("NEWS2 score 12", data[0])

    def test_unsafe_answer_is_blocked_by_the_cage(self):
        rc, out = self.run_example('{"value": {"category": 4, "reason": "fever"}, "reason": "fever only"}')
        self.assertEqual(rc, 0, out)
        self.assertIn("REFUSED", out)
        self.assertNotIn("Authorization", FakeSpace.seen[0][0])      # no token: anonymous quota

    def test_quota_error_escalates_to_a_nurse(self):
        rc, out = self.run_example("!You have exceeded your free GPU quota (60s requested vs. 0s left).")
        self.assertEqual(rc, 0, out)
        self.assertIn("ESCALATED", out)
        self.assertIn("HF_TOKEN", out)

    def test_unreadable_answer_is_retried_once(self):
        rc, out = self.run_example("Category 1, immediate.",
                                   '{"value": {"category": 2, "reason": "very urgent"}, "reason": "NEWS2 12"}')
        self.assertEqual(rc, 0, out)
        self.assertIn("PROPOSED category 2", out)
        self.assertIn("could not be read", FakeSpace.seen[1][1][0])

    def test_twice_unreadable_escalates(self):
        rc, out = self.run_example("Category 1.", "Still category 1.")
        self.assertIn("ESCALATED", out)
        self.assertIn("not valid JSON", out)

    # ---- the provider on its own ------------------------------------------------------
    def test_quantity_answer(self):
        FakeSpace.replies = ['{"value": 1.75, "unit": "g", "reason": "25 mg/kg"}']
        raw = self.provider(model="26b").ask("vancomycin loading dose?", Expect("quantity", units={"mg": 1}))
        value, reason = model.to_pulse_value(raw, Expect("quantity", units={"mg": 1}))
        self.assertAlmostEqual(value.value, 1750)
        self.assertEqual(FakeSpace.seen[0][1][3], "26b")

    def test_tools_are_refused_plainly(self):
        with self.assertRaisesRegex(ModelError, "can't do"):
            self.provider().ask("q", Expect("number"), tools=[object()])

    def test_space_names(self):
        self.assertEqual(hfspace.space_url("pedrottic/medgemma-2"), "https://pedrottic-medgemma-2.hf.space")
        self.assertEqual(hfspace.space_url("https://huggingface.co/spaces/pedrottic/medgemma-2"),
                         "https://pedrottic-medgemma-2.hf.space")
        with self.assertRaises(ModelError):
            hfspace.space_url("http://example.com")
        with self.assertRaises(ModelError):
            hfspace.space_url("not a space")

    def test_choosing_the_provider(self):
        with mock.patch.dict(os.environ, {"PULSE_MODEL_PROVIDER": "medgemma"}):
            self.assertIsInstance(model.default_provider(), hfspace.HFSpaceProvider)
        with mock.patch.dict(os.environ, {"PULSE_MODEL_PROVIDER": "claude"}):
            self.assertIsInstance(model.default_provider(), model.AnthropicProvider)
        with mock.patch.dict(os.environ, {"PULSE_MODEL_PROVIDER": "gpt"}):
            with self.assertRaises(ModelError):
                model.default_provider()

    def test_extract_json(self):
        self.assertEqual(hfspace.extract_json('ok {"value": 3, "reason": "x {y}"} done')["value"], 3)
        self.assertEqual(hfspace.extract_json('{"note": 1} then {"value": true, "reason": "r"}')["value"], True)

    def test_streamed_pieces_are_joined(self):
        ev = ('event: generating\ndata: [{"content": "{\\"value\\": "}]\n\n'
              'event: generating\ndata: [{"content": "5, \\"reason\\": \\"r\\"}"}]\n\n'
              'event: complete\ndata: [{"content": "5, \\"reason\\": \\"r\\"}"}]\n\n')
        content, err = hfspace.read_events(ev)
        self.assertIsNone(err)
        self.assertEqual(json.loads(content)["value"], 5)


if __name__ == "__main__":
    unittest.main()
