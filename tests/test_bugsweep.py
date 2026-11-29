"""v2.14: bugs found by the bug sweep (mutation fuzzing of every example and comparing the two
engines). Each test is one bug that used to crash, slip past the checker, or differ between
the Python interpreter and the Rust engine."""
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pulse import compile_source  # noqa: E402
from pulse.errors import CompileErrors, PulseError  # noqa: E402
from pulse.interpreter import Interpreter  # noqa: E402
from pulse.units import _fmt_num  # noqa: E402


def errors(src):
    try:
        compile_source(src, "t.pulse")
        return []
    except CompileErrors as e:
        return [(d.kind, d.message) for d in e.diags if d.severity == "error"]


def run_py(src):
    prog, syms, _ = compile_source(src, "t.pulse")
    out = []
    try:
        Interpreter(syms, out=out.append).run(prog)
        return out, None
    except PulseError as e:
        return out, (e.diag.kind, e.diag.message, e.diag.line)


def engine():
    try:
        from pulse.engine import find_engine
        return find_engine()
    except Exception:  # noqa: BLE001
        return None


def run_rust(src):
    from pulse.engine import run
    prog, syms, _ = compile_source(src, "t.pulse")
    out = []
    try:
        run(prog, syms, engine(), out=out.append)
        return out, None
    except PulseError as e:
        return out, (e.diag.kind, e.diag.message, e.diag.line)


class Checker(unittest.TestCase):
    def test_builtin_name_without_brackets(self):
        # was: accepted, then "pulse: KeyError: 'doses_given'" when run
        errs = errors('var dose = 500 mg;\necho doses_given;\n')
        self.assertEqual(errs[0][0], "NameError")
        self.assertIn("built-in function", errs[0][1])
        self.assertEqual(errors("echo round(2.5 kg);\n"), [])   # calling a built-in is still fine

    def test_field_defaults_and_limits_are_checked(self):
        self.assertEqual(errors("class V { kg w = foo; }\n")[0], ("NameError", "'foo' is not defined"))
        self.assertEqual(errors("class V { kg w = 5 mL; }\n")[0][0], "UnitError")
        self.assertEqual(errors("class V { bpm hr limit 20 bpm .. 300 mg; }\n")[0][0], "UnitError")
        self.assertEqual(errors('class V { kg w = 5 kg; String n = "a"; bpm hr limit 20 bpm .. 300 bpm; }\n'), [])

    def test_date_without_text(self):
        self.assertEqual(errors("echo date();\n")[0][0], "TypeError")      # was: IndexError in the checker

    def test_unit_power_must_be_whole(self):
        errs = errors("echo min(240 mg^ 0.3 g);\n")                       # was: ValueError in the parser
        self.assertEqual(errs[0][0], "SyntaxError")
        self.assertIn("whole number", errs[0][1])
        self.assertEqual(errors("echo 2 m^2;\n"), [])

    def test_two_modifiers_do_not_hang(self):
        # was: the parser looped forever on a second 'private'
        self.assertEqual(errors("class C {\n    private private int r = 0;\n    protected public int s = 1;\n}\n"), [])

    def test_keyword_as_parameter(self):
        errs = errors("function Text f(String type) { return type; }\n")
        self.assertIn("one of Pulse's own words", errs[0][1])

    def test_literal_patterns_follow_the_shared_rules(self):
        self.assertEqual(errors("echo \"a\".matches('a{1e-9}');\n")[0][0], "RegexError")
        self.assertEqual(errors("echo \"a\".matches('a{2000}');\n")[0][0], "RegexError")
        self.assertEqual(errors("echo \"a\".matches('[A-Z][0-9]{2}');\n"), [])

    def test_huge_band_values_do_not_crash(self):
        src = 'function Text f(kg w) { return match w {\n < 9 kg -> "a"\n < 5 kg -> "b"\n >= 9 kg -> "c"\n }; }\n'
        errs = errors(src)                                                # was: OverflowError in the checker
        self.assertEqual(errs[0][0], "BandOverlap")
        self.assertIn("values below 5 kg", errs[0][1])


class Runtime(unittest.TestCase):
    def test_round_digits(self):
        out, err = run_py("echo round(1.75 kg, 1);\necho round(1.75 kg, 1000000);\n")
        self.assertEqual(out, ["1.8 kg"])                                   # was: decimal.InvalidOperation
        self.assertEqual(err[0], "ArithmeticError")

    def test_recursion_limit(self):
        src = "function Number f(Number n) { if (n <= 0) { return 0; } return 1 + f(n - 1); }\n"
        self.assertEqual(run_py(src + "echo f(199);\n"), (["199"], None))
        self.assertEqual(run_py(src + "echo f(5000);\n")[1][:2], ("RecursionLimit", "too many nested calls"))

    def test_numbers_without_float_noise(self):
        self.assertEqual(_fmt_num(1000088.0000000001), "1000088")
        self.assertEqual(_fmt_num(16600000.000000002), "16600000")
        self.assertEqual(_fmt_num(2.5), "2.5")
        self.assertEqual(_fmt_num(float("inf")), "inf")
        out, _ = run_py("var s = 88 percent;\ns += 1000000 percent;\necho s;\n")
        self.assertEqual(out, ["1000088 percent"])                          # was: 1e+06 percent

    def test_patterns_and_replacements(self):
        out, err = run_py('var p = "[0-9]{2000}";\necho "1".matches(p);\n')
        self.assertEqual(err[0], "DataError")
        self.assertIn("counts above 1000", err[1])
        out, err = run_py("echo \"2026-03-14\".replace_all('([0-9]+)-([0-9]+)-([0-9]+)', '$3/$100/$1');\n")
        self.assertEqual(err[0], "DataError")
        self.assertIn("there is no $100", err[1])
        out, err = run_py("echo \"2026-03-14\".replace_all('([0-9]+)-([0-9]+)-([0-9]+)', '$3/$2/$1');\n")
        self.assertEqual(out, ["14/03/2026"])


@unittest.skipIf(engine() is None, "the Rust engine is not built")
class SameOnBothEngines(unittest.TestCase):
    CASES = [
        "function Number f(Number n) { if (n <= 0) { return 0; } return 1 + f(n - 1); }\necho f(199);\necho f(200);\n",
        "echo round(1.75 kg, 1);\necho round(1.75 kg, 99);\n",
        "var s = 88 percent;\ns += 1000000 percent;\necho s;\necho 16.6 kg.to(mg);\n",
        'var p = "[0-9]{2000}";\necho "1".matches(p);\n',
        "var p = 'a{1e-9}';\necho \"a\".matches(p);\n",
        "echo \"2026-03-14\".replace_all('([0-9]+)-([0-9]+)-([0-9]+)', '$3/$100/$1');\n",
        "echo \"2026-03-14\".replace_all('([0-9]+)-([0-9]+)-([0-9]+)', '$3/$2/$1');\n",
        "unit gtt = 2.5 mL;\necho (30 gtt/min).to(mL/ms);\necho round(exp(lgamma(100)));\n",
        "class O { bpm hr; percent spo2; }\necho to_json(new O(hr: 1000000 bpm, spo2: 7 percent));\n",
        "class O { bpm hr; }\nvar t = from_json('{\"hr\": --1}', as: O);\n",
    ]

    def test_cases(self):
        for src in self.CASES:
            with self.subTest(src=src):
                self.assertEqual(run_py(src), run_rust(src))


class Messages(unittest.TestCase):
    def test_no_tests_message_is_friendly(self):
        d = tempfile.mkdtemp(prefix="pulse-sweep-")
        path = os.path.join(d, "t.pulse")
        with open(path, "w", encoding="utf-8") as f:
            f.write("echo 1;\n")
        env = dict(os.environ, PYTHONPATH=ROOT, PYTHONIOENCODING="utf-8")
        r = subprocess.run([sys.executable, "-m", "pulse", "test", "t.pulse"], cwd=d, capture_output=True,
                           text=True, env=env, timeout=60)
        self.assertIn("no tests yet", r.stdout)
        self.assertIn('assert 2 kg + 500 g == 2.5 kg;', r.stdout)
        self.assertNotIn("max_dose", r.stdout)


if __name__ == "__main__":
    unittest.main()
