//! Agents inside the safety cage: proposals, constraints, specialist reviews, sign-off,
//! administration and dose history. Messages and audit entries match the Python engine.

use crate::audit::Py;
use crate::value::*;
use crate::vm::{mk_err, mk_err_hint, Dose, PErr, Vm};
use std::cell::RefCell;
use std::rc::Rc;

type R<T> = Result<T, PErr>;

pub const NAMES: &[&str] = &["panel", "resolve", "signoff", "administer", "doses_given", "total_given"];

fn cage<T>(msg: String, pos: u32) -> R<T> {
    mk_err("SafetyCage", msg, pos)
}

fn proposal(p: &Value) -> R<Rc<RefCell<Proposal>>> {
    match p {
        Value::Proposal(p) => Ok(p.clone()),
        _ => mk_err("InternalError", "not a proposal".into(), u32::MAX),
    }
}

fn kwarg<'a>(kw: &'a [(String, Value)], k: &str) -> Option<&'a Value> {
    kw.iter().find(|(n, _)| n == k).map(|(_, v)| v)
}

impl Vm {
    /// Python's str() of a 'because' value.
    pub fn trace_str(&self, t: &Value) -> String {
        match t {
            Value::None => "None".into(),
            other => self.fmt(other),
        }
    }

    fn trace_py(&self, t: &Value) -> Py {
        match t {
            Value::None => Py::None,
            other => Py::Str(self.fmt(other)),
        }
    }

    fn msgs(&self, l: &[Value]) -> Vec<String> {
        l.iter().map(|m| self.fmt(m)).collect()
    }

    /// Run a constraint or review function and collect what it reports.
    fn run_check(&mut self, func: u32, args: Vec<Value>) -> R<Vec<Value>> {
        let saved = self.violations.replace(vec![]);
        let r = self.call(func, args);
        let found = std::mem::replace(&mut self.violations, saved).unwrap_or_default();
        r?;
        Ok(found)
    }

    pub fn call_agent(&mut self, aid: u32, name: &str, args: Vec<Value>, kw: Vec<(String, Value)>, pos: u32) -> R<Value> {
        let (fid, consult) = match self.p.agents[aid as usize].methods.get(name) {
            Some(&m) => m,
            None => return mk_err("InternalError", format!("no action {name}"), pos),
        };
        let source = format!("{}.{}", self.p.agents[aid as usize].name, name);
        if consult {
            let refuses = |v: &Value| -> bool {
                if let Value::Obj(o) = v {
                    let ci = &self.p.classes[o.class as usize];
                    if let Some(&i) = ci.field_index.get("consent") {
                        if let Some(Some(Value::List(l))) = o.fields.borrow().get(i) {
                            return !l.borrow().iter().any(|x| matches!(x, Value::Text(t) if &**t == "ai"));
                        }
                    }
                }
                false
            };
            if args.iter().chain(kw.iter().map(|(_, v)| v)).any(refuses) {
                let trace = "not run: no consent for AI";
                let p = Proposal {
                    value: Value::None,
                    trace: Value::text(trace),
                    source: source.clone(),
                    status: "blocked".into(),
                    violations: vec!["consent: the patient has not consented to AI (\"ai\")".into()],
                    signed_by: None,
                    inputs: vec![],
                    method: Some(source.clone()),
                    conflicts: vec![],
                    reviews: vec![],
                };
                self.record("proposal", vec![("source", Py::Str(source)), ("value", Py::s("none")),
                    ("status", Py::s("blocked")), ("trace", Py::s(trace))], pos);
                return Ok(Value::Proposal(Rc::new(RefCell::new(p))));
            }
        }
        let mut posv = vec![Value::Agent(aid)];
        posv.extend(args);
        let a = self.bind(fid, posv, &kw)?;
        let mut inputs = vec![];
        for (i, v) in a.iter().enumerate().skip(1) {
            let f = &self.p.funcs[fid as usize];
            let n = f.param_names[i].clone();
            let v = match (f.param_types[i], v) {
                (Some(t), Value::Num(..)) => self.coerce(v.clone(), t)?,
                _ => v.clone(),
            };
            inputs.push((n, v));
        }
        let saved = std::mem::replace(&mut self.last_trace, Value::None);
        let r = self.call(fid, a);
        let trace = std::mem::replace(&mut self.last_trace, saved);
        let value = r.map_err(|mut e| {
            if e.pos == u32::MAX {
                e.pos = pos;
            }
            e
        })?;
        let mut violations = vec![];
        let ncons = self.p.agents[aid as usize].constraints.len();
        for ci in 0..ncons {
            let c = &self.p.agents[aid as usize].constraints[ci];
            let binding = match c.bindings.get(name) {
                Some(Some(b)) => b.clone(),
                _ => continue,
            };
            let (cname, cfunc, cnum) = (c.name.clone(), c.func, c.num);
            let units = cnum.and_then(|t| self.p.numtypes[t as usize].units.clone());
            let v = match cnum {
                Some(t) => self.coerce(value.clone(), t)?,
                None => value.clone(),
            };
            let mut cargs = vec![Value::Agent(aid), v];
            for b in &binding {
                cargs.push(inputs.iter().find(|(n, _)| n == b).map(|x| x.1.clone()).unwrap_or(Value::None));
            }
            let saved_cur = self.current.replace((source.clone(), units));
            let found = self.run_check(cfunc, cargs);
            self.current = saved_cur;
            for m in self.msgs(&found?) {
                violations.push(format!("{cname}: {m}"));
            }
        }
        let status = if violations.is_empty() { "pending_signoff" } else { "blocked" };
        let (vs, tp) = (self.fmt(&value), self.trace_py(&trace));
        self.record("proposal", vec![("source", Py::Str(source.clone())), ("value", Py::Str(vs)),
            ("status", Py::s(status)), ("trace", tp)], pos);
        let p = Proposal {
            value,
            trace,
            source: source.clone(),
            status: status.into(),
            violations,
            signed_by: None,
            inputs,
            method: Some(source),
            conflicts: vec![],
            reviews: vec![],
        };
        Ok(Value::Proposal(Rc::new(RefCell::new(p))))
    }

    fn panel(&mut self, p: Rc<RefCell<Proposal>>, reviewers: &[Value], pos: u32) -> R<Value> {
        if p.borrow().status == "blocked" {
            return Ok(Value::None);
        }
        for r in reviewers {
            let aid = match r {
                Value::Agent(a) => *a,
                _ => return mk_err("InternalError", "panel reviewer is not an agent".into(), pos),
            };
            let mut ran = false;
            let nrev = self.p.agents[aid as usize].reviews.len();
            for ri in 0..nrev {
                let rv = &self.p.agents[aid as usize].reviews[ri];
                let method = p.borrow().method.clone().unwrap_or_default();
                let binding = match rv.bindings.get(&method) {
                    Some(Some(b)) => b.clone(),
                    _ => continue,
                };
                ran = true;
                let (rname, rfunc, rnum) = (rv.name.clone(), rv.func, rv.num);
                let value = p.borrow().value.clone();
                let v = match rnum {
                    Some(t) => self.coerce(value, t)?,
                    None => value,
                };
                let mut args = vec![Value::Agent(aid), v];
                for b in &binding {
                    let x = p.borrow().inputs.iter().find(|(n, _)| n == b).map(|x| x.1.clone()).unwrap_or(Value::None);
                    args.push(x);
                }
                let found = self.run_check(rfunc, args)?;
                let found = self.msgs(&found);
                let who = format!("{}.{}", self.p.agents[aid as usize].name, rname);
                let outcome = if found.is_empty() { "agrees" } else { "objects" };
                {
                    let mut pm = p.borrow_mut();
                    for m in &found {
                        pm.conflicts.push(format!("{who}: {m}"));
                    }
                    pm.reviews.push(format!("{who}: {outcome}"));
                }
                let source = p.borrow().source.clone();
                self.record("review", vec![("source", Py::Str(source)), ("reviewer", Py::Str(who)),
                    ("outcome", Py::s(outcome)), ("objections", Py::List(found.into_iter().map(Py::Str).collect()))], pos);
            }
            if !ran {
                let src = p.borrow().source.clone();
                return cage(format!("{} has no review that applies to {}", self.p.agents[aid as usize].name, src), pos);
            }
        }
        let mut pm = p.borrow_mut();
        if !pm.conflicts.is_empty() && pm.status == "pending_signoff" {
            pm.status = "conflict".into();
        }
        Ok(Value::None)
    }

    fn signoff(&mut self, p: Rc<RefCell<Proposal>>, kw: &[(String, Value)], pos: u32) -> R<Value> {
        let (status, source) = { let b = p.borrow(); (b.status.clone(), b.source.clone()) };
        match status.as_str() {
            "blocked" => {
                let v = p.borrow().violations.join("; ");
                return cage(format!("cannot sign off a blocked proposal from {source}: {v}"), pos);
            }
            "conflict" => {
                let c = p.borrow().conflicts.join("; ");
                return mk_err_hint("SafetyCage", format!("proposal from {source} has an open conflict: {c}"), pos,
                    "a clinician must settle it first with resolve(p, by:, accept:, note:)");
            }
            "rejected" => return cage(format!("proposal from {source} was rejected by a clinician"), pos),
            _ => {}
        }
        let agent = source.split('.').next().unwrap_or("");
        let roles: Vec<String> = self.p.agent_ids.get(agent)
            .map(|&a| self.p.agents[a as usize].signoff_roles.clone()).unwrap_or_default();
        let mut role: Option<String> = kwarg(kw, "role").map(|v| self.fmt(v));
        let by: String;
        match kwarg(kw, "by") {
            None => match &self.p.user {
                None => return mk_err_hint("SafetyCage", "signoff(p) needs someone signed in".into(), pos,
                    "sign in (pulse app --staff, pulse serve --staff, pulse run --user) or write signoff(p, by: \"...\")"),
                Some((n, r)) => {
                    by = n.clone();
                    role = Some(r.clone());
                }
            },
            Some(b) => {
                by = self.fmt(b);
                if let (Some((un, ur)), Some(r)) = (&self.p.user, &role) {
                    if !r.is_empty() && r != ur {
                        let ur = if ur.is_empty() { "None" } else { ur.as_str() };
                        return cage(format!("{un} is signed in as {ur}, so cannot sign off as {r}"), pos);
                    }
                }
            }
        }
        let role = role.filter(|r| !r.is_empty());
        if !roles.is_empty() && !role.as_ref().map(|r| roles.contains(r)).unwrap_or(false) {
            let not = role.as_ref().map(|r| format!(" (not {r})")).unwrap_or_default();
            return cage(format!("proposal from {source} must be signed off by: {}{not}", roles.join(", ")), pos);
        }
        let by = match &role {
            Some(r) => format!("{by} ({r})"),
            None => by,
        };
        {
            let mut pm = p.borrow_mut();
            pm.status = "approved".into();
            pm.signed_by = Some(by.clone());
        }
        self.record("signoff", vec![("source", Py::Str(source)), ("by", Py::Str(by))], pos);
        Ok(Value::None)
    }

    fn hours(&self, seconds: f64) -> String {
        let h = self.p.units.ids.get("hours").copied();
        self.fmt(&Value::Num(py_round(seconds / 3600.0, 4), h.map(|h| Rc::new(vec![(h, 1i8)]))))
    }

    fn administer(&mut self, p: Rc<RefCell<Proposal>>, pos: u32) -> R<Value> {
        let (status, source) = { let b = p.borrow(); (b.status.clone(), b.source.clone()) };
        if status == "administered" {
            return mk_err_hint("SafetyCage", format!("this proposal from {source} was already administered"), pos,
                "each dose needs its own proposal and sign-off");
        }
        if status != "approved" {
            return cage(format!("proposal from {source} is '{status}'; it needs clinician signoff() before it can be administered"), pos);
        }
        let (value, by, patient) = {
            let mut pm = p.borrow_mut();
            pm.status = "administered".into();
            let patient = pm.inputs.iter().find_map(|(_, v)| if let Value::Obj(o) = v { Some(o.uid) } else { None });
            (pm.value.clone(), pm.signed_by.clone(), patient)
        };
        let clock = *self.clock();
        let trace_s = match &p.borrow().trace { Value::None => None, t => Some(self.fmt(t)) };
        let prid = p.borrow().inputs.iter().find_map(|(_, v)| if let Value::Obj(o) = v { Some(o.rid.borrow().as_ref().map(|r| r.to_string())) } else { None }).flatten();
        self.history.push(Dose { source: source.clone(), patient, rid: prid.clone(), value: value.clone(), time: clock, by: by.clone(), trace: trace_s });
        if self.store_open {
            let (x, units) = match &value {
                Value::Num(x, u) => (*x, self.to_store(&Value::Num(*x, u.clone()))["u"].clone()),
                _ => (0.0, serde_json::json!({})),
            };
            let trace = p.borrow().trace.clone();
            let req = serde_json::json!({"op": "store", "method": "add_dose", "args": [
                source, prid, x, units, self.started + clock, by, match trace { Value::None => serde_json::Value::Null, t => serde_json::json!(self.fmt(&t)) }]});
            self.host(req, pos)?;
        }
        let vs = self.fmt(&value);
        let mut detail = vec![("source", Py::Str(source)), ("value", Py::Str(vs.clone())), ("line", Py::Int(self.line_of(pos)))];
        if clock != 0.0 {
            detail.push(("at", Py::Str(self.hours(clock))));
        }
        self.audit_rec("administer", detail);
        let when = if clock != 0.0 { format!(" at {}", self.hours(clock)) } else { String::new() };
        let by = by.map(|b| b).unwrap_or_else(|| "None".into());
        self.print(&format!("ADMINISTERED {vs} (signed off by {by}){when}"));
        Ok(Value::None)
    }

    fn given(&mut self, patient: &Value, within: &Value, pos: u32) -> R<Vec<Value>> {
        let source = match &self.current {
            Some((s, _)) => s.clone(),
            None => return mk_err("InternalError", "dose history outside a constraint".into(), pos),
        };
        let (uid, rid) = match patient {
            Value::Obj(o) => (Some(o.uid), o.rid.borrow().as_ref().map(|r| r.to_string())),
            _ => (None, None),
        };
        let w = match within { Value::Num(x, u) => self.si(*x, u), _ => 0.0 };
        let start = *self.clock() - w;
        let same = |h: &Dose| match (&rid, &h.rid) {
            (Some(a), Some(b)) => a == b,
            _ => h.patient == uid,
        };
        Ok(self.history.iter().filter(|h| h.source == source && same(h) && h.time > start)
            .map(|h| h.value.clone()).collect())
    }
}

pub fn call(vm: &mut Vm, name: &str, args: Vec<Value>, kw: &[(String, Value)], pos: u32) -> R<Value> {
    match name {
        "panel" => {
            let p = proposal(&args[0])?;
            vm.panel(p, &args[1..], pos)
        }
        "resolve" => {
            let p = proposal(&args[0])?;
            let (status, source) = { let b = p.borrow(); (b.status.clone(), b.source.clone()) };
            if status != "conflict" {
                return cage(format!("proposal from {source} has no open conflict (status '{status}')"), pos);
            }
            let accept = kwarg(kw, "accept").map(|v| v.truthy()).unwrap_or(false);
            p.borrow_mut().status = if accept { "pending_signoff".into() } else { "rejected".into() };
            let by = kwarg(kw, "by").map(|v| vm.fmt(v)).unwrap_or_default();
            let note = kwarg(kw, "note").map(|v| vm.fmt(v)).unwrap_or_default();
            vm.record("resolve", vec![("source", Py::Str(source)), ("by", Py::Str(by)), ("accept", Py::Bool(accept)),
                ("note", Py::Str(note))], pos);
            Ok(Value::None)
        }
        "signoff" => {
            let p = proposal(&args[0])?;
            vm.signoff(p, kw, pos)
        }
        "administer" => {
            let p = proposal(&args[0])?;
            vm.administer(p, pos)
        }
        "doses_given" => {
            let within = kwarg(kw, "within").cloned().unwrap_or(Value::None);
            let n = vm.given(&args[0], &within, pos)?.len();
            Ok(Value::num(n as f64))
        }
        "total_given" => {
            let within = kwarg(kw, "within").cloned().unwrap_or(Value::None);
            let units = vm.current.as_ref().and_then(|c| c.1.clone());
            let mut total = 0.0;
            for v in vm.given(&args[0], &within, pos)? {
                if let Value::Num(x, u) = v {
                    total += vm.conv(x, &u, &units, pos)?;
                }
            }
            Ok(Value::Num(total, units))
        }
        other => mk_err("Unsupported", format!("built-in {other}()"), pos),
    }
}
