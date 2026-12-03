"""State machines (v2.7).

    machine Infusion {
        states idle, running, paused, alarm, done;     // the first state is where it starts
        final done;
        event start(mL/hours r): idle -> running when r > 0 mL/hours { self.rate = r; }
        event occlusion: running, paused -> alarm;
        event stop: * -> done;                          // from any state that is not final
        on enter alarm { alert("Infusion line blocked", level: "urgent"); }
    }

Before the program is checked, a machine is checked as a graph (every state can be reached
from the start, no state other than a final one is a dead end, nothing leaves a final state)
and then becomes two ordinary declarations that both engines already run:

  * an enum `InfusionState` of its states, and
  * a class `Infusion` with its fields and functions, plus `state` (an InfusionState), `history`
    (every state it has been in), `can(event)` and one function per event. An event that is not
    allowed in the current state, or whose `when` guard is false, stops with `TransitionError`
    (which `try ... catch` can handle). Each change of state is a field update, so it is in the
    audit log.
"""
from __future__ import annotations

from . import ast as A
from .errors import Diagnostic, did_you_mean

GENERATED = ("state", "history", "can", "is_final")
SAFE_GENERATED = ("fault", "fault_reason")            # v2.19: with 'safe STATE;'
WATCHDOG_GENERATED = ("feed", "tick", "watchdog_left")  # v2.19: with 'watchdog N s;'


def _tag(node, src) -> None:
    """Give generated nodes the file (and library) of the machine they came from."""
    file = getattr(src, "file", None)

    def walk(n):
        if isinstance(n, A.Node):
            if file is not None and getattr(n, "file", None) is None:
                n.file = file
            for v in vars(n).values():
                walk(v)
        elif isinstance(n, (list, tuple)):
            for x in n:
                walk(x)
        elif isinstance(n, dict):
            for x in n.values():
                walk(x)
    walk(node)


def lower(items: list) -> tuple[list, list]:
    out, diags = [], []
    for item in items:
        if isinstance(item, A.MachineDecl):
            out.extend(_lower_one(item, diags))
        else:
            out.append(item)
    return out, diags


def _has_return(stmts) -> A.Node | None:
    found = None

    def walk(n):
        nonlocal found
        if found is not None:
            return
        if isinstance(n, A.Return):
            found = n
        elif isinstance(n, A.ActionDecl):
            return
        elif isinstance(n, A.Node):
            for v in vars(n).values():
                walk(v)
        elif isinstance(n, (list, tuple)):
            for x in n:
                walk(x)
    walk(stmts)
    return found


def _lower_one(m: A.MachineDecl, diags: list) -> list:
    file = getattr(m, "file", None)

    def err(line, col, msg, hint=None):
        diags.append(Diagnostic("MachineError", msg, line, col, hint, file=file))

    names = []
    for name, line, col in m.states:
        if name in names:
            err(line, col, f"state '{name}' is listed twice in machine {m.name}")
        else:
            names.append(name)
    finals = []
    for name, line, col in m.finals:
        if name not in names:
            err(line, col, f"machine {m.name} has no state '{name}'", did_you_mean(name, names))
        elif name not in finals:
            finals.append(name)
    start = names[0]
    if start in finals:
        err(m.line, m.col, f"machine {m.name} starts in '{start}', which is final: nothing could ever happen")

    safe, wd = getattr(m, "safe", None), getattr(m, "watchdog", None)
    reserved = GENERATED + (SAFE_GENERATED if safe else ()) + (WATCHDOG_GENERATED if wd else ())
    if safe:
        sname, sl, sc = safe
        if sname not in names:
            err(sl, sc, f"machine {m.name} has no state '{sname}'", did_you_mean(sname, names))
        elif sname == start:
            err(sl, sc, f"the safe state '{sname}' can't be where machine {m.name} starts")
        elif sname not in finals:
            finals.append(sname)            # a safe state is latched: nothing leaves it
    if wd and not safe:
        err(wd[1], wd[2], f"a watchdog needs a safe state to fall back to",
            "add e.g. 'safe alarm;' and make alarm a state")
    taken = {f.name for f in m.fields} | {f.name for f in m.methods}
    for g in reserved:
        if g in taken:
            node = next(x for x in m.fields + m.methods if x.name == g)
            err(node.line, node.col, f"'{g}' is made by machine {m.name} itself; choose another name")
    seen_events = set()
    edges: dict = {n: set() for n in names}
    for ev in m.events:
        if ev.name in seen_events:
            err(ev.line, ev.col, f"event '{ev.name}' is written twice in machine {m.name}",
                "list every state it can happen in: event stop: running, paused -> done")
        seen_events.add(ev.name)
        if ev.name in taken or ev.name in reserved:
            err(ev.line, ev.col, f"event '{ev.name}' has the same name as a field or function of {m.name}")
        tl, tc = getattr(ev, "target_pos", (ev.line, ev.col))
        if ev.target not in names:
            err(tl, tc, f"machine {m.name} has no state '{ev.target}'", did_you_mean(ev.target, names))
        for src, line, col in ev.sources:
            if src == "*":
                continue
            if src not in names:
                err(line, col, f"machine {m.name} has no state '{src}'", did_you_mean(src, names))
            elif src in finals:
                err(line, col, f"'{src}' is a final state: nothing can happen after it",
                    f"remove '{src}' from event {ev.name}, or don't make it final")
        if ev.body:
            r = _has_return(ev.body)
            if r is not None:
                err(r.line, r.col, f"an event can't return: the state changes after its block",
                    "work out values in a function and call it from the event")
        srcs = [s for s, _, _ in ev.sources]
        froms = [n for n in names if n not in finals] if "*" in srcs else [s for s in srcs if s in names]
        if ev.target in names:
            for s in froms:
                edges[s].add(ev.target)
    if safe and safe[0] in names:
        for n in names:
            if n not in finals:
                edges[n].add(safe[0])       # fault() can happen in any state that is not final
    for st, (body, line, col) in m.enter.items():
        if st not in names:
            err(line, col, f"machine {m.name} has no state '{st}'", did_you_mean(st, names))
    if not any(d.severity == "error" and d.file == file and d.kind == "MachineError" for d in diags):
        reach, todo = {start}, [start]
        while todo:
            for nxt in edges[todo.pop()]:
                if nxt not in reach:
                    reach.add(nxt)
                    todo.append(nxt)
        for name, line, col in m.states:
            if name not in reach:
                err(line, col, f"state '{name}' of machine {m.name} can never be reached from '{start}'",
                    "add an event that leads to it, or remove it")
            elif name not in finals and not edges[name]:
                err(line, col, f"machine {m.name} would be stuck in '{name}': no event leaves it",
                    f"add an event from '{name}', or mark it final: final {name};")
    return _build(m, names, finals, start)


def _build(m: A.MachineDecl, names: list, finals: list, start: str) -> list:
    L, C = m.line, m.col
    ename = m.name + "State"
    enum = A.EnumDecl(L, C, ename, list(names))

    def T(name):
        return A.TypeRef(L, C, "name", name=name)

    def val(state, line=L, col=C):
        return A.Member(line, col, A.Name(line, col, ename), state)

    def me(line=L, col=C):
        return A.SelfRef(line, col)

    def state(line=L, col=C):
        return A.Member(line, col, me(line, col), "state")

    def is_one(states, line, col):
        cond = None
        for s in states:
            c = A.Binary(line, col, "==", state(line, col), val(s, line, col))
            cond = c if cond is None else A.Binary(line, col, "or", cond, c)
        return cond if cond is not None else A.Bool(line, col, False)

    fields = list(m.fields)
    fields.append(A.FieldDecl(L, C, "state", T(ename), default=val(start)))
    fields.append(A.FieldDecl(L, C, "history", A.TypeRef(L, C, "generic", name="List", args=[T(ename)]),
                              default=A.ListLit(L, C, [val(start)])))
    methods = list(m.methods)

    # can(event): is this event allowed in the current state?
    ev_param = A.Param(L, C, "event", T("Text"))
    body = []
    for ev in m.events:
        srcs = [s for s, _, _ in ev.sources]
        allowed = [n for n in names if n not in finals] if "*" in srcs else srcs
        body.append(A.If(L, C, A.Binary(L, C, "==", A.Name(L, C, "event"), A.Str(L, C, ev.name)),
                         [A.Return(L, C, is_one(allowed, L, C))], None))
    body.append(A.Return(L, C, A.Bool(L, C, False)))
    can = A.ActionDecl(L, C, "can", [ev_param], T("Bool"), body)
    can.generated = True
    methods.append(can)
    fin = A.ActionDecl(L, C, "is_final", [], T("Bool"), [A.Return(L, C, is_one(finals, L, C))])
    fin.generated = True
    methods.append(fin)

    for ev in m.events:
        l, c = ev.line, ev.col
        srcs = [s for s, _, _ in ev.sources]
        stmts = []
        if "*" in srcs:
            check = A.Unary(l, c, "not", is_one(finals, l, c)) if finals else None
        else:
            check = is_one(srcs, l, c)
        if check is not None:
            msg = A.Interp(l, c, [f"{m.name}: event '{ev.name}' is not allowed when the state is ", state(l, c)])
            stmts.append(A.If(l, c, A.Unary(l, c, "not", check), [A.Fail(l, c, "TransitionError", msg)], None))
        if ev.guard is not None:
            g = ev.guard
            gl, gc = getattr(ev, "guard_pos", None) or (g.line, g.col)
            text = getattr(ev, "guard_text", "") or "its 'when' condition"
            msg = A.Str(gl, gc, f"{m.name}: event '{ev.name}' refused: {text} is false")
            stmts.append(A.If(gl, gc, A.Unary(gl, gc, "not", g),
                              [A.Fail(gl, gc, "TransitionError", msg)], None))
        stmts.extend(ev.body or [])
        tl, tc = getattr(ev, "target_pos", (l, c))
        stmts.append(A.Assign(tl, tc, state(tl, tc), val(ev.target, tl, tc)))
        stmts.append(A.ExprStmt(tl, tc, A.Call(tl, tc, A.Member(tl, tc, A.Member(tl, tc, me(tl, tc), "history"), "append"),
                                               [val(ev.target, tl, tc)], {})))
        if ev.target in m.enter:
            stmts.extend(m.enter[ev.target][0])
        fn = A.ActionDecl(l, c, ev.name, list(ev.params), None, stmts)
        fn.generated = True
        fn.doc = getattr(ev, "doc", None)
        fn.event = ev
        methods.append(fn)

    if getattr(m, "safe", None):
        f2, m2 = _safety(m, ename)
        fields.extend(f2)
        methods.extend(m2)

    cls = A.ClassDecl(L, C, m.name, None, fields, methods, [], m.doc)
    cls.machine = m
    cls.satisfies = getattr(m, "satisfies", [])
    for item in (enum, cls):
        for attr in ("library", "stdlib", "builtin"):
            if hasattr(m, attr):
                setattr(item, attr, getattr(m, attr))
        _tag(item, m)
    return [enum, cls]


def _safety(m: A.MachineDecl, ename: str) -> tuple[list, list]:
    """v2.19: fault(reason) latches the safe state; with a watchdog, feed() and tick(dt).

    Written as Pulse and parsed, so both engines (and the checker) see ordinary code. The
    watchdog counts in ms with a resolution of 1 ms, as the C target does (< 0.5 ms is zero, so
    sums of decimal ticks such as 100 ms cannot miss the deadline by a rounding error)."""
    from .parser import parse
    safe, sl, sc = m.safe
    src = f"""class G__ {{
    Text fault_reason = "";
    function void fault(Text reason) {{
        if (this.is_final()) {{ return; }}
        this.fault_reason = reason;
        this.state = {ename}.{safe};
        this.history.append({ename}.{safe});
    }}
"""
    if m.watchdog:
        ms = m.watchdog[0]
        src += f"""    ms watchdog_left = {ms} ms;
    function void feed() {{
        if (this.is_final()) {{ return; }}
        this.watchdog_left = {ms} ms;
    }}
    function void tick(ms dt) requires dt >= 0 ms else "time can't run backwards" {{
        if (this.is_final()) {{ return; }}
        this.watchdog_left = this.watchdog_left - dt;
        if (this.watchdog_left < 0.5 ms) {{
            this.watchdog_left = 0 ms;
            this.fault("watchdog timeout");
        }}
    }}
"""
    cls = parse(src + "}\n").items[0]

    def place(n):
        if isinstance(n, A.Node):
            n.line, n.col = sl, sc
            for v in vars(n).values():
                place(v)
        elif isinstance(n, (list, tuple)):
            for x in n:
                place(x)
    place(cls)
    fault = next(x for x in cls.methods if x.name == "fault")
    if safe in m.enter:
        fault.body.extend(m.enter[safe][0])
    for x in cls.methods:
        x.generated = True
    return list(cls.fields), list(cls.methods)
