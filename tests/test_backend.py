"""v2.17, hospital backends: unsafe code fails `pulse check`, contracts answer 422, and every api
answer goes to a tamper-evident audit trail (`pulse serve --audit`, `pulse audit --verify`)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
EXAMPLE = os.path.join(ROOT, "examples", "backend", "med_orders.pulse")

from pulse import __main__ as cli  # noqa: E402
from pulse import service  # noqa: E402
from pulse.audit import AuditTrail, verify_trail  # noqa: E402


def pulse(*args):
    r = subprocess.run([sys.executable, "-m", "pulse", *args], cwd=ROOT, capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


class Temp(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="pulse-backend-")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)


class UnsafeCodeFailsCheck(Temp):
    with open(EXAMPLE, encoding="utf-8") as fh:
        SRC = fh.read()
    LABEL = '    return "{p.name} ({p.hospital_number}): gentamicin {dose}";'
    CASES = [
        ("a volume written in mg", "mL volume = 100 mL;", "mL volume = 100 mg;", "UnitError"),
        ("kg passed where mg/kg is meant", "gentamicin_dose(p.weight, p.creatinine_clearance)",
         "gentamicin_dose(p.weight / 1 kg * 1 mg/kg, p.creatinine_clearance)", "UnitError"),
        ("a name in a public reply", 'for "Doctor", "Nurse", "Pharmacist" satisfies R3 {', "satisfies R3 {", "PHILeak"),
        ("a name in an order", 'note: "check a level', 'note: "for {p.name}: check a level', "PHILeak"),
        ("a name in the log", LABEL, '    log("label for {p.name}");\n' + LABEL, "PHILeak"),
        ("a hospital number printed", LABEL, "    print(p.hospital_number);\n" + LABEL, "PHILeak"),
        ("a name sent to an AI model", LABEL, '    var a = consult("Check the label for {p.name}", expect: Text);\n' + LABEL, None),
    ]

    def test_the_example_is_verified_and_traced(self):
        self.assertEqual(pulse("check", EXAMPLE)[0], 0)
        code, out = pulse("trace", EXAMPLE)
        self.assertEqual(code, 0, out)
        from pulse.engine import find_engine
        if find_engine():                     # CI may not build the Rust engine
            self.assertIn("4 passed", pulse("test", "--engine", "rust", EXAMPLE)[1])

    def test_each_unsafe_change_is_refused_before_running(self):
        for what, old, new, kind in self.CASES:
            with self.subTest(what):
                self.assertIn(old, self.SRC)
                path = os.path.join(self.dir, "m.pulse")
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(self.SRC.replace(old, new, 1))
                code, out = pulse("check", path)
                self.assertNotEqual(code, 0, out)
                self.assertRegex(out, rf"\[{kind}\]" if kind else r"\[(PHILeak|SafetyCage)\]")


class AuditedApi(Temp):
    def server(self, trail_path):
        compiled = cli._compile(EXAMPLE)
        prog, syms, _, _ = compiled
        interp = service.make_interpreter(prog, syms, None, out=lambda s: None)
        interp.trail = AuditTrail(trail_path)
        staff = cli._staff(os.path.join(ROOT, "examples", "backend", "staff.csv"))
        return interp, staff

    def call(self, srv, name, args, user=None, pin=None):
        return service.handle(srv[0], srv[1], name, json.dumps(args).encode(), user, pin)

    def test_contracts_roles_and_the_trail(self):
        path = os.path.join(self.dir, "trail.jsonl")
        srv = self.server(path)
        code, body = self.call(srv, "gentamicin_dose", {"weight": "70 kg", "creatinine_clearance": "80 mL/min"})
        self.assertEqual((code, body["result"]), (200, {"value": 350, "unit": "mg"}))
        code, body = self.call(srv, "gentamicin_dose", {"weight": "20 kg", "creatinine_clearance": "80 mL/min"})
        self.assertEqual((code, body["error"]), (422, "ContractViolation"))
        self.assertIn("paediatric", body["message"])
        code, body = self.call(srv, "infusion_rate", {"volume": "1000 mL", "over": "0.5 h"})
        self.assertEqual((code, body["error"]), (422, "ContractViolation"))
        p = {"weight": "60 kg", "creatinine_clearance": "90 mL/min"}
        self.assertEqual(self.call(srv, "order_gentamicin", {"p": p, "over": "1 h"})[0], 401)
        self.assertEqual(self.call(srv, "order_gentamicin", {"p": p, "over": "1 h"}, "Akua Mensah", "1234")[0], 403)
        code, body = self.call(srv, "order_gentamicin", {"p": p, "over": "1 h"}, "Dr. Asante", "4321")
        self.assertEqual((code, body["result"]["dose"]), (200, {"value": 300, "unit": "mg"}))

        with open(path, encoding="utf-8") as fh:
            lines = [json.loads(x) for x in fh]
        results = [e for e in lines if e["event"] == "api_result"]
        self.assertEqual([e["status"] for e in results], [200, 422, 422, 401, 403, 200])
        self.assertTrue(any(e["event"] == "api_call" and e.get("user") == "Dr. Asante (Doctor)" for e in lines))
        self.assertEqual(results[1]["error"], "ContractViolation")
        self.assertTrue(verify_trail(path)[0])

        AuditTrail(path).append("note", {"text": "restarted"})          # a restart continues the chain
        self.assertTrue(verify_trail(path)[0])
        self.assertEqual(pulse("audit", "--verify", path)[0], 0)

    def test_any_change_to_the_trail_is_found(self):
        path = os.path.join(self.dir, "trail.jsonl")
        srv = self.server(path)
        for w in ("50 kg", "60 kg", "70 kg"):
            self.call(srv, "gentamicin_dose", {"weight": w, "creatinine_clearance": "80 mL/min"})
        with open(path, encoding="utf-8") as fh:
            good = fh.read().splitlines()
        i = next(n for n, x in enumerate(good) if '"status": 200' in x)
        edited = list(good)
        edited[i] = good[i].replace('"status": 200', '"status": 201')
        edits = {"edited": edited,
                 "deleted": good[:1] + good[2:], "moved": [good[1], good[0]] + good[2:]}
        for what, lines in edits.items():
            with self.subTest(what):
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write("\n".join(lines) + "\n")
                ok, _, _, msg = verify_trail(path)
                self.assertFalse(ok, what)
                code, out = pulse("audit", "--verify", path)
                self.assertEqual(code, 2)
                self.assertIn("ALTERED", out)
                with self.assertRaises(ValueError):           # a server won't append to an altered trail
                    AuditTrail(path)

    def test_refusals_never_copy_request_values(self):
        path = os.path.join(self.dir, "trail.jsonl")
        srv = self.server(path)
        code, body = self.call(srv, "gentamicin_dose", {"weight": "Ama Mensah", "creatinine_clearance": "80 mL/min"})
        self.assertEqual(code, 400)
        self.assertIn("Ama Mensah", body["message"])               # the caller is told
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        self.assertNotIn("Ama Mensah", text)                       # the trail is not
        self.assertIn('"error": "DataError"', text)
        self.assertIn('"event": "api_request"', text)

    def test_a_keyed_trail_needs_the_key(self):
        path = os.path.join(self.dir, "trail.jsonl")
        os.environ["PULSE_AUDIT_KEY"] = "test-only-key"
        try:
            srv = self.server(path)
            self.call(srv, "gentamicin_dose", {"weight": "70 kg", "creatinine_clearance": "80 mL/min"})
            self.assertTrue(verify_trail(path)[0])
            with open(path, encoding="utf-8") as fh:
                lines = [json.loads(x) for x in fh]
            # rewrite an entry and recompute the plain SHA-256 chain: no longer enough
            import hashlib
            from pulse.audit import _chain
            lines[0]["user"] = "someone else"
            prev = "0" * 64
            for e in lines:
                e["prev"] = prev
                body = {k: v for k, v in e.items() if k != "hash"}
                e["hash"] = hashlib.sha256((prev + json.dumps(body, sort_keys=True, ensure_ascii=False)).encode()).hexdigest()
                prev = e["hash"]
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("".join(json.dumps(e, sort_keys=True) + "\n" for e in lines))
            self.assertFalse(verify_trail(path)[0])
            self.assertNotEqual(_chain("0" * 64, lines[0]), lines[0]["hash"])
        finally:
            del os.environ["PULSE_AUDIT_KEY"]
        self.assertIn("set PULSE_AUDIT_KEY", verify_trail(path)[3])


if __name__ == "__main__":
    unittest.main()
