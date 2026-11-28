"""v1.14: bioinformatics libraries (sequence, genomics, variants, pharmacogenomics), the
genomics report example, and interpolation errors reported where they happen."""
import json
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pulse import compile_source  # noqa: E402
from pulse import packages as P  # noqa: E402
from pulse.errors import CompileErrors  # noqa: E402
from pulse.interpreter import Interpreter  # noqa: E402

REGISTRY = os.path.join(ROOT, "registry")
NEW = ("sequence", "genomics", "variants", "pharmacogenomics")


def quiet(*a):
    pass


class Project(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.old_reg = os.environ.get("PULSE_REGISTRY")
        os.environ["PULSE_REGISTRY"] = REGISTRY

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)
        if self.old_reg is None:
            os.environ.pop("PULSE_REGISTRY", None)
        else:
            os.environ["PULSE_REGISTRY"] = self.old_reg

    def run_file(self, folder, name):
        path = os.path.join(folder, name)
        with open(path, encoding="utf-8") as fh:
            prog, syms, _ = compile_source(fh.read(), path)
        out = []
        old = os.getcwd()
        os.chdir(folder)
        try:
            Interpreter(syms, out=out.append).run(prog)
        finally:
            os.chdir(old)
        return out


class GenomicsReport(Project):
    def test_report(self):
        folder = os.path.join(self.dir, "genomics")
        shutil.copytree(os.path.join(ROOT, "examples", "genomics"), folder,
                        ignore=shutil.ignore_patterns("pulse_modules"))
        P.install_all(folder, out=quiet)
        out = self.run_file(folder, "genomics_report.pulse")
        self.assertIn("normal protein starts MVHLTPEE, sickle starts MVHLTPVE", out)
        self.assertIn("2 calls, 1 passed the filters", out)
        self.assertIn("HBB NM_000518.5:c.20A>T (substitution, SNV): heterozygous", out)
        self.assertIn("ACMG for rs334 with PS3, PM5, PP3, PP4: Likely pathogenic", out)
        self.assertTrue(any(line.startswith("ACTION efavirenz:") for line in out))
        self.assertIn("codeine: use the label dose", out)
        self.assertFalse(any("Kofi" in line for line in out))


class BioLibraries(Project):
    def test_each_installs_and_passes(self):
        for name in NEW:
            folder = os.path.join(self.dir, name)
            os.makedirs(folder)
            with open(os.path.join(folder, "pulse.json"), "w") as fh:
                json.dump({"name": "t", "version": "0.1.0", "dependencies": {name: "1.0.0"}}, fh)
            P.install_all(folder, out=quiet)
            lib = os.path.join(folder, "pulse_modules", name)
            path = os.path.join(lib, f"{name}_test.pulse")
            with open(path, encoding="utf-8") as fh:
                prog, syms, _ = compile_source(fh.read(), path)
            results = list(Interpreter(syms, out=quiet).run_tests(prog))
            self.assertTrue(results, name)
            for test, err in results:
                self.assertIsNone(err, f"{name}: {test}: {err}")

    def test_imports_chain(self):
        with open(os.path.join(REGISTRY, "index.json"), encoding="utf-8") as fh:
            index = json.load(fh)
        self.assertIn("genomics", json.dumps(index))
        for name, dep in (("genomics", "sequence"), ("variants", "genomics")):
            with open(os.path.join(REGISTRY, "packages", name, "1.0.0", "pulse-lib.json")) as fh:
                self.assertIn(dep, json.load(fh)["dependencies"])

    def test_readmes_and_manifests(self):
        for name in NEW:
            folder = os.path.join(REGISTRY, "packages", name, "1.0.0")
            with open(os.path.join(folder, "pulse-lib.json")) as fh:
                files = json.load(fh)["files"]
            for f in ("README.md", f"{name}.pulse", f"{name}_test.pulse"):
                self.assertIn(f, files, f"{name}: {f}")
                self.assertTrue(os.path.isfile(os.path.join(folder, f)), f"{name}/{f}")


class InterpolationErrors(unittest.TestCase):
    def diag(self, src):
        with self.assertRaises(CompileErrors) as cm:
            compile_source(src, "t.pulse")
        return cm.exception.diags[0]

    def test_lex_error_points_inside_the_string(self):
        d = self.diag('echo 1;\necho "ab {@}";\n')
        self.assertEqual((d.line, d.col), (2, 11))
        self.assertIn("inside {...}", d.message)
        self.assertIn("single quotes", d.hint)

    def test_unterminated_string_inside_braces(self):
        d = self.diag("echo 1;\necho \"ab {'x}\";\n")
        self.assertEqual(d.line, 2)
        self.assertIn("unterminated string", d.message)


if __name__ == "__main__":
    unittest.main()
