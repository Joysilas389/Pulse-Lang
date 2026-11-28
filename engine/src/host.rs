//! The host bridge: services that live outside the language (the AI model, questions for the
//! person at the screen, the records database, web requests) are asked of the Python side.
//!
//! A request is one line on standard output: "\x1e" + JSON. The answer is one JSON line on
//! standard input: {"ok": ...} or {"error": {"kind", "message", "hint"}}. While it works on a
//! request, the host may ask the program to run a Pulse function for an AI tool:
//! {"call": name, "args": [[param, value]...], "error": null | message, "line": n}; the
//! engine answers "\x1e" + {"text": ..., "is_error": bool}.
//!
//! Values cross in the same tagged JSON the records database stores ({"q": 5, "u": {"mg": 1}},
//! {"date": "2024-01-31"}, {"obj": "Child", "ref": ..., "fields": {...}}, ...).

use crate::audit::Py;
use crate::value::*;
use crate::vm::{mk_err, PErr, Vm};
use indexmap::IndexMap;
use serde_json::{json, Value as J};
use std::cell::RefCell;
use std::io::{BufRead, Write};
use std::rc::Rc;

type R<T> = Result<T, PErr>;

pub const LOG_MARK: char = '\u{1d}';
const REQ_MARK: char = '\u{1e}';

impl Vm {
    pub fn to_store(&self, v: &Value) -> J {
        match v {
            Value::None => J::Null,
            Value::Bool(b) => J::Bool(*b),
            Value::Text(t) => J::String(t.to_string()),
            Value::Num(x, u) => {
                let mut m = serde_json::Map::new();
                for (id, e) in u.as_ref().map(|r| r.as_slice()).unwrap_or(&[]) {
                    m.insert(self.p.units.names[*id as usize].clone(), json!(*e));
                }
                json!({"q": x, "u": m})
            }
            Value::Enum(e, i) => json!({"enum": self.p.enums[*e as usize].0, "v": self.p.enums[*e as usize].1[*i as usize]}),
            Value::Code(s, c) => json!({"code": &**s, "v": &**c}),
            Value::Date(d) => json!({"date": fmt_date(*d)}),
            Value::List(l) => J::Array(l.borrow().iter().map(|x| self.to_store(x)).collect()),
            Value::Map(m) => {
                let items: Vec<J> = m.borrow().iter().map(|(k, x)| {
                    let kj = match k.unkey() {
                        Value::Text(t) => J::String(t.to_string()),
                        Value::Num(n, _) => json!(n),
                        other => self.to_store(&other),
                    };
                    json!([kj, self.to_store(x)])
                }).collect();
                json!({"map": items})
            }
            Value::Obj(o) => {
                let ci = &self.p.classes[o.class as usize];
                let mut f = serde_json::Map::new();
                for (i, val) in o.fields.borrow().iter().enumerate() {
                    if let Some(val) = val {
                        f.insert(ci.fields[i].name.clone(), self.to_store(val));
                    }
                }
                let r = o.rid.borrow().as_ref().map(|r| J::String(r.to_string())).unwrap_or(J::Null);
                json!({"obj": ci.name, "ref": r, "fields": f})
            }
            _ => J::Null,
        }
    }

    pub fn from_store(&mut self, d: &J) -> Value {
        match d {
            J::Null => Value::None,
            J::Bool(b) => Value::Bool(*b),
            J::String(s) => Value::text(s),
            J::Number(n) => Value::num(n.as_f64().unwrap_or(0.0)),
            J::Array(a) => Value::list(a.iter().map(|x| self.from_store(x)).collect()),
            J::Object(m) => {
                if let Some(q) = m.get("q") {
                    let pairs: Vec<J> = m.get("u").and_then(|u| u.as_object()).into_iter().flatten()
                        .map(|(k, e)| json!([k, e])).collect();
                    let u = self.p.units.parse(&J::Array(pairs));
                    return Value::Num(q.as_f64().unwrap_or(0.0), u);
                }
                if let (Some(e), Some(v)) = (m.get("enum").and_then(|x| x.as_str()), m.get("v").and_then(|x| x.as_str())) {
                    if let Some(ei) = self.p.enums.iter().position(|x| x.0 == e) {
                        if let Some(vi) = self.p.enums[ei].1.iter().position(|x| x == v) {
                            return Value::Enum(ei as u32, vi as u32);
                        }
                    }
                    return Value::text(v);
                }
                if let (Some(s), Some(c)) = (m.get("code").and_then(|x| x.as_str()), m.get("v").and_then(|x| x.as_str())) {
                    return Value::Code(Rc::from(s), Rc::from(c));
                }
                if let Some(dt) = m.get("date").and_then(|x| x.as_str()) {
                    return parse_date(dt).map(Value::Date).unwrap_or(Value::None);
                }
                if let Some(items) = m.get("map").and_then(|x| x.as_array()) {
                    let mut out = IndexMap::new();
                    for it in items {
                        let k = self.from_store(&it[0]);
                        let v = self.from_store(&it[1]);
                        out.insert(k.key(), v);
                    }
                    return Value::Map(Rc::new(RefCell::new(out)));
                }
                if let Some(cname) = m.get("obj").and_then(|x| x.as_str()) {
                    let cid = match self.p.class_ids.get(cname) {
                        Some(&c) => c,
                        None => return Value::None,
                    };
                    let n = self.p.classes[cid as usize].fields.len();
                    let mut fields: Vec<Option<Value>> = vec![None; n];
                    for (k, x) in m.get("fields").and_then(|f| f.as_object()).into_iter().flatten() {
                        if let Some(&i) = self.p.classes[cid as usize].field_index.get(k) {
                            fields[i] = Some(self.from_store(x));
                        }
                    }
                    let uid = self.next_uid();
                    let rid = m.get("ref").and_then(|r| r.as_str()).map(Rc::from);
                    return Value::Obj(Rc::new(Obj { uid, class: cid, fields: RefCell::new(fields), deid: false, rid: RefCell::new(rid) }));
                }
                Value::None
            }
        }
    }

    fn send_line(&mut self, j: &J) {
        let _ = write!(self.out, "{REQ_MARK}{j}\n");
        let _ = self.out.flush();
    }

    /// Ask the host for a service. `pos` is where the program asked (for errors and tools).
    pub fn host(&mut self, op: J, pos: u32) -> R<J> {
        if !self.p.host {
            return mk_err("Unsupported", format!("{} without the host bridge", op["op"].as_str().unwrap_or("service")), pos);
        }
        self.send_line(&op);
        loop {
            let mut line = String::new();
            let n = std::io::stdin().lock().read_line(&mut line).unwrap_or(0);
            if n == 0 {
                return mk_err("InternalError", "the host stopped answering".into(), pos);
            }
            let j: J = match serde_json::from_str(line.trim_end()) {
                Ok(j) => j,
                Err(_) => return mk_err("InternalError", "the host sent something that is not JSON".into(), pos),
            };
            if let Some(f) = j.get("call").and_then(|c| c.as_str()) {
                let reply = self.tool_call(f, &j, pos);
                self.send_line(&reply);
                continue;
            }
            if let Some(e) = j.get("error").filter(|e| !e.is_null()) {
                return Err(PErr {
                    kind: e["kind"].as_str().unwrap_or("DataError").to_string(),
                    msg: e["message"].as_str().unwrap_or("").to_string(),
                    pos,
                    hint: e["hint"].as_str().map(|h| h.to_string()),
                });
            }
            return Ok(j.get("ok").cloned().unwrap_or(J::Null));
        }
    }

    /// The AI model wants to use one of the program's functions as a tool.
    fn tool_call(&mut self, fname: &str, j: &J, pos: u32) -> J {
        let mut shown = vec![];
        let mut args = vec![];
        for pair in j["args"].as_array().into_iter().flatten() {
            let v = self.from_store(&pair[1]);
            shown.push(format!("{}: {}", pair[0].as_str().unwrap_or(""), self.fmt(&v)));
            args.push(v);
        }
        let (text, is_error) = if let Some(m) = j["error"].as_str() {
            (format!("error: {m}"), true)
        } else {
            match self.p.func_ids.get(fname).copied() {
                None => (format!("error: no function {fname}"), true),
                Some(fid) => match self.call(fid, args) {
                    Ok(v) => (self.fmt(&v), false),
                    Err(e) => (format!("error: {}", e.msg), true),
                },
            }
        };
        self.record("tool", vec![("name", Py::s(fname)), ("input", Py::Str(shown.join(", "))),
            ("result", Py::Str(text.clone()))], pos);
        json!({"text": text, "is_error": is_error})
    }
}
