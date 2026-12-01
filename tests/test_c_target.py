"""`pulse build --target c`: deterministic, allocation-free C99 from Pulse state machines, classes
and contracts. The C is checked by text and, when a C compiler is installed, compiled with
-std=c99 -pedantic -Wall -Wextra -Werror together with a small main() and run."""
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CC = shutil.which("clang") or shutil.which("gcc") or shutil.which("cc")
STRICT = ["-std=c99", "-pedantic", "-Wall", "-Wextra", "-Werror"]

DOOR = '''
class Bag {
    String fluid;
    mL volume;
    mL given = 0 mL;
    invariant this.given <= this.volume else "more given than the bag holds";
}

function mL/hours rate_for(mL volume, hours time)
    requires volume > 0 mL else "nothing to give"
    ensures result <= 500 mL/hours else "over 500 mL/hours: check the order"
{
    return volume / time;
}

machine Door {
    states closed, open, locked, broken;
    final broken;
    int opens = 0;

    event open_it: closed -> open { this.opens = this.opens + 1; }
    event close_it: open -> closed;
    event lock(Bool key): closed -> locked when key;
    event unlock: locked -> closed;
    event smash: * -> broken;

    on enter open { alert("door open", level: "info"); }
    on enter broken { alert("door broken", level: "urgent"); }
}
'''

CYCLE = '''
machine Cycle {
    states a, b;
    event go: a -> b;
    event back: b -> a;
}
'''

DOOR_MAIN = r'''
#include <stdio.h>
#include <string.h>

static int fails = 0;
#define CHECK(c) do { if (!(c)) { printf("FAIL line %d: %s\n", __LINE__, #c); fails++; } } while (0)

static int entered_open = 0;
static int entered_broken = 0;
static void *seen_ctx = NULL;

static void on_open(const struct Door_s *machine, void *ctx) {
    (void)machine;
    entered_open++;
    seen_ctx = ctx;
}

static void on_broken(const struct Door_s *machine, void *ctx) {
    (void)ctx;
    if (machine->state == DOOR_STATE_BROKEN) {
        entered_broken++;
    }
}

int main(void) {
    Door_t d;
    Door_hooks_t hooks;
    int ctxval = 7;
    size_t k;
    const char *msg = NULL;
    Bag_t bag;

    memset(&hooks, 0, sizeof hooks);
    Door_init(&d);
    CHECK(d.state == DOOR_STATE_CLOSED);
    CHECK(d.history_len == 1U);
    CHECK(!Door_is_final(&d));

    /* an event the state does not allow, and a false guard: refused, state unchanged */
    CHECK(Door_close_it(&d) == PULSE_ERR_INVALID_TRANSITION);
    CHECK(d.state == DOOR_STATE_CLOSED);
    CHECK(d.last_error[0] != '\0');
    CHECK(Door_unlock(&d) == PULSE_ERR_INVALID_TRANSITION);
    CHECK(Door_lock(&d, false) == PULSE_ERR_GUARD);
    CHECK(d.state == DOOR_STATE_CLOSED);
    CHECK(d.history_len == 1U);

    /* no hooks set: entering 'open' calls nothing */
    CHECK(Door_open_it(&d) == PULSE_OK);
    CHECK(d.last_error[0] == '\0');
    CHECK(entered_open == 0);
    CHECK(d.opens == 1);

    hooks.on_enter_open = on_open;
    hooks.on_enter_broken = on_broken;
    Door_set_hooks(&d, &hooks, &ctxval);
    CHECK(Door_close_it(&d) == PULSE_OK);

    /* 80 more transitions: the ring buffer wraps past PULSE_HISTORY_CAP */
    for (k = 0U; k < 40U; ++k) {
        CHECK(Door_open_it(&d) == PULSE_OK);
        CHECK(Door_close_it(&d) == PULSE_OK);
    }
    CHECK(entered_open == 40);
    CHECK(seen_ctx == &ctxval);
    CHECK(d.opens == 41);
    CHECK(d.history_len == PULSE_HISTORY_CAP);
    for (k = 0U; k < PULSE_HISTORY_CAP; ++k) {
        Door_state_t want = ((PULSE_HISTORY_CAP - 1U - k) % 2U == 0U) ? DOOR_STATE_CLOSED : DOOR_STATE_OPEN;
        CHECK(Door_history_at(&d, k) == want);
    }
    CHECK(Door_history_at(&d, PULSE_HISTORY_CAP - 1U) == d.state);
    CHECK(Door_history_at(&d, 1000U) == d.state);

    /* a guard that holds, then '*' into the final state, then nothing more */
    CHECK(Door_lock(&d, true) == PULSE_OK);
    CHECK(d.state == DOOR_STATE_LOCKED);
    CHECK(Door_smash(&d) == PULSE_OK);
    CHECK(Door_is_final(&d));
    CHECK(entered_broken == 1);
    CHECK(Door_unlock(&d) == PULSE_ERR_FINAL_STATE);
    CHECK(Door_smash(&d) == PULSE_ERR_FINAL_STATE);
    CHECK(Door_open_it(&d) == PULSE_ERR_FINAL_STATE);
    CHECK(entered_broken == 1);
    CHECK(d.state == DOOR_STATE_BROKEN);

    /* invariants and contracts report, never abort */
    bag.fluid = "saline";
    bag.volume = 500.0;
    bag.given = 600.0;
    CHECK(Bag_check_invariant_0(&bag, &msg) == PULSE_ERR_CONTRACT);
    CHECK(strcmp(msg, "more given than the bag holds") == 0);
    bag.given = 100.0;
    CHECK(Bag_check_invariant_0(&bag, &msg) == PULSE_OK);
    CHECK(fn_rate_for_requires_0(0.0, 2.0, &msg) == PULSE_ERR_CONTRACT);
    CHECK(strcmp(msg, "nothing to give") == 0);
    CHECK(fn_rate_for_requires_0(500.0, 2.0, &msg) == PULSE_OK);
    CHECK(fn_rate_for_ensures_1(1000.0, 1.0, 1000.0, &msg) == PULSE_ERR_CONTRACT);

    printf(fails ? "FAILED %d\n" : "ALL OK\n", fails);
    return fails ? 1 : 0;
}
'''

CYCLE_MAIN = r'''
#include <stdio.h>
int main(void) {
    Cycle_t c;
    unsigned i;
    int bad = 0;
    Cycle_init(&c);
    for (i = 0U; i < 100U; ++i) {
        if ((i % 2U == 0U ? Cycle_go(&c) : Cycle_back(&c)) != PULSE_OK) { bad++; }
        if (Cycle_is_final(&c)) { bad++; }
    }
    if (Cycle_back(&c) != PULSE_ERR_INVALID_TRANSITION) { bad++; }
    if (c.history_len != PULSE_HISTORY_CAP || c.state != CYCLE_STATE_A) { bad++; }
    printf(bad ? "FAILED\n" : "ALL OK\n");
    return bad;
}
'''


def build(source: str, tmpdir: str, name: str = "prog") -> str:
    path = os.path.join(tmpdir, name + ".pulse")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(textwrap.dedent(source))
    out = os.path.join(tmpdir, name + ".c")
    env = dict(os.environ, PYTHONPATH=ROOT)
    proc = subprocess.run([sys.executable, "-m", "pulse", "build", path, "--target", "c", "-o", out],
                          cwd=ROOT, capture_output=True, text=True, env=env)
    if proc.returncode != 0:
        raise AssertionError(proc.stdout + proc.stderr)
    with open(out, encoding="utf-8") as fh:
        return fh.read()


def compile_and_run(test: unittest.TestCase, c_src: str, main_src: str, tmpdir: str) -> str:
    if CC is None:
        test.skipTest("no C compiler (clang or gcc) installed")
    path = os.path.join(tmpdir, "harness.c")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(c_src + "\n/* ---- test harness ---- */\n" + main_src)
    exe = os.path.join(tmpdir, "harness.exe")
    proc = subprocess.run([CC, *STRICT, path, "-o", exe], capture_output=True, text=True)
    test.assertEqual(proc.returncode, 0, f"{CC} refused the C:\n{proc.stderr}")
    run = subprocess.run([exe], capture_output=True, text=True, timeout=30)
    test.assertEqual(run.returncode, 0, run.stdout + run.stderr)
    return run.stdout


class TestC99BuildTarget(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pulse-c99-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_infusion_pump_c99_emission_and_no_malloc(self):
        with open(os.path.join(ROOT, "examples", "engineering", "infusion_pump.pulse"), encoding="utf-8") as fh:
            c_src = build(fh.read(), self.tmp, "infusion_pump")
        self.assertIn("typedef struct Pump_s {", c_src)
        self.assertIn("PULSE_HISTORY_CAP", c_src)
        self.assertIn("Pump_init", c_src)
        self.assertIn("Pump_start", c_src)
        for forbidden in ("malloc", "calloc", "realloc", "free"):
            self.assertNotIn(forbidden, c_src)

    def test_infusion_pump_compiles_strictly(self):
        if CC is None:
            self.skipTest("no C compiler (clang or gcc) installed")
        with open(os.path.join(ROOT, "examples", "engineering", "infusion_pump.pulse"), encoding="utf-8") as fh:
            c_src = build(fh.read(), self.tmp, "infusion_pump")
        path = os.path.join(self.tmp, "pump.c")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(c_src)
        proc = subprocess.run([CC, *STRICT, "-Wmissing-prototypes", "-c", path, "-o", path + ".o"],
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_on_enter_blocks_become_host_hooks(self):
        c_src = build(DOOR, self.tmp)
        self.assertIn("} Door_hooks_t;", c_src)
        self.assertIn("void (*on_enter_open)(const struct Door_s *machine, void *ctx);", c_src)
        self.assertIn("void (*on_enter_broken)(const struct Door_s *machine, void *ctx);", c_src)
        self.assertNotIn("on_enter_closed", c_src)            # only states with an 'on enter' block
        self.assertIn("on enter open { alert(...); }", c_src)  # the Pulse block is quoted for the host
        self.assertIn("void Door_set_hooks(Door_t *self, const Door_hooks_t *hooks, void *ctx);", c_src)

    def test_refusals_have_their_own_codes(self):
        c_src = build(DOOR, self.tmp)
        lock = c_src[c_src.index("pulse_status_t Door_lock(Door_t *self, bool key) {"):]
        lock = lock[:lock.index("\n}\n")]
        self.assertIn("return PULSE_ERR_FINAL_STATE;", lock)
        self.assertIn("return PULSE_ERR_INVALID_TRANSITION;", lock)
        self.assertIn("if (!(key)) {", lock)
        self.assertIn("return PULSE_ERR_GUARD;", lock)
        smash = c_src[c_src.index("pulse_status_t Door_smash(Door_t *self) {"):]
        smash = smash[:smash.index("\n}\n")]
        self.assertIn("return PULSE_ERR_FINAL_STATE;", smash)        # '*' still never leaves a final state
        self.assertNotIn("PULSE_ERR_INVALID_TRANSITION", smash)

    def test_a_machine_with_no_final_state(self):
        c_src = build(CYCLE, self.tmp)
        self.assertIn("return false;", c_src[c_src.index("bool Cycle_is_final"):])
        self.assertNotIn("PULSE_ERR_FINAL_STATE;", c_src)            # nothing to finish
        self.assertIn("uint8_t _none;", c_src)                       # an empty hook table is still valid C
        self.assertIn("ALL OK", compile_and_run(self, c_src, CYCLE_MAIN, self.tmp))

    def test_compiled_c99_behaves_like_pulse(self):
        c_src = build(DOOR, self.tmp)
        for forbidden in ("malloc", "calloc", "realloc", "free"):
            self.assertNotIn(forbidden, c_src)
        self.assertIn("ALL OK", compile_and_run(self, c_src, DOOR_MAIN, self.tmp))

    def test_the_same_machine_in_pulse_refuses_the_same_events(self):
        # the Pulse side of test_compiled_c99_behaves_like_pulse: both engines agree with the C
        src = DOOR + '''
var d = new Door();
try { d.close_it(); } catch (e) { echo "invalid"; }
try { d.lock(false); } catch (e) { echo "guard"; }
d.open_it();
d.close_it();
d.lock(true);
d.smash();
try { d.unlock(); } catch (e) { echo "final"; }
echo d.opens;
echo d.is_final();
'''
        path = os.path.join(self.tmp, "door.pulse")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(src)
        env = dict(os.environ, PYTHONPATH=ROOT, PULSE_REGISTRY=self.tmp)
        run = subprocess.run([sys.executable, "-m", "pulse", "run", path], cwd=self.tmp, capture_output=True,
                             text=True, env=env)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        lines = [ln for ln in run.stdout.splitlines() if not ln.startswith("ALERT")]
        self.assertEqual(lines, ["invalid", "guard", "final", "1", "true"])


if __name__ == "__main__":
    unittest.main()
