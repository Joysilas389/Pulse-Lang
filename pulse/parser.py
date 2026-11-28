"""Recursive-descent parser producing the AST in ``pulse.ast``."""
from __future__ import annotations

from . import ast as A
from .errors import PulseError, did_you_mean
from .lexer import Token, tokenize
from .units import UNITS, is_unit


class Parser:
    def __init__(self, tokens: list[Token]):
        self.toks = tokens
        self.i = 0

    # ---- helpers -------------------------------------------------------
    @property
    def tok(self) -> Token:
        return self.toks[self.i]

    def peek(self, k: int = 1) -> Token:
        return self.toks[min(self.i + k, len(self.toks) - 1)]

    def at(self, kind: str, value: str | None = None) -> bool:
        t = self.tok
        return t.kind == kind and (value is None or t.value == value)

    def at_sym(self, v: str) -> bool:
        return self.at("SYMBOL", v)

    def at_kw(self, v: str) -> bool:
        return self.at("KEYWORD", v)

    def next(self) -> Token:
        t = self.tok
        self.i += 1
        return t

    def expect(self, kind: str, value: str | None = None, what: str | None = None) -> Token:
        if not self.at(kind, value):
            t = self.tok
            want = what or (repr(value) if value else kind.lower())
            got = "end of file" if t.kind == "EOF" else repr(t.value)
            raise PulseError("SyntaxError", f"expected {want}, found {got}", t.line, t.col)
        return self.next()

    def sym(self, v: str) -> Token:
        return self.expect("SYMBOL", v)

    def kw(self, v: str) -> Token:
        return self.expect("KEYWORD", v)

    def ident(self, what: str = "a name") -> Token:
        return self.expect("IDENT", what=what)

    # ---- program -------------------------------------------------------
    def parse_program(self) -> A.Program:
        items = []
        while not self.at("EOF"):
            items.append(self.top_item())
        return A.Program(1, 1, items)

    def top_item(self):
        t = self.tok
        if self.at_kw("import"):
            self.next()
            if self.at("STRING"):
                return A.FileImport(t.line, t.col, self.next().value)
            parts = [self.ident("module name").value]
            while self.at_sym("."):
                self.next()
                parts.append(self.ident("module name").value)
            return A.Import(t.line, t.col, ".".join(parts))
        if self.at_kw("type"):
            self.next()
            name = self.ident("type name").value
            self.sym("=")
            return A.TypeDecl(t.line, t.col, name, self.type_ref())
        if self.at_kw("class"):
            return self.class_decl()
        if self.at_kw("agent"):
            return self.agent_decl()
        if self.at_kw("action"):
            return self.action_decl()
        return self.statement()

    def class_decl(self) -> A.ClassDecl:
        t = self.kw("class")
        name = self.ident("class name").value
        parent = None
        if self.at_kw("inherits"):
            self.next()
            parent = self.ident("parent class name").value
        self.sym("{")
        fields, methods = [], []
        while not self.at_sym("}"):
            if self.at_kw("action"):
                methods.append(self.action_decl())
            else:
                fields.append(self.field_decl())
        self.sym("}")
        return A.ClassDecl(t.line, t.col, name, parent, fields, methods)

    def field_decl(self) -> A.FieldDecl:
        t = self.tok
        conf = False
        if self.at_kw("confidential"):
            self.next()
            conf = True
        name_tok = self.ident("field name, 'confidential' or 'action'")
        self.sym(":")
        ty = self.type_ref()
        lo = hi = default = None
        if self.at_kw("limit"):
            self.next()
            lo = self.additive()
            self.sym("..")
            hi = self.additive()
        fhir = None
        for _ in range(2):          # 'fhir "<code>"' and '= default', in either order
            if self.tok.kind == "IDENT" and self.tok.value == "fhir" and fhir is None:
                self.next()
                code = self.tok
                if code.kind != "STRING":
                    raise PulseError("SyntaxError", 'write the FHIR source as text, e.g. fhir "29463-7" or fhir "Patient.name"',
                                     code.line, code.col)
                self.next()
                fhir = code.value
            elif self.at_sym("=") and default is None:
                self.next()
                default = self.expression()
        return A.FieldDecl(t.line, t.col if not conf else name_tok.col, name_tok.value, ty, conf, lo, hi, default, fhir)

    def params(self) -> list[A.Param]:
        self.sym("(")
        out = []
        while not self.at_sym(")"):
            p = self.ident("parameter name")
            self.sym(":")
            out.append(A.Param(p.line, p.col, p.value, self.type_ref()))
            if not self.at_sym(")"):
                self.sym(",")
        self.sym(")")
        return out

    def action_decl(self) -> A.ActionDecl:
        t = self.kw("action")
        name = self.ident("action name").value
        params = self.params()
        ret = None
        if self.at_sym("->"):
            self.next()
            ret = self.type_ref()
        return A.ActionDecl(t.line, t.col, name, params, ret, self.block())

    def agent_decl(self) -> A.AgentDecl:
        t = self.kw("agent")
        name = self.ident("agent name").value
        self.sym("{")
        methods, constraints, reviews, roles = [], [], [], []
        while not self.at_sym("}"):
            if self.at_kw("review"):
                r = self.next()
                rname = self.ident("review name").value
                ps = self.params()
                if not ps:
                    raise PulseError("SyntaxError", "a review needs a parameter for the proposed value",
                                     r.line, r.col, "e.g. review kidney_check(dose: mg, p: Deidentified<Patient>) { ... }")
                reviews.append(A.ConstraintDecl(r.line, r.col, rname, ps[0], self.block(), ps[1:]))
            elif self.at_kw("constraint"):
                c = self.next()
                cname = self.ident("constraint name").value
                ps = self.params()
                if not ps:
                    raise PulseError("SyntaxError", "a constraint needs a parameter for the proposed value",
                                     c.line, c.col, "e.g. constraint ceiling(dose: mg) { ... }")
                constraints.append(A.ConstraintDecl(c.line, c.col, cname, ps[0], self.block(), ps[1:]))
            elif self.at_kw("action"):
                methods.append(self.action_decl())
            elif self.tok.kind == "IDENT" and self.tok.value == "signoff":
                st = self.next()
                b = self.tok
                if not (b.kind == "IDENT" and b.value == "by"):
                    raise PulseError("SyntaxError", 'write: signoff by "Doctor", "Consultant"', b.line, b.col)
                self.next()
                while True:
                    r = self.tok
                    if r.kind != "STRING":
                        raise PulseError("SyntaxError", 'roles are text, e.g. signoff by "Doctor"', r.line, r.col)
                    self.next()
                    roles.append(r.value)
                    if not self.at_sym(","):
                        break
                    self.next()
            else:
                t2 = self.tok
                raise PulseError("SyntaxError",
                                 f"expected 'action', 'constraint', 'review' or 'signoff by' in agent, found {t2.value!r}",
                                 t2.line, t2.col)
        self.sym("}")
        return A.AgentDecl(t.line, t.col, name, methods, constraints, reviews, roles)

    # ---- types ---------------------------------------------------------
    def unit_expr(self) -> dict:
        units: dict[str, int] = {}
        sign = 1
        while True:
            u = self.ident("unit")
            if not is_unit(u.value):
                raise PulseError("UnitError", f"unknown unit {u.value!r}", u.line, u.col,
                                 did_you_mean(u.value, UNITS) or "see 'Units' in docs/SPEC.md for the unit list")
            exp = 1
            if self.at_sym("^"):
                self.next()
                neg = False
                if self.at_sym("-"):
                    self.next()
                    neg = True
                exp = int(self.expect("NUMBER", what="exponent").value)
                exp = -exp if neg else exp
            units[u.value] = units.get(u.value, 0) + sign * exp
            if self.at_sym("/") or self.at_sym("*"):
                nxt = self.peek()
                if nxt.kind == "IDENT" and is_unit(nxt.value):
                    sign = -1 if self.next().value == "/" else 1
                    continue
            break
        return {n: e for n, e in units.items() if e != 0}

    def type_ref(self) -> A.TypeRef:
        t = self.tok
        if t.kind == "IDENT" and is_unit(t.value):
            return A.TypeRef(t.line, t.col, "unit", units=self.unit_expr())
        name = self.ident("type").value
        if self.at_sym("<"):
            self.next()
            args = [self.type_ref()]
            while self.at_sym(","):
                self.next()
                args.append(self.type_ref())
            self.sym(">")
            return A.TypeRef(t.line, t.col, "generic", name=name, args=args)
        return A.TypeRef(t.line, t.col, "name", name=name)

    # ---- statements ----------------------------------------------------
    def block(self) -> list:
        self.sym("{")
        out = []
        while not self.at_sym("}"):
            if self.at("EOF"):
                t = self.tok
                raise PulseError("SyntaxError", "missing '}'", t.line, t.col)
            out.append(self.statement())
        self.sym("}")
        return out

    def statement(self):
        t = self.tok
        if self.at_kw("let"):
            self.next()
            name = self.ident("variable name").value
            ty = None
            if self.at_sym(":"):
                self.next()
                ty = self.type_ref()
            self.sym("=")
            return A.Let(t.line, t.col, name, ty, self.expression())
        if self.at_kw("if"):
            return self.if_stmt()
        if self.at_kw("for"):
            self.next()
            var = self.ident("loop variable").value
            self.kw("in")
            it = self.expression()
            return A.For(t.line, t.col, var, it, self.block())
        if self.at_kw("while"):
            self.next()
            cond = self.expression()
            return A.While(t.line, t.col, cond, self.block())
        if self.at_kw("break"):
            self.next()
            return A.Break(t.line, t.col)
        if self.at_kw("continue"):
            self.next()
            return A.Continue(t.line, t.col)
        if self.at_kw("return"):
            self.next()
            expr = because = None
            if not self.at_sym("}") and self.tok.line == t.line:
                expr = self.expression()
                if self.at_kw("because"):
                    self.next()
                    because = self.expression()
            return A.Return(t.line, t.col, expr, because)
        if self.at_kw("object"):
            self.next()
            return A.Object(t.line, t.col, self.expression())
        if self.at_kw("require"):
            self.next()
            cond = self.expression()
            self.kw("else")
            return A.Require(t.line, t.col, cond, self.expression())
        expr = self.expression()
        if self.at_sym("="):
            eq = self.next()
            if not isinstance(expr, (A.Name, A.Member, A.Index)):
                raise PulseError("SyntaxError", "invalid assignment target", eq.line, eq.col)
            return A.Assign(t.line, t.col, expr, self.expression())
        return A.ExprStmt(t.line, t.col, expr)

    def if_stmt(self) -> A.If:
        t = self.kw("if")
        cond = self.expression()
        then = self.block()
        els = None
        if self.at_kw("else"):
            self.next()
            els = [self.if_stmt()] if self.at_kw("if") else self.block()
        return A.If(t.line, t.col, cond, then, els)

    # ---- expressions ---------------------------------------------------
    def expression(self):
        return self.or_expr()

    def or_expr(self):
        left = self.and_expr()
        while self.at_kw("or"):
            t = self.next()
            left = A.Binary(t.line, t.col, "or", left, self.and_expr())
        return left

    def and_expr(self):
        left = self.not_expr()
        while self.at_kw("and"):
            t = self.next()
            left = A.Binary(t.line, t.col, "and", left, self.not_expr())
        return left

    def not_expr(self):
        if self.at_kw("not"):
            t = self.next()
            return A.Unary(t.line, t.col, "not", self.not_expr())
        return self.comparison()

    def comparison(self):
        left = self.additive()
        while self.tok.kind == "SYMBOL" and self.tok.value in ("==", "!=", "<", "<=", ">", ">="):
            t = self.next()
            left = A.Binary(t.line, t.col, t.value, left, self.additive())
        return left

    def additive(self):
        left = self.multiplicative()
        while self.tok.kind == "SYMBOL" and self.tok.value in ("+", "-"):
            t = self.next()
            left = A.Binary(t.line, t.col, t.value, left, self.multiplicative())
        return left

    def multiplicative(self):
        left = self.unary()
        while self.tok.kind == "SYMBOL" and self.tok.value in ("*", "/", "%"):
            t = self.next()
            left = A.Binary(t.line, t.col, t.value, left, self.unary())
        return left

    def unary(self):
        if self.at_sym("-"):
            t = self.next()
            return A.Unary(t.line, t.col, "-", self.unary())
        return self.postfix()

    def postfix(self):
        expr = self.primary()
        while True:
            prev_line = self.toks[self.i - 1].line
            if self.at_sym("."):
                self.next()
                name_tok = self.tok
                if name_tok.kind not in ("IDENT", "KEYWORD"):
                    raise PulseError("SyntaxError", "expected member name after '.'", name_tok.line, name_tok.col)
                self.next()
                if name_tok.value == "to" and self.at_sym("("):
                    self.next()
                    units = self.unit_expr()
                    self.sym(")")
                    expr = A.UnitConv(name_tok.line, name_tok.col, expr, units)
                else:
                    expr = A.Member(name_tok.line, name_tok.col, expr, name_tok.value)
            elif self.at_sym("(") and self.tok.line == prev_line:
                t = self.next()
                args, kwargs = [], {}
                while not self.at_sym(")"):
                    if self.tok.kind == "IDENT" and self.peek().kind == "SYMBOL" and self.peek().value == ":":
                        k = self.next()
                        self.next()
                        if k.value in kwargs:
                            raise PulseError("SyntaxError", f"argument {k.value!r} given twice", k.line, k.col)
                        kwargs[k.value] = self.expression()
                    else:
                        if kwargs:
                            raise PulseError("SyntaxError", "positional argument after named argument",
                                             self.tok.line, self.tok.col)
                        args.append(self.expression())
                    if not self.at_sym(")"):
                        self.sym(",")
                self.sym(")")
                expr = A.Call(t.line, t.col, expr, args, kwargs)
            elif self.at_sym("[") and self.tok.line == prev_line:
                t = self.next()
                idx = self.expression()
                self.sym("]")
                expr = A.Index(t.line, t.col, expr, idx)
            else:
                return expr

    def primary(self):
        t = self.tok
        if t.kind == "NUMBER":
            self.next()
            value = float(t.value)
            nxt = self.tok
            if nxt.kind == "IDENT" and nxt.line == t.line:
                if is_unit(nxt.value):
                    return A.Num(t.line, t.col, value, self.unit_expr())
                hint = did_you_mean(nxt.value, UNITS)
                if hint:
                    raise PulseError("UnitError", f"unknown unit {nxt.value!r}", nxt.line, nxt.col, hint)
            return A.Num(t.line, t.col, value, None)
        if t.kind == "STRING":
            self.next()
            return A.Str(t.line, t.col, t.value)
        if t.kind == "ISTRING":
            self.next()
            return self.interpolation(t)
        if self.at_sym("{"):
            self.next()
            entries = []
            while not self.at_sym("}"):
                k = self.expression()
                self.sym(":")
                entries.append((k, self.expression()))
                if not self.at_sym("}"):
                    self.sym(",")
            self.sym("}")
            return A.MapLit(t.line, t.col, entries)
        if self.at_kw("true") or self.at_kw("false"):
            self.next()
            return A.Bool(t.line, t.col, t.value == "true")
        if self.at_kw("none"):
            self.next()
            return A.NoneLit(t.line, t.col)
        if self.at_kw("self"):
            self.next()
            return A.SelfRef(t.line, t.col)
        if t.kind == "IDENT" and t.value == "consult" and self.peek().kind == "SYMBOL" and self.peek().value == "(":
            return self.consult()
        if t.kind == "IDENT":
            self.next()
            return A.Name(t.line, t.col, t.value)
        if self.at_sym("("):
            self.next()
            e = self.expression()
            self.sym(")")
            return e
        if self.at_sym("["):
            self.next()
            items = []
            while not self.at_sym("]"):
                items.append(self.expression())
                if not self.at_sym("]"):
                    self.sym(",")
            self.sym("]")
            return A.ListLit(t.line, t.col, items)
        got = "end of file" if t.kind == "EOF" else repr(t.value)
        raise PulseError("SyntaxError", f"expected an expression, found {got}", t.line, t.col)


    def consult(self) -> A.Consult:
        """consult(<prompt>, expect: <type>)"""
        t = self.next()
        self.sym("(")
        prompt = self.expression()
        self.sym(",")
        k = self.tok
        if not (k.kind == "IDENT" and k.value == "expect"):
            raise PulseError("SyntaxError", "consult() needs 'expect: <type>' after the prompt", k.line, k.col,
                             'e.g. consult("Suggest a dose for {p.weight}", expect: mg)')
        self.next()
        self.sym(":")
        expect = self.type_ref()
        tools = []
        if self.at_sym(","):
            self.next()
            k = self.tok
            if not (k.kind == "IDENT" and k.value == "tools"):
                raise PulseError("SyntaxError", "after 'expect:' consult() only takes 'tools: [action, ...]'",
                                 k.line, k.col)
            self.next()
            self.sym(":")
            self.sym("[")
            while not self.at_sym("]"):
                n = self.tok
                if n.kind != "IDENT":
                    raise PulseError("SyntaxError", "tools must be names of top-level actions", n.line, n.col)
                self.next()
                tools.append(A.Name(n.line, n.col, n.value))
                if not self.at_sym("]"):
                    self.sym(",")
            self.sym("]")
        self.sym(")")
        return A.Consult(t.line, t.col, prompt, expect, tools)

    def interpolation(self, t: Token) -> A.Interp:
        parts = []
        for seg in t.value:
            if seg[0] == "text":
                parts.append(seg[1])
                continue
            _, src, line, col = seg
            toks = tokenize(src)
            for tk in toks:          # map positions back into the enclosing file
                if tk.line == 1:
                    tk.col += col - 1
                tk.line += line - 1
            sub = Parser(toks)
            parts.append(sub.expression())
            if not sub.at("EOF"):
                bad = sub.tok
                raise PulseError("SyntaxError", f"unexpected {bad.value!r} in string interpolation", bad.line, bad.col)
        return A.Interp(t.line, t.col, parts)


def parse(src: str) -> A.Program:
    return Parser(tokenize(src)).parse_program()
