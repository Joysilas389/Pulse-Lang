"""v2.7: engineering for safety.

match with proven bands, contracts (requires / ensures / invariant), state machines, declared
units, retry with backoff, and the pipeline operator. Each is checked before running, and both
engines must give the same output and errors (the Rust half is skipped when the engine is not
built: cd engine && cargo build --release)."""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pulse import compile_source  # noqa: E402
from pulse.engine import find_engine, run as rust_run  # noqa: E402
from pulse.errors import CompileErrors, PulseError  # noqa: E402
from pulse.interpreter import Interpreter  # noqa: E402

EXE = find_engine()


def run_py(src):
    prog, syms, _ = compile_source(src)
    out, err = [], None
    try:
        Interpreter(syms, out=out.append).run(prog)
    except PulseError as e:
        err = (e.diag.kind, e.diag.message, e.diag.line)
    return out, err


def run_rust(src):
    prog, syms, _ = compile_source(src)
    out, err = [], None
    try:
        rust_run(prog, syms, EXE, out=out.append)
    except PulseError as e:
        err = (e.diag.kind, e.diag.message, e.diag.line)
    return out, err


def errors(src):
    """The (kind, message) of every compile error, or [] if the program verifies."""
    try:
        compile_source(src)
    except CompileErrors as e:
        return [(d.kind, d.message) for d in e.diags if d.severity == "error"]
    return []


class Base(unittest.TestCase):
    def same(self, src, out=None, err_kind=None):
        """Run on Python (and on Rust if built): same results, and as expected."""
        py = run_py(src)
        if out is not None:
            self.assertEqual(py[0], out)
        if err_kind is not None:
            self.assertIsNotNone(py[1], "expected a runtime error")
            self.assertEqual(py[1][0], err_kind)
        else:
            self.assertIsNone(py[1], py[1])
        if EXE:
            self.assertEqual(run_rust(src), py)
        return py

    def refused(self, src, kind, text=""):
        errs = errors(src)
        self.assertTrue(any(k == kind and text in m for k, m in errs), errs)


NEWS_RR = """
function Number rr(breaths/min r) {
    return match r {
        < 9 breaths/min                    -> 3
        9 breaths/min ..< 12 breaths/min   -> 1
        12 breaths/min ..< 21 breaths/min  -> 0
        21 breaths/min ..< 25 breaths/min  -> 2
        >= 25 breaths/min                  -> 3
    };
}
"""


class Match(Base):
    def test_bands_and_edges(self):
        self.same(NEWS_RR + "for (breaths/min r : [8.9 breaths/min, 9 breaths/min, 11.99 breaths/min, "
                  "12 breaths/min, 20.5 breaths/min, 21 breaths/min, 25 breaths/min]) { echo rr(r); }",
                  ["3", "1", "1", "0", "0", "2", "3"])

    def test_gap_is_found_with_an_example(self):
        self.refused("""function Number f(breaths/min r) { return match r {
            <= 8 breaths/min -> 3
            9 breaths/min .. 11 breaths/min -> 1
            >= 12 breaths/min -> 0 }; }""", "MissingCase", "for example 8.5 breaths/min")

    def test_gap_at_the_top(self):
        self.refused("echo match 5 mmol/L { < 4 mmol/L -> 1, 4 mmol/L .. 7 mmol/L -> 2 };",
                     "MissingCase", "above 7 mmol/L")

    def test_overlap(self):
        self.refused("echo match 120 mmHg { < 90 mmHg -> 1, 90 mmHg .. 140 mmHg -> 2, 140 mmHg .. 180 mmHg -> 3, "
                     "> 180 mmHg -> 4 };", "BandOverlap", "both match 140 mmHg")

    def test_half_open_bands_meet(self):
        self.assertEqual(errors("echo match 3 kg { < 2.5 kg -> 1, 2.5 kg ..< 4 kg -> 2, >= 4 kg -> 3 };"), [])

    def test_units_convert_in_bands(self):
        self.same("echo match 3.1 kg { < 2500 g -> \"low\", 2500 g ..< 4 kg -> \"normal\", >= 4 kg -> \"large\" };",
                  ["normal"])

    def test_wrong_dimension(self):
        self.refused("echo match 3 kg { < 2 mL -> 1, else -> 2 };", "UnitError")

    def test_limit_is_the_domain(self):
        src = """class C { Number age limit 0 .. 18; }
            var c = new C(age: 4);
            echo match c.age { 0 ..< 5 -> "small", 5 .. 18 -> "big" };"""
        self.same(src, ["small"])
        self.refused(src.replace("5 .. 18", "5 .. 17"), "MissingCase", "above 17")

    def test_consts_as_edges(self):
        self.same("const LOW = 4 mmol/L;\necho match 3 mmol/L { < LOW -> \"low\", >= LOW -> \"ok\" };", ["low"])

    def test_non_constant_edges_need_else(self):
        self.refused("var lo = 4;\necho match 3 { < lo -> 1, >= lo -> 2 };", "MissingCase", "can't prove")
        self.same("var lo = 4;\necho match 3 { < lo -> 1, >= lo -> 2, else -> 0 };", ["1"])

    def test_enum_exhaustive_and_several_patterns(self):
        src = """enum T { a, b, c }
            var t = T.c;
            echo match t { a -> 1, b, c -> 2 };"""
        self.same(src, ["2"])
        self.refused(src.replace("b, c -> 2", "b -> 2"), "MissingCase", "no arm for c")
        self.refused(src.replace("b, c -> 2", "b, c, a -> 2"), "BandOverlap")

    def test_text_needs_else_and_bool_both(self):
        self.refused('echo match "x" { "a" -> 1 };', "MissingCase", "else")
        self.refused("echo match true { true -> 1 };", "MissingCase", "false")
        self.same('echo match "J18.9" { "R50.9" -> "fever", "J18.9" -> "pneumonia", _ -> "?" };', ["pneumonia"])

    def test_arms_must_agree(self):
        self.refused('echo match 1 { 1 -> "a", else -> 2 kg };', "TypeError", "same type")

    def test_match_on_confidential_is_confidential(self):
        self.refused("""class P { confidential Number age; }
            var p = new P(age: 40);
            echo match p.age { < 18 -> "child", else -> "adult" };""", "PHILeak")

    def test_operator_on_next_line_starts_an_arm(self):
        self.same("echo match 30 { < 10 -> 1 + 1\n >= 10 -> 2 + 2 };", ["4"])


class Contracts(Base):
    DOSE = """function mg dose(kg weight)
        requires weight > 0 kg else "weight must be positive"
        requires weight <= 150 kg
        ensures result <= 1 g
    { return min(weight * 15 mg/kg, 1 g); }
    """

    def test_ok(self):
        self.same(self.DOSE + "echo dose(16 kg);\necho dose(90 kg);", ["240 mg", "1000 mg"])

    def test_literal_call_is_refused_before_running(self):
        self.refused(self.DOSE + "echo dose(1600 kg);", "ContractViolation", "requires weight <= 150 kg")
        self.refused(self.DOSE + "echo dose(weight: -1 kg);", "ContractViolation", "weight must be positive")

    def test_runtime_requires_with_message(self):
        out, err = self.same(self.DOSE + "var w = 0 kg;\necho dose(16 kg);\necho dose(w);",
                             ["240 mg"], "ContractViolation")
        self.assertEqual(err[1], "dose: weight must be positive")
        self.assertEqual(err[2], 2)

    def test_ensures_uses_result(self):
        src = """function mg/day total(mg d, Number n) ensures result <= 4 g/day { return d * n / 1 day; }
            echo total(500 mg, 4);
            var n = 6;
            echo total(1 g, n);"""
        out, err = self.same(src, ["2000 mg/day"], "ContractViolation")
        self.assertEqual(err[1], "total: ensures result <= 4 g/day")

    def test_ensures_on_void_and_early_return(self):
        src = """class Box { Number n = 0;
            function void add(Number k) ensures this.n <= 10 {
                if (k == 0) { return; }
                this.n += k;
            } }
            var b = new Box();
            b.add(0); b.add(4); echo b.n; b.add(7);"""
        self.same(src, ["4"], "ContractViolation")

    def test_checked_after_finally_blocks(self):
        # a finally block runs before the call is over, so it can break the invariant
        src = """class Tank { Number level = 5;
            invariant this.level >= 0 else "level below zero";
            function Number drain(Number n) ensures result >= 0 {
                try { return n; } finally { this.level -= n; }
                return 0;
            }
            function void spill() {
                try { if (true) { return; } } finally {
                    try { echo "inner"; } finally { this.level = -1; }
                }
            } }
            var t = new Tank();
            echo t.drain(2); echo t.level; t.spill();"""
        self.same(src, ["2", "3", "inner"], "ContractViolation")
        self.same(src.replace("t.spill();", "t.drain(10);"), ["2", "3"], "ContractViolation")

    def test_invariant(self):
        src = """class Bag { mL volume; mL given = 0 mL;
                invariant this.given <= this.volume else "over the bag";
                function void run(mL a) { this.given += a; }
                private function void raw(mL a) { this.given += a; } }
            var b = new Bag(volume: 500 mL);
            b.run(300 mL); echo b.given;
            b.given = 400 mL; echo b.given;
            b.run(200 mL);"""
        out, err = self.same(src, ["300 mL", "400 mL"], "ContractViolation")
        self.assertEqual(err[1], "Bag: over the bag")

    def test_invariant_on_construction_and_outside_assignment(self):
        base = "class Bag { mL volume; mL given = 0 mL; invariant this.given <= this.volume; }\n"
        self.same(base + "var b = new Bag(volume: 1 mL, given: 2 mL);", [], "ContractViolation")
        self.same(base + "var b = new Bag(volume: 1 mL);\necho 1;\nb.given = 5 mL;\necho 2;", ["1"], "ContractViolation")

    def test_invariants_are_inherited(self):
        src = """class A { Number x; invariant this.x > 0 else "x positive"; }
            class B extends A { Number y; invariant this.y < 10; }
            var ok = new B(x: 1, y: 2); echo ok.y;
            var bad = new B(x: 0, y: 2);"""
        out, err = self.same(src, ["2"], "ContractViolation")
        self.assertEqual(err[1], "B: x positive")

    def test_contract_errors_cannot_be_caught(self):
        self.same(self.DOSE + 'var w = 0 kg;\ntry { echo dose(w); } catch (e) { echo "caught"; }', [], "ContractViolation")

    def test_checks(self):
        self.refused("function Number f(Number x) requires x { return x; }", "TypeError", "Bool")
        self.refused("function Number f(Number result) ensures result > 0 { return result; }", "NameError")
        self.refused("function void f(Number x) ensures result > 0 { }", "NameError")
        self.refused("""class P { confidential Text name; }
            function void f(P p) requires p.name != "" else p.name { }""", "PHILeak")
        self.refused("""agent A { function mg go(kg w) requires w > 0 kg { return w * 1 mg/kg because "x"; }
            constraint c(mg d) { require d < 1 g else "big"; } }""", "SafetyCage")


MACHINE = """
machine Pump {
    states idle, running, paused, alarm, done;
    final done;
    mL/hours rate = 0 mL/hours;
    event start(mL/hours r): idle -> running when r > 0 mL/hours { this.rate = r; }
    event pause: running -> paused;
    event resume: paused -> running;
    event occlusion: running, paused -> alarm;
    event clear: alarm -> paused;
    event stop: * -> done;
    on enter alarm { echo "ALARM"; }
}
"""


class Machines(Base):
    def test_a_run(self):
        self.same(MACHINE + """var p = new Pump();
            echo p.state; p.start(125 mL/hours); echo p.state + " " + p.rate;
            echo p.can("resume"); echo p.can("pause");
            p.occlusion(); p.clear(); p.resume(); p.stop();
            echo p.history; echo p.is_final();""",
                  ["idle", "running 125 mL/hours", "false", "true", "ALARM",
                   "[idle, running, alarm, paused, running, done]", "true"])

    def test_refused_moves_are_catchable(self):
        out, err = self.same(MACHINE + """var p = new Pump();
            try { p.pause(); } catch (e) { echo e; }
            p.stop();
            p.resume();""", ["Pump: event 'pause' is not allowed when the state is idle"], "TransitionError")
        self.assertEqual(err[1], "Pump: event 'resume' is not allowed when the state is done")

    def test_guard(self):
        out, err = self.same(MACHINE + "var p = new Pump();\np.start(0 mL/hours);", [], "TransitionError")
        self.assertIn("r > 0 mL/hours is false", err[1])

    def test_match_on_state_is_exhaustive(self):
        src = MACHINE + """var p = new Pump();
            echo match p.state { idle -> 1, running, paused -> 2, alarm -> 3, done -> 4 };"""
        self.same(src, ["1"])
        self.refused(src.replace(", done -> 4", ""), "MissingCase", "done")

    def test_audit(self):
        src = """machine C { states a, b; final b; event go: a -> b; }
            var c = new C(); c.go(); echo verify_audit();"""
        self.same(src, ["true"])

    def test_graph_checks(self):
        self.refused("machine M { states a, b, c; final c; event go: a -> c; }", "MachineError",
                     "'b' of machine M can never be reached")
        self.refused("machine M { states a, b, c; final c; event go: a -> b; event end: a -> c; }", "MachineError",
                     "stuck in 'b'")
        self.refused("machine M { states a, b; final b; event go: a -> bb; }", "MachineError", "no state 'bb'")
        self.refused("machine M { states a, b; final b; event go: a -> b; event back: b -> a; }", "MachineError",
                     "final state")
        self.refused("machine M { states a, b; final b; event go: a -> b; event go: a -> b; }", "MachineError",
                     "written twice")
        self.refused("machine M { states a, b; final b; event go: a -> b { return; } }", "MachineError", "can't return")

    def test_state_is_read_only(self):
        self.refused(MACHINE + "var p = new Pump();\np.state = PumpState.done;", "MachineError")
        self.refused(MACHINE + "var p = new Pump(state: PumpState.done);", "MachineError")
        self.refused(MACHINE + 'var p = new Pump();\necho p.can("strat");', "NameError", "no event 'strat'")


class Units(Base):
    def test_unit_of_an_existing_kind(self):
        self.same("unit gtt = 0.05 mL;\necho (1000 mL / 8 hours).to(gtt/min);\necho (30 gtt/min).to(mL/hours);",
                  ["41.6667 gtt/min", "90 mL/hours"])

    def test_amount_arithmetic(self):
        self.same("unit ugtt = 1 mL / 60;\necho (50 mL/hours).to(ugtt/min);", ["50 ugtt/min"])

    def test_new_kind(self):
        self.same("unit tablet;\necho 1 g / (500 mg/tablet);", ["2 tablet"])
        self.refused("unit tablet;\necho 2 tablet + 5 mg;", "UnitError")

    def test_used_above_its_declaration(self):
        self.same("echo 3 puff * 2;\nunit puff;", ["6 puff"])

    def test_problems(self):
        self.refused("unit mg = 1 g;", "UnitError", "built-in")
        self.refused("unit x = 0 mL;", "UnitError", "bigger than zero")

    def test_units_do_not_leak_between_programs(self):
        compile_source("unit zork;\necho 1 zork;")
        self.refused("echo 1 zork;", "NameError", "'zork' is not defined")

    def test_imported_units(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "u.pulse"), "w") as fh:
                fh.write("unit gtt = 0.05 mL;\n")
            main = os.path.join(d, "main.pulse")
            src = 'import "u.pulse";\necho (20 gtt/min * 1 hours).to(mL);'
            prog, syms, _ = compile_source(src, main)
            out = []
            Interpreter(syms, out=out.append).run(prog)
            self.assertEqual(out, ["60 mL"])


class Retry(Base):
    LAB = """class Lab { Number fails; Number n = 0;
        function Text get() { this.n += 1; if (this.n <= this.fails) { throw "busy"; } return "ok"; } }
    """

    def test_count_from_a_variable_is_checked(self):
        for n in ("0", "-1", "1.5"):
            src = "var n = " + n + ";\nretry n times { echo \"ran\"; }"
            out, err = self.same(src, [], "TypeError")
            self.assertIn("whole number of times", err[1])
        self.same("var n = 2;\nretry n times { echo \"ran\"; }", ["ran"])

    def test_retries_until_it_works_and_waits(self):
        self.same(self.LAB + """var lab = new Lab(fails: 3);
            retry 5 times every 2 s backoff 2 { echo lab.get(); }
            echo lab.n; echo now().to(s);""", ["ok", "4", "14 s"])

    def test_last_error_carries_on(self):
        out, err = self.same(self.LAB + "var lab = new Lab(fails: 9);\nretry 3 times { echo lab.get(); }\necho \"no\";",
                             [], "Thrown")
        self.assertEqual(err[1], "busy")

    def test_fallback(self):
        self.same(self.LAB + """var lab = new Lab(fails: 9);
            retry 2 times every 1 s { echo lab.get(); } else (e) { echo "gave up: " + e; }
            echo lab.n;""", ["gave up: busy", "2"])

    def test_safety_stops_are_not_retried(self):
        self.same("""class I { mL/hours r limit 0 mL/hours .. 500 mL/hours; }
            var asked = 900 mL/hours; var n = 0;
            retry 3 times { n += 1; echo n; var i = new I(r: asked); }""", ["1"], "PhysiologicalLimit")

    def test_checks(self):
        self.refused("retry 0 times { echo 1; }", "TypeError")
        self.refused("retry 2 times every 3 kg { echo 1; }", "UnitError")
        self.refused("for (Number i : [1]) { retry 2 times { break; } }", "SyntaxError", "retry")


class Pipelines(Base):
    def test_forms(self):
        self.same("""function Number twice(Number x) { return x * 2; }
            echo [1, 2, 3] |> sum |> twice;
            echo 0.456 |> round(2);
            echo "  Hi " |> .trim() |> .upper();
            echo [45 mL, 0 mL, 55 mL] |> .filter(v -> v > 0 mL) |> sum;""",
                  ["12", "0.46", "HI", "100 mL"])

    def test_precedence(self):
        self.same("function Number sq(Number x) { return x * x; }\necho 1 + 2 |> sq;", ["9"])

    def test_types_are_checked(self):
        self.refused("echo 3 kg |> round(\"x\");", "TypeError")


class Examples(unittest.TestCase):
    def test_engineering_examples_run_and_errors_are_found(self):
        for name in ("news2", "infusion_pump", "lab_interface"):
            path = os.path.join(ROOT, "examples", "engineering", name + ".pulse")
            with open(path, encoding="utf-8") as fh:
                src = fh.read()
            prog, syms, _ = compile_source(src, path)
            out = []
            Interpreter(syms, out=out.append).run(prog)
            self.assertTrue(out, name)
        with open(os.path.join(ROOT, "examples", "errors", "engineering_errors.pulse"), encoding="utf-8") as fh:
            kinds = sorted({k for k, _ in errors(fh.read())})
        self.assertEqual(kinds, ["BandOverlap", "ContractViolation", "MachineError", "MissingCase"])


if __name__ == "__main__":
    unittest.main()
