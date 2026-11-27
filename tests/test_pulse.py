"""Test suite for the Pulse prototype. Run: python -m unittest discover -s tests -v"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pulse import CompileErrors, PulseError, compile_source, run_source  # noqa: E402
from pulse.units import Quantity, combine, dims_of  # noqa: E402

EX = os.path.join(ROOT, "examples")


def run(src):
    out = []
    run_source(src, out=out.append)
    return out


def errors(src):
    try:
        compile_source(src)
    except CompileErrors as ce:
        return [(d.kind, d.line) for d in ce.diags if d.severity == "error"]
    return []


def read(*parts):
    with open(os.path.join(EX, *parts), encoding="utf-8") as fh:
        return fh.read()


PATIENT = """
class Patient {
    confidential name: Text
    age: Number
    weight: kg
}
let p = Patient(name: "Ama", age: 40, weight: 70 kg)
"""


class UnitAlgebra(unittest.TestCase):
    def test_kg_times_mg_per_kg_is_mg(self):
        units, factor = combine({"kg": 1}, {"mg": 1, "kg": -1})
        self.assertEqual(units, {"mg": 1})
        self.assertEqual(factor, 1.0)

    def test_mixed_mass_units_cancel_with_factor(self):
        units, factor = combine({"g": 1}, {"mg": 1, "kg": -1})
        self.assertEqual(units, {"mg": 1})
        self.assertAlmostEqual(factor, 1e-3)

    def test_conversion(self):
        self.assertAlmostEqual(Quantity(750000, {"mcg": 1}).convert({"mg": 1}).value, 750)
        self.assertAlmostEqual(Quantity(1.85, {"mL": 1, "min": -1}).convert({"mL": 1, "hours": -1}).value, 111)

    def test_volume_is_length_cubed(self):
        self.assertEqual(dims_of({"mL": 1}), dims_of({"cm": 3}))


class Examples(unittest.TestCase):
    def test_dosing(self):
        out = run(read("01_dosing.pulse"))
        self.assertIn("Paracetamol dose for 18.5 kg -> 277.5 mg", out)
        self.assertIn("Adult (82 kg) dose capped -> 1000 mg", out)
        self.assertIn("Infuse at 111 mL/hours", out)
        self.assertIn("MAP: 62.7 mmHg hypotensive: true", out)
        self.assertIn("Total of [250 mg, 0.5 g, 750000 mcg] = 1500 mg", out)

    def test_privacy(self):
        out = run(read("02_privacy.pulse"))
        joined = "\n".join(out)
        self.assertNotIn("Ama Mensah", joined)
        self.assertNotIn("GHA-7781-22", joined)
        self.assertIn("Audit chain intact: true", out)

    def test_agent(self):
        out = run(read("03_agent.pulse"))
        self.assertIn("ADMINISTERED 532.5 mg (signed off by Dr. Owusu)", out)
        self.assertTrue(any("status: blocked" in o and "2 g" in o for o in out))

    def test_unit_errors(self):
        errs = errors(read("errors", "unit_errors.pulse"))
        kinds = [k for k, _ in errs]
        self.assertEqual(kinds.count("UnitError"), 5)
        self.assertEqual(kinds.count("NominalTypeError"), 1)

    def test_phi_errors(self):
        errs = errors(read("errors", "phi_leaks.pulse"))
        self.assertEqual(len(errs), 7)
        self.assertTrue(all(k == "PHILeak" for k, _ in errs))
        self.assertNotIn(28, [line for _, line in errs])   # print(safe.age) is allowed

    def test_agent_errors(self):
        kinds = sorted(k for k, _ in errors(read("errors", "agent_errors.pulse")))
        self.assertEqual(kinds, ["Explainability", "PHILeak", "PHILeak", "SafetyCage", "SafetyCage"])

    def test_runtime_limit(self):
        with self.assertRaises(PulseError) as cm:
            run(read("runtime", "limit_violation.pulse"))
        self.assertEqual(cm.exception.diag.kind, "PhysiologicalLimit")

    def test_runtime_unsigned(self):
        with self.assertRaises(PulseError) as cm:
            run(read("runtime", "unsigned_administer.pulse"))
        self.assertEqual(cm.exception.diag.kind, "SafetyCage")


class Taint(unittest.TestCase):
    def test_leak_through_parameter(self):
        src = PATIENT + 'action log_it(t: Text) { print(t) }\nlog_it(p.name)\n'
        self.assertEqual(errors(src), [("PHILeak", 9)])

    def test_leak_through_return(self):
        src = PATIENT + 'action id(t: Text) -> Text { return t }\nprint(id(p.name))\n'
        self.assertEqual(errors(src), [("PHILeak", 9)])

    def test_clean_function_of_phi_is_allowed(self):
        src = PATIENT + 'action three(t: Text) -> Number { return 3 }\nprint(three(p.name))\n'
        self.assertEqual(errors(src), [])

    def test_loop_carried(self):
        src = PATIENT + 'let s = "x"\nfor i in [1, 2] {\n print(s)\n s = p.name\n}\n'
        self.assertEqual(errors(src), [("PHILeak", 10)])

    def test_implicit_flow_via_assignment(self):
        src = PATIENT + 'let s = "a"\nif p.name == "Ama" { s = "b" }\nprint(s)\n'
        self.assertEqual(errors(src), [("PHILeak", 10)])

    def test_upcast_does_not_hide_phi(self):
        src = """
class A { x: kg }
class B inherits A { confidential secret: Text }
action show(a: A) { print(a) }
show(B(x: 1 kg, secret: "s"))
"""
        self.assertEqual(errors(src), [("PHILeak", 5)])

    def test_non_confidential_fields_are_printable(self):
        self.assertEqual(run(PATIENT + "print(p.weight, p.age)\n"), ["70 kg 40"])

    def test_list_of_phi(self):
        self.assertEqual(errors(PATIENT + "print([p.name])\n"), [("PHILeak", 8)])


class Runtime(unittest.TestCase):
    def test_conversion_on_annotation(self):
        self.assertEqual(run("let d: mg = 0.25 g\nprint(d)\n"), ["250 mg"])

    def test_division_by_zero(self):
        with self.assertRaises(PulseError) as cm:
            run("let x = 5 mg / 0 mL\n")
        self.assertEqual(cm.exception.diag.kind, "ArithmeticError")

    def test_require_outside_agent(self):
        with self.assertRaises(PulseError) as cm:
            run('let k = 6.8 mmol/L\nrequire k < 6 mmol/L else "hyperkalaemia"\n')
        self.assertEqual(cm.exception.diag.kind, "SafetyViolation")

    def test_static_limit_on_literal(self):
        src = "class V { hr: bpm limit 20 bpm .. 250 bpm }\nlet v = V(hr: 400 bpm)\n"
        self.assertEqual(errors(src), [("LimitError", 2)])

    def test_signoff_blocked_refused(self):
        src = read("03_agent.pulse") + '\nsignoff(p2, by: "Dr. X")\n'
        with self.assertRaises(PulseError) as cm:
            run(src)
        self.assertEqual(cm.exception.diag.kind, "SafetyCage")


class CommandLine(unittest.TestCase):
    def test_new_creates_runnable_project(self):
        import contextlib
        import io
        import tempfile
        from pulse.__main__ import main
        with tempfile.TemporaryDirectory() as tmp:
            proj = os.path.join(tmp, "demo")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["new", proj]), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(main(["run", os.path.join(proj, "main.pulse")]), 0)
            self.assertIn("ADMINISTERED 1050 mg", buf.getvalue())

    def test_check_rejects_leaks(self):
        import contextlib
        import io
        from pulse.__main__ import main
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(["check", os.path.join(EX, "errors", "phi_leaks.pulse")]), 1)


class Syntax(unittest.TestCase):
    def test_syntax_error_has_position(self):
        errs = errors("let x = (1 + \n")
        self.assertEqual(errs[0][0], "SyntaxError")

    def test_unknown_unit(self):
        self.assertEqual(errors("let x: furlong = 3\n")[0][0], "NameError")


if __name__ == "__main__":
    unittest.main()
