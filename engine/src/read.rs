//! Reading data into Pulse values: load() from CSV, from_json() and read_json(), with the same
//! checks and messages as the Python engine.

use crate::value::*;
use crate::vm::{mk_err, PErr, Vm};
use serde_json::Value as J;
use std::rc::Rc;

type R<T> = Result<T, PErr>;

fn units_of(vm: &Vm, j: &J) -> Units {
    vm.units().parse(j)
}

/// Units written as text ("mg/kg/h", "mmol / L"): the first unit expression; None if unknown.
fn parse_unit_text(vm: &Vm, text: &str) -> Option<Units> {
    let mut toks: Vec<String> = vec![];
    let chars: Vec<char> = text.chars().collect();
    let mut i = 0;
    while i < chars.len() {
        let c = chars[i];
        if c.is_whitespace() {
            i += 1;
        } else if c.is_alphabetic() || c == '_' {
            let st = i;
            while i < chars.len() && (chars[i].is_alphanumeric() || chars[i] == '_') {
                i += 1;
            }
            toks.push(chars[st..i].iter().collect());
        } else if c.is_ascii_digit() {
            let st = i;
            while i < chars.len() && chars[i].is_ascii_digit() {
                i += 1;
            }
            toks.push(chars[st..i].iter().collect());
        } else {
            toks.push(c.to_string());
            i += 1;
        }
    }
    let ids = &vm.units().ids;
    let mut out: Vec<(u16, i32)> = vec![];
    let mut sign = 1;
    let mut k = 0;
    loop {
        let u = toks.get(k)?;
        let id = *ids.get(u)?;
        k += 1;
        let mut exp = 1;
        if toks.get(k).map(|t| t == "^").unwrap_or(false) {
            k += 1;
            let neg = toks.get(k).map(|t| t == "-").unwrap_or(false);
            if neg {
                k += 1;
            }
            exp = toks.get(k)?.parse::<i32>().ok()?;
            k += 1;
            if neg {
                exp = -exp;
            }
        }
        match out.iter_mut().find(|x| x.0 == id) {
            Some(x) => x.1 += sign * exp,
            None => out.push((id, sign * exp)),
        }
        if let Some(op) = toks.get(k) {
            if (op == "/" || op == "*") && toks.get(k + 1).map(|n| ids.contains_key(n)).unwrap_or(false) {
                sign = if op == "/" { -1 } else { 1 };
                k += 1;
                continue;
            }
        }
        break;
    }
    out.retain(|x| x.1 != 0);
    Some(if out.is_empty() { None } else { Some(Rc::new(out.into_iter().map(|(n, e)| (n, e as i8)).collect())) })
}

/// Python: re.fullmatch(r"([-+]?\d+(?:\.\d+)?)\s*(.*)", text) -> (number, rest)
fn split_number(text: &str) -> Option<(f64, String)> {
    let b = text.as_bytes();
    let mut i = 0;
    if i < b.len() && (b[i] == b'-' || b[i] == b'+') {
        i += 1;
    }
    let st = i;
    while i < b.len() && b[i].is_ascii_digit() {
        i += 1;
    }
    if i == st {
        return None;
    }
    if i + 1 < b.len() && b[i] == b'.' && b[i + 1].is_ascii_digit() {
        i += 1;
        while i < b.len() && b[i].is_ascii_digit() {
            i += 1;
        }
    }
    let v: f64 = text[..i].parse().ok()?;
    Some((v, text[i..].trim().to_string()))
}

/// Text from a CSV cell, a form or JSON as a value of the type: Err is the ValueError message.
pub fn parse_field_text(vm: &Vm, raw: &str, t: &J) -> Result<Value, String> {
    let text = raw.trim();
    match t["k"].as_str().unwrap_or("") {
        "enum" => {
            let name = t["name"].as_str().unwrap_or("");
            let eid = vm.p.enums.iter().position(|e| e.0 == name).unwrap_or(0);
            let vals = &vm.p.enums[eid].1;
            match vals.iter().position(|v| v.to_lowercase() == text.to_lowercase()) {
                Some(i) => Ok(Value::Enum(eid as u32, i as u32)),
                None => Err(format!("'{}' is not one of {}", text, vals.join(", "))),
            }
        }
        "date" => parse_date(text).map(Value::Date).ok_or_else(|| format!("'{}' is not a date (YYYY-MM-DD)", text)),
        "code" => {
            let system = t["system"].as_str().unwrap_or("");
            crate::extra::make_code(system, text, u32::MAX).map_err(|e| e.msg)
        }
        "bool" => {
            let low = text.to_lowercase();
            match low.as_str() {
                "true" | "yes" | "y" | "1" => Ok(Value::Bool(true)),
                "false" | "no" | "n" | "0" => Ok(Value::Bool(false)),
                _ => Err(format!("'{}' is not yes/no", text)),
            }
        }
        "num" => {
            let (v, unit_text) = split_number(text).ok_or_else(|| format!("'{}' is not a number", text))?;
            let target = units_of(vm, &t["units"]);
            if target.is_none() {
                if !unit_text.is_empty() {
                    return Err(format!("'{}' should be a plain number", text));
                }
                return Ok(Value::num(v));
            }
            if unit_text.is_empty() {
                return Ok(Value::Num(v, target));
            }
            let u = parse_unit_text(vm, &unit_text).ok_or_else(|| format!("unknown unit '{}'", unit_text))?;
            if vm.units().dims_of(&u) != vm.units().dims_of(&target) {
                return Err(format!("'{}' is not in {} (or a unit like it)", text, vm.units().format(&target)));
            }
            let x = vm.units().convert(v, &u, &target)?;
            Ok(Value::Num(x, target))
        }
        _ => Ok(Value::text(text)),
    }
}

fn coerce_field(vm: &Vm, v: Value, t: &J) -> Value {
    if t["k"] == "num" {
        let target = units_of(vm, &t["units"]);
        if let (Value::Num(x, u), true) = (&v, target.is_some()) {
            if let Ok(y) = vm.units().convert(*x, u, &target) {
                return Value::Num(y, target);
            }
        }
    }
    v
}

fn field_default(vm: &mut Vm, cid: usize, i: usize) -> R<Option<Value>> {
    match vm.p.classes[cid].fields[i].default {
        Some(t) => {
            let v = vm.call(t, vec![])?;
            let ty = vm.p.classes[cid].fields[i].ty.clone();
            Ok(Some(coerce_field(vm, v, &ty)))
        }
        None => Ok(None),
    }
}

fn new_obj(vm: &mut Vm, cid: usize, fields: Vec<Option<Value>>, deid: bool) -> Value {
    let uid = vm.next_uid();
    Value::Obj(Rc::new(Obj { uid, class: cid as u32, fields: std::cell::RefCell::new(fields), deid, rid: std::cell::RefCell::new(None) }))
}

/// An object from text values (a CSV row), with every check a literal gets.
pub fn build_from_text(vm: &mut Vm, cid: usize, texts: &[(String, Option<String>)], place: &str, pos: u32) -> R<Value> {
    build_ready(vm, cid, texts, &[], place, pos)
}

/// build_from_text, with some fields already made (the items of a FHIR Claim).
pub fn build_ready(vm: &mut Vm, cid: usize, texts: &[(String, Option<String>)], ready: &[(String, Value)], place: &str, pos: u32) -> R<Value> {
    let n = vm.p.classes[cid].fields.len();
    let mut out = Vec::with_capacity(n);
    for i in 0..n {
        let fname = vm.p.classes[cid].fields[i].name.clone();
        if let Some((_, v)) = ready.iter().find(|r| r.0 == fname) {
            out.push(Some(v.clone()));
            continue;
        }
        let ty = vm.p.classes[cid].fields[i].ty.clone();
        let raw = texts.iter().find(|x| x.0 == fname).and_then(|x| x.1.clone());
        let v = match raw {
            Some(r) if !r.trim().is_empty() => match parse_field_text(vm, &r, &ty) {
                Ok(v) => v,
                Err(m) => return mk_err("DataError", format!("{place}: {fname}: {m}"), pos),
            },
            _ => match field_default(vm, cid, i)? {
                Some(v) => v,
                None => return mk_err("DataError", format!("{place}: '{fname}' is missing"), pos),
            },
        };
        let v = coerce_field(vm, v, &ty);
        if vm.p.classes[cid].fields[i].limits.is_some() {
            if let Err(mut e) = vm.limit_check(cid as u32, i as u32, &v, pos) {
                e.msg = format!("{place}: {}", e.msg);
                return Err(e);
            }
        }
        out.push(Some(v));
    }
    Ok(new_obj(vm, cid, out, false))
}

/// CSV as Python's csv module reads it (the "excel" dialect).
fn csv_rows(text: &str) -> Vec<Vec<String>> {
    let mut rows = vec![];
    let mut row: Vec<String> = vec![];
    let mut field = String::new();
    let mut quoted = false;
    let mut in_field = false;
    let chars: Vec<char> = text.chars().collect();
    let mut i = 0;
    while i < chars.len() {
        let c = chars[i];
        if quoted {
            if c == '"' {
                if i + 1 < chars.len() && chars[i + 1] == '"' {
                    field.push('"');
                    i += 1;
                } else {
                    quoted = false;
                }
            } else {
                field.push(c);
            }
        } else if c == '"' && !in_field {
            quoted = true;
            in_field = true;
        } else if c == ',' {
            row.push(std::mem::take(&mut field));
            in_field = false;
        } else if c == '\n' || c == '\r' {
            if c == '\r' && i + 1 < chars.len() && chars[i + 1] == '\n' {
                i += 1;
            }
            if in_field || !row.is_empty() || !field.is_empty() {
                row.push(std::mem::take(&mut field));
                rows.push(std::mem::take(&mut row));
            }
            in_field = false;
        } else {
            field.push(c);
            in_field = true;
        }
        i += 1;
    }
    if in_field || !row.is_empty() || !field.is_empty() {
        row.push(field);
        rows.push(row);
    }
    rows
}

fn load_csv(vm: &mut Vm, cid: usize, path: &str, pos: u32) -> R<Value> {
    let full = crate::extra::file_path(vm, pos, path);
    let text = match std::fs::read(&full) {
        Ok(b) => {
            let s = String::from_utf8_lossy(&b).to_string();
            s.strip_prefix('\u{feff}').map(|x| x.to_string()).unwrap_or(s)
        }
        Err(e) => {
            let why = if e.kind() == std::io::ErrorKind::NotFound { "No such file or directory".to_string() } else { e.to_string() };
            return mk_err("DataError", format!("cannot read {path}: {why}"), pos);
        }
    };
    let mut rows = csv_rows(&text).into_iter();
    let header = match rows.next() {
        Some(h) => h,
        None => return Ok(Value::list(vec![])),
    };
    let data: Vec<Vec<String>> = rows.collect();
    let names: Vec<String> = vm.p.classes[cid].fields.iter().map(|f| f.name.clone()).collect();
    if !data.is_empty() {
        let mut unknown: Vec<&String> = header.iter().filter(|h| !names.contains(&h.trim().to_string())).collect();
        unknown.sort();
        if let Some(u) = unknown.first() {
            return crate::vm::mk_err_hint("DataError", format!("{path}: column '{u}' is not a field of {}", vm.p.classes[cid].name),
                                          pos, &format!("fields: {}", names.join(", ")));
        }
    }
    let base = std::path::Path::new(path).file_name().map(|f| f.to_string_lossy().to_string()).unwrap_or_default();
    let mut out = vec![];
    for (i, r) in data.iter().enumerate() {
        let texts: Vec<(String, Option<String>)> =
            header.iter().enumerate().map(|(j, h)| (h.trim().to_string(), r.get(j).cloned())).collect();
        out.push(build_from_text(vm, cid, &texts, &format!("{base} row {}", i + 2), pos)?);
    }
    Ok(Value::list(out))
}

fn json_num_text(n: &serde_json::Number) -> String {
    if let Some(i) = n.as_i64() {
        i.to_string()
    } else if let Some(u) = n.as_u64() {
        u.to_string()
    } else {
        py_repr(n.as_f64().unwrap_or(0.0))
    }
}

/// JSON data as a value of the type; Err is the ValueError message (with a path such as value[2].weight).
fn from_plain(vm: &mut Vm, data: &J, t: &J, place: &str) -> R<Result<Value, String>> {
    let k = t["k"].as_str().unwrap_or("");
    let ok = |v: Value| Ok(Ok(v));
    let bad = |m: String| Ok(Err(m));
    match k {
        "any" => ok(json_to_value(data)),
        "enum" | "date" | "code" => match data.as_str() {
            Some(s) => Ok(parse_field_text(vm, s, t).map_err(|e| format!("{place}: {e}"))),
            None => bad(format!("{place} should be text ({})", t["s"].as_str().unwrap_or(""))),
        },
        "bool" => match data.as_bool() {
            Some(b) => ok(Value::Bool(b)),
            None => bad(format!("{place} should be true or false")),
        },
        "text" => match data.as_str() {
            Some(s) => ok(Value::text(s)),
            None => bad(format!("{place} should be text")),
        },
        "num" => {
            let target = units_of(vm, &t["units"]);
            if let Some(n) = data.as_f64() {
                if !n.is_finite() {
                    return bad(format!("{place} is not a finite number"));
                }
                return ok(Value::Num(n, target));
            }
            let text = if let Some(o) = data.as_object().filter(|o| o.contains_key("value")) {
                let v = match &o["value"] {
                    J::Number(n) => json_num_text(n),
                    J::String(s) => s.clone(),
                    J::Bool(b) => if *b { "True".into() } else { "False".into() },
                    J::Null => "None".into(),
                    other => other.to_string(),
                };
                let u = match o.get("unit") {
                    Some(J::String(s)) => s.clone(),
                    Some(J::Null) => "None".into(),
                    Some(other) => other.to_string(),
                    None => String::new(),
                };
                format!("{v} {u}").trim().to_string()
            } else if let Some(s) = data.as_str() {
                s.to_string()
            } else {
                let what = if target.is_some() { format!("a quantity in {}", vm.units().format(&target)) } else { "a number".into() };
                return bad(format!("{place} should be {what}"));
            };
            Ok(parse_field_text(vm, &text, t).map_err(|e| format!("{place}: {e}")))
        }
        "list" => {
            let arr = match data.as_array() {
                Some(a) => a.clone(),
                None => return bad(format!("{place} should be a list")),
            };
            let mut out = vec![];
            for (i, x) in arr.iter().enumerate() {
                match from_plain(vm, x, &t["elem"], &format!("{place}[{i}]"))? {
                    Ok(v) => out.push(v),
                    Err(m) => return bad(m),
                }
            }
            ok(Value::list(out))
        }
        "map" => {
            let obj = match data.as_object() {
                Some(o) => o.clone(),
                None => return bad(format!("{place} should be an object")),
            };
            let mut m = indexmap::IndexMap::new();
            for (key, x) in obj.iter() {
                let kv = if t["key"]["k"] == "num" {
                    match key.trim().parse::<f64>() {
                        Ok(f) => Value::num(f),
                        Err(_) => return bad(format!("{place}: key '{key}' should be a number")),
                    }
                } else {
                    Value::text(key)
                };
                match from_plain(vm, x, &t["value"], &format!("{place}.{key}"))? {
                    Ok(v) => {
                        m.insert(kv.key(), v);
                    }
                    Err(e) => return bad(e),
                }
            }
            ok(Value::Map(Rc::new(std::cell::RefCell::new(m))))
        }
        "inst" => {
            let cname = t["cls"].as_str().unwrap_or("");
            let deid = t["deid"].as_bool().unwrap_or(false);
            let obj = match data.as_object() {
                Some(o) => o.clone(),
                None => return bad(format!("{place} should be an object with the fields of {cname}")),
            };
            let cid = vm.p.class_ids[cname] as usize;
            let n = vm.p.classes[cid].fields.len();
            let mut fields = vec![];
            for i in 0..n {
                let (fname, conf, ty) = {
                    let f = &vm.p.classes[cid].fields[i];
                    (f.name.clone(), f.confidential, f.ty.clone())
                };
                if deid && conf {
                    fields.push(None);
                    continue;
                }
                let v = match obj.get(&fname) {
                    Some(x) if !x.is_null() => match from_plain(vm, x, &ty, &format!("{place}.{fname}"))? {
                        Ok(v) => v,
                        Err(e) => return bad(e),
                    },
                    _ => match field_default(vm, cid, i)? {
                        Some(v) => v,
                        None => return bad(format!("{place} has no '{fname}'")),
                    },
                };
                if vm.p.classes[cid].fields[i].limits.is_some() {
                    if let Err(e) = vm.limit_check(cid as u32, i as u32, &v, u32::MAX) {
                        return bad(format!("{place}: {}", e.msg));
                    }
                }
                fields.push(Some(v));
            }
            ok(new_obj(vm, cid, fields, deid))
        }
        _ => bad(format!("{place}: cannot read {}", t["s"].as_str().unwrap_or("this type"))),
    }
}

fn json_to_value(d: &J) -> Value {
    match d {
        J::Null => Value::None,
        J::Bool(b) => Value::Bool(*b),
        J::Number(n) => Value::num(n.as_f64().unwrap_or(0.0)),
        J::String(s) => Value::text(s),
        J::Array(a) => Value::list(a.iter().map(json_to_value).collect()),
        J::Object(o) => {
            let mut m = indexmap::IndexMap::new();
            for (k, v) in o {
                m.insert(Key::Text(Rc::from(k.as_str())), json_to_value(v));
            }
            Value::Map(Rc::new(std::cell::RefCell::new(m)))
        }
    }
}

pub fn call(vm: &mut Vm, name: &str, marker: &str, args: Vec<Value>, pos: u32) -> R<Value> {
    let text_arg = |v: &Value| match v { Value::Text(t) => t.to_string(), _ => String::new() };
    if let Some(cid) = marker.strip_prefix("#class") {
        let cid: usize = cid.parse().unwrap_or(0);
        if name == "find" || name == "find_by_id" || name == "form" || name == "load_fhir" {
            return crate::services::class_call(vm, name, cid, args, pos);
        }
        if name == "extract" {
            let text = text_arg(&args[0]);
            let texts: Vec<(String, Option<String>)> = vm.p.classes[cid].fields.iter()
                .map(|f| (f.name.clone(), crate::nlp::measurement(&text, &f.name))).collect();
            let obj = build_from_text(vm, cid, &texts, "note", pos)?;
            let found = texts.iter().filter(|t| t.1.is_some()).map(|t| t.0.clone()).collect::<Vec<_>>().join(", ");
            let cname = vm.p.classes[cid].name.clone();
            use crate::audit::Py;
            vm.record("extract", vec![("class", Py::Str(cname)), ("found", Py::Str(found))], pos);
            return Ok(obj);
        }
        let path = text_arg(&args[0]);
        let r = load_csv(vm, cid, &path, pos)?;
        let rows = match &r { Value::List(l) => l.borrow().len() as i64, _ => 0 };
        let base = std::path::Path::new(&path).file_name().map(|f| f.to_string_lossy().to_string()).unwrap_or_default();
        let cname = vm.p.classes[cid].name.clone();
        use crate::audit::Py;
        vm.record("load", vec![("class", Py::Str(cname)), ("file", Py::Str(base)), ("rows", Py::Int(rows))], pos);
        return Ok(r);
    }
    let tid: usize = marker.strip_prefix("#type").and_then(|x| x.parse().ok()).unwrap_or(0);
    let t = vm.p.types[tid].clone();
    let mut src = text_arg(&args[0]);
    if name == "read_json" {
        let full = crate::extra::file_path(vm, pos, &src);
        match std::fs::read(&full) {
            Ok(b) => {
                let s = String::from_utf8_lossy(&b).to_string();
                src = s.strip_prefix('\u{feff}').map(|x| x.to_string()).unwrap_or(s);
            }
            Err(e) => {
                let why = if e.kind() == std::io::ErrorKind::NotFound { "No such file or directory".to_string() } else { e.to_string() };
                return mk_err("DataError", format!("cannot read {src}: {why}"), pos);
            }
        }
    }
    let data: J = match serde_json::from_str(&src) {
        Ok(d) => d,
        Err(_) => return mk_err("DataError", "not valid JSON: check the brackets, quotes, commas and numbers".into(), pos),
    };
    match from_plain(vm, &data, &t, "value")? {
        Ok(v) => {
            let ts = t["s"].as_str().unwrap_or("").to_string();
            vm.record("read_json", vec![("type", crate::audit::Py::Str(ts))], pos);
            Ok(v)
        }
        Err(m) => mk_err("DataError", format!("JSON does not match {}: {}", t["s"].as_str().unwrap_or(""), m), pos),
    }
}
