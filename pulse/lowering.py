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
    every way out. 'result' holds the value being returned."""
    post = [contract_check(c, where) for c in ensures] + list(post_extra)
    out = [contract_check(c, where) for c in requires]
    if not post:
        return out + list(body)
    out += [_rewrite_returns(s, post, ret_type) for s in body]
    if not body or not isinstance(body[-1], A.Return):
        out += copy.copy(post)      # falling off the end of a function without a value
    return out


def _rewrite_returns(s, post, ret_type):
    if isinstance(s, A.Return):
        if s.expr is None:
            return _n(s, A.If, _n(s, A.Bool, True), list(post) + [s], None)
        let = _n(s, A.Let, "result", ret_type, s.expr)
        ret = _n(s, A.Return, _n(s, A.Name, "result"), s.because)
        return _n(s, A.If, _n(s, A.Bool, True), [let] + list(post) + [ret], None)
    if isinstance(s, A.ActionDecl) or not isinstance(s, A.Node):
        return s
    new = copy.copy(s)
    new.__dict__.pop("_lowered", None)
    for k, v in vars(s).items():
        if isinstance(v, list) and v and all(isinstance(x, A.Node) for x in v) and k in (
                "then", "els", "body", "handler", "final", "default", "fallback"):
            setattr(new, k, [_rewrite_returns(x, post, ret_type) for x in v])
    if isinstance(s, A.Switch):
        new.cases = [(labels, [_rewrite_returns(x, post, ret_type) for x in b]) for labels, b in s.cases]
    return new
