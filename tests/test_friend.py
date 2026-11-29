"""v2.13: the coding friend (pulse/friend.py): plain-language help for every error, fixes that
are applied only when certain, `pulse explain FILE [--fix]`, and its place in Argon."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pulse import compile_source, friend  # noqa: E402
from pulse.errors import CompileErrors  # noqa: E402


def compiles(src):
    try:
        compile_source(src, "t.pulse")
        return True
    except CompileErrors:
        return False


# (broken program, the fix title it must offer)
FIXABLE = {
    "keyword as a name": ('function Text label(String type) {\n    return "Type: " + type;\n}\necho label("x");\n',
                          "Rename 'type' to 'kind' (2 places)"),
    "bare number": ("var d = 500 mg;\nif (d > 4000) { echo 1; }\n", "Write 4000 mg"),
    "missing )": ("echo (2 kg + 1 kg;\n", "Add the missing )"),
    "missing }": ("function mg f(kg w) {\n    return w * 1 mg/kg;\n", "Add the missing } at the end"),
    "typo": ("var dose = 5 mg;\necho dosee;\n", "Change 'dosee' to 'dose'"),
    "unit spelling": ("echo 5 seconds;\n", "Change 'seconds' to 's'"),
    "= in a condition": ("var x = 5;\nif (x = 5) { echo x; }\n", "Change = to =="),
    "constant changed": ("const X = 5;\nX = 6;\n", "Make X changeable (var instead of const)"),
    "number in quotes": ('Number n = "40";\n', "Use the number 40 without quotes"),
}

EXPLAIN_ONLY = {
    "units of different kinds": ("echo 2 kg + 3 mL;\n", "kg is a mass (weight); mL is a volume"),
    "patient data printed": ('class P { confidential String name; }\nvar p = new P(name: "A");\necho p.name;\n',
                             "confidential patient data"),
    "missing argument": ("function mg f(kg w) { return w * 1 mg/kg; }\necho f();\n", "needs a value for 'w'"),
    "gap in a match": ('function Text f(kg w) { return match w { < 2 kg -> "a"\n > 3 kg -> "b" }; }\n',
                       "would get no answer"),
}


class Explain(unittest.TestCase):
    def test_fixes_make_the_program_compile(self):
        for name, (src, title) in FIXABLE.items():
            with self.subTest(name):
                self.assertFalse(compiles(src))
                items = friend.explain_all(src, "t.pulse")
                self.assertTrue(items)
                h = items[0]
                for key in ("title", "what", "why", "expected"):
                    self.assertTrue(h[key], key)
                titles = [f["title"] for f in h["fixes"]]
                self.assertIn(title, titles)
                fixed = friend.apply(src, next(f for f in h["fixes"] if f["title"] == title))
                self.assertTrue(compiles(fixed), fixed)

    def test_explains_without_guessing_a_fix(self):
        for name, (src, words) in EXPLAIN_ONLY.items():
            with self.subTest(name):
                h = friend.explain_all(src, "t.pulse")[0]
                self.assertIn(words, h["what"])
                self.assertEqual(h["fixes"], [])
                self.assertTrue(h["why"])

    def test_every_error_kind_has_plain_words(self):
        from pulse.__main__ import EXPLAIN
        for kind in ("SyntaxError", "NameError", "TypeError", "UnitError", "PHILeak", "MissingCase",
                     "ContractViolation", "TransitionError", "ConstError"):
            self.assertIn(kind, friend.KINDS)
            self.assertIn(kind, EXPLAIN)

    def test_runtime_index_error(self):
        h = friend.explain("var d = [1, 2];\necho d[5];\n", "IndexError",
                           "index 5 out of range for list of length 2", 2, 6)
        self.assertIn("positions 0 to 1", h["what"])

    def test_clean_program_has_nothing_to_say(self):
        self.assertEqual(friend.explain_all("echo 2 kg + 500 g;\n"), [])


class ParserMessage(unittest.TestCase):
    def test_keyword_as_parameter_name(self):
        with self.assertRaises(CompileErrors) as cm:
            compile_source("function Text f(String type) { return type; }\n", "t.pulse")
        d = cm.exception.diags[0]
        self.assertIn("'type' is one of Pulse's own words", d.message)
        self.assertEqual(d.col, 24)
        self.assertIn("'kind'", d.hint)


class Cli(unittest.TestCase):
    def run_pulse(self, *args):
        env = dict(os.environ, PYTHONPATH=ROOT, PYTHONIOENCODING="utf-8")
        return subprocess.run([sys.executable, "-m", "pulse", *args], capture_output=True, text=True, env=env, timeout=60)

    def test_explain_and_fix_a_file(self):
        d = tempfile.mkdtemp(prefix="pulse-friend-")
        path = os.path.join(d, "b.pulse")
        broken = ('function Text label(String type) {\n    return "Type: " + type;\n}\n'
                  'var dose = 500 mg;\nif (dose > 4000) {\n    echo dosee;\n}\necho 5 seconds;\n')
        with open(path, "w", encoding="utf-8") as f:
            f.write(broken)
        r = self.run_pulse("explain", path)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("What happened:", r.stdout)
        self.assertIn("Why Pulse stops it:", r.stdout)
        r = self.run_pulse("explain", path, "--fix")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        for line in ("Rename 'type' to 'kind'", "Write 4000 mg", "Change 'dosee' to 'dose'", "Change 'seconds' to 's'"):
            self.assertIn(line, r.stdout)
        with open(path, encoding="utf-8") as f:
            fixed = f.read()
        self.assertTrue(compiles(fixed), fixed)
        with open(path + ".bak", encoding="utf-8") as f:
            self.assertEqual(f.read(), broken)

    def test_explain_kind_still_works(self):
        r = self.run_pulse("explain", "UnitError")
        self.assertEqual(r.returncode, 0)
        self.assertIn("UnitError", r.stdout)


class Argon(unittest.TestCase):
    def test_route(self):
        from pulse.argon import webapp
        d = tempfile.mkdtemp(prefix="pulse-friend-web-")
        webapp.start(os.path.join(d, "Pulse Projects"))
        src = "echo 5 seconds;\n"
        r = json.loads(webapp.handle("POST", "friend/explain", "{}", json.dumps(
            {"path": "a.pulse", "content": src, "kind": "NameError", "message": "'seconds' is not defined",
             "line": 1, "col": 8, "hint": "did you mean 'records'?"})))
        self.assertEqual(r["status"], 200)
        self.assertEqual(r["data"]["fixes"][0]["title"], "Change 'seconds' to 's'")
        r = json.loads(webapp.handle("POST", "friend/all", "{}", json.dumps({"path": "a.pulse", "content": src})))
        self.assertEqual(len(r["data"]["problems"]), 1)

    def test_page_loads_the_friend(self):
        static = os.path.join(ROOT, "pulse", "argon", "static")
        with open(os.path.join(static, "index.html"), encoding="utf-8") as f:
            self.assertIn('<script src="friend.js"></script>', f.read())
        with open(os.path.join(static, "friend.js"), encoding="utf-8") as f:
            js = f.read()
        for needle in ("friend/explain", "Why Pulse stops this", "Fix it for me", "window.FRIEND"):
            self.assertIn(needle, js)
        with open(os.path.join(ROOT, "web", "sw.js"), encoding="utf-8") as f:
            self.assertIn('"friend.js"', f.read())


if __name__ == "__main__":
    unittest.main()
