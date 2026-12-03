"""v2.18, AI agents in a deterministic safety cage: declared tools (`uses`), a failing or slow
model handled like any other error, the triage example's three outcomes on both engines, and
the audit trail of a run (`pulse run --audit`)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
DIR = os.path.join(ROOT, "examples", "ai", "triage")
EXAMPLE = os.path.join(DIR, "triage_cage.pulse")

from pulse import model  # noqa: E402
from pulse.engine import find_engine  # noqa: E402
from pulse.audit import verify_trail  # noqa: E402

ENGINES = ["python"] + (["rust"] if find_engine() else [])


def pulse(*args):
    r = subprocess.run([sys.executable, "-m", "pulse", *args], cwd=ROOT, capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


class Temp(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="pulse-cage-")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def check(self, src):
        path = os.path.join(self.dir, "a.pulse")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(src)
        return pulse("check", path)


AGENT = '''action lookup(drug: Text) -> Text { return "15 mg/kg" }
action other(drug: Text) -> Text { return "x" }
agent A {
    USES
    action go(w: kg) -> mg {
        let a = consult("Dose for {w}?", expect: mg, tools: [TOOLS])
        return a.value because a.reason
    }
    constraint cap(d: mg) { require d <= 1 g else "too much" }
}
'''


class DeclaredTools(Temp):
    def agent(self, uses, tools):
        return self.check(AGENT.replace("USES", uses).replace("TOOLS", tools))

    def test_a_declared_tool_is_allowed(self):
        self.assertEqual(self.agent("uses lookup", "lookup")[0], 0)
        self.assertEqual(self.agent("uses lookup, other", "lookup, other")[0], 0)

    def test_an_undeclared_tool_is_refused(self):
        code, out = self.agent("", "lookup")
        self.assertNotEqual(code, 0)
        self.assertIn("[SafetyCage] agent 'A' does not declare the tool 'lookup'", out)
        code, out = self.agent("uses lookup", "lookup, other")
        self.assertIn("does not declare the tool 'other'", out)

    def test_uses_must_name_actions(self):
        code, out = self.agent("uses lookupp", "lookup")
        self.assertIn("[NameError] tool 'lookupp' in 'uses' is not a top-level action", out)

    def test_the_audit_report_lists_the_tools(self):
        code, out = pulse("audit", EXAMPLE)
        self.assertIn("TriageAgent", out)
        self.assertIn("tools it may give a model: news2", out)


class FailingModels(unittest.TestCase):
    def test_mock_failures_are_model_errors(self):
        path = tempfile.mktemp(suffix=".json")
        with open(path, "w") as fh:
            json.dump([{"error": "timeout"}, {"error": "the service is overloaded"}], fh)
        try:
            p = model.ScriptedProvider(path)
            with mock.patch.dict(os.environ, {"PULSE_MODEL_TIMEOUT": "20"}):
                with self.assertRaisesRegex(model.ModelError, "within 20 s"):
                    p.ask("q", None)
            with self.assertRaisesRegex(model.ModelError, "overloaded"):
                p.ask("q", None)
        finally:
            os.remove(path)

    def test_the_timeout_setting(self):
        for value, want in (("", 60.0), ("15", 15.0), ("nonsense", 60.0), ("-3", 60.0)):
            with mock.patch.dict(os.environ, {"PULSE_MODEL_TIMEOUT": value}):
                self.assertEqual(model.model_timeout(), want, value)


class TriageCage(Temp):
    OUTCOMES = {
        "safe": "Triage case: proposed, category 1",
        "unsafe": "Triage case: refused, category 0",
        "timeout": "Triage case: escalated, category 0",
    }

    def test_each_outcome_on_every_engine(self):
        for answers, want in self.OUTCOMES.items():
            outs = {}
            for engine in ENGINES:
                code, out = pulse("run", "--engine", engine, "--mock", os.path.join(DIR, f"answers_{answers}.json"), EXAMPLE)
                self.assertEqual(code, 0, out)
                self.assertIn(want, out, (answers, engine))
                outs[engine] = out
            self.assertEqual(len(set(outs.values())), 1, f"the engines differ on {answers}")
        self.assertIn("red-flag vital signs need category 1 or 2", pulse("run", "--mock", os.path.join(DIR, "answers_unsafe.json"), EXAMPLE)[1])

    def test_tests_and_trace(self):
        safe = os.path.join(DIR, "answers_safe.json")      # the sign-off test asks the (mock) model
        for engine in ENGINES:
            self.assertIn("4 passed, 0 failed", pulse("test", "--engine", engine, "--mock", safe, EXAMPLE)[1])
        self.assertEqual(pulse("trace", "--mock", safe, EXAMPLE)[0], 0)

    def test_the_patient_name_can_never_reach_the_model(self):
        with open(EXAMPLE, encoding="utf-8") as fh:
            src = fh.read()
        old = '"Emergency triage. Age {a.age};'
        self.assertIn(old, src)
        code, out = self.check(src.replace("a: Deidentified<Arrival>) -> Number {", "a: Arrival) -> Number {", 1))
        self.assertIn("[PHILeak]", out)
        code, out = self.check(src.replace("    uses news2", "", 1))
        self.assertIn("[SafetyCage] agent 'TriageAgent' does not declare the tool 'news2'", out)

    def test_the_run_is_audited(self):
        trail = os.path.join(self.dir, "t.jsonl")
        code, out = pulse("run", "--mock", os.path.join(DIR, "answers_unsafe.json"), "--audit", trail, EXAMPLE)
        self.assertEqual(code, 0, out)
        with open(trail, encoding="utf-8") as fh:
            events = [json.loads(x) for x in fh]
        kinds = [e["event"] for e in events]
        for k in ("deidentify", "consult", "proposal", "alert"):
            self.assertIn(k, kinds)
        self.assertEqual(next(e for e in events if e["event"] == "proposal")["status"], "blocked")
        self.assertTrue(any(e.get("field") == "state" and e.get("new") == "refused" for e in events))
        self.assertNotIn("Kofi", json.dumps(events))
        self.assertTrue(verify_trail(trail)[0])


if __name__ == "__main__":
    unittest.main()
