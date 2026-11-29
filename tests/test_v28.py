"""v2.8: Bootstrap 5 pages for `pulse app` and `pulse serve`, and Argon's Preview showing them.

Bootstrap is kept inside Pulse (no internet needed), pages have a strict Content-Security-Policy
(no inline scripts or styles), `pulse serve` gives a browser a page to try every api function while
programs still get JSON, and the Preview picks up staff.csv next to the file."""
import hashlib
import base64
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pulse import web  # noqa: E402
from pulse.argon.preview import Preview, walk_app  # noqa: E402

BOOTSTRAP_SHA512 = "20cU0rcfw8WdxtVbmfU+xT2EjvVTw9Ror/h1Qvd7DXCujRg8OO9mdBCsmTHdJFf3BuadmBNJtgIuUXsBqSkk/w=="

APP = """class Child {
    confidential String name = "";
    kg weight;
    int age;
}
let c = form(Child)
let route = choose("Route?", ["oral", "rectal"])
print("Dose: {c.weight * 15 mg/kg} {route}")
"""
API = """api function max_daily(kg weight): mg {
    return weight * 60 mg/kg;
}
"""
STAFF_API = """class Child {
    int age;
    kg weight;
}
api function admit(Child c): Text for "Nurse" {
    return "ok";
}
"""


def raw(port, path, accept=None):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers={"Accept": accept} if accept else {})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def no_inline(test, html):
    """The CSP forbids inline code and styles, so pages must not contain any."""
    test.assertNotRegex(html, r"<script(?![^>]*\bsrc=)[^>]*>")
    test.assertNotIn("<style", html)
    test.assertNotRegex(html, r"\sstyle=")
    test.assertNotRegex(html, r"\son[a-z]+=")


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="pulse-v28-")
        self.pv = None

    def tearDown(self):
        if self.pv:
            self.pv.stop()
        shutil.rmtree(self.dir, ignore_errors=True)

    def start(self, name, src, mode, staff=None):
        with open(os.path.join(self.dir, name), "w", encoding="utf-8") as f:
            f.write(src)
        if staff:
            with open(os.path.join(self.dir, "staff.csv"), "w", encoding="utf-8") as f:
                f.write(staff)
        env = dict(os.environ)
        env["PYTHONPATH"] = ROOT + os.pathsep + env.get("PYTHONPATH", "")
        self.pv = Preview(self.dir, name, mode, env, timeout=90)
        return self.pv


class TestBootstrapFiles(unittest.TestCase):
    def test_vendored_bootstrap_is_the_real_release(self):
        css = os.path.join(web.STATIC, "bootstrap", "bootstrap.min.css")
        js = os.path.join(web.STATIC, "bootstrap", "bootstrap.bundle.min.js")
        with open(css, "rb") as f:
            head = f.read(200).decode()
        self.assertIn("Bootstrap  v5.3.9", head)
        self.assertTrue(os.path.getsize(js) > 50000)
        self.assertTrue(os.path.isfile(os.path.join(web.STATIC, "bootstrap", "LICENSE")))
        with open(os.path.join(web.STATIC, "bootstrap", "README.txt"), encoding="utf-8") as f:
            self.assertIn(BOOTSTRAP_SHA512, f.read())

    def test_static_file_only_serves_known_files(self):
        data, ctype = web.static_file("/static/bootstrap.min.css")
        self.assertTrue(ctype.startswith("text/css"))
        self.assertGreater(len(data), 100000)
        self.assertTrue(web.static_file("/static/pulse-api.js")[1].startswith("text/javascript"))
        for bad in ("/static/../app.py", "/static/bootstrap/LICENSE", "/static/", "/etc/passwd", "/"):
            self.assertIsNone(web.static_file(bad), bad)

    def test_package_ships_the_static_files(self):
        with open(os.path.join(ROOT, "pyproject.toml"), encoding="utf-8") as f:
            text = f.read()
        self.assertIn('"static/bootstrap/*"', text)
        self.assertIn('"static/*.css"', text)
        self.assertIn('"static/*.js"', text)

    def test_head_escapes_and_links_local_bootstrap(self):
        html = ("".join(web.head("<b>x</b>.pulse", "Pulse app")) + web.foot()).replace("'", '"')
        self.assertIn("&lt;b&gt;x&lt;/b&gt;.pulse", html)
        self.assertIn('href="/static/bootstrap.min.css"', html)
        self.assertIn('src="/static/bootstrap.bundle.min.js"', html)
        self.assertNotIn("cdn", html.lower())
        self.assertIn('name="viewport"', html)
        no_inline(self, html)


class TestAppPages(Base):
    def test_app_pages_use_bootstrap_with_a_strict_policy(self):
        pv = self.start("ward.pulse", APP, "app")
        code, headers, body = raw(pv.port, "/")
        html = body.decode()
        self.assertEqual(code, 200)
        self.assertIn("script-src 'self'", headers["Content-Security-Policy"])
        self.assertEqual(headers.get("X-Content-Type-Options"), "nosniff")
        for cls in ("navbar", "card", "form-control", "input-group-text", "btn btn-primary"):
            self.assertIn(cls, html)
        self.assertIn(">kg<", html)                 # the unit sits beside the box
        self.assertIn("private", html)               # confidential fields are marked
        no_inline(self, html)
        code, headers, body = raw(pv.port, "/static/bootstrap.min.css")
        self.assertEqual(code, 200)
        self.assertTrue(headers["Content-Type"].startswith("text/css"))
        with open(os.path.join(web.STATIC, "bootstrap", "bootstrap.min.css"), "rb") as f:
            self.assertEqual(body, f.read())

    def test_walking_the_app_still_works(self):
        pv = self.start("ward.pulse", APP, "app")
        text = walk_app(pv, [{"name": "Ama", "weight": 16, "age": 4}, "oral"])
        self.assertIn("Dose: 240 mg oral", text)
        code, _, body = raw(pv.port, "/")
        no_inline(self, body.decode())


class TestServeExplorer(Base):
    def test_browser_gets_the_explorer_programs_get_json(self):
        pv = self.start("api.pulse", API, "api")
        code, headers, body = raw(pv.port, "/", accept="text/html,application/xhtml+xml,*/*;q=0.8")
        html = body.decode().replace("'", '"')
        self.assertEqual(code, 200)
        self.assertTrue(headers["Content-Type"].startswith("text/html"))
        self.assertIn("Content-Security-Policy", headers)
        self.assertIn("api.pulse", html)
        self.assertIn('src="/static/pulse-api.js"', html)
        self.assertIn('id="functions"', html)
        no_inline(self, html)
        code, headers, body = raw(pv.port, "/")
        self.assertTrue(headers["Content-Type"].startswith("application/json"))
        self.assertEqual(json.loads(body)["pulse_api"][0]["name"], "max_daily")
        code, headers, body = raw(pv.port, "/api", accept="text/html")
        self.assertEqual(json.loads(body)["pulse_api"][0]["url"], "/api/max_daily")
        code, headers, body = raw(pv.port, "/static/pulse-api.js")
        self.assertEqual(code, 200)
        self.assertIn("Call ", body.decode())

    def test_preview_uses_staff_csv_next_to_the_file(self):
        pv = self.start("api.pulse", STAFF_API, "api", staff="name,role,pin\nAkua Mensah,Nurse,1234\n")
        child = {"age": 4, "weight": 16}
        code, text = pv.call("admit", {"c": child}, "", "")
        self.assertEqual(code, 401)
        code, text = pv.call("admit", {"c": child}, "Akua Mensah", "1234")
        self.assertEqual(code, 200, text)
        self.assertEqual(json.loads(text)["result"], "ok")


class TestArgonPreviewPanel(unittest.TestCase):
    def test_preview_panel_shows_the_served_page(self):
        with open(os.path.join(ROOT, "pulse", "argon", "static", "ai.js"), encoding="utf-8") as f:
            js = f.read()
        self.assertIn('$("#pv-frame").src = page(st)', js)
        self.assertNotIn("renderApi", js)
        self.assertRegex(js, re.escape('st.url.replace(/\\/api$/, "/")'))


class TestAuditFixes(unittest.TestCase):
    """v2.8.1: from an outside review."""

    def read(self, *parts):
        with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
            return f.read()

    def test_ci_fails_when_rust_cannot_run_a_program(self):
        self.assertIn("engine_check.py -v --strict", self.read(".github", "workflows", "tests.yml"))
        self.assertIn('strict and stats["fallback"]', self.read("tools", "engine_check.py"))

    def test_no_extension_binary_in_git(self):
        import subprocess
        if not os.path.isdir(os.path.join(ROOT, ".git")):
            self.skipTest("not a git checkout")
        tracked = subprocess.run(["git", "ls-files", "*.vsix"], cwd=ROOT, capture_output=True, text=True).stdout
        self.assertEqual(tracked.strip(), "")
        self.assertIn("*.vsix", self.read(".gitignore").split())
        rel = self.read(".github", "workflows", "release.yml")
        self.assertIn("python tools/build_vsix.py", rel)
        self.assertIn("SHA256SUMS", rel)

    def test_parity_matrix_documented(self):
        self.assertIn("## Parity matrix", self.read("docs", "ENGINE.md"))


class TestCheckerParts(unittest.TestCase):
    """v2.8.2: the checker is a package of parts with the same public names."""

    def test_same_names_and_every_rule_present(self):
        import pulse.checker as C
        for name in ("Checker", "check", "Symbols", "ClassInfo", "MethodInfo", "AgentInfo", "BUILTINS",
                     "METHOD_ALIASES", "KNOWN_MODULES", "STDLIB_FUNCS", "DEPT_FUNCS", "ALERT_FUNCS", "ALERT_LEVELS"):
            self.assertTrue(hasattr(C, name), name)
        parts = ("core", "declarations", "type_rules", "unit_rules", "privacy", "contracts", "match_rules",
                 "statements", "expressions", "calls")
        seen = {}
        for p in parts:
            mod = __import__(f"pulse.checker.{p}", fromlist=["x"])
            mixin = next(v for k, v in vars(mod).items() if k.endswith("Rules") and isinstance(v, type)
                         and v.__module__ == mod.__name__)
            self.assertIn(mixin, C.Checker.__mro__)
            for m in vars(mixin):
                if callable(vars(mixin)[m]) and not m.startswith("__"):
                    self.assertNotIn(m, seen, f"{m} is in both {seen.get(m)} and {p}")
                    seen[m] = p
        self.assertGreater(len(seen), 100)
        self.assertEqual(seen["check_bands"], "match_rules")
        self.assertEqual(seen["declassify"], "privacy")

    def test_checker_still_rejects_unsafe_programs(self):
        from pulse import compile_source
        from pulse.errors import CompileErrors
        for src, kind in (("let x = 5 mg + 2 mL;\n", "UnitError"),):
            with self.assertRaises(CompileErrors) as cm:
                compile_source(src, "t.pulse")
            self.assertIn(kind, str([d.kind for d in cm.exception.diags]))


if __name__ == "__main__":
    unittest.main()
