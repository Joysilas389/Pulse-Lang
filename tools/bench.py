"""Measure how fast Pulse runs on each engine: python tools/bench.py [N]

One workload, the bedside monitor from examples/engineering/patient_monitor.pulse: N rounds of
tick(100 ms), a reading and feed() (three guarded state-machine calls with range-checked
fields). It runs on the Python interpreter, the Rust engine and as compiled C (-O2), and prints
the time per round. Startup (reading and checking the program) is measured separately, because
it is paid once. Writes nothing; needs the Rust engine built and a C compiler for those rows.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MONITOR = os.path.join(ROOT, "examples", "engineering", "patient_monitor.pulse")


def machine() -> str:
    with open(MONITOR, encoding="utf-8") as fh:
        src = fh.read().split("// One sample from the sensor loop")[0]
    return "machine Monitor {" + src.split("satisfies R1, R2 {", 1)[1]


def pulse_program(n: int) -> str:
    return machine() + f"""
var m = new Monitor();
m.connect();
for (i in range(0, {n})) {{
    m.tick(100 ms);
    m.reading(60 + i % 50, 97);
    m.feed();
}}
echo m.state;
"""


C_MAIN = r"""
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include "bench.h"
int main(int argc, char **argv) {
    long n = atol(argv[1]), i;
    clock_t a, b;
    Monitor_t m;
    Monitor_init(&m);
    Monitor_connect(&m);
    a = clock();
    for (i = 0; i < n; ++i) {
        Monitor_tick(&m, 100U);
        Monitor_reading(&m, 60 + i % 50, 97);
        Monitor_feed(&m);
    }
    b = clock();
    printf("%.1f %d\n", (double)(b - a) / CLOCKS_PER_SEC * 1e9 / n, (int)m.state);
    return 0;
}
"""


def run(args, cwd=None) -> float:
    t = time.perf_counter()
    r = subprocess.run(args, cwd=cwd or ROOT, capture_output=True, text=True,
                       env=dict(os.environ, PULSE_REGISTRY=tempfile.mkdtemp()))
    if r.returncode != 0:
        raise RuntimeError(r.stderr or r.stdout)
    return time.perf_counter() - t


def main(n: int = 20000) -> int:
    d = tempfile.mkdtemp()
    small, big = os.path.join(d, "s.pulse"), os.path.join(d, "b.pulse")
    with open(small, "w", encoding="utf-8") as fh:
        fh.write(pulse_program(1))
    with open(big, "w", encoding="utf-8") as fh:
        fh.write(pulse_program(n))
    py = [sys.executable, "-m", "pulse", "run", "--engine"]
    rows = []
    for engine in ("python", "rust"):
        try:
            start = min(run(py + [engine, small]) for _ in range(3))
            total = run(py + [engine, big])
            rows.append((engine, start, (total - start) / n * 1e9))
        except RuntimeError as err:
            rows.append((engine, None, f"not run: {str(err).strip().splitlines()[-1]}"))
    cc = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
    if cc:
        run([sys.executable, "-m", "pulse", "build", "--target", "c", big, "-o", os.path.join(d, "bench.c")])
        with open(os.path.join(d, "main.c"), "w", encoding="utf-8") as fh:
            fh.write(C_MAIN)
        subprocess.run([cc, "-O2", "-std=c99", "-I", d, os.path.join(d, "main.c"), os.path.join(d, "bench.c"),
                        "-o", os.path.join(d, "bench")], check=True)
        out = subprocess.run([os.path.join(d, "bench"), str(n * 100)], capture_output=True, text=True).stdout.split()
        rows.append(("C (-O2)", 0.0, float(out[0])))
    shutil.rmtree(d, ignore_errors=True)
    print(f"Pulse benchmark: patient monitor, {n} rounds of tick + reading + feed\n")
    print(f"{'engine':<10} {'startup':>10} {'per round':>14} {'vs Python':>10}")
    base = rows[0][2] if isinstance(rows[0][2], float) else None
    for name, start, per in rows:
        if isinstance(per, str):
            print(f"{name:<10} {per}")
            continue
        rel = f"{base / per:,.0f}x" if base else ""
        print(f"{name:<10} {start * 1000:>8.0f} ms {per:>11,.0f} ns {rel:>10}")
    return 0


if __name__ == "__main__":
    sys.exit(main(int(sys.argv[1]) if len(sys.argv) > 1 else 20000))
