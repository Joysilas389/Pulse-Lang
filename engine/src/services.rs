//! Built-ins that need the outside world through the host bridge: consult() (the AI model),
//! form/choose/pick/confirm (the person at the screen), the records database and web requests.
//! Everything that is not the outside call itself (checks, messages, the audit log) runs here,
//! with the same messages as the Python engine.

use crate::audit::Py;
use crate::value::*;
use crate::vm::{mk_err, PErr, Vm};
use serde_json::{json, Value as J};
use std::rc::Rc;

type R<T> = Result<T, PErr>;

pub const NAMES: &[&str] = &[
    "records", "save", "versions_of", "id_of", "has_consent", "same_patient", "given_doses",
    "http_get", "http_post", "choose", "pick", "confirm", "export_fhir",
];

fn kwarg<'a>(kw: &'a [(String, Value)], k: &str) -> Option<&'a Value> {
    kw.iter().find(|(n, _)| n == k).map(|(_, v)| v)
}

fn rid(v: &Value) -> Option<String> {
    match v {
        Value::Obj(o) => o.rid.borrow().as_ref().map(|r| r.to_string()),
        _ => None,
    }
}

fn need_store(vm: &Vm, what: &str, pos: u32) -> R<()> {
    if !vm.store_open {
        return mk_err("DataError", format!("{what} needs saved records: call records(\"ward.db\") first"), pos);
    }
    Ok(())
}

fn store(vm: &mut Vm, method: &str, args: J, pos: u32) -> R<J> {
    vm.host(json!({"op": "store", "method": method, "args": args}), pos)
}

/// Seconds since 1970 as "YYYY-MM-DD HH:MM UTC".
fn utc_minutes(secs: f64) -> String {
    let s = secs.floor() as i64;
    let days = s.div_euclid(86400) as i32;
    let rem = s.rem_euclid(86400);
    format!("{} {:02}:{:02} UTC", fmt_date(days), rem / 3600, (rem % 3600) / 60)
}

impl Vm {
    pub fn consult(&mut self, id: u32, prompt: Value, pos: u32) -> R<Value> {
        let ptext = self.fmt(&prompt);
        let line = self.line_of(pos);
        let ans = self.host(json!({"op": "consult", "id": id, "prompt": ptext, "line": line}), pos)?;
        let value = if let Some(texts) = ans.get("texts").and_then(|t| t.as_object()) {
            let cname = ans["class"].as_str().unwrap_or("");
            let cid = match self.p.class_ids.get(cname) {
                Some(&c) => c as usize,
                None => return mk_err("InternalError", format!("no class {cname}"), pos),
            };
            let t: Vec<(String, Option<String>)> =
                texts.iter().map(|(k, v)| (k.clone(), v.as_str().map(|s| s.to_string()))).collect();
            match crate::read::build_from_text(self, cid, &t, "model answer", pos) {
                Ok(v) => v,
                Err(mut e) => {
                    if e.kind == "DataError" {
                        e.kind = "ModelError".into();
                    }
                    return Err(e);
                }
            }
        } else {
            self.from_store(&ans["value"])
        };
        let reason = ans["reason"].as_str().unwrap_or("").to_string();
        let model = ans["model"].as_str().unwrap_or("").to_string();
        let shown = self.fmt(&value);
        self.record("consult", vec![("model", Py::Str(model.clone())), ("prompt", Py::Str(ptext)),
            ("answer", Py::Str(shown)), ("reason", Py::Str(reason.clone()))], pos);
        Ok(Value::Answer(Rc::new((value, reason, model))))
    }

    /// Ask the person at the screen. None: there was no answer (end of input).
    fn ask(&mut self, kind: &str, spec: J, pos: u32) -> R<Option<(J, bool)>> {
        let a = self.host(json!({"op": "ask", "kind": kind, "spec": spec}), pos)?;
        if a.get("eof").and_then(|x| x.as_bool()).unwrap_or(false) {
            return Ok(None);
        }
        Ok(Some((a["answer"].clone(), a["retry"].as_bool().unwrap_or(false))))
    }

    /// Saved records of a class, as objects (fields added later get their defaults).
    fn find_records(&mut self, cid: usize, fill: bool, pos: u32) -> R<Vec<Value>> {
        let cname = self.p.classes[cid].name.clone();
        let rows = store(self, "find", json!([cname]), pos)?;
        let mut out = vec![];
        for row in rows.as_array().into_iter().flatten() {
            let r = row[0].as_str().unwrap_or("").to_string();
            let obj = self.from_store(&json!({"obj": cname, "ref": r, "fields": row[1].clone()}));
            if fill {
                self.fill_defaults(&obj, cid, &r, pos)?;
            }
            out.push(obj);
        }
        Ok(out)
    }

    fn fill_defaults(&mut self, obj: &Value, cid: usize, r: &str, pos: u32) -> R<()> {
        let o = match obj {
            Value::Obj(o) => o.clone(),
            _ => return Ok(()),
        };
        let n = self.p.classes[cid].fields.len();
        for i in 0..n {
            if o.fields.borrow()[i].is_some() {
                continue;
            }
            let (fname, def, num) = {
                let f = &self.p.classes[cid].fields[i];
                (f.name.clone(), f.default, f.num)
            };
            let t = match def {
                Some(t) => t,
                None => {
                    let cname = self.p.classes[cid].name.clone();
                    return mk_err("DataError", format!("{r} has no '{fname}' (added to {cname} later?): give it a default"), pos);
                }
            };
            let mut v = self.call(t, vec![])?;
            if let Some(nt) = num {
                v = self.coerce(v, nt)?;
            }
            o.fields.borrow_mut()[i] = Some(v);
        }
        Ok(())
    }

    /// Referrals: in the records database when one is open, otherwise kept in memory.
    pub fn all_referrals(&mut self, pos: u32) -> R<Vec<Value>> {
        if !self.store_open {
            return Ok(self.referrals.clone());
        }
        let cid = match self.p.class_ids.get("Referral") {
            Some(&c) => c as usize,
            None => return Ok(vec![]),
        };
        self.find_records(cid, false, pos)
    }

    pub fn keep_referral(&mut self, r: &Value, pos: u32) -> R<()> {
        let o = match r {
            Value::Obj(o) => o.clone(),
            _ => return Ok(()),
        };
        if self.store_open {
            if o.rid.borrow().is_none() {
                let id = store(self, "new_id", json!(["Referral"]), pos)?;
                *o.rid.borrow_mut() = Some(Rc::from(id.as_str().unwrap_or("")));
            }
            let data = self.to_store(r)["fields"].clone();
            let who = if self.p.user.is_some() { json!(self.who()) } else { J::Null };
            let id = rid(r).unwrap_or_default();
            store(self, "save", json!([id, "Referral", data, who]), pos)?;
        } else if o.rid.borrow().is_none() {
            *o.rid.borrow_mut() = Some(Rc::from(format!("Referral/{}", self.referrals.len() + 1).as_str()));
            self.referrals.push(r.clone());
        }
        Ok(())
    }
}

/// Built-ins whose first argument is a class: find(Child), find_by_id(Child, id), form(Child).
pub fn class_call(vm: &mut Vm, name: &str, cid: usize, args: Vec<Value>, pos: u32) -> R<Value> {
    let cname = vm.p.classes[cid].name.clone();
    match name {
        "find" => {
            need_store(vm, "find()", pos)?;
            let out = vm.find_records(cid, true, pos)?;
            vm.record("find", vec![("class", Py::Str(cname)), ("records", Py::Int(out.len() as i64))], pos);
            Ok(Value::list(out))
        }
        "find_by_id" => {
            let want = vm.fmt(&args[0]);
            need_store(vm, "find_by_id()", pos)?;
            let rows = store(vm, "find", json!([cname]), pos)?;
            for row in rows.as_array().into_iter().flatten() {
                let r = row[0].as_str().unwrap_or("");
                if r == want {
                    let obj = vm.from_store(&json!({"obj": cname, "ref": r, "fields": row[1].clone()}));
                    vm.record("view", vec![("record", Py::s(r))], pos);
                    return Ok(obj);
                }
            }
            mk_err("DataError", format!("there is no {cname} with id {want}"), pos)
        }
        "load_fhir" => {
            let path = vm.fmt(&args[0]);
            let full = crate::extra::file_path(vm, pos, &path);
            let r = vm.host(json!({"op": "fhir_load", "class": cname, "path": full, "shown": path}), pos)?;
            let texts_of = |j: &J| -> Vec<(String, Option<String>)> {
                j.as_object().into_iter().flatten().map(|(k, v)| (k.clone(), v.as_str().map(|s| s.to_string()))).collect()
            };
            let mut out = vec![];
            for rec in r["records"].as_array().into_iter().flatten() {
                let mut ready = vec![];
                for (fname, items) in rec["ready"].as_object().into_iter().flatten() {
                    let icid = vm.p.class_ids.get(items["class"].as_str().unwrap_or("")).copied().unwrap_or(0) as usize;
                    let mut made = vec![];
                    for it in items["items"].as_array().into_iter().flatten() {
                        made.push(crate::read::build_from_text(vm, icid, &texts_of(&it["texts"]), it["where"].as_str().unwrap_or(""), pos)?);
                    }
                    ready.push((fname.clone(), Value::list(made)));
                }
                let obj = crate::read::build_ready(vm, cid, &texts_of(&rec["texts"]), &ready, rec["where"].as_str().unwrap_or(""), pos)?;
                if let (Value::Obj(o), Some(rf)) = (&obj, rec["ref"].as_str()) {
                    *o.rid.borrow_mut() = Some(Rc::from(rf));
                }
                out.push(obj);
            }
            if let Some(e) = r["error"].as_str() {
                return mk_err("DataError", e.to_string(), pos);
            }
            if let Some(b) = r["as_of"].as_str() {
                vm.fhir_base = Some(b.to_string());
            }
            let file = r["file"].as_str().unwrap_or("").to_string();
            let kind = r["kind"].as_str().unwrap_or("").to_string();
            vm.record("load_fhir", vec![("class", Py::Str(cname)), ("file", Py::Str(file)), ("resource", Py::Str(kind)),
                ("records", Py::Int(out.len() as i64))], pos);
            Ok(Value::list(out))
        }
        _ => {
            // form(Class): ask until the answers make a valid record
            loop {
                let (texts, retry) = match vm.ask("form", json!({"class": cname}), pos)? {
                    Some(a) => a,
                    None => return mk_err("DataError", format!("form {cname}: no more input"), pos),
                };
                let t: Vec<(String, Option<String>)> = texts.as_object().into_iter().flatten()
                    .map(|(k, v)| (k.clone(), v.as_str().map(|s| s.to_string()))).collect();
                match crate::read::build_from_text(vm, cid, &t, &format!("form {cname}"), pos) {
                    Ok(obj) => {
                        vm.record("form", vec![("class", Py::Str(cname))], pos);
                        return Ok(obj);
                    }
                    Err(e) => {
                        if !retry || !(e.kind == "DataError" || e.kind == "PhysiologicalLimit") {
                            return Err(e);
                        }
                        vm.print(&format!("  {}. Please try again.", e.msg));
                    }
                }
            }
        }
    }
}

pub fn call(vm: &mut Vm, name: &str, args: Vec<Value>, kw: &[(String, Value)], pos: u32) -> R<Value> {
    match name {
        "records" => {
            if vm.store_open {
                return mk_err("DataError", "records() is already open".into(), pos);
            }
            let target = vm.fmt(&args[0]);
            let file = vm.file_of(pos);
            let base = std::path::Path::new(&file).parent().map(|p| p.to_string_lossy().to_string()).unwrap_or_default();
            let encrypted = kwarg(kw, "encrypted").map(|v| v.truthy()).unwrap_or(false);
            let r = vm.host(json!({"op": "records", "target": target, "base": base, "encrypted": encrypted}), pos)?;
            vm.store_open = true;
            for d in r["doses"].as_array().into_iter().flatten() {
                let pairs: Vec<J> = d["units"].as_object().into_iter().flatten().map(|(k, e)| json!([k, e])).collect();
                let units = vm.units().parse(&J::Array(pairs));
                let value = Value::Num(d["value"].as_f64().unwrap_or(0.0), units);
                vm.history.push(crate::vm::Dose {
                    source: d["source"].as_str().unwrap_or("").to_string(),
                    patient: None,
                    rid: d["patient"].as_str().map(|s| s.to_string()),
                    value,
                    time: d["at"].as_f64().unwrap_or(0.0) - vm.started,
                    by: d["by"].as_str().map(|s| s.to_string()),
                    trace: d["trace"].as_str().map(|s| s.to_string()),
                });
            }
            let label = r["file"].as_str().unwrap_or("").to_string();
            vm.record("records", vec![("file", Py::Str(label))], pos);
            Ok(Value::None)
        }
        "save" => {
            need_store(vm, "save()", pos)?;
            let o = match &args[0] {
                Value::Obj(o) => o.clone(),
                _ => return mk_err("InternalError", "save() of a value that is not a record".into(), pos),
            };
            if o.deid {
                return mk_err("DataError", "save the full record, not a de-identified copy".into(), pos);
            }
            let cname = vm.p.classes[o.class as usize].name.clone();
            if o.rid.borrow().is_none() {
                let id = store(vm, "new_id", json!([cname]), pos)?;
                *o.rid.borrow_mut() = Some(Rc::from(id.as_str().unwrap_or("")));
            }
            let id = rid(&args[0]).unwrap_or_default();
            let data = vm.to_store(&args[0])["fields"].clone();
            let who = if vm.p.user.is_some() { json!(vm.who()) } else { J::Null };
            let version = store(vm, "save", json!([id, cname, data, who]), pos)?;
            vm.record("save", vec![("record", Py::Str(id)), ("version", Py::Int(version.as_i64().unwrap_or(0)))], pos);
            Ok(Value::None)
        }
        "versions_of" => {
            need_store(vm, "versions_of()", pos)?;
            let id = match rid(&args[0]) {
                Some(r) => r,
                None => return mk_err("DataError", "this record has no id yet: save() it first".into(), pos),
            };
            let line = vm.line_of(pos);
            vm.audit_rec("view", vec![("record", Py::Str(id.clone())), ("line", Py::Int(line)), ("what", Py::s("versions"))]);
            let rows = store(vm, "history", json!([id]), pos)?;
            let out: Vec<Value> = rows.as_array().into_iter().flatten().map(|r| {
                let v = match &r[0] { J::Number(n) => n.to_string(), other => other.to_string() };
                let at = r[1].as_str().unwrap_or("");
                let by = match r[2].as_str() { Some(b) if !b.is_empty() => format!(", by {b}"), _ => String::new() };
                Value::text(&format!("version {v}, {at}{by}"))
            }).collect();
            Ok(Value::list(out))
        }
        "id_of" => match rid(&args[0]) {
            Some(r) => Ok(Value::text(&r)),
            None => mk_err("DataError", "this record has no id yet: save() it first".into(), pos),
        },
        "has_consent" => {
            let consent = vm.field(&args[0], "consent");
            let found = match consent {
                Value::List(l) => l.borrow().iter().any(|x| vm.eq(x, &args[1])),
                _ => false,
            };
            Ok(Value::Bool(found))
        }
        "same_patient" => {
            let same = match (&args[0], &args[1]) {
                (Value::Obj(a), Value::Obj(b)) => match (&*a.rid.borrow(), &*b.rid.borrow()) {
                    (Some(x), Some(y)) => x == y,
                    _ => a.uid == b.uid,
                },
                _ => false,
            };
            Ok(Value::Bool(same))
        }
        "given_doses" => {
            let (uid, prid) = match &args[0] {
                Value::Obj(o) => (Some(o.uid), o.rid.borrow().as_ref().map(|r| r.to_string())),
                _ => (None, None),
            };
            let mut lines = vec![];
            for h in &vm.history {
                let same = match (&prid, &h.rid) {
                    (Some(a), Some(b)) => a == b,
                    _ => h.patient == uid,
                };
                if same {
                    let when = utc_minutes(vm.started + h.time);
                    let drug = h.source.rsplit('.').next().unwrap_or("").replace("propose_", "").replace('_', " ");
                    let by = h.by.clone().filter(|b| !b.is_empty()).unwrap_or_else(|| "unknown".into());
                    lines.push(Value::text(&format!("{when}: {} {drug}, signed off by {by}", vm.fmt(&h.value))));
                }
            }
            Ok(Value::list(lines))
        }
        "http_get" | "http_post" => {
            let url = vm.fmt(&args[0]);
            if !(url.starts_with("http://") || url.starts_with("https://")) {
                return mk_err("DataError", format!("'{url}' is not a web address: it must start with http:// or https://"), pos);
            }
            let mut headers = vec![];
            if let Some(Value::Map(m)) = kwarg(kw, "headers") {
                for (k, v) in m.borrow().iter() {
                    headers.push(json!([vm.fmt(&k.unkey()), vm.fmt(v)]));
                }
            }
            let body = if name == "http_post" { kwarg(kw, "body").map(|b| json!(vm.fmt(b))).unwrap_or(J::Null) } else { J::Null };
            let method = if name == "http_post" { "POST" } else { "GET" };
            let short = url.split('?').next().unwrap_or("").to_string();
            vm.record("http", vec![("method", Py::s(method)), ("url", Py::Str(short))], pos);
            let r = vm.host(json!({"op": "http", "method": method, "url": url, "headers": headers, "body": body}), pos)?;
            Ok(Value::text(r.as_str().unwrap_or("")))
        }
        "choose" => {
            let options: Vec<String> = match &args[1] {
                Value::List(l) => l.borrow().iter().map(|x| vm.fmt(x)).collect(),
                _ => vec![],
            };
            if options.is_empty() {
                return mk_err("DataError", "choose() needs at least one option".into(), pos);
            }
            let q = vm.fmt(&args[0]);
            let ans = match vm.ask("choose", json!({"question": q, "options": options}), pos)? {
                Some((a, _)) => a,
                None => return mk_err("DataError", "choose(): no more input".into(), pos),
            };
            let a = ans.as_str().unwrap_or("").to_string();
            if !options.contains(&a) {
                return mk_err("DataError", format!("'{a}' is not one of the options"), pos);
            }
            Ok(Value::text(&a))
        }
        "pick" => {
            let items: Vec<Value> = match &args[0] {
                Value::List(l) => l.borrow().clone(),
                _ => vec![],
            };
            let fname = kwarg(kw, "show").map(|v| vm.fmt(v)).unwrap_or_default();
            if items.is_empty() {
                return mk_err("DataError", "nothing to pick from: the list is empty".into(), pos);
            }
            let labels: Vec<String> = items.iter().map(|it| {
                let v = vm.field(it, &fname);
                vm.fmt(&v)
            }).collect();
            let q = kwarg(kw, "question").map(|v| vm.fmt(v)).unwrap_or_else(|| "Choose one".into());
            let ans = match vm.ask("pick", json!({"question": q, "options": labels}), pos)? {
                Some((a, _)) => a,
                None => return mk_err("DataError", "pick(): no more input".into(), pos),
            };
            let a = match &ans { J::String(s) => s.clone(), other => other.to_string() };
            let chosen = a.trim().parse::<i64>().ok().filter(|i| *i >= 0 && (*i as usize) < items.len())
                .map(|i| items[i as usize].clone());
            let chosen = match chosen {
                Some(c) => c,
                None => return mk_err("DataError", format!("'{a}' is not one of the options"), pos),
            };
            let what = match &chosen {
                Value::Obj(o) => o.rid.borrow().as_ref().map(|r| r.to_string()).unwrap_or_else(|| vm.p.classes[o.class as usize].name.clone()),
                _ => String::new(),
            };
            vm.record("view", vec![("record", Py::Str(what)), ("field", Py::Str(fname))], pos);
            Ok(chosen)
        }
        "confirm" => confirm(vm, &args[0], kw, pos),
        "export_fhir" => {
            let path = kwarg(kw, "to").map(|v| vm.fmt(v)).unwrap_or_default();
            let full = crate::extra::file_path(vm, pos, &path);
            let mut hist = vec![];
            for h in &vm.history {
                let anon = h.patient.map(|u| format!("patient {}", crate::extra::pseudonym(&u.to_string())));
                hist.push(json!({"source": h.source, "value": vm.to_store(&h.value), "time": h.time, "ref": h.rid,
                    "anon": anon, "by": h.by, "trace": h.trace}));
            }
            let n = hist.len() as i64;
            vm.host(json!({"op": "fhir_export", "path": full, "shown": path, "history": hist,
                "base": vm.fhir_base, "started": vm.started}), pos)?;
            let base = std::path::Path::new(&path).file_name().map(|f| f.to_string_lossy().to_string()).unwrap_or_default();
            vm.record("export_fhir", vec![("file", Py::Str(base.clone())), ("doses", Py::Int(n))], pos);
            vm.print(&format!("Saved {n} given dose(s) as FHIR to {base}"));
            Ok(Value::None)
        }
        other => mk_err("Unsupported", format!("built-in {other}()"), pos),
    }
}

fn confirm(vm: &mut Vm, p: &Value, kw: &[(String, Value)], pos: u32) -> R<Value> {
    let pr = match p {
        Value::Proposal(p) => p.clone(),
        _ => return mk_err("InternalError", "confirm() of something that is not a proposal".into(), pos),
    };
    let (status, source) = { let b = pr.borrow(); (b.status.clone(), b.source.clone()) };
    if status != "pending_signoff" {
        vm.print(&format!("Not sent for confirmation: proposal is '{status}'"));
        return Ok(Value::Bool(false));
    }
    let agent = source.split('.').next().unwrap_or("").to_string();
    let mut roles: Vec<String> = vm.p.agent_ids.get(&agent)
        .map(|&a| vm.p.agents[a as usize].signoff_roles.clone()).unwrap_or_default();
    let kw_role = kwarg(kw, "role").map(|v| vm.fmt(v));
    let role = match &vm.p.user {
        Some((_, ur)) => {
            if let Some(kr) = &kw_role {
                if kr != ur && roles.is_empty() {
                    roles = vec![kr.clone()];
                }
            }
            ur.clone()
        }
        None => kw_role.unwrap_or_else(|| roles.first().cloned().unwrap_or_else(|| "Clinician".into())),
    };
    if !roles.is_empty() && !roles.contains(&role) {
        let who = if vm.p.user.is_some() { vm.who() } else { role.clone() };
        vm.print(&format!("Needs sign-off by {}; {who} cannot approve it.", roles.join(" or ")));
        vm.record("refused", vec![("source", Py::Str(source)), ("reason", Py::Str(format!("role {role} may not sign off")))], pos);
        return Ok(Value::Bool(false));
    }
    let (value, trace) = { let b = pr.borrow(); (b.value.clone(), b.trace.clone()) };
    let spec = json!({"role": role, "proposal": vm.fmt(p), "value": vm.fmt(&value),
        "trace": match trace { Value::None => String::new(), t => vm.fmt(&t) }});
    let ans = match vm.ask("confirm", spec, pos)? {
        Some((a, _)) => a,
        None => return mk_err("SafetyCage", "confirm(): no answer was given, so nothing is approved".into(), pos),
    };
    let name = match &vm.p.user {
        Some((n, _)) => n.trim().to_string(),
        None => ans["name"].as_str().unwrap_or("").trim().to_string(),
    };
    if name.is_empty() {
        return mk_err("SafetyCage", "confirm() needs the name of the person deciding".into(), pos);
    }
    let by = format!("{name} ({role})");
    if ans["approve"].as_bool().unwrap_or(false) {
        {
            let mut b = pr.borrow_mut();
            b.status = "approved".into();
            b.signed_by = Some(by.clone());
        }
        vm.record("signoff", vec![("source", Py::Str(source)), ("by", Py::Str(by))], pos);
        return Ok(Value::Bool(true));
    }
    pr.borrow_mut().status = "rejected".into();
    let note = ans["note"].as_str().unwrap_or("").to_string();
    vm.record("reject", vec![("source", Py::Str(source)), ("by", Py::Str(by)), ("note", Py::Str(note))], pos);
    Ok(Value::Bool(false))
}
