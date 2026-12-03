"""v2.19 device firmware: `safe` / `watchdog` machines, fixed-width limited fields, and .h + .c
output. The same scenario runs on the Python interpreter, the Rust engine and the compiled C99
binary (gcc and clang, -std=c99 -pedantic -Wall -Wextra -Werror) and must print the same lines."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MONITOR = os.path.join(ROOT, "examples", "engineering", "patient_monitor.pulse")
STRICT = ["-std=c99", "-pedantic", "-Wall", "-Wextra", "-Werror"]
COMPILERS = [c for c in ("gcc", "clang") if shutil.which(c)]
RUST = os.path.join(ROOT, "engine", "target", "release", "pulse-engine")

with open(MONITOR, encoding="utf-8") as fh:
    MACHINE = "machine Monitor {" + fh.read().split("// One sample from the sensor loop")[0].split("satisfies R1, R2 {", 1)[1]

# The scenario, once in Pulse and once in C. Each step prints the state (and status in C is
# mapped to the same words Pulse uses), so the outputs must match line for line.
SCENARIO = MACHINE + r'''
var m = new Monitor();
function void show(Monitor m, Text what) { echo "{what}: {m.state} left={m.watchdog_left.to(ms)} reason={m.fault_reason}"; }
function void try_borderline(Monitor m, int hr, int sat) {
    try { m.borderline(hr, sat); show(m, "borderline"); } catch (e) { show(m, "refused"); }
}
m.connect(); show(m, "connect");
m.reading(72, 98); show(m, "reading");
try_borderline(m, 125, 93);
m.tick(1500 ms); show(m, "tick");
m.feed(); show(m, "feed");
m.tick(1999 ms); show(m, "tick");
try_borderline(m, 250, 90);
m.tick(1 ms); show(m, "tick");
m.tick(1 ms); show(m, "tick");
m.feed(); show(m, "feed");
try { m.power_off(); } catch (e) { show(m, "refused"); }
echo "history: " + m.history;
echo "warnings: {m.warnings}, heart rate: {m.heart_rate}";
'''

C_MAIN = r'''
#include <stdio.h>
#include "monitor.h"

static const char *NAMES[] = {"starting", "watching", "warning", "alarm", "off"};
static Monitor_t m;

static void show(const char *what) {
    printf("%s: %s left=%lu ms reason=%s\n", what, NAMES[m.state], (unsigned long)m.watchdog_left_ms, m.fault_reason);
}

/* the host's side of the 'on enter' blocks: the same alerts Pulse raises */
static void on_warning(const struct Monitor_s *machine, void *ctx) {
    (void)machine; (void)ctx;
    printf("ALERT [info] Check patient: vitals borderline\n");
}

static void on_alarm(const struct Monitor_s *machine, void *ctx) {
    (void)ctx;
    printf("ALERT [urgent] PATIENT ALARM: %s\n", machine->fault_reason);
}

static void try_borderline(int64_t hr, int64_t sat) {
    show(Monitor_borderline(&m, hr, sat) == PULSE_OK ? "borderline" : "refused");
}

int main(void) {
    size_t i;
    Monitor_hooks_t hooks;
    hooks.on_enter_warning = on_warning;
    hooks.on_enter_alarm = on_alarm;
    Monitor_init(&m);
    Monitor_set_hooks(&m, &hooks, NULL);
    Monitor_connect(&m); show("connect");
    Monitor_reading(&m, 72, 98); show("reading");
    try_borderline(125, 93);
    Monitor_tick(&m, 1500U); show("tick");
    Monitor_feed(&m); show("feed");
    Monitor_tick(&m, 1999U); show("tick");
    try_borderline(250, 90);
    Monitor_tick(&m, 1U); show("tick");
    Monitor_tick(&m, 1U); show("tick");
    Monitor_feed(&m); show("feed");
    if (Monitor_power_off(&m) != PULSE_OK) { show("refused"); }
    printf("history: [");
    for (i = 0U; i < m.history_len; ++i) {
        printf("%s%s", i ? ", " : "", NAMES[Monitor_history_at(&m, i)]);
    }
    printf("]\nwarnings: %u, heart rate: %u\n", (unsigned)m.warnings, (unsigned)m.heart_rate);
    return 0;
}
'''

LIMITED = '''
machine Counter {
    states counting, tripped, done;
    final done;
    safe tripped;
    int count limit 0..2 = 0;
    event inc: counting -> counting { this.count = this.count + 1; }
    event finish: counting -> done;
}
var c = new Counter();
c.inc(); c.inc(); c.inc();
'''

LIMITED_MAIN = r'''
#include <stdio.h>
#include "counter.h"
int main(void) {
    Counter_t c;
    Counter_init(&c);
    pulse_status_t a = Counter_inc(&c), b = Counter_inc(&c), d = Counter_inc(&c);
    printf("%d %d %d %d %d ", (int)a, (int)b, (int)d, (int)c.count, (int)(c.state == COUNTER_STATE_TRIPPED));
    printf("%d %s\n", (int)(sizeof c.count), c.fault_reason);
    return Counter_inc(&c) == PULSE_ERR_FINAL_STATE ? 0 : 1;
}
'''


def pulse(*args, cwd=None):
    env = dict(os.environ, PULSE_REGISTRY=tempfile.mkdtemp())
    return subprocess.run([sys.executable, "-m", "pulse", *args], cwd=cwd or ROOT, env=env,
                          capture_output=True, text=True, timeout=120)


def normalise(text):
    return text.replace(" ms reason", " reason").replace("left=", "left=").strip().splitlines()


class Firmware(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def write(self, name, text):
        path = os.path.join(self.dir, name)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    def build(self, src, stem):
        r = pulse("build", "--target", "c", src, "-o", os.path.join(self.dir, stem + ".c"))
        self.assertEqual(r.returncode, 0, r.stderr)
        return os.path.join(self.dir, stem + ".c")

    def compile_run(self, cc, c_file, main_text):
        main = self.write("main.c", main_text)
        exe = os.path.join(self.dir, "a.out")
        r = subprocess.run([cc, *STRICT, "-I", self.dir, main, c_file, "-o", exe], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return subprocess.run([exe], capture_output=True, text=True, timeout=30)

    def test_example_runs_and_tests_pass(self):
        r = pulse("test", MONITOR)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("3 passed", r.stdout)

    def test_header_and_source(self):
        c_file = self.build(MONITOR, "monitor")
        with open(c_file[:-2] + ".h", encoding="utf-8") as fh:
            h = fh.read()
        with open(c_file, encoding="utf-8") as fh:
            c = fh.read()
        self.assertIn("#ifndef PULSE_MONITOR_H", h)
        self.assertIn("pulse_status_t Monitor_tick(Monitor_t *self, uint32_t elapsed_ms);", h)
        self.assertIn("pulse_status_t Monitor_fault(Monitor_t *self, const char *reason);", h)
        self.assertIn("uint16_t heart_rate;", h)
        self.assertIn("uint8_t spo2;", h)
        self.assertNotIn("Alert_t", h)
        self.assertIn('#include "monitor.h"', c)
        self.assertNotIn("typedef", c)
        for banned in ("malloc", "calloc", "realloc", "free(", "printf"):
            self.assertNotIn(banned, h + c)

    def test_python_rust_and_c_agree(self):
        src = self.write("scenario.pulse", SCENARIO)
        py = pulse("run", src)
        self.assertEqual(py.returncode, 0, py.stdout + py.stderr)
        want = normalise(py.stdout)
        self.assertIn("tick: alarm left=0 reason=watchdog timeout", want)
        self.assertEqual(want[-2], "history: [starting, watching, watching, warning, alarm]")
        if os.path.exists(RUST):
            rs = pulse("run", "--engine", "rust", src)
            self.assertEqual(rs.returncode, 0, rs.stderr)
            self.assertEqual(normalise(rs.stdout), want)
        if not COMPILERS:
            self.skipTest("no C compiler")
        c_file = self.build(src, "monitor")
        for cc in COMPILERS:
            with self.subTest(cc=cc):
                out = self.compile_run(cc, c_file, C_MAIN)
                self.assertEqual(out.returncode, 0, out.stderr)
                self.assertEqual(normalise(out.stdout), want)

    def test_out_of_limit_latches_safe_state_in_c(self):
        src = self.write("counter.pulse", LIMITED)
        r = pulse("run", src)           # Pulse stops: there is a person to tell
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("PhysiologicalLimit", r.stdout + r.stderr)
        if not COMPILERS:
            self.skipTest("no C compiler")
        c_file = self.build(src, "counter")
        for cc in COMPILERS:
            with self.subTest(cc=cc):
                out = self.compile_run(cc, c_file, LIMITED_MAIN)
                self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
                self.assertEqual(out.stdout.strip(), "0 0 5 2 1 1 Counter.count out of its limit 0..2")

    def test_bad_default_and_nan(self):
        src = self.write("bad.pulse", LIMITED.replace("limit 0..2 = 0", "limit 0..2 = 3").split("var c")[0])
        r = pulse("build", "--target", "c", src)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("starts at 3, outside its limit 0..2", r.stderr)
        c = pulse("build", "--target", "c", MONITOR).stdout
        self.assertIn("if (!(value_ >= 0 && value_ <= 300))", c)     # NaN is out of range too

    def test_checker_errors(self):
        cases = {
            "watchdog 1 s;": "needs a safe state",
            "safe nowhere;": "has no state 'nowhere'",
            "safe a;": "can't be where machine M starts",
            "safe c; function void fault() { }": "'fault' is made by machine M itself",
            "safe c; watchdog 2 h;": "ms, s or min",
        }
        for extra, msg in cases.items():
            with self.subTest(extra=extra):
                src = self.write("bad.pulse", "machine M { states a, b, c; final b; event go: a -> b; %s }\n" % extra)
                r = pulse("check", src)
                self.assertNotEqual(r.returncode, 0)
                self.assertIn(msg, r.stdout + r.stderr)

    def test_safe_without_watchdog_keeps_old_names_free(self):
        src = self.write("ok.pulse", "machine M { states a, b; final b; event go: a -> b; function void tick() { } }\n"
                                     "var m = new M(); m.tick(); m.go(); echo m.state;\n")
        r = pulse("run", src)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("b", r.stdout)


if __name__ == "__main__":
    unittest.main()
