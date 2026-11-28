"""Pulse v1.10 tests: the guide's examples, ICD-11, super, and fixes found while writing the guide."""
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pulse import CompileErrors, compile_source, run_source  # noqa: E402
from pulse import codes  # noqa: E402


def run(src):
    out = []
    run_source(src, out=out.append)
    return out


def errors(src):
    try:
        compile_source(src)
    except CompileErrors as ce:
        return [(d.kind, d.message) for d in ce.diags if d.severity == "error"]
    return []


class Guide(unittest.TestCase):
    def test_every_guide_example_prints_what_the_guide_says(self):
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "guide_check.py")],
                           capture_output=True, text=True, timeout=600)
        self.assertEqual(r.returncode, 0, r.stdout[-4000:] + r.stderr[-2000:])
        self.assertIn(" 0 difference(s)", r.stdout)


class ICD11(unittest.TestCase):
    def test_valid_codes(self):
        for c in ("1F40", "1F40.0", "CA40", "5A11", "BA00", "2C25.0&XT8W", "1F40/CA40", "MG26"):
            self.assertIsNone(codes.problem("ICD11", c), c)

    def test_invalid_codes(self):
        for c in ("1I40", "1O40", "J18.9", "1F4", "F40", "1F40.000", ""):
            self.assertIsNotNone(codes.problem("ICD11", c), c)
        self.assertIn("looks like ICD-10", codes.problem("ICD11", "J18.9"))

    def test_display_and_language(self):
        out = run('ICD11 a = ICD11("1f40.0"); echo a; echo a.display; echo a.system;')
        self.assertEqual(out, ["1F40.0", "Malaria due to Plasmodium falciparum", "ICD11"])
        self.assertEqual(errors('ICD11 a = ICD11("J18.9");')[0][0], "CodeError")
        self.assertTrue(errors('ICD11 a = ICD11("1F40"); ICD10 b = ICD10("B54"); echo a == b;'))


class Super(unittest.TestCase):
    SRC = """
class Patient { String name; function String describe() { return "P " + this.name; } }
class Child extends Patient { function String describe() { return super.describe() + " child"; } }
class Neonate extends Child { function String describe() { return parent::describe() + " neonate"; } }
"""

    def test_super_and_parent(self):
        out = run(self.SRC + 'echo new Neonate(name: "A").describe(); echo new Child(name: "B").describe();')
        self.assertEqual(out, ["P A child neonate", "P B child"])

    def test_super_errors(self):
        self.assertEqual(errors('class A { function int f() { return super.f(); } }')[0][0], "NameError")
        self.assertEqual(errors(self.SRC + 'class X extends Patient { function int g() { return super.nope(); } }')[0][0],
                         "NameError")
        self.assertEqual(errors('echo super.x;')[0][0], "SyntaxError")

    def test_parent_is_still_a_name(self):
        self.assertEqual(run('var parent = 3; echo parent + 1;'), ["4"])


class Fixes(unittest.TestCase):
    def test_mixed_list_uses_common_protocol_or_parent(self):
        src = """
interface Score { function int score(); }
class A implements Score { function int score() { return 1; } }
class B implements Score { function int score() { return 2; } }
List<Score> s = [new A(), new B()];
foreach ($s as $x) { echo x.score(); }
class P { String n; } class C1 extends P { } class C2 extends P { }
List<P> ps = [new C1(n: "a"), new C2(n: "b")];
echo ps.length;
"""
        self.assertEqual(run(src), ["1", "2", "2"])

    def test_round_half_up(self):
        self.assertEqual(run('echo round(244.5 mg); echo round(2.5); echo round(-2.5); echo format(2.345, decimals: 2);'),
                         ["245 mg", "3", "-3", "2.35"])

    def test_echo_list_literal(self):
        self.assertEqual(run('echo [1, 2];'), ["[1, 2]"])

    def test_unit_name_clash(self):
        e = errors('var h = 4 hours; var r = 500 mL / h;')
        self.assertEqual(e[0][0], "NameError")
        self.assertIn("both a variable and a unit", e[0][1])

    def test_redact_keeps_brackets(self):
        out = run('echo redact("Mother (0244123456) called");')
        self.assertEqual(out, ["Mother ([PHONE]) called"])

    def test_impossible_date_message(self):
        self.assertIn("no such day", errors('Date d = date("2026-02-31");')[0][1])

    def test_find_keeps_first_saved_order(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "w.pulse")
            prog = ('class C { String n; } records("w.db"); save(new C(n: "a")); save(new C(n: "b"));'
                    'C a = find(C).first(); a.n = "a2"; save(a); foreach (find(C) as $c) { echo c.n; }')
            with open(path, "w") as fh:
                fh.write(prog)
            r = subprocess.run([sys.executable, "-m", "pulse", "run", path], capture_output=True, text=True,
                               cwd=d, env=dict(os.environ, PYTHONPATH=ROOT))
            self.assertEqual(r.stdout.split(), ["a2", "b"], r.stderr)
            db = sqlite3.connect(os.path.join(d, "w.db"))
            try:
                self.assertTrue(db.execute("select count(*) from records").fetchone())
            finally:
                db.close()      # Windows cannot delete an open file

    def test_warnings_on_error_lines_are_hidden(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "e.pulse")
            with open(path, "w") as fh:
                fh.write('ech "x";\n')
            r = subprocess.run([sys.executable, "-m", "pulse", "run", path], capture_output=True, text=True,
                               env=dict(os.environ, PYTHONPATH=ROOT))
            self.assertIn("NameError", r.stderr)
            self.assertNotIn("Unused", r.stderr)


if __name__ == "__main__":
    unittest.main()
