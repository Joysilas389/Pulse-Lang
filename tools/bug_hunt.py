"""Bug hunt: alter every example program thousands of times and look for bugs.

    python tools/bug_hunt.py              both hunts, 2000 programs each
    python tools/bug_hunt.py 20000 7      20000 programs each, random seed 7

1. Syntax hunt: names, symbols and units are swapped or removed. Any Python exception in
   the checker, or an internal error when the program runs, is a bug (Pulse must always
   answer with its own error).
2. Engine hunt: numbers, units and operators are changed so the program still compiles,
   then it runs on the Python interpreter and the Rust engine; any difference is a bug.

Findings go to bug_hunt.json (each with the program that shows it). Exit 1 if any.
"""
from __future__ import annotations

import glob
import json
import os
import random
import re
import signal
import sys
import tempfile
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.setrecursionlimit(4000)
from pulse import compile_source  # noqa: E402
from pulse.argon.simulate import simulate  # noqa: E402
from pulse.checker.base import BUILTINS  # noqa: E402
from pulse.engine import Unsupported, find_engine, run as rust_run  # noqa: E402
from pulse.errors import CompileErrors, PulseError  # noqa: E402
from pulse.interpreter import Interpreter  # noqa: E402
from pulse.lexer import tokenize  # noqa: E402
from pulse.service import NoPerson  # noqa: E402


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
def sources():
    out = []
    for f in glob.glob(ROOT + '/examples/**/*.pulse', recursive=True):
        out.append(open(f).read())
    for f in glob.glob(ROOT + '/docs/**/*.md', recursive=True):
        t = open(f).read()
        out += re.findall(r"```pulse\n(.*?)```", t, re.S)
    return [s for s in out if len(s) < 6000]

UNITS = ["mg", "kg", "mL", "L", "g", "mcg", "s", "min", "hours", "degC", "mmHg", "bpm", "percent", "IU", "mmol", "days"]
WORDS = list(BUILTINS)[:80] + ["type", "in", "self", "none", "null", "this", "object", "let", "x", "y", "Child", "List", "Number", "Text", "Bool", "true", "0", "-1", "\"\"", "[]", "{}", "1e308", "0.0"]
SYMS = ["(", ")", "{", "}", "[", "]", ";", ",", ".", "=", "==", "+", "-", "*", "/", "->", "..", "..<", "?", ":", "!", "|>", "<", ">", "%", "^"]

def mutate(src, rnd):
    try:
        toks = [t for t in tokenize(src) if t.kind != "EOF"]
    except Exception:
        return None
    if not toks:
        return None
    lines = src.split("\n")
    t = rnd.choice(toks)
    line = lines[t.line - 1]
    i = t.col - 1
    # find the token's text extent on that line
    m = re.compile(r'"(?:[^"\\]|\\.)*"|\'[^\']*\'|[A-Za-z_][A-Za-z_0-9]*|\d+(?:\.\d+)?(?:e\d+)?|\.\.<|\.\.|->|==|!=|<=|>=|\|>|&&|\|\||\+=|-=|\S').match(line, i)
    if not m:
        return None
    a, b = m.start(), m.end()
    op = rnd.random()
    if op < 0.25:
        new = ""
    elif op < 0.45:
        new = rnd.choice(WORDS)
    elif op < 0.6:
        new = rnd.choice(UNITS)
    elif op < 0.8:
        new = rnd.choice(SYMS)
    elif op < 0.9:
        new = line[a:b] + " " + line[a:b]
    else:
        other = rnd.choice(toks)
        new = str(other.value) if not isinstance(other.value, list) else "x"
        if other.kind == "STRING":
            new = json.dumps(other.value)
    lines[t.line - 1] = line[:a] + new + line[b:]
    return "\n".join(lines)

class Timeout(BaseException):
    pass
def alarm(*a):
    raise Timeout()
signal.signal(signal.SIGALRM, alarm)

def classify(src):
    d = tempfile.mkdtemp(prefix="fz-")
    path = os.path.join(d, "f.pulse")
    open(path, "w").write(src)
    signal.alarm(4)
    try:
        try:
            compile_source(src, path)
        except (CompileErrors, PulseError):
            return None
        except RecursionError:
            return None
        except Timeout:
            return ("hang-check", "")
        except Exception as e:
            return ("check-crash", f"{type(e).__name__}: {e}\n" + "".join(traceback.format_exc().splitlines(True)[-4:]))
        try:
            r = simulate(path, src)
        except Timeout:
            return None   # long runs are fine (loops up to the limit)
        except Exception as e:
            return ("sim-crash", f"{type(e).__name__}: {e}")
        st = r.get("stopped") or {}
        if st.get("kind") == "InternalError":
            return ("run-crash", st.get("message"))
        return None
    finally:
        signal.alarm(0)

def syntax_hunt(seed, n):
    rnd = random.Random(seed)
    srcs = sources()
    found = {}
    for k in range(n):
        s = rnd.choice(srcs)
        for _ in range(rnd.choice([1, 1, 2, 3])):
            s2 = mutate(s, rnd)
            if s2 is None: break
            s = s2
        else:
            pass
        if s is None: continue
        res = classify(s)
        if res:
            key = res[0] + "|" + res[1].split("\n")[0][:120]
            key = re.sub(r"'[^']*'", "'_'", key)
            if key not in found:
                found[key] = (res, s)
    out = [{"kind": r[0], "msg": r[1], "src": s} for (r, s) in found.values()]
    return out


BAD = ("consult", "records(", "http_", "write_", "append_text", "form(", "input(", "confirm(", "choose(", "pick(", "import ", "read_", "load", "save(", "export_fhir", "random", "shuffle", "today()", "now()")
def engine_sources():
    out = []
    for f in glob.glob(ROOT + '/examples/**/*.pulse', recursive=True):
        out.append(open(f).read())
    for f in glob.glob(ROOT + '/docs/**/*.md', recursive=True):
        out += re.findall(r"```pulse\n(.*?)```", open(f).read(), re.S)
    return [s for s in out if len(s) < 5000 and not any(b in s for b in BAD)]
DIMS = [["mg", "g", "mcg", "kg", "ng"], ["mL", "L", "dL", "uL"], ["s", "min", "h", "hours", "days", "ms"], ["mmHg", "kPa", "cmH2O", "Pa"]]
NUMS = ["0", "1", "-1", "0.5", "1000000", "1e-9", "3", "2.5", "100", "1e300", "-0.0", "7"]
OPS = [["<", "<=", ">", ">=", "==", "!="], ["+", "-"], ["*", "/"], ["and", "or"]]
def value_mutate(src, rnd):
    choices = []
    for m in re.finditer(r"(?<![\w.])\d+(?:\.\d+)?(?![\w.])", src):
        choices.append(("num", m.start(), m.end()))
    for m in re.finditer(r"\b(mg|g|mcg|kg|ng|mL|L|dL|uL|s|min|h|hours|days|ms|mmHg|kPa|cmH2O|Pa)\b", src):
        choices.append(("unit", m.start(), m.end()))
    for m in re.finditer(r"(?<=[ \w)])(<=|>=|==|!=|<|>|\+|-|\*|/|and|or)(?=[ (\w])", src):
        choices.append(("op", m.start(), m.end()))
    if not choices: return None
    k, a, b = rnd.choice(choices)
    old = src[a:b]
    if k == "num": new = rnd.choice(NUMS)
    elif k == "unit":
        grp = next((g for g in DIMS if old in g), None)
        new = rnd.choice(grp) if grp else old
    else:
        grp = next((g for g in OPS if old in g), None)
        new = rnd.choice(grp) if grp else old
    return src[:a] + new + src[b:]
def key(e):
    return None if e is None else (e.diag.kind, e.diag.message, e.diag.line)
def engine_hunt(seed, n):
    rnd = random.Random(seed); srcs = engine_sources(); exe = find_engine()
    found = {}; compiled = 0
    old = os.getcwd()
    os.chdir(tempfile.mkdtemp())
    for _ in range(n):
        s = rnd.choice(srcs)
        for _ in range(rnd.choice([1, 2, 3])):
            s = value_mutate(s, rnd) or s
        signal.alarm(6)
        try:
            try:
                prog, syms, _w = compile_source(s, "f.pulse")
            except (CompileErrors, PulseError, RecursionError):
                continue
            except Exception as e:
                k = "check-crash " + type(e).__name__ + ": " + str(e)[:80]
                found.setdefault(re.sub(r"\d+", "N", k), (k + "\n" + traceback.format_exc()[-600:], s)); continue
            compiled += 1
            pout = []
            try:
                Interpreter(syms, out=pout.append, ask=NoPerson()).run(prog); perr = None
            except PulseError as e: perr = e
            except Timeout: continue
            except Exception as e:
                k = "py-crash " + type(e).__name__ + ": " + str(e)[:80]
                found.setdefault(re.sub(r"\d+", "N", k), (k + "\n" + traceback.format_exc()[-800:], s)); continue
            rout = []
            try:
                rust_run(prog, syms, exe, out=rout.append, ask=NoPerson()); rerr = None
            except Unsupported: continue
            except PulseError as e: rerr = e
            except Timeout: continue
            except Exception as e:
                k = "rust-crash " + type(e).__name__ + ": " + str(e)[:80]
                found.setdefault(re.sub(r"\d+", "N", k), (k, s)); continue
            if ("\n".join(pout), key(perr)) != ("\n".join(rout), key(rerr)):
                # find first differing line
                k = "differ " + (perr.diag.kind if perr else "-") + "/" + (rerr.diag.kind if rerr else "-")
                detail = json.dumps({"py": [pout[-3:], key(perr)], "rs": [rout[-3:], key(rerr)]})[:700]
                found.setdefault(k + detail[:60], (k + "\n" + detail, s))
        except Timeout:
            continue
        finally:
            signal.alarm(0)
    return [{"kind": v[0].split("\n")[0], "msg": v[0], "src": v[1]} for v in found.values()], compiled


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 2000
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    if not hasattr(signal, "SIGALRM"):
        print("bug_hunt needs Linux or macOS (it uses alarms to stop programs that hang)")
        return 2
    found = syntax_hunt(seed, n)
    print(f"syntax hunt: {n} programs, {len(found)} finding(s)")
    exe = find_engine()
    if exe is None:
        print("engine hunt skipped: build the Rust engine first (cd engine && cargo build --release)")
    else:
        more, compiled = engine_hunt(seed, n)
        print(f"engine hunt: {n} programs ({compiled} compiled and ran on both engines), {len(more)} finding(s)")
        found += more
    with open("bug_hunt.json", "w", encoding="utf-8") as fh:
        json.dump(found, fh, indent=1)
    for f in found:
        print("-", f["kind"], "|", f["msg"].split("\n")[0][:150])
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
