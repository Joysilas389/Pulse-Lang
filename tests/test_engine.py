"""v2.0: the Rust engine gives the same results as the Python engine.

Skipped when the engine is not built (cd engine && cargo build --release)."""
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pulse import compile_source  # noqa: E402
from pulse.engine import Unsupported, find_engine, run, run_tests  # noqa: E402
from pulse.errors import PulseError  # noqa: E402

EXE = find_engine()


def rust(src):
    prog, syms, _ = compile_source(src, "t.pulse")
    out = []
    run(prog, syms, EXE, out=out.append)
    return out


@unittest.skipIf(EXE is None, "the Rust engine is not built")
class RustEngine(unittest.TestCase):
    def test_numbers_units_and_text(self):
        out = rust('echo 1.5 kg + 300 g;\necho 10 / 4;\necho round(2.5);\necho round(-2.5);\n'
                   'echo 0.1 + 0.2 == 0.3;\necho {1: "a"};\necho "dose: {12.5 mg}";\necho 1234567.5;\n')
        self.assertEqual(out, ["1.8 kg", "2.5", "3", "-3", "true", "{1.0: a}", "dose: 12.5 mg", "1.235e+06"])

    def test_classes_methods_and_lambdas(self):
        src = '''class Child { name: Text; confidential String nhis; weight: Number = 12 kg;
            action label() -> Text { return self.name + " " + text(self.weight); } }
var c = Child(name: "Ama", nhis: "X1");
echo c.deidentify();
echo c.label();
echo [3, 1, 2].map(x -> x * 10);
'''
        self.assertEqual(rust(src), ["Deidentified<Child>(name: Ama, weight: 12 kg)", "Ama 12 kg", "[30, 10, 20]"])

    def test_runtime_errors_match_python(self):
        prog, syms, _ = compile_source('var xs = [1, 2];\necho xs[2];\n', "t.pulse")
        with self.assertRaises(PulseError) as cm:
            run(prog, syms, EXE, out=lambda *_: None)
        d = cm.exception.diag
        self.assertEqual((d.kind, d.message, d.line), ("IndexError", "index 2 out of range for list of length 2", 2))

    def test_try_catch_finally(self):
        src = '''try { throw "bad"; } catch (e) { echo "caught " + e; } finally { echo "done"; }
try { echo [1][5]; } catch (e) { echo e; }
'''
        self.assertEqual(rust(src), ["caught bad", "done", "index 5 out of range for list of length 1"])

    def test_unsupported_runs_nothing(self):
        # an engine that meets something it cannot run says so before running anything
        import json
        from pulse.export import export
        prog, syms, _ = compile_source('echo "a";\n', "t.pulse")
        data = json.loads(export(prog, syms))
        data["unsupported"] = ["SomethingNew"]
        r = subprocess.run([EXE, "run"], input=(json.dumps(data) + "\n").encode(), capture_output=True)
        self.assertEqual(r.returncode, 3)
        self.assertEqual(r.stdout, b"")
        self.assertIn(b"unsupported: SomethingNew", r.stderr)

    def test_tests_mode(self):
        prog, syms, _ = compile_source('test "ok" { assert 1 + 1 == 2; }\ntest "bad" { assert 1 == 2; }\n', "t.pulse")
        res = run_tests(prog, syms, EXE)
        self.assertEqual(res[0], ("ok", None))
        self.assertEqual(res[1][1].diag.kind, "AssertionFailed")

    def test_every_program_agrees(self):
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "engine_check.py")],
                           capture_output=True, text=True, timeout=900)
        self.assertEqual(r.returncode, 0, r.stdout[-2000:])
        self.assertIn(" 0 differ", r.stdout)


if __name__ == "__main__":
    unittest.main()
