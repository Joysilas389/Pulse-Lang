"""v1.12: clinical care libraries (growth, maternal, meds, oncology, fluids 1.1), no overlaps,
example clinical tools, ehr immunizations."""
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
from pulse.units import format_units  # noqa: E402

REGISTRY = os.path.join(ROOT, "registry")
NEW = ("growth", "maternal", "meds", "oncology", "fluids")


def quiet(*a):
    pass


def all_libraries():
    with open(os.path.join(REGISTRY, "index.json"), encoding="utf-8") as fh:
        return sorted(json.load(fh)["packages"])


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

    def run_file(self, path):
        out = []
        with open(path, encoding="utf-8") as fh:
            run_source(fh.read(), out=out.append, path=path)
        return out


class ClinicalCareLibraries(Project):
    def test_every_library_installs_and_passes_its_tests(self):
        P.init_project(self.dir)
        for name in all_libraries():
            P.install(self.dir, name, out=quiet)
        for name in all_libraries():
            path = os.path.join(self.dir, "pulse_modules", name, f"{name}_test.pulse")
            with open(path, encoding="utf-8") as fh:
                prog, syms, _ = compile_source(fh.read(), path)
            results = list(Interpreter(syms, out=quiet).run_tests(prog))
            self.assertTrue(results, name)
            self.assertEqual([r for r in results if r[1] is not None], [], name)

    def test_all_libraries_import_together_without_clashes(self):
        """No two libraries declare the same name: one program can use them all."""
        P.init_project(self.dir)
        for name in all_libraries():
            P.install(self.dir, name, out=quiet)
        src = "".join(f"import {n};\n" for n in all_libraries()) + 'echo "ok";\n'
        path = os.path.join(self.dir, "all.pulse")
        out = []
        run_source(src, out=out.append, path=path)
        self.assertEqual(out, ["ok"])

    def test_reuse_instead_of_copies(self):
        P.init_project(self.dir)
        P.install(self.dir, "oncology", out=quiet)
        self.assertEqual(sorted(P.installed(self.dir)), ["dosing", "labs", "oncology", "renal"])
        P.install(self.dir, "scores", out=quiet)
        self.assertIn("gcs", P.installed(self.dir))
        with open(os.path.join(REGISTRY, "packages", "scores", "1.1.0", "scores.pulse"), encoding="utf-8") as fh:
            self.assertNotIn("function int gcs_total", fh.read())

    def test_readmes_and_manifests(self):
        with open(os.path.join(REGISTRY, "index.json"), encoding="utf-8") as fh:
            index = json.load(fh)["packages"]
        for name in NEW:
            ver = index[name]["latest"]
            self.assertTrue(os.path.isfile(os.path.join(REGISTRY, "packages", name, ver, "README.md")), name)
        self.assertEqual(index["fluids"]["latest"], "1.1.0")
        self.assertEqual(index["maternal"]["versions"]["1.0.0"]["dependencies"], {"vitals": "1.0.0"})


class ExampleTools(Project):
    def test_clinical_tools_run(self):
        folder = os.path.join(self.dir, "tools")
        shutil.copytree(os.path.join(ROOT, "examples", "clinical-tools"), folder,
                        ignore=shutil.ignore_patterns("pulse_modules"))
        P.install_all(folder, out=quiet)
        out = self.run_file(os.path.join(folder, "nutrition_clinic.pulse"))
        self.assertIn("1 of 3 children have severe acute malnutrition", out)
        out = self.run_file(os.path.join(folder, "antenatal_visit.pulse"))
        self.assertTrue(out[0].startswith("GA 32+5, EDD 2026-10-08"))
        out = self.run_file(os.path.join(folder, "discharge_meds.pulse"))
        self.assertIn("INTERACTION warfarin + metronidazole (major): INR rises: more bleeding", out)
        out = self.run_file(os.path.join(folder, "chemo_check.pulse"))
        self.assertIn("carboplatin AUC 5: 514 mg (banded 500 mg)", out)


class Smaller(unittest.TestCase):
    def test_ehr_vaccines_due(self):
        out = []
        run_source('''import ehr;
var given = [Immunization(patient: "r1", vaccine: "BCG", given: date("2026-01-01")),
             Immunization(patient: "r1", vaccine: "OPV", given: date("2026-01-01")),
             Immunization(patient: "r1", vaccine: "HepB", given: date("2026-01-01"))];
echo vaccines_due(date("2026-01-01"), date("2026-02-20"), given);''', out=out.append)
        self.assertEqual(out, ["[Penta 1, OPV 2, PCV 1, Rota 1]"])

    def test_units_with_two_denominators(self):
        self.assertEqual(format_units({"mL": 1, "kg": -1, "h": -1}), "mL/kg/h")
        out = []
        run_source("echo 140 mL / 70 kg / 4 h;", out=out.append)
        self.assertEqual(out, ["0.5 mL/kg/h"])


if __name__ == "__main__":
    unittest.main()
