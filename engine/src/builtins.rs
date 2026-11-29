//! Built-in functions and the methods of lists, maps and text.

use crate::audit::Py;
use crate::value::*;
use crate::vm::{mk_err, mk_err_hint, PErr, Vm, MAX_LOOP};
use sha2::{Digest, Sha256};
use std::io::Write;
use std::rc::Rc;

type R<T> = Result<T, PErr>;

fn num(v: &Value) -> f64 {
    match v {
        Value::Num(x, _) => *x,
        _ => 0.0,
    }
}

fn text(v: &Value) -> Rc<str> {
    match v {
        Value::Text(t) => t.clone(),
        _ => Rc::from(""),
    }
}

fn kwarg<'a>(kw: &'a [(String, Value)], k: &str) -> Option<&'a Value> {
    kw.iter().find(|x| x.0 == k).map(|x| &x.1)
}

/// The real date, moved on by wait() in the program's simulated clock.
pub fn today_at(clock: f64) -> i32 {
    let secs = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs_f64()).unwrap_or(0.0);
    ((secs + clock) / 86400.0).floor() as i32
}

pub fn call(vm: &mut Vm, name: &str, args: Vec<Value>, kw: Vec<(String, Value)>, unit_hint: Units, pos: u32) -> R<Value> {
    match name {
        "print" => {
            let s = args.iter().map(|a| vm.fmt(a)).collect::<Vec<_>>().join(" ");
            vm.print(&s);
            Ok(Value::None)
        }
        "text" => Ok(Value::Text(Rc::from(vm.fmt(&args[0])))),
        "declassify" => {
            let reason = kwarg(&kw, "reason").map(|v| vm.fmt(v)).unwrap_or_default();
            vm.record("declassify", vec![("reason", Py::Str(reason))], pos);
            Ok(args.into_iter().next().unwrap_or(Value::None))
        }
        "audit_log" => {
            for l in vm.audit.lines() {
                vm.print(&l);
            }
            Ok(Value::None)
        }
        "verify_audit" => Ok(Value::Bool(vm.audit.verify())),
        "round" => match &args[0] {
            Value::Num(x, u) => {
                let df = args.get(1).map(num).unwrap_or(0.0);
                if !(0.0..=15.0).contains(&df) || df != df.trunc() {
                    return mk_err("ArithmeticError", "round() keeps 0 to 15 decimal places".into(), pos);
                }
                Ok(Value::Num(round_half_up(*x, df as i32), u.clone()))
            }
            _ => Ok(Value::None),
        },
        "floor" | "ceil" => match &args[0] {
            Value::Num(x, u) => {
                let v = if name == "floor" { (x + 1e-9).floor() } else { (x - 1e-9).ceil() };
                Ok(Value::Num(v, u.clone()))
            }
            _ => Ok(Value::None),
        },
        "abs" => match &args[0] {
            Value::Num(x, u) => Ok(Value::Num(x.abs(), u.clone())),
            _ => Ok(Value::None),
        },
        "min" | "max" => {
            let mut best = args[0].clone();
            for a in &args[1..] {
                if let (Value::Num(bv, bu), Value::Num(av, au)) = (&best, a) {
                    let a2 = vm.conv(*av, au, bu, pos)?;
                    let better = if name == "min" { a2 < *bv } else { a2 > *bv };
                    if better {
                        best = Value::Num(a2, bu.clone());
                    }
                }
            }
            Ok(best)
        }
        "sqrt" => match &args[0] {
            Value::Num(x, u) => {
                if *x < 0.0 {
                    return mk_err("ArithmeticError", "square root of a negative number".into(), pos);
                }
                let nu: Units = u.as_ref().and_then(|u| {
                    let v: Vec<(u16, i8)> = u.iter().map(|&(n, e)| (n, e.div_euclid(2))).collect();
                    // Python keeps entries even when they become 0
                    Some(Rc::new(v))
                });
                let nu = match nu {
                    Some(v) if v.iter().all(|x| x.1 == 0) && v.is_empty() => None,
                    other => other,
                };
                Ok(Value::Num(x.sqrt(), nu))
            }
            _ => Ok(Value::None),
        },
        "erf" => Ok(Value::num(libm::erf(num(&args[0])))),
        "lgamma" => {
            let x = num(&args[0]);
            if x <= 0.0 && x == x.trunc() {
                return mk_err("ArithmeticError", "lgamma() is undefined at 0 and negative whole numbers".into(), pos);
            }
            Ok(Value::num(libm::lgamma(x)))
        }
        "ln" | "exp" | "log10" => {
            let x = num(&args[0]);
            if name != "exp" && x <= 0.0 {
                return mk_err("ArithmeticError", format!("{name}() of a number that is not above 0"), pos);
            }
            let v = match name {
                "ln" => x.ln(),
                "exp" => x.exp(),
                _ => x.log10(),
            };
            if v.is_infinite() {
                return mk_err("ArithmeticError", format!("{name}() result is too large"), pos);
            }
            Ok(Value::num(v))
        }
        "pow" => {
            let (a, b) = (num(&args[0]), num(&args[1]));
            if a == 0.0 && b < 0.0 {
                return mk_err("ArithmeticError", "pow() result is too large or undefined".into(), pos);
            }
            if a < 0.0 && b != b.trunc() {
                return mk_err("ArithmeticError", "pow() of a negative number to a fraction".into(), pos);
            }
            let v = a.powf(b);
            if v.is_infinite() && a.is_finite() && b.is_finite() {
                return mk_err("ArithmeticError", "pow() result is too large or undefined".into(), pos);
            }
            Ok(Value::num(v))
        }
        "range" => {
            let (a, b) = if args.len() == 1 { (0.0, num(&args[0])) } else { (num(&args[0]), num(&args[1])) };
            if b - a > MAX_LOOP {
                return mk_err("LoopLimit", "range() of more than 10,000,000 numbers".into(), pos);
            }
            let mut out = vec![];
            let mut x = a;
            while x < b - 1e-9 {
                out.push(Value::num(x));
                x += 1.0;
            }
            Ok(Value::list(out))
        }
        "sum" => {
            let mut total = Value::Num(0.0, unit_hint);
            if let Value::List(l) = &args[0] {
                for q in l.borrow().iter() {
                    if let (Value::Num(tv, tu), Value::Num(qv, qu)) = (&total, q) {
                        total = if tu.is_some() || qu.is_none() {
                            Value::Num(tv + vm.conv(*qv, qu, tu, pos)?, tu.clone())
                        } else {
                            Value::Num(*qv, qu.clone())
                        };
                    }
                }
            }
            Ok(total)
        }
        "number" => {
            let t = text(&args[0]);
            let s = t.trim();
            match parse_plain_number(s) {
                Some(v) => Ok(Value::num(v)),
                None => {
                    // a number followed by text is "should be a plain number": both are DataErrors here
                    mk_err("DataError", format!("'{}' is not a number", t), pos)
                }
            }
        }
        "is_number" => {
            let t = text(&args[0]);
            Ok(Value::Bool(parse_plain_number(t.trim()).is_some()))
        }
        "format" => {
            let q = &args[0];
            match kwarg(&kw, "decimals") {
                None => Ok(Value::Text(Rc::from(vm.fmt(q)))),
                Some(d) => {
                    let places = num(d);
                    if places != places.trunc() || !(0.0..=10.0).contains(&places) {
                        return mk_err("DataError", format!("decimals: must be a whole number from 0 to 10, got {}", vm.fmt(d)), pos);
                    }
                    let (x, u) = match q {
                        Value::Num(x, u) => (*x, u.clone()),
                        _ => (0.0, None),
                    };
                    let n = format!("{:.*}", places as usize, round_half_up(x, places as i32));
                    let us = vm.units().format(&u);
                    Ok(Value::Text(Rc::from(if us.is_empty() { n } else { format!("{n} {us}") })))
                }
            }
        }
        "sha256" => {
            let t = text(&args[0]);
            let h = Sha256::digest(t.as_bytes());
            Ok(Value::Text(Rc::from(h.iter().map(|b| format!("{:02x}", b)).collect::<String>())))
        }
        "date" => {
            let t = text(&args[0]);
            match parse_date(t.trim()) {
                Some(d) => Ok(Value::Date(d)),
                None => mk_err("DataError", format!("'{}' is not a date: write YYYY-MM-DD", t), pos),
            }
        }
        "today" => Ok(Value::Date(today_at(*vm.clock()))),
        "age_years" | "age_months" | "age_days" => {
            let born = match &args[0] { Value::Date(d) => *d, _ => 0 };
            let on = match args.get(1).or_else(|| kwarg(&kw, "on")) {
                Some(Value::Date(d)) => *d,
                _ => today_at(*vm.clock()),
            };
            if on < born {
                return mk_err("DataError", format!("date of birth {} is after {}", fmt_date(born), fmt_date(on)), pos);
            }
            if name == "age_days" {
                return Ok(Value::num((on - born) as f64));
            }
            let (by, bm, bd) = civil_from_days(born);
            let (oy, om, od) = civil_from_days(on);
            let months = (oy - by) * 12 + (om - bm) - if od < bd { 1 } else { 0 };
            Ok(Value::num(if name == "age_months" { months as f64 } else { months.div_euclid(12) as f64 }))
        }
        "random_seed" => {
            let s = num(&args[0]);
            vm.rng().seed(s as i64 as u64);
            vm.record("random_seed", vec![("seed", Py::Float(s))], pos);
            Ok(Value::None)
        }
        "random_int" => {
            let (lo, hi) = (num(&args[0]), num(&args[1]));
            if lo != lo.trunc() || hi != hi.trunc() || lo > hi {
                return mk_err("DataError", format!("random_int() needs whole numbers with low <= high, got {}, {}", vm.fmt(&args[0]), vm.fmt(&args[1])), pos);
            }
            let v = lo as i64 + vm.below((hi as i64 - lo as i64 + 1) as u64) as i64;
            vm.record("random", vec![("call", Py::s("random_int")), ("result", Py::Int(v))], pos);
            Ok(Value::num(v as f64))
        }
        "shuffle" => {
            let mut items = match &args[0] { Value::List(l) => l.borrow().clone(), _ => vec![] };
            let n = items.len();
            for i in (1..n).rev() {
                let j = vm.below((i + 1) as u64) as usize;
                items.swap(i, j);
            }
            vm.record("random", vec![("call", Py::s("shuffle")), ("size", Py::Int(n as i64))], pos);
            Ok(Value::list(items))
        }
        "log" => {
            let level = kwarg(&kw, "level").map(|v| vm.fmt(v)).unwrap_or_else(|| "info".into());
            let msg = vm.fmt(&args[0]);
            vm.record("log", vec![("level", Py::Str(level.clone())), ("message", Py::Str(msg.clone()))], pos);
            if vm.p.host {
                // through the host, so it stays in order with the program's output
                let _ = writeln!(vm.out, "{}[{}] {}", crate::host::LOG_MARK, level.to_uppercase(), msg.replace('\n', "\n\u{1d}"));
            } else {
                let _ = vm.out.flush();
                eprintln!("[{}] {}", level.to_uppercase(), msg);
            }
            Ok(Value::None)
        }
        "to_json" => {
            let mut out = String::new();
            crate::extra::to_json(vm, &args[0], None, 0, &mut out);
            Ok(Value::Text(Rc::from(out)))
        }
        "write_json" => {
            let mut out = String::new();
            crate::extra::to_json(vm, &args[1], Some(2), 0, &mut out);
            out.push('\n');
            let r = crate::extra::write_text(vm, pos, &text(&args[0]), &out, false)?;
            vm.record("file_write", vec![("file", Py::Str(text(&args[0]).to_string()))], pos);
            Ok(r)
        }
        "read_text" => crate::extra::read_text(vm, pos, &text(&args[0])),
        "write_text" | "append_text" => {
            let r = crate::extra::write_text(vm, pos, &text(&args[0]), &text(&args[1]), name == "append_text")?;
            vm.record("file_write", vec![("file", Py::Str(text(&args[0]).to_string()))], pos);
            Ok(r)
        }
        "file_exists" => Ok(crate::extra::file_exists(vm, pos, &text(&args[0]))),
        "set" => Ok(crate::extra::new_set(vm, args.first())),
        "queue" => Ok(Value::Queue(Rc::new(std::cell::RefCell::new(vec![])))),
        "hl7_field" => crate::extra::hl7_field(&text(&args[0]), &text(&args[1]), pos),
        "hl7_segments" => Ok(crate::extra::hl7_segments(&text(&args[0]), &text(&args[1]))),
        "ICD10" | "ICD11" | "LOINC" | "SNOMED" => crate::extra::make_code(name, &text(&args[0]), pos),
        "now" => {
            let h = vm.units().ids.get("hours").copied();
            let c = *vm.clock();
            Ok(Value::Num(c / 3600.0, h.map(|h| Rc::new(vec![(h, 1i8)]))))
        }
        "wait" => {
            let (x, u) = match &args[0] { Value::Num(x, u) => (*x, u.clone()), _ => (0.0, None) };
            let si = x * vm.units().scale_of(&u);
            if si < 0.0 {
                return mk_err("SafetyViolation", "wait() cannot go back in time".into(), pos);
            }
            if si == 0.0 {
                return Ok(Value::None);
            }
            *vm.clock() += si;
            let h = vm.units().ids.get("hours").copied();
            let now = Value::Num(py_round(*vm.clock() / 3600.0, 4), h.map(|h| Rc::new(vec![(h, 1i8)])));
            let (w, n) = (vm.fmt(&args[0]), vm.fmt(&now));
            vm.record("clock", vec![("waited", Py::Str(w)), ("now", Py::Str(n))], pos);
            Ok(Value::None)
        }
        "pseudonymize" => Ok(Value::text(&crate::extra::pseudonym(&vm.fmt(&args[0])))),
        "mentions" => Ok(Value::text(&crate::nlp::mentions(&vm.fmt(&args[0]), &vm.fmt(&args[1])))),
        "redact" => {
            let names: Vec<String> = match kw.iter().find(|k| k.0 == "names").map(|k| &k.1) {
                Some(Value::List(l)) => l.borrow().iter().map(|x| vm.fmt(x)).collect(),
                _ => vec![],
            };
            let (text, counts) = crate::nlp::redact(&vm.fmt(&args[0]), &names);
            let removed = if counts.is_empty() { "nothing".to_string() } else {
                counts.iter().map(|(k, v)| format!("{k}: {v}")).collect::<Vec<_>>().join(", ")
            };
            vm.record("redact", vec![("removed", Py::Str(removed))], pos);
            Ok(Value::text(&text))
        }
        other => mk_err("Unsupported", format!("built-in {other}()"), pos),
    }
}

/// Python: re.fullmatch(r"[-+]?\d+(?:\.\d+)?", s)
fn parse_plain_number(s: &str) -> Option<f64> {
    let b = s.as_bytes();
    let mut i = 0;
    if i < b.len() && (b[i] == b'-' || b[i] == b'+') {
        i += 1;
    }
    let start = i;
    while i < b.len() && b[i].is_ascii_digit() {
        i += 1;
    }
    if i == start {
        return None;
    }
    if i < b.len() && b[i] == b'.' {
        i += 1;
        let s2 = i;
        while i < b.len() && b[i].is_ascii_digit() {
            i += 1;
        }
        if i == s2 {
            return None;
        }
    }
    if i != b.len() {
        return None;
    }
    s.parse().ok()
}

fn idx(v: &Value, size: usize, allow_end: bool, pos: u32) -> R<usize> {
    let i = num(v);
    let limit = size + if allow_end { 1 } else { 0 };
    if i != i.trunc() || i < 0.0 || i as usize >= limit {
        return mk_err("IndexError", format!("index {} out of range for length {}", fmt_num(i), size), pos);
    }
    Ok(i as usize)
}

/// The rules both engines apply the same way (pulse/patterns.py): a '{' must start a count
/// such as {2} or {1,3}, and counts stop at 1000.
fn pattern_problem(pat: &str) -> Option<String> {
    let b: Vec<char> = pat.chars().collect();
    let (mut i, mut in_class) = (0usize, false);
    while i < b.len() {
        let c = b[i];
        if c == '\\' {
            i += 2;
            continue;
        }
        if in_class {
            if c == ']' {
                in_class = false;
            }
        } else if c == '[' {
            in_class = true;
            if b.get(i + 1) == Some(&']') {
                i += 1;
            }
        } else if c == '{' {
            let mut j = i + 1;
            let mut lo = String::new();
            while j < b.len() && b[j].is_ascii_digit() { lo.push(b[j]); j += 1; }
            let mut hi: Option<String> = None;
            let mut comma = false;
            if j < b.len() && b[j] == ',' {
                comma = true;
                j += 1;
                let mut h = String::new();
                while j < b.len() && b[j].is_ascii_digit() { h.push(b[j]); j += 1; }
                if !h.is_empty() { hi = Some(h); }
            }
            if lo.is_empty() || j >= b.len() || b[j] != '}' {
                return Some("a { must start a count like {2} or {1,3}; write \\{ for a brace itself".into());
            }
            let lo_n: f64 = lo.parse().unwrap_or(f64::MAX);
            let hi_n: f64 = hi.as_ref().map(|h| h.parse().unwrap_or(f64::MAX)).unwrap_or(lo_n);
            if lo_n > 1000.0 || hi_n > 1000.0 {
                return Some("counts above 1000 are not allowed".into());
            }
            if comma && hi.is_some() && hi_n < lo_n {
                let shown: String = b[i..=j].iter().collect();
                return Some(format!("in {shown} the second number must not be smaller than the first"));
            }
            i = j + 1;
            continue;
        }
        i += 1;
    }
    None
}

fn regex(pat: &str, pos: u32) -> R<regex::Regex> {
    if let Some(why) = pattern_problem(pat) {
        return mk_err("DataError", format!("'{}' is not a valid pattern: {}", pat, why), pos);
    }
    regex::Regex::new(pat).or_else(|_| {
        mk_err("DataError", format!("'{}' is not a valid pattern: check the brackets and special characters", pat), pos)
    })
}

fn sort_key_cmp(vm: &Vm, a: &Value, b: &Value) -> std::cmp::Ordering {
    use std::cmp::Ordering;
    match (a, b) {
        (Value::Num(x, ux), Value::Num(y, uy)) => {
            let (x, y) = (x * vm.units().scale_of(ux), y * vm.units().scale_of(uy));
            x.partial_cmp(&y).unwrap_or(Ordering::Equal)
        }
        (Value::Text(x), Value::Text(y)) => x.cmp(y),
        (Value::Bool(x), Value::Bool(y)) => x.cmp(y),
        (Value::Date(x), Value::Date(y)) => x.cmp(y),
        _ => Ordering::Equal,
    }
}

pub fn std_method(vm: &mut Vm, name: &str, obj: Value, args: Vec<Value>, kw: Vec<(String, Value)>, pos: u32) -> R<Value> {
    match &obj {
        Value::Set(x) => {
            let x = x.clone();
            crate::extra::set_method(vm, name, &x, &args, pos)
        }
        Value::Queue(q) => {
            let q = q.clone();
            crate::extra::queue_method(vm, name, &q, &args, &kw, pos)
        }
        Value::Text(s) => {
            let s: &str = s;
            let r = match name {
                "lower" => Value::text(&s.to_lowercase()),
                "upper" => Value::text(&s.to_uppercase()),
                "trim" => Value::text(s.trim()),
                "starts_with" => Value::Bool(s.starts_with(&*text(&args[0]))),
                "ends_with" => Value::Bool(s.ends_with(&*text(&args[0]))),
                "contains" => Value::Bool(s.contains(&*text(&args[0]))),
                "index_of" => {
                    let a = text(&args[0]);
                    Value::num(match s.find(&*a) {
                        Some(b) => s[..b].chars().count() as f64,
                        None => -1.0,
                    })
                }
                "replace" => Value::text(&s.replace(&*text(&args[0]), &text(&args[1]))),
                "split" => {
                    let sep = text(&args[0]);
                    if sep.is_empty() {
                        return mk_err("ArithmeticError", "split() needs a separator that is not empty".into(), pos);
                    }
                    Value::list(s.split(&*sep).map(Value::text).collect())
                }
                "substring" => {
                    let chars: Vec<char> = s.chars().collect();
                    let a = idx(&args[0], chars.len(), true, pos)?;
                    let b = if args.len() > 1 { idx(&args[1], chars.len(), true, pos)? } else { chars.len() };
                    Value::text(&chars[a..a.max(b)].iter().collect::<String>())
                }
                "is_empty" => Value::Bool(s.is_empty()),
                "matches" => {
                    let pat = text(&args[0]);
                    regex(&pat, pos)?;            // checked as written, so messages show the user's pattern
                    let re = regex(&format!("^(?:{})$", pat), pos)?;
                    Value::Bool(re.is_match(s))
                }
                "find_all" => {
                    let re = regex(&text(&args[0]), pos)?;
                    Value::list(re.find_iter(s).map(|m| Value::text(m.as_str())).collect())
                }
                "replace_all" => {
                    let re = regex(&text(&args[0]), pos)?;
                    let rep = text(&args[1]).replace("$$", "\u{0}").to_string();
                    // $1 means the first group, as in Java and PHP
                    let mut out = String::new();
                    let mut chars = rep.chars().peekable();
                    while let Some(c) = chars.next() {
                        if c == '$' && chars.peek().map(|d| d.is_ascii_digit()).unwrap_or(false) {
                            let mut d = String::new();
                            while let Some(&x) = chars.peek() {
                                if x.is_ascii_digit() {
                                    d.push(x);
                                    chars.next();
                                } else {
                                    break;
                                }
                            }
                            let n: usize = d.parse().unwrap_or(usize::MAX);
                            let groups = re.captures_len() - 1;
                            if n > groups {
                                let orig = text(&args[1]);
                                return mk_err("DataError", format!("bad replacement '{}': the pattern has {} group{}, so there is no ${}",
                                    orig, groups, if groups != 1 { "s" } else { "" }, d), pos);
                            }
                            out.push_str(&format!("${{{d}}}"));
                        } else if c == '$' {
                            out.push_str("$$");
                        } else {
                            out.push(c);
                        }
                    }
                    Value::text(&re.replace_all(s, out.as_str()).replace('\u{0}', "$$"))
                }
                _ => return mk_err("Unsupported", format!("text method {name}"), pos),
            };
            Ok(r)
        }
        Value::List(l) => {
            let l = l.clone();
            match name {
                "contains" => {
                    let found = l.borrow().iter().any(|x| vm.eq(x, &args[0]));
                    Ok(Value::Bool(found))
                }
                "append" => {
                    l.borrow_mut().push(args.into_iter().next().unwrap_or(Value::None));
                    Ok(Value::None)
                }
                "filter" | "map" | "any" | "all" | "count" | "sort_by" => {
                    let items = l.borrow().clone();
                    let c = &args[0];
                    match name {
                        "filter" => {
                            let mut out = vec![];
                            for x in items {
                                if vm.closure(c, x.clone())?.truthy() {
                                    out.push(x);
                                }
                            }
                            Ok(Value::list(out))
                        }
                        "map" => {
                            let mut out = vec![];
                            for x in items {
                                out.push(vm.closure(c, x)?);
                            }
                            Ok(Value::list(out))
                        }
                        "any" => {
                            for x in items {
                                if vm.closure(c, x)?.truthy() {
                                    return Ok(Value::Bool(true));
                                }
                            }
                            Ok(Value::Bool(false))
                        }
                        "all" => {
                            for x in items {
                                if !vm.closure(c, x)?.truthy() {
                                    return Ok(Value::Bool(false));
                                }
                            }
                            Ok(Value::Bool(true))
                        }
                        "count" => {
                            let mut n = 0;
                            for x in items {
                                if vm.closure(c, x)?.truthy() {
                                    n += 1;
                                }
                            }
                            Ok(Value::num(n as f64))
                        }
                        _ => {
                            let mut keyed = vec![];
                            for x in items {
                                let k = vm.closure(c, x.clone())?;
                                keyed.push((k, x));
                            }
                            keyed.sort_by(|a, b| sort_key_cmp(vm, &a.0, &b.0));
                            *l.borrow_mut() = keyed.into_iter().map(|p| p.1).collect();
                            Ok(Value::None)
                        }
                    }
                }
                "is_empty" => Ok(Value::Bool(l.borrow().is_empty())),
                "first" | "last" => {
                    let b = l.borrow();
                    if b.is_empty() {
                        return mk_err("IndexError", format!("{name}() of an empty list"), pos);
                    }
                    Ok(if name == "first" { b[0].clone() } else { b[b.len() - 1].clone() })
                }
                "index_of" => {
                    let i = l.borrow().iter().position(|x| vm.eq(x, &args[0]));
                    Ok(Value::num(i.map(|i| i as f64).unwrap_or(-1.0)))
                }
                "remove_at" => {
                    let n = l.borrow().len();
                    let i = idx(&args[0], n, false, pos)?;
                    Ok(l.borrow_mut().remove(i))
                }
                "insert" => {
                    let n = l.borrow().len();
                    let i = idx(&args[0], n, true, pos)?;
                    l.borrow_mut().insert(i, args[1].clone());
                    Ok(Value::None)
                }
                "sort" => {
                    let mut items = l.borrow().clone();
                    items.sort_by(|a, b| sort_key_cmp(vm, a, b));
                    *l.borrow_mut() = items;
                    Ok(Value::None)
                }
                "reverse" => {
                    l.borrow_mut().reverse();
                    Ok(Value::None)
                }
                "clear" => {
                    l.borrow_mut().clear();
                    Ok(Value::None)
                }
                "slice" => {
                    let n = l.borrow().len();
                    let a = idx(&args[0], n, true, pos)?;
                    let b = if args.len() > 1 { idx(&args[1], n, true, pos)? } else { n };
                    Ok(Value::list(l.borrow()[a..a.max(b)].to_vec()))
                }
                "join" => {
                    let sep = text(&args[0]);
                    let parts: Vec<String> = l.borrow().iter().map(|x| match x {
                        Value::Text(t) => t.to_string(),
                        other => vm.fmt(other),
                    }).collect();
                    Ok(Value::text(&parts.join(&*sep)))
                }
                _ => mk_err("Unsupported", format!("list method {name}"), pos),
            }
        }
        Value::Map(m) => {
            let m = m.clone();
            match name {
                "keys" => Ok(Value::list(m.borrow().keys().map(|k| k.unkey()).collect())),
                "values" => Ok(Value::list(m.borrow().values().cloned().collect())),
                "has" => Ok(Value::Bool(m.borrow().contains_key(&args[0].key()))),
                "remove" => {
                    m.borrow_mut().shift_remove(&args[0].key());
                    Ok(Value::None)
                }
                "get" => Ok(m.borrow().get(&args[0].key()).cloned().unwrap_or_else(|| args[1].clone())),
                "is_empty" => Ok(Value::Bool(m.borrow().is_empty())),
                "put" => {
                    m.borrow_mut().insert(args[0].key(), args[1].clone());
                    Ok(Value::None)
                }
                _ => mk_err("Unsupported", format!("map method {name}"), pos),
            }
        }
        _ => mk_err_hint("Unsupported", format!("method {name}"), pos, ""),
    }
}
