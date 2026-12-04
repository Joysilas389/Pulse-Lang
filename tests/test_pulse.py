"""Test suite for the Pulse prototype. Run: python -m unittest discover -s tests -v"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pulse import CompileErrors, PulseError, compile_source, run_source  # noqa: E402
from pulse.units import Quantity, combine, dims_of  # noqa: E402

EX = os.path.join(ROOT, "examples")


def run(src):
    out = []
    run_source(src, out=out.append)
    return out


def errors(src):
    try:
        compile_source(src)
    except CompileErrors as ce:
        return [(d.kind, d.line) for d in ce.diags if d.severity == "error"]
    return []


def read(*parts):
    with open(os.path.join(EX, *parts), encoding="utf-8") as fh:
        return fh.read()


PATIENT = """
class Patient {
    confidential name: Text
    age: Number
    weight: kg
}
let p = Patient(name: "Ama", age: 40, weight: 70 kg)
"""


class UnitAlgebra(unittest.TestCase):
    def test_kg_times_mg_per_kg_is_mg(self):
        units, factor = combine({"kg": 1}, {"mg": 1, "kg": -1})
        self.assertEqual(units, {"mg": 1})
        self.assertEqual(factor, 1.0)

    def test_mixed_mass_units_cancel_with_factor(self):
        units, factor = combine({"g": 1}, {"mg": 1, "kg": -1})
        self.assertEqual(units, {"mg": 1})
        self.assertAlmostEqual(factor, 1e-3)

    def test_conversion(self):
        self.assertAlmostEqual(Quantity(750000, {"mcg": 1}).convert({"mg": 1}).value, 750)
        self.assertAlmostEqual(Quantity(1.85, {"mL": 1, "min": -1}).convert({"mL": 1, "hours": -1}).value, 111)

    def test_volume_is_length_cubed(self):
        self.assertEqual(dims_of({"mL": 1}), dims_of({"cm": 3}))


class Examples(unittest.TestCase):
    def test_dosing(self):
        out = run(read("01_dosing.pulse"))
        self.assertIn("Paracetamol dose for 18.5 kg -> 277.5 mg", out)
        self.assertIn("Adult (82 kg) dose capped -> 1000 mg", out)
        self.assertIn("Infuse at 111 mL/hours", out)
        self.assertIn("MAP: 62.7 mmHg hypotensive: true", out)
        self.assertIn("Total of [250 mg, 0.5 g, 750000 mcg] = 1500 mg", out)

    def test_privacy(self):
        out = run(read("02_privacy.pulse"))
        joined = "\n".join(out)
        self.assertNotIn("Ama Mensah", joined)
        self.assertNotIn("GHA-7781-22", joined)
        self.assertIn("Audit chain intact: true", out)

    def test_agent(self):
        out = run(read("03_agent.pulse"))
        self.assertIn("ADMINISTERED 532.5 mg (signed off by Dr. Owusu)", out)
        self.assertTrue(any("status: blocked" in o and "2 g" in o for o in out))

    def test_unit_errors(self):
        errs = errors(read("errors", "unit_errors.pulse"))
        kinds = [k for k, _ in errs]
        self.assertEqual(kinds.count("UnitError"), 5)
        self.assertEqual(kinds.count("NominalTypeError"), 1)

    def test_phi_errors(self):
        errs = errors(read("errors", "phi_leaks.pulse"))
        self.assertEqual(len(errs), 7)
        self.assertTrue(all(k == "PHILeak" for k, _ in errs))
        self.assertNotIn(28, [line for _, line in errs])   # print(safe.age) is allowed

    def test_agent_errors(self):
        kinds = sorted(k for k, _ in errors(read("errors", "agent_errors.pulse")))
        self.assertEqual(kinds, ["Explainability", "PHILeak", "PHILeak", "SafetyCage", "SafetyCage"])

    def test_runtime_limit(self):
        with self.assertRaises(PulseError) as cm:
            run(read("runtime", "limit_violation.pulse"))
        self.assertEqual(cm.exception.diag.kind, "PhysiologicalLimit")

    def test_runtime_unsigned(self):
        with self.assertRaises(PulseError) as cm:
            run(read("runtime", "unsigned_administer.pulse"))
        self.assertEqual(cm.exception.diag.kind, "SafetyCage")


class Taint(unittest.TestCase):
    def test_leak_through_parameter(self):
        src = PATIENT + 'action log_it(t: Text) { print(t) }\nlog_it(p.name)\n'
        self.assertEqual(errors(src), [("PHILeak", 9)])

    def test_leak_through_return(self):
        src = PATIENT + 'action id(t: Text) -> Text { return t }\nprint(id(p.name))\n'
        self.assertEqual(errors(src), [("PHILeak", 9)])

    def test_clean_function_of_phi_is_allowed(self):
        src = PATIENT + 'action three(t: Text) -> Number { return 3 }\nprint(three(p.name))\n'
        self.assertEqual(errors(src), [])

    def test_loop_carried(self):
        src = PATIENT + 'let s = "x"\nfor i in [1, 2] {\n print(s)\n s = p.name\n}\n'
        self.assertEqual(errors(src), [("PHILeak", 10)])

    def test_implicit_flow_via_assignment(self):
        src = PATIENT + 'let s = "a"\nif p.name == "Ama" { s = "b" }\nprint(s)\n'
        self.assertEqual(errors(src), [("PHILeak", 10)])

    def test_upcast_does_not_hide_phi(self):
        src = """
class A { x: kg }
class B inherits A { confidential secret: Text }
action show(a: A) { print(a) }
show(B(x: 1 kg, secret: "s"))
"""
        self.assertEqual(errors(src), [("PHILeak", 5)])

    def test_non_confidential_fields_are_printable(self):
        self.assertEqual(run(PATIENT + "print(p.weight, p.age)\n"), ["70 kg 40"])

    def test_list_of_phi(self):
        self.assertEqual(errors(PATIENT + "print([p.name])\n"), [("PHILeak", 8)])


class Runtime(unittest.TestCase):
    def test_conversion_on_annotation(self):
        self.assertEqual(run("let d: mg = 0.25 g\nprint(d)\n"), ["250 mg"])

    def test_division_by_zero(self):
        with self.assertRaises(PulseError) as cm:
            run("let x = 5 mg / 0 mL\n")
        self.assertEqual(cm.exception.diag.kind, "ArithmeticError")

    def test_require_outside_agent(self):
        with self.assertRaises(PulseError) as cm:
            run('let k = 6.8 mmol/L\nrequire k < 6 mmol/L else "hyperkalaemia"\n')
        self.assertEqual(cm.exception.diag.kind, "SafetyViolation")

    def test_static_limit_on_literal(self):
        src = "class V { hr: bpm limit 20 bpm .. 250 bpm }\nlet v = V(hr: 400 bpm)\n"
        self.assertEqual(errors(src), [("LimitError", 2)])

    def test_signoff_blocked_refused(self):
        src = read("03_agent.pulse") + '\nsignoff(p2, by: "Dr. X")\n'
        with self.assertRaises(PulseError) as cm:
            run(src)
        self.assertEqual(cm.exception.diag.kind, "SafetyCage")


class CommandLine(unittest.TestCase):
    def test_new_creates_runnable_project(self):
        import contextlib
        import io
        import tempfile
        from pulse.__main__ import main
        with tempfile.TemporaryDirectory() as tmp:
            proj = os.path.join(tmp, "demo")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["new", proj]), 0)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(main(["run", os.path.join(proj, "main.pulse")]), 0)
            self.assertIn("ADMINISTERED 1050 mg", buf.getvalue())

    def test_check_rejects_leaks(self):
        import contextlib
        import io
        from pulse.__main__ import main
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(["check", os.path.join(EX, "errors", "phi_leaks.pulse")]), 1)


class LanguageV02(unittest.TestCase):
    def test_interpolation(self):
        self.assertEqual(run('let d = 277.5 mg\nprint("Dose {d} = {d.to(g)} {{x}}")\n'),
                         ["Dose 277.5 mg = 0.2775 g {x}"])

    def test_interpolation_carries_taint(self):
        self.assertEqual(errors(PATIENT + 'print("Hi {p.name}")\n'), [("PHILeak", 8)])

    def test_interpolation_bad_syntax(self):
        self.assertEqual(errors('print("{1 +}")\n')[0][0], "SyntaxError")
        self.assertEqual(errors('print("{ }")\n')[0][0], "SyntaxError")

    def test_maps(self):
        out = run('let m: Map<Text, mg> = {"a": 1 mg}\nm["b"] = 0.5 g\nm.remove("a")\n'
                  'print(m, m.length, m.has("a"), m.get("z", 0 mg), m.keys())\n')
        self.assertEqual(out, ["{b: 0.5 g} 1 false 0 mg [b]"])

    def test_map_type_errors(self):
        self.assertEqual(errors('let m = {"a": 1 mg}\nm["b"] = 5 mL\n'), [("UnitError", 2)])
        self.assertEqual(errors("let m = {}\n"), [("TypeError", 1)])

    def test_map_missing_key(self):
        with self.assertRaises(PulseError) as cm:
            run('let m = {"a": 1}\nprint(m["b"])\n')
        self.assertEqual(cm.exception.diag.kind, "KeyError")

    def test_map_of_phi(self):
        self.assertEqual(errors(PATIENT + 'let m = {"x": p.name}\nprint(m)\n'), [("PHILeak", 9)])

    def test_while_break_continue(self):
        src = "let i = 0\nwhile i < 10 {\n i = i + 1\n if i == 2 { continue }\n if i > 3 { break }\n print(i)\n}\n"
        self.assertEqual(run(src), ["1", "3"])

    def test_break_outside_loop(self):
        self.assertEqual(errors("break\n"), [("SyntaxError", 1)])

    def test_while_implicit_flow(self):
        src = PATIENT + 'let n = 0\nwhile p.name.length > n {\n n = n + 1\n}\nprint(n)\n'
        self.assertEqual(errors(src), [("PHILeak", 12)])

    def test_loop_limit(self):
        from pulse import interpreter
        old = interpreter.MAX_LOOP_ITERATIONS
        interpreter.MAX_LOOP_ITERATIONS = 100
        try:
            with self.assertRaises(PulseError) as cm:
                run("while true { }\n")
            self.assertEqual(cm.exception.diag.kind, "LoopLimit")
        finally:
            interpreter.MAX_LOOP_ITERATIONS = old

    def test_ward_round_example(self):
        path = os.path.join(EX, "04_ward_round.pulse")
        out = []
        run_source(read("04_ward_round.pulse"), out=out.append, path=path)
        self.assertIn("2 of 3 patients flagged", out)
        self.assertIn("paracetamol: 7.17 g left", out)
        self.assertFalse(any("Mensah" in o or "Asante" in o for o in out))

    def test_ratio_units_do_not_cancel(self):
        self.assertEqual(run("print(20 * 15 mg/kg)\n"), ["300 mg/kg"])
        self.assertEqual(run("print(20 kg * 15 mg/kg)\n"), ["300 mg"])


class Imports(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, text):
        path = os.path.join(self.dir, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    def compile(self, main):
        path = self.write("main.pulse", main)
        sources = {}
        try:
            compile_source(main, path, sources)
            return []
        except CompileErrors as ce:
            return [(d.kind, os.path.basename(d.file or ""), d.line) for d in ce.diags if d.severity == "error"]

    def test_import_declarations(self):
        self.write("lib/dose.pulse", "action dose_for(w: kg) -> mg { return w * 15 mg/kg }\n")
        path = self.write("main.pulse", 'import "lib/dose"\nprint(dose_for(20 kg))\n')
        out = []
        with open(path, encoding="utf-8") as fh:
            run_source(fh.read(), out=out.append, path=path)
        self.assertEqual(out, ["300 mg"])

    def test_import_cycle_and_duplicates(self):
        self.write("a.pulse", 'import "b.pulse"\naction fa() -> Number { return 1 }\n')
        self.write("b.pulse", 'import "a.pulse"\naction fb() -> Number { return 2 }\n')
        self.assertEqual(self.compile('import "a.pulse"\nimport "b.pulse"\nprint(fa() + fb())\n'), [])

    def test_missing_import(self):
        self.assertEqual(self.compile('import "nope.pulse"\n'), [("ImportError", "main.pulse", 1)])

    def test_statements_in_imported_file(self):
        self.write("lib.pulse", 'print("side effect")\n')
        self.assertEqual(self.compile('import "lib.pulse"\n'), [("ImportError", "lib.pulse", 1)])

    def test_error_reported_in_imported_file(self):
        self.write("lib.pulse", "action bad() -> mg { return 5 mL }\n")
        self.assertEqual(self.compile('import "lib.pulse"\n'), [("UnitError", "lib.pulse", 1)])


class FriendlyErrors(unittest.TestCase):
    def hint(self, src):
        try:
            compile_source(src)
        except CompileErrors as ce:
            return ce.diags[0].hint
        return None

    def test_did_you_mean_variable(self):
        self.assertEqual(self.hint("let dose = 5 mg\nprint(dosee)\n"), "did you mean 'dose'?")

    def test_did_you_mean_field(self):
        self.assertEqual(self.hint(PATIENT + "print(p.wieght)\n"), "did you mean 'weight'?")

    def test_did_you_mean_unit(self):
        self.assertEqual(self.hint("let x = 5 mgs\n"), "did you mean 'mg'?")
        self.assertEqual(self.hint("let x = 5 ml\n"), "did you mean 'mL'?")

    def test_explain(self):
        import contextlib
        import io
        from pulse.__main__ import main
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(main(["explain", "UnitError"]), 0)
        self.assertIn("4000 mg", buf.getvalue())


class FakeModel:
    """Test double for consult(): returns canned answers and records prompts."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.prompts = []

    def name(self):
        return "fake"

    def ask(self, prompt, expect):
        self.prompts.append(prompt)
        return self.answers.pop(0)


AGENT = PATIENT + """
agent A {
    action dose(p: Deidentified<Patient>) -> mg {
        let a = consult("Dose for weight {p.weight}?", expect: mg)
        return a.value because a.reason
    }
    constraint ceiling(d: mg) { require d <= 2 g else "too high" }
}
let pr = A().dose(p.deidentify())
print(pr.value, pr.status, pr.trace)
"""


class Consult(unittest.TestCase):
    def run_with(self, src, model):
        from pulse.interpreter import Interpreter
        prog, syms, _ = compile_source(src)
        out = []
        Interpreter(syms, out.append, model=model).run(prog)
        return out

    def test_answer_flows_through_cage(self):
        model = FakeModel({"value": 1.05, "unit": "g", "reason": "15 mg/kg"})
        self.assertEqual(self.run_with(AGENT, model), ["1050 mg pending_signoff 15 mg/kg"])
        self.assertEqual(model.prompts, ["Dose for weight 70 kg?"])

    def test_constraint_blocks_model_answer(self):
        model = FakeModel({"value": 5000, "unit": "mg", "reason": "big"})
        self.assertEqual(self.run_with(AGENT, model), ["5000 mg blocked big"])

    def test_wrong_unit_from_model_is_refused(self):
        model = FakeModel({"value": 5, "unit": "mL", "reason": "oops"})
        with self.assertRaises(PulseError) as cm:
            self.run_with(AGENT, model)
        self.assertEqual(cm.exception.diag.kind, "ModelError")

    def test_answer_without_reason_is_refused(self):
        model = FakeModel({"value": 500, "unit": "mg", "reason": ""})
        with self.assertRaises(PulseError) as cm:
            self.run_with(AGENT, model)
        self.assertEqual(cm.exception.diag.kind, "ModelError")

    def test_phi_in_prompt(self):
        src = AGENT.replace("Dose for weight {p.weight}?", "Dose for {x}?").replace(
            "action dose(p: Deidentified<Patient>)", "action dose(p: Deidentified<Patient>, x: Text)").replace(
            "A().dose(p.deidentify())", "A().dose(p.deidentify(), p.name)")
        self.assertEqual([k for k, _ in errors(src)], ["PHILeak"])

    def test_consult_outside_agent(self):
        self.assertEqual(errors('let a = consult("dose?", expect: mg)\n'), [("SafetyCage", 1)])

    def test_consult_bad_expect(self):
        self.assertIn("TypeError", [k for k, _ in errors(AGENT.replace("expect: mg)", "expect: Patient)"))])

    def test_schema_restricts_units_to_dimension(self):
        from pulse.model import Expect
        schema = Expect("quantity", {"mg": 1}).schema()
        self.assertEqual(schema["properties"]["unit"]["enum"], ["kg", "g", "mg", "mcg", "ng"])
        self.assertFalse(schema["additionalProperties"])

    def test_ai_example_with_mock(self):
        from pulse.model import ScriptedProvider
        path = os.path.join(EX, "ai", "05_ai_dosing.pulse")
        out = self.run_with(read("ai", "05_ai_dosing.pulse"),
                            ScriptedProvider(os.path.join(EX, "ai", "05_answers.json")))
        self.assertIn("ADMINISTERED 1750 mg (signed off by Dr. Owusu)", out)
        self.assertFalse(any("Mensah" in o for o in out))
        del path

    def test_ai_errors_example(self):
        kinds = sorted(k for k, _ in errors(read("errors", "ai_errors.pulse")))
        self.assertEqual(kinds, ["PHILeak", "SafetyCage"])


class SepsisAgent(unittest.TestCase):
    def run_mock(self, answers):
        import json
        import tempfile
        from pulse.interpreter import Interpreter
        from pulse.model import ScriptedProvider
        path = os.path.join(EX, "sepsis", "sepsis_monitor.pulse")
        prog, syms, _ = compile_source(read("sepsis", "sepsis_monitor.pulse"), path)
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
            json.dump(answers, fh)
        out = []
        try:
            Interpreter(syms, out.append, model=ScriptedProvider(fh.name)).run(prog)
        finally:
            os.unlink(fh.name)
        return out

    def test_scores_and_alerts(self):
        out = self.run_mock([{"value": 1500, "unit": "mL", "reason": "r1"},
                             {"value": 2000, "unit": "mL", "reason": "r2"}])
        self.assertIn("  Latest NEWS2 8 (HIGH), qSOFA 2, lactate 2.8 mmol/L", out)
        self.assertIn("  Latest NEWS2 3 (LOW-MEDIUM), qSOFA 0, lactate 1.4 mmol/L", out)
        self.assertIn("  Latest NEWS2 17 (HIGH), qSOFA 3, lactate 4.6 mmol/L", out)
        self.assertIn("Alerts raised for beds: [2, 4]", out)
        self.assertIn("ADMINISTERED 1500 mL (signed off by Dr. Owusu (sepsis team))", out)
        joined = "\n".join(out)
        self.assertIn("more than 30 mL/kg", joined)          # 2000 mL > 30 mL/kg x 48 kg
        for name in ("Mensah", "Asante", "Boateng", "Owusu, Yaw", "KBTH"):
            self.assertNotIn(name, joined)

    def test_weight_based_ceiling_uses_patient_weight(self):
        out = self.run_mock([{"value": 1.9, "unit": "L", "reason": "r1"},     # 1900 <= 1920 (64 kg)
                             {"value": 1400, "unit": "mL", "reason": "r2"}])  # 1400 <= 1440 (48 kg)
        self.assertEqual(sum("ADMINISTERED" in o for o in out), 2)

    def test_prompt_has_no_phi(self):
        from pulse.interpreter import Interpreter
        path = os.path.join(EX, "sepsis", "sepsis_monitor.pulse")
        prog, syms, _ = compile_source(read("sepsis", "sepsis_monitor.pulse"), path)
        model = FakeModel({"value": 500, "unit": "mL", "reason": "r"}, {"value": 500, "unit": "mL", "reason": "r"})
        Interpreter(syms, lambda *_: None, model=model).run(prog)
        self.assertEqual(len(model.prompts), 2)
        self.assertIn("weight 64 kg", model.prompts[0])
        self.assertTrue(all("Asante" not in pr and "KBTH" not in pr for pr in model.prompts))

    def test_news2_boundaries(self):
        src = 'import "scores.pulse"\n' \
              'let o = Observation(hour: 1, resp_rate: 25 breaths/min, spo2: 96 percent, systolic: 220 mmHg, ' \
              'heart_rate: 131 bpm, temperature: 39.1 degC)\n' \
              'print(news2_resp(o), news2_bp(o), news2_pulse(o), news2_temp(o), news2(o))\n'
        path = os.path.join(EX, "sepsis", "_t.pulse")
        out = []
        run_source(src, out=out.append, path=path)
        self.assertEqual(out, ["3 3 3 2 11"])


class ContextConstraints(unittest.TestCase):
    BASE = PATIENT + """
agent A {
    action dose(p: Deidentified<Patient>) -> mg {
        return p.weight * 40 mg/kg because "40 mg/kg"
    }
    constraint per_kg(d: mg, p: Deidentified<Patient>) {
        require d <= p.weight * 30 mg/kg else "over 30 mg/kg"
    }
}
let pr = A().dose(p.deidentify())
print(pr.status, pr.violations)
"""

    def test_constraint_sees_agent_input(self):
        self.assertEqual(run(self.BASE), ["blocked [per_kg: over 30 mg/kg]"])

    def test_unmatched_context_does_not_guard(self):
        src = self.BASE.replace("constraint per_kg(d: mg, p: Deidentified<Patient>)",
                                "constraint per_kg(d: mg, n: Text)")
        self.assertIn("SafetyCage", [k for k, _ in errors(src)])

    def test_context_cannot_be_raw_phi(self):
        src = self.BASE.replace("constraint per_kg(d: mg, p: Deidentified<Patient>)",
                                "constraint per_kg(d: mg, p: Patient)")
        self.assertIn("PHILeak", [k for k, _ in errors(src)])

    def test_breaths_unit(self):
        self.assertEqual(run("let rr = 22 breaths/min\nprint(rr, rr.to(bpm) > 20 bpm)\n"), ["22 breaths/min true"])


class MultiAgent(unittest.TestCase):
    BASE = PATIENT + """
agent Proposer {
    action dose(p: Deidentified<Patient>) -> mg {
        return p.weight * 2 mg/kg because "2 mg/kg"
    }
    constraint cap(d: mg) { require d <= 1 g else "too high" }
}
agent Reviewer {
    review check(d: mg, p: Deidentified<Patient>) {
        if p.age > 30 { object "too old for {d}" }
    }
}
agent Friendly {
    review ok(d: mg) {
        if d > 5 g { object "never happens" }
    }
}
let pr = Proposer().dose(p.deidentify())
"""

    def test_objection_opens_conflict(self):
        out = run(self.BASE + "panel(pr, Reviewer(), Friendly())\nprint(pr.status, pr.conflicts, pr.reviews)\n")
        self.assertEqual(out, ["conflict [Reviewer.check: too old for 140 mg] "
                               "[Reviewer.check: objects, Friendly.ok: agrees]"])

    def test_no_objection_keeps_pending(self):
        self.assertEqual(run(self.BASE + "panel(pr, Friendly())\nprint(pr.status)\n"), ["pending_signoff"])

    def test_signoff_refused_while_conflict_open(self):
        with self.assertRaises(PulseError) as cm:
            run(self.BASE + 'panel(pr, Reviewer())\nsignoff(pr, by: "Dr")\n')
        self.assertEqual(cm.exception.diag.kind, "SafetyCage")

    def test_resolve_accept_then_administer(self):
        out = run(self.BASE + 'panel(pr, Reviewer())\nresolve(pr, by: "Dr A", accept: true, note: "ok")\n'
                  'signoff(pr, by: "Dr A")\nadminister(pr)\n')
        self.assertEqual(out, ["ADMINISTERED 140 mg (signed off by Dr A)"])

    def test_resolve_reject_blocks_signoff(self):
        with self.assertRaises(PulseError):
            run(self.BASE + 'panel(pr, Reviewer())\nresolve(pr, by: "Dr A", accept: false, note: "no")\n'
                'signoff(pr, by: "Dr A")\n')

    def test_object_outside_review(self):
        self.assertEqual(errors('object "no"\n'), [("SyntaxError", 1)])

    def test_review_must_be_able_to_object(self):
        src = self.BASE.replace('if d > 5 g { object "never happens" }', 'print("hi")')
        self.assertIn("SafetyCage", [k for k, _ in errors(src)])

    def test_panel_reviewer_without_applicable_review(self):
        src = self.BASE.replace("review ok(d: mg)", "review ok(d: mL)").replace(
            "if d > 5 g {", "if d > 5 L {") + "panel(pr, Friendly())\n"
        self.assertIn("SafetyCage", [k for k, _ in errors(src)])

    def test_review_cannot_take_raw_phi(self):
        src = self.BASE.replace("review check(d: mg, p: Deidentified<Patient>)", "review check(d: mg, p: Patient)")
        self.assertIn("PHILeak", [k for k, _ in errors(src)])

    def test_hf_team_example(self):
        from pulse.interpreter import Interpreter
        from pulse.model import ScriptedProvider
        path = os.path.join(EX, "heart_failure", "hf_team.pulse")
        prog, syms, _ = compile_source(read("heart_failure", "hf_team.pulse"), path)
        out = []
        Interpreter(syms, out.append,
                    model=ScriptedProvider(os.path.join(EX, "heart_failure", "answers.json"))).run(prog)
        joined = "\n".join(out)
        self.assertIn("ADMINISTERED 80 mg (signed off by Dr. Mensah (consultant))", out)
        self.assertIn("Resolved by the consultant: rejected", out)
        self.assertIn("potassium 3.1 mmol/L: correct hypokalaemia", joined)
        for secret in ("Ama Mensah", "Kwame", "KBTH"):
            self.assertNotIn(secret, joined)

    def test_fever_example(self):
        from pulse.interpreter import Interpreter
        from pulse.model import ScriptedProvider
        path = os.path.join(EX, "fever", "fever.pulse")
        for answers, expected in (("answers.json", "ADMINISTERED 240 mg (signed off by Nurse Akua)"),
                                  ("bad_answers.json", "Blocked by the safety cage: [per_kg: more than 15 mg/kg for this child]")):
            prog, syms, _ = compile_source(read("fever", "fever.pulse"), path)
            out = []
            Interpreter(syms, out.append,
                        model=ScriptedProvider(os.path.join(EX, "fever", answers))).run(prog)
            self.assertIn(expected, out)
            self.assertNotIn("Abena", "\n".join(out))


# ---- v0.6 ----------------------------------------------------------------
CHILD = """
class Child {
    confidential name: Text
    age: Number
    weight: kg limit 2 kg .. 80 kg
}
"""

SCHED_AGENT = CHILD + """
agent A {
    action propose(c: Deidentified<Child>) -> mg {
        return c.weight * 15 mg/kg because "15 mg/kg"
    }
    constraint schedule(dose: mg, c: Deidentified<Child>) {
        require doses_given(c, within: 4 hours) == 0 else "too soon"
        require doses_given(c, within: 24 hours) < 4 else "4 a day"
        require total_given(c, within: 24 hours) + dose <= c.weight * 60 mg/kg else "60 mg/kg a day"
    }
}
let a = A()
let kid = Child(name: "Abena", age: 4, weight: 16 kg).deidentify()
let other = Child(name: "Kofi", age: 6, weight: 20 kg).deidentify()
"""


def give(gaps):
    return SCHED_AGENT + """
for gap in [%s] {
    wait(gap)
    let p = a.propose(kid)
    if p.status == "pending_signoff" {
        signoff(p, by: "N")
        administer(p)
    } else {
        print("{now()}: {p.violations}")
    }
}
""" % ", ".join(gaps)


class Schedules(unittest.TestCase):
    def test_too_soon_is_blocked(self):
        out = run(give(["0 hours", "2 hours"]))
        self.assertEqual(out[1], "2 hours: [schedule: too soon]")

    def test_four_a_day(self):
        out = run(give(["0 hours", "4 hours", "4 hours", "4 hours", "4 hours"]))
        self.assertEqual(sum(o.startswith("ADMINISTERED") for o in out), 4)
        self.assertIn("16 hours: [schedule: 4 a day, schedule: 60 mg/kg a day]", out)

    def test_rolling_window(self):
        out = run(give(["0 hours", "6 hours", "6 hours", "6 hours", "6 hours"]))
        self.assertEqual(sum(o.startswith("ADMINISTERED") for o in out), 5)
        self.assertEqual(out[-1], "ADMINISTERED 240 mg (signed off by N) at 24 hours")

    def test_history_is_per_patient(self):
        out = run(give(["0 hours"]) + 'print(a.propose(other).status)\n')
        self.assertEqual(out[-1], "pending_signoff")

    def test_cannot_administer_twice(self):
        src = SCHED_AGENT + 'let p = a.propose(kid)\nsignoff(p, by: "N")\nadminister(p)\nadminister(p)\n'
        with self.assertRaises(PulseError) as cm:
            run(src)
        self.assertIn("already administered", cm.exception.diag.message)

    def test_history_only_in_constraints(self):
        self.assertIn("SafetyCage", [k for k, _ in errors(SCHED_AGENT + "print(doses_given(kid, within: 4 hours))\n")])

    def test_wait_needs_a_duration(self):
        self.assertIn("UnitError", [k for k, _ in errors("wait(6 mg)\n")])

    def test_float_tolerance_in_comparisons(self):
        self.assertEqual(run("print(0.24 g <= 240 mg)\nprint(0.24 g < 240 mg)\n"), ["true", "false"])


class LoadCsv(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "main.pulse")

    def go(self, csv_text, body):
        with open(os.path.join(self.dir, "kids.csv"), "w", encoding="utf-8") as fh:
            fh.write(csv_text)
        out = []
        run_source(CHILD + 'let kids = load(Child, from: "kids.csv")\n' + body, out=out.append, path=self.path)
        return out

    def test_loads_and_converts_units(self):
        out = self.go("name,age,weight\nAbena,4,16 kg\nEsi,2,12000 g\nKofi,6,20\n",
                      'for k in kids {\n print(k.deidentify().weight)\n}\n')
        self.assertEqual(out, ["16 kg", "12 kg", "20 kg"])

    def test_limit_names_the_row(self):
        with self.assertRaises(PulseError) as cm:
            self.go("name,age,weight\nAbena,4,16\nAma,3,200 kg\n", "")
        self.assertIn("kids.csv row 3", cm.exception.diag.message)

    def test_unknown_column(self):
        with self.assertRaises(PulseError) as cm:
            self.go("name,age,weight,temp\nA,1,10,37\n", "")
        self.assertEqual(cm.exception.diag.kind, "DataError")

    def test_wrong_unit_kind(self):
        with self.assertRaises(PulseError) as cm:
            self.go("name,age,weight\nA,1,10 mL\n", "")
        self.assertIn("weight", cm.exception.diag.message)

    def test_loaded_records_are_phi(self):
        src = CHILD + 'let kids = load(Child, from: "kids.csv")\nprint(kids[0].name)\n'
        self.assertIn("PHILeak", [k for k, _ in errors(src)])


TOOLS = CHILD + """
action max_daily(weight: kg) -> mg {
    return weight * 60 mg/kg
}
agent A {
    uses max_daily
    action propose(c: Deidentified<Child>) -> mg {
        let x = consult("dose for {c.weight}", expect: mg, tools: [max_daily])
        return x.value because x.reason
    }
    constraint ok(dose: mg) {
        require dose <= 1 g else "too much"
    }
}
print(A().propose(Child(name: "A", age: 4, weight: 16 kg).deidentify()))
"""


def run_mock(src, answers):
    import json
    import tempfile
    from pulse.interpreter import Interpreter
    from pulse.model import ScriptedProvider
    f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
    json.dump(answers, f)
    f.close()
    prog, syms, _ = compile_source(src)
    out = []
    interp = Interpreter(syms, out.append, model=ScriptedProvider(f.name))
    interp.run(prog)
    return out, interp


class Tools(unittest.TestCase):
    def test_tool_runs_and_is_audited(self):
        out, interp = run_mock(TOOLS, [{"tool": "max_daily", "input": {"weight": {"value": 16, "unit": "kg"}}},
                                       {"value": 240, "unit": "mg", "reason": "r"}])
        self.assertIn("240 mg", out[0])
        tool = [e for e in interp.audit if e["event"] == "tool"][0]
        self.assertEqual((tool["input"], tool["result"]), ("weight: 16 kg", "960 mg"))

    def test_tool_converts_units(self):
        _, interp = run_mock(TOOLS, [{"tool": "max_daily", "input": {"weight": {"value": 16000, "unit": "g"}}},
                                     {"value": 240, "unit": "mg", "reason": "r"}])
        self.assertEqual([e for e in interp.audit if e["event"] == "tool"][0]["result"], "960 mg")

    def test_tool_cannot_take_patient_record(self):
        src = TOOLS.replace("action max_daily(weight: kg) -> mg {\n    return weight * 60 mg/kg",
                            "action max_daily(c: Child) -> mg {\n    return 1 mg")
        self.assertIn("PHILeak", [k for k, _ in errors(src)])

    def test_unknown_tool(self):
        self.assertIn("NameError", [k for k, _ in errors(TOOLS.replace("tools: [max_daily]", "tools: [nope]"))])

    def test_mock_cannot_call_unoffered_tool(self):
        with self.assertRaises(PulseError) as cm:
            run_mock(TOOLS, [{"tool": "other", "input": {}}, {"value": 1, "unit": "mg", "reason": "r"}])
        self.assertEqual(cm.exception.diag.kind, "ModelError")

    def test_anthropic_tool_loop(self):
        from types import SimpleNamespace as NS
        from pulse.model import AnthropicProvider, Expect, ToolSpec
        seen = []
        tool = ToolSpec("max_daily", "d", [("weight", Expect("quantity", {"kg": 1}))],
                        lambda data: (seen.append(data) or ("960 mg", False)))
        replies = [NS(stop_reason="tool_use", content=[NS(type="tool_use", id="t1", name="max_daily",
                                                         input={"weight": {"value": 16, "unit": "kg"}})]),
                   NS(stop_reason="end_turn", content=[NS(type="text", text='{"value": 240, "unit": "mg", "reason": "r"}')])]
        sent = []
        prov = AnthropicProvider()
        prov._create = lambda messages, expect, tools: (sent.append(list(messages)), replies.pop(0))[1]
        self.assertEqual(prov.ask("q", Expect("quantity", {"mg": 1}), [tool])["value"], 240)
        self.assertEqual(seen, [{"weight": {"value": 16, "unit": "kg"}}])
        self.assertEqual(sent[1][-1]["content"][0], {"type": "tool_result", "tool_use_id": "t1",
                                                     "content": "960 mg", "is_error": False})
        self.assertTrue(tool.api_tool()["strict"])


FORM = CHILD + """
agent A {
    action propose(c: Deidentified<Child>) -> mg {
        return c.weight * 15 mg/kg because "15 mg/kg"
    }
    constraint ok(dose: mg) {
        require dose <= 1 g else "too much"
    }
}
let kid = form(Child)
let p = A().propose(kid.deidentify())
if confirm(p, role: "Nurse") {
    administer(p)
} else {
    print("not given: {p.status}")
}
"""


def run_asked(src, answers):
    from pulse.interpreter import Interpreter
    prog, syms, _ = compile_source(src)
    out = []
    queue = list(answers)
    Interpreter(syms, out.append, ask=lambda kind, spec: queue.pop(0)).run(prog)
    return out


class FormsAndApp(unittest.TestCase):
    KID = {"name": "Abena", "age": "4", "weight": "16"}

    def test_form_and_confirm(self):
        out = run_asked(FORM, [self.KID, {"approve": True, "name": "Akua"}])
        self.assertEqual(out, ["ADMINISTERED 240 mg (signed off by Akua (Nurse))"])

    def test_reject(self):
        out = run_asked(FORM, [self.KID, {"approve": False, "name": "Akua", "note": "no"}])
        self.assertEqual(out, ["not given: rejected"])

    def test_form_checks_limits(self):
        with self.assertRaises(PulseError) as cm:
            run_asked(FORM, [dict(self.KID, weight="200 kg")])
        self.assertEqual(cm.exception.diag.kind, "PhysiologicalLimit")

    def test_confirm_skips_blocked(self):
        out = run_asked(FORM, [dict(self.KID, weight="80")])
        self.assertEqual(out[0], "Not sent for confirmation: proposal is 'blocked'")

    def test_confirm_not_in_agent(self):
        src = CHILD + """
agent A {
    action propose(c: Deidentified<Child>) -> mg {
        let k = form(Child)
        return 1 mg because "x"
    }
    constraint ok(dose: mg) {
        require dose <= 1 g else "too much"
    }
}
"""
        self.assertIn("SafetyCage", [k for k, _ in errors(src)])

    def test_app_session_replays_answers(self):
        from pulse.app import Session, render
        from pulse.model import ScriptedProvider
        import json
        import tempfile
        src = FORM.replace('return c.weight * 15 mg/kg because "15 mg/kg"',
                           'let x = consult("dose for {c.weight}", expect: mg)\n        return x.value because x.reason')
        f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        json.dump([{"value": 240, "unit": "mg", "reason": "r"}], f)
        f.close()
        prog, syms, _ = compile_source(src)
        s = Session(prog, syms, src, "t.pulse", {}, lambda: ScriptedProvider(f.name))
        lines, need, err = s.run()
        self.assertEqual(need.kind, "form")
        self.assertIn("private", render("t", lines, need, err))
        s.answers.append({"kind": "form", "data": self.KID})
        lines, need, err = s.run()
        self.assertEqual(need.kind, "confirm")
        self.assertNotIn("Abena", render("t", lines, need, err))
        s.answers.append({"kind": "confirm", "data": {"approve": True, "name": "<b>Akua</b>", "note": ""}})
        lines, need, err = s.run()      # the one mock answer is reused from the cache
        self.assertIsNone(need)
        self.assertIsNone(err)
        page = render("t", lines, need, err)
        self.assertIn("&lt;b&gt;Akua&lt;/b&gt;", page)
        self.assertNotIn("<b>Akua</b>", page)

    def test_fever_ward_example(self):
        from pulse.interpreter import Interpreter
        from pulse.model import ScriptedProvider
        path = os.path.join(EX, "fever", "ward.pulse")
        prog, syms, _ = compile_source(read("fever", "ward.pulse"), path)
        out = []
        Interpreter(syms, out.append,
                    model=ScriptedProvider(os.path.join(EX, "fever", "ward_answers.json"))).run(prog)
        self.assertIn("age 4: not given: [schedule: the last dose was less than 4 hours ago]", out)
        self.assertIn("ADMINISTERED 240 mg (signed off by Nurse Akua) at 6 hours", out)
        self.assertIn("age 2: not given: [per_dose: more than 15 mg/kg for this child]", out)
        joined = "\n".join(out)
        for secret in ("Abena", "Kofi", "Esi"):
            self.assertNotIn(secret, joined)

    def test_fever_app_example_compiles(self):
        path = os.path.join(EX, "fever", "fever_app.pulse")
        compile_source(read("fever", "fever_app.pulse"), path)


# ---- v0.7: FHIR and claims ---------------------------------------------------
FHIR_CHILD = """
class Child {
    confidential name: Text fhir "Patient.name"
    age: Number
    weight: kg limit 2 kg .. 80 kg
    temperature: degC
}
"""


def fhir_bundle(entries, ts="2026-11-28T08:00:00Z"):
    return {"resourceType": "Bundle", "type": "collection", "timestamp": ts,
            "entry": [{"resource": r} for r in entries]}


def obs(pid, code, value, ucum, when):
    return {"resourceType": "Observation", "status": "final", "subject": {"reference": f"Patient/{pid}"},
            "code": {"coding": [{"system": "http://loinc.org", "code": code}]}, "effectiveDateTime": when,
            "valueQuantity": {"value": value, "code": ucum}}


FHIR_PATIENT = {"resourceType": "Patient", "id": "p1", "name": [{"given": ["Abena"], "family": "Owusu"}],
           "birthDate": "2022-06-10"}


class Fhir(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "main.pulse")

    def write(self, name, data):
        import json
        with open(os.path.join(self.dir, name), "w", encoding="utf-8") as fh:
            json.dump(data, fh)

    def go(self, src):
        out = []
        run_source(src, out=out.append, path=self.path)
        return out

    def test_patient_with_latest_observations_and_ucum(self):
        self.write("b.json", fhir_bundle([FHIR_PATIENT,
            obs("p1", "29463-7", 35.27, "[lb_av]", "2026-11-27T09:00:00Z"),
            obs("p1", "8310-5", 37.0, "Cel", "2026-11-28T02:00:00Z"),
            obs("p1", "8310-5", 102.0, "[degF]", "2026-11-28T07:00:00Z")]))
        out = self.go(FHIR_CHILD + 'let k = load_fhir(Child, from: "b.json")[0].deidentify()\n'
                      'print(k.age, round(k.weight, 1), round(k.temperature, 1))\n')
        self.assertEqual(out, ["4 16 kg 38.9 degC"])

    def test_missing_observation_is_a_data_error(self):
        self.write("b.json", fhir_bundle([FHIR_PATIENT, obs("p1", "29463-7", 16, "kg", "2026-11-27T09:00:00Z")]))
        with self.assertRaises(PulseError) as cm:
            self.go(FHIR_CHILD + 'let k = load_fhir(Child, from: "b.json")\n')
        self.assertIn("Patient/p1", cm.exception.diag.message)
        self.assertIn("temperature", cm.exception.diag.message)

    def test_limits_apply(self):
        self.write("b.json", fhir_bundle([FHIR_PATIENT, obs("p1", "29463-7", 160, "kg", "2026-11-27T09:00:00Z"),
                                          obs("p1", "8310-5", 37, "Cel", "2026-11-27T09:00:00Z")]))
        with self.assertRaises(PulseError) as cm:
            self.go(FHIR_CHILD + 'let k = load_fhir(Child, from: "b.json")\n')
        self.assertEqual(cm.exception.diag.kind, "PhysiologicalLimit")

    def test_identifying_field_must_be_confidential(self):
        src = FHIR_CHILD.replace("confidential name", "name") + 'let k = load_fhir(Child, from: "b.json")\n'
        self.assertIn("FhirError", [k for k, _ in errors(src)])

    def test_field_without_source(self):
        src = FHIR_CHILD.replace("    temperature: degC\n", "    temperature: degC\n    ward: Text\n") + \
            'let k = load_fhir(Child, from: "b.json")\n'
        self.assertIn("FhirError", [k for k, _ in errors(src)])

    def test_unknown_source(self):
        src = FHIR_CHILD.replace('fhir "Patient.name"', 'fhir "Patient.nickname"') + \
            'let k = load_fhir(Child, from: "b.json")\n'
        self.assertIn("FhirError", [k for k, _ in errors(src)])

    def test_export_round_trip(self):
        import json
        self.write("b.json", fhir_bundle([FHIR_PATIENT, obs("p1", "29463-7", 16, "kg", "2026-11-27T09:00:00Z"),
                                          obs("p1", "8310-5", 39, "Cel", "2026-11-27T09:00:00Z")]))
        src = FHIR_CHILD + """
agent A {
    action propose_paracetamol(c: Deidentified<Child>) -> mg {
        return c.weight * 15 mg/kg because "15 mg/kg"
    }
    constraint ok(dose: mg) {
        require dose <= 1 g else "too much"
    }
}
class Given {
    medication: Text fhir "MedicationAdministration.medication"
    dose: mg fhir "MedicationAdministration.dose"
    confidential patient: Text fhir "MedicationAdministration.patient"
}
let kids = load_fhir(Child, from: "b.json")
wait(2 hours)
let p = A().propose_paracetamol(kids[0].deidentify())
signoff(p, by: "Nurse Akua")
administer(p)
export_fhir(to: "out.json")
let back = load_fhir(Given, from: "out.json")
print(back[0].medication, back[0].dose, same_patient(back[0], kids[0]))
"""
        out = self.go(src)
        self.assertEqual(out[-1], "paracetamol 240 mg true")
        with open(os.path.join(self.dir, "out.json"), encoding="utf-8") as fh:
            res = json.load(fh)["entry"][0]["resource"]
        self.assertEqual(res["subject"], {"reference": "Patient/p1"})
        self.assertEqual(res["effectiveDateTime"], "2026-11-28T10:00:00+00:00")
        self.assertEqual(res["dosage"]["dose"]["code"], "mg")

    def test_money_units_do_not_mix(self):
        self.assertIn("UnitError", [k for k, _ in errors("let a = 120 GHS + 5 USD\n")])
        self.assertEqual(run("print(120 GHS + 30 GHS)\n"), ["150 GHS"])

    def test_claims_audit_example(self):
        from pulse.interpreter import Interpreter
        from pulse.model import ScriptedProvider
        path = os.path.join(EX, "claims", "claims_audit.pulse")
        prog, syms, _ = compile_source(read("claims", "claims_audit.pulse"), path)
        out = []
        Interpreter(syms, out.append,
                    model=ScriptedProvider(os.path.join(EX, "claims", "answers.json"))).run(prog)
        self.assertIn("  Decision: pay, signed off", out)
        self.assertIn("  Blocked: [evidence: cannot pay medication that was never recorded as given]", out)
        self.assertIn("Claim c3: 200 GHS, unmatched medication: 0, gap: 29 GHS", out)
        for secret in ("Patient/p", "Abena", "Kofi"):
            self.assertNotIn(secret, "\n".join(out))

    def test_fever_fhir_example(self):
        import shutil
        import tempfile
        from pulse.interpreter import Interpreter
        from pulse.model import ScriptedProvider
        d = tempfile.mkdtemp()
        for f in ("ward_fhir.pulse", "lib_fever.pulse", "ward_fhir.json"):
            shutil.copy(os.path.join(EX, "fever", f), d)
        path = os.path.join(d, "ward_fhir.pulse")
        with open(path, encoding="utf-8") as fh:
            src = fh.read()
        prog, syms, _ = compile_source(src, path)
        out = []
        Interpreter(syms, out.append,
                    model=ScriptedProvider(os.path.join(EX, "fever", "ward_fhir_answers.json"))).run(prog)
        self.assertEqual(out[1], "age 6: no fever (37.4 degC)")
        self.assertTrue(os.path.exists(os.path.join(d, "given_doses.json")))


# ---- v0.8: medical language, triage, labs, diagnosis ---------------------------------
class MedicalLanguage(unittest.TestCase):
    NOTE = ("Kofi Mensah, 4 year old boy, brought by Mrs. Ama Mensah (tel 024 123 4567) on 28/11/2026. "
            "MRN KBTH-1002. T 38.9C, HR 140, RR 48, SpO2 91% on air, BP 90/60, wt 16 kg. "
            "Fever for 3 days, cough. No convulsions, denies vomiting or diarrhoea. Neck stiffness absent.")

    def test_measurements(self):
        from pulse import nlp
        got = {f: nlp.measurement(self.NOTE, f) for f in
               ("age", "temperature", "heart_rate", "resp_rate", "spo2", "systolic", "diastolic", "weight", "glucose")}
        self.assertEqual(got, {"age": "4", "temperature": "38.9 degC", "heart_rate": "140", "resp_rate": "48",
                               "spo2": "91 percent", "systolic": "90 mmHg", "diastolic": "60 mmHg",
                               "weight": "16 kg", "glucose": None})
        self.assertEqual(nlp.measurement("temp 101.2 F", "temperature"), "38.44 degC")

    def test_negation(self):
        from pulse import nlp
        got = {t: nlp.mentions(self.NOTE, t) for t in
               ("fever", "cough", "convulsions", "vomiting", "diarrhoea", "neck stiffness", "rash")}
        self.assertEqual(got, {"fever": "present", "cough": "present", "convulsions": "absent",
                               "vomiting": "absent", "diarrhoea": "absent", "neck stiffness": "absent",
                               "rash": "not mentioned"})
        self.assertEqual(nlp.mentions("No fever. Rash on both arms.", "rash"), "present")
        self.assertEqual(nlp.mentions("No fever, cough or rash.", "rash"), "absent")

    def test_redact(self):
        from pulse import nlp
        text, counts = nlp.redact(self.NOTE, names=["Kofi Mensah"])
        for secret in ("Kofi", "Mensah", "024 123 4567", "28/11/2026", "KBTH-1002"):
            self.assertNotIn(secret, text)
        self.assertIn("T 38.9C, HR 140, RR 48, SpO2 91%", text)
        self.assertEqual(counts["PHONE"], 1)

    SRC = """
class Record {
    confidential name: Text
    confidential note: Text
}
class Vitals {
    temperature: degC
    heart_rate: bpm
    spo2: percent
}
let r = Record(name: "Kofi Mensah", note: "Kofi Mensah: T 38.9C, HR 140, SpO2 91%. No convulsions.")
let text = redact(r.note, names: [r.name])
let v = extract(text, as: Vitals)
print(text)
print(v.temperature, v.heart_rate, v.spo2, mentions(text, "convulsions"))
"""

    def test_pipeline(self):
        self.assertEqual(run(self.SRC), ["[NAME]: T 38.9C, HR 140, SpO2 91%. No convulsions.",
                                         "38.9 degC 140 bpm 91 percent absent"])

    def test_unredacted_note_is_phi(self):
        src = self.SRC.replace("let text = redact(r.note, names: [r.name])", "let text = r.note")
        self.assertIn("PHILeak", [k for k, _ in errors(src)])

    def test_extract_unknown_field(self):
        src = self.SRC.replace("    spo2: percent\n", "    spo2: percent\n    mood: Number\n")
        self.assertIn("TypeError", [k for k, _ in errors(src)])

    def test_extract_missing_value(self):
        src = self.SRC.replace("HR 140, ", "")
        with self.assertRaises(PulseError) as cm:
            run(src)
        self.assertIn("heart_rate", cm.exception.diag.message)

    def test_consult_returns_a_record(self):
        src = """
class Findings {
    fever_days: Number
    neck_stiffness: Bool
    temperature: degC
}
agent R {
    action read(note: Text) -> Findings {
        let a = consult("Read: {note}", expect: Findings)
        return a.value because a.reason
    }
    constraint sane(f: Findings) {
        require f.fever_days <= 60 else "implausible"
    }
}
let p = R().read("fever 3 days, stiff neck, T 101.3 F")
print(p.value.fever_days, p.value.neck_stiffness, round(p.value.temperature, 1), p.status)
"""
        out, _ = run_mock(src, [{"value": {"fever_days": 3, "neck_stiffness": True,
                                           "temperature": {"value": 101.3, "unit": "degC"}}, "reason": "r"}])
        # the model answered 101.3 degC: valid unit, so the limit-free field accepts it
        self.assertEqual(out, ["3 true 101.3 degC pending_signoff"])
        with self.assertRaises(PulseError) as cm:
            run_mock(src, [{"value": {"fever_days": 3, "neck_stiffness": True,
                                      "temperature": {"value": 38, "unit": "mg"}}, "reason": "r"}])
        self.assertEqual(cm.exception.diag.kind, "ModelError")

    def test_consult_record_schema(self):
        from pulse.model import Expect
        ex = Expect("record", cls="F", fields=[("t", Expect("quantity", {"degC": 1}), False),
                                               ("note", Expect("text"), True)])
        sch = ex.schema()["properties"]["value"]
        self.assertEqual(sch["required"], ["t", "note"])
        self.assertEqual(sch["properties"]["note"]["anyOf"][1], {"type": "null"})

    def test_consult_record_cannot_hold_phi(self):
        src = """
class F {
    confidential name: Text
}
agent R {
    action read(note: Text) -> Text {
        let a = consult("Read: {note}", expect: F)
        return "x" because "y"
    }
    constraint ok(t: Text) {
        require t != "" else "empty"
    }
}
"""
        self.assertIn("PHILeak", [k for k, _ in errors(src)])


def run_example_file(folder, name):
    out = []
    path = os.path.join(EX, folder, name)
    run_source(read(folder, name), out=out.append, path=path)
    return out


def run_example(folder, name, answers):
    from pulse.interpreter import Interpreter
    from pulse.model import ScriptedProvider
    path = os.path.join(EX, folder, name)
    prog, syms, _ = compile_source(read(folder, name), path)
    out = []
    Interpreter(syms, out.append, model=ScriptedProvider(os.path.join(EX, folder, answers))).run(prog)
    return out


class ClinicExamples(unittest.TestCase):
    def test_triage(self):
        out = run_example("clinic", "triage.pulse", "triage_answers.json")
        self.assertIn("  CATEGORY: queue (AI: Mild cough and fever with normal oxygen saturation and no danger signs; "
                      "the child is playing normally.)", out)
        self.assertIn("  AI said priority, overruled: [safety: an emergency sign is in the note, safety: SpO2 below 90%]", out)
        joined = "\n".join(out)
        for secret in ("Kofi", "Asante", "Ama", "Yaw", "024 555 0101"):
            self.assertNotIn(secret, joined)

    def test_labs(self):
        out = run_example("clinic", "labs.pulse", "labs_answers.json")
        self.assertTrue(out[0].startswith("Age 4: haemoglobin 6.4 g/dL CRITICAL low"))
        self.assertEqual(out[-1], "  Report held back: [critical_marked: critical results must be marked URGENT]")

    def test_diagnosis_team(self):
        out = run_example("clinic", "diagnosis.pulse", "diagnosis_answers.json")
        self.assertIn("Status: conflict", out)
        self.assertIn("  objection: InfectiousDiseasesAgent.meningitis_workup: suspected meningitis: plan a lumbar "
                      "puncture (unless contraindicated)", out)
        self.assertIn("Plan approved by Dr. Asante", out)
        self.assertNotIn("Esi Mensah", "\n".join(out))


# ---- v0.9: EHR foundations -----------------------------------------------------------
class Ehr(unittest.TestCase):
    def setUp(self):
        import shutil
        import tempfile
        self.dir = tempfile.mkdtemp()
        shutil.copy(os.path.join(EX, "ehr", "ward.pulse"), self.dir)
        self.path = os.path.join(self.dir, "ward.pulse")
        with open(self.path, encoding="utf-8") as fh:
            self.src = fh.read()

    def go(self, answers, user=("Akua Mensah", "Nurse"), mock=None, src=None):
        from pulse.interpreter import Interpreter
        from pulse.model import ScriptedProvider
        prog, syms, _ = compile_source(src or self.src, self.path)
        out = []
        queue = list(answers)
        model = ScriptedProvider(mock or os.path.join(EX, "ehr", "answers.json"))
        Interpreter(syms, out.append, model=model, ask=lambda kind, spec: queue.pop(0),
                    user={"name": user[0], "role": user[1]} if user else None).run(prog)
        return out

    ADMIT = ["Admit a child", {"name": "Abena Owusu", "phone": "024 555 0199", "age": "4", "weight": "16"}]
    NOTE = ["Add a nurse's note", "0", {"text": "Abena Owusu is hot, mother on 024 555 0199. T 38.9C, HR 140, SpO2 97%."}]

    def test_records_survive_between_runs(self):
        self.assertEqual(self.go(self.ADMIT + ["yes"]), ["Admitted as Child/1."])
        out = self.go(self.NOTE)
        self.assertEqual(out[1], "Note as stored: [NAME] is hot, mother on [PHONE]. T 38.9C, HR 140, SpO2 97%.")
        out = self.go(["Fever medicine", "0", {"approve": True}])
        self.assertEqual(out[-1], "ADMINISTERED 240 mg (signed off by Akua Mensah (Nurse))")
        # a second dose in the next run is blocked by the schedule, using the saved history
        out = self.go(["Fever medicine", "0"])
        self.assertEqual(out[-1], "Not possible: [schedule: the last dose was less than 4 hours ago]")
        out = self.go(["View a chart", "0"])
        self.assertEqual(out[0], "Child/1: age 4, weight 16 kg, consent [treatment, ai]")
        self.assertTrue(out[-1].endswith("240 mg paracetamol, signed off by Akua Mensah (Nurse)"))
        self.assertNotIn("Abena", "\n".join(out))

    def test_failed_run_saves_nothing(self):
        with self.assertRaises(PulseError):
            self.go(["Admit a child", {"name": "A", "age": "4", "weight": "200"}])
        self.assertEqual(self.go(["View a chart"]), ["No children admitted yet."])

    def test_role_must_match(self):
        self.go(self.ADMIT + ["yes"])
        self.go(self.NOTE)
        out = self.go(["Fever medicine", "0"], user=("Kojo Boateng", "Records clerk"))
        self.assertEqual(out[-2:], ["Needs sign-off by Nurse or Doctor; Kojo Boateng (Records clerk) cannot approve it.",
                                    "Not given."])

    def test_no_ai_consent_blocks_the_agent(self):
        self.go(self.ADMIT + ["no"])
        self.go(self.NOTE)
        out = self.go(["Fever medicine", "0"], mock=os.path.join(EX, "ehr", "answers.json"))
        self.assertEqual(out[-1], "Not possible: [consent: the patient has not consented to AI (\"ai\")]")

    def test_audit_chain_is_saved(self):
        import sqlite3
        from pulse.store import Store
        self.go(self.ADMIT + ["yes"])
        self.go(["View a chart", "0"])
        st = Store(os.path.join(self.dir, "ward.db"))
        self.assertTrue(st.verify_audit())
        n = st.db.execute("SELECT COUNT(*) FROM audit").fetchone()[0]
        st.rollback()
        self.assertGreater(n, 4)
        db = sqlite3.connect(os.path.join(self.dir, "ward.db"))
        db.execute("UPDATE audit SET entry = replace(entry, 'Child', 'Xhild') WHERE seq = 2")
        db.commit()
        db.close()
        st = Store(os.path.join(self.dir, "ward.db"))
        self.assertFalse(st.verify_audit())
        st.rollback()

    def test_signoff_role_is_checked_statically(self):
        src = """
agent A {
    action propose(x: Number) -> mg {
        return 1 mg because "x"
    }
    constraint ok(d: mg) {
        require d <= 1 g else "too much"
    }
    signoff by "Doctor"
}
let p = A().propose(1)
signoff(p, by: "Akua")
"""
        self.assertIn("SafetyCage", [k for k, _ in errors(src)])
        self.assertIn("SafetyCage", [k for k, _ in errors(src.replace('by: "Akua"', 'by: "Akua", role: "Nurse"'))])
        self.assertEqual(errors(src.replace('by: "Akua"', 'by: "Dr. A", role: "Doctor"')), [])

    def test_save_needs_records(self):
        with self.assertRaises(PulseError) as cm:
            run(PATIENT + "save(p)\n")
        self.assertIn("records(", cm.exception.diag.message)

    def test_pick_and_choose_not_in_agents(self):
        src = """
agent A {
    action propose(x: Number) -> Text {
        let t = choose("q", ["a"])
        return t because "x"
    }
    constraint ok(t: Text) {
        require t != "" else "empty"
    }
}
"""
        self.assertIn("SafetyCage", [k for k, _ in errors(src)])

    def test_staff_pins(self):
        import hashlib
        from pulse.app import check_pin, load_staff
        staff = load_staff(os.path.join(EX, "ehr", "staff.csv"))
        self.assertEqual(staff["akua mensah"]["role"], "Nurse")
        self.assertTrue(check_pin(staff["akua mensah"], "1234"))
        self.assertFalse(check_pin(staff["akua mensah"], "0000"))
        self.assertTrue(check_pin({"pin_sha256": hashlib.sha256(b"9").hexdigest()}, "9"))


JAVA_STYLE = r"""// Java / PHP style Pulse
class Child {
    confidential String name;
    int age = 0;
    kg weight limit 2 kg .. 80 kg;
    public List<Text> allergies = [];

    function label(): String {
        return "child aged " + text(this.age);
    }
    Number years() { return this.age; }
}

function mg maxDaily(Child $c) {
    return $c.weight * 60 mg/kg;
}

double square(double x) { return x * x; }

function describe(Number n): String {
    return n > 10 ? "big" : 'small';
}

var c = new Child(name: "Ama", age: 4, weight: 16 kg);
mg total = 0 mg;
int count;
for (int i = 0; i < 3; i++) {
    total += 240 mg;
    count++;
}
echo "total {total}, count {count}";
echo maxDaily(c);
echo square(3);
echo describe(12) + " " + describe(2);
echo c.label();

Map<String, int> beds = {"A": 1, "B": 2};
foreach ($beds as $ward => $n) { echo "{ward}: {n}"; }
foreach (["x", "y"] as $s) { echo s; }
for (String s : ["p", "q"]) { echo s; }
for (s in ["m"]) { echo s; }

bool ok = !false && (1 < 2 || false);
echo ok;
if (count === 3) { echo "three"; } elseif (count == 4) { echo "four"; } else { echo "other"; }

try {
    throw "weight missing";
} catch (Exception e) {
    echo "caught: " + e;
} finally {
    echo "done";
}

let k = 5; k -= 2; k *= 4; k /= 2; --k;
echo k;
int j = 0;
while (j < 10) { j++; if (j == 2) { continue; } if (j > 4) { break; } }
echo j;
"""


class JavaPhpSyntax(unittest.TestCase):
    def test_full_sample(self):
        self.assertEqual(run(JAVA_STYLE), [
            "total 720 mg, count 3", "960 mg", "9", "big small", "child aged 4",
            "A: 1", "B: 2", "x", "y", "p", "q", "m", "true", "three",
            "caught: weight missing", "done", "5", "5"])

    def test_example_runs(self):
        out = run(read("java_style", "fever_ward.pulse"))
        self.assertEqual(out[-1], "2 children need paracetamol, 420 mg in total.")

    def test_old_and_new_styles_mix(self):
        self.assertEqual(run("let a = 2\nint b = 3;\nprint(a + b)\n"), ["5"])

    def test_type_aliases(self):
        self.assertEqual(run('String s = "x"; boolean b = true; double d = 1.5; echo s + text(d);'), ["x1.5"])

    def test_not_binds_tighter_than_equals(self):
        self.assertEqual(run("bool b = !false == true; echo b;"), ["true"])

    def test_safety_stops_cannot_be_caught(self):
        src = PATIENT.replace("weight: kg", "weight: kg limit 2 kg .. 80 kg") + \
            'try { p.weight = 500 kg; } catch (e) { echo "caught"; }\n'
        with self.assertRaises(PulseError) as cm:
            run(src)
        self.assertEqual(cm.exception.diag.kind, "PhysiologicalLimit")

    def test_uncaught_throw(self):
        with self.assertRaises(PulseError) as cm:
            run('throw "stop";')
        self.assertEqual(cm.exception.diag.kind, "Thrown")
        self.assertEqual(cm.exception.diag.message, "stop")

    def test_throw_with_phi_is_a_leak(self):
        self.assertIn("PHILeak", [k for k, _ in errors(PATIENT + "throw p.name;\n")])

    def test_throw_needs_text(self):
        self.assertIn("TypeError", [k for k, _ in errors("throw 5;")])

    def test_finally_runs_on_return(self):
        src = 'function f(): Number { try { return 1; } finally { echo "cleanup"; } }\necho f();'
        self.assertEqual(run(src), ["cleanup", "1"])

    def test_increment_needs_unit(self):
        self.assertIn("UnitError", [k for k, _ in errors("mg d = 5 mg; d++;")])

    def test_ternary_types_must_match(self):
        self.assertIn("TypeError", [k for k, _ in errors('var x = true ? 1 : "a";')])

    def test_foreach_key_value_needs_map(self):
        self.assertIn("TypeError", [k for k, _ in errors("foreach ([1] as $k => $v) { echo v; }")])

    def test_declaration_without_value(self):
        self.assertEqual(run("int n; List<Text> xs; mg d; echo n; echo xs.length; echo d;"), ["0", "0", "0 mg"])

    def test_class_variable_needs_a_starting_value(self):
        self.assertIn("SyntaxError", str(self._compile_err("class C { x: Number }\nC c;")))

    def _compile_err(self, src):
        try:
            compile_source(src)
        except (CompileErrors, PulseError) as e:
            return repr(getattr(e, "diags", None) or e.diag)
        return ""

    def test_floor_and_ceil(self):
        self.assertEqual(run("echo floor(2.7); echo ceil(2.1 mg); echo floor(3);"), ["2", "3 mg", "3"])

    def test_java_typed_agent(self):
        src = """
class Child { confidential String name; kg weight; }
agent A {
    mg propose(Deidentified<Child> c) { return c.weight * 10 mg/kg because "10 mg/kg"; }
    constraint cap(mg d) { require d <= 1 g else "too much"; }
}
var p = new A().propose(new Child(name: "x", weight: 10 kg).deidentify());
echo p.value;
"""
        self.assertEqual(run(src), ["100 mg"])


STDLIB = r"""String note = "  Pt has Fever, cough  ";
echo note.trim().lower();
echo note.trim().toUpperCase();
echo note.contains("Fever") && note.trim().startsWith("Pt");
echo note.indexOf("has");
echo note.trim().replace("Pt", "Patient");
List<Text> parts = "a,b,c".split(",");
echo parts.join(" | ");
echo "hello".substring(1, 3);
List<Number> xs = [3, 1, 2];
xs.sort(); echo xs; xs.reverse(); echo xs.first(); echo xs.last();
echo xs.indexOf(1); echo xs.slice(1);
xs.insert(0, 9); echo xs; echo xs.removeAt(0); echo xs.isEmpty();
List<mg> doses = [240 mg, 0.25 g];
echo sum(doses);
List<mg> empty = [];
echo sum(empty);
echo sum([1, 2, 3]);
echo range(3); echo range(1, 4);
echo sqrt(16); echo sqrt(4 m^2); echo pow(2, 10);
echo number("38.5") + 1; echo is_number("x1"); echo is_number(" 12.5 ");
Map<Text, Number> m = {}; m.put("a", 1); echo m; echo m.isEmpty();
class Child { confidential String name; kg weight limit 2 kg .. 80 kg; int age = 0; }
var c = new Child(name: "Ama", weight: 16 kg);
echo to_json(c.deidentify());
echo to_json({"doses": doses}); echo to_json({"n": 2});
var kids = from_json('[{"name": "Kofi", "weight": "15500 g"}, {"name": "Esi", "weight": {"value": 12, "unit": "kg"}, "age": 2}]', as: List<Child>);
echo kids.length; echo kids[0].weight; echo kids[1].age;
write_json("{DIR}/out.json", c.deidentify());
echo read_text("{DIR}/out.json").trim();
var back = read_json("{DIR}/out.json", as: Deidentified<Child>);
echo back.weight;
try { var bad = from_json('[{"name": "X", "weight": 500}]', as: List<Child>); } catch (e) { echo e; }
try { echo number("abc"); } catch (e) { echo e; }
write_text("{DIR}/t.txt", "line1\n"); append_text("{DIR}/t.txt", "line2\n");
echo read_text("{DIR}/t.txt").trim().split("\n").length;
echo file_exists("{DIR}/t.txt");
"""
STDLIB_OUT = ['pt has fever, cough', 'PT HAS FEVER, COUGH', 'true', '5', 'Patient has Fever, cough', 'a | b | c', 'el', '[1, 2, 3]', '3', '1', '2', '[2, 1]', '[9, 3, 2, 1]', '9', 'false', '490 mg', '0 mg', '6', '[0, 1, 2]', '[1, 2, 3]', '4', '2 m', '1024', '39.5', 'false', 'true', '{a: 1}', 'false', '{"weight": {"value": 16, "unit": "kg"}, "age": 0}', '{"doses": [{"value": 240, "unit": "mg"}, {"value": 0.25, "unit": "g"}]}', '{"n": 2}', '2', '15.5 kg', '2', '{', '  "weight": {', '    "value": 16,', '    "unit": "kg"', '  },', '  "age": 0', '}', '16 kg', 'JSON does not match List<Child>: value[0]: Child.weight = 500 kg is outside the allowed range 2 kg .. 80 kg', "'abc' is not a number", '2', 'true']


class EverydayTools(unittest.TestCase):
    def test_full_sample(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            out = run(STDLIB.replace("{DIR}", d.replace("\\", "/")))   # a Windows path inside a Pulse string
        joined = "\n".join(out).splitlines()
        self.assertEqual(joined, STDLIB_OUT)

    def test_leaks_and_misuse(self):
        src = """
class Child { confidential String name; kg weight; }
var c = new Child(name: "Ama", weight: 16 kg);
write_json("x.json", c);
write_text("x.txt", to_json(c));
var kids = from_json("[]", as: List<Child>);
echo kids[0].name;
agent A {
    function f(Deidentified<Child> c): mg { write_text("a", "b"); return 1 mg because "x"; }
    constraint k(mg d) { require d < 2 mg else "no"; }
}
echo sqrt(4 kg);
echo "x".split(1);
"""
        kinds = [k for k, _ in errors(src)]
        self.assertEqual(kinds.count("PHILeak"), 3)
        self.assertIn("SafetyCage", kinds)
        self.assertIn("UnitError", kinds)
        self.assertIn("TypeError", kinds)

    def test_json_limits_are_data_errors(self):
        src = """class C { kg w limit 2 kg .. 80 kg; }\nvar x = from_json('{"w": 500}', as: C);"""
        with self.assertRaises(PulseError) as cm:
            run(src)
        self.assertEqual(cm.exception.diag.kind, "DataError")

    def test_bad_json(self):
        with self.assertRaises(PulseError) as cm:
            run("var x = from_json('{', as: Map<Text, Number>);")
        self.assertEqual(cm.exception.diag.kind, "DataError")

    def test_list_errors(self):
        with self.assertRaises(PulseError) as cm:
            run("List<Number> xs = []; echo xs.first();")
        self.assertEqual(cm.exception.diag.kind, "IndexError")


class JsonService(unittest.TestCase):
    def service(self):
        import shutil
        import tempfile
        from pulse import compile_source
        from pulse.app import load_staff
        from pulse.service import make_interpreter
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        path = os.path.join(d, "fever_api.pulse")
        shutil.copy(os.path.join(EX, "api", "fever_api.pulse"), path)
        prog, syms, _ = compile_source(read("api", "fever_api.pulse"), path)
        interp = make_interpreter(prog, syms, None, out=lambda s: None)
        return interp, load_staff(os.path.join(EX, "api", "staff.csv"))

    def call(self, svc, name, data, user=None, pin=None):
        import json
        from pulse.service import handle
        return handle(svc[0], svc[1], name, json.dumps(data).encode(), user, pin)

    def test_public_function(self):
        svc = self.service()
        self.assertEqual(self.call(svc, "max_daily", {"weight": "16000 g"}),
                         (200, {"ok": True, "result": {"value": 960, "unit": "mg"}}))

    def test_limits_and_typos(self):
        svc = self.service()
        code, body = self.call(svc, "fever_check", {"child": {"age": 4, "weight": 160, "temperature": 39}})
        self.assertEqual((code, body["error"]), (400, "DataError"))
        code, body = self.call(svc, "max_daily", {"wieght": 3})
        self.assertIn("no parameter 'wieght'", body["message"])
        self.assertEqual(self.call(svc, "nope", {})[0], 404)

    def test_roles_and_signoff(self):
        svc = self.service()
        child = {"name": "Ama", "age": 4, "weight": 16, "temperature": 39.2}
        self.assertEqual(self.call(svc, "admit", {"child": child})[0], 401)
        self.assertEqual(self.call(svc, "admit", {"child": child}, "Akua Mensah", "0000")[0], 401)
        self.assertEqual(self.call(svc, "admit", {"child": child}, "Kojo Boateng", "1111")[0], 403)
        code, body = self.call(svc, "admit", {"child": child}, "Akua Mensah", "1234")
        self.assertEqual(code, 200)
        rid = body["result"]
        code, body = self.call(svc, "give", {"id": rid}, "Akua Mensah", "1234")
        self.assertEqual(body["result"]["status"], "administered")
        code, body = self.call(svc, "give", {"id": rid}, "Dr. Asante", "4321")
        self.assertEqual(body["result"]["status"], "blocked")      # 4-hour schedule holds across calls
        code, body = self.call(svc, "chart", {"id": rid}, "Dr. Asante", "4321")
        self.assertEqual(body["result"]["name"], "Ama")

    def test_phi_needs_roles(self):
        src = PATIENT + "api function who(Text n): Patient { return Patient(name: n, age: 1, weight: 3 kg); }\n"
        self.assertIn("PHILeak", [k for k, _ in errors(src)])
        ok = PATIENT + 'api function who(Text n): Patient for "Doctor" { return Patient(name: n, age: 1, weight: 3 kg); }\n'
        self.assertEqual(errors(ok), [])

    def test_api_cannot_ask_a_person(self):
        src = PATIENT + "api function f(): Patient for \"Doctor\" { return form(Patient); }\n"
        self.assertIn("TypeError", [k for k, _ in errors(src)])

    def test_signoff_as_signed_in_user(self):
        src = """
class C { kg w; }
agent A {
    function f(Deidentified<C> c): mg { return c.w * 1 mg/kg because "x"; }
    constraint k(mg d) { require d < 1 g else "no"; }
    signoff by "Nurse"
}
var p = new A().f(new C(w: 10 kg).deidentify());
signoff(p);
echo p.status;
"""
        from pulse import run_source
        out = []
        run_source(src, out=out.append, user={"name": "Akua", "role": "Nurse"})
        self.assertEqual(out, ["approved"])
        with self.assertRaises(PulseError) as cm:
            run_source(src, out=out.append, user={"name": "Kojo", "role": "Records clerk"})
        self.assertEqual(cm.exception.diag.kind, "SafetyCage")
        with self.assertRaises(PulseError):
            run(src)                                    # nobody signed in
        claim = src.replace("signoff(p);", 'signoff(p, by: "Kojo", role: "Nurse");')
        with self.assertRaises(PulseError) as cm:
            run_source(claim, out=out.append, user={"name": "Kojo", "role": "Records clerk"})
        self.assertIn("signed in as Records clerk", cm.exception.diag.message)


TOPICS = r"""enum Triage { emergency, priority, queue }
const MAX_DAILY = 60 mg/kg;
const int ADULT_AGE = 18;

class Child {
    confidential String name;
    Date born;
    kg weight limit 2 kg .. 80 kg;
    Triage triage = Triage.queue;
    ICD10 diagnosis = ICD10("R50.9");
}

function String plan(Triage t) {
    switch (t) {
        case emergency -> { return "resuscitate now"; }
        case priority -> return "see within 15 minutes";
        case queue -> return "routine queue";
    }
}

var c = new Child(name: "Ama", born: date("2022-03-14"), weight: 16 kg, triage: Triage.priority);
echo plan(c.triage);
echo c.triage == Triage.priority;
echo age_years(c.born, on: date("2026-11-28"));
echo age_months(c.born, on: date("2026-11-28"));
echo age_days(date("2026-11-01"), on: date("2026-11-28"));
echo date("2026-11-28") - date("2026-11-01");
echo date("2026-11-28") + 2 weeks;
echo date("2026-01-31") > date("2025-12-31");
echo c.diagnosis.code + ": " + c.diagnosis.display;
LOINC temp = LOINC("8310-5");
echo temp.display;
echo to_json(c.deidentify());
var back = from_json('{"born": "2020-01-01", "weight": 20, "triage": "emergency", "diagnosis": "j18.9"}', as: Deidentified<Child>);
echo back.triage; echo back.diagnosis;
switch (c.diagnosis.code) {
    case "R50.9":
        echo "fever";
        break;
    default:
        echo "other";
}
int n = 0;
for (int i = 0; i < 3; i++) { switch (i) { case 1 -> continue; default -> n++; } }
echo n;
String typed = "JJ8"; try { var bad = ICD10(typed); } catch (e) { echo e; }

"""
TOPICS_OUT = ['see within 15 minutes', 'true', '4', '56', '27', '27 days', '2026-12-12', 'true', 'R50.9: Fever, unspecified', 'Body temperature', '{"born": "2022-03-14", "weight": {"value": 16, "unit": "kg"}, "triage": "priority", "diagnosis": "R50.9"}', 'emergency', 'J18.9', 'fever', '2', "'JJ8' is not an ICD-10 code (a letter, two characters, then an optional '.' part, e.g. J18.9)"]
TOPICS_BAD = r"""enum Triage { emergency, priority, queue }
const MAX = 4 g;
MAX = 5 g;
function f(Triage t): Text {
    switch (t) { case emergency -> return "a"; case priority -> return "b"; }
}
var d = date("2024-02-30");
var x = LOINC("8310-4");
echo Triage.urgent;
echo date("2024-01-01") + 5 mg;
echo Triage.queue < Triage.priority;
"""


class LanguageTopics(unittest.TestCase):
    def test_sample(self):
        self.assertEqual(run(TOPICS), TOPICS_OUT)

    def test_errors(self):
        kinds = [k for k, _ in errors(TOPICS_BAD)]
        for k in ("ConstError", "MissingCase", "CodeError", "NameError"):
            self.assertIn(k, kinds)
        self.assertEqual(kinds.count("TypeError"), 4)

    def test_example_and_its_tests(self):
        from pulse import compile_source
        from pulse.interpreter import Interpreter
        src = read("topics", "triage_ward.pulse")
        out = run(src)
        self.assertEqual(out[-1], "Review clinic on 2026-12-12 (14 days from today).")
        prog, syms, _ = compile_source(src)
        results = Interpreter(syms, out=lambda s: None).run_tests(prog)
        self.assertEqual([err for _, err in results], [None] * 5)

    def test_failing_test_is_reported(self):
        from pulse import compile_source
        from pulse.interpreter import Interpreter
        prog, syms, _ = compile_source('test "t" { assert 1 == 2 else "no"; }\nassert throws "KeyError" { echo 1; }\n'
                                       .replace('assert throws "KeyError" { echo 1; }\n', ""))
        (name, err), = Interpreter(syms, out=lambda s: None).run_tests(prog)
        self.assertEqual((name, err.diag.kind, err.diag.message), ("t", "AssertionFailed", "no"))

    def test_constants_visible_in_functions(self):
        self.assertEqual(run("const LIMIT = 4 g;\nfunction f(): mg { return LIMIT; }\necho f();"), ["4000 mg"])

    def test_reserved_word_message(self):
        try:
            compile_source("Date review = today();")
        except CompileErrors as e:
            self.assertIn("reserved word", e.diags[0].message)
        else:
            self.fail("no error")

    def test_codes_check_digits(self):
        from pulse import codes
        for code in codes.LOINC_NAMES:
            self.assertIsNone(codes.problem("LOINC", code))
        for code in codes.SNOMED_NAMES:
            self.assertIsNone(codes.problem("SNOMED", code))
        self.assertIsNotNone(codes.problem("LOINC", "8310-4"))
        self.assertIsNotNone(codes.problem("SNOMED", "38341004"))

    def test_enum_and_date_from_csv_style_text(self):
        from types import SimpleNamespace
        from pulse.interpreter import parse_field_text
        from pulse.types import EnumT, DATE
        self.assertEqual(str(parse_field_text("Priority", SimpleNamespace(type=EnumT("T", ["priority"])))), "priority")
        self.assertEqual(str(parse_field_text("2024-02-29", SimpleNamespace(type=DATE))), "2024-02-29")


DEPT_BAD = r"""class P { confidential String name; kg weight; }
department A { staff "Nurse"; agents Ghost; }
department B { }
var p = new P(name: "x", weight: 3 kg);
refer(p, to: C, reason: "x");
refer(p, to: B, reason: "patient " + p.name);
refer(p.deidentify(), to: B, reason: "x");
agent G {
    function f(Deidentified<P> q): Text { var r = inbox(A); return "x" because "y"; }
    constraint k(Text t) { require t != "" else "e"; }
}
switch (Department.A) { case A -> echo "a"; }
"""


class Departments(unittest.TestCase):
    def test_example(self):
        out = run(read("hospital", "hospital.pulse"))
        self.assertIn("Responsible now: Ward3", out)
        self.assertEqual(out[-1], "Audit log intact: true")

    def test_wrong_staff_cannot_accept(self):
        from pulse import run_source
        with self.assertRaises(PulseError) as cm:
            run_source(read("hospital", "hospital.pulse"), out=lambda s: None,
                       user={"name": "Kojo", "role": "Records clerk"})
        self.assertEqual(cm.exception.diag.kind, "SafetyCage")

    def test_errors(self):
        kinds = [k for k, _ in errors(DEPT_BAD)]
        self.assertEqual(sorted(kinds), sorted(["NameError", "NameError", "PHILeak", "TypeError",
                                                "SafetyCage", "MissingCase"]))

    def test_referrals_are_saved_between_runs(self):
        import tempfile
        from pulse import run_source
        with tempfile.TemporaryDirectory() as d:
            db = os.path.join(d, "h.db").replace("\\", "/")
            head = f"""
class P {{ confidential String name; kg weight; }}
department Emergency {{ staff "Nurse"; }}
department Paediatrics {{ staff "Doctor"; }}
records("{db}");
"""
            run(head + 'var p = new P(name: "Ama", weight: 16 kg); save(p);\n'
                       'refer(p, to: Paediatrics, from: Emergency, reason: "fever 5 days");\n')
            out = []
            run_source(head + 'foreach (inbox(Paediatrics) as $r) { echo r.reason; echo r.sent_by; accept(r); }\n',
                       out=out.append, user={"name": "Dr. Asante", "role": "Doctor"})
            self.assertEqual(out, ["fever 5 days", ""])
            out = run(head + 'echo inbox(Paediatrics)[0].status; echo inbox(Paediatrics)[0].handled_by;\n'
                             'var p = find_by_id(P, inbox(Paediatrics)[0].patient); echo p.weight;\n')
            self.assertEqual(out, ["accepted", "Dr. Asante (Doctor)", "16 kg"])


EVENTS_BAD = r"""class P { confidential String name; percent spo2; }
on low(P p) when p.spo2 < 90 percent { alert("low SpO2 for " + p.name, level: "critical"); }
on low(Number n) { echo n; }
on high(P p, List<Text> before) { echo "x"; }
var p = new P(name: "x", spo2: 88 percent);
emit lwo(p);
emit low(5 mg);
alert("x", level: "severe");
agent G {
    function f(Number q): Text { emit low(p); return "x" because "y"; }
    constraint k(Text t) { require t != "" else "e"; }
}
"""


class EventsAndAlerts(unittest.TestCase):
    def test_monitor_example(self):
        out = run_example_file("monitor", "picu_monitor.pulse")
        self.assertEqual(out[:3], ["ALERT [warning] temperature rising over 3 readings, now 38.9 degC",
                                   "ALERT [critical] SpO2 91 percent at 45 min: start oxygen",
                                   "ALERT [urgent] heart rate 151 bpm: review for sepsis"])
        self.assertIn("  critical: SpO2 91 percent at 45 min: start oxygen (cleared)", out)

    def test_errors(self):
        kinds = [k for k, _ in errors(EVENTS_BAD)]
        self.assertEqual(sorted(kinds), sorted(["PHILeak", "TypeError", "TypeError", "NameError", "TypeError",
                                                "TypeError", "SafetyCage", "NameError"]))

    def test_runaway_events_stop(self):
        with self.assertRaises(PulseError) as cm:
            run("on ping(Number n) { emit ping(n + 1); }\nemit ping(1);")
        self.assertEqual(cm.exception.diag.kind, "LoopLimit")

    def test_keyed_alerts_do_not_repeat(self):
        src = """
on v(Number x) when x > 5 { alert("high {x}", level: "warning", key: "hi"); }
on v(Number x) when x <= 5 { clear_alert("hi"); }
foreach ([6, 7, 3, 8] as $x) { emit v(x); }
echo alerts().length;
"""
        self.assertEqual(run(src), ["ALERT [warning] high 6", "ALERT [warning] high 8", "2"])

    def test_earlier_values(self):
        src = "on v(Number x, List<Number> before) { echo before.length; }\nemit v(1); emit v(2); emit v(3);"
        self.assertEqual(run(src), ["0", "1", "2"])


class EncryptedEhr(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.dir = tempfile.mkdtemp()
        self.old = os.environ.get("PULSE_DB_KEY")
        os.environ["PULSE_DB_KEY"] = "correct horse battery staple"

    def tearDown(self):
        import shutil
        shutil.rmtree(self.dir, ignore_errors=True)
        if self.old is None:
            os.environ.pop("PULSE_DB_KEY", None)
        else:
            os.environ["PULSE_DB_KEY"] = self.old

    def example(self):
        import shutil
        path = os.path.join(self.dir, "clinic_ehr.pulse")
        shutil.copy(os.path.join(EX, "ehr", "clinic_ehr.pulse"), path)
        out = []
        run_source(read("ehr", "clinic_ehr.pulse"), out=out.append, path=path)
        return out

    def test_example_twice_and_file_is_encrypted(self):
        first = self.example()
        self.assertEqual(first[0], "Registered Patient/1")
        self.assertIn("Amoxicillin: ALLERGY (penicillin family), do not give", first)
        second = self.example()
        self.assertTrue(second[0].startswith("Found Patient/1"))
        self.assertIn("Visits so far: 2", second)
        with open(os.path.join(self.dir, "clinic.db"), "rb") as fh:
            raw = fh.read()
        self.assertNotIn(b"Ama Owusu", raw)
        self.assertNotIn(b"KBTH-001234", raw)

    def test_wrong_or_missing_key(self):
        self.example()
        os.environ["PULSE_DB_KEY"] = "wrong"
        with self.assertRaises(PulseError) as cm:
            self.example()
        self.assertIn("wrong PULSE_DB_KEY", cm.exception.diag.message)
        os.environ.pop("PULSE_DB_KEY")
        with self.assertRaises(PulseError) as cm:
            self.example()
        self.assertIn("PULSE_DB_KEY", cm.exception.diag.message)

    def test_plain_open_of_encrypted_file_refused(self):
        self.example()
        db = os.path.join(self.dir, "clinic.db").replace("\\", "/")
        with self.assertRaises(PulseError) as cm:
            run(f'records("{db}");')
        self.assertIn("is encrypted", cm.exception.diag.message)

    def test_tampering_detected(self):
        import sqlite3
        from pulse.store import Store, StoreError
        path = os.path.join(self.dir, "t.db")
        st = Store(path, "k")
        st.save("P/1", "P", {"name": "Ama"}, None)
        st.commit()
        db = sqlite3.connect(path)
        data = db.execute("SELECT data FROM records").fetchone()[0]
        flipped = data[:-6] + ("A" if data[-6] != "A" else "B") + data[-5:]
        db.execute("UPDATE records SET data = ?", (flipped,))
        db.commit()
        db.close()
        st = Store(path, "k")
        with self.assertRaises(StoreError):
            st.find("P")
        st.rollback()

    def test_allergy_families(self):
        src = """import ehr;
var a = [new Allergy(patient: "P/1", substance: "Penicillin", reaction: "rash", severity: Severity.severe)];
echo is_allergic(a, "amoxicillin"); echo is_allergic(a, "ceftriaxone"); echo is_allergic(a, "Paracetamol");"""
        self.assertEqual(run(src), ["true", "false", "false"])


class Syntax(unittest.TestCase):
    def test_syntax_error_has_position(self):
        errs = errors("let x = (1 + \n")
        self.assertEqual(errs[0][0], "SyntaxError")

    def test_unknown_unit(self):
        self.assertEqual(errors("let x: furlong = 3\n")[0][0], "NameError")



class ProtocolLists(unittest.TestCase):
    """v2.23: a list literal declared as List<Protocol> takes the protocol as its element type,
    even when its classes share a parent class that does not follow the protocol."""
    SRC = """
interface Reader { function Text read(); }
class Base { function Text tag() { return "b"; } }
class A extends Base follows Reader { function Text read() { return "a"; } }
class B extends Base follows Reader { function Text read() { return "b"; } }
List<Reader> rs = [new A(), new B()];
foreach (rs as $r) { echo r.read(); }
"""

    def test_list_of_protocol(self):
        self.assertEqual(run(self.SRC), ["a", "b"])

    def test_a_class_that_does_not_follow_is_still_refused(self):
        bad = self.SRC.replace("List<Reader> rs = [new A(), new B()];", "List<Reader> rs = [new A(), new Base()];")
        self.assertIn("TypeError", [k for k, _ in errors(bad)])


class MachineJson(unittest.TestCase):
    """v2.24: JSON can't set a machine's state; it changes only through its events."""
    M = "machine Stay { states admitted, discharged; final discharged; event discharge: admitted -> discharged; String bed; }\n"

    def test_state_in_json_is_refused(self):
        with self.assertRaises(PulseError) as cm:
            run(self.M + """var s = from_json('{"bed": "B1", "state": "discharged"}', as: Stay);""")
        self.assertEqual(cm.exception.diag.kind, "DataError")
        self.assertIn("only through its events", cm.exception.diag.message)

    def test_a_fresh_round_trip_is_accepted(self):
        out = run(self.M + """var s = from_json('{"bed": "B1", "state": "admitted", "history": ["admitted"]}', as: Stay);
s.discharge();
echo s.state;""")
        self.assertEqual(out, ["discharged"])

if __name__ == "__main__":
    unittest.main()
