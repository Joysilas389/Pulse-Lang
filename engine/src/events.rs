//! Events (on / emit), alerts, and departments (referrals and handovers), matching the
//! Python engine's messages and audit entries.

use crate::audit::Py;
use crate::value::*;
use crate::vm::{mk_err, mk_err_hint, PErr, Vm};
use std::cell::RefCell;
use std::rc::Rc;

type R<T> = Result<T, PErr>;

pub const NAMES: &[&str] = &[
    "alert", "clear_alert", "alerts", "refer", "handover", "inbox", "accept", "decline", "complete", "responsible",
];

const MAX_EVENT_HISTORY: usize = 100;
const MAX_EVENT_DEPTH: usize = 20;
const ALERT_LEVELS: &[&str] = &["info", "warning", "urgent", "critical"];

fn kwarg<'a>(kw: &'a [(String, Value)], k: &str) -> Option<&'a Value> {
    kw.iter().find(|(n, _)| n == k).map(|(_, v)| v)
}

fn text(v: &Value) -> String {
    match v {
        Value::Text(t) => t.to_string(),
        _ => String::new(),
    }
}

impl Vm {
    pub fn emit_event(&mut self, ev: u32, value: Value, pos: u32) -> R<()> {
        let depth = self.emit_depth;
        if depth >= MAX_EVENT_DEPTH {
            return mk_err_hint("LoopLimit", format!("events emitted inside handlers went {depth} deep"), pos,
                "a handler that emits its own event loops forever");
        }
        while self.event_values.len() <= ev as usize {
            self.event_values.push(vec![]);
        }
        let before = self.event_values[ev as usize].clone();
        let handlers: Vec<(Option<u32>, u32, usize)> =
            self.p.events[ev as usize].1.iter().map(|h| (h.cond, h.body, h.nparams)).collect();
        self.emit_depth = depth + 1;
        let mut ran = 0i64;
        let r = (|| -> R<()> {
            for (cond, body, np) in handlers {
                let mut args = vec![value.clone()];
                if np == 2 {
                    args.push(Value::list(before.clone()));
                }
                if let Some(c) = cond {
                    if !self.call(c, args.clone())?.truthy() {
                        continue;
                    }
                }
                ran += 1;
                self.call(body, args)?;
            }
            Ok(())
        })();
        self.emit_depth = depth;
        r?;
        let list = &mut self.event_values[ev as usize];
        list.push(value);
        if list.len() > MAX_EVENT_HISTORY {
            let cut = list.len() - MAX_EVENT_HISTORY;
            list.drain(..cut);
        }
        let name = self.p.events[ev as usize].0.clone();
        self.record("event", vec![("event", Py::Str(name)), ("handlers_run", Py::Int(ran))], pos);
        Ok(())
    }

    /// A new object of a built-in class (Alert, Referral) from field values by name.
    fn make(&mut self, class: &str, vals: Vec<(&str, Value)>) -> R<Value> {
        let cid = match self.p.class_ids.get(class) {
            Some(&c) => c,
            None => return mk_err("InternalError", format!("no class {class}"), u32::MAX),
        };
        let n = self.p.classes[cid as usize].fields.len();
        let mut fields: Vec<Option<Value>> = vec![None; n];
        for (k, v) in vals {
            if let Some(&i) = self.p.classes[cid as usize].field_index.get(k) {
                fields[i] = Some(v);
            }
        }
        let uid = self.next_uid();
        Ok(Value::Obj(Rc::new(Obj { uid, class: cid, fields: RefCell::new(fields), deid: false, rid: RefCell::new(None) })))
    }

    pub fn field(&self, v: &Value, name: &str) -> Value {
        if let Value::Obj(o) = v {
            if let Some(&i) = self.p.classes[o.class as usize].field_index.get(name) {
                return o.fields.borrow().get(i).cloned().flatten().unwrap_or(Value::None);
            }
        }
        Value::None
    }

    fn set(&self, v: &Value, name: &str, x: Value) {
        if let Value::Obj(o) = v {
            if let Some(&i) = self.p.classes[o.class as usize].field_index.get(name) {
                o.fields.borrow_mut()[i] = Some(x);
            }
        }
    }

    fn ftext(&self, v: &Value, name: &str) -> String {
        text(&self.field(v, name))
    }

    pub fn who(&self) -> String {
        match &self.p.user {
            Some((n, r)) => format!("{n} ({})", if r.is_empty() { "None" } else { r }),
            None => String::new(),
        }
    }

    pub fn patient_id(&self, v: &Value) -> String {
        match v {
            Value::Obj(o) => match &*o.rid.borrow() {
                Some(r) => r.to_string(),
                None => format!("{}#{}", self.p.classes[o.class as usize].name, o.uid),
            },
            _ => String::new(),
        }
    }

    fn enum_name(&self, v: &Value) -> String {
        match v {
            Value::Enum(e, i) => self.p.enums[*e as usize].1[*i as usize].clone(),
            other => self.fmt(other),
        }
    }

    fn rid_of(v: &Value) -> String {
        match v {
            Value::Obj(o) => o.rid.borrow().as_ref().map(|r| r.to_string()).unwrap_or_else(|| "None".into()),
            _ => "None".into(),
        }
    }
}

pub fn call(vm: &mut Vm, name: &str, args: Vec<Value>, kw: &[(String, Value)], pos: u32) -> R<Value> {
    match name {
        "alerts" => Ok(Value::list(vm.alerts.clone())),
        "clear_alert" => {
            let key = args[0].clone();
            for a in vm.alerts.clone() {
                if vm.eq(&vm.field(&a, "key"), &key) && vm.ftext(&a, "status") == "active" {
                    vm.set(&a, "status", Value::text("cleared"));
                    let k = vm.fmt(&key);
                    vm.record("alert_cleared", vec![("key", Py::Str(k))], pos);
                }
            }
            Ok(Value::None)
        }
        "alert" => {
            let level = kwarg(kw, "level").map(|v| vm.fmt(v)).unwrap_or_default();
            let key = kwarg(kw, "key").map(|v| vm.fmt(v)).unwrap_or_default();
            if !ALERT_LEVELS.contains(&level.as_str()) {
                return mk_err("DataError", format!("alert level must be one of {}", ALERT_LEVELS.join(", ")), pos);
            }
            if !key.is_empty() && vm.alerts.iter().any(|a| vm.ftext(a, "key") == key && vm.ftext(a, "status") == "active") {
                return Ok(Value::None);
            }
            let hours = py_round(*vm.clock() / 3600.0, 4);
            let a = vm.make("Alert", vec![("message", args[0].clone()), ("level", Value::text(&level)),
                ("key", Value::text(&key)), ("status", Value::text("active")), ("at_hours", Value::num(hours))])?;
            vm.alerts.push(a);
            let msg = vm.fmt(&args[0]);
            vm.print(&format!("ALERT [{level}] {msg}"));
            vm.record("alert", vec![("level", Py::Str(level)), ("key", Py::Str(key)), ("message", Py::Str(msg))], pos);
            Ok(Value::None)
        }
        "refer" | "handover" => {
            if let Value::Obj(o) = &args[0] {
                if o.rid.borrow().is_none() && vm.store_open {
                    return mk_err("DataError", format!("save() the record before {name}(): the referral points to its id"), pos);
                }
            }
            let pid = vm.patient_id(&args[0]);
            let src = match kwarg(kw, "from") {
                Some(v) => vm.enum_name(v),
                None => vm.p.user_dept.clone(),
            };
            let to = kwarg(kw, "to").map(|v| vm.enum_name(v)).unwrap_or_default();
            let reason = kwarg(kw, "reason").or_else(|| kwarg(kw, "note")).cloned().unwrap_or_else(|| Value::text(""));
            let who = vm.who();
            let today = crate::builtins::today_at(*vm.clock());
            let kind = if name == "refer" { "referral" } else { "handover" };
            let r = vm.make("Referral", vec![
                ("patient", Value::text(&pid)), ("kind", Value::text(kind)), ("from", Value::text(&src)),
                ("to", Value::text(&to)), ("reason", reason), ("status", Value::text("open")),
                ("sent_by", Value::text(&who)), ("handled_by", Value::text("")), ("note", Value::text("")),
                ("sent", Value::Date(today)),
            ])?;
            vm.keep_referral(&r, pos)?;
            let rid = Vm::rid_of(&r);
            vm.record(name, vec![("referral", Py::Str(rid)), ("patient", Py::Str(pid)), ("from", Py::Str(src)),
                ("to", Py::Str(to))], pos);
            Ok(r)
        }
        "inbox" => {
            let dept = vm.enum_name(&args[0]);
            let all = vm.all_referrals(pos)?;
            let out: Vec<Value> = all.iter()
                .filter(|r| vm.ftext(r, "to") == dept && matches!(vm.ftext(r, "status").as_str(), "open" | "accepted"))
                .cloned().collect();
            Ok(Value::list(out))
        }
        "accept" | "decline" | "complete" => {
            let r = args[0].clone();
            let to = vm.ftext(&r, "to");
            if let (Some((un, ur)), Some(roles)) = (&vm.p.user, vm.p.departments.get(&to)) {
                if !roles.is_empty() && !roles.contains(ur) {
                    let ur = if ur.is_empty() { "None" } else { ur.as_str() };
                    return mk_err("SafetyCage", format!("{un} ({ur}) cannot {name} for {to}; its staff are {}", roles.join(", ")), pos);
                }
            }
            let status = vm.ftext(&r, "status");
            let ok = if name == "complete" { status == "accepted" } else { status == "open" };
            if !ok {
                let extra = if name == "complete" { ": accept() it first" } else { "" };
                return mk_err("DataError", format!("{} is '{status}', so it cannot be {name}d{extra}", Vm::rid_of(&r)), pos);
            }
            let new = match name { "accept" => "accepted", "decline" => "declined", _ => "done" };
            vm.set(&r, "status", Value::text(new));
            let who = vm.who();
            vm.set(&r, "handled_by", Value::text(&who));
            if let Some(n) = kwarg(kw, "note") {
                vm.set(&r, "note", n.clone());
            }
            vm.keep_referral(&r, pos)?;
            vm.record(name, vec![("referral", Py::Str(Vm::rid_of(&r))), ("department", Py::Str(to))], pos);
            Ok(Value::None)
        }
        "responsible" => {
            let pid = vm.patient_id(&args[0]);
            let mut owner = String::new();
            for r in &vm.all_referrals(pos)? {
                if vm.ftext(r, "patient") == pid && vm.ftext(r, "kind") == "handover"
                    && matches!(vm.ftext(r, "status").as_str(), "accepted" | "done") {
                    owner = vm.ftext(r, "to");
                }
            }
            Ok(Value::text(&owner))
        }
        other => mk_err("Unsupported", format!("built-in {other}()"), pos),
    }
}
