"""Build "Pulse Notes", the Pulse book, as one PDF.

    python tools/build_book.py [--out pulse-notes.pdf] [--shots FOLDER] [--html-only]

The book is made from the documentation in this repository, so it is always as new as the
docs: Part I is the guide (docs/guide), Part II is Argon (a tour with real screenshots, then
the Argon, debugger and agent manuals), Part III is the use cases with their full source and
what they print, and the appendices are the command-line and install references. Every
chapter is split into numbered sections, one per "##" heading, and the contents page gives
the page of each.

GitHub builds the book on every push and publishes it with Argon in the browser at
https://joysilas389.github.io/Pulse-Lang/pulse-notes.pdf, so a change to the docs, to Pulse or
to Argon is in the next copy without anyone touching the book.

It needs Node with Playwright's Chromium (to take the screenshots and print the PDF) and
pypdf (to read back which page every section landed on). --html-only skips both and writes
the book as HTML, which is what the tests use.
"""
from __future__ import annotations

import argparse
import datetime
import glob
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

TITLE = "Pulse Notes"
SUBTITLE = "The Pulse language and the Argon IDE"


# ---- what goes in the book -----------------------------------------------------------------

def guide_files() -> list[str]:
    return sorted(glob.glob(os.path.join(ROOT, "docs", "guide", "[0-9][0-9]-*.md")))


def usecase_folders() -> list[str]:
    found = []
    for folder in sorted(glob.glob(os.path.join(ROOT, "examples", "usecases", "*", ""))):
        if glob.glob(os.path.join(folder, "*.pulse")):
            found.append(folder.rstrip("/\\"))

    def number(folder: str) -> int:
        m = re.search(r"Use case (\d+)", _first_comment(_main_pulse(folder)))
        return int(m.group(1)) if m else 99
    return sorted(found, key=number)


def book_plan() -> list[dict]:
    """The parts of the book, in order. Each part has a title and a list of chapters; a chapter
    is a Markdown file or a use-case folder."""
    doc = lambda *p: os.path.join(ROOT, "docs", *p)   # noqa: E731
    return [
        {"name": "Part I", "title": "The Pulse language", "guide": True,
         "chapters": [("md", f) for f in guide_files()]},
        {"name": "Part II", "title": "Argon, the Pulse IDE",
         "chapters": [("md", doc("book", "argon-tour.md")), ("md", doc("ARGON.md")),
                      ("md", doc("DEBUGGER.md")), ("md", doc("AGENT.md"))]},
        {"name": "Part III", "title": "Medical programs written in Pulse",
         "chapters": [("md", doc("usecases.md"))] + [("usecase", f) for f in usecase_folders()]},
        {"name": "Appendices", "title": "For looking things up", "appendix": True,
         "chapters": [("md", doc("cli.md")), ("md", doc("get-started", "install.md")),
                      ("md", doc("LIBRARIES.md"))]},
    ]


# ---- Pulse colours (the same word lists as Argon's editor) ----------------------------------

def _js_list(src: str, name: str) -> list[str]:
    m = re.search(r"const %s = (?:new Set\()?\[(.*?)\]" % name, src, re.S)
    return re.findall(r'"([^"]+)"', m.group(1)) if m else []


def load_words() -> dict[str, set]:
    path = os.path.join(ROOT, "pulse", "argon", "static", "argon.js")
    with open(path, encoding="utf-8") as fh:
        src = fh.read()
    words = {k: set(_js_list(src, k)) for k in ("KEYWORDS", "SAFETY", "TYPES", "BUILTINS", "UNITS")}
    from pulse.lexer import KEYWORDS
    words["KEYWORDS"] |= set(KEYWORDS)
    return words


WORDS: dict[str, set] = {}

PULSE_TOKEN = re.compile(r"""
    (?P<com>//[^\n]*|/\*.*?\*/)
  | (?P<str>"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\])*')
  | (?P<num>\b\d+(?:\.\d+)?\b)
  | (?P<word>[A-Za-z_][A-Za-z0-9_]*)
""", re.X | re.S)


def highlight_pulse(code: str) -> str:
    if not WORDS:
        WORDS.update(load_words())
    out, pos = [], 0
    for m in PULSE_TOKEN.finditer(code):
        out.append(html.escape(code[pos:m.start()]))
        text, kind = m.group(0), m.lastgroup
        if kind == "word":
            if text in WORDS["SAFETY"]:
                kind = "safe"
            elif text in WORDS["KEYWORDS"]:
                kind = "kw"
            elif text in WORDS["TYPES"]:
                kind = "ty"
            elif text in WORDS["UNITS"] and _after_number(code, m.start()):
                kind = "un"
            elif text in WORDS["BUILTINS"] and code[m.end():m.end() + 1] == "(":
                kind = "fn"
            else:
                kind = ""
        out.append(f'<span class="{kind}">{html.escape(text)}</span>' if kind else html.escape(text))
        pos = m.end()
    out.append(html.escape(code[pos:]))
    return "".join(out)


def _after_number(code: str, at: int) -> bool:
    before = code[:at].rstrip(" ")
    return bool(before) and (before[-1].isdigit() or before[-1] in "/*")


def highlight_shell(code: str) -> str:
    lines = []
    for line in code.split("\n"):
        m = re.match(r"^(.*?)(\s#.*|^#.*)?$", line)
        body, com = (m.group(1), m.group(2) or "") if m else (line, "")
        lines.append(html.escape(body) + (f'<span class="com">{html.escape(com)}</span>' if com else ""))
    return "\n".join(lines)


# ---- Markdown to HTML (just the Markdown the docs use) --------------------------------------

class Ctx:
    """Where a chapter sits in the book, for numbering sections and resolving links."""

    def __init__(self, number: str, chapter_id: str, links: dict[str, str] | None = None,
                 shots: dict[str, str] | None = None, src_dir: str = ""):
        self.number = number
        self.chapter_id = chapter_id
        self.links = links or {}
        self.shots = shots or {}
        self.src_dir = src_dir
        self.title = ""
        self.sections: list[tuple[str, str]] = []   # (id, title)


def inline(text: str, ctx: Ctx) -> str:
    """Escape text and turn `code`, **bold**, *italic* and [links](to) into HTML."""
    codes: list[str] = []

    def keep_code(m: re.Match) -> str:
        codes.append(f"<code>{html.escape(m.group(1))}</code>")
        return f"\x00{len(codes) - 1}\x00"
    text = re.sub(r"``\s?(.+?)\s?``|`([^`]+)`", lambda m: keep_code(_one(m)), text)
    text = html.escape(text, quote=False)
    text = re.sub(r"!\[([^\]]*)\]\(([^)]*)\)", lambda m: m.group(1), text)
    text = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", lambda m: _link(m.group(1), m.group(2), ctx), text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<em>\1</em>", text)
    text = re.sub(r"(?<![\w])_(?!\s)([^_]+?)(?<!\s)_(?![\w])", r"<em>\1</em>", text)
    return re.sub(r"\x00(\d+)\x00", lambda m: codes[int(m.group(1))], text)


class _one:   # a match for either group of the code pattern
    def __init__(self, m: re.Match):
        self.m = m

    def group(self, _n: int) -> str:
        return self.m.group(1) if self.m.group(1) is not None else self.m.group(2)


def _link(label: str, target: str, ctx: Ctx) -> str:
    target = html.unescape(target)
    if target.startswith(("http://", "https://")):
        return f'<a href="{html.escape(target)}">{label}</a>'
    path = target.split("#")[0]
    if path:
        full = os.path.normpath(os.path.join(ctx.src_dir, path))
        if full in ctx.links:
            return f'<a href="#{ctx.links[full]}">{label}</a>'
    return label


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


LIST_ITEM = re.compile(r"^(\s*)([-*+]|\d+[.)])\s+(.*)$")


def markdown_to_html(src: str, ctx: Ctx) -> str:
    """Convert one chapter. The first "# " heading is the chapter title (a leading "5." is
    dropped); each "## " heading is a numbered section."""
    src = re.sub(r"<!--.*?-->", "", src, flags=re.S)
    lines = src.replace("\r\n", "\n").split("\n")
    out: list[str] = []
    i, n = 0, len(lines)

    def starts_block(line: str) -> bool:
        return bool(re.match(r"^(#{1,6} |```|\||>|\s*([-*+]|\d+[.)]) |---\s*$|!\[)", line))

    while i < n:
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        m = re.match(r"^```\s*([\w+-]*)", line)
        if m:
            lang = m.group(1).lower()
            body = []
            i += 1
            while i < n and not lines[i].startswith("```"):
                body.append(lines[i])
                i += 1
            i += 1
            out.append(code_block("\n".join(body), lang))
            continue
        m = re.match(r"^(#{1,6})\s+(.*?)\s*#*\s*$", line)
        if m:
            level, text = len(m.group(1)), m.group(2)
            if level == 1 and not ctx.title:
                ctx.title = re.sub(r"^\d+\.\s+", "", text)
            elif level <= 2:
                num = f"{ctx.number}.{len(ctx.sections) + 1}"
                sid = f"{ctx.chapter_id}-s{len(ctx.sections) + 1}"
                ctx.sections.append((sid, text))
                out.append(f'<h2 id="{sid}"><span class="secnum">Section {num}:</span> {inline(text, ctx)}</h2>')
            else:
                out.append(f"<h{min(level, 4)}>{inline(text, ctx)}</h{min(level, 4)}>")
            i += 1
            continue
        m = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)\s*$", line)
        if m:
            out.append(figure(m.group(1), m.group(2), ctx))
            i += 1
            continue
        if line.startswith("|") and i + 1 < n and re.match(r"^\|?\s*:?-{3,}", lines[i + 1]):
            rows = []
            while i < n and lines[i].startswith("|"):
                rows.append(lines[i])
                i += 1
            out.append(table(rows, ctx))
            continue
        if line.startswith(">"):
            quote = []
            while i < n and lines[i].startswith(">"):
                quote.append(lines[i][1:].lstrip())
                i += 1
            out.append(f"<blockquote>{inline(' '.join(quote), ctx)}</blockquote>")
            continue
        if re.match(r"^(---|\*\*\*)\s*$", line):
            out.append("<hr>")
            i += 1
            continue
        m = LIST_ITEM.match(line)
        if m:
            ordered = m.group(2)[0].isdigit()
            items: list[str] = []
            while i < n:
                m = LIST_ITEM.match(lines[i])
                if m and len(m.group(1)) < 2 and m.group(2)[0].isdigit() == ordered:
                    items.append(m.group(3))
                    i += 1
                elif lines[i].strip() and items and not starts_block(lines[i].lstrip()) or \
                        (lines[i].startswith("  ") and lines[i].strip() and items):
                    items[-1] += " " + lines[i].strip()
                    i += 1
                elif not lines[i].strip() and i + 1 < n and items and LIST_ITEM.match(lines[i + 1]) \
                        and LIST_ITEM.match(lines[i + 1]).group(2)[0].isdigit() == ordered \
                        and len(LIST_ITEM.match(lines[i + 1]).group(1)) < 2:
                    i += 1
                else:
                    break
            tag = "ol" if ordered else "ul"
            out.append(f"<{tag}>" + "".join(f"<li>{inline(_sub_items(t), ctx)}</li>" for t in items) + f"</{tag}>")
            continue
        para = []
        while i < n and lines[i].strip() and not (para and starts_block(lines[i])):
            para.append(lines[i].strip())
            i += 1
        out.append(f"<p>{inline(' '.join(para), ctx)}</p>")
    return "\n".join(out)


def _sub_items(text: str) -> str:
    # a nested "- item" folded into its parent reads as a sentence with a dash; keep it readable
    return re.sub(r"\s+[-*+]\s+(?=\S)", "; ", text)


def code_block(body: str, lang: str) -> str:
    small = " keep" if body.count("\n") < 28 else " long"
    if lang == "pulse":
        return f'<pre class="code pulse{small}">{highlight_pulse(body)}</pre>'
    if lang == "output":
        return f'<div class="out{small}"><div class="outlabel">Output</div><pre>{html.escape(body)}</pre></div>'
    if lang in ("sh", "bash", "bat", "shell", ""):
        return f'<pre class="code sh{small}">{highlight_shell(body)}</pre>'
    return f'<pre class="code{small}">{html.escape(body)}</pre>'


def figure(caption: str, target: str, ctx: Ctx) -> str:
    """A picture: shot:NAME is a screenshot taken while the book is built; a file path (such as
    images/epart.jpg) uses a fresh screenshot of the same name when there is one, else the file."""
    if target.startswith("shot:"):
        name = target[5:]
        src = ctx.shots.get(name)
    else:
        name = os.path.splitext(os.path.basename(target))[0]
        full = os.path.normpath(os.path.join(ctx.src_dir, target))
        src = ctx.shots.get(name) or ("file://" + full if os.path.isfile(full) else None)
    cap = f"<figcaption>{inline(caption, ctx)}</figcaption>"
    if not src:
        return f'<figure class="missing"><div class="noshot">Picture: {html.escape(name)}</div>{cap}</figure>'
    cls = "phone" if name == "phone" else ""
    return f'<figure class="{cls}"><img src="{html.escape(src)}" alt="">{cap}</figure>'


def table(rows: list[str], ctx: Ctx) -> str:
    def cells(row: str) -> list[str]:
        row = row.strip()
        if row.startswith("|"):
            row = row[1:]
        if row.endswith("|"):
            row = row[:-1]
        parts, buf, code = [], "", False
        for ch in row:             # a | inside `code` is text, not a column break
            if ch == "`":
                code = not code
            if ch == "|" and not code:
                parts.append(buf)
                buf = ""
            else:
                buf += ch
        parts.append(buf)
        return [p.strip().replace("\\|", "|") for p in parts]
    head = cells(rows[0])
    body = [cells(r) for r in rows[2:]]
    h = "".join(f"<th>{inline(c, ctx)}</th>" for c in head)
    b = "".join("<tr>" + "".join(f"<td>{inline(c, ctx)}</td>" for c in r) + "</tr>" for r in body)
    return f"<table><thead><tr>{h}</tr></thead><tbody>{b}</tbody></table>"


# ---- use-case chapters ----------------------------------------------------------------------

def _main_pulse(folder: str) -> str:
    name = os.path.basename(folder) + ".pulse"
    path = os.path.join(folder, name)
    return path if os.path.exists(path) else sorted(glob.glob(os.path.join(folder, "*.pulse")))[0]


def _first_comment(path: str) -> str:
    with open(path, encoding="utf-8") as fh:
        first = fh.readline()
    return first.lstrip("/ ").strip()


def _run(args: list[str], cwd: str) -> str:
    env = dict(os.environ, PYTHONPATH=ROOT + os.pathsep + os.environ.get("PYTHONPATH", ""))
    env["PULSE_REGISTRY"] = tempfile.mkdtemp(prefix="book-registry-")
    env.pop("ANTHROPIC_API_KEY", None)
    try:
        res = subprocess.run([sys.executable, "-m", "pulse"] + args, cwd=cwd, env=env, capture_output=True,
                             text=True, timeout=120)
        return (res.stdout + res.stderr).rstrip()
    except subprocess.TimeoutExpired:
        return "(took too long)"
    finally:
        shutil.rmtree(env["PULSE_REGISTRY"], ignore_errors=True)


def usecase_markdown(folder: str) -> str:
    """A chapter for one use case: the commands, what it prints, its tests, its full source."""
    main = _main_pulse(folder)
    name = os.path.basename(main)
    title = _first_comment(main).rstrip(".")
    title = re.sub(r"^(Use case \d+: )(\w)", lambda m: m.group(1) + m.group(2).upper(), title)
    rel = os.path.relpath(folder, ROOT).replace(os.sep, "/")
    mock = os.path.exists(os.path.join(folder, "answers.json"))
    run_args = ["run", "--mock", "answers.json", name] if mock else ["run", name]
    parts = [f"# {title}", "",
             f"The whole program is in `{rel}/`. Run it, test it and check its safety trace from that folder:", "",
             "```sh", f"cd {rel}", "pulse " + " ".join(run_args), f"pulse test {name}", f"pulse trace {name}",
             "```", ""]
    if mock:
        parts += ["The AI's answers come from `answers.json`, so it runs the same way without an API key.", ""]
    if os.path.isfile(os.path.join(folder, "web", "index.html")):
        img = os.path.relpath(os.path.join(ROOT, "docs", "images", f"{os.path.basename(folder)}.jpg"), folder)
        parts += ["## Its own pages", "",
                  f"The folder `web/` holds the program's own pages. `pulse serve {name} --staff staff.csv` "
                  "serves them at `/` and the api functions at `/api`; the page calls the functions with "
                  "`fetch`, so every decision on screen is made by the Pulse program.", "",
                  f"![The page, served by pulse serve]({img.replace(os.sep, '/')})", ""]
    parts += ["## What it prints", "", "```output", _run(run_args, folder), "```", "",
              "## Its tests", "", "```output", _run(["test", name], folder), "```", "",
              "## The program", "", f"`{name}`, in full:", "", "```pulse"]
    with open(main, encoding="utf-8") as fh:
        parts.append(fh.read().rstrip())
    parts += ["```", ""]
    for data in sorted(os.listdir(folder)):
        path = os.path.join(folder, data)
        if (data.endswith((".pulse", ".db", ".db-journal", ".db-wal", ".db-shm")) or not os.path.isfile(path)
                or data.startswith(".")):
            continue
        with open(path, encoding="utf-8", newline="") as fh:
            text = fh.read().replace("\r\n", "\n").replace("\r", "\n").rstrip()
        parts += [f"## The data file {data}", "", "```text", text, "```", ""]
    return "\n".join(parts)


# ---- the whole book -------------------------------------------------------------------------

def version() -> str:
    from pulse import __version__
    return __version__


def build_date() -> str:
    try:
        out = subprocess.run(["git", "log", "-1", "--format=%cs"], cwd=ROOT, capture_output=True, text=True,
                             timeout=10).stdout.strip()
        if out:
            return out
    except (OSError, subprocess.SubprocessError):
        pass
    return datetime.date.today().isoformat()


def nice_date(iso: str) -> str:
    d = datetime.date.fromisoformat(iso)
    return f"{d.day} {d.strftime('%B %Y')}"


def build_chapters(shots: dict[str, str]) -> tuple[list[dict], list[dict]]:
    """Every chapter as HTML, numbered, plus the parts. Returns (parts, chapters)."""
    plan = book_plan()
    links: dict[str, str] = {}
    numbered = []
    next_number, letter = 0, ord("A")
    for part in plan:
        for kind, path in part["chapters"]:
            if part.get("appendix"):
                number = chr(letter)
                letter += 1
            elif part.get("guide"):
                m = re.match(r"(\d+)-", os.path.basename(path))
                number = str(int(m.group(1)))
                next_number = max(next_number, int(number) + 1)
            else:
                number = str(next_number)
                next_number += 1
            cid = f"ch-{number}"
            links[os.path.normpath(path)] = cid
            numbered.append((part, kind, path, number, cid))
    parts, chapters = [], []
    for part in plan:
        parts.append({"name": part["name"], "title": part["title"], "id": slug(part["name"]),
                      "chapters": []})
    by_name = {p["name"]: p for p in parts}
    for part, kind, path, number, cid in numbered:
        if kind == "usecase":
            src, src_dir = usecase_markdown(path), path
        else:
            with open(path, encoding="utf-8") as fh:
                src = fh.read()
            src_dir = os.path.dirname(path)
        ctx = Ctx(number, cid, links, shots, src_dir)
        body = markdown_to_html(src, ctx)
        label = "Appendix" if part.get("appendix") else "Chapter"
        ch = {"number": number, "id": cid, "label": label, "title": ctx.title or os.path.basename(path),
              "sections": ctx.sections, "html": body, "part": part["name"]}
        chapters.append(ch)
        by_name[part["name"]]["chapters"].append(ch)
    return parts, chapters


def about_html(shots: dict[str, str]) -> tuple[str, list]:
    with open(os.path.join(ROOT, "docs", "book", "about.md"), encoding="utf-8") as fh:
        ctx = Ctx("About", "about", {}, shots, os.path.join(ROOT, "docs", "book"))
        body = markdown_to_html(fh.read(), ctx)
    return body, ctx.sections


CSS = r"""
@page { size: A4; margin: 18mm 17mm 20mm 17mm; }
* { box-sizing: border-box; }
html { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
body { font-family: "DejaVu Serif", Georgia, serif; font-size: 10.2pt; line-height: 1.45; color: #1b1f24; margin: 0; }
h1, h2, h3, h4, .toc, figcaption, th, .outlabel, .front, .partpage { font-family: "DejaVu Sans", Arial, sans-serif; }
a { color: #0b5cad; text-decoration: none; }
code, pre { font-family: "DejaVu Sans Mono", Menlo, Consolas, monospace; }
code { font-size: 0.86em; background: #eef1f5; padding: 0 3px; border-radius: 3px; }
.chapter { break-before: page; }
.chapter > h1 { font-size: 21pt; margin: 0 0 4mm; padding-bottom: 3mm; border-bottom: 2.5px solid #c0263a; color: #12161b; }
.chapter > h1 .chnum { display: block; font-size: 11pt; color: #c0263a; letter-spacing: .08em; text-transform: uppercase; margin-bottom: 1mm; }
h2 { font-size: 13.5pt; margin: 7mm 0 2.5mm; color: #12161b; break-after: avoid; }
h2 .secnum { color: #c0263a; font-weight: 600; }
h3 { font-size: 11.5pt; margin: 5mm 0 2mm; break-after: avoid; }
h4 { font-size: 10.5pt; margin: 4mm 0 1.5mm; break-after: avoid; }
p { margin: 0 0 2.6mm; }
ul, ol { margin: 0 0 2.6mm; padding-left: 6mm; }
li { margin-bottom: 1mm; }
blockquote { margin: 3mm 0; padding: 2.5mm 4mm; border-left: 3px solid #c0263a; background: #fbf1f2; }
pre { margin: 0; white-space: pre-wrap; word-break: break-word; }
pre.code { font-size: 8.4pt; line-height: 1.42; background: #f6f8fa; border: 1px solid #d9dee4; border-left: 3px solid #2f6fb3;
  border-radius: 4px; padding: 2.5mm 3.2mm; margin: 2mm 0 3mm; }
pre.code.sh { border-left-color: #6b7785; background: #f3f4f6; }
.keep { break-inside: avoid; }
pre.code.long { font-size: 7.7pt; }
.out { margin: -1mm 0 3.2mm; border: 1px solid #cfe3d3; border-left: 3px solid #2e8b57; border-radius: 4px; background: #f3faf5; }
.out .outlabel { font-size: 7pt; text-transform: uppercase; letter-spacing: .1em; color: #2e7a4f; padding: 1.2mm 3.2mm 0; }
.out pre { font-size: 8.4pt; line-height: 1.42; padding: 0.8mm 3.2mm 2.4mm; color: #1d3b2a; }
.pulse .kw { color: #8a2be2; font-weight: 600; } .pulse .safe { color: #c0263a; font-weight: 700; }
.pulse .ty { color: #0b7285; } .pulse .un { color: #b35900; } .pulse .fn { color: #1f5fbf; }
.pulse .num { color: #b35900; } .pulse .str { color: #2b7a0b; } .com, .pulse .com { color: #6a737d; font-style: italic; }
table { border-collapse: collapse; width: 100%; margin: 2mm 0 3.5mm; font-size: 8.8pt; break-inside: auto; }
th { background: #eef1f5; text-align: left; font-weight: 600; }
th, td { border: 1px solid #d5dae0; padding: 1.3mm 2mm; vertical-align: top; }
tr { break-inside: avoid; }
td code, th code { font-size: 0.92em; }
figure { margin: 4mm 0 5mm; break-inside: avoid; text-align: center; }
figure img { max-width: 100%; max-height: 120mm; border: 1px solid #c9ced6; border-radius: 6px; box-shadow: 0 1px 4px rgba(0,0,0,.18); }
figure.phone img { max-height: 135mm; }
figcaption { font-size: 8.6pt; color: #4a5560; margin-top: 2mm; font-style: italic; }
.noshot { border: 1px dashed #aab; padding: 18mm 4mm; color: #778; font-family: sans-serif; }
hr { border: 0; border-top: 1px solid #d5dae0; margin: 4mm 0; }

.front { break-after: page; }
.front h1 { font-size: 20pt; margin: 0 0 6mm; }
.front .small { font-size: 9pt; color: #4a5560; }
.toc { break-before: page; }
.toc h1 { font-size: 21pt; margin: 0 0 5mm; border-bottom: 2.5px solid #c0263a; padding-bottom: 3mm; }
.toc .row { display: flex; align-items: baseline; font-size: 9pt; line-height: 1.5; }
.toc .row a { color: #1b1f24; }
.toc .row .lead { flex: 1; border-bottom: 0.6px solid #c9ced6; margin: 0 1.5mm; transform: translateY(-1mm);  /* dotted lines make Chromium draw every dot on every page */ }
.toc .row .pg { min-width: 7mm; text-align: right; font-variant-numeric: tabular-nums; }
.toc .part { font-weight: 700; font-size: 10.5pt; margin-top: 4mm; color: #c0263a; }
.toc .ch { font-weight: 600; margin-top: 1.4mm; }
.toc .sec { padding-left: 7mm; color: #3a434c; }
.partpage { break-before: page; break-after: page; padding-top: 70mm; text-align: center; }
.partpage .pname { font-size: 13pt; letter-spacing: .2em; text-transform: uppercase; color: #c0263a; }
.partpage .ptitle { font-size: 28pt; font-weight: 700; margin-top: 4mm; color: #12161b; }
.partpage .plist { margin: 12mm auto 0; font-size: 10.5pt; color: #4a5560; line-height: 1.8; }
"""

COVER_CSS = r"""
@page { size: A4; margin: 0; }
html, body { margin: 0; height: 100%; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
body { font-family: "DejaVu Sans", Arial, sans-serif; }
.cover { width: 210mm; height: 296mm; background: linear-gradient(160deg, #13202e 0%, #1d3347 55%, #7a1626 100%);
  color: #fff; padding: 34mm 22mm 20mm; position: relative; overflow: hidden; }
.beat { position: absolute; left: 0; right: 0; top: 118mm; opacity: .35; }
.kicker { letter-spacing: .3em; font-size: 11pt; text-transform: uppercase; color: #ff9aa8; }
h1 { font-size: 58pt; margin: 6mm 0 2mm; line-height: 1; }
.sub { font-size: 17pt; color: #d8e2ec; }
.code { position: absolute; left: 22mm; right: 22mm; top: 160mm; background: rgba(8,14,22,.72); border: 1px solid rgba(255,255,255,.16);
  border-radius: 8px; padding: 6mm 7mm; font-family: "DejaVu Sans Mono", monospace; font-size: 10.5pt; line-height: 1.55; white-space: pre; color: #e6edf3; }
.code .kw { color: #d2a8ff; } .code .safe { color: #ff7b8a; font-weight: 700; } .code .un, .code .num { color: #ffa657; }
.code .str { color: #a5d6a7; } .code .com { color: #8b98a5; font-style: italic; } .code .fn { color: #79c0ff; } .code .ty { color: #56d4dd; }
.foot { position: absolute; left: 22mm; right: 22mm; bottom: 20mm; display: flex; justify-content: space-between; font-size: 10pt; color: #c3cfda; }
"""

COVER_CODE = """// Every dose checked before it is given
class Child {
    confidential name: Text;
    weight: kg limit 0.5 kg..150 kg;
}

function paracetamol(c: Child): mg {
    let dose = c.weight * 15 mg/kg;
    require dose <= 1000 mg else "above the adult maximum";
    return round(dose);
}"""


def cover_html(pages: int | str) -> str:
    beat = ('<svg class="beat" viewBox="0 0 800 120" preserveAspectRatio="none" width="100%" height="120">'
            '<polyline fill="none" stroke="#ff5a6e" stroke-width="4" points="0,70 250,70 290,70 310,20 335,115 '
            '360,40 380,70 430,70 800,70"/></svg>')
    return (f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>{TITLE}</title><style>{COVER_CSS}</style>"
            f"</head><body><div class='cover'><div class='kicker'>Notes for learners and clinicians</div>"
            f"<h1>{TITLE}</h1><div class='sub'>{SUBTITLE}</div>{beat}"
            f"<div class='code'>{highlight_pulse(COVER_CODE)}</div>"
            f"<div class='foot'><span>Pulse {version()} &middot; {nice_date(build_date())}</span>"
            f"<span>{pages} pages &middot; made from the Pulse docs</span></div></div></body></html>")


def body_html(parts: list[dict], chapters: list[dict], about: tuple[str, list],
              pages: dict[str, int] | None = None) -> str:
    """The book after the cover: title page, contents, About, then every part and chapter."""
    pages = pages or {}

    def pg(anchor: str) -> str:
        return str(pages.get(anchor, "000"))

    def row(cls: str, anchor: str, text: str) -> str:
        return (f'<div class="row {cls}"><a href="#{anchor}">{text}</a><span class="lead"></span>'
                f'<span class="pg">{pg(anchor)}</span></div>')
    toc = [row("ch", "about", "About")]
    for part in parts:
        toc.append(row("part", part["id"], html.escape(f"{part['name']}: {part['title']}")))
        for ch in part["chapters"]:
            toc.append(row("ch", ch["id"], html.escape(f"{ch['label']} {ch['number']}: ") + inline(ch["title"], Ctx("", ""))))
            for i, (sid, stitle) in enumerate(ch["sections"], 1):
                toc.append(row("sec", sid, f"Section {ch['number']}.{i}: " + inline(stitle, Ctx("", ""))))
    front = (f"<section class='front'><h1>{TITLE}</h1><p><strong>{SUBTITLE}</strong></p>"
             f"<p>Pulse {version()}, {nice_date(build_date())}.</p>"
             "<p>This book is made automatically from the documentation in the Pulse repository, "
             "github.com/Joysilas389/Pulse-Lang, each time Pulse or Argon changes. The newest copy is at "
             "<a href='https://joysilas389.github.io/Pulse-Lang/pulse-notes.pdf'>"
             "joysilas389.github.io/Pulse-Lang/pulse-notes.pdf</a>.</p>"
             "<p class='small'>Pulse is a research and teaching language. It is not a medical device and has not "
             "been validated for clinical use. The programs in this book are examples for learning, not clinical "
             "advice: doses, thresholds and rules must come from your own local guidance. The book is provided "
             "as is, without warranty of any kind. Pulse and this book are open source under the Apache License "
             "2.0.</p></section>")
    out = [front, "<nav class='toc'><h1>Contents</h1>", "\n".join(toc), "</nav>",
           f"<section class='chapter' id='about'><h1>About</h1>{about[0]}</section>"]
    for part in parts:
        listing = "<br>".join(html.escape(f"{c['label']} {c['number']}: ") + inline(c["title"], Ctx("", ""))
                              for c in part["chapters"])
        out.append(f"<section class='partpage' id='{part['id']}'><div class='pname'>{part['name']}</div>"
                   f"<div class='ptitle'>{html.escape(part['title'])}</div><div class='plist'>{listing}</div></section>")
        for ch in part["chapters"]:
            head = (f"<h1><span class='chnum'>{ch['label']} {ch['number']}</span>{inline(ch['title'], Ctx('', ''))}</h1>")
            out.append(f"<section class='chapter' id='{ch['id']}'>{head}{ch['html']}</section>")
    return (f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>{TITLE}</title>"
            f"<style>{CSS}</style></head><body>{''.join(out)}</body></html>")


def anchors(parts: list[dict]) -> list[str]:
    found = ["about"]
    for part in parts:
        found.append(part["id"])
        for ch in part["chapters"]:
            found.append(ch["id"])
            found.extend(sid for sid, _ in ch["sections"])
    return found


# ---- printing -------------------------------------------------------------------------------

def node(script: str, *args: str) -> None:
    path = os.path.join(ROOT, "tools", "book", script)
    res = subprocess.run(["node", path, *args], cwd=ROOT)
    if res.returncode:
        sys.exit(f"build_book: {script} failed")


def print_pdf(html_path: str, pdf_path: str, footer: str | None) -> None:
    opts = {"html": html_path, "pdf": pdf_path}
    if footer:
        opts["footer"] = footer
    node("print.cjs", json.dumps(opts))


def page_of_anchors(pdf_path: str) -> dict[str, int]:
    """Which page (counting from 1) each named destination is on."""
    from pypdf import PdfReader
    reader = PdfReader(pdf_path)
    found = {}
    for name, dest in reader.named_destinations.items():
        try:
            found[str(name).lstrip("/")] = reader.get_destination_page_number(dest) + 1
        except Exception:   # noqa: BLE001 - a destination pypdf cannot place is just left out
            continue
    return found


def plain(text: str) -> str:
    return re.sub(r"[`*]", "", text)


def add_bookmarks(writer, parts: list[dict], pages: dict[str, int]) -> None:
    """PDF bookmarks: parts, chapters and sections. Page n of the body is page n + 1 of the book
    (the cover comes first), which is index n counting from 0."""
    writer.add_outline_item("Cover", 0)
    writer.add_outline_item("Contents", 2)
    writer.add_outline_item("About", pages["about"])
    for part in parts:
        top = writer.add_outline_item(f"{part['name']}: {part['title']}", pages[part["id"]])
        for ch in part["chapters"]:
            item = writer.add_outline_item(f"{ch['label']} {ch['number']}: {plain(ch['title'])}", pages[ch["id"]],
                                           parent=top)
            for i, (sid, stitle) in enumerate(ch["sections"], 1):
                writer.add_outline_item(f"{ch['number']}.{i} {plain(stitle)}", pages[sid], parent=item)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default=os.path.join(ROOT, "pulse-notes.pdf"))
    ap.add_argument("--shots", help="a folder of screenshots already taken (skips taking them)")
    ap.add_argument("--no-shots", action="store_true", help="leave the Argon pictures out")
    ap.add_argument("--html-only", action="store_true", help="write the book as HTML (next to --out) and stop")
    args = ap.parse_args(argv)

    work = tempfile.mkdtemp(prefix="pulse-book-")
    try:
        shots: dict[str, str] = {}
        if not args.html_only and not args.no_shots:
            shot_dir = args.shots or os.path.join(work, "shots")
            if not args.shots:
                os.makedirs(shot_dir, exist_ok=True)
                node("shots.cjs", json.dumps({"out": shot_dir, "python": sys.executable, "root": ROOT}))
            for pic in glob.glob(os.path.join(shot_dir, "*.jpg")) + glob.glob(os.path.join(shot_dir, "*.png")):
                shots[os.path.splitext(os.path.basename(pic))[0]] = "file://" + os.path.abspath(pic)
        parts, chapters = build_chapters(shots)
        about = about_html(shots)
        if args.html_only:
            out = os.path.splitext(args.out)[0] + ".html"
            with open(out, "w", encoding="utf-8") as fh:
                fh.write(body_html(parts, chapters, about))
            print(f"build_book: wrote {out} ({len(chapters)} chapters)")
            return 0

        footer = f"{TITLE} &middot; Pulse {version()}"
        body_path, body_pdf = os.path.join(work, "body.html"), os.path.join(work, "body.pdf")
        pages: dict[str, int] = {}
        for attempt in range(3):          # print, read the pages back, fill the contents, repeat
            with open(body_path, "w", encoding="utf-8") as fh:
                fh.write(body_html(parts, chapters, about, pages))
            print_pdf(body_path, body_pdf, footer)
            found = page_of_anchors(body_pdf)
            missing = [a for a in anchors(parts) if a not in found]
            if missing:
                sys.exit(f"build_book: {len(missing)} sections have no page, e.g. {missing[:3]}")
            if found == pages:
                break
            pages = found
        else:
            print("build_book: the contents' page numbers did not settle; using the last print", file=sys.stderr)

        from pypdf import PdfReader, PdfWriter
        total = len(PdfReader(body_pdf).pages) + 1
        cover_path, cover_pdf = os.path.join(work, "cover.html"), os.path.join(work, "cover.pdf")
        with open(cover_path, "w", encoding="utf-8") as fh:
            fh.write(cover_html(total))
        print_pdf(cover_path, cover_pdf, None)
        writer = PdfWriter()
        writer.append(cover_pdf)
        writer.append(body_pdf)
        add_bookmarks(writer, parts, pages)
        writer.add_metadata({"/Title": f"{TITLE}: {SUBTITLE}", "/Subject": f"Pulse {version()}",
                             "/Author": "The Pulse project", "/Creator": "tools/build_book.py"})
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "wb") as fh:
            writer.write(fh)
        n_sections = sum(len(c["sections"]) for c in chapters)
        print(f"build_book: wrote {args.out}: {total} pages, {len(chapters)} chapters, {n_sections} sections, "
              f"{len(shots)} pictures")
        return 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
