"""Run every Pulse example in the documentation and compare it with the output written below it.

Checked folders: docs/guide (tutorials), docs/get-started, docs/reference (language),
docs/api (built-in functions) and docs/book (the book's own chapters).

    python tools/guide_check.py            check every chapter (exit 1 on any difference)
    python tools/guide_check.py 03         check pages whose folder/name contains "03" (e.g. api/text)
    python tools/guide_check.py --show 03  print what each example really prints
    python tools/guide_check.py --fix 03   rewrite the ```output blocks with the real output

How a chapter is written (Markdown):

    ```pulse                 a complete program; it is run with `pulse run example.pulse`
    ...
    ```
    ```output                (optional) exactly what it prints, errors included
    ...
    ```

HTML comments directly before a ```pulse block change how it is run:

    <!-- run: no -->                 show only, don't run (rare; say why in the text)
    <!-- run: check -->              only verify it (`pulse check`)
    <!-- run: test -->               run its tests (`pulse test`)
    <!-- run: call f {"a": 1} -->    call one api function (`pulse call`)
    <!-- args: --user Akua --role Nurse -->   extra arguments for `pulse run`
    <!-- answers: [ ... ] -->        AI answers for consult(), passed with --mock
    <!-- input: line1 | line2 -->    what a person types (for form, confirm, choose ...)

and a file the examples read is written like this, before the examples that use it:

    <!-- file: children.csv -->
    ```csv
    name,age,weight
    ...
    ```

Each chapter runs in its own empty folder, so files written by one example can be read by
the next example in the same chapter.
"""
import json
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GUIDE = os.path.join(ROOT, "docs", "guide")
DOC_DIRS = [os.path.join(ROOT, "docs", d) for d in ("get-started", "guide", "reference", "api", "book")]

FENCE = re.compile(r"^```([\w-]*)\s*$")
DIRECTIVE = re.compile(r"^<!--\s*(run|args|answers|input|file):\s*(.*?)\s*-->\s*$")


def blocks(text):
    """Yield (kind, info, start_line, end_line, body, directives) for each fenced block."""
    lines = text.split("\n")
    i, pending = 0, {}
    while i < len(lines):
        m = FENCE.match(lines[i])
        d = DIRECTIVE.match(lines[i])
        if d:
            pending[d.group(1)] = d.group(2)
            i += 1
            continue
        if m and m.group(1):
            kind, start = m.group(1), i
            j = i + 1
            while j < len(lines) and lines[j].rstrip() != "```":
                j += 1
            yield kind, start, j, "\n".join(lines[i + 1:j]), pending
            pending = {}
            i = j + 1
            continue
        if lines[i].strip() and not lines[i].startswith("<!--"):
            pending = {}   # directives must come straight before their block
        i += 1


def run_example(code, opts, folder):
    path = os.path.join(folder, "example.pulse")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(code + "\n")
    mode = opts.get("run", "run")
    if mode.startswith("call "):            # <!-- run: call name {"json": 1} -->
        _, fname, arg = mode.split(" ", 2)
        cmd = [sys.executable, "-m", "pulse", "call", "example.pulse", fname, arg]
    else:
        cmd = [sys.executable, "-m", "pulse", {"run": "run", "check": "check", "test": "test", "trace": "trace"}[mode], "example.pulse"]
    if "answers" in opts:
        with open(os.path.join(folder, "answers.json"), "w", encoding="utf-8") as fh:
            json.dump(json.loads(opts["answers"]), fh)
        cmd += ["--mock", "answers.json"]
    if "args" in opts:
        cmd += opts["args"].split()
    stdin = opts["input"].replace(" | ", "\n") + "\n" if "input" in opts else ""
    env = dict(os.environ, PYTHONPATH=ROOT, PYTHONIOENCODING="utf-8", NO_COLOR="1", PYTHONUNBUFFERED="1")
    for k in ("ANTHROPIC_API_KEY", "PULSE_DB_KEY", "PULSE_DB_PASSWORD"):
        env.pop(k, None)
    env["PULSE_DB_KEY"] = "guide-example-passphrase"
    r = subprocess.run(cmd, cwd=folder, input=stdin, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       text=True, env=env, timeout=60)   # one stream, in the order a terminal shows it
    out = r.stdout
    out = re.sub(r"\b[0-9a-f]{64}\b", lambda m: m.group(0)[:12] + "...", out)
    return out.rstrip("\n")


def check_file(path, mode):
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    lines = text.split("\n")
    problems, edits, count = [], [], 0
    name = os.path.relpath(path, os.path.join(ROOT, "docs")).replace(os.sep, "/")
    with tempfile.TemporaryDirectory() as folder:
        last = None   # (output so far, line of the pulse block)
        for kind, start, end, body, opts in blocks(text):
            if "file" in opts:
                with open(os.path.join(folder, opts["file"]), "w", encoding="utf-8") as fh:
                    fh.write(body + "\n")
                continue
            if kind == "pulse":
                if opts.get("run") == "no":
                    last = None
                    continue
                count += 1
                out = run_example(body, opts, folder)
                last = (out, start + 1)
                if mode == "show":
                    print(f"--- {name}:{start + 1}\n{out}\n")
                continue
            if kind == "output":
                if last is None:
                    problems.append(f"{name}:{start + 1}: an output block with no runnable example before it")
                    continue
                out, at = last
                want = body.rstrip("\n")
                if out != want:
                    problems.append(f"{name}:{at}: the example's output differs\n--- written\n{want}\n--- real\n{out}\n")
                    edits.append((start, end, out))
                last = None
    if mode == "fix" and edits:
        for start, end, out in reversed(edits):
            lines[start + 1:end] = out.split("\n") if out else []
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines))
    return count, problems


def chapters(filter_=None):
    out = []
    for folder in DOC_DIRS:
        if not os.path.isdir(folder):
            continue
        names = sorted(n for n in os.listdir(folder) if n.endswith(".md"))
        out += [os.path.join(folder, n) for n in names
                if not filter_ or filter_ in os.path.basename(folder) + "/" + n]
    return out


def main(argv):
    mode = "check"
    if argv and argv[0] in ("--show", "--fix"):
        mode = argv.pop(0)[2:]
    total, bad = 0, []
    for path in chapters(argv[0] if argv else None):
        n, problems = check_file(path, mode)
        total += n
        bad += problems
    for p in bad:
        print(p)
    print(f"{total} examples run, {len(bad)} difference(s)" + (" (fixed)" if mode == "fix" and bad else ""))
    return 1 if bad and mode == "check" else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
