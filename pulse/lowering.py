"""v2.7 constructs written with older ones.

Both engines run these lowered forms, so they behave the same to the last audit entry:

  * `retry` becomes a loop of try/catch blocks with wait() between attempts (both engines);
  * contracts (requires, ensures, invariant) become checks that stop with ContractViolation
    (the Rust engine; the Python engine checks them directly, with the same messages).
"""
from __future__ import annotations

import copy

from . import ast as A


def _n(node, cls, *args, **kw):
    out = cls(node.line, node.col, *args, **kw)
    f = getattr(node, "file", None)
    if f is not None:
        out.file = f
    return out


def retry_statements(r: A.Retry) -> list:
    """retry N times every D backoff F { body } else (e) { fallback }  as plain statements."""
    cached = getattr(r, "_lowered", None)
    if cached is not None:
        return cached
    tag = f"__retry_{r.line}_{r.col}"
    left, delay, done, err = tag + "_left", tag + "_wait", tag + "_done", tag + "_error"

    def name(x):
        return _n(r, A.Name, x)

    out = [_n(r, A.Let, left, None, r.times)]
    # a count worked out while running (a variable) is checked here; a literal is checked before running
    bad = _n(r, A.Binary, "or",
             _n(r, A.Binary, "<", name(left), _n(r, A.Num, 1.0, None)),
             _n(r, A.Binary, "!=", _n(r, A.Call, name("floor"), [name(left)], {}), name(left)))
    out.append(_n(r, A.If, bad, [_n(r, A.Fail, "TypeError", _n(r, A.Interp, [
        "retry needs a whole number of times, at least 1; got ", name(left)]))], None))
    if r.every is not None:
        out.append(_n(r, A.Let, delay, None, r.every))
    out.append(_n(r, A.Let, done, None, _n(r, A.Bool, False)))
    one = _n(r, A.Num, 1.0, None)
    zero = _n(r, A.Num, 0.0, None)
    handler = []
    if r.every is not None:
        handler.append(_n(r, A.ExprStmt, _n(r, A.Call, name("wait"), [name(delay)], {})))
        if r.backoff is not None:
            handler.append(_n(r, A.Assign, name(delay), _n(r, A.Binary, "*", name(delay), r.backoff)))
    attempt = _n(r, A.Try, list(r.body) + [_n(r, A.Assign, name(done), _n(r, A.Bool, True))], err, handler, None)
    if r.fallback is not None:
        last = [_n(r, A.Try, list(r.body), r.var or err, list(r.fallback), None)]
    else:
        last = list(r.body)
    last = last + [_n(r, A.Assign, name(done), _n(r, A.Bool, True))]
    loop_body = [
        _n(r, A.Assign, name(left), _n(r, A.Binary, "-", name(left), one)),
        _n(r, A.If, _n(r, A.Binary, ">", name(left), zero), [attempt], last),
    ]
    out.append(_n(r, A.While, _n(r, A.Unary, "not", name(done)), loop_body))
    r._lowered = out
    return out


# ---- contracts, for the Rust engine ---------------------------------------------------------
def contract_message(c: A.Contract, where: str):
    """The message a broken contract stops with (an expression)."""
    if c.message is not None:
        return _n(c, A.Interp, [f"{where}: ", c.message])
    return _n(c, A.Str, f"{where}: {c.kind} {c.text}")


def contract_check(c: A.Contract, where: str):
    return _n(c, A.If, _n(c, A.Unary, "not", c.cond), [_n(c, A.Fail, "ContractViolation", contract_message(c, where))], None)


def with_contracts(body: list, requires: list, ensures: list, where: str, ret_type, post_extra: list) -> list:
    """A function body that checks its requires first and its ensures (and post_extra) on
    every way out. 'result' holds the value being returned.

    A return inside try ... finally is checked at the end of the outermost such finally block,
    after every finally block has run, as the Python engine does (it checks once the call is over)."""
    post = [contract_check(c, where) for c in ensures] + list(post_extra)
    out = [contract_check(c, where) for c in requires]
    if not post:
        return out + list(body)
    if any(_returns_in_finally_try(s) for s in body):
        out += [_n(body[0], A.Let, _RESULT, None, _n(body[0], A.NoneLit)),
                _n(body[0], A.Let, _RETURNING, None, _n(body[0], A.Bool, False))]
    out += [_rewrite_returns(s, post, ret_type) for s in body]
    if not body or not isinstance(body[-1], A.Return):
        # falling off the end: only a function without a value can (its ensures have no 'result')
        returns_value = ret_type is not None and getattr(ret_type, "name", None) != "void"
        out += list(post_extra) if returns_value else copy.copy(post)
    return out


_RESULT, _RETURNING = "__contract_result", "__contract_returning"
_BLOCKS = ("then", "els", "body", "handler", "final", "default", "fallback")


def _children(s):
    if isinstance(s, A.ActionDecl) or not isinstance(s, A.Node):
        return []
    out = []
    for k in _BLOCKS:
        v = getattr(s, k, None)
        if isinstance(v, list):
            out += [x for x in v if isinstance(x, A.Node)]
    if isinstance(s, A.Switch):
        for _, b in s.cases:
            out += b
    return out


def _has_return(s) -> bool:
    return isinstance(s, A.Return) or any(_has_return(x) for x in _children(s))


def _returns_in_finally_try(s) -> bool:
    if isinstance(s, A.Try) and s.final and any(_has_return(x) for x in list(s.body) + list(s.handler or [])):
        return True
    return any(_returns_in_finally_try(x) for x in _children(s))


def _rewrite_returns(s, post, ret_type, deferred=False):
    """deferred: inside a try whose finally block will run the checks."""
    if isinstance(s, A.Return):
        if deferred:
            flag = _n(s, A.Assign, _n(s, A.Name, _RETURNING), _n(s, A.Bool, True))
            if s.expr is None:
                return _n(s, A.If, _n(s, A.Bool, True), [flag, s], None)
            keep = _n(s, A.Assign, _n(s, A.Name, _RESULT), s.expr)
            ret = _n(s, A.Return, _n(s, A.Name, _RESULT), s.because)
            return _n(s, A.If, _n(s, A.Bool, True), [keep, flag, ret], None)
        if s.expr is None:
            return _n(s, A.If, _n(s, A.Bool, True), list(post) + [s], None)
        let = _n(s, A.Let, "result", ret_type, s.expr)
        ret = _n(s, A.Return, _n(s, A.Name, "result"), s.because)
        return _n(s, A.If, _n(s, A.Bool, True), [let] + list(post) + [ret], None)
    if isinstance(s, A.ActionDecl) or not isinstance(s, A.Node):
        return s
    new = copy.copy(s)
    new.__dict__.pop("_lowered", None)
    owner = (isinstance(s, A.Try) and s.final and not deferred
             and any(_has_return(x) for x in list(s.body) + list(s.handler or [])))
    for k, v in vars(s).items():
        if isinstance(v, list) and v and all(isinstance(x, A.Node) for x in v) and k in _BLOCKS:
            inner = deferred or (owner and k in ("body", "handler"))
            setattr(new, k, [_rewrite_returns(x, post, ret_type, inner) for x in v])
    if isinstance(s, A.Switch):
        new.cases = [(labels, [_rewrite_returns(x, post, ret_type, deferred) for x in b]) for labels, b in s.cases]
    if owner:
        checks = list(post)
        if ret_type is not None and getattr(ret_type, "name", None) != "void":
            checks = [_n(s, A.Let, "result", ret_type, _n(s, A.Name, _RESULT))] + checks
        new.final = list(new.final) + [_n(s, A.If, _n(s, A.Name, _RETURNING), checks, None)]
    return new
