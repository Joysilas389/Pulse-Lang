"""Lexer: turns .pulse source text into a list of tokens."""
from __future__ import annotations

from dataclasses import dataclass

from .errors import PulseError

KEYWORDS = {
    "import", "class", "inherits", "confidential", "limit", "action", "agent",
    "constraint", "require", "else", "let", "if", "for", "in", "return",
    "because", "true", "false", "and", "or", "not", "type", "self", "none",
}

# Longest first so that "..", "->", "==" win over single characters.
SYMBOLS = [
    "..", "->", "==", "!=", "<=", ">=",
    "+", "-", "*", "/", "^", "%", "<", ">", "=", "(", ")", "{", "}", "[", "]",
    ",", ":", ".",
]


@dataclass
class Token:
    kind: str     # NUMBER, STRING, IDENT, KEYWORD, SYMBOL, EOF
    value: str
    line: int
    col: int

    def __repr__(self) -> str:
        return f"{self.kind}({self.value!r})@{self.line}:{self.col}"


def tokenize(src: str) -> list[Token]:
    toks: list[Token] = []
    i, line, col = 0, 1, 1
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
            while i < n and src[i] != "\n":
                advance()
            continue
        if src.startswith("/*", i):
            sl, sc = line, col
            advance(2)
            while i < n and not src.startswith("*/", i):
                advance()
            if i >= n:
                raise PulseError("SyntaxError", "unterminated block comment", sl, sc)
            advance(2)
            continue
        sl, sc = line, col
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
        if c.isalpha() or c == "_":
            start = i
            while i < n and (src[i].isalnum() or src[i] == "_"):
                advance()
            word = src[start:i]
            toks.append(Token("KEYWORD" if word in KEYWORDS else "IDENT", word, sl, sc))
            continue
        if c == '"':
            advance()
            buf = []
            while i < n and src[i] != '"':
                if src[i] == "\n":
                    raise PulseError("SyntaxError", "unterminated string", sl, sc)
                if src[i] == "\\" and i + 1 < n:
                    esc = src[i + 1]
                    buf.append({"n": "\n", "t": "\t", '"': '"', "\\": "\\"}.get(esc, esc))
                    advance(2)
                    continue
                buf.append(src[i])
                advance()
            if i >= n:
                raise PulseError("SyntaxError", "unterminated string", sl, sc)
            advance()
            toks.append(Token("STRING", "".join(buf), sl, sc))
            continue
        for sym in SYMBOLS:
            if src.startswith(sym, i):
                advance(len(sym))
                toks.append(Token("SYMBOL", sym, sl, sc))
                break
        else:
            raise PulseError("SyntaxError", f"unexpected character {c!r}", sl, sc)
    toks.append(Token("EOF", "", line, col))
    return toks
