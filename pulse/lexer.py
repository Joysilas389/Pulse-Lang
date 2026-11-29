"""Lexer: turns .pulse source text into a list of tokens."""
from __future__ import annotations

import re
from dataclasses import dataclass

from .errors import PulseError

_REGEX_COUNT = re.compile(r"\{[0-9]+(,[0-9]*)?\}")

KEYWORDS = {
    "import", "class", "inherits", "confidential", "limit", "action", "agent",
    "constraint", "require", "else", "let", "if", "for", "in", "return",
    "because", "true", "false", "and", "or", "not", "type", "self", "none",
    "while", "break", "continue", "review", "object",
    # Java / PHP style (v1.0)
    "function", "var", "foreach", "try", "catch", "finally", "throw", "null", "this", "elseif",
}

# Longest first so that "..", "->", "==" win over single characters.
SYMBOLS = [
    "===", "!==", "..<", "=>", "::", "|>",
    "..", "->", "==", "!=", "<=", ">=", "&&", "||", "++", "--", "+=", "-=", "*=", "/=",
    "!", ";", "?",
    "+", "-", "*", "/", "^", "%", "<", ">", "=", "(", ")", "{", "}", "[", "]",
    ",", ":", ".",
]


@dataclass
class Token:
    kind: str     # NUMBER, STRING, ISTRING, IDENT, KEYWORD, SYMBOL, EOF
    value: object  # str, or for ISTRING a list of ("text", s) / ("expr", src, line, col)
    line: int
    col: int
    doc: str | None = None     # a /** ... */ or /// comment just before this token

    def __repr__(self) -> str:
        return f"{self.kind}({self.value!r})@{self.line}:{self.col}"


def tokenize(src: str) -> list[Token]:
    toks: list[Token] = []
    i, line, col = 0, 1, 1
    pending_doc: list = []
    doc_at: dict = {}
    n = len(src)

    def advance(k: int = 1) -> None:
        nonlocal i, line, col
        for _ in range(k):
            if src[i] == "\n":
                line += 1
                col = 1
            else:
                col += 1
            i += 1

    while i < n:
        c = src[i]
        if c in " \t\r\n":
            advance()
            continue
        if src.startswith("//", i):
            start = i
            while i < n and src[i] != "\n":
                advance()
            if src.startswith("///", start):
                pending_doc.append(src[start + 3:i].strip())
            continue
        if src.startswith("/*", i):
            sl, sc = line, col
            start = i
            advance(2)
            while i < n and not src.startswith("*/", i):
                advance()
            if i >= n:
                raise PulseError("SyntaxError", "unterminated block comment", sl, sc)
            advance(2)
            if src.startswith("/**", start):
                body = src[start + 3:i - 2]
                pending_doc.append("\n".join(l.strip().lstrip("*").strip() for l in body.splitlines()).strip())
            continue
        sl, sc = line, col
        if pending_doc:
            doc_at[len(toks)] = "\n".join(pending_doc).strip()
            pending_doc = []
        if c.isdigit():
            start = i
            while i < n and src[i].isdigit():
                advance()
            # a '.' followed by a digit is a decimal point; '..' is a range
            if i + 1 < n and src[i] == "." and src[i + 1].isdigit():
                advance()
                while i < n and src[i].isdigit():
                    advance()
            toks.append(Token("NUMBER", src[start:i], sl, sc))
            continue
        if c == "$" and i + 1 < n and (src[i + 1].isalpha() or src[i + 1] == "_"):
            advance()          # PHP style: $name is the same as name
            c = src[i]
        if c.isalpha() or c == "_":
            start = i
            while i < n and (src[i].isalnum() or src[i] == "_"):
                advance()
            word = src[start:i]
            toks.append(Token("KEYWORD" if word in KEYWORDS else "IDENT", word, sl, sc))
            continue
        if c == "'":           # PHP style: single quotes are plain text, no {interpolation}
            advance()
            buf = []
            while i < n and src[i] != "'":      # may span lines, as in PHP (handy for HL7 messages)
                if src[i] == "\\" and i + 1 < n and src[i + 1] in "'\\":
                    advance()
                buf.append(src[i])
                advance()
            if i >= n:
                raise PulseError("SyntaxError", "unterminated string", sl, sc)
            advance()
            toks.append(Token("STRING", "".join(buf), sl, sc))
            continue
        if c == '"':
            advance()
            segments: list = []
            buf: list[str] = []
            while i < n and src[i] != '"':
                ch = src[i]
                if ch == "\n":
                    raise PulseError("SyntaxError", "unterminated string", sl, sc)
                if ch == "\\" and i + 1 < n:
                    esc = src[i + 1]
                    # like PHP: an unknown escape such as \d keeps its backslash (handy in patterns)
                    buf.append({"n": "\n", "r": "\r", "t": "\t", '"': '"', "\\": "\\", "{": "{", "}": "}", "$": "$"}.get(esc, "\\" + esc))
                    advance(2)
                    continue
                if ch == "{" and src.startswith("{{", i):
                    buf.append("{")
                    advance(2)
                    continue
                if ch == "}" and src.startswith("}}", i):
                    buf.append("}")
                    advance(2)
                    continue
                rep = _REGEX_COUNT.match(src, i) if ch == "{" else None
                if rep:
                    # {6} or {2,4} is a pattern repeat count, not interpolation
                    buf.append(rep.group(0))
                    advance(len(rep.group(0)))
                    continue
                if ch == "{":
                    # interpolation: "{expr}"
                    if buf:
                        segments.append(("text", "".join(buf)))
                        buf = []
                    advance()
                    el, ec = line, col
                    start, depth = i, 1
                    while i < n and src[i] != "\n":
                        if src[i] == "{":
                            depth += 1
                        elif src[i] == "}":
                            depth -= 1
                            if depth == 0:
                                break
                        elif src[i] == '"':
                            raise PulseError("SyntaxError", "strings are not allowed inside {...} interpolation",
                                             line, col)
                        advance()
                    if i >= n or src[i] != "}":
                        raise PulseError("SyntaxError", "missing '}' in string interpolation", el, ec - 1,
                                         "write {{ for a literal '{'")
                    expr_src = src[start:i]
                    if not expr_src.strip():
                        raise PulseError("SyntaxError", "empty {} in string", el, ec - 1,
                                         "write {{}} for literal braces")
                    segments.append(("expr", expr_src, el, ec))
                    advance()
                    continue
                if ch == "}":
                    raise PulseError("SyntaxError", "unmatched '}' in string", line, col, "write }} for a literal '}'")
                buf.append(ch)
                advance()
            if i >= n:
                raise PulseError("SyntaxError", "unterminated string", sl, sc)
            advance()
            if any(seg[0] == "expr" for seg in segments):
                if buf:
                    segments.append(("text", "".join(buf)))
                toks.append(Token("ISTRING", segments, sl, sc))
            else:
                text = "".join(seg[1] for seg in segments) + "".join(buf)
                toks.append(Token("STRING", text, sl, sc))
            continue
        for sym in SYMBOLS:
            if src.startswith(sym, i):
                advance(len(sym))
                toks.append(Token("SYMBOL", {"===": "==", "!==": "!="}.get(sym, sym), sl, sc))
                break
        else:
            raise PulseError("SyntaxError", f"unexpected character {c!r}", sl, sc)
    toks.append(Token("EOF", "", line, col))
    for k, doc in doc_at.items():
        if doc:
            toks[k].doc = doc
    return toks
