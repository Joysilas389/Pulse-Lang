"""v2.1: pulse fmt, pulse repl, Argon's info bar, the Rust engine by default, and reading
data (load, from_json, read_json) on the Rust engine."""
import glob
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pulse import compile_source  # noqa: E402
from pulse.argon.complete import hover  # noqa: E402
from pulse.engine import find_engine  # noqa: E402
from pulse.fmt import format_source, same_tokens  # noqa: E402
from pulse import repl  # noqa: E402

MESSY = "function int f(int x){\nif (x > 1) {\n\treturn 1;   \n}\n\n\n\nreturn foo(1,\n         2);\n}\n\n\n"
TIDY = "function int f(int x){\n    if (x > 1) {\n        return 1;\n    }\n\n    return foo(1,\n             2);\n}\n"


class Fmt(unittest.TestCase):
    def test_tidies_layout(self):
        self.assertEqual(format_source(MESSY), TIDY)

    def test_every_program_keeps_its_tokens_and_is_stable(self):
        files = glob.glob(os.path.join(ROOT, "examples", "**", "*.pulse"), recursive=True) + \
            glob.glob(os.path.join(ROOT, "registry", "packages", "*", "*", "*.pulse"))
        self.assertGreater(len(files), 100)
        for f in files:
            with open(f, encoding="utf-8") as fh:
                src = fh.read()
            new = format_source(src)
            self.assertTrue(same_tokens(src, new), f)
            self.assertEqual(format_source(new), new, f)

    def test_strings_are_never_touched(self):
        src = "var m = 'MSH|^~\\\\&|LAB\n    PID|1';\necho m;\n"
        self.assertEqual(format_source(src), src)

    def test_cli(self):
        d = tempfile.mkdtemp()
        try:
            p = os.path.join(d, "m.pulse")
            with open(p, "w") as fh:
                fh.write("var x = 1;\nif (x > 0) {\necho x;\n}\n")
            env = dict(os.environ, PYTHONPATH=ROOT)
            r = subprocess.run([sys.executable, "-m", "pulse", "fmt", "--check", p], capture_output=True, text=True, env=env)
            self.assertEqual(r.returncode, 1)
            subprocess.run([sys.executable, "-m", "pulse", "fmt", p], capture_output=True, env=env)
            with open(p) as fh:
                self.assertIn("    echo x;", fh.read())
        finally:
            shutil.rmtree(d)


class Repl(unittest.TestCase):
    def run_lines(self, lines):
        it = iter(lines)
        out = []

        def inp(prompt):
            try:
                return next(it)
            except StopIteration:
                raise EOFError
        d = tempfile.mkdtemp()
        try:
            repl.main(d, inp, out.append)
        finally:
            shutil.rmtree(d)
        return out

    def test_expressions_variables_functions(self):
        out = self.run_lines(["12 mg + 0.5 g", "var w = 18 kg;", "function Number dose(Number kg) {",
                              "return kg * 15;", "}", "dose(20)", "w"])
        self.assertIn("512 mg", out)
        self.assertIn("300", out)
        self.assertIn("18 kg", out)

    def test_refuses_what_run_refuses(self):
        out = self.run_lines(["var w = 18 kg;", "w + 3 mmHg", "w"])
        self.assertTrue(any("UnitError" in o for o in out))
        self.assertEqual([o for o in out if o][-1], "18 kg")


class Hover(unittest.TestCase):
    SRC = ('class Child { name: Text; confidential String nhis; }\nfunction Number dose(Number w) { return w * 15; }\n'
           'var c = Child(name: "Ama", nhis: "X1");\nvar ident = c.nhis;\nvar d = 250 mg;\necho d;\n')

    def at(self, needle, k=1):
        compiled = compile_source(self.SRC, "/tmp/h.pulse")[:2]
        return hover(compiled, "/tmp/h.pulse", self.SRC, self.SRC.find(needle) + k)["text"]

    def test_types_units_and_confidential(self):
        self.assertEqual(self.at("echo d", 5), "d: mg [mass]  (variable)")
        self.assertIn("confidential patient data", self.at("var ident", 5))
        self.assertIn("confidential patient data", self.at("c.nhis", 3))
        self.assertTrue(self.at("dose(Number").startswith("function dose(w: Number)"))
        self.assertIn("a unit of mass", self.at("mg;"))
        self.assertIn("holds confidential patient data", self.at("Child {"))


@unittest.skipIf(find_engine() is None, "the Rust engine is not built")
class RustByDefault(unittest.TestCase):
    def test_auto_uses_rust_and_reads_data(self):
        d = tempfile.mkdtemp()
        try:
            with open(os.path.join(d, "kids.csv"), "w") as fh:
                fh.write('name,weight\nAma,18.5 kg\n"Kofi, Jr",4200 g\n')
            src = ('class Kid { name: Text; weight: kg; }\nfor (Kid k : load(Kid, from: "kids.csv")) { echo k; }\n'
                   'echo from_json(\'{"name": "Esi", "weight": "3500 g"}\', as: Kid);\n')
            p = os.path.join(d, "t.pulse")
            with open(p, "w") as fh:
                fh.write(src)
            env = dict(os.environ, PYTHONPATH=ROOT)
            outs = [subprocess.run([sys.executable, "-m", "pulse", "run", "--engine", e, p], capture_output=True,
                                   text=True, env=env, cwd=d) for e in ("auto", "python", "rust")]
            self.assertEqual(outs[0].stdout, outs[1].stdout)
            self.assertEqual(outs[1].stdout, outs[2].stdout)
            self.assertEqual(outs[2].stderr, "")     # no fallback
            self.assertIn("Kid(name: Kofi, Jr, weight: 4.2 kg)", outs[0].stdout)
        finally:
            shutil.rmtree(d)


if __name__ == "__main__":
    unittest.main()
