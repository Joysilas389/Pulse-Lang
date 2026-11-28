"""v1.10.1: Argon dot completion, Text comparison, ln/exp/log10."""
import io
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pulse import CompileErrors, run_source  # noqa: E402
from pulse.argon.server import Argon  # noqa: E402
from pulse.argon.complete import chain_before  # noqa: E402

PROGRAM = """enum Triage { emergency, priority, queue }

class Child {
    confidential name: Text;
    weight: kg;
    born: Date;
    dx: ICD11;
    action dose() -> mg { return self.weight * 10 mg/kg; }
}

var c = Child(name: "Ama", weight: 14 kg, born: date("2022-01-01"), dx: ICD11("CA40"));
var kids = [c];
var note = "hello";
"""


def run(src):
    out = []
    run_source(src, out=out.append)
    return out


class DotCompletion(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.app = Argon(self.dir)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def labels(self, extra):
        src = PROGRAM + extra
        r = self.app.complete("t.pulse", src, len(src))
        return [i["label"] for i in r["items"]], r

    def test_object_fields_and_actions(self):
        labels, r = self.labels("echo c.")
        self.assertEqual(r["type"], "Child")
        self.assertEqual(set(labels), {"born", "dx", "name", "weight", "dose", "deidentify"})
        dose = next(i for i in r["items"] if i["label"] == "dose")
        self.assertEqual(dose["insert"], "dose()")
        self.assertIn("mg", dose["detail"])

    def test_partial_word_filters(self):
        self.assertEqual(self.labels("echo c.we")[0], ["weight"])

    def test_deidentified_hides_confidential(self):
        labels, r = self.labels("var d = c.deidentify();\necho d.")
        self.assertNotIn("name", labels)
        self.assertNotIn("deidentify", labels)
        self.assertIn("weight", labels)

    def test_chains_through_calls(self):
        self.assertEqual(self.labels("echo kids.first().born.")[0], ["day", "month", "year"])
        self.assertEqual(self.labels("echo c.dx.")[0], ["code", "display", "system"])
        self.assertEqual(self.labels("echo c.dose().")[0], ["to"])

    def test_builtin_types_and_enums(self):
        self.assertIn("upper", self.labels("echo note.")[0])
        self.assertIn("filter", self.labels("echo kids.")[0])
        self.assertEqual(self.labels("echo Triage.")[0], ["emergency", "priority", "queue"])

    def test_library(self):
        labels, r = self.labels("echo ehr.")
        self.assertEqual(r["lib"], "ehr")
        self.assertFalse(r["imported"])
        self.assertIn("is_allergic", labels)
        self.assertIn("Patient", labels)

    def test_no_list_in_numbers_strings_comments(self):
        for extra in ("echo 3.", 'echo "c.', "// c."):
            self.assertEqual(self.labels(extra)[0], [], extra)

    def test_chain_before(self):
        self.assertEqual(chain_before("x = ward.patients.first()"),
                         [("ward", False), ("patients", False), ("first", True)])
        self.assertEqual(chain_before("echo $p"), [("p", False)])
        self.assertIsNone(chain_before("echo 12"))


class TextComparison(unittest.TestCase):
    def test_text_compares_alphabetically(self):
        self.assertEqual(run('echo "J18" < "K00";\necho "b" >= "a";'), ["true", "true"])


class Logarithms(unittest.TestCase):
    def test_ln_exp_log10(self):
        self.assertEqual(run("echo round(ln(1), 2);\necho round(exp(0), 2);\necho log10(1000);"),
                         ["0", "1", "3"])

    def test_needs_plain_number(self):
        with self.assertRaises(CompileErrors):
            run("echo ln(5 kg);")

    def test_non_positive_stops(self):
        with self.assertRaises(Exception):
            run("echo ln(0);")


if __name__ == "__main__":
    unittest.main()
