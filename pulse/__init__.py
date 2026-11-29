"""Pulse: a prototype domain-specific language for clinical software and medical AI agents."""
from __future__ import annotations

import os

from . import ast as A
from .checker import check
from .errors import CompileErrors, Diagnostic, PulseError
from .interpreter import Interpreter
from .parser import parse

__version__ = "2.6.0"

_DECLS = (A.ClassDecl, A.AgentDecl, A.ActionDecl, A.TypeDecl, A.Import, A.FileImport, A.EnumDecl, A.TestDecl, A.DepartmentDecl, A.OnDecl, A.ProtocolDecl)


STD_MODULES = {"ehr"}       # import ehr;  -> pulse/lib/ehr.pulse


def _tag_file(node, path: str) -> None:
    """Record which file every AST node came from (for diagnostics)."""
    if isinstance(node, A.Node):
        node.file = path
        for v in vars(node).values():
            _tag_file(v, path)
    elif isinstance(node, (list, tuple)):
        for x in node:
            _tag_file(x, path)
    elif isinstance(node, dict):
        for x in node.values():
            _tag_file(x, path)


def _resolve_imports(prog: A.Program, base_dir: str, main_path: str | None, sources: dict,
                     seen: set, diags: list, lib_root: str | None = None) -> list:
    """Replace `import "file.pulse"` with that file's declarations (recursively, once per file).

    `import name;` loads a standard module (pulse/lib) or an installed library
    (<project>/pulse_modules/name, see pulse/packages.py)."""
    from .checker import KNOWN_MODULES
    from . import packages
    items = []
    for item in prog.items:
        lib_name = None
        if isinstance(item, A.Import) and item.path in STD_MODULES:
            target = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib", item.path + ".pulse")
        elif isinstance(item, A.Import) and item.path not in KNOWN_MODULES and "." not in item.path:
            target = packages.library_main(lib_root, item.path) if lib_root else None
            if target is None:
                file = getattr(item, "file", main_path)
                diags.append(Diagnostic("ImportError", f"library '{item.path}' is not installed", item.line, item.col,
                                        f"install it with: pulse install {item.path}  (see all with: pulse libs)",
                                        file=file))
                continue
            lib_name = item.path
        elif not isinstance(item, A.FileImport):
            items.append(item)
            continue
        else:
            target = os.path.normpath(os.path.join(base_dir, item.path))
        if not target.endswith(".pulse"):
            target += ".pulse"
        file = getattr(item, "file", main_path)
        if target in seen:
            continue
        seen.add(target)
        try:
            with open(target, encoding="utf-8") as fh:
                src = fh.read()
        except OSError:
            diags.append(Diagnostic("ImportError", f"cannot find '{item.path}'", item.line, item.col,
                                    f"looked for {target}", file=file))
            continue
        try:
            shown = os.path.relpath(target)
        except ValueError:              # Windows: the file is on another drive than the folder
            shown = os.path.abspath(target)
        sources[shown] = src
        try:
            sub = parse(src)
        except PulseError as e:
            e.diag.file = shown
            diags.append(e.diag)
            continue
        _tag_file(sub, shown)
        for s in sub.items:
            if not isinstance(s, _DECLS) and not (isinstance(s, A.Let) and s.const):
                diags.append(Diagnostic("ImportError",
                                        "imported files may only contain declarations "
                                        "(class, agent, action, type, import)",
                                        s.line, s.col, "move this statement into the main program", file=shown))
                break
        if isinstance(item, A.Import):
            for s in sub.items:
                if lib_name:
                    s.library = lib_name
                else:
                    s.stdlib = item.path
        items.extend(_resolve_imports(sub, os.path.dirname(target), main_path, sources, seen, diags, lib_root))
    return items


# Built in when a program declares departments: one referral or handover between them.
REFERRAL_CLASS = """
class Referral {
    String patient;
    String kind;
    String from;
    String to;
    String reason;
    String status = "open";
    String sent_by = "";
    String handled_by = "";
    String note = "";
    Date sent;
}
"""


# Always available: one alert raised with alert(...).
ALERT_CLASS = """
class Alert {
    String message;
    String level;
    String key = "";
    String status = "active";
    Number at_hours = 0;
}
"""


def _builtin(src: str) -> list:
    items = parse(src).items
    for i in items:
        i.builtin = True
    return items


def compile_for_tools(src: str, path: str | None = None, sources: dict | None = None,
                      lib_root: str | None = None):
    """Parse and verify without raising: (program | None, symbols | None, diagnostics).

    Editor tools (the language server, Argon) use this so that go-to-definition and hover keep
    working while the program still has errors. `program` is None only if it can't be parsed."""
    sources = sources if sources is not None else {}
    try:
        prog = parse(src)
    except PulseError as e:
        return None, None, [e.diag]
    diags: list = []
    if path is not None:
        sources[path] = src
        _tag_file(prog, path)
    base = os.path.dirname(os.path.abspath(path)) if path else os.getcwd()
    seen = {os.path.normpath(os.path.abspath(path))} if path else set()
    if lib_root is None:
        from .packages import library_root
        lib_root = library_root(base)
    prog.items = _resolve_imports(prog, base, path, sources, seen, diags, lib_root)
    if diags:
        return prog, None, diags
    if not any(isinstance(i, A.ClassDecl) and i.name == "Alert" for i in prog.items):
        prog.items = _builtin(ALERT_CLASS) + prog.items
    if any(isinstance(i, A.DepartmentDecl) for i in prog.items) and \
            not any(isinstance(i, A.ClassDecl) and i.name == "Referral" for i in prog.items):
        prog.items = _builtin(REFERRAL_CLASS) + prog.items
    diags, syms = check(prog)
    return prog, syms, diags


def compile_source(src: str, path: str | None = None, sources: dict | None = None, lib_root: str | None = None):
    """Parse and verify. Returns (program, symbols, warnings); raises CompileErrors on failure.

    `path` lets `import "other.pulse"` resolve relative to the file. Imported file
    contents are added to `sources` (file -> text) so errors can be shown in context.
    """
    prog, syms, diags = compile_for_tools(src, path, sources, lib_root)
    if prog is None or syms is None:
        raise CompileErrors(diags)
    errors = [d for d in diags if d.severity == "error"]
    warnings = [d for d in diags if d.severity == "warning"]
    if errors:
        raise CompileErrors(sorted(errors, key=lambda d: (d.file or "", d.line, d.col)) + warnings)
    return prog, syms, warnings


def run_source(src: str, out=print, path: str | None = None, user: dict | None = None):
    prog, syms, warnings = compile_source(src, path)
    Interpreter(syms, out, user=user).run(prog)
    return warnings
