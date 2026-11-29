"""Calls: functions and methods, the standard library, departments and the built-ins (consult, signoff, administer, form, confirm, ...)."""
from __future__ import annotations

from .base import *  # noqa: F401,F403  (the names every part of the checker shares)
from .base import _const_eval, _fhir_problems  # noqa: F401


class CallsRules:
    def std_method(self, e: A.Call, f: A.Member, ot, otaint):
        """Text, List and Map methods added in v1.1. Returns (type, taint) or None if unknown."""
        name = METHOD_ALIASES.get(f.name, f.name)
        if name not in STD_METHODS.get(type(ot).__name__, ()):
            return None
        args = [self.expr(a) if not isinstance(a, A.Lambda) else (ANY, False) for a in e.args]
        if e.kwargs and not (isinstance(ot, QueueT) and name == "push"):
            self.err(e, "TypeError", f"{f.name}() takes no named arguments")
        taint = otaint or any(t for _, t in args)

        def want(types: list, msg: str) -> bool:
            if len(args) != len(types):
                self.err(e, "TypeError", msg)
                return False
            for a, (t, _), ty in zip(e.args, args, types):
                if isinstance(t, AnyT):
                    continue
                if ty == "text" and not isinstance(t, TextT):
                    self.err(a, "TypeError", f"{f.name}() needs Text here, got {t}")
                elif ty == "number" and not (isinstance(t, NumT) and not t.dims):
                    self.err(a, "TypeError", f"{f.name}() needs a Number here, got {t}")
                elif not isinstance(ty, str) and not self.assignable(ty, t):
                    self.mismatch(a, ty, t, f"{f.name}()")
            return True

        def taint_var():
            if any(t for _, t in args) and isinstance(f.obj, A.Name):
                v = self.lookup(f.obj.name)
                if v:
                    v.taint = True

        if isinstance(ot, TextT):
            if name in ("lower", "upper", "trim"):
                want([], f"{f.name}() takes no arguments")
                return TEXT, taint
            if name in ("starts_with", "ends_with"):
                want(["text"], f"{f.name}() takes one Text")
                return BOOL, taint
            if name == "index_of":
                want(["text"], f"{f.name}() takes one Text")
                return NUMBER, taint
            if name == "replace":
                want(["text", "text"], 'replace() takes two Texts, e.g. note.replace("pt", "patient")')
                return TEXT, taint
            if name == "split":
                want(["text"], 'split() takes a separator, e.g. line.split(",")')
                return ListT(TEXT), taint
            if name == "substring":
                if not 1 <= len(args) <= 2:
                    self.err(e, "TypeError", "substring() takes a start and an optional end")
                else:
                    want(["number"] * len(args), "")
                return TEXT, taint
            if name == "is_empty":
                want([], f"{f.name}() takes no arguments")
                return BOOL, taint
            if name in ("matches", "find_all", "replace_all"):
                shape = ["text", "text"] if name == "replace_all" else ["text"]
                example = {"matches": 'mrn.matches("KBTH-[0-9]{6}")',
                           "find_all": 'note.find_all("[0-9]+ mg")',
                           "replace_all": 'note.replace_all("[0-9]{10}", "[phone]")'}[name]
                if want(shape, f"{name}() takes {'a pattern and a replacement' if name == 'replace_all' else 'one pattern'}, e.g. {example}"):
                    self.check_pattern(e.args[0])
                return {"matches": BOOL, "find_all": ListT(TEXT), "replace_all": TEXT}[name], taint
        if isinstance(ot, ListT):
            el = ot.elem
            if name == "is_empty":
                want([], f"{f.name}() takes no arguments")
                return BOOL, otaint and not self.phi_type(el)
            if name in ("first", "last"):
                want([], f"{f.name}() takes no arguments")
                return el, otaint or self.phi_type(el)
            if name == "index_of":
                want([el], f"{f.name}() takes one value")
                return NUMBER, taint
            if name == "remove_at":
                want(["number"], "remove_at() takes an index")
                return el, otaint or self.phi_type(el)
            if name == "insert":
                want(["number", el], "insert() takes an index and a value")
                taint_var()
                return NONE, False
            if name in ("sort", "reverse", "clear"):
                want([], f"{f.name}() takes no arguments")
                if name == "sort" and not isinstance(el, (NumT, TextT, AnyT)):
                    self.err(e, "TypeError", f"sort() works on lists of numbers, quantities or Text, not {el}",
                             "sort objects by a field with a loop for now")
                return NONE, False
            if name == "slice":
                if not 1 <= len(args) <= 2:
                    self.err(e, "TypeError", "slice() takes a start and an optional end")
                else:
                    want(["number"] * len(args), "")
                return ot, otaint or self.phi_type(ot)
            if name == "join":
                want(["text"], 'join() takes a separator, e.g. names.join(", ")')
                if not isinstance(el, (TextT, AnyT)):
                    self.err(e, "TypeError", f"join() needs a List<Text>, got {ot}", "map values to text first")
                return TEXT, taint
        if isinstance(ot, ListT) and name in ("filter", "map", "any", "all", "count", "sort_by"):
            if len(e.args) != 1 or not isinstance(e.args[0], A.Lambda):
                self.err(e, "TypeError", f"{name}() takes a lambda, e.g. ward.{name}(c -> c.temperature >= 38 degC)")
                return ANY, otaint
            bt, btaint = self.check_lambda(e.args[0], ot.elem, otaint or self.phi_type(ot.elem))
            if name in ("filter", "any", "all", "count") and not isinstance(bt, (BoolT, AnyT)):
                self.err(e.args[0], "TypeError", f"the lambda given to {name}() must give a Bool, got {bt}")
            if name == "filter":
                return ot, otaint or btaint
            if name == "map":
                return ListT(bt), btaint
            if name in ("any", "all"):
                return BOOL, btaint
            if name == "count":
                return NUMBER, btaint
            if not isinstance(bt, (NumT, TextT, DateT, AnyT)):
                self.err(e.args[0], "TypeError", f"sort_by() needs a number, quantity, Text or Date to sort on, got {bt}")
            return NONE, False
        if isinstance(ot, SetT):
            if name in ("add", "contains", "remove"):
                want([ot.elem], f"{name}() takes one value")
                if name == "add":
                    taint_var()
                return (BOOL, taint) if name == "contains" else (NONE, False)
            if name == "values":
                return ListT(ot.elem), otaint
            if name == "is_empty":
                return BOOL, False
        if isinstance(ot, QueueT):
            if name == "push":
                if len(args) != 1 or set(e.kwargs) - {"priority"}:
                    self.err(e, "TypeError", "push() takes a value and optionally priority:, e.g. q.push(c, priority: c.triage)")
                elif not self.assignable(ot.elem, args[0][0]):
                    self.mismatch(e.args[0], ot.elem, args[0][0], "push()")
                if "priority" in e.kwargs:
                    pt, _ = self.expr(e.kwargs["priority"])
                    if not (isinstance(pt, (EnumT, AnyT)) or (isinstance(pt, NumT) and not pt.dims)):
                        self.err(e.kwargs["priority"], "TypeError",
                                 f"priority must be an enum value (earlier values first) or a Number (lower first), got {pt}")
                taint_var()
                return NONE, False
            if name in ("pop", "peek"):
                want([], f"{name}() takes no arguments")
                return ot.elem, otaint or self.phi_type(ot.elem)
            if name == "values":
                return ListT(ot.elem), otaint
            if name == "is_empty":
                return BOOL, False
        if isinstance(ot, MapT):
            if name == "is_empty":
                want([], f"{f.name}() takes no arguments")
                return BOOL, otaint
            if name == "put":
                want([ot.key, ot.value], "put() takes a key and a value")
                taint_var()
                return NONE, False
        return None

    def dept_call(self, e: A.Call, name: str, args, kw, taint):
        if name == "find_by_id":
            if len(e.args) != 2 or not isinstance(args[0][0], ClassRefT) or args[0][0].what != "class" \
                    or not isinstance(args[1][0], (TextT, AnyT)):
                self.err(e, "TypeError", 'find_by_id() takes a class and an id, e.g. find_by_id(Child, "Child/1")')
                return ANY, taint
            return InstT(args[0][0].name), True if self.phi_type(InstT(args[0][0].name)) else taint
        if not self.syms.departments:
            self.err(e, "NameError", f"{name}() needs departments: declare one, e.g. department Paediatrics {{ staff \"Nurse\"; }}")
            return ANY, taint
        if self.ctx.in_agent or self.ctx.in_constraint:
            self.err(e, "SafetyCage", f"{name}() cannot be used inside an agent",
                     "agents advise; staff refer and hand over patients")
        dept = self.syms.enums["Department"]
        ref_t = InstT("Referral")

        def is_dept(t):
            return isinstance(t, AnyT) or (isinstance(t, EnumT) and t.name == "Department")

        def check_text(key, required=True):
            if key not in kw:
                if required:
                    self.err(e, "TypeError", f'{name}() needs {key}: "..."')
                return
            t, tt = kw[key]
            if not isinstance(t, (TextT, AnyT)):
                self.err(e.kwargs[key], "TypeError", f"{key}: must be Text, got {t}")
            if tt:
                self.err(e.kwargs[key], "PHILeak", f"the {key} of a {name}() contains confidential data",
                         "describe the clinical problem without names; the record id travels with it")

        if name in ("refer", "handover"):
            if len(args) != 1 or not isinstance(args[0][0], (InstT, AnyT)) or \
                    (isinstance(args[0][0], InstT) and args[0][0].deid):
                self.err(e, "TypeError", f"{name}() needs the patient's saved record first, e.g. {name}(child, to: Paediatrics, ...)")
            if "to" not in kw or not is_dept(kw["to"][0]):
                self.err(e, "TypeError", f"{name}() needs to: a department")
            if "from" in kw and not is_dept(kw["from"][0]):
                self.err(e.kwargs["from"], "TypeError", "from: must be a department")
            check_text("reason" if name == "refer" else "note")
            extra = set(kw) - {"to", "from", "reason" if name == "refer" else "note"}
            if extra:
                self.err(e, "TypeError", f"{name}() has no parameter '{sorted(extra)[0]}'")
            return ref_t, False
        if name == "inbox":
            if len(args) != 1 or kw or not is_dept(args[0][0]):
                self.err(e, "TypeError", "inbox() takes a department, e.g. inbox(Paediatrics)")
            return ListT(ref_t), False
        if name in ("accept", "decline", "complete"):
            if len(args) != 1 or not isinstance(args[0][0], (InstT, AnyT)) or \
                    (isinstance(args[0][0], InstT) and args[0][0].cls != "Referral"):
                self.err(e, "TypeError", f"{name}() takes a Referral, e.g. {name}(r)")
            check_text("note", required=name != "accept")
            return NONE, False
        if name == "responsible":
            if len(args) != 1 or kw or not isinstance(args[0][0], (InstT, AnyT)):
                self.err(e, "TypeError", "responsible() takes a patient record")
            return TEXT, False
        raise AssertionError(name)

    def v17_call(self, e: A.Call, name: str, args, kw, taint):
        """format, random, log, http and HL7 (v1.7). Returns (type, taint)."""
        caged = self.ctx.in_agent or self.ctx.in_constraint

        def is_text(t):
            return isinstance(t, (TextT, AnyT))

        if name == "format":
            if len(args) != 1 or set(kw) - {"decimals"}:
                self.err(e, "TypeError", "format() takes one number and decimals:, e.g. format(dose, decimals: 1)")
                return TEXT, taint
            if not isinstance(args[0][0], (NumT, AnyT)):
                self.err(e.args[0], "TypeError", f"format() needs a number or quantity, got {args[0][0]}")
            d = kw.get("decimals")
            if d and not (isinstance(d[0], AnyT) or (isinstance(d[0], NumT) and not d[0].dims)):
                self.err(e.kwargs["decimals"], "TypeError", "decimals: must be a plain Number")
            return TEXT, taint
        if name in RANDOM_FUNCS:
            if caged:
                self.err(e, "SafetyCage", f"{name}() cannot be used inside an agent",
                         "agent proposals must be reproducible; randomise in the main program")
            if kw:
                self.err(e, "TypeError", f"{name}() takes no named arguments")
            if name == "random_int":
                if len(args) != 2 or not all(isinstance(t, AnyT) or (isinstance(t, NumT) and not t.dims) for t, _ in args):
                    self.err(e, "TypeError", "random_int() takes two Numbers, e.g. random_int(1, 6)")
                return NUMBER, taint
            if name == "random_seed":
                if len(args) != 1 or not (isinstance(args[0][0], AnyT) or (isinstance(args[0][0], NumT) and not args[0][0].dims)):
                    self.err(e, "TypeError", "random_seed() takes one Number, e.g. random_seed(42)")
                return NONE, False
            if len(args) != 1 or not isinstance(args[0][0], (ListT, AnyT)):
                self.err(e, "TypeError", "shuffle() takes one list, e.g. shuffle(participants)")
                return ANY, taint
            return args[0][0], taint or self.phi_type(args[0][0])
        if name == "log":
            if len(args) != 1 or set(kw) - {"level"} or not is_text(args[0][0]):
                self.err(e, "TypeError", 'log() takes one Text and an optional level:, e.g. log("ward round done", level: "info")')
                return NONE, False
            lv = e.kwargs.get("level")
            if lv is not None:
                if not isinstance(lv, A.Str):
                    self.err(lv, "TypeError", "level: must be written as Text, e.g. level: \"warning\"")
                elif lv.value not in LOG_LEVELS:
                    self.err(lv, "TypeError", f"unknown log level '{lv.value}'", "levels: " + ", ".join(LOG_LEVELS))
            if args[0][1]:
                self.err(e.args[0], "PHILeak", "confidential data reaches log()",
                         "logs are read by IT staff; log ids or counts, not patient details")
            elif self.ctx.pc_taint:
                self.err(e, "PHILeak", "log() inside a branch that depends on confidential data")
            return NONE, False
        if name in HTTP_FUNCS:
            if caged:
                self.err(e, "SafetyCage", f"{name}() cannot be used inside an agent",
                         "agents propose; the main program talks to other systems")
            allowed = {"headers"} | ({"body"} if name == "http_post" else set())
            if len(args) != 1 or set(kw) - allowed or not is_text(args[0][0]) \
                    or (name == "http_post" and "body" not in kw):
                ex = 'http_get("https://lab.example/api/results")' if name == "http_get" else \
                     'http_post("https://lab.example/api/orders", body: to_json(order))'
                self.err(e, "TypeError", f"{name}() takes a URL{' and body:' if name == 'http_post' else ''}, e.g. {ex}")
                return TEXT, False
            self.check_secret_url(e.args[0], "a header such as Authorization from a file or environment")
            if "body" in kw and not is_text(kw["body"][0]):
                self.err(e.kwargs["body"], "TypeError", "body: must be Text; use to_json(x) for objects")
            if "headers" in kw and not isinstance(kw["headers"][0], (MapT, AnyT)):
                self.err(e.kwargs["headers"], "TypeError", 'headers: must be a map, e.g. {"Accept": "application/json"}')
            leaked = args[0][1] or any(t for _, t in kw.values())
            if leaked:
                self.err(e, "PHILeak", f"confidential data reaches {name}()",
                         "sending patient data to another system needs de-identification first (pseudonymize/redact)")
            elif self.ctx.pc_taint:
                self.err(e, "PHILeak", f"{name}() inside a branch that depends on confidential data")
            return TEXT, False
        if name in ("hl7_field", "hl7_segments"):
            if len(args) != 2 or kw or not is_text(args[0][0]) or not is_text(args[1][0]):
                ex = 'hl7_field(msg, "PID-5.1")' if name == "hl7_field" else 'hl7_segments(msg, "OBX")'
                self.err(e, "TypeError", f"{name}() takes a message and a {'field' if name == 'hl7_field' else 'segment name'}, e.g. {ex}")
                return (TEXT if name == "hl7_field" else ListT(TEXT)), taint
            spec = e.args[1]
            phi = True
            if isinstance(spec, A.Str):
                import re as _re
                pat = r"[A-Z][A-Z0-9]{2}-[0-9]+(\.[0-9]+){0,2}" if name == "hl7_field" else r"[A-Z][A-Z0-9]{2}"
                if not _re.fullmatch(pat, spec.value):
                    self.err(spec, "TypeError", f"'{spec.value}' is not an HL7 {'field like PID-5.1' if name == 'hl7_field' else 'segment name like OBX'}")
                    phi = False
                else:
                    phi = spec.value[:3] in HL7_PHI_SEGMENTS
            return (TEXT if name == "hl7_field" else ListT(TEXT)), taint or phi
        raise AssertionError(name)

    def stdlib_call(self, e: A.Call, name: str, args, kw, taint):
        if name in ("format", "log", "http_get", "http_post", "hl7_field", "hl7_segments") or name in RANDOM_FUNCS:
            return self.v17_call(e, name, args, kw, taint)
        def need(n, msg):
            if len(args) != n:
                self.err(e, "TypeError", msg)
                return False
            return True

        def is_text(i):
            return i < len(args) and isinstance(args[i][0], (TextT, AnyT))

        def plain_number(t):
            return isinstance(t, AnyT) or (isinstance(t, NumT) and not t.dims)

        if name in FILE_WRITERS:
            if self.ctx.in_agent or self.ctx.in_constraint:
                self.err(e, "SafetyCage", f"{name}() cannot be used inside an agent",
                         "agents propose; the main program writes files")
            if len(args) != 2 or kw or not is_text(0):
                self.err(e, "TypeError", f'{name}() needs a file name and a value, e.g. {name}("out.txt", text)')
                return NONE, False
            if name != "write_json" and not is_text(1):
                self.err(e.args[1], "TypeError", f"{name}() writes Text, got {args[1][0]}",
                         "use text(x), or write_json() for lists, maps and objects")
            if args[1][1] or args[0][1]:
                self.err(e.args[1], "PHILeak", f"confidential data reaches {name}()",
                         "de-identify it first: a file is an output, like print()")
            elif self.ctx.pc_taint:
                self.err(e, "PHILeak", f"{name}() inside a branch that depends on confidential data")
            return NONE, False
        if name == "number":
            if need(1, 'number() takes one Text, e.g. number("38.5")') and not is_text(0):
                self.err(e.args[0], "TypeError", f"number() reads Text, got {args[0][0]}")
            return NUMBER, taint
        if name in ("is_number", "file_exists"):
            if need(1, f"{name}() takes one Text") and not is_text(0):
                self.err(e.args[0], "TypeError", f"{name}() needs Text, got {args[0][0]}")
            return BOOL, taint
        if name == "range":
            if not 1 <= len(args) <= 2 or kw or not all(plain_number(t) for t, _ in args):
                self.err(e, "TypeError", "range() takes one or two Numbers: range(5) is 0..4, range(1, 6) is 1..5")
            return ListT(NUMBER), taint
        if name == "sum":
            if not need(1, "sum() takes one list"):
                return ANY, taint
            lt = args[0][0]
            if isinstance(lt, AnyT):
                return ANY, taint
            if not isinstance(lt, ListT) or not isinstance(lt.elem, (NumT, AnyT)):
                self.err(e.args[0], "TypeError", f"sum() needs a list of numbers or quantities, got {lt}")
                return ANY, taint
            e.unit_hint = dict(lt.elem.units) if isinstance(lt.elem, NumT) else {}
            return (lt.elem if isinstance(lt.elem, NumT) else NUMBER), taint
        if name == "sqrt":
            if not need(1, "sqrt() takes one value"):
                return ANY, taint
            t = args[0][0]
            if isinstance(t, AnyT):
                return ANY, taint
            if not isinstance(t, NumT):
                self.err(e.args[0], "TypeError", f"sqrt() needs a number, got {t}")
                return ANY, taint
            if any(x % 2 for x in t.units.values()):
                self.err(e.args[0], "UnitError", f"cannot take the square root of {t.describe()}",
                         "make it a plain number first, e.g. sqrt(height / 1 cm * weight / 1 kg / 3600)")
                return ANY, taint
            units = {u: x // 2 for u, x in t.units.items()}
            return NumT(dims_of(units), units), taint
        if name == "pow":
            if need(2, "pow() takes two Numbers, e.g. pow(2, 10)"):
                for a, (t, _) in zip(e.args, args):
                    if not plain_number(t):
                        self.err(a, "TypeError", f"pow() works on plain Numbers, got {t}")
            return NUMBER, taint
        if name in ("ln", "exp", "log10", "erf", "lgamma"):
            if need(1, f"{name}() takes one plain Number, e.g. {name}(2)"):
                if not plain_number(args[0][0]):
                    self.err(e.args[0], "TypeError", f"{name}() works on plain Numbers, got {args[0][0]}",
                             "divide by the unit first, e.g. ln(creatinine / 1 mg/dL)")
            return NUMBER, taint
        if name == "read_text":
            if need(1, 'read_text() takes a file name, e.g. read_text("note.txt")') and not is_text(0):
                self.err(e.args[0], "TypeError", "read_text() needs a file name as Text")
            return TEXT, taint
        if name == "date":
            if need(1, 'date() takes Text like "2024-03-14"') and not is_text(0):
                self.err(e.args[0], "TypeError", "date() needs Text like \"2024-03-14\"")
            elif e.args and isinstance(e.args[0], A.Str):
                import datetime as _dt
                try:
                    _dt.date.fromisoformat(e.args[0].value.strip())
                except ValueError:
                    txt = e.args[0].value.strip()
                    import re as _re
                    why = ("there is no such day in the calendar" if _re.fullmatch(r"\d{4}-\d{2}-\d{2}", txt)
                           else "write YYYY-MM-DD, e.g. 2024-03-14")
                    self.err(e.args[0], "TypeError", f"'{e.args[0].value}' is not a date: {why}")
            return DATE, taint
        if name == "today":
            need(0, "today() takes no arguments")
            return DATE, False
        if name in ("age_years", "age_months", "age_days"):
            if not 1 <= len(args) <= 2 or set(kw) - {"on"} or not all(isinstance(t, (DateT, AnyT)) for t, _ in args) \
                    or not all(isinstance(t, (DateT, AnyT)) for t, _ in kw.values()):
                self.err(e, "TypeError", f"{name}() takes a date of birth, and optionally on: a date, e.g. {name}(child.born)")
            return NUMBER, taint
        if name == "sha256":
            if need(1, "sha256() takes one piece of Text") and not is_text(0):
                self.err(e.args[0], "TypeError", "sha256() takes Text, e.g. sha256(raw + code)")
            return TEXT, taint     # a hash of PHI can be reversed by guessing: it stays confidential
        if name == "to_json":
            if need(1, "to_json() takes one value") and isinstance(args[0][0], NoneT):
                self.err(e.args[0], "TypeError", "cannot turn None into JSON")
            return TEXT, taint
        if name in ("from_json", "read_json"):
            what = f"{name}()"
            if len(args) != 1 or not is_text(0) or set(kw) != {"as"}:
                self.err(e, "TypeError", f'{what} needs Text and a type, e.g. {name}({"text" if name == "from_json" else chr(34) + "ward.json" + chr(34)}, as: List<Child>)')
                return ANY, taint
            t = self.type_arg(e.kwargs["as"], what)
            return t, taint or self.phi_type(t)
        raise AssertionError(name)

    def e_Call(self, e: A.Call):
        f = e.func
        if isinstance(f, A.Member) and isinstance(f.obj, A.SuperRef):
            return self.super_call(e)
        # method calls -------------------------------------------------------
        if isinstance(f, A.Member):
            ot, otaint = self.expr(f.obj)
            if isinstance(ot, AnyT):
                for a in list(e.args) + list(e.kwargs.values()):
                    self.expr(a)
                return ANY, otaint
            if isinstance(ot, InstT):
                ci = self.syms.classes[ot.cls]
                if f.name == "deidentify":
                    if ot.deid:
                        self.warn(e, "Privacy", "value is already de-identified")
                    for k, a in e.kwargs.items():
                        if k != "standard":
                            self.err(a, "TypeError", f"deidentify() has no parameter '{k}'")
                        self.expr(a)
                    return InstT(ot.cls, deid=True), False
                mi = ci.methods.get(f.name)
                if mi is not None:
                    f.ref_node, e.ref_params = mi.decl, mi.decl.params
                if mi is None:
                    self.err(f, "NameError", f"{ot} has no action '{f.name}'",
                             did_you_mean(f.name, list(ci.methods) + ["deidentify"]))
                    return ANY, otaint
                if ot.deid and self.method_reads_phi(ci, mi):
                    self.err(f, "PHILeak", f"action '{f.name}' reads confidential fields removed by deidentify()")
                if mi.decl.private and not self.inside_class(mi.owner):
                    self.err(f, "PrivateAccess", f"'{f.name}' is private to {mi.owner}")
                taints = self.check_args(e, mi.params, f"{ot.cls}.{f.name}()", defaults=self.defaults(mi))
                self.static_contracts(e, mi, f"{ot.cls}.{f.name}()")
                if f.name == "can" and ci.decl.machine is not None and getattr(mi.decl, "generated", False) \
                        and len(e.args) == 1 and isinstance(e.args[0], A.Str):
                    evs = [ev.name for ev in ci.decl.machine.events]
                    if e.args[0].value not in evs:
                        self.err(e.args[0], "NameError", f"machine {ci.name} has no event '{e.args[0].value}'",
                                 did_you_mean(e.args[0].value, evs) or ("events: " + ", ".join(evs) if evs else None))
                return mi.ret, self.call_taint(e, mi, ot, taints, f"{ot.cls}.{f.name}()")
            if isinstance(ot, ProtoT):
                pd = self.syms.protocols[ot.name]
                sig = next((m for m in pd.methods if m.name == f.name), None)
                if sig is not None:
                    f.ref_node, e.ref_params = sig, sig.params
                if sig is None:
                    self.err(f, "NameError", f"protocol {ot.name} has no '{f.name}'",
                             did_you_mean(f.name, [m.name for m in pd.methods]))
                    return ANY, otaint
                classes, agents = self.proto_implementers(ot.name)
                params = [(p.name, self.resolve(p.type)) for p in sig.params]
                ret = self.resolve(sig.ret) if sig.ret is not None else NONE
                taints = self.check_args(e, params, f"{ot.name}.{f.name}()", agent_boundary=bool(agents))
                if agents:
                    return ProposalT(ret, self.syms.agents[agents[0]].methods.get(f.name)), False
                taint = otaint or self.phi_type(ret)
                for c in classes:
                    mi = self.syms.classes[c].methods.get(f.name)
                    if mi is not None:
                        taint = self.call_taint(e, mi, InstT(c), taints, f"{c}.{f.name}()") or taint
                return ret, taint
            if isinstance(ot, AgentT):
                ag = self.syms.agents[ot.name]
                mi = ag.methods.get(f.name)
                if mi is not None:
                    f.ref_node, e.ref_params = mi.decl, mi.decl.params
                if mi is None:
                    self.err(f, "NameError", f"agent {ot.name} has no action '{f.name}'",
                             did_you_mean(f.name, ag.methods))
                    return ANY, False
                self.check_args(e, mi.params, f"{ot.name}.{f.name}()", agent_boundary=True, defaults=self.defaults(mi))
                return ProposalT(mi.ret, mi), False
            if isinstance(ot, ListT):
                if f.name == "contains" and len(e.args) == 1 and not e.kwargs:
                    at, ataint = self.expr(e.args[0])
                    if not self.assignable(ot.elem, at):
                        self.mismatch(e.args[0], ot.elem, at, "contains()")
                    return BOOL, otaint or ataint
                if f.name == "append" and len(e.args) == 1 and not e.kwargs:
                    at, ataint = self.expr(e.args[0])
                    if not self.assignable(ot.elem, at):
                        self.mismatch(e.args[0], ot.elem, at, "append()")
                    if ataint and isinstance(f.obj, A.Name):
                        v = self.lookup(f.obj.name)
                        if v:
                            v.taint = True
                    return NONE, False
            if isinstance(ot, MapT):
                n_args = len(e.args)
                if f.name in ("has", "remove") and n_args == 1 and not e.kwargs:
                    kt, ktaint = self.expr(e.args[0])
                    if not self.assignable(ot.key, kt):
                        self.mismatch(e.args[0], ot.key, kt, f"{f.name}()")
                    return (BOOL, otaint or ktaint) if f.name == "has" else (NONE, False)
                if f.name == "get" and n_args == 2 and not e.kwargs:
                    kt, ktaint = self.expr(e.args[0])
                    dt, dtaint = self.expr(e.args[1])
                    if not self.assignable(ot.key, kt):
                        self.mismatch(e.args[0], ot.key, kt, "get() key")
                    if not self.assignable(ot.value, dt):
                        self.mismatch(e.args[1], ot.value, dt, "get() default")
                    return ot.value, otaint or ktaint or dtaint
                if f.name in ("keys", "values") and n_args == 0 and not e.kwargs:
                    return ListT(ot.key if f.name == "keys" else ot.value), otaint
            if isinstance(ot, TextT):
                if f.name == "upper" and not e.args:
                    return TEXT, otaint
                if f.name == "contains" and len(e.args) == 1:
                    at, ataint = self.expr(e.args[0])
                    if not isinstance(at, (TextT, AnyT)):
                        self.err(e.args[0], "TypeError", f"contains() needs Text, got {at}")
                    return BOOL, otaint or ataint
            got = self.std_method(e, f, ot, otaint)
            if got is not None:
                return got
            methods = sorted(set(STD_METHODS.get(type(ot).__name__, [])) |
                             set({"ListT": ["contains", "append"], "TextT": ["upper", "contains"],
                                  "MapT": ["has", "get", "remove", "keys", "values"]}.get(type(ot).__name__, [])))
            self.err(f, "NameError", f"{ot} has no action '{f.name}' (or wrong arguments)",
                     did_you_mean(f.name, methods) or (f"available: {', '.join(methods)}" if methods else None))
            return ANY, otaint
        # plain calls ----------------------------------------------------------
        if isinstance(f, A.Name):
            f.is_callee = True                 # a built-in name is fine here, but not as a value
        ft, _ = self.expr(f)
        if isinstance(ft, AnyT):
            for a in list(e.args) + list(e.kwargs.values()):
                self.expr(a)
            return ANY, False
        if isinstance(ft, ClassRefT):
            if ft.what == "class":
                return self.construct(e, self.syms.classes[ft.name])
            if ft.what == "agent":
                if e.args or e.kwargs:
                    self.err(e, "TypeError", f"agent {ft.name}() takes no arguments")
                return AgentT(ft.name), False
            if ft.what == "enum":
                self.err(e, "TypeError", f"write an enum value as {ft.name}.{self.syms.enums[ft.name].values[0]}")
                return ANY, False
            if ft.what == "code":
                if len(e.args) != 1 or e.kwargs:
                    self.err(e, "TypeError", f'{ft.name}(...) takes the code as Text, e.g. {ft.name}("...")')
                    return CodeT(ft.name), False
                at, taint = self.expr(e.args[0])
                if not isinstance(at, (TextT, AnyT)):
                    self.err(e.args[0], "TypeError", f"{ft.name}(...) needs Text, got {at}")
                elif e.args and isinstance(e.args[0], A.Str):
                    from .. import codes
                    why = codes.problem(ft.name, e.args[0].value.strip().upper() if ft.name in ("ICD10", "ICD11")
                                        else e.args[0].value.strip())
                    if why:
                        self.err(e.args[0], "CodeError", why)
                return CodeT(ft.name), taint
            nt = self.syms.nominals[ft.name]
            if len(e.args) != 1 or e.kwargs:
                self.err(e, "TypeError", f"{ft.name}(...) takes exactly one value")
                return nt, False
            at, taint = self.expr(e.args[0])
            if not self.assignable(nt, at):
                self.mismatch(e.args[0], nt, at, f"{ft.name}(...)")
            return nt, taint
        if isinstance(ft, FuncT):
            if ft.name in self.syms.functions:
                mi = self.syms.functions[ft.name]
                taints = self.check_args(e, mi.params, f"{ft.name}()", defaults=self.defaults(mi))
                self.static_contracts(e, mi, f"{ft.name}()")
                return mi.ret, self.call_taint(e, mi, None, taints, f"{ft.name}()")
            return self.builtin(e, ft.name)
        self.err(e, "TypeError", f"{ft} is not callable")
        return ANY, False

    def builtin(self, e: A.Call, name: str):
        args = [self.expr(a) for a in e.args]
        kw = {k: self.expr(a) for k, a in e.kwargs.items()}
        taint = any(t for _, t in args) or any(t for _, t in kw.values())
        if name == "print":
            for a, (t, tt) in zip(e.args, args):
                if tt:
                    self.err(a, "PHILeak", "confidential data reaches print()",
                             "de-identify or pseudonymize() it first; Pulse will not compile a PHI leak")
                if isinstance(t, NoneT):
                    self.err(a, "TypeError", "cannot print None")
            if self.ctx.pc_taint and not taint:
                self.err(e, "PHILeak", "print() inside a branch that depends on confidential data",
                         "this is an implicit flow: the output reveals the confidential condition")
            return NONE, False
        if name == "text":
            if len(args) != 1:
                self.err(e, "TypeError", "text() takes one argument")
            return TEXT, taint
        if name == "pseudonymize":
            if len(args) != 1:
                self.err(e, "TypeError", "pseudonymize() takes one argument")
            return TEXT, False
        if name == "declassify":
            return self.declassify(e, args, kw)
        if name == "panel":
            if not args or not isinstance(args[0][0], (ProposalT, AnyT)):
                self.err(e, "SafetyCage", "panel() needs an agent Proposal first, then specialist agents")
                return NONE, False
            pt = args[0][0]
            if len(args) < 2:
                self.err(e, "TypeError", "panel() needs at least one specialist agent after the proposal")
            for a, (t, _) in zip(e.args[1:], args[1:]):
                if isinstance(t, AnyT):
                    continue
                if not isinstance(t, AgentT):
                    self.err(a, "TypeError", f"panel() reviewers must be agents, got {t}")
                    continue
                if isinstance(pt, ProposalT) and pt.source is not None:
                    reviews = self.syms.agents[t.name].reviews
                    if not any(self.constraint_binding(r, pt.source) is not None for r in reviews):
                        self.err(a, "SafetyCage", f"{t.name} has no review that applies to this {pt.inner} proposal",
                                 f"add 'review ...(x: {pt.inner}, ...)' to {t.name}")
            if kw:
                self.err(e, "TypeError", "panel() takes no named arguments")
            return NONE, False
        if name == "resolve":
            if not args or not isinstance(args[0][0], (ProposalT, AnyT)):
                self.err(e, "SafetyCage", "resolve() needs a Proposal with an open conflict")
            need = {"by": TextT, "accept": BoolT, "note": TextT}
            for k, typ in need.items():
                if k not in kw:
                    self.err(e, "TypeError", "resolve() needs by: \"<clinician>\", accept: true/false, note: \"<why>\"")
                    break
                if not isinstance(kw[k][0], (typ, AnyT)):
                    self.err(e.kwargs[k], "TypeError", f"resolve() '{k}' must be {typ.name}")
            if any(t for _, t in kw.values()):
                self.err(e, "PHILeak", "resolve() note contains confidential data")
            return NONE, False
        if name in ("signoff", "administer"):
            if not args or not isinstance(args[0][0], (ProposalT, AnyT)):
                got = args[0][0] if args else "nothing"
                self.err(e, "SafetyCage", f"{name}() needs an agent Proposal, got {got}",
                         "only agent proposals that pass their constraints can be signed off and administered")
            if name == "signoff":
                if "by" in kw and not isinstance(kw["by"][0], (TextT, AnyT)):
                    self.err(e, "TypeError", "signoff() needs 'by: \"<clinician>\"'")
                if "role" in kw and "by" not in kw:
                    self.err(e, "TypeError", "signoff() with 'role:' also needs 'by:'",
                             "or write signoff(p) to sign as the person who is signed in")
                pt = args[0][0] if args else None
                if isinstance(pt, ProposalT) and pt.source is not None and pt.source.owner in self.syms.agents:
                    roles = self.syms.agents[pt.source.owner].decl.signoff_roles
                    if roles and "role" not in kw and "by" in kw:
                        self.err(e, "SafetyCage", f"{pt.source.owner} proposals must be signed off by "
                                                  f"{' or '.join(roles)}: add role: \"{roles[0]}\"")
                    elif roles and "role" in e.kwargs and isinstance(e.kwargs["role"], A.Str) and e.kwargs["role"].value not in roles:
                        self.err(e.kwargs["role"], "SafetyCage", f"{pt.source.owner} proposals must be signed off by "
                                                                 f"{' or '.join(roles)}, not {e.kwargs['role'].value}")
            return NONE, False
        if name in ("round", "abs", "floor", "ceil"):
            if not args or not isinstance(args[0][0], (NumT, AnyT)):
                self.err(e, "TypeError", f"{name}() needs a quantity")
                return ANY, taint
            if name == "round" and len(args) > 1 and not (isinstance(args[1][0], NumT) and not args[1][0].dims):
                self.err(e.args[1], "TypeError", "round() digits must be a Number")
            return args[0][0], taint
        if name in ("min", "max"):
            if len(args) < 2:
                self.err(e, "TypeError", f"{name}() needs at least two values")
                return ANY, taint
            t0 = args[0][0]
            for a, (t, _) in zip(e.args[1:], args[1:]):
                if not (isinstance(t0, NumT) and isinstance(t, NumT)) or t0.dims != t.dims:
                    self.err(a, "UnitError", f"{name}() of {t0} and {t}: units must have the same dimension")
            return t0, taint
        if name == "consult":
            self.err(e, "SyntaxError", "write consult(\"prompt\", expect: <type>)")
            return ANY, False
        if name == "audit_log":
            return NONE, False
        if name == "verify_audit":
            return BOOL, False
        if name == "now":
            if args or kw:
                self.err(e, "TypeError", "now() takes no arguments")
            return NumT(dims_of({"hours": 1}), {"hours": 1}), False
        if name == "wait":
            time_dims = dims_of({"hours": 1})
            if len(args) != 1 or kw or not (isinstance(args[0][0], AnyT) or
                                            (isinstance(args[0][0], NumT) and args[0][0].dims == time_dims)):
                self.err(e, "UnitError", "wait() needs one duration, e.g. wait(6 hours)")
            if self.ctx.in_agent or self.ctx.in_constraint:
                self.err(e, "SafetyCage", "wait() cannot be used inside an agent",
                         "only the main program moves the clock")
            return NONE, False
        if name in ("doses_given", "total_given"):
            if not self.ctx.in_constraint:
                self.err(e, "SafetyCage", f"{name}() can only be used inside a constraint",
                         "it counts earlier doses from the same agent action for the same patient")
                return (NUMBER if name == "doses_given" else ANY), False
            if len(args) != 1 or not isinstance(args[0][0], (InstT, AnyT)):
                self.err(e, "TypeError", f"{name}() needs the patient first, e.g. {name}(c, within: 24 hours)")
            if set(kw) != {"within"}:
                self.err(e, "TypeError", f"{name}() needs 'within: <duration>', e.g. within: 24 hours")
            elif not (isinstance(kw["within"][0], NumT) and kw["within"][0].dims == dims_of({"hours": 1})):
                self.err(e.kwargs["within"], "UnitError", f"{name}() 'within' must be a duration, e.g. 24 hours")
            if name == "doses_given":
                return NUMBER, False
            dt = self.ctx.dose_type
            if not isinstance(dt, NumT):
                self.err(e, "TypeError", "total_given() needs a constraint whose value is a quantity, e.g. (dose: mg, ...)")
                return ANY, False
            return NumT(dt.dims, dt.units), False
        if name == "load":
            if len(args) != 1 or not (isinstance(args[0][0], ClassRefT) and args[0][0].what == "class"):
                self.err(e, "TypeError", 'load() needs a class first, e.g. load(Child, from: "children.csv")')
                return ANY, False
            if set(kw) != {"from"} or not isinstance(kw["from"][0], TextT):
                self.err(e, "TypeError", 'load() needs \'from: "<file.csv>"\'')
            return ListT(InstT(args[0][0].name)), False
        if name == "load_fhir":
            if len(args) != 1 or not (isinstance(args[0][0], ClassRefT) and args[0][0].what == "class"):
                self.err(e, "TypeError", 'load_fhir() needs a class first, e.g. load_fhir(Child, from: "ward.json")')
                return ANY, False
            if set(kw) != {"from"} or not isinstance(kw["from"][0], TextT):
                self.err(e, "TypeError", 'load_fhir() needs \'from: "<bundle.json>"\'')
            self.check_fhir_class(e, self.syms.classes[args[0][0].name])
            return ListT(InstT(args[0][0].name)), False
        if name == "export_fhir":
            if args or set(kw) != {"to"} or not isinstance(kw["to"][0], TextT):
                self.err(e, "TypeError", 'export_fhir() needs \'to: "<file.json>"\'')
            if self.ctx.in_agent or self.ctx.in_constraint:
                self.err(e, "SafetyCage", "export_fhir() cannot be used inside an agent")
            return NONE, False
        if name in STDLIB_FUNCS:
            return self.stdlib_call(e, name, args, kw, taint)
        if name in DEPT_FUNCS or name == "find_by_id":
            return self.dept_call(e, name, args, kw, taint)
        if name in ALERT_FUNCS:
            if self.ctx.in_agent or self.ctx.in_constraint:
                self.err(e, "SafetyCage", f"{name}() cannot be used inside an agent", "agents propose; the program raises alerts")
            if name == "alerts":
                if args or kw:
                    self.err(e, "TypeError", "alerts() takes no arguments")
                return ListT(InstT("Alert")), False
            if name == "clear_alert":
                if len(args) != 1 or kw or not isinstance(args[0][0], (TextT, AnyT)):
                    self.err(e, "TypeError", 'clear_alert() takes the alert key, e.g. clear_alert("spo2")')
                return NONE, False
            if len(args) != 1 or not isinstance(args[0][0], (TextT, AnyT)) or set(kw) - {"level", "key"} or "level" not in kw:
                self.err(e, "TypeError", 'alert() takes a message and level:, e.g. alert("SpO2 88%", level: "critical", key: "spo2")')
                return NONE, False
            if args[0][1] or any(t for _, t in kw.values()):
                self.err(e, "PHILeak", "an alert contains confidential data",
                         "alerts go to screens and pagers: say what is wrong, not who it is")
            elif self.ctx.pc_taint:
                self.err(e, "PHILeak", "alert() inside a branch that depends on confidential data")
            lv = e.kwargs["level"]
            if isinstance(lv, A.Str) and lv.value not in ALERT_LEVELS:
                self.err(lv, "TypeError", f"alert level must be one of {', '.join(ALERT_LEVELS)}",
                         did_you_mean(lv.value, ALERT_LEVELS))
            return NONE, False
        top_only = {"records", "save", "choose", "pick"}
        if name in top_only and (self.ctx.in_agent or self.ctx.in_constraint):
            self.err(e, "SafetyCage", f"{name}() cannot be used inside an agent",
                     "agents propose; the main program saves records and talks to people")
        if name == "records":
            if len(args) != 1 or set(kw) - {"encrypted"} or not isinstance(args[0][0], TextT) or \
                    ("encrypted" in kw and not isinstance(kw["encrypted"][0], (BoolT, AnyT))):
                self.err(e, "TypeError", 'records() needs a file name, e.g. records("ward.db") or records("ward.db", encrypted: true)')
            elif e.args and isinstance(e.args[0], A.Str):
                self.check_secret_url(e.args[0], "PULSE_DB_PASSWORD")
                target = e.args[0].value
                if target.startswith(("postgres://", "postgresql://")):
                    from ..store import StoreError, parse_pg_url
                    try:
                        parse_pg_url(target)
                    except StoreError as err:
                        if "password" not in str(err):
                            self.err(e.args[0], "DataError", str(err))
            return NONE, False
        if name in ("set", "queue"):
            if kw or len(args) > (1 if name == "set" else 0):
                self.err(e, "TypeError", "set() takes an optional list; queue() takes nothing")
                return ANY, taint
            if name == "queue":
                return QueueT(ANY), False
            if not args:
                return SetT(ANY), False
            lt = args[0][0]
            if not isinstance(lt, (ListT, AnyT)):
                self.err(e.args[0], "TypeError", f"set() takes a list, got {lt}")
                return ANY, taint
            return SetT(lt.elem if isinstance(lt, ListT) else ANY), taint
        if name == "versions_of":
            if len(args) != 1 or kw or not isinstance(args[0][0], (InstT, AnyT)):
                self.err(e, "TypeError", "versions_of() takes a saved record")
            return ListT(TEXT), False
        if name == "save":
            if len(args) != 1 or kw or not isinstance(args[0][0], (InstT, AnyT)):
                self.err(e, "TypeError", "save() needs one object, e.g. save(child)")
            elif isinstance(args[0][0], InstT) and args[0][0].deid:
                self.err(e, "TypeError", "save the full record, not a de-identified copy")
            return NONE, False
        if name == "find":
            if len(args) != 1 or kw or not (isinstance(args[0][0], ClassRefT) and args[0][0].what == "class"):
                self.err(e, "TypeError", "find() needs a class, e.g. find(Child)")
                return ANY, False
            return ListT(InstT(args[0][0].name)), False
        if name == "given_doses":
            if len(args) != 1 or kw or not isinstance(args[0][0], (InstT, AnyT)):
                self.err(e, "TypeError", "given_doses() needs one patient record")
            return ListT(TEXT), False
        if name == "id_of":
            if len(args) != 1 or kw or not isinstance(args[0][0], (InstT, AnyT)):
                self.err(e, "TypeError", "id_of() needs one saved object")
            return TEXT, False
        if name == "has_consent":
            if len(args) != 2 or kw or not isinstance(args[1][0], (TextT, AnyT)):
                self.err(e, "TypeError", 'has_consent() needs a record and a purpose, e.g. has_consent(child, "research")')
            elif isinstance(args[0][0], InstT):
                ci = self.syms.classes[args[0][0].cls]
                fi = ci.fields.get("consent")
                if fi is None or not (isinstance(fi.type, ListT) and isinstance(fi.type.elem, TextT)):
                    self.err(e, "TypeError", f"{ci.name} needs a field 'consent: List<Text>' for has_consent()")
            return BOOL, False
        if name == "choose":
            if len(args) != 2 or kw or not isinstance(args[0][0], (TextT, AnyT)) or \
                    not (isinstance(args[1][0], ListT) and isinstance(args[1][0].elem, (TextT, AnyT))):
                self.err(e, "TypeError", 'choose() needs a question and a list of options, e.g. choose("Task?", ["Admit", "Chart"])')
            if any(t for _, t in args):
                self.err(e, "PHILeak", "choose() would show confidential data")
            return TEXT, False
        if name == "pick":
            if len(args) != 1 or not isinstance(args[0][0], ListT) or not isinstance(args[0][0].elem, InstT):
                self.err(e, "TypeError", 'pick() needs a list of records, e.g. pick(children, show: "name")')
                return ANY, False
            ci = self.syms.classes[args[0][0].elem.cls]
            show = e.kwargs.get("show")
            if not isinstance(show, A.Str) or show.value not in ci.fields:
                self.err(e, "TypeError", f'pick() needs show: "<field of {ci.name}>"',
                         "fields: " + ", ".join(ci.fields))
            for k in kw:
                if k not in ("show", "question"):
                    self.err(e.kwargs[k], "TypeError", f"pick() has no parameter '{k}'")
            return args[0][0].elem, False
        if name == "extract":
            if len(args) != 1 or not isinstance(args[0][0], (TextT, AnyT)):
                self.err(e, "TypeError", "extract() needs a note first, e.g. extract(note, as: Vitals)")
            cls = e.kwargs.get("as")
            if set(kw) != {"as"} or not (isinstance(kw["as"][0], ClassRefT) and kw["as"][0].what == "class"):
                self.err(e, "TypeError", "extract() needs 'as: <Class>', e.g. extract(note, as: Vitals)")
                return ANY, taint
            from .. import nlp
            ci = self.syms.classes[cls.name]
            for fi in ci.fields.values():
                if fi.confidential:
                    self.err(e, "PHILeak", f"extract() fills measurements only; {ci.name}.{fi.name} is confidential",
                             "use a class with just the measurements you want, e.g. class Vitals { heart_rate: bpm }")
                elif fi.name not in nlp.KNOWN_FIELDS and fi.decl.default is None:
                    self.err(e, "TypeError", f"extract() does not know how to find '{fi.name}' in a note",
                             "known: " + ", ".join(sorted(nlp.KNOWN_FIELDS)) + "; or give the field a default value")
                elif not isinstance(fi.type, (NumT, AnyT)) and fi.decl.default is None:
                    self.err(e, "TypeError", f"extract() reads numbers; '{fi.name}' is {fi.type}")
            return InstT(cls.name), taint
        if name == "mentions":
            if len(args) != 2 or kw or not all(isinstance(t, (TextT, AnyT)) for t, _ in args):
                self.err(e, "TypeError", 'mentions() needs a note and a term, e.g. mentions(note, "fever")')
            return TEXT, taint
        if name == "redact":
            if len(args) != 1 or not isinstance(args[0][0], (TextT, AnyT)):
                self.err(e, "TypeError", "redact() needs one piece of text, e.g. redact(record.note)")
            for k, (t, _) in kw.items():
                if k != "names":
                    self.err(e.kwargs[k], "TypeError", f"redact() has no parameter '{k}'")
                elif not (isinstance(t, ListT) and isinstance(t.elem, (TextT, AnyT))):
                    self.err(e.kwargs[k], "TypeError", "redact() 'names' must be a List<Text>")
            return TEXT, False      # a sanitizer, like deidentify()
        if name == "same_patient":
            if len(args) != 2 or kw or not all(isinstance(t, (InstT, AnyT)) for t, _ in args):
                self.err(e, "TypeError", "same_patient() needs two records, e.g. same_patient(claim, dose)")
            return BOOL, False
        if name == "form":
            if len(args) != 1 or kw or not (isinstance(args[0][0], ClassRefT) and args[0][0].what == "class"):
                self.err(e, "TypeError", "form() needs one class, e.g. form(Child)")
                return ANY, False
            if self.ctx.in_agent or self.ctx.in_constraint:
                self.err(e, "SafetyCage", "form() cannot be used inside an agent")
            return InstT(args[0][0].name), False
        if name == "confirm":
            if len(args) != 1 or not isinstance(args[0][0], (ProposalT, AnyT)):
                self.err(e, "SafetyCage", "confirm() needs an agent Proposal")
            for k, (t, _) in kw.items():
                if k != "role":
                    self.err(e.kwargs[k], "TypeError", f"confirm() has no parameter '{k}'")
                elif not isinstance(t, TextT):
                    self.err(e.kwargs[k], "TypeError", "confirm() 'role' must be Text")
            if self.ctx.in_agent or self.ctx.in_constraint:
                self.err(e, "SafetyCage", "confirm() cannot be used inside an agent",
                         "a person must confirm, not the agent")
            return BOOL, False
        raise AssertionError(name)
