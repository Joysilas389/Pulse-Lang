"""v1.15: statistics, epidemiology and health data exchange libraries (stats, epi, hl7, fhir,
omop, openehr, dicom, dhis2), overlaps removed from growth, genomics and safety, the erf()
and lgamma() built-ins and the \\r escape. Each library's own tests run in test_v112."""
import json
import math
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pulse import compile_source, run_source  # noqa: E402
from pulse import packages as P  # noqa: E402
from pulse.errors import CompileErrors  # noqa: E402

REGISTRY = os.path.join(ROOT, "registry")
NEW = ["stats", "epi", "hl7", "fhir", "omop", "openehr", "dicom", "dhis2"]


def quiet(*a):
    pass


def output(src, path="t.pulse"):
    out = []
    run_source(src, out=out.append, path=path)
    return out


def index():
    with open(os.path.join(REGISTRY, "index.json"), encoding="utf-8") as fh:
        return json.load(fh)["packages"]


class Builtins(unittest.TestCase):
    def test_erf_and_lgamma(self):
        out = output("echo round(erf(0.5) * 10000000000);\necho round(lgamma(10) * 10000000000);\necho erf(0);\n")
        self.assertEqual(out, [str(round(math.erf(0.5) * 1e10)), str(round(math.lgamma(10) * 1e10)), "0"])

    def test_carriage_return_escape(self):
        self.assertEqual(output('echo "a\\rb".split("\\r");\n'), ["[a, b]"])


class Registry(unittest.TestCase):
    def test_dependency_graph_has_no_cycles(self):
        """Libraries import each other, so the graph of latest versions must stay acyclic."""
        idx = index()
        deps = {n: idx[n]["versions"][idx[n]["latest"]].get("dependencies", {}) for n in idx}
        state = {}

        def visit(n, path):
            if state.get(n) == "done":
                return
            self.assertNotEqual(state.get(n), "open", " -> ".join(path + [n]))
            state[n] = "open"
            for d, ver in deps[n].items():
                self.assertIn(d, idx, f"{n} needs {d}")
                self.assertIn(ver, idx[d]["versions"], f"{n} needs {d} {ver}")
                visit(d, path + [n])
            state[n] = "done"

        for n in sorted(deps):
            visit(n, [])

    def test_new_libraries_and_overlap_removal(self):
        idx = index()
        for name in NEW:
            self.assertEqual(idx[name]["latest"], "1.0.0", name)
        latest = lambda n: idx[n]["versions"][idx[n]["latest"]].get("dependencies", {})
        self.assertIn("stats", latest("growth"))
        self.assertIn("stats", latest("genomics"))
        self.assertIn("stats", latest("epi"))
        self.assertIn("epi", latest("safety"))
        self.assertIn("epi", latest("dhis2"))
        self.assertIn("terminology", latest("fhir"))
        pkg = os.path.join(REGISTRY, "packages")
        for name, fn in [("growth", "function Number normal_cdf"), ("genomics", "function Number mean("),
                         ("epi", "function Number normal_cdf")]:
            ver = idx[name]["latest"]
            with open(os.path.join(pkg, name, ver, f"{name}.pulse"), encoding="utf-8") as fh:
                self.assertNotIn(fn, fh.read(), name)


class Exchange(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.old = os.environ.get("PULSE_REGISTRY")
        os.environ["PULSE_REGISTRY"] = REGISTRY
        P.init_project(self.dir)
        for n in ["fhir", "openehr", "dhis2", "hl7"]:
            P.install(self.dir, n, out=quiet)
        self.path = os.path.join(self.dir, "t.pulse")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)
        if self.old is None:
            os.environ.pop("PULSE_REGISTRY", None)
        else:
            os.environ["PULSE_REGISTRY"] = self.old

    def test_json_outputs_parse(self):
        src = '''import fhir;
import openehr;
import dhis2;
var b = bundle("transaction", "https://fhir.example.org/fhir");
b.add(patient_resource("p1", "Owusu", "Ama", "female", "2022-03-14"));
b.add(observation_resource("o1", "p1", "718-7", "Hemoglobin", 7.9, "g/dL", "2026-11-28T08:30:00Z", "laboratory"));
echo bundle_json(b);
var c = flat_composition("vital_signs.v1", "en", "GH", "Nurse A. Mensah");
add_blood_pressure(c, "vital_signs/blood_pressure:0/any_event:0", 128, 84);
echo flat_json(c);
echo data_value_set_json("BfMAe6Itzgt", "2026-11-28", [DataValue(data_element: "s46m5MS0hxu", period: "202611", org_unit: "DiszpKrYNg8", value: "12")]);
'''
        out = output(src, self.path)
        bundle, flat, dvs = (json.loads(x) for x in out)
        self.assertEqual(bundle["resourceType"], "Bundle")
        self.assertEqual(bundle["entry"][1]["request"], {"method": "PUT", "url": "Observation/o1"})
        self.assertEqual(flat["vital_signs/blood_pressure:0/any_event:0/systolic|magnitude"], 128)
        self.assertEqual(dvs["dataValues"][0]["value"], "12")

    def test_hl7_patient_identifiers_stay_confidential(self):
        src = ('import hl7;\nText m = "MSH|^~\\\\&|LAB|KBTH|EHR|KBTH|20261128||ORU^R01|1|P|2.5\\r'
               'PID|1||KBTH-001234^^^KBTH^MR||Owusu^Ama";\necho repetitions(m, "PID", 3);\n')
        with self.assertRaises(CompileErrors) as cm:
            compile_source(src, self.path)
        self.assertTrue(any(d.kind == "PHILeak" for d in cm.exception.diags))


if __name__ == "__main__":
    unittest.main()
