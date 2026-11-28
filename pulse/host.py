"""The host side of the Rust engine's bridge (v2.2).

The Rust engine runs the whole program. A few things are not part of the language but
of the world around it: the AI model behind consult(), the person answering form(),
choose(), pick() and confirm(), the records database, and web requests. For those the
engine sends a request line to this host and waits for the answer (see engine/src/host.rs):

    engine -> host   "\\x1e" + {"op": "consult" | "ask" | "records" | "store" | "http", ...}
    host -> engine   {"ok": ...}  or  {"error": {"kind", "message", "hint"}}

While answering a consult(), the model may call one of the program's functions as a tool;
the host then asks the engine to run it ({"call": ...}) and gets back {"text", "is_error"}.

Lines starting with "\\x1d" are log() messages for standard error; every other line is
the program's own output.
"""
from __future__ import annotations

import json
import os
import sys

from .errors import PulseError
from .interpreter import Interpreter, field_specs
from .model import AnthropicProvider, ModelError, ToolSpec, to_pulse_value

REQ, LOG = "\x1e", "\x1d"


class _Where:
    """Where an error happened, for code shared with the Python engine (the engine adds the place)."""
    line = col = 0
    file = None


class Host:
    def __init__(self, syms, consults: list, proc, out=None, model=None, ask=None, user=None):
        self.syms = syms
        self.consults = consults
        self.proc = proc
        self.out = out
        # The Python engine's helpers: model answers, forms, the records store, HTTP.
        self.it = Interpreter(syms, out=out or print, model=model, ask=ask, user=user)
        self.user = user

    # ---- the line protocol --------------------------------------------------------------
    def send(self, obj) -> None:
        self.proc.stdin.write((json.dumps(obj) + "\n").encode("utf-8"))
        self.proc.stdin.flush()

    def relay(self, line: str) -> None:
        if line.startswith(LOG):
            sys.stdout.flush()
            print(line[1:], file=sys.stderr, flush=True)
        elif self.out is not None:
            self.out(line)
        else:
            sys.stdout.write(line + "\n")
            sys.stdout.flush()

    def serve(self, until_reply: bool = False):
        """Pass the program's output on and answer its requests. With until_reply, return the
        engine's answer to a tool call; otherwise run until the engine's output ends."""
        for raw in self.proc.stdout:
            line = raw.decode("utf-8", errors="replace").rstrip("\n")
            if not line.startswith(REQ):
                self.relay(line)
                continue
            msg = json.loads(line[1:])
            if "op" not in msg:
                if until_reply:
                    return msg
                continue
            try:
                answer = {"ok": self.handle(msg)}
            except PulseError as err:
                d = err.diag
                answer = {"error": {"kind": d.kind, "message": d.message, "hint": d.hint}}
            except ModelError as err:
                answer = {"error": {"kind": "ModelError", "message": str(err), "hint": None}}
            except Exception as err:  # noqa: BLE001 - reported as a runtime error, not a crash of the bridge
                answer = {"error": {"kind": "PythonCrash", "message": f"{type(err).__name__}: {err}", "hint": None}}
            self.send(answer)
        return None

    # ---- requests -----------------------------------------------------------------------
    def handle(self, msg: dict):
        op = msg["op"]
        if op == "consult":
            return self.consult(msg)
        if op == "ask":
            return self.ask(msg["kind"], msg["spec"])
        if op == "records":
            return self.records(msg["target"], msg["base"], msg["encrypted"])
        if op == "store":
            if self.it.store is None:
                raise PulseError("DataError", "no records are open")
            return getattr(self.it.store, msg["method"])(*msg["args"])
        if op == "http":
            kw = {"headers": dict(msg["headers"])}
            if msg["body"] is not None:
                kw["body"] = msg["body"]
            n = "http_post" if msg["method"] == "POST" else "http_get"
            return self.it.http(n, _Where(), msg["url"], kw)
        if op == "fhir_load":
            return self.fhir_load(msg["class"], msg["path"], msg["shown"])
        if op == "fhir_export":
            return self.fhir_export(msg)
        raise PulseError("InternalError", f"unknown host request {op!r}")

    def fhir_load(self, cname: str, full: str, shown: str) -> dict:
        """The records in a FHIR bundle as text values; the engine builds and checks them."""
        from . import fhir as F
        ci = self.syms.classes[cname]
        try:
            bundle = F.read_bundle(full)
        except OSError as err:
            raise PulseError("DataError", f"cannot read {shown}: {err.strerror}")
        except F.FhirError as err:
            raise PulseError("DataError", str(err))
        sources = {n: F.source_of(fi) for n, fi in ci.fields.items()}
        kind = F.resource_kind(sources.values())
        records, error, as_of = [], None, None
        try:
            if kind == "Patient":
                for res in bundle.of_type("Patient"):
                    texts = {n: (bundle.patient_value(res, src) if src.startswith("Patient.")
                                 else bundle.observation_value(res, src))
                             for n, src in sources.items() if src}
                    records.append({"texts": texts, "where": f"{bundle.name} Patient/{res.get('id')}",
                                    "ref": f"Patient/{res.get('id')}", "ready": {}})
                as_of = bundle.as_of.isoformat() if bundle.as_of else None
            elif kind == "Claim":
                for res in bundle.of_type("Claim"):
                    where = f"{bundle.name} Claim/{res.get('id')}"
                    texts, ready = {}, {}
                    for n, src in sources.items():
                        if src == "Claim.item":
                            item_ci = self.syms.classes[ci.fields[n].type.elem.cls]
                            item_src = {k: F.source_of(f) for k, f in item_ci.fields.items()}
                            items = []
                            for j, it in enumerate(bundle.claim_value(res, src), start=1):
                                t = {k: bundle.item_value(it, sp) for k, sp in item_src.items() if sp}
                                items.append({"texts": t, "where": f"{where} item {j}"})
                            ready[n] = {"class": item_ci.name, "items": items}
                        elif src:
                            texts[n] = bundle.claim_value(res, src)
                    records.append({"texts": texts, "where": where, "ready": ready,
                                    "ref": bundle.claim_value(res, "Claim.patient") or None})
            else:
                for res in bundle.of_type("MedicationAdministration"):
                    texts = {n: bundle.medadmin_value(res, src) for n, src in sources.items() if src}
                    records.append({"texts": texts, "ready": {},
                                    "where": f"{bundle.name} MedicationAdministration/{res.get('id')}",
                                    "ref": bundle.medadmin_value(res, "MedicationAdministration.patient") or None})
        except F.FhirError as err:
            error = f"{bundle.name}: {err}"
        texts_only = lambda d: {k: (None if v is None else str(v)) for k, v in d.items()}  # noqa: E731
        for r in records:
            r["texts"] = texts_only(r["texts"])
            for item in r["ready"].values():
                for it in item["items"]:
                    it["texts"] = texts_only(it["texts"])
        return {"records": records, "error": error, "as_of": as_of, "file": bundle.name, "kind": kind}

    def fhir_export(self, msg: dict) -> None:
        from datetime import datetime, timezone
        from . import fhir as F
        history = [dict(h, value=self.it.from_json(h["value"])) for h in msg["history"]]
        start = datetime.fromisoformat(msg["base"]) if msg["base"] else \
            datetime.fromtimestamp(msg["started"], timezone.utc)
        bundle = F.administrations_bundle(history, start)
        try:
            with open(msg["path"], "w", encoding="utf-8") as fh:
                json.dump(bundle, fh, indent=2)
                fh.write("\n")
        except OSError as err:
            raise PulseError("DataError", f"cannot write {msg['shown']}: {err.strerror}")
        return None

    def consult(self, msg: dict) -> dict:
        e = self.consults[msg["id"]]
        it = self.it
        expect = it.expect_for(it.resolver.resolve(e.expect))
        tools = [self.tool(self.syms.functions[tn.name], msg["line"]) for tn in e.tools]
        if it.model is None:
            it.model = AnthropicProvider()
        raw = it.model.ask(msg["prompt"], expect, tools) if tools else it.model.ask(msg["prompt"], expect)
        value, reason = to_pulse_value(raw, expect)
        out = {"reason": reason, "model": it.model.name()}
        if expect.kind == "record":
            out["class"] = expect.cls
            out["texts"] = {n: (None if v is None else _fmt(v)) for n, v in value.items()}
        else:
            out["value"] = it.to_json(value)
        return out

    def tool(self, mi, line: int) -> ToolSpec:
        """A program function the model may call; the engine runs it (and logs it)."""
        it = self.it
        params = [(pname, it.expect_for(ptype)) for pname, ptype in mi.params]
        sig = ", ".join(f"{pname}: {ptype}" for pname, ptype in mi.params)
        desc = (f"Pulse action {mi.name}({sig}) -> {mi.ret}. A deterministic rule from the program; "
                "quantities are given as a value and a unit.")

        def run(data: dict):
            args, error = [], None
            try:
                for pname, ex in params:
                    if pname not in data:
                        raise ModelError(f"missing '{pname}'")
                    raw = data[pname]
                    if ex.kind in ("quantity", "number"):
                        v, _ = to_pulse_value({"value": raw["value"] if isinstance(raw, dict) else raw,
                                               "unit": raw.get("unit") if isinstance(raw, dict) else None,
                                               "reason": "tool input"}, ex)
                    else:
                        v, _ = to_pulse_value({"value": raw, "reason": "tool input"}, ex)
                    args.append([pname, it.to_json(v)])
            except (ModelError, TypeError, AttributeError) as err:
                error = str(err)
            self.send({"call": mi.name, "args": args, "error": error, "line": line})
            reply = self.serve(until_reply=True) or {"text": "error: the program stopped", "is_error": True}
            return reply["text"], reply["is_error"]

        return ToolSpec(mi.name, desc, params, run)

    def ask(self, kind: str, spec: dict) -> dict:
        if kind == "form":
            ci = self.syms.classes[spec["class"]]
            spec = {"class": ci.name, "fields": field_specs(ci)}
        else:
            spec = dict(spec, user=self.user)
        try:
            answer = self.it.ask(kind, spec)
        except EOFError:
            return {"eof": True}
        return {"answer": answer, "retry": bool(getattr(self.it.ask, "retry", False))}

    def records(self, target: str, base: str, encrypted: bool) -> dict:
        from .store import StoreError, is_postgres, open_store, safe_url
        pg = is_postgres(target)
        full = target if pg or os.path.isabs(target) else os.path.join(base, target)
        passphrase = None
        if encrypted:
            passphrase = os.environ.get("PULSE_DB_KEY")
            if not passphrase:
                raise PulseError("DataError", "encrypted records need a passphrase in PULSE_DB_KEY", hint=
                                 "set it in this terminal, never in the code: export PULSE_DB_KEY='a long phrase only you know' "
                                 "(Windows CMD: set PULSE_DB_KEY=..., PowerShell: $env:PULSE_DB_KEY=\"...\")")
        try:
            self.it.store = open_store(full, passphrase)
        except StoreError as err:
            raise PulseError("DataError", str(err))
        self.it.store_path, self.it.store_key = full, passphrase
        return {"file": safe_url(target) if pg else os.path.basename(target), "doses": self.it.store.doses()}


def _fmt(v) -> str:
    from .interpreter import fmt
    return fmt(v)
