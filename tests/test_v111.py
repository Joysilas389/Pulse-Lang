"""v1.11: the foundation libraries (renal, vitals, scores, dosing, labs, terminology)."""
import json
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pulse import compile_source, run_source  # noqa: E402
from pulse import packages as P  # noqa: E402
from pulse.interpreter import Interpreter  # noqa: E402

REGISTRY = os.path.join(ROOT, "registry")
NEW = ("renal", "vitals", "scores", "dosing", "labs", "terminology")


def quiet(*a):
    pass


class WithRegistry(unittest.TestCase):
    registry = REGISTRY

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.old_reg = os.environ.get("PULSE_REGISTRY")
        os.environ["PULSE_REGISTRY"] = self.registry

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)
        if self.old_reg is None:
            os.environ.pop("PULSE_REGISTRY", None)
        else:
            os.environ["PULSE_REGISTRY"] = self.old_reg

    def run_in_project(self, src):
        out = []
        run_source(src, out=out.append, path=os.path.join(self.dir, "main.pulse"))
        return out


class FoundationLibraries(WithRegistry):
    def test_listed_in_the_index(self):
        with open(os.path.join(REGISTRY, "index.json"), encoding="utf-8") as fh:
            index = json.load(fh)["packages"]
        for name in NEW:
            self.assertIn(name, index)
            self.assertTrue(index[name]["description"])

    def test_each_has_readme_and_passing_tests(self):
        # tests run from an installed copy, so libraries that import others find them
        P.init_project(self.dir)
        for name in NEW:
            P.install(self.dir, name, out=quiet)
            folder = os.path.join(self.dir, "pulse_modules", name)
            self.assertTrue(os.path.isfile(os.path.join(folder, "README.md")), name)
            path = os.path.join(folder, f"{name}_test.pulse")
            with open(path, encoding="utf-8") as fh:
                prog, syms, _ = compile_source(fh.read(), path)
            results = list(Interpreter(syms, out=quiet).run_tests(prog))
            self.assertTrue(results, name)
            failed = [r for r in results if r[1] is not None]   # (name, error or None)
            self.assertEqual(failed, [], name)

    def test_install_all_six_and_use_them(self):
        P.init_project(self.dir)
        for name in NEW:
            P.install(self.dir, name, out=quiet)
        out = self.run_in_project("""import renal;
import labs;
import terminology;
import dosing;
echo ckd_stage(egfr_ckd_epi(1.0 mg/dL, 60, false));
echo flag_potassium(6.8 mmol/L);
echo icd10_to_icd11("J18.9");
echo volume_for_dose(250 mg, 50 mg/mL);""")
        self.assertEqual(out, ["G2", "HH", "CA40", "5 mL"])


class Dependencies(WithRegistry):
    def setUp(self):
        self.reg = tempfile.mkdtemp()
        shutil.copytree(os.path.join(REGISTRY, "packages", "fluids"), os.path.join(self.reg, "packages", "fluids"))
        lib = os.path.join(self.reg, "packages", "wardfluids", "1.0.0")
        os.makedirs(lib)
        with open(os.path.join(lib, "wardfluids.pulse"), "w") as fh:
            fh.write("import fluids;\n\nfunction mL/h ward_rate(kg weight) { return maintenance_rate(weight); }\n")
        with open(os.path.join(lib, "pulse-lib.json"), "w") as fh:
            json.dump({"name": "wardfluids", "version": "1.0.0", "main": "wardfluids.pulse",
                       "files": ["wardfluids.pulse"], "dependencies": {"fluids": "1.0.0"}}, fh)
        P.build_index(self.reg)
        self.registry = self.reg
        super().setUp()

    def tearDown(self):
        super().tearDown()
        shutil.rmtree(self.reg, ignore_errors=True)

    def test_dependency_installed_first(self):
        P.init_project(self.dir)
        P.install(self.dir, "wardfluids", out=quiet)
        self.assertEqual(sorted(P.installed(self.dir)), ["fluids", "wardfluids"])
        self.assertEqual(P.read_manifest(self.dir)["dependencies"], {"wardfluids": "1.0.0"})
        self.assertEqual(self.run_in_project("import wardfluids;\necho ward_rate(14 kg);"), ["48 mL/h"])


if __name__ == "__main__":
    unittest.main()
