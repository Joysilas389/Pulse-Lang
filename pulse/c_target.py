"""Deterministic, allocation-free C99 code generator for verified Pulse ASTs (`pulse build --target c`).

What it emits, all in one .c file with no heap use and no library calls:

  * a `pulse_status_t` result code for everything that can be refused;
  * a struct per class, and public check functions for its invariants and for each function's
    `requires` / `ensures` contracts (the host calls them; they never abort);
  * per state machine: an enum of states, a struct with the state, a fixed-size ring buffer of
    the last PULSE_HISTORY_CAP states, `<M>_init`, `<M>_is_final`, `<M>_history_at`, and one
    function per event. An event returns PULSE_ERR_FINAL_STATE once the machine has finished,
    PULSE_ERR_INVALID_TRANSITION from a state it does not leave, and PULSE_ERR_GUARD when its
    `when` condition is false; the state is unchanged in all three cases, as in Pulse.
  * `on enter STATE { ... }` blocks become host hooks: a `<M>_hooks_t` table of function pointers
    that the host fills in (`<M>_set_hooks`). After an event moves the machine into STATE, the
    hook for STATE is called with the machine and the host's context pointer. A NULL table or
    NULL entry does nothing, so the code links and runs with no hooks at all. (The Pulse body of
    the block, such as an alert(), is the host's to implement: it is quoted above the hook.)

v2.19, for device firmware:

  * `-o NAME.c` also writes NAME.h (statuses, types, prototypes, behind an include guard); the
    .c includes it. To stdout it is still one file.
  * a field with `limit LO..HI` is checked on every assignment in an event block; an `int` one
    is stored in the smallest fixed-width type that holds the range (uint8_t ... int32_t). A value
    out of range returns PULSE_ERR_LIMIT and, if the machine has a safe state, latches it. (Pulse
    itself stops the program with LimitError: on a device there is nobody to stop for.)
  * `safe STATE;` gives `<M>_fault(self, reason)`, which latches STATE from any state that is
    not final, records `fault_reason` and calls the STATE hook. `watchdog N s;` gives
    `<M>_feed(self)` and `<M>_tick(self, elapsed_ms)`: once the ticks since the last feed reach N,
    the machine faults with "watchdog timeout".

Statements in event blocks other than `this.field = expression;` are not translated; each one
is listed in a comment so nothing is dropped silently.
"""

from __future__ import annotations

import os
import re
from typing import Any

from . import ast as A

HISTORY_CAPACITY = 32


def _first_attr(node: Any, *names: str, default: Any = None) -> Any:
    for n in names:
        val = getattr(node, n, None)
        if val is not None:
            return val
    return default


def _c_ident(name: Any) -> str:
    if isinstance(name, (tuple, list)):
        name = name[0] if name else "item"
    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", str(name or "item"))
    if not cleaned or cleaned[0].isdigit():
        cleaned = f"v_{cleaned}"
    return cleaned


def _c_str(value: Any) -> str:
    text = "" if value is None else str(value)
    escaped = (
        text.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )
    return f'"{escaped}"'


def _expr_to_c(node: Any, self_prefix: str = "self->") -> str:
    """Translate simple Pulse expressions into deterministic C99 expressions."""
    if node is None:
        return "0"
    if isinstance(node, A.Bool):
        return "true" if node.value else "false"
    if isinstance(node, A.Num):
        return repr(node.value)
    if isinstance(node, A.Str):
        return _c_str(node.value)
    if isinstance(node, A.NoneLit):
        return "0"
    if isinstance(node, A.SelfRef):
        return self_prefix.rstrip("->")
    if isinstance(node, A.Name):
        return _c_ident(node.name)
    if isinstance(node, A.Member):
        sub_node = _first_attr(node, "obj", "value", "target")
        field_name = _first_attr(node, "name", "field", "attr", default="field")
        base = _expr_to_c(sub_node, self_prefix)
        sep = "->" if base == self_prefix.rstrip("->") and self_prefix.endswith("->") else "."
        return f"{base}{sep}{_c_ident(field_name)}"
    if isinstance(node, A.Unary):
        op = "!" if node.op in ("not", "!") else node.op
        operand = _first_attr(node, "operand", "expr", "value")
        return f"({op}({_expr_to_c(operand, self_prefix)}))"
    if isinstance(node, A.Binary):
        op_map = {
            "and": "&&",
            "or": "||",
            "==": "==",
            "!=": "!=",
            "<": "<",
            "<=": "<=",
            ">": ">",
            ">=": ">=",
        }
        c_op = op_map.get(node.op, node.op)
        return f"({_expr_to_c(node.left, self_prefix)} {c_op} {_expr_to_c(node.right, self_prefix)})"
    if isinstance(node, A.UnitConv):
        return _expr_to_c(_first_attr(node, "expr", "value"), self_prefix)
    if isinstance(node, A.Call):
        fn_name = _expr_to_c(node.func, self_prefix)
        args_c = ", ".join(_expr_to_c(a, self_prefix) for a in (node.args or []))
        return f"pulse_hook_{_c_ident(fn_name)}({args_c})"
    return "true"


def _c_type_for_typeref(tr: Any) -> str:
    if tr is None:
        return "double"
    raw = getattr(tr, "name", None) or str(tr)
    if raw in ("Bool", "bool"):
        return "bool"
    if raw in ("Int", "int") or getattr(tr, "spelled", None) in ("int", "integer", "Integer", "long", "Long"):
        return "int64_t"
    if raw in ("Text", "String", "str"):
        return "const char *"
    if raw in ("Void", "void"):
        return "void"
    return "double"


def _const(node: Any) -> float | None:
    """The value of a constant limit bound (a number, possibly negated), or None."""
    if isinstance(node, A.Num):
        return node.value
    if isinstance(node, A.Unary) and node.op == "-":
        v = _const(_first_attr(node, "operand", "expr", "value"))
        return None if v is None else -v
    return None


def _bound(node: Any) -> str:
    v = _const(node)
    if v is not None and float(v).is_integer():
        return str(int(v))
    return _expr_to_c(node)


def _field_c_type(f: Any) -> str:
    """v2.19: an int field with a limit gets the smallest fixed-width type that holds it."""
    c_t = _c_type_for_typeref(f.type)
    lo, hi = _const(f.limit_lo), _const(f.limit_hi)
    if c_t != "int64_t" or lo is None or hi is None:
        return c_t
    for bits in (8, 16, 32):
        if lo >= 0 and hi < 2 ** bits:
            return f"uint{bits}_t"
        if lo >= -(2 ** (bits - 1)) and hi < 2 ** (bits - 1):
            return f"int{bits}_t"
    return c_t


def _collect_machines(prog: A.Program) -> list[A.MachineDecl]:
    found: list[A.MachineDecl] = []
    seen: set[int] = set()
    for item in prog.items or []:
        if isinstance(item, A.MachineDecl) and id(item) not in seen:
            seen.add(id(item))
            found.append(item)
        elif isinstance(item, A.ClassDecl) and isinstance(getattr(item, "machine", None), A.MachineDecl):
            m = item.machine
            if id(m) not in seen:
                seen.add(id(m))
                found.append(m)
    return found


def emit_c99(prog: A.Program, source_name: str = "<module>") -> str:
    """Emit deterministic, zero-allocation C99 code for state machines, classes, and contracts."""
    header, types, prototypes, defs = _emit_parts(prog, source_name)
    out = header + types
    if prototypes:
        out += ["/* ---- public functions ---- */"] + prototypes + [""]
    out += defs
    return "\n".join(out).rstrip() + "\n"


def emit_c99_split(prog: A.Program, header_name: str, source_name: str = "<module>") -> tuple[str, str]:
    """v2.19: the same code as a header (types and prototypes) and a .c that includes it."""
    header, types, prototypes, defs = _emit_parts(prog, source_name)
    guard = "PULSE_" + re.sub(r"[^A-Za-z0-9]", "_", os.path.basename(header_name)).upper()
    h = header[:2] + [f"#ifndef {guard}", f"#define {guard}", ""] + header[3:] + types
    h += ["/* ---- public functions ---- */"] + prototypes + ["", f"#endif /* {guard} */"]
    c = header[:3] + [f'#include "{os.path.basename(header_name)}"', ""] + defs
    return "\n".join(h).rstrip() + "\n", "\n".join(c).rstrip() + "\n"


def _emit_parts(prog: A.Program, source_name: str) -> tuple[list, list, list, list]:
    header: list[str] = [
        f"/* Generated by Pulse compiler (target: c99) from {source_name} */",
        "/* Deterministic, zero-heap-allocation C99. */",
        "",
        "#include <stdbool.h>",
        "#include <stddef.h>",
        "#include <stdint.h>",
        "",
        f"#define PULSE_HISTORY_CAP {HISTORY_CAPACITY}U",
        "",
        "typedef enum {",
        "    PULSE_OK = 0,",
        "    PULSE_ERR_INVALID_TRANSITION = 1,",
        "    PULSE_ERR_GUARD = 2,",
        "    PULSE_ERR_CONTRACT = 3,",
        "    PULSE_ERR_FINAL_STATE = 4,",
        "    PULSE_ERR_LIMIT = 5",
        "} pulse_status_t;",
        "",
    ]
    types: list[str] = []          # structs, enums, hook tables
    prototypes: list[str] = []     # every public function, so the host (and -Wmissing-prototypes) sees them
    defs: list[str] = []           # function bodies

    def public(signature: str) -> None:
        prototypes.append(signature + ";")
        defs.append(signature + " {")

    classes = [item for item in (prog.items or []) if isinstance(item, A.ClassDecl)
               and getattr(item, "machine", None) is None and not getattr(item, "builtin", False)]
    actions = [item for item in (prog.items or []) if isinstance(item, A.ActionDecl)]
    machines = _collect_machines(prog)

    for cls in classes:
        cname = _c_ident(cls.name)
        types.append("typedef struct {")
        for f in cls.fields or []:
            types.append(f"    {_c_type_for_typeref(f.type)} {_c_ident(f.name)};")
        if not (cls.fields or []):
            types.append("    uint8_t _reserved;")
        types.append(f"}} {cname}_t;")
        types.append("")
        for idx, inv in enumerate(cls.invariants or []):
            msg = _c_str(inv.message.value if isinstance(inv.message, A.Str) else (inv.text or "invariant violated"))
            public(f"pulse_status_t {cname}_check_invariant_{idx}(const {cname}_t *obj, const char **out_msg)")
            defs.extend(_check_body(_expr_to_c(inv.cond, "obj->"), msg, ["obj"]))

    for act in actions:
        raw_contracts = list(getattr(act, "requires", None) or []) + list(getattr(act, "ensures", None) or [])
        contracts = [c for c in raw_contracts if isinstance(c, A.Contract)]
        for idx, c in enumerate(contracts):
            msg = _c_str(c.message.value if isinstance(c.message, A.Str) else (c.text or f"{c.kind} failed"))
            params = [f"{_c_type_for_typeref(p.type)} {_c_ident(p.name)}" for p in (act.params or [])]
            used = [_c_ident(p.name) for p in (act.params or [])]
            if c.kind == "ensures":
                ret_c = _c_type_for_typeref(act.ret)
                params.append(f"{'double' if ret_c == 'void' else ret_c} result")
                used.append("result")
            params.append("const char **out_msg")
            public(f"pulse_status_t fn_{_c_ident(act.name)}_{c.kind}_{idx}({', '.join(params)})")
            defs.extend(_check_body(_expr_to_c(c.cond, ""), msg, used))

    for m in machines:
        _emit_machine(m, types, public, defs)
    return header, types, prototypes, defs


def _check_body(cond_c: str, msg: str, params: list[str]) -> list[str]:
    body = [f"    (void){p};" for p in params]
    body += [
        f"    if (!({cond_c})) {{",
        f"        if (out_msg) {{ *out_msg = {msg}; }}",
        "        return PULSE_ERR_CONTRACT;",
        "    }",
        '    if (out_msg) { *out_msg = ""; }',
        "    return PULSE_OK;",
        "}",
        "",
    ]
    return body


def _state_name(s: Any) -> str:
    return s[0] if isinstance(s, (tuple, list)) else s


def _emit_machine(m: A.MachineDecl, types: list, public, defs: list) -> None:
    mname = _c_ident(m.name)
    up = mname.upper()
    state_names = [_c_ident(_state_name(s)) for s in (m.states or [])]
    safe = getattr(m, "safe", None)
    safe = _c_ident(safe[0]) if safe else None
    watchdog = getattr(m, "watchdog", None)
    finals = sorted({_c_ident(_state_name(f)) for f in (m.finals or [])} | ({safe} if safe else set()))
    enter = {_c_ident(k): v for k, v in (getattr(m, "enter", None) or {}).items()}
    enum = lambda s: f"{up}_STATE_{s.upper()}"   # noqa: E731
    fields = [f for f in (m.fields or []) if _c_ident(f.name) not in ("state", "history", "hooks", "hooks_ctx")]

    types.append("typedef enum {")
    for idx, sname in enumerate(state_names):
        types.append(f"    {enum(sname)} = {idx}{',' if idx < len(state_names) - 1 else ''}")
    types.append(f"}} {mname}_state_t;")
    types.append("")
    types.append(f"struct {mname}_s;")
    types.append("")
    types.append(f"/* Hooks for the 'on enter' blocks of machine {m.name}: filled in by the host; NULL means nothing to do. */")
    types.append("typedef struct {")
    if enter:
        for st in state_names:
            if st in enter:
                body = enter[st][0] if isinstance(enter[st], (tuple, list)) else enter[st]
                line = enter[st][1] if isinstance(enter[st], (tuple, list)) and len(enter[st]) > 1 else getattr(m, "line", 0)
                types.append(f"    /* Pulse line {line}: on enter {st} {{ {_summary(body)} }} */")
                types.append(f"    void (*on_enter_{st})(const struct {mname}_s *machine, void *ctx);")
    else:
        types.append("    uint8_t _none;   /* this machine has no 'on enter' blocks */")
    types.append(f"}} {mname}_hooks_t;")
    types.append("")
    types.append(f"typedef struct {mname}_s {{")
    types.append(f"    {mname}_state_t state;")
    types.append(f"    {mname}_state_t history[PULSE_HISTORY_CAP];   /* ring buffer: the last PULSE_HISTORY_CAP states */")
    types.append("    size_t history_len;")
    types.append("    size_t history_head;")
    types.append("    const char *last_error;")
    types.append(f"    const {mname}_hooks_t *hooks;")
    types.append("    void *hooks_ctx;")
    if safe:
        types.append("    const char *fault_reason;   /* why the safe state was latched; \"\" until then */")
    if watchdog:
        types.append(f"    uint32_t watchdog_left_ms;   /* fault when the ticks since the last feed reach {watchdog[0]} ms */")
    for f in fields:
        lim = f" /* limit {_bound(f.limit_lo)}..{_bound(f.limit_hi)} */" if f.limit_lo is not None else ""
        types.append(f"    {_field_c_type(f)} {_c_ident(f.name)};{lim}")
    types.append(f"}} {mname}_t;")
    types.append("")

    defs.append(f"static void {mname}_record_state({mname}_t *self, {mname}_state_t next_state) {{")
    defs.append("    self->history[self->history_head] = next_state;")
    defs.append("    self->history_head = (self->history_head + 1U) % PULSE_HISTORY_CAP;")
    defs.append("    if (self->history_len < PULSE_HISTORY_CAP) {")
    defs.append("        self->history_len += 1U;")
    defs.append("    }")
    defs.append("    self->state = next_state;")
    defs.append("}")
    defs.append("")

    defs.append(f"static void {mname}_entered({mname}_t *self) {{")
    if enter:
        defs.append("    if (self->hooks == NULL) {")
        defs.append("        return;")
        defs.append("    }")
        defs.append("    switch (self->state) {")
        for st in state_names:
            if st in enter:
                defs.append(f"    case {enum(st)}:")
                defs.append(f"        if (self->hooks->on_enter_{st} != NULL) {{")
                defs.append(f"            self->hooks->on_enter_{st}(self, self->hooks_ctx);")
                defs.append("        }")
                defs.append("        break;")
        defs.append("    default:")
        defs.append("        break;")
        defs.append("    }")
    else:
        defs.append("    (void)self;")
    defs.append("}")
    defs.append("")

    init_state = enum(state_names[0]) if state_names else "0"
    public(f"void {mname}_init({mname}_t *self)")
    defs.append("    size_t i;")
    defs.append(f"    self->state = {init_state};")
    defs.append("    self->history_len = 0U;")
    defs.append("    self->history_head = 0U;")
    defs.append('    self->last_error = "";')
    defs.append("    self->hooks = NULL;")
    defs.append("    self->hooks_ctx = NULL;")
    if safe:
        defs.append('    self->fault_reason = "";')
    if watchdog:
        defs.append(f"    self->watchdog_left_ms = {watchdog[0]}U;")
    for f in fields:
        d, lo, hi = _const(_first_attr(f, "default")), _const(f.limit_lo), _const(f.limit_hi)
        if d is not None and lo is not None and hi is not None and not lo <= d <= hi:
            raise ValueError(f"{m.name}.{f.name} starts at {_bound(f.default)}, outside its limit "
                             f"{_bound(f.limit_lo)}..{_bound(f.limit_hi)}")
    for f in fields:
        c_t = _c_type_for_typeref(f.type)
        init_val = "false" if c_t == "bool" else ('""' if c_t == "const char *" else "0")
        default_node = _first_attr(f, "default", "init", "expr", "value")
        if default_node is not None:
            init_val = _expr_to_c(default_node, "self->")
        defs.append(f"    self->{_c_ident(f.name)} = {init_val};")
    defs.append("    for (i = 0U; i < PULSE_HISTORY_CAP; ++i) {")
    defs.append(f"        self->history[i] = {init_state};")
    defs.append("    }")
    defs.append(f"    {mname}_record_state(self, {init_state});")
    defs.append("}")
    defs.append("")

    public(f"void {mname}_set_hooks({mname}_t *self, const {mname}_hooks_t *hooks, void *ctx)")
    defs.append("    self->hooks = hooks;")
    defs.append("    self->hooks_ctx = ctx;")
    defs.append("}")
    defs.append("")

    public(f"bool {mname}_is_final(const {mname}_t *self)")
    if finals:
        conds = " || ".join(f"self->state == {enum(fn)}" for fn in finals)
        defs.append(f"    return ({conds});")
    else:
        defs.append("    (void)self;   /* no final state: the machine never finishes */")
        defs.append("    return false;")
    defs.append("}")
    defs.append("")

    public(f"{mname}_state_t {mname}_history_at(const {mname}_t *self, size_t i)")
    defs.append("    /* i = 0 is the oldest state kept; i = history_len - 1 is the current state */")
    defs.append("    size_t oldest = (self->history_head + PULSE_HISTORY_CAP - self->history_len) % PULSE_HISTORY_CAP;")
    defs.append("    if (i >= self->history_len) {")
    defs.append("        return self->state;")
    defs.append("    }")
    defs.append("    return self->history[(oldest + i) % PULSE_HISTORY_CAP];")
    defs.append("}")
    defs.append("")

    if safe:
        public(f"pulse_status_t {mname}_fault({mname}_t *self, const char *reason)")
        defs.append(f"    /* latch the safe state '{safe}': nothing leaves it */")
        defs.append(f"    if ({mname}_is_final(self)) {{")
        defs.append("        return PULSE_ERR_FINAL_STATE;")
        defs.append("    }")
        defs.append('    self->fault_reason = (reason != NULL) ? reason : "fault";')
        defs.append(f"    {mname}_record_state(self, {enum(safe)});")
        defs.append(f"    {mname}_entered(self);")
        defs.append("    return PULSE_OK;")
        defs.append("}")
        defs.append("")
    if watchdog:
        public(f"void {mname}_feed({mname}_t *self)")
        defs.append(f"    if (!{mname}_is_final(self)) {{")
        defs.append(f"        self->watchdog_left_ms = {watchdog[0]}U;")
        defs.append("    }")
        defs.append("}")
        defs.append("")
        public(f"pulse_status_t {mname}_tick({mname}_t *self, uint32_t elapsed_ms)")
        defs.append(f"    if ({mname}_is_final(self)) {{")
        defs.append("        return PULSE_ERR_FINAL_STATE;")
        defs.append("    }")
        defs.append("    if (elapsed_ms >= self->watchdog_left_ms) {")
        defs.append("        self->watchdog_left_ms = 0U;")
        defs.append(f'        return {mname}_fault(self, "watchdog timeout");')
        defs.append("    }")
        defs.append("    self->watchdog_left_ms -= elapsed_ms;")
        defs.append("    return PULSE_OK;")
        defs.append("}")
        defs.append("")
    by_name = {_c_ident(f.name): f for f in fields}

    for ev in m.events or []:
        ev_name = _c_ident(ev.name)
        params_list = [f"{mname}_t *self"] + [f"{_c_type_for_typeref(p.type)} {_c_ident(p.name)}" for p in (ev.params or [])]
        public(f"pulse_status_t {mname}_{ev_name}({', '.join(params_list)})")
        for p in ev.params or []:
            defs.append(f"    (void){_c_ident(p.name)};")
        if finals:
            defs.append(f"    if ({mname}_is_final(self)) {{")
            defs.append(f'        self->last_error = "{m.name}: event \'{ev.name}\' after the machine has finished";')
            defs.append("        return PULSE_ERR_FINAL_STATE;")
            defs.append("    }")
        raw_sources = [_state_name(s) for s in (ev.sources or [])]
        if raw_sources and "*" not in raw_sources:
            src_conds = " || ".join(f"self->state == {enum(_c_ident(s))}" for s in raw_sources)
            defs.append(f"    if (!({src_conds})) {{")
            defs.append(f'        self->last_error = "{m.name}: event \'{ev.name}\' is not allowed in this state";')
            defs.append("        return PULSE_ERR_INVALID_TRANSITION;")
            defs.append("    }")
        if ev.guard is not None:
            defs.append(f"    if (!({_expr_to_c(ev.guard, 'self->')})) {{")
            defs.append(f'        self->last_error = "{m.name}: event \'{ev.name}\' refused: its when condition is false";')
            defs.append("        return PULSE_ERR_GUARD;")
            defs.append("    }")
        for stmt in ev.body or []:
            translated = False
            if isinstance(stmt, A.Assign):
                rhs = _first_attr(stmt, "expr", "value", "rhs", "val")
                if isinstance(stmt.target, A.Member):
                    t_sub = _first_attr(stmt.target, "obj", "value", "target")
                    t_field = _first_attr(stmt.target, "name", "field", "attr", default="field")
                    if isinstance(t_sub, A.SelfRef):
                        fname = _c_ident(t_field)
                        f = by_name.get(fname)
                        if f is not None and f.limit_lo is not None:
                            defs.extend(_checked_assign(m, mname, f, _expr_to_c(rhs, 'self->'), safe))
                        else:
                            defs.append(f"    self->{fname} = {_expr_to_c(rhs, 'self->')};")
                        translated = True
            if not translated:
                defs.append(f"    /* not translated (line {getattr(stmt, 'line', '?')}): {type(stmt).__name__} */")
        defs.append('    self->last_error = "";')
        defs.append(f"    {mname}_record_state(self, {enum(_c_ident(ev.target))});")
        defs.append(f"    {mname}_entered(self);")
        defs.append("    return PULSE_OK;")
        defs.append("}")
        defs.append("")


def _checked_assign(m: Any, mname: str, f: Any, rhs_c: str, safe: str | None) -> list[str]:
    """this.f = rhs for a field with a limit: out of range latches the safe state (if any)."""
    fname, c_t = _c_ident(f.name), _field_c_type(f)
    wide = "double" if c_t in ("double",) else "int64_t"
    lo, hi = _bound(f.limit_lo), _bound(f.limit_hi)
    msg = _c_str(f"{m.name}.{f.name} out of its limit {lo}..{hi}")
    out = ["    {",
           f"        {wide} value_ = {rhs_c};",
           f"        if (!(value_ >= {lo} && value_ <= {hi})) {{   /* NaN fails too */",
           f"            self->last_error = {msg};"]
    if safe:
        out.append(f"            (void){mname}_fault(self, {msg});")
    out += ["            return PULSE_ERR_LIMIT;",
            "        }",
            f"        self->{fname} = ({c_t})value_;",
            "    }"]
    return out


def _summary(body: Any) -> str:
    """A short, comment-safe description of an 'on enter' block."""
    parts = []
    for stmt in body or []:
        call = getattr(stmt, "expr", None)
        fn = getattr(call, "func", None)
        if isinstance(fn, A.Name):
            parts.append(f"{fn.name}(...);")
        else:
            parts.append(f"{type(stmt).__name__};")
    text = " ".join(parts) or "empty"
    return text.replace("*/", "* /")
