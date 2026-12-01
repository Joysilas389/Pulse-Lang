import os
import subprocess
import sys
import tempfile
import unittest


class TestC99BuildTarget(unittest.TestCase):
    def test_infusion_pump_c99_emission_and_no_malloc(self):
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        pulse_file = os.path.join(repo_root, "examples", "engineering", "infusion_pump.pulse")
        with tempfile.TemporaryDirectory() as tmpdir:
            out_c = os.path.join(tmpdir, "infusion_pump.c")
            proc = subprocess.run(
                [sys.executable, "-m", "pulse", "build", pulse_file, "--target", "c", "-o", out_c],
                cwd=repo_root,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            self.assertTrue(os.path.isfile(out_c))
            with open(out_c, encoding="utf-8") as fh:
                c_src = fh.read()
        self.assertIn("typedef struct {", c_src)
        self.assertIn("PULSE_HISTORY_CAP", c_src)
        self.assertIn("Pump_init", c_src)
        self.assertIn("Pump_start", c_src)
        for forbidden in ("malloc", "calloc", "realloc", "free"):
            self.assertNotIn(forbidden, c_src)


if __name__ == "__main__":
    unittest.main()
