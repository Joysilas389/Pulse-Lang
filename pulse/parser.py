"""Recursive-descent parser producing the AST in ``pulse.ast``."""
from __future__ import annotations

from . import ast as A
from .errors import PulseError, did_you_mean
from .lexer import Token, tokenize
from .units import UNITS, is_unit

# Java / PHP type names accepted as spellings of Pulse types (v1.0).
TYPE_ALIASES = {
    "int": "Number", "integer": "Number", "Integer": "Number", "long": "Number", "Long": "Number",
    "float": "Number", "Float": "Number", "double": "Number", "Double": "Number",
    "string": "Text", "String": "Text",
    "bool": "Bool", "boolean": "Bool", "Boolean": "Bool",
    "ArrayList": "List", "array": "List", "HashMap": "Map",
}
COMPOUND = {"+=": "+", "-=": "-", "*=": "*", "/=": "/"}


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

    def skip_semis(self) -> None:
        while self.at_sym(";"):
            self.next()

    def skip_public(self) -> bool:
        """Member modifiers. 'public' changes nothing (members are public unless marked);
        'private' and 'protected' hide a member from code outside the class (and, for
        protected, its subclasses). Returns True if the member is private or protected."""
        hidden = False
        while self.tok.kind == "IDENT" and self.tok.value in ("public", "private", "protected") \
                and self.peek().kind in ("IDENT", "KEYWORD"):
            hidden = hidden or self.next().value != "public"
        return hidden

    def follows_list(self) -> list:
        out = []
        if self.tok.kind == "IDENT" and self.tok.value in ("follows", "implements"):
            self.next()
            while True:
                out.append(self.ident("protocol name"))
                if not self.at_sym(","):
                    break
                self.next()
        return out

    def typed_name(self):
        """Java style 'Type name' at the cursor: returns (TypeRef, name token) and moves past both,
        or None (cursor unchanged) when the tokens are not a type followed by a name on the same line."""
        t = self.tok
        if t.kind != "IDENT":
            return None
        save = self.i
        try:
            ty = self.type_ref()
        except PulseError:
            self.i = save
            return None
        n = self.tok
        if n.kind == "IDENT" and n.line == t.line:
            self.next()
            return ty, n
        self.i = save
        return None

    def default_for(self, ty: A.TypeRef, at: Token):
        """Starting value for 'Number count;' style declarations without '='."""
        if ty.kind == "unit":
            return A.Num(at.line, at.col, 0.0, dict(ty.units))
        if ty.kind == "name" and ty.name == "Number":
            return A.Num(at.line, at.col, 0.0, None)
        if ty.kind == "name" and ty.name == "Text":
            return A.Str(at.line, at.col, "")
        if ty.kind == "name" and ty.name == "Bool":
            return A.Bool(at.line, at.col, False)
        if ty.kind == "generic" and ty.name == "List":
            return A.ListLit(at.line, at.col, [])
        if ty.kind == "generic" and ty.name == "Map":
            return A.MapLit(at.line, at.col, [])
        raise PulseError("SyntaxError", f"give '{at.value}' a starting value", at.line, at.col,
                         f"e.g. {ty} {at.value} = ...;")

    # ---- program -------------------------------------------------------
    def parse_program(self) -> A.Program:
        items = []
        self.skip_semis()
        while not self.at("EOF"):
            items.append(self.top_item())
            self.skip_semis()
        return A.Program(1, 1, items)

    def top_item(self):
        self.skip_public()
        t = self.tok
        if self.at_kw("function"):
            return self.function_decl()
        if t.kind == "IDENT" and t.value in ("protocol", "interface") and self.peek().kind == "IDENT" and \
                self.peek(2).kind == "SYMBOL" and self.peek(2).value == "{":
            return self.protocol_decl()
        if t.kind == "IDENT" and t.value == "enum" and self.peek().kind == "IDENT" and \
                self.peek(2).kind == "SYMBOL" and self.peek(2).value == "{":
            self.next()
            name = self.ident("enum name").value
            self.sym("{")
            values = []
            while not self.at_sym("}"):
                v = self.ident("enum value")
                if v.value in values:
                    raise PulseError("SyntaxError", f"'{v.value}' appears twice in enum {name}", v.line, v.col)
                values.append(v.value)
                if not self.at_sym("}"):
                    self.sym(",")
            self.sym("}")
            if not values:
                raise PulseError("SyntaxError", f"enum {name} needs at least one value", t.line, t.col)
            return A.EnumDecl(t.line, t.col, name, values)
        if t.kind == "IDENT" and t.value == "department" and self.peek().kind == "IDENT" and \
                self.peek(2).kind == "SYMBOL" and self.peek(2).value == "{":
            self.next()
            name = self.ident("department name").value
            self.sym("{")
            roles, agents = [], []
            while not self.at_sym("}"):
                k = self.tok
                if k.kind == "IDENT" and k.value == "staff":
                    self.next()
                    while True:
                        r = self.tok
                        if r.kind != "STRING":
                            raise PulseError("SyntaxError", 'staff roles are text, e.g. staff "Nurse", "Doctor";', r.line, r.col)
                        roles.append(self.next().value)
                        if not self.at_sym(","):
                            break
                        self.next()
                elif k.kind == "KEYWORD" and k.value == "agent" or k.kind == "IDENT" and k.value == "agents":
                    self.next()
                    while True:
                        agents.append(self.ident("agent name"))
                        if not self.at_sym(","):
                            break
                        self.next()
                else:
                    raise PulseError("SyntaxError", "a department lists its staff roles and agents",
                                     k.line, k.col, 'e.g. department Paediatrics { staff "Nurse", "Doctor"; agents FeverAgent; }')
                self.skip_semis()
            self.sym("}")
            return A.DepartmentDecl(t.line, t.col, name, roles, agents)
        if t.kind == "IDENT" and t.value == "on" and self.peek().kind == "IDENT" and \
                self.peek(2).kind == "SYMBOL" and self.peek(2).value == "(":
            self.next()
            event = self.ident("event name").value
            params = self.params()
            if not 1 <= len(params) <= 2:
                raise PulseError("SyntaxError", "an event handler takes the new value, and optionally the earlier ones",
                                 t.line, t.col, "e.g. on reading(Vitals v, List<Vitals> before) when v.spo2 < 92 percent { ... }")
            cond = None
            w = self.tok
            if w.kind == "IDENT" and w.value == "when":
                self.next()
                cond = self.expression()
            return A.OnDecl(t.line, t.col, event, params, cond, self.block())
        if t.kind == "IDENT" and t.value == "test" and self.peek().kind == "STRING":
            self.next()
            name = self.next().value
            return A.TestDecl(t.line, t.col, name, self.block())
        if t.kind == "IDENT" and t.value == "api" and self.peek().kind == "KEYWORD" and self.peek().value == "function":
            self.next()
            decl = self.function_decl(api=True)
            decl.doc = decl.doc or t.doc
            return decl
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
        doc = t.doc
        name = self.ident("class name").value
        parent = None
        if self.at_kw("inherits") or (self.tok.kind == "IDENT" and self.tok.value == "extends"):
            self.next()
            parent = self.ident("parent class name").value
        follows = self.follows_list()
        self.sym("{")
        fields, methods = [], []
        while not self.at_sym("}"):
            mdoc = self.tok.doc
            hidden = self.skip_public()
            if self.at_kw("action"):
                member = self.action_decl()
            elif self.at_kw("function"):
                member = self.function_decl()
            else:
                member = self.field_decl()
            member.private, member.doc = hidden, mdoc
            (methods if isinstance(member, A.ActionDecl) else fields).append(member)
            self.skip_semis()
        self.sym("}")
        return A.ClassDecl(t.line, t.col, name, parent, fields, methods, follows, doc)

    def protocol_decl(self) -> A.ProtocolDecl:
        t = self.next()
        name = self.ident("protocol name").value
        self.sym("{")
        sigs = []
        while not self.at_sym("}"):
            self.skip_public()
            f = self.tok
            if not (f.kind == "KEYWORD" and f.value in ("function", "action")):
                raise PulseError("SyntaxError", "a protocol lists functions without bodies",
                                 f.line, f.col, "e.g. function screen(Deidentified<Child> c): Text;")
            self.next()
            if self.tok.kind == "IDENT" and not (self.peek().kind == "SYMBOL" and self.peek().value == "("):
                got = self.typed_name()
                if got is None:
                    raise PulseError("SyntaxError", "expected a function name", self.tok.line, self.tok.col)
                ret, mname = got[0], got[1].value
            else:
                ret, mname = None, self.ident("function name").value
            params = self.params()
            if ret is None and (self.at_sym(":") or self.at_sym("->")):
                self.next()
                ret = self.type_ref()
            if ret is not None and ret.kind == "name" and ret.name == "void":
                ret = None
            sigs.append(A.ActionDecl(f.line, f.col, mname, params, ret, None))
            self.skip_semis()
        self.sym("}")
        return A.ProtocolDecl(t.line, t.col, name, sigs, t.doc)

    def field_decl(self):
        t = self.tok
        conf = False
        if self.at_kw("confidential"):
            self.next()
            conf = True
        if self.tok.kind == "IDENT" and self.peek().kind == "SYMBOL" and self.peek().value == ":":
            name_tok = self.next()
            self.next()
            ty = self.type_ref()
        else:                                   # Java style: [confidential] Type name
            got = self.typed_name()
            if got is None:
                b = self.tok
                raise PulseError("SyntaxError", f"expected a field, found {b.value!r}", b.line, b.col,
                                 "write 'name: Type' or 'Type name;', e.g. 'Number age;'")
            ty, name_tok = got
            if self.at_sym("("):                # Java style method: Type name(...) { ... }
                if conf:
                    raise PulseError("SyntaxError", "a method cannot be confidential", t.line, t.col)
                return self.method_rest(t, name_tok.value, ty)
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
            if self.tok.kind == "IDENT" and self.peek().kind == "SYMBOL" and self.peek().value == ":":
                p = self.next()
                self.next()
                out.append(A.Param(p.line, p.col, p.value, self.type_ref()))
                if self.at_sym("="):
                    self.next()
                    out[-1].default = self.additive()
            else:                               # Java / PHP style: Type name
                got = self.typed_name()
                if got is None:
                    b = self.tok
                    raise PulseError("SyntaxError", f"expected a parameter, found {b.value!r}", b.line, b.col,
                                     "write 'name: Type' or 'Type name', e.g. 'Child c'")
                ty, p = got
                out.append(A.Param(p.line, p.col, p.value, ty))
                if self.at_sym("="):
                    self.next()
                    out[-1].default = self.additive()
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

    def function_decl(self, api: bool = False) -> A.ActionDecl:
        """PHP / Java style: function name(params) [: Type] { }  or  function Type name(params) { }"""
        t = self.kw("function")
        self._doc = t.doc
        if self.tok.kind == "IDENT" and not (self.peek().kind == "SYMBOL" and self.peek().value == "("):
            got = self.typed_name()
            if got is None:
                b = self.tok
                if self.peek().kind == "KEYWORD":
                    k = self.peek()
                    raise PulseError("SyntaxError", f"'{k.value}' is a reserved word in Pulse; choose another name",
                                     k.line, k.col)
                raise PulseError("SyntaxError", f"expected a function name, found {b.value!r}", b.line, b.col)
            ty, name_tok = got
            return self.method_rest(t, name_tok.value, ty, api)
        name = self.ident("function name").value
        return self.method_rest(t, name, None, api)

    def method_rest(self, t: Token, name: str, ret, api: bool = False) -> A.ActionDecl:
        params = self.params()
        if ret is None and (self.at_sym("->") or self.at_sym(":")):
            self.next()
            ret = self.type_ref()
        if ret is not None and ret.kind == "name" and ret.name == "void":
            ret = None
        roles = []
        if api and self.at_kw("for"):            # api function chart(...): Child for "Doctor", "Nurse" { }
            self.next()
            while True:
                r = self.tok
                if r.kind != "STRING":
                    raise PulseError("SyntaxError", 'roles are text, e.g. for "Doctor", "Nurse"', r.line, r.col)
                self.next()
                roles.append(r.value)
                if not self.at_sym(","):
                    break
                self.next()
        decl = A.ActionDecl(t.line, t.col, name, params, ret, self.block(), api, roles)
        decl.doc = t.doc
        return decl

    def agent_decl(self) -> A.AgentDecl:
        t = self.kw("agent")
        name = self.ident("agent name").value
        follows = self.follows_list()
        self.sym("{")
        methods, constraints, reviews, roles = [], [], [], []
        while not self.at_sym("}"):
            self.skip_public()
            if self.at_kw("function"):
                methods.append(self.function_decl())
                continue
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
            elif self.at_sym(";"):
                self.next()
            else:
                t2 = self.tok
                got = self.typed_name()
                if got is not None and self.at_sym("("):     # Java style: mg propose(Child c) { ... }
                    methods.append(self.method_rest(t2, got[1].value, got[0]))
                    continue
                raise PulseError("SyntaxError",
                                 f"expected 'action', 'function', 'constraint', 'review' or 'signoff by' in agent, found {t2.value!r}",
                                 t2.line, t2.col)
        self.sym("}")
        return A.AgentDecl(t.line, t.col, name, methods, constraints, reviews, roles, follows, t.doc)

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
        name = TYPE_ALIASES.get(name, name)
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
        self.skip_semis()
        while not self.at_sym("}"):
            if self.at("EOF"):
                t = self.tok
                raise PulseError("SyntaxError", "missing '}'", t.line, t.col)
            out.append(self.statement())
            self.skip_semis()
        self.sym("}")
        return out

    def statement(self):
        t = self.tok
        if self.at_kw("let") or self.at_kw("var"):
            return self.let_stmt()
        if self.at_kw("if"):
            return self.if_stmt()
        if self.at_kw("for"):
            return self.for_stmt()
        if self.at_kw("foreach"):
            return self.foreach_stmt()
        if self.at_kw("try"):
            return self.try_stmt()
        if self.at_kw("throw"):
            self.next()
            return A.Throw(t.line, t.col, self.expression())
        if self.at_kw("function"):
            return self.function_decl()
        if t.kind == "IDENT" and t.value == "const" and self.peek().kind == "IDENT":
            self.next()
            if self.peek().kind == "SYMBOL" and self.peek().value in ("=", ":"):
                st = self.let_stmt_named(t)
            else:
                got = self.typed_name()
                if got is None:
                    b = self.tok
                    raise PulseError("SyntaxError", "write: const NAME = value;", b.line, b.col)
                self.sym("=")
                st = A.Let(t.line, t.col, got[1].value, got[0], self.expression())
            st.const = True
            return st
        if t.kind == "IDENT" and t.value == "emit" and self.peek().kind == "IDENT" and \
                self.peek(2).kind == "SYMBOL" and self.peek(2).value == "(":
            self.next()
            event = self.next().value
            self.sym("(")
            value = self.expression()
            self.sym(")")
            return A.Emit(t.line, t.col, event, value)
        if t.kind == "IDENT" and t.value == "switch" and self.peek().kind == "SYMBOL" and self.peek().value == "(":
            return self.switch_stmt()
        if t.kind == "IDENT" and t.value == "assert" and self.peek().line == t.line and \
                not (self.peek().kind == "SYMBOL" and self.peek().value in ("=", ".", "[")):
            self.next()
            if self.tok.kind == "IDENT" and self.tok.value == "throws":
                self.next()
                k = self.tok
                if k.kind != "STRING":
                    raise PulseError("SyntaxError", 'write: assert throws "PhysiologicalLimit" { ... }', k.line, k.col)
                self.next()
                return A.AssertThrows(t.line, t.col, k.value, self.block())
            cond = self.expression()
            msg = None
            if self.at_kw("else"):
                self.next()
                msg = self.expression()
            return A.Assert(t.line, t.col, cond, msg)
        if (t.kind == "IDENT" and t.value == "echo" and self.peek().line == t.line
                and not (self.peek().kind == "SYMBOL" and self.peek().value in ("=", ".", ";"))
                and not (self.peek().kind == "SYMBOL" and self.peek().value == "["
                         and self.peek().col == t.col + 4)):   # echo[0] indexes; echo [1, 2] prints
            self.next()
            arg = self.expression()
            return A.ExprStmt(t.line, t.col, A.Call(t.line, t.col, A.Name(t.line, t.col, "print"), [arg], {}))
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
            if not self.at_sym("}") and not self.at_sym(";") and self.tok.line == t.line:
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
        return self.simple_statement()

    def let_stmt(self) -> A.Let:
        return self.let_stmt_named(self.next())  # let / var

    def let_stmt_named(self, t) -> A.Let:
        name = self.ident("variable name").value
        ty = None
        if self.at_sym(":"):
            self.next()
            ty = self.type_ref()
        self.sym("=")
        return A.Let(t.line, t.col, name, ty, self.expression())

    def simple_statement(self):
        """Typed declaration, assignment, x += y, x++, or a call."""
        t = self.tok
        if self.at_sym("++") or self.at_sym("--"):
            op = self.next()
            target = self.postfix()
            return self.step(t, target, op)
        got = self.typed_name()
        if got is None and t.kind == "IDENT" and self.peek().kind == "KEYWORD" and self.peek().line == t.line \
                and self.peek(2).kind == "SYMBOL" and self.peek(2).value in ("=", ";"):
            k = self.peek()
            raise PulseError("SyntaxError", f"'{k.value}' is a reserved word in Pulse; choose another name", k.line, k.col)
        if got is not None:
            ty, name_tok = got
            if self.at_sym("("):                 # Java style function: Type name(params) { ... }
                return self.method_rest(t, name_tok.value, ty)
            if ty.kind == "name" and ty.name == "void":
                raise PulseError("SyntaxError", "a variable cannot be void", t.line, t.col)
            if self.at_sym("="):
                self.next()
                return A.Let(t.line, t.col, name_tok.value, ty, self.expression())
            return A.Let(t.line, t.col, name_tok.value, ty, self.default_for(ty, name_tok))
        expr = self.expression()
        if self.at_sym("="):
            eq = self.next()
            if not isinstance(expr, (A.Name, A.Member, A.Index)):
                raise PulseError("SyntaxError", "invalid assignment target", eq.line, eq.col)
            return A.Assign(t.line, t.col, expr, self.expression())
        if self.tok.kind == "SYMBOL" and self.tok.value in COMPOUND:
            eq = self.next()
            if not isinstance(expr, (A.Name, A.Member, A.Index)):
                raise PulseError("SyntaxError", "invalid assignment target", eq.line, eq.col)
            rhs = self.expression()
            return A.Assign(t.line, t.col, expr, A.Binary(eq.line, eq.col, COMPOUND[eq.value], expr, rhs))
        if self.at_sym("++") or self.at_sym("--"):
            return self.step(t, expr, self.next())
        return A.ExprStmt(t.line, t.col, expr)

    def step(self, t: Token, target, op: Token) -> A.Assign:
        if not isinstance(target, (A.Name, A.Member, A.Index)):
            raise PulseError("SyntaxError", f"'{op.value}' needs a variable", op.line, op.col)
        one = A.Num(op.line, op.col, 1.0, None)
        return A.Assign(t.line, t.col, target, A.Binary(op.line, op.col, op.value[0], target, one))

    def for_stmt(self):
        t = self.kw("for")
        if not self.at_sym("("):
            var = self.ident("loop variable").value
            self.kw("in")
            it = self.expression()
            return A.For(t.line, t.col, var, it, self.block())
        self.sym("(")
        # for (x in list)
        if self.tok.kind == "IDENT" and self.peek().kind == "KEYWORD" and self.peek().value == "in":
            var = self.next().value
            self.next()
            it = self.expression()
            self.sym(")")
            return A.For(t.line, t.col, var, it, self.block())
        # for (Type x : list)   Java enhanced for
        save = self.i
        got = self.typed_name()
        if got is not None and self.at_sym(":"):
            self.next()
            it = self.expression()
            self.sym(")")
            return A.For(t.line, t.col, got[1].value, it, self.block())
        self.i = save
        # for (init; cond; update)
        init = None if self.at_sym(";") else (self.let_stmt() if self.at_kw("let") or self.at_kw("var")
                                                 else self.simple_statement())
        self.sym(";")
        cond = None if self.at_sym(";") else self.expression()
        self.sym(";")
        update = None if self.at_sym(")") else self.simple_statement()
        self.sym(")")
        return A.ForC(t.line, t.col, init, cond, update, self.block())

    def at_case(self) -> bool:
        t, n = self.tok, self.peek()
        if t.kind != "IDENT":
            return False
        if t.value == "case":
            return not (n.kind == "SYMBOL" and n.value in ("=", ".", "(", "["))
        return t.value == "default" and n.kind == "SYMBOL" and n.value in (":", "->")

    def switch_stmt(self) -> A.Switch:
        """switch (x) { case a, b -> stmt_or_block  case c: stmts...  default -> ... }  (no fall-through)"""
        t = self.next()
        self.sym("(")
        subject = self.expression()
        self.sym(")")
        self.sym("{")
        cases, default = [], None
        while not self.at_sym("}"):
            c = self.tok
            if not self.at_case():
                raise PulseError("SyntaxError", f"expected 'case' or 'default' in switch, found {c.value!r}", c.line, c.col)
            is_default = c.value == "default"
            if False:
                raise PulseError("SyntaxError", f"expected 'case' or 'default' in switch, found {c.value!r}", c.line, c.col)
            self.next()
            labels = []
            if not is_default:
                labels.append(self.or_expr())
                while self.at_sym(","):
                    self.next()
                    labels.append(self.or_expr())
            if self.at_sym("->"):
                self.next()
                body = self.block() if self.at_sym("{") else [self.statement()]
                self.skip_semis()
            else:
                self.sym(":")
                body = []
                self.skip_semis()
                while not self.at_sym("}") and not self.at_case():
                    body.append(self.statement())
                    self.skip_semis()
                if body and isinstance(body[-1], A.Break):     # Java habit: 'break;' ends a case
                    body.pop()
            if is_default:
                if default is not None:
                    raise PulseError("SyntaxError", "switch has two 'default' cases", c.line, c.col)
                default = body
            else:
                cases.append((labels, body))
        self.sym("}")
        return A.Switch(t.line, t.col, subject, cases, default)

    def foreach_stmt(self) -> A.For:
        """PHP style: foreach (list as x) { }  or  foreach (map as key => value) { }"""
        t = self.kw("foreach")
        self.sym("(")
        it = self.expression()
        a = self.tok
        if not (a.kind == "IDENT" and a.value == "as"):
            raise PulseError("SyntaxError", "write: foreach (list as item) { ... }", a.line, a.col)
        self.next()
        var = self.ident("loop variable").value
        value_var = None
        if self.at_sym("=>"):
            self.next()
            value_var = self.ident("value variable").value
        self.sym(")")
        return A.For(t.line, t.col, var, it, self.block(), value_var)

    def try_stmt(self) -> A.Try:
        t = self.kw("try")
        body = self.block()
        var = handler = final = None
        if self.at_kw("catch"):
            self.next()
            if self.at_sym("("):
                self.next()
                got = self.typed_name()            # catch (Exception e) or catch (e)
                var = got[1].value if got else self.ident("error variable").value
                self.sym(")")
            handler = self.block()
        if self.at_kw("finally"):
            self.next()
            final = self.block()
        if handler is None and final is None:
            raise PulseError("SyntaxError", "'try' needs a 'catch' or 'finally' block", t.line, t.col)
        return A.Try(t.line, t.col, body, var, handler, final)

    def if_stmt(self) -> A.If:
        t = self.next()                          # if / elseif
        cond = self.expression()
        then = self.block()
        els = None
        if self.at_kw("elseif"):
            els = [self.if_stmt()]
        elif self.at_kw("else"):
            self.next()
            els = [self.if_stmt()] if self.at_kw("if") else self.block()
        return A.If(t.line, t.col, cond, then, els)

    # ---- expressions ---------------------------------------------------
    def expression(self):
        cond = self.or_expr()
        if self.at_sym("?"):                     # cond ? a : b
            t = self.next()
            then = self.expression()
            self.sym(":")
            return A.Ternary(t.line, t.col, cond, then, self.expression())
        return cond

    def or_expr(self):
        left = self.and_expr()
        while self.at_kw("or") or self.at_sym("||"):
            t = self.next()
            left = A.Binary(t.line, t.col, "or", left, self.and_expr())
        return left

    def and_expr(self):
        left = self.not_expr()
        while self.at_kw("and") or self.at_sym("&&"):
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
        if self.at_sym("!"):                     # Java style: binds tighter than ==
            t = self.next()
            return A.Unary(t.line, t.col, "not", self.unary())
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
                        if k.value == "as" and self.tok.kind == "IDENT":
                            kwargs[k.value] = self.type_arg()
                        else:
                            kwargs[k.value] = self.expression()
                    else:
                        if kwargs:
                            raise PulseError("SyntaxError", "positional argument after named argument",
                                             self.tok.line, self.tok.col)
                        lam = self.try_lambda()
                        args.append(lam if lam is not None else self.expression())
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
        if self.at_kw("none") or self.at_kw("null"):
            self.next()
            return A.NoneLit(t.line, t.col)
        if t.kind == "IDENT" and t.value == "new" and self.peek().kind == "IDENT" and self.peek().line == t.line:
            self.next()                          # Java / PHP: new Child(...) is the same as Child(...)
            return self.primary()
        if self.at_kw("self") or self.at_kw("this"):
            self.next()
            return A.SelfRef(t.line, t.col)
        if (t.kind == "IDENT" and t.value == "super" and self.peek().kind == "SYMBOL"
                and self.peek().value == "."):
            self.next()
            return A.SuperRef(t.line, t.col)
        if (t.kind == "IDENT" and t.value == "parent" and self.peek().kind == "SYMBOL"
                and self.peek().value == "::"):
            self.next()
            self.next()
            name = self.ident("a method name after parent::")
            return A.Member(t.line, t.col, A.SuperRef(t.line, t.col), name.value)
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


    def try_lambda(self):
        """c -> expr,  (Child c) -> expr,  (a, b) -> expr,  fn($c) => expr   (only as call arguments)"""
        t = self.tok
        if t.kind == "IDENT" and self.peek().kind == "SYMBOL" and self.peek().value == "->":
            self.next()
            self.next()
            return A.Lambda(t.line, t.col, [(t.value, None)], self.expression())
        php = t.kind == "IDENT" and t.value == "fn" and self.peek().kind == "SYMBOL" and self.peek().value == "("
        if not (self.at_sym("(") or php):
            return None
        save = self.i
        if php:
            self.next()
        self.next()
        params = []
        try:
            while not self.at_sym(")"):
                got = self.typed_name()
                if got is not None:
                    params.append((got[1].value, got[0]))
                else:
                    params.append((self.ident("parameter").value, None))
                if not self.at_sym(")"):
                    self.sym(",")
            self.next()
        except PulseError:
            self.i = save
            return None
        arrow = "=>" if php else "->"
        if not self.at_sym(arrow):
            self.i = save
            return None
        self.next()
        return A.Lambda(t.line, t.col, params, self.expression())

    def type_arg(self):
        """'as: Child' stays a name (a class); 'as: List<Child>', 'as: mg', 'as: Number' become a TypeExpr."""
        t = self.tok
        ty = self.type_ref()
        if ty.kind == "name" and ty.name not in ("Number", "Text", "Bool"):
            return A.Name(t.line, t.col, ty.name)
        return A.TypeExpr(t.line, t.col, ty)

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
            try:
                toks = tokenize(src)
            except PulseError as e:      # report it where the {...} is, with a hint
                raise PulseError("SyntaxError", f"{e.diag.message} inside {{...}} in a string", line,
                                 col + e.diag.col - 1 if e.diag.line == 1 else e.diag.col,
                                 "{ starts interpolation in double quotes; for a literal { use single quotes: '{x}'")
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
