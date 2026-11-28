"""v2.2: everything runs on the Rust engine.

Agents and the safety cage, events, departments, text tools, try/finally, and (through
the host bridge) consult(), forms, confirm() and the records database all give the same
output on both engines, and none of them falls back to Python.

Skipped when the engine is not built (cd engine && cargo build --release)."""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pulse import compile_source  # noqa: E402
from pulse.engine import find_engine, run  # noqa: E402
from pulse.errors import PulseError  # noqa: E402
from pulse.interpreter import Interpreter  # noqa: E402
from pulse.model import ScriptedProvider  # noqa: E402

EXE = find_engine()


class Answers:
    """Scripted answers for form(), choose(), pick() and confirm()."""
    retry = True

    def __init__(self, answers):
        self.answers = list(answers)

    def __call__(self, kind, spec):
        if not self.answers:
            raise EOFError
        return self.answers.pop(0)


def both(src, folder=None, answers=(), model_answers=None, user=None):
    """Run on both engines (Rust first, in its own folder); return (python, rust) output + error."""
    results = []
    for engine in ("rust", "python"):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(folder or d, "t.pulse")
            if folder is None:
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(src)
            prog, syms, _ = compile_source(src, path)
            model = None
            if model_answers is not None:
                mf = os.path.join(d, "answers.json")
                with open(mf, "w", encoding="utf-8") as fh:
                    json.dump(model_answers, fh)
                model = ScriptedProvider(mf)
            out, err = [], None
            try:
                if engine == "rust":
                    run(prog, syms, EXE, out=out.append, user=user, model=model, ask=Answers(answers))
                else:
                    Interpreter(syms, out=out.append, model=model, ask=Answers(answers), user=user).run(prog)
            except PulseError as e:
                err = (e.diag.kind, e.diag.message, e.diag.line)
            results.append((out, err))
    return results[1], results[0]


@unittest.skipIf(EXE is None, "the Rust engine is not built")
class EverythingOnRust(unittest.TestCase):
    def same(self, src, **kw):
        py, rs = both(src, **kw)
        self.assertEqual(py, rs)
        return rs

    def test_agents_constraints_and_dose_history(self):
        out, err = self.same('''class Patient { weight: kg }
agent DoseAgent {
    signoff by "Nurse", "Doctor"
    action propose(Patient c) -> mg { return c.weight * 15 mg/kg because "15 mg/kg"; }
    constraint daily(mg dose, Patient c) {
        require doses_given(c, within: 4 hours) == 0 else "too soon";
        require total_given(c, within: 24 hours) + dose <= c.weight * 60 mg/kg else "over 60 mg/kg";
    }
}
let c = Patient(weight: 16 kg);
let a = DoseAgent();
for i in range(6) {
    let p = a.propose(c);
    echo p;
    if (p.status == "pending_signoff") { signoff(p, by: "Akua", role: "Nurse"); administer(p); }
    wait(5 hours);
}
audit_log();
''')
        self.assertIsNone(err)
        self.assertIn("ADMINISTERED 240 mg (signed off by Akua (Nurse)) at 5 hours", out)
        self.assertTrue(any("violations: [daily: over 60 mg/kg]" in line for line in out))

    def test_signoff_needs_the_right_role(self):
        _, err = self.same('''agent A {
    signoff by "Doctor"
    action propose(Number x) -> mg { return 5 mg because "test"; }
    constraint ok(mg d) { require d > 0 mg else "positive"; }
}
let p = A().propose(1);
signoff(p);
''', user={"name": "Ama", "role": "Nurse", "department": ""})
        self.assertEqual(err[0], "SafetyCage")

    def test_events_alerts_and_referrals(self):
        out, err = self.same('''class Child { confidential String name; int age; }
department Emergency { staff "Nurse"; }
department Paediatrics { staff "Doctor"; }
var k = new Child(name: "Kojo", age: 2);
var h = handover(k, to: Paediatrics, note: "stable", from: Emergency);
accept(h, note: "ok");
echo responsible(k);
on fever(float t, List<float> earlier) when t > 38 { echo "fever {t}, before {earlier}"; }
emit fever(37.5);
emit fever(39.1);
alert("bed 3", level: "urgent", key: "b3");
alert("bed 3 again", level: "urgent", key: "b3");
echo alerts().length;
audit_log();
''')
        self.assertIsNone(err)
        self.assertEqual(out[:3], ["Paediatrics", "fever 39.1, before [37.5]", "ALERT [urgent] bed 3"])

    def test_text_tools(self):
        out, _ = self.same('''class V { temperature: degC = 37 degC
  heart_rate: bpm = 0 bpm }
echo extract("T 101.3 F, HR 128", as: V);
echo mentions("Denies cough, fever or rash but has vomiting", "fever");
echo redact("Mr Kofi Asante, MRN 12345, called 024 555 1234", names: ["Kofi Asante"]);
''')
        self.assertEqual(out[1], "absent")

    def test_return_and_break_through_finally(self):
        out, _ = self.same('''function f(x: Number) -> Number {
    try { return x + 1; } finally { print("finally", x); }
}
echo f(1);
for i in range(3) { try { if i == 1 { break; } } finally { print("fin", i); } }
''')
        self.assertEqual(out, ["finally 1", "2", "fin 0", "fin 1"])

    def test_consult_form_and_confirm_through_the_host(self):
        out, err = self.same('''class Child { confidential String name; int age; weight: kg; }
agent Dose {
    action propose(c: Deidentified<Child>) -> mg {
        let a = consult("Dose for {c.weight}?", expect: mg);
        return a.value because a.reason;
    }
    constraint cap(d: mg) { require d <= 1 g else "too much"; }
}
var c = form(Child);
var p = new Dose().propose(c.deidentify());
if (confirm(p)) { administer(p); }
audit_log();
''', answers=[{"name": "Ama", "age": "x", "weight": "16"}, {"name": "Ama", "age": "4", "weight": "16"},
              {"approve": True, "name": "Nurse Akua", "note": ""}],
            model_answers=[{"value": 240, "unit": "mg", "reason": "15 mg/kg"}])
        self.assertIsNone(err)
        self.assertIn("ADMINISTERED 240 mg (signed off by Nurse Akua (Clinician))", out)

    def test_fhir_without_consult_uses_the_host(self):
        # load_fhir / export_fhir alone must switch on the host bridge (2.2.1 fix)
        bundle = {"resourceType": "Bundle", "type": "collection", "entry": [
            {"resource": {"resourceType": "Patient", "id": "p1", "name": [{"given": ["Abena"], "family": "Owusu"}]}},
            {"resource": {"resourceType": "Observation", "id": "o1", "status": "final",
                          "code": {"coding": [{"system": "http://loinc.org", "code": "29463-7"}]},
                          "subject": {"reference": "Patient/p1"}, "effectiveDateTime": "2026-11-27T09:00:00Z",
                          "valueQuantity": {"value": 16, "unit": "kg", "code": "kg"}}}]}
        src = """class Child {
    confidential String name  fhir "Patient.name";
    kg weight                 fhir "29463-7";
}
List<Child> ward = load_fhir(Child, from: "ward.json");
echo ward[0].weight;
export_fhir(to: "given.json");
echo file_exists("given.json");
"""
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "ward.json"), "w", encoding="utf-8") as fh:
                json.dump(bundle, fh)
            with open(os.path.join(d, "t.pulse"), "w", encoding="utf-8") as fh:
                fh.write(src)
            out, err = self.same(src, folder=d)
        self.assertIsNone(err)
        self.assertEqual(out[0], "16 kg")

    def test_records_persist_between_rust_runs(self):
        src = '''class Child { confidential String name; int age; }
records("ward.db");
var k = new Child(name: "Kojo", age: 2);
save(k);
echo id_of(k);
echo find(Child).length;
'''
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "t.pulse")
            prog, syms, _ = compile_source(src, path)
            outs = []
            for _ in range(2):
                out = []
                run(prog, syms, EXE, out=out.append)
                outs.append(out)
        self.assertEqual(outs, [["Child/1", "1"], ["Child/2", "2"]])


if __name__ == "__main__":
    unittest.main()
