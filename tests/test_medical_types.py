"""v2.20: identifier types (type PatientId = Text), effects in `pulse audit`, the Pulse version
and program hash in every audit-trail entry, and UCUM spellings of units."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUST = os.path.join(ROOT, "engine", "target", "release", "pulse-engine")

IDS = '''
type PatientId = Text;
type DrugCode = Text;
function Text give(PatientId p, DrugCode d) { return "give " + d + " to " + p; }
var p = PatientId("P1");
var d = DrugCode("D9");
echo give(p, d);
echo give("P2", "D3");
Text t = p;
echo t == "P1";
var a = 250 ug;
echo (0.5 mg + a).to(mcg);
echo 37.2 Cel > 36 degC;
echo (2 wk).to(days);
'''


def pulse(*args):
    env = dict(os.environ, PULSE_REGISTRY=tempfile.mkdtemp())
    return subprocess.run([sys.executable, "-m", "pulse", *args], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=120)


class MedicalTypes(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def write(self, text, name="p.pulse"):
        path = os.path.join(self.dir, name)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    def test_ids_and_ucum_run_the_same_on_both_engines(self):
        path = self.write(IDS)
        py = pulse("run", path)
        self.assertEqual(py.returncode, 0, py.stderr)
        self.assertEqual(py.stdout.split(), "give D9 to P1 give D3 to P2 true 750 mcg true 14 days".split())
        if os.path.exists(RUST):
            rs = pulse("run", "--engine", "rust", path)
            self.assertEqual(rs.stdout, py.stdout, rs.stderr)

    def test_ids_never_mix(self):
        head = "type PatientId = Text;\ntype DrugCode = Text;\nvar p = PatientId(\"P1\");\nvar d = DrugCode(\"D9\");\n"
        for line, msg in {
            "function void give(PatientId x) { }\ngive(d);": "expected PatientId, got DrugCode",
            "PatientId q = d;": "expected PatientId, got DrugCode",
            "echo p == d;": "cannot compare PatientId and DrugCode",
            "echo p < d;": "cannot compare PatientId and DrugCode",
            "var x = PatientId(d);": "expected PatientId, got DrugCode",
        }.items():
            with self.subTest(line=line):
                r = pulse("check", self.write(head + line + "\n"))
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("NominalTypeError", r.stdout + r.stderr)
                self.assertIn(msg, r.stdout + r.stderr)
        r = pulse("check", self.write("type Bad = Bool;\n"))
        self.assertIn("must be based on a unit or Text", r.stdout + r.stderr)

    def test_backend_example_ids(self):
        with open(os.path.join(ROOT, "examples", "backend", "med_orders.pulse"), encoding="utf-8") as fh:
            src = fh.read()
        bad = src + '\nfunction DrugCode wrong(HospitalNumber h) { return h; }\n'
        shutil.copy(os.path.join(ROOT, "examples", "backend", "staff.csv"), self.dir)
        r = pulse("check", self.write(bad, "med_orders.pulse"))
        self.assertIn("NominalTypeError", r.stdout + r.stderr)

    def test_audit_lists_effects(self):
        r = pulse("audit", os.path.join(ROOT, "examples", "ai", "triage", "triage_cage.pulse"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("## Effects of each function", r.stdout)
        self.assertIn("- TriageAgent.suggest: asks an AI model", r.stdout)
        self.assertIn("- triage: asks an AI model, raises alerts", r.stdout)   # through the functions it calls
        path = self.write('function void keep(Text s) { write_text("out.txt", s); }\n'
                          'function void run() { keep("x"); }\nfunction Number pure(Number x) { return x * 2; }\n'
                          'function Text take(Text x) { return x; }\n'
                          'function void named() { echo take(x: read_text("in.txt")); }\n')
        out = pulse("audit", path).stdout
        self.assertIn("- keep: writes records", out)
        self.assertIn("- run: writes records", out)
        self.assertNotIn("- pure", out)
        self.assertIn("- named: reads records", out)       # a call inside a named argument counts

    def test_trail_entries_name_the_version_and_program(self):
        from pulse import __version__
        src = os.path.join(ROOT, "examples", "ai", "triage", "triage_cage.pulse")
        trail = os.path.join(self.dir, "t.jsonl")
        mock = os.path.join(ROOT, "examples", "ai", "triage", "answers_safe.json")
        r = pulse("run", src, "--mock", mock, "--audit", trail)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(src, "rb") as fh:
            sha = hashlib.sha256(fh.read()).hexdigest()
        with open(trail, encoding="utf-8") as fh:
            entries = [json.loads(x) for x in fh]
        self.assertTrue(entries)
        for e in entries:
            self.assertEqual(e["version"], {"pulse": __version__, "program": sha})
        self.assertEqual(pulse("audit", "--verify", trail).returncode, 0)


if __name__ == "__main__":
    unittest.main()
