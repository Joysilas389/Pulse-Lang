"""Pulse v1.7 tests: language topics and tools. Run: python -m pytest tests"""
import contextlib
import http.server
import io
import json
import os
import sys
import threading
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pulse import CompileErrors, compile_source, run_source  # noqa: E402
from pulse.interpreter import Interpreter  # noqa: E402

EX = os.path.join(ROOT, "examples")
EXAMPLE = os.path.join(EX, "v17", "sepsis_unit.pulse")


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


def kinds(src):
    return [k for k, _ in errors(src)]


def example_src():
    with open(EXAMPLE, encoding="utf-8") as fh:
        return fh.read()


LAMBDAS = """enum Triage { emergency, priority, queue }
class Child { confidential String name; int age; kg weight; degC temperature; Triage triage = Triage.queue; }
List<Child> ward = [
    new Child(name: "Ama", age: 4, weight: 16 kg, temperature: 39.1 degC, triage: Triage.priority),
    new Child(name: "Kojo", age: 1, weight: 9 kg, temperature: 37.0 degC),
    new Child(name: "Esi", age: 7, weight: 23 kg, temperature: 38.4 degC, triage: Triage.emergency),
];
List<Child> febrile = ward.filter(c -> c.temperature >= 38 degC);
echo febrile.length;
echo ward.map(c -> c.weight * 15 mg/kg);
echo sum(ward.map((Child c) -> c.weight));
echo ward.any(c -> c.age < 2); echo ward.all(fn($c) => $c.weight > 5 kg);
echo ward.count(c -> c.triage == Triage.queue);
ward.sort_by(c -> c.age);
echo ward.map(c -> c.age);
Set<Text> beds = set(["A1", "A2", "A1"]);
beds.add("B1"); beds.add("A2");
echo beds; echo beds.length; echo beds.contains("B1");
Queue<Child> line = queue();
foreach ($ward as $c) { line.push(c, priority: c.triage); }
while (!line.is_empty()) { Child next = line.pop(); echo "{next.triage} age {next.age}"; }
Queue<Text> fifo = queue(); fifo.push("first"); fifo.push("second"); echo fifo.peek();
mg threshold = 200 mg;
echo ward.filter(c -> c.weight * 15 mg/kg > threshold).length;"""

HL7 = """'MSH|^~\\&|LAB|KBTH|EHR|KBTH|20261128||ORU^R01|MSG1|P|2.5
PID|1||KBTH-001234^^^KBTH^MR||Owusu^Ama||20220314|F
OBX|1|NM|8310-5^Body temperature^LN||38.9|Cel|36.1-37.2|H
OBX|2|NM|8867-4^Heart rate^LN||150|/min'"""


class V17Topics(unittest.TestCase):
    """Recursion, protocols, private, defaults, lambdas, sets, queues."""

    def test_recursion_is_not_a_leak(self):
        src = """function int fact(int n) { if (n <= 1) { return 1; } return n * fact(n - 1); }
function bool isEven(int n) { return n == 0 ? true : isOdd(n - 1); }
function bool isOdd(int n) { return n == 0 ? false : isEven(n - 1); }
echo fact(5); echo isEven(10);"""
        self.assertEqual(run(src), ["120", "true"])

    def test_mutual_recursion_reaching_phi_is_caught(self):
        src = """class P { confidential String name; }
function Text a(int n) { return n == 0 ? new P(name: "x").name : b(n - 1); }
function Text b(int n) { return n == 0 ? "clean" : a(n - 1); }
echo b(3);"""
        self.assertIn(("PHILeak", 4), errors(src))

    def test_protocol_errors(self):
        src = """protocol Scorer { function score(Number x): Number; }
class A follows Scorer { function score(Text x): Number { return 1; } }
class B follows Scorer { function other(): Number { return 1; } }
class C follows Ghost { }"""
        ks = kinds(src)
        self.assertEqual(ks.count("ProtocolError"), 2)
        self.assertIn("NameError", ks)

    def test_interface_keyword_and_implements(self):
        src = """interface Scorer { function score(Number x): Number; }
class Double implements Scorer { function score(Number x): Number { return x * 2; } }
Scorer s = new Double();
echo s.score(4);"""
        self.assertEqual(run(src), ["8"])

    def test_private_access(self):
        src = """class B { private Number secret = 2; protected function hidden(): Number { return 3; }
    function reveal(): Number { return this.secret + this.hidden(); } }
var b = new B();
echo b.reveal();
echo b.secret;
b.secret = 3;
echo b.hidden();"""
        self.assertEqual(kinds(src), ["PrivateAccess"] * 3)

    def test_default_parameters(self):
        src = """function mg dose(kg w, mg/kg rate = 15 mg/kg) { return w * rate; }
echo dose(10 kg); echo dose(10 kg, 10 mg/kg); echo dose(10 kg, rate: 20 mg/kg);"""
        self.assertEqual(run(src), ["150 mg", "100 mg", "200 mg"])

    def test_default_must_match_type(self):
        self.assertEqual(kinds('function f(Number x = "a"): Number { return x; }')[0], "TypeError")

    def test_lambdas_sets_queues(self):
        self.assertEqual(run(LAMBDAS), ["2", "[240 mg, 135 mg, 345 mg]", "48 kg", "true", "true", "1",
                                        "[1, 4, 7]", "{A1, A2, B1}", "3", "true",
                                        "emergency age 7", "priority age 4", "queue age 1", "first", "2"])

    def test_lambda_outside_collection_method(self):
        self.assertTrue(errors("var f = c -> c + 1;"))

    def test_lambda_cannot_leak(self):
        src = """class C { confidential String name; }
var xs = [new C(name: "a")];
echo xs.map(c -> c.name);"""
        self.assertIn("PHILeak", kinds(src))


class V17Tools(unittest.TestCase):
    """Patterns, format, random, log, HTTP, HL7, joining Text, doc."""

    def test_patterns(self):
        src = r'''echo "KBTH-001234".matches("KBTH-[0-9]{6}");
echo "KBTH-12".matches("KBTH-[0-9]{6}");
echo "240 mg then 120 mg".find_all("[0-9]+ mg");
echo "call 0244123456".replace_all("0[0-9]{9}", "[phone]");
echo "Owusu, Ama".replace_all("(\w+), (\w+)", "$2 $1");
echo "T 38.5".matches("T [0-9]+\.[0-9]");
echo "a{{b}}c".replace_all("[{{}}]", "");'''
        self.assertEqual(run(src), ["true", "false", "[240 mg, 120 mg]", "call [phone]", "Ama Owusu", "true", "abc"])

    def test_bad_pattern_is_compile_error(self):
        self.assertEqual(kinds('echo "x".matches("[a-");'), ["RegexError"])

    def test_pattern_on_phi_is_still_phi(self):
        src = """class P { confidential String mrn; }
var p = new P(mrn: "KBTH-1");
echo p.mrn.find_all("[0-9]+");"""
        self.assertIn("PHILeak", kinds(src))

    def test_format(self):
        src = """echo format(15 mg/kg * 16.4 kg, decimals: 1); echo format(2.0 / 3, decimals: 2);
echo format(38 degC, decimals: 0); echo format(7.25);"""
        self.assertEqual(run(src), ["246.0 mg", "0.67", "38 degC", "7.25"])

    def test_random_is_seeded_and_audited(self):
        src = """random_seed(7); var a = random_int(1, 100); var xs = shuffle([1, 2, 3, 4, 5]);
random_seed(7); var b = random_int(1, 100); var ys = shuffle([1, 2, 3, 4, 5]);
echo a == b; echo xs == ys; echo xs.length;"""
        self.assertEqual(run(src), ["true", "true", "5"])
        prog, syms, _ = compile_source("random_seed(1); var n = random_int(1, 6);")
        it = Interpreter(syms, out=lambda s: None)
        it.run(prog)
        self.assertEqual([a["event"] for a in it.audit if a["event"].startswith("random")], ["random_seed", "random"])

    def test_random_bad_range(self):
        self.assertEqual(run('try { random_int(5, 1); } catch (DataError e) { echo "caught"; }'), ["caught"])

    def test_random_not_in_agents(self):
        src = """class C { kg weight; }
agent A {
    function arm(Deidentified<C> c): Number { return random_int(1, 2) because "random"; }
    constraint ok(Number n) { require n >= 1 else "bad"; }
}"""
        self.assertIn("SafetyCage", kinds(src))

    def test_log(self):
        prog, syms, _ = compile_source('log("round done", level: "warning"); log("hello");')
        it = Interpreter(syms, out=lambda s: None)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            it.run(prog)
        self.assertEqual([(e["level"], e["message"]) for e in it.logs], [("warning", "round done"), ("info", "hello")])
        self.assertIn("[WARNING] round done", err.getvalue())
        self.assertTrue(any(a["event"] == "log" for a in it.audit))

    def test_log_rules(self):
        self.assertEqual(kinds('log("x", level: "loud");'), ["TypeError"])
        src = """class P { confidential String name; }
var p = new P(name: "Ama");
log("saw " + p.name);"""
        self.assertIn("PHILeak", kinds(src))

    def test_http_against_local_server(self):
        seen = {}

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body = b'{"wbc": 18.2}' if self.path == "/lab" else b""
                self.send_response(200 if body else 404)
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                n = int(self.headers["Content-Length"])
                seen["body"] = self.rfile.read(n).decode()
                seen["type"] = self.headers["Content-Type"]
                seen["ward"] = self.headers.get("X-Ward")
                self.send_response(201)
                self.end_headers()
                self.wfile.write(b"ok")

            def log_message(self, *a):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        saved = {k: os.environ.pop(k) for k in ("http_proxy", "HTTP_PROXY") if k in os.environ}
        try:
            src = f"""echo http_get("{base}/lab");
echo http_post("{base}/orders", body: to_json({{"test": "CBC"}}), headers: {{"X-Ward": "PICU"}});
try {{ http_get("{base}/missing"); }} catch (DataError e) {{ echo "caught"; }}"""
            self.assertEqual(run(src), ['{"wbc": 18.2}', "ok", "caught"])
            self.assertEqual(json.loads(seen["body"]), {"test": "CBC"})
            self.assertEqual(seen["type"], "application/json")
            self.assertEqual(seen["ward"], "PICU")
        finally:
            os.environ.update(saved)
            srv.shutdown()

    def test_http_rules(self):
        src = """class P { confidential String name; }
var p = new P(name: "Ama");
http_post("https://x.example/api", body: p.name);"""
        self.assertIn("PHILeak", kinds(src))
        src = """class C { kg weight; }
agent A {
    function look(Deidentified<C> c): Text { return http_get("https://x.example") because "web"; }
    constraint ok(Text t) { require t != "" else "empty"; }
}"""
        self.assertIn("SafetyCage", kinds(src))
        self.assertEqual(run('try { http_get("ftp://x"); } catch (DataError e) { echo "no"; }'), ["no"])

    def test_hl7(self):
        src = f"""String msg = {HL7};
echo hl7_field(msg, "MSH-9.1"); echo hl7_field(msg, "MSH-10"); echo hl7_field(msg, "ZZZ-1") == "";
for (obx in hl7_segments(msg, "OBX")) {{ echo hl7_field(obx, "OBX-3.2") + "=" + hl7_field(obx, "OBX-5"); }}"""
        self.assertEqual(run(src), ["ORU", "MSG1", "true", "Body temperature=38.9", "Heart rate=150"])

    def test_hl7_patient_segments_are_phi(self):
        src = f"""String msg = {HL7};
echo hl7_field(msg, "PID-5.1");"""
        self.assertIn("PHILeak", kinds(src))
        self.assertEqual(kinds('echo hl7_field("x", "PID5");'), ["TypeError"])

    def test_hl7_escapes(self):
        from pulse import hl7
        msg = "MSH|^~\\&|A\rNTE|1||Temp 38\\S\\39 \\T\\ rising"
        self.assertEqual(hl7.field(msg, "NTE-3"), "Temp 38^39 & rising")

    def test_text_joining(self):
        src = """enum Triage { emergency, queue }
echo "Temp: " + 38.5 degC; echo "Febrile: " + true; echo "Level: " + Triage.emergency;
echo "Born " + date("2022-03-14"); echo 3 + " beds"; echo "Doses " + [1, 2];"""
        self.assertEqual(run(src), ["Temp: 38.5 degC", "Febrile: true", "Level: emergency",
                                    "Born 2022-03-14", "3 beds", "Doses [1, 2]"])

    def test_joining_keeps_phi(self):
        src = """class P { confidential String name; Number age; }
var p = new P(name: "Ama", age: 4);
echo "Age " + p.age;
echo "Name " + p.name;"""
        self.assertEqual(errors(src), [("PHILeak", 4)])

    def test_multiline_single_quotes_and_escapes(self):
        src = r"""echo 'line one
line two'.split("\n").length; echo "a\d" == 'a\d'; echo "{{x}}";"""
        self.assertEqual(run(src), ["2", "true", "{x}"])

    def test_example_runs(self):
        out = []
        run_source(example_src(), out=out.append, path=EXAMPLE)
        self.assertIn("Paeds screen, 16.4 kg: red flag", out)
        self.assertIn("Neonatal screen on the first child: red flag", out)
        self.assertIn("Seen: emergency (16.4 kg)", out)
        self.assertIn("  C reactive protein: 96 mg/L HIGH", out)
        self.assertIn("Mum called from [phone] at 08:10, child had 240 mg paracetamol.", out)

    def test_example_tests_pass(self):
        prog, syms, _ = compile_source(example_src(), EXAMPLE)
        results = list(Interpreter(syms, out=lambda s: None).run_tests(prog))
        self.assertEqual([err for _, err in results], [None, None])

    def test_doc_summary(self):
        from pulse.docgen import generate
        prog, syms, _ = compile_source(example_src(), EXAMPLE)
        md = generate(prog, syms, "sepsis_unit")
        self.assertIn("| Confidential (PHI) fields | 2 |", md)
        self.assertIn("- `Child.mrn`", md)
        self.assertIn("| weight | kg |  | 0.5 kg .. 150 kg |  |", md)
        self.assertIn("Paracetamol 15 mg/kg per dose", md)
        self.assertIn('requires `t == "red flag" or t == "routine"`', md)
        self.assertNotIn("### Alert", md)

    def test_doc_command_writes_file(self):
        import tempfile
        from pulse.__main__ import main
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "s.md")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["doc", EXAMPLE, "-o", out]), 0)
            with open(out, encoding="utf-8") as fh:
                self.assertTrue(fh.read().startswith("# sepsis_unit: clinical safety summary"))


if __name__ == "__main__":
    unittest.main()
