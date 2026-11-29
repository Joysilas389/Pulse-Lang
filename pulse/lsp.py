"""The Pulse language server: `pulse lsp`.

Speaks the Language Server Protocol over standard input and output, so any editor with LSP
support (VS Code, Neovim, JetBrains, Sublime Text, Zed, Emacs, Helix) gets Pulse's checks
while you type: errors and warnings, hover, go to definition, find all uses, highlight uses,
rename, an outline, completion after a dot, quick fixes and formatting.

Only the Python standard library is used.
"""
from __future__ import annotations

import json
import os
import sys
import threading
from urllib.parse import quote, unquote, urlparse
from urllib.request import pathname2url, url2pathname

from . import __version__
from .lang import Analysis, norm

SEVERITY = {"error": 1, "warning": 2}
SYMBOL_KIND = {"class": 5, "method": 6, "field": 8, "confidential field": 8, "function": 12, "agent function": 6,
               "protocol function": 6, "agent": 5, "enum": 10, "enum value": 22, "protocol": 11, "type": 26,
               "department": 22, "event": 24, "constraint": 6, "review": 6, "test": 12, "variable": 13,
               "parameter": 13}
COMPLETION_KIND = {"field": 5, "action": 2, "method": 2, "value": 20, "enum": 13, "function": 3, "class": 7,
                   "keyword": 14, "unit": 11, "variable": 6, "module": 9}


def uri_to_path(uri: str) -> str:
    u = urlparse(uri)
    if u.scheme != "file":
        return uri
    path = url2pathname(unquote(u.path))
    if os.name == "nt" and len(path) > 2 and path[0] == "\\" and path[2] == ":":
        path = path[1:]
    if u.netloc and os.name == "nt":
        path = "\\\\" + u.netloc + path
    return path


def path_to_uri(path: str) -> str:
    path = os.path.abspath(path)
    return "file://" + (pathname2url(path) if os.name == "nt" else quote(path))


def utf16_col(line_text: str, col1: int) -> int:
    """Pulse 1-based character column -> LSP 0-based UTF-16 offset."""
    prefix = line_text[:max(col1 - 1, 0)]
    return len(prefix.encode("utf-16-le")) // 2


def char_col(line_text: str, u16: int) -> int:
    """LSP 0-based UTF-16 offset -> Pulse 1-based character column."""
    n = 0
    for i, ch in enumerate(line_text):
        if n >= u16:
            return i + 1
        n += 2 if ord(ch) > 0xFFFF else 1
    return len(line_text) + 1


class Server:
    def __init__(self, inp=None, out=None):
        self.inp = inp or sys.stdin.buffer
        self.out = out or sys.stdout.buffer
        self.docs: dict = {}          # uri -> text
        self.analyses: dict = {}      # uri -> Analysis (latest)
        self.good: dict = {}          # uri -> last Analysis that could be parsed
        self.lock = threading.Lock()
        self.shutdown = False
        self.timers: dict = {}

    # ---- transport ----------------------------------------------------------
    def read(self):
        headers = {}
        while True:
            line = self.inp.readline()
            if not line:
                return None
            line = line.decode("ascii", errors="replace").strip()
            if not line:
                break
            k, _, v = line.partition(":")
            headers[k.strip().lower()] = v.strip()
        n = int(headers.get("content-length", 0))
        body = self.inp.read(n)
        return json.loads(body.decode("utf-8"))

    def send(self, msg: dict) -> None:
        data = json.dumps(msg, ensure_ascii=False).encode("utf-8")
        with self.lock:
            self.out.write(f"Content-Length: {len(data)}\r\n\r\n".encode("ascii") + data)
            self.out.flush()

    def respond(self, mid, result=None, error=None) -> None:
        msg = {"jsonrpc": "2.0", "id": mid}
        if error is not None:
            msg["error"] = error
        else:
            msg["result"] = result
        self.send(msg)

    def notify(self, method: str, params: dict) -> None:
        self.send({"jsonrpc": "2.0", "method": method, "params": params})

    def serve(self) -> int:
        while True:
            msg = self.read()
            if msg is None:
                return 0 if self.shutdown else 1
            method, mid = msg.get("method"), msg.get("id")
            if method == "exit":
                return 0 if self.shutdown else 1
            try:
                result = self.dispatch(method, msg.get("params") or {})
                if mid is not None and method is not None:
                    self.respond(mid, result)
            except ValueError as e:
                if mid is not None:
                    self.respond(mid, error={"code": -32803, "message": str(e)})
            except LookupError:
                if mid is not None:
                    self.respond(mid, error={"code": -32601, "message": f"unknown method {method}"})
            except Exception as e:  # noqa: BLE001 - one bad request must not end the session
                if mid is not None:
                    self.respond(mid, error={"code": -32603, "message": f"{type(e).__name__}: {e}"})

    # ---- documents ----------------------------------------------------------
    def analysis(self, uri: str) -> Analysis | None:
        an = self.analyses.get(uri)
        if an is None:
            text = self.docs.get(uri)
            if text is None:
                path = uri_to_path(uri)
                try:
                    with open(path, encoding="utf-8") as fh:
                        text = fh.read()
                except OSError:
                    return None
            an = self.update(uri, text, publish=False)
        if an.prog is None or an.syms is None:
            return self.good.get(uri, an)
        return an

    def update(self, uri: str, text: str, publish: bool = True) -> Analysis:
        self.docs[uri] = text
        an = Analysis(text, uri_to_path(uri))
        self.analyses[uri] = an
        if an.prog is not None and an.syms is not None:
            self.good[uri] = an
        if publish:
            self.publish(uri, an)
        return an

    def publish(self, uri: str, an: Analysis) -> None:
        mine = norm(uri_to_path(uri))
        diags = []
        for d in an.diagnostics:
            if d.file != mine:
                continue
            diags.append(self.lsp_diag(an, d))
        # errors in imported files are shown on the import line of this file
        for d in an.diagnostics:
            if d.file != mine and d.severity == "error":
                diags.append({"range": self.range(an, mine, 1, 1, 0), "severity": 1, "source": "pulse",
                              "code": d.kind, "message": f"in {os.path.basename(d.file)}:{d.line}: {d.message}"})
                break
        self.notify("textDocument/publishDiagnostics", {"uri": uri, "diagnostics": diags})

    def lsp_diag(self, an: Analysis, d) -> dict:
        lines = an.lines(d.file)
        text = lines[d.line - 1] if 1 <= d.line <= len(lines) else ""
        length = 1
        i = max(d.col - 1, 0)
        while i + length < len(text) and (text[i + length].isalnum() or text[i + length] in "_"):
            length += 1
        msg = d.message + (f"\nhint: {d.hint}" if d.hint else "")
        return {"range": self.range(an, d.file, d.line, d.col, length),
                "severity": SEVERITY.get(d.severity, 1), "source": "pulse", "code": d.kind, "message": msg,
                "codeDescription": {"href": "https://github.com/Joysilas389/Pulse-Lang/blob/main/docs/guide/"
                                    "23-error-reference.md#" + d.kind.lower()}}

    # ---- positions ----------------------------------------------------------
    def range(self, an: Analysis, file: str, line: int, col: int, length: int) -> dict:
        lines = an.lines(file)
        text = lines[line - 1] if 1 <= line <= len(lines) else ""
        return {"start": {"line": line - 1, "character": utf16_col(text, col)},
                "end": {"line": line - 1, "character": utf16_col(text, col + length)}}

    def uri_for(self, file: str) -> str:
        """The URI the editor used for this file, if it opened it (on Windows the editor's spelling,
        such as a short 8.3 name or a drive letter's case, can differ from the resolved path)."""
        target = norm(file)
        for u in list(self.docs):
            if norm(uri_to_path(u)) == target:
                return u
        return path_to_uri(file)

    def loc(self, an: Analysis, loc) -> dict:
        return {"uri": self.uri_for(loc.file), "range": self.range(an, loc.file, loc.line, loc.col, loc.length)}

    def pos(self, an: Analysis, uri: str, p: dict) -> tuple:
        file = norm(uri_to_path(uri))
        lines = an.lines(file)
        line = p["line"] + 1
        text = lines[line - 1] if 1 <= line <= len(lines) else ""
        return file, line, char_col(text, p["character"])

    # ---- requests -----------------------------------------------------------
    def dispatch(self, method: str, p: dict):
        if method == "initialize":
            return {"capabilities": {
                "textDocumentSync": {"openClose": True, "change": 1, "save": {"includeText": False}},
                "hoverProvider": True, "definitionProvider": True, "referencesProvider": True,
                "documentHighlightProvider": True, "documentSymbolProvider": True,
                "renameProvider": {"prepareProvider": True},
                "codeActionProvider": {"codeActionKinds": ["quickfix"]},
                "completionProvider": {"triggerCharacters": ["."]},
                "documentFormattingProvider": True},
                "serverInfo": {"name": "pulse", "version": __version__}}
        if method in ("initialized", "$/cancelRequest", "$/setTrace", "workspace/didChangeConfiguration",
                      "workspace/didChangeWatchedFiles", "textDocument/didSave", "textDocument/willSave"):
            if method == "textDocument/didSave":
                uri = p["textDocument"]["uri"]
                if uri in self.docs:
                    self.update(uri, self.docs[uri])
            return None
        if method == "shutdown":
            self.shutdown = True
            return None
        if method == "textDocument/didOpen":
            td = p["textDocument"]
            self.update(td["uri"], td["text"])
            return None
        if method == "textDocument/didChange":
            uri = p["textDocument"]["uri"]
            changes = p.get("contentChanges") or []
            if changes:
                self.update(uri, changes[-1]["text"])
            return None
        if method == "textDocument/didClose":
            uri = p["textDocument"]["uri"]
            for d in (self.docs, self.analyses, self.good):
                d.pop(uri, None)
            self.notify("textDocument/publishDiagnostics", {"uri": uri, "diagnostics": []})
            return None
        uri = (p.get("textDocument") or {}).get("uri")
        an = self.analysis(uri) if uri else None
        if method == "textDocument/definition":
            if an is None:
                return None
            loc = an.definition(*self.pos(an, uri, p["position"]))
            return self.loc(an, loc) if loc else None
        if method == "textDocument/references":
            if an is None:
                return []
            incl = (p.get("context") or {}).get("includeDeclaration", True)
            return [self.loc(an, l) for l in an.references(*self.pos(an, uri, p["position"]), include_decl=incl)]
        if method == "textDocument/documentHighlight":
            if an is None:
                return []
            file = norm(uri_to_path(uri))
            return [{"range": self.loc(an, l)["range"]} for l in an.references(*self.pos(an, uri, p["position"]))
                    if l.file == file]
        if method == "textDocument/prepareRename":
            if an is None:
                return None
            hit = an.at(*self.pos(an, uri, p["position"]))
            if hit is None:
                return None
            sym = an.symbols.get(hit[0])
            if sym is None or sym.library:
                raise ValueError("this name can't be renamed (it is built in, or comes from a library)")
            return {"range": self.loc(an, hit[1])["range"], "placeholder": sym.name}
        if method == "textDocument/rename":
            if an is None:
                return None
            r = an.rename(*self.pos(an, uri, p["position"]), p["newName"])
            if "error" in r:
                raise ValueError(r["error"])
            changes = {}
            for file, locs in r["edits"].items():
                changes[self.uri_for(file)] = [{"range": self.range(an, l.file, l.line, l.col, l.length),
                                               "newText": p["newName"]} for l in locs]
            return {"changes": changes}
        if method == "textDocument/documentSymbol":
            if an is None:
                return []
            return [self.symbol(an, s) for s in an.outline(uri_to_path(uri))]
        if method == "textDocument/hover":
            return self.hover(an, uri, p["position"]) if an else None
        if method == "textDocument/completion":
            return self.completion(an, uri, p["position"]) if an else []
        if method == "textDocument/codeAction":
            return self.code_actions(an, uri, p) if an else []
        if method == "textDocument/formatting":
            return self.formatting(uri)
        raise LookupError(method)

    def symbol(self, an: Analysis, s) -> dict:
        r = self.range(an, s.decl.file, s.decl.line, s.decl.col, s.decl.length)
        out = {"name": s.name, "kind": SYMBOL_KIND.get(s.kind, 13), "range": r, "selectionRange": r,
               "detail": s.detail or s.kind}
        kids = [c for c in s.children if c.decl is not None]
        if kids:
            out["children"] = [self.symbol(an, c) for c in kids]
        return out

    def offset(self, text: str, line: int, col: int) -> int:
        lines = text.split("\n")
        return sum(len(l) + 1 for l in lines[:line - 1]) + col - 1

    def hover(self, an: Analysis, uri: str, position: dict):
        from .argon.complete import hover
        from .packages import library_root
        file, line, col = self.pos(an, uri, position)
        text = self.docs.get(uri, an.source)
        path = uri_to_path(uri)
        h = hover((an.prog, an.syms), path, text, self.offset(text, line, col),
                  library_root(os.path.dirname(path) or "."))
        lines = []
        if h.get("text"):
            lines.append("```pulse\n" + h["text"] + "\n```")
        sym = an.symbol_at(file, line, col)
        if sym is not None and sym.decl is not None:
            where = os.path.basename(sym.decl.file)
            lines.append(f"*{sym.kind}*" + (f" in {sym.container}" if sym.container else "")
                         + f", declared at {where}:{sym.decl.line}")
        if not lines:
            return None
        return {"contents": {"kind": "markdown", "value": "\n\n".join(lines)}}

    def completion(self, an: Analysis, uri: str, position: dict):
        from .argon.complete import complete
        from .packages import library_root
        from .lexer import KEYWORDS
        _, line, col = self.pos(an, uri, position)
        text = self.docs.get(uri, an.source)
        off = self.offset(text, line, col)
        path = uri_to_path(uri)
        if off > 0 and (text[off - 1] == "." or text[:off].rstrip("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_0123456789").endswith(".")):
            r = complete((an.prog, an.syms), path, text, off, library_root(os.path.dirname(path) or "."))
            return [{"label": it["label"], "kind": COMPLETION_KIND.get(it["kind"], 1), "detail": it["detail"],
                     "insertText": it["insert"], "sortText": f"{it.get('rank', 0):02d}{it['label']}"}
                    for it in r.get("items", [])]
        items = {}
        for s in an.symbols.values():
            if s.kind in ("class", "function", "agent", "enum", "protocol", "type", "variable", "parameter",
                          "department"):
                items.setdefault(s.name, {"label": s.name, "kind": COMPLETION_KIND.get(s.kind, 6),
                                          "detail": s.detail or s.kind})
        from .checker import BUILTINS
        for b in sorted(BUILTINS):
            items.setdefault(b, {"label": b, "kind": 3, "detail": "built-in function"})
        for k in sorted(KEYWORDS):
            items.setdefault(k, {"label": k, "kind": 14, "detail": "keyword"})
        return list(items.values())

    def code_actions(self, an: Analysis, uri: str, p: dict):
        file = norm(uri_to_path(uri))
        want = p.get("context", {}).get("diagnostics", [])
        start, end = p["range"]["start"]["line"] + 1, p["range"]["end"]["line"] + 1
        out = []
        for d in an.diagnostics:
            if d.file != file or not (start <= d.line <= end):
                continue
            ld = self.lsp_diag(an, d)
            for fx in an.quick_fixes(d):
                edit = {"range": self.range(an, fx.file, fx.line, fx.col, fx.length), "newText": fx.new_text}
                out.append({"title": fx.title, "kind": "quickfix", "isPreferred": fx.preferred,
                            "diagnostics": [ld], "edit": {"changes": {self.uri_for(fx.file): [edit]}}})
        del want
        return out

    def formatting(self, uri: str):
        from .fmt import format_source, same_tokens
        text = self.docs.get(uri)
        if text is None:
            return []
        new = format_source(text)
        if new == text or not same_tokens(text, new):
            return []
        lines = text.split("\n")
        return [{"range": {"start": {"line": 0, "character": 0},
                           "end": {"line": len(lines), "character": 0}}, "newText": new}]


def main() -> int:
    return Server().serve()


if __name__ == "__main__":
    sys.exit(main())
