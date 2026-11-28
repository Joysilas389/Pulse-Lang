"""v1.13: clinical trial libraries (trials, ecrf, safety, cdisc, standardize) and the
end-to-end trial pipeline, with the standardization agent inside the safety cage."""
import json
import os
import shutil
import sys
import tempfile
import unittest
import xml.dom.minidom

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pulse import compile_source  # noqa: E402
from pulse import packages as P  # noqa: E402
from pulse.interpreter import Interpreter  # noqa: E402
from pulse.model import ScriptedProvider  # noqa: E402

REGISTRY = os.path.join(ROOT, "registry")
NEW = ("trials", "ecrf", "safety", "cdisc", "standardize")


def quiet(*a):
    pass


class TrialPipeline(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.old_reg = os.environ.get("PULSE_REGISTRY")
        os.environ["PULSE_REGISTRY"] = REGISTRY
        self.folder = os.path.join(self.dir, "trial")
        shutil.copytree(os.path.join(ROOT, "examples", "clinical-trial"), self.folder,
                        ignore=shutil.ignore_patterns("pulse_modules", "out"))
        os.makedirs(os.path.join(self.folder, "out"))
        P.install_all(self.folder, out=quiet)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)
        if self.old_reg is None:
            os.environ.pop("PULSE_REGISTRY", None)
        else:
            os.environ["PULSE_REGISTRY"] = self.old_reg

    def run_pipeline(self):
        path = os.path.join(self.folder, "trial_pipeline.pulse")
        with open(path, encoding="utf-8") as fh:
            prog, syms, _ = compile_source(fh.read(), path)
        out = []
        old = os.getcwd()
        os.chdir(self.folder)
        try:
            Interpreter(syms, out=out.append, model=ScriptedProvider(os.path.join(self.folder, "answers.json"))).run(prog)
        finally:
            os.chdir(old)
        return out

    def test_pipeline_end_to_end(self):
        out = self.run_pipeline()
        self.assertIn("query: [open] I.SPO2: 101 % is outside the expected range 50-100: please confirm", out)
        self.assertIn("form F.VITALS is complete", out)
        self.assertIn('VSTESTCD: "pulse ox reading" -> "OXYSAT" by agent (signed off by Data manager K. Mensah)', out)
        self.assertIn("DM: 1 record(s), conforms", out)
        self.assertIn("VS: 2 record(s), conforms", out)
        self.assertIn("AE: 1 record(s), conforms", out)

    def test_agent_answer_outside_codelist_is_blocked(self):
        out = self.run_pipeline()
        self.assertIn("agent proposes SATS for \"sats\": blocked [in_codelist: 'SATS' is not in codelist VSTESTCD]", out)

    def test_exports_are_valid(self):
        self.run_pipeline()
        with open(os.path.join(self.folder, "out", "vs.json"), encoding="utf-8") as fh:
            vs = json.load(fh)
        self.assertEqual(vs["datasetJSONVersion"], "1.1.0")
        self.assertEqual(vs["records"], 2)
        names = [c["name"] for c in vs["columns"]]
        self.assertEqual(vs["rows"][1][names.index("VSTESTCD")], "OXYSAT")
        self.assertEqual(vs["rows"][1][names.index("VSSTRESN")], 97)
        doc = xml.dom.minidom.parse(os.path.join(self.folder, "out", "odm.xml"))
        items = {i.getAttribute("ItemOID"): i.getAttribute("Value") for i in doc.getElementsByTagName("ItemData")}
        self.assertEqual(items["I.SPO2"], "97")

    def test_each_trial_library_has_readme_and_tests(self):
        for name in NEW:
            folder = os.path.join(REGISTRY, "packages", name, "1.0.0")
            for f in ("README.md", "pulse-lib.json", f"{name}_test.pulse"):
                self.assertTrue(os.path.isfile(os.path.join(folder, f)), f"{name}/{f}")


if __name__ == "__main__":
    unittest.main()
