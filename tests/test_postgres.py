"""PostgreSQL records (v1.8).

The checks on addresses and passwords always run. The tests against a real server run only
when PULSE_TEST_PG_URL names a throwaway database, e.g.
    PULSE_TEST_PG_URL=postgres://pulse@127.0.0.1:5433/pulse_test PULSE_DB_PASSWORD=... pytest tests
They DROP the pulse_* tables in that database first, so never point it at real records.
"""
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pulse import CompileErrors, compile_source, run_source  # noqa: E402
from pulse.store import PgStore, StoreError, open_store, parse_pg_url, safe_url, Store  # noqa: E402

PG_URL = os.environ.get("PULSE_TEST_PG_URL")
try:
    import pg8000  # noqa: F401
    HAVE_PG8000 = True
except ImportError:
    HAVE_PG8000 = False


def kinds(src):
    try:
        compile_source(src)
    except CompileErrors as ce:
        return [d.kind for d in ce.diags if d.severity == "error"]
    return []


class Addresses(unittest.TestCase):
    def test_password_in_code_is_refused(self):
        self.assertEqual(kinds('records("postgres://pulse:secret@db.example/ward");'), ["SecretInCode"])
        self.assertEqual(kinds('http_get("https://admin:pw@lab.example/api");'), ["SecretInCode"])
        with self.assertRaises(StoreError):
            parse_pg_url("postgres://pulse:secret@db.example/ward")

    def test_remote_needs_tls(self):
        self.assertEqual(parse_pg_url("postgres://pulse@db.example/ward")["sslmode"], "verify-full")
        self.assertEqual(kinds('records("postgres://pulse@db.example/ward?sslmode=disable");'), ["DataError"])
        self.assertEqual(kinds('records("postgres://pulse@db.example/ward?sslmode=prefer");'), ["DataError"])
        self.assertEqual(parse_pg_url("postgres://pulse@db.example/ward?sslmode=require")["sslmode"], "require")

    def test_local_prefers_tls_and_may_disable(self):
        self.assertEqual(parse_pg_url("postgres://pulse@localhost/ward")["sslmode"], "prefer")
        self.assertEqual(parse_pg_url("postgresql://pulse@127.0.0.1:5433/ward?sslmode=disable")["port"], 5433)

    def test_needs_user_and_database(self):
        self.assertEqual(kinds('records("postgres://db.example/ward");'), ["DataError"])
        self.assertEqual(kinds('records("postgres://pulse@db.example");'), ["DataError"])
        self.assertEqual(kinds('records("postgres://pulse@db.example/ward?sslmode=maybe");'), ["DataError"])

    def test_safe_url_hides_query(self):
        self.assertEqual(safe_url("postgres://pulse@db.example:5432/ward?sslmode=require"),
                         "postgres://pulse@db.example:5432/ward")

    def test_open_store_picks_backend(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            st = open_store(os.path.join(d, "w.db"))
            self.assertIs(type(st), Store)
            st.rollback()

    def test_unreachable_server_is_a_data_error(self):
        if not HAVE_PG8000:
            self.skipTest("pg8000 not installed")
        out = []
        src = 'try { records("postgres://pulse@127.0.0.1:1/ward"); } catch (DataError e) { echo "caught"; }'
        run_source(src, out=out.append)
        self.assertEqual(out, ["caught"])


@unittest.skipUnless(PG_URL and HAVE_PG8000, "set PULSE_TEST_PG_URL to a throwaway database to run")
class RealServer(unittest.TestCase):
    KEY = "pulse test passphrase"

    def setUp(self):
        os.environ["PULSE_DB_KEY"] = self.KEY
        import pg8000.dbapi as pg
        cfg = parse_pg_url(PG_URL)
        conn = pg.connect(user=cfg["user"], host=cfg["host"], port=cfg["port"], database=cfg["database"],
                          password=os.environ.get("PULSE_DB_PASSWORD"))
        cur = conn.cursor()
        for t in ("records", "versions", "doses", "audit", "counters", "meta"):
            cur.execute(f"DROP TABLE IF EXISTS pulse_{t}")
        conn.commit()
        conn.close()

    def program(self, body):
        return f'import ehr;\nrecords("{PG_URL}", encrypted: true);\n{body}'

    def run_pulse(self, body):
        out = []
        run_source(self.program(body), out=out.append)
        return out

    def test_save_find_versions_audit(self):
        body = """Patient p = new Patient(name: "Ama Owusu", mrn: "KBTH-001234", born: date("2022-03-14"), sex: Sex.female);
save(p);
echo id_of(p); echo find(Patient).length; echo versions_of(p).length; echo verify_audit();"""
        self.assertEqual(self.run_pulse(body), ["Patient/1", "1", "1", "true"])
        self.assertEqual(self.run_pulse("echo find(Patient).length; echo verify_audit();"), ["1", "true"])

    def test_contents_are_encrypted(self):
        self.run_pulse('save(new Patient(name: "Ama Owusu", mrn: "KBTH-001234", born: date("2022-03-14"), sex: Sex.female));')
        st = PgStore(PG_URL, self.KEY)
        raw = [r[0] for r in st._x("SELECT data FROM records").fetchall()]
        raw += [r[0] for r in st._x("SELECT data FROM versions").fetchall()]
        st.rollback()
        self.assertTrue(raw and all(r.startswith("enc1:") for r in raw))
        self.assertFalse(any("Ama" in r or "KBTH-001234" in r for r in raw))

    def test_wrong_key_refused(self):
        self.run_pulse('save(new Patient(name: "A", mrn: "KBTH-000001", born: date("2022-03-14"), sex: Sex.female));')
        with self.assertRaises(StoreError):
            PgStore(PG_URL, "another phrase")

    def test_failed_run_keeps_nothing(self):
        from pulse.errors import PulseError
        with self.assertRaises(PulseError):
            self.run_pulse('save(new Patient(name: "G", mrn: "KBTH-000009", born: date("2022-03-14"), sex: Sex.male));\nthrow "stop";')
        self.assertEqual(self.run_pulse("echo find(Patient).length;"), ["0"])

    def test_many_computers_at_once(self):
        path = os.path.join(os.path.dirname(__file__), "_pg_concurrent.pulse")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(self.program("""for (int i = 0; i < 4; i++) {
    save(new Patient(name: "Child " + i, mrn: "KBTH-00000" + i, born: date("2022-03-14"), sex: Sex.female));
}"""))
        try:
            env = dict(os.environ, PYTHONPATH=ROOT)
            procs = [subprocess.Popen([sys.executable, "-m", "pulse", "run", path], env=env,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE) for _ in range(6)]
            for p in procs:
                _, err = p.communicate(timeout=120)
                self.assertEqual(p.returncode, 0, err.decode())
        finally:
            os.remove(path)
        self.assertEqual(self.run_pulse("echo find(Patient).length; echo verify_audit();"), ["24", "true"])
        st = PgStore(PG_URL, self.KEY)
        ids = [r[0] for r in st._x("SELECT id FROM records").fetchall()]
        st.rollback()
        self.assertEqual(len(set(ids)), 24)


if __name__ == "__main__":
    unittest.main()
