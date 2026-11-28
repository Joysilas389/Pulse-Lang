"""v1.14.1: hardening after an outside review. declassify() and pulse audit, genotypes
confidential again, Pulse's own random number generator, relative number comparison,
sha256(), and the library fixes (each library's own tests run in test_v112)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pulse import compile_source, run_source  # noqa: E402
from pulse import packages as P  # noqa: E402
from pulse.errors import CompileErrors  # noqa: E402
from pulse.interpreter import Interpreter  # noqa: E402
from pulse.prng import Xoshiro256  # noqa: E402

REGISTRY = os.path.join(ROOT, "registry")

ADVICE = '''
class Patient {
    confidential String name;
    confidential String genotype;
}
class Advice {
    drug: Text;
    advice: Text;
}
function Advice advise(Text g) {
    return Advice(drug: "efavirenz", advice: g == "*6/*6" ? "start at 400 mg" : "usual dose");
}
var p = new Patient(name: "Kofi", genotype: "*6/*6");
'''


def quiet(*a):
    pass


def errors(src):
    try:
        compile_source(src, "t.pulse")
    except CompileErrors as ce:
        return [d for d in ce.diags if d.severity == "error"]
    return []


def output(src):
    out = []
    prog, syms, _ = compile_source(src, "t.pulse")
    Interpreter(syms, out=out.append).run(prog)
    return out


class Declassify(unittest.TestCase):
    def test_raw_genotype_never_prints(self):
        errs = errors(ADVICE + "echo p.genotype;\n")
        self.assertTrue(errs and errs[0].kind == "PHILeak")

    def test_result_worked_out_from_it_is_confidential_too(self):
        errs = errors(ADVICE + "echo advise(p.genotype).advice;\n")
        self.assertTrue(errs and errs[0].kind == "PHILeak")

    def test_declassified_result_prints_and_is_audited(self):
        src = ADVICE + 'echo declassify(advise(p.genotype).advice, reason: "efavirenz dosing");\n'
        prog, syms, _ = compile_source(src, "t.pulse")
        self.assertEqual([(line, reason) for _, line, _, reason in syms.declassified], [(14, "efavirenz dosing")])
        out = []
        it = Interpreter(syms, out=out.append)
        it.run(prog)
        self.assertEqual(out, ["start at 400 mg"])
        self.assertTrue(any(e["event"] == "declassify" and e["reason"] == "efavirenz dosing" for e in it.audit))

    def test_whole_result_object(self):
        out = output(ADVICE + 'Advice a = declassify(advise(p.genotype), reason: "prescriber");\necho a.advice;\n')
        self.assertEqual(out, ["start at 400 mg"])

    def test_refuses_the_raw_value(self):
        for expr in ("p.genotype", '"x" + p.genotype', "p.genotype.length"):
            errs = errors(ADVICE + f'echo declassify({expr}, reason: "r");\n')
            self.assertTrue(any("can't release the confidential value" in d.message for d in errs), expr)

    def test_refuses_a_variable_holding_the_raw_value(self):
        errs = errors(ADVICE + 'Text g = p.genotype;\necho declassify(g, reason: "r");\n')
        self.assertTrue(any("can't release the confidential value 'g'" in d.message for d in errs))

    def test_refuses_a_record_with_confidential_fields(self):
        errs = errors(ADVICE + 'echo declassify(p, reason: "r");\n')
        self.assertTrue(any("has confidential fields" in d.message for d in errs))

    def test_needs_a_literal_reason(self):
        errs = errors(ADVICE + "echo declassify(advise(p.genotype).advice);\n")
        self.assertTrue(any("needs a reason" in d.message for d in errs))
        errs = errors(ADVICE + 'Text why = "x";\necho declassify(advise(p.genotype).advice, reason: why);\n')
        self.assertTrue(any("needs a reason" in d.message for d in errs))

    def test_class_with_confidential_fields_still_refuses_laundering(self):
        src = 'class P { confidential String g; }\nclass Q { confidential String n; String copy; }\n' \
              'var p = new P(g: "x");\nvar q = Q(n: "a", copy: p.g);\n'
        self.assertTrue(any("non-confidential field 'Q.copy'" in d.message for d in errors(src)))


class Audit(unittest.TestCase):
    def test_audit_report_for_the_genomics_example(self):
        d = tempfile.mkdtemp()
        old = os.environ.get("PULSE_REGISTRY")
        os.environ["PULSE_REGISTRY"] = REGISTRY
        try:
            folder = os.path.join(d, "genomics")
            shutil.copytree(os.path.join(ROOT, "examples", "genomics"), folder,
                            ignore=shutil.ignore_patterns("pulse_modules"))
            P.install_all(folder, out=quiet)
            env = dict(os.environ, PYTHONPATH=ROOT)
            r = subprocess.run([sys.executable, "-m", "pulse", "audit", "genomics_report.pulse"], cwd=folder,
                               env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("- Patient.cyp2b6 (genomics_report.pulse:", r.stdout)
            self.assertIn("- Variant.genotype (variants.pulse:", r.stdout)
            self.assertIn('"prescribing advice for the HIV clinic prescriber"', r.stdout)
            self.assertIn("- pharmacogenomics 1.1.0", r.stdout)
            self.assertRegex(r.stdout, r"pharmacogenomics\.pulse [0-9a-f]{64}")
            run = subprocess.run([sys.executable, "-m", "pulse", "run", "genomics_report.pulse"], cwd=folder,
                                 env=env, capture_output=True, text=True)
            self.assertIn("ACTION efavirenz:", run.stdout)
            self.assertNotIn("Kofi", run.stdout)
        finally:
            shutil.rmtree(d, ignore_errors=True)
            if old is None:
                os.environ.pop("PULSE_REGISTRY", None)
            else:
                os.environ["PULSE_REGISTRY"] = old


class Randomness(unittest.TestCase):
    def test_splitmix64_seeding_matches_the_published_reference(self):
        self.assertEqual(Xoshiro256(0).s, [0xE220A8397B1DCDAF, 0x6E789E6AA1B965F4,
                                           0x06C45D188009454F, 0xF88BB8A8724C81EC])

    def test_golden_xoshiro_numbers(self):
        r = Xoshiro256(42)
        self.assertEqual([r.next64() for _ in range(4)],
                         [1546998764402558742, 6990951692964543102, 12544586762248559009, 17057574109182124193])

    def test_golden_pulse_randomisation(self):
        out = output('random_seed(42);\necho shuffle(["A", "B", "C", "D", "E", "F", "G", "H"]);\n'
                     'echo random_int(1, 1000);\necho random_int(1, 6);\n')
        self.assertEqual(out, ["[H, C, E, A, D, F, B, G]", "408", "5"])

    def test_no_modulo_bias_helper_stays_in_range(self):
        r = Xoshiro256(7)
        values = {r.randint(1, 3) for _ in range(300)}
        self.assertEqual(values, {1, 2, 3})


class Numbers(unittest.TestCase):
    def test_tiny_values_compare_correctly(self):
        out = output("echo 0.0000000000001 == 0;\necho 0.000000000000001 < 0.0000000000001;\n"
                     "echo 0.1 + 0.2 == 0.3;\necho 0.24 * 1000 == 240;\n")
        self.assertEqual(out, ["false", "true", "true", "true"])

    def test_sha256(self):
        self.assertEqual(output('echo sha256("abc");\n'),
                         ["ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"])

    def test_sha256_of_confidential_data_stays_confidential(self):
        errs = errors('class P { confidential String name; }\nvar p = new P(name: "x");\necho sha256(p.name);\n')
        self.assertTrue(errs and errs[0].kind == "PHILeak")


class Governance(unittest.TestCase):
    def test_files(self):
        for f in ("CLINICAL_DISCLAIMER.md", "SECURITY.md"):
            self.assertTrue(os.path.isfile(os.path.join(ROOT, f)), f)

    def test_ci_runs_on_other_platforms(self):
        with open(os.path.join(ROOT, ".github", "workflows", "tests.yml"), encoding="utf-8") as fh:
            text = fh.read()
        for os_name in ("macos-latest", "windows-latest", "ubuntu-24.04-arm"):
            self.assertIn(os_name, text)


if __name__ == "__main__":
    unittest.main()
