"""v2.12 (ePart: v2.16): the use cases in examples/usecases run, pass their tests and are fully traced, and
state machines accept `satisfies`."""
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pulse.fmt import format_source  # noqa: E402

UC = os.path.join(ROOT, "examples", "usecases")

CASES = {
    "paediatric_ed": {
        "mock": None,
        "tests": 7,
        "output": ["POSSIBLE SEPSIS", "bundle: antibiotics at 35 min: on time"],
        "trace": ["BUNDLE_ORDER  [medium risk]  verified", "machine Bundle"],
    },
    "medication_safety": {
        "mock": "answers.json",
        "tests": 5,
        "output": ["AI proposal: 1000 mg", "Audit log intact: true"],
        "trace": ["AUDIT_CHAIN  [medium risk]  verified"],
    },
    "lab_interface": {
        "mock": None,
        "tests": 7,
        "output": ["Potassium: 6.8 mmol/L  CRITICAL high",
                   "Glucose: 104 mg/dL  HELD: expected mmol/L, a person must check it",
                   "Reply to the laboratory: AA for LAB000731",
                   "Call-back: acknowledged; steps [flagged, phoned, read_back, acknowledged]"],
        "trace": ["CALLBACK_DEADLINE  [high risk]  verified", "WRONG_UNIT  [critical]  controlled"],
    },
    "epart": {
        "mock": None,
        "tests": 11,
        "output": ["Labour 2 (G1P0, 41 weeks): sample 'prolonged', 25 assessments",
                   "  8 h: [danger] Action line reached: labour is 6 hours behind",
                   "  12 h: [danger] Possible obstructed labour",
                   "  5 h: [danger] Fetal distress: heart rate abnormal on 3 checks in a row",
                   "  4 h: [danger] Severe hypertension: 164/112 mmHg"],
        "trace": ["DOCTOR_CALL  [high risk]  verified", "PROLONGED_LABOUR  [critical]  controlled"],
    },
}


def pulse(*args):
    env = dict(os.environ, PYTHONPATH=ROOT, PYTHONIOENCODING="utf-8",
               PULSE_REGISTRY=tempfile.mkdtemp(prefix="pulse-uc-reg-"))
    env.pop("ANTHROPIC_API_KEY", None)
    return subprocess.run([sys.executable, "-m", "pulse", *args], capture_output=True, text=True,
                          env=env, timeout=180, cwd=tempfile.mkdtemp(prefix="pulse-uc-"))


class UseCases(unittest.TestCase):
    def path(self, name):
        return os.path.join(UC, name, name + ".pulse")

    def test_run(self):
        for name, c in CASES.items():
            with self.subTest(name):
                args = ["run"]
                if c["mock"]:
                    args += ["--mock", os.path.join(UC, name, c["mock"])]
                r = pulse(*args, self.path(name))
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                for line in c["output"]:
                    self.assertIn(line, r.stdout)

    def test_tests_pass(self):
        for name, c in CASES.items():
            with self.subTest(name):
                r = pulse("test", self.path(name))
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn(f"{c['tests']} passed, 0 failed", r.stdout)

    def test_fully_traced(self):
        for name, c in CASES.items():
            with self.subTest(name):
                r = pulse("trace", self.path(name))
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn("All requirements verified and all hazards controlled.", r.stdout)
                for line in c["trace"]:
                    self.assertIn(line, r.stdout)

    def test_formatter_keeps_them(self):
        for name in CASES:
            with self.subTest(name):
                with open(self.path(name), encoding="utf-8") as f:
                    src = f.read()
                self.assertEqual(format_source(src), src)

    def test_every_folder_is_listed(self):
        folders = sorted(d for d in os.listdir(UC) if os.path.isdir(os.path.join(UC, d)))
        self.assertEqual(folders, sorted(CASES))
        with open(os.path.join(ROOT, "docs", "usecases.md"), encoding="utf-8") as f:
            doc = f.read()
        for name in CASES:
            self.assertIn(f"examples/usecases/{name}/{name}.pulse", doc)


MACHINE = '''requirement ORDER "Steps happen in order" risk medium;
hazard SKIP "A step is skipped" severity serious mitigated by ORDER;

machine Sample satisfies ORDER {
    states taken, sent, resulted;
    final resulted;
    event send: taken -> sent;
    event result: sent -> resulted;
}

test "cannot result before sending" verifies ORDER {
    var s = new Sample();
    assert throws "TransitionError" { s.result(); }
    s.send();
    s.result();
    assert s.state == SampleState.resulted;
}
'''


class MachineSatisfies(unittest.TestCase):
    def test_machine_is_traced(self):
        d = tempfile.mkdtemp(prefix="pulse-uc-m-")
        path = os.path.join(d, "m.pulse")
        with open(path, "w", encoding="utf-8") as f:
            f.write(MACHINE)
        r = pulse("trace", path)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("machine Sample", r.stdout)
        self.assertIn("SKIP  [serious]  controlled", r.stdout)

    def test_unknown_requirement_on_machine(self):
        from pulse import compile_source
        from pulse.errors import CompileErrors
        with self.assertRaises(CompileErrors) as cm:
            compile_source(MACHINE.replace("machine Sample satisfies ORDER", "machine Sample satisfies ORDERS"),
                           "m.pulse")
        self.assertTrue(any(d.kind == "NameError" and "ORDERS" in d.message for d in cm.exception.diags))

    def test_formatter_keeps_it(self):
        self.assertEqual(format_source(MACHINE), MACHINE)


if __name__ == "__main__":
    unittest.main()
