"""v2.10: requirements, hazards and traceability (requirement / hazard / satisfies / verifies,
the TraceError checks, and `pulse trace`)."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pulse import compile_source  # noqa: E402
from pulse.errors import CompileErrors  # noqa: E402

GOOD = '''requirement DOSE_RATE "A dose is 15 mg/kg" risk high source "WMF";
requirement DOSE_CAP "Never above 1 g" risk high;
hazard OVERDOSE "Liver damage" severity critical mitigated by DOSE_RATE, DOSE_CAP;

function dose(kg weight): mg satisfies DOSE_RATE, DOSE_CAP {
    return min(weight * 15 mg/kg, 1000 mg);
}

test "15 mg/kg" verifies DOSE_RATE {
    assert dose(16 kg) == 240 mg;
}

test "capped" verifies DOSE_CAP {
    assert dose(90 kg) == 1000 mg;
}

print(dose(16 kg));
'''


def errors(src, path="t.pulse"):
    try:
        compile_source(src, path)
    except CompileErrors as e:
        return [(d.kind, d.message, d.line, d.col) for d in e.diags if d.severity == "error"]
    return []


class TestChecks(unittest.TestCase):
    def test_traced_program_compiles_and_runs(self):
        prog, syms, _ = compile_source(GOOD, "t.pulse")
        self.assertEqual(sorted(syms.trace.requirements), ["DOSE_CAP", "DOSE_RATE"])
        self.assertEqual(syms.trace.requirements["DOSE_RATE"].source, "WMF")
        self.assertEqual(syms.trace.hazards["OVERDOSE"].severity, "critical")
        self.assertEqual([x.name for x in syms.trace.satisfied["DOSE_CAP"]], ["dose"])
        self.assertEqual([t.name for t in syms.trace.verified["DOSE_RATE"]], ["15 mg/kg"])
        # requirements never reach the running program
        self.assertFalse(any(type(i).__name__ in ("RequirementDecl", "HazardDecl") for i in prog.items))

    def test_missing_code_and_test(self):
        errs = errors('requirement R1 "x";\nprint(1);\n')
        kinds = [(k, line) for k, _, line, _ in errs]
        self.assertEqual(kinds, [("TraceError", 1), ("TraceError", 1)])
        self.assertIn("not implemented", errs[0][1])
        self.assertIn("no test", errs[1][1])

    def test_unknown_names_with_suggestions(self):
        src = GOOD.replace("satisfies DOSE_RATE, DOSE_CAP", "satisfies DOSE_RATE, DOSE_CAPP")
        errs = errors(src)
        self.assertIn(("NameError", "unknown requirement 'DOSE_CAPP'", 5, 51), errs)
        self.assertTrue(any(k == "TraceError" and "DOSE_CAP is not implemented" in m for k, m, _, _ in errs))

    def test_hazard_rules(self):
        errs = errors(GOOD.replace("mitigated by DOSE_RATE, DOSE_CAP;", ";"))
        self.assertEqual([m for k, m, _, _ in errs], ["hazard OVERDOSE has no mitigation"])
        weak = GOOD.replace('risk high source "WMF"', "risk low").replace('"Never above 1 g" risk high', '"Never above 1 g" risk low')
        errs = errors(weak)
        self.assertTrue(errs and "only by low-risk" in errs[0][1], errs)
        errs = errors(GOOD.replace('test "capped" verifies DOSE_CAP', 'test "capped" verifies OVERDOSE'))
        self.assertTrue(any("is a hazard, not a requirement" in m for _, m, _, _ in errs))

    def test_duplicates(self):
        errs = errors('requirement A "x";\nhazard A "y" mitigated by A;\nfunction f() satisfies A { }\n'
                      'test "t" verifies A { assert true; }\n')
        self.assertEqual([(k, m) for k, m, _, _ in errs], [("NameError", "'A' is declared twice")])

    def test_syntax_errors(self):
        for src, msg in (('requirement R "x" risk huge;', "risk is low, medium or high"),
                         ('hazard H "x" severity awful;', "severity is minor, serious or critical"),
                         ('hazard H "x" mitigated R;', "mitigated by")):
            errs = errors(src)
            self.assertTrue(errs and errs[0][0] == "SyntaxError" and msg in errs[0][1], (src, errs))

    def test_methods_classes_agents_and_api(self):
        src = '''requirement A "class"; requirement B "method"; requirement C "api";
class Pump satisfies A {
    mL/hours rate = 0 mL/hours;
    function stop() satisfies B { this.rate = 0 mL/hours; }
}
api function max_daily(kg w): mg for "Doctor" satisfies C { return w * 60 mg/kg; }
test "t" verifies A, B, C { var p = new Pump(); p.stop(); assert p.rate == 0 mL/hours; }
'''
        _, syms, _ = compile_source(src, "t.pulse")
        got = {r: [(x.kind, x.name) for x in xs] for r, xs in syms.trace.satisfied.items()}
        self.assertEqual(got, {"A": [("class", "Pump")], "B": [("method", "Pump.stop")],
                               "C": [("api function", "max_daily")]})

    def test_old_words_still_work_as_names(self):
        prog, _, _ = compile_source('var requirement = 3;\nvar hazard = "x";\nvar satisfies = 1;\n'
                                    'print(requirement + satisfies);\n', "t.pulse")
        self.assertTrue(prog.items)

    def test_requirements_in_an_imported_file(self):
        d = tempfile.mkdtemp(prefix="pulse-v210-")
        try:
            with open(os.path.join(d, "requirements.pulse"), "w", encoding="utf-8") as f:
                f.write('requirement DOSE_CAP "Never above 1 g" risk high;\n')
            main = os.path.join(d, "main.pulse")
            src = ('import "requirements.pulse";\nfunction dose(kg w): mg satisfies DOSE_CAP '
                   '{ return min(w * 15 mg/kg, 1000 mg); }\ntest "c" verifies DOSE_CAP { assert dose(90 kg) == 1000 mg; }\n')
            _, syms, _ = compile_source(src, main)
            self.assertIn("DOSE_CAP", syms.trace.requirements)
            self.assertEqual(errors(src.replace(' verifies DOSE_CAP', ''), main)[0][0], "TraceError")
        finally:
            shutil.rmtree(d, ignore_errors=True)


class TestTraceCommand(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="pulse-v210-")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def run_trace(self, src, *args):
        path = os.path.join(self.dir, "dose.pulse")
        with open(path, "w", encoding="utf-8") as f:
            f.write(src)
        env = dict(os.environ, PYTHONPATH=ROOT, PYTHONIOENCODING="utf-8")
        return subprocess.run([sys.executable, "-m", "pulse", "trace", "dose.pulse", *args], cwd=self.dir,
                              capture_output=True, text=True, env=env, timeout=120)

    def test_all_verified(self):
        r = self.run_trace(GOOD, "--md", "matrix.md")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("DOSE_CAP  [high risk]  verified", r.stdout)
        self.assertIn('verified by test "capped": passed', r.stdout)
        self.assertIn("OVERDOSE  [critical]  controlled", r.stdout)
        self.assertIn("All requirements verified and all hazards controlled.", r.stdout)
        with open(os.path.join(self.dir, "matrix.md"), encoding="utf-8") as f:
            md = f.read()
        self.assertIn("| DOSE_RATE | high | A dose is 15 mg/kg (source: WMF) | function dose (line 5, dose.pulse) |", md)
        self.assertIn("| OVERDOSE | critical | Liver damage | DOSE_RATE, DOSE_CAP | controlled |", md)

    def test_failing_test_is_reported(self):
        r = self.run_trace(GOOD.replace("1000 mg);", "1500 mg);"))
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("DOSE_CAP  [high risk]  NOT VERIFIED", r.stdout)
        self.assertIn('verified by test "capped": FAILED', r.stdout)
        self.assertIn("OVERDOSE  [critical]  NOT CONTROLLED", r.stdout)

    def test_no_requirements(self):
        r = self.run_trace("print(1);\n")
        self.assertEqual(r.returncode, 1)
        self.assertIn("no requirements", r.stdout)

    def test_example_is_fully_traced(self):
        env = dict(os.environ, PYTHONPATH=ROOT, PYTHONIOENCODING="utf-8")
        r = subprocess.run([sys.executable, "-m", "pulse", "trace",
                            os.path.join(ROOT, "examples", "engineering", "traced_dosing.pulse")],
                           capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("WRONG_PATIENT_WEIGHT  [serious]  controlled", r.stdout)

    def test_formatter_keeps_the_new_lines(self):
        from pulse.fmt import format_source
        self.assertEqual(format_source(GOOD), GOOD)


if __name__ == "__main__":
    unittest.main()
