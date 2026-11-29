//! Built-ins added in stage 2: JSON, files, sets and queues, HL7 v2 fields and pseudonyms.

use crate::value::*;
use crate::vm::{mk_err, PErr, Vm};
use sha2::{Digest, Sha256};
use std::rc::Rc;

type R<T> = Result<T, PErr>;

// ---- JSON (as Python's json.dumps with ensure_ascii=False) -----------------------------------

fn json_text(s: &str, out: &mut String) {
    out.push('"');
    for c in s.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            '\u{8}' => out.push_str("\\b"),
            '\u{c}' => out.push_str("\\f"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
}

fn json_int(v: f64) -> String {
    if v.abs() < 9.2e18 {
        format!("{}", v as i64)
    } else {
        format!("{:.0}", v)
    }
}

fn json_float(v: f64) -> String {
    if v.is_nan() {
        "NaN".into()
    } else if v.is_infinite() {
        if v > 0.0 { "Infinity".into() } else { "-Infinity".into() }
    } else {
        py_repr(v)
    }
}

fn plain_num(v: f64, bounded: bool) -> String {
    // 15 significant digits: drops float noise (7.000000000000001 is 7), as the Python engine does
    let v = if v.is_finite() && v != 0.0 { format!("{:.14e}", v).parse::<f64>().unwrap_or(v) } else { v };
    if v.is_finite() && v == v.trunc() && (!bounded || v.abs() < 9007199254740992.0) {
        json_int(v)
    } else {
        json_float(v)
    }
}

fn key_text(vm: &Vm, k: &Key) -> String {
    match k {
        Key::Num(b) => {
            let f = f64::from_bits(*b);
            if f == f.trunc() && f.is_finite() { json_int(f) } else { py_repr(f) }
        }
        Key::Text(t) => t.to_string(),
        Key::Bool(b) => if *b { "True".into() } else { "False".into() },
        Key::None => "None".into(),
        other => vm.fmt(&other.unkey()),
    }
}

/// `indent`: None for one line (", " and ": "), Some(n) for json.dumps(indent=n).
pub fn to_json(vm: &Vm, v: &Value, indent: Option<usize>, level: usize, out: &mut String) {
    let nl = |out: &mut String, lv: usize| {
        if let Some(n) = indent {
            out.push('\n');
            out.push_str(&" ".repeat(n * lv));
        }
    };
    let item_sep = if indent.is_some() { "," } else { ", " };
    match v {
        Value::None => out.push_str("null"),
        Value::Bool(b) => out.push_str(if *b { "true" } else { "false" }),
        Value::Num(x, u) => {
            if u.is_none() || vm.units().format(u).is_empty() && u.as_ref().map(|u| u.is_empty()).unwrap_or(true) {
                out.push_str(&plain_num(*x, true));
            } else {
                // {"value": 12, "unit": "mg"}
                let mut inner = vec![];
                inner.push(("value".to_string(), plain_num(*x, false)));
                let mut ut = String::new();
                json_text(&vm.units().format(u), &mut ut);
                inner.push(("unit".to_string(), ut));
                out.push('{');
                for (i, (k, val)) in inner.iter().enumerate() {
                    if i > 0 {
                        out.push_str(item_sep);
                    }
                    nl(out, level + 1);
                    json_text(k, out);
                    out.push_str(": ");
                    out.push_str(val);
                }
                nl(out, level);
                out.push('}');
            }
        }
        Value::Text(t) => json_text(t, out),
        Value::Enum(..) | Value::Date(_) | Value::Code(..) => json_text(&vm.fmt(v), out),
        Value::List(_) | Value::Set(_) | Value::Queue(_) => {
            let items: Vec<Value> = match v {
                Value::List(l) => l.borrow().clone(),
                Value::Set(x) => x.borrow().clone(),
                Value::Queue(q) => q.borrow().iter().map(|e| e.value.clone()).collect(),
                _ => vec![],
            };
            if items.is_empty() {
                out.push_str("[]");
                return;
            }
            out.push('[');
            for (i, x) in items.iter().enumerate() {
                if i > 0 {
                    out.push_str(item_sep);
                }
                nl(out, level + 1);
                to_json(vm, x, indent, level + 1, out);
            }
            nl(out, level);
            out.push(']');
        }
        Value::Map(m) => {
            let m = m.borrow();
            if m.is_empty() {
                out.push_str("{}");
                return;
            }
            out.push('{');
            for (i, (k, x)) in m.iter().enumerate() {
                if i > 0 {
                    out.push_str(item_sep);
                }
                nl(out, level + 1);
                json_text(&key_text(vm, k), out);
                out.push_str(": ");
                to_json(vm, x, indent, level + 1, out);
            }
            nl(out, level);
            out.push('}');
        }
        Value::Obj(o) => {
            let ci = &vm.p.classes[o.class as usize];
            let fields = o.fields.borrow();
            let present: Vec<(usize, &Value)> =
                fields.iter().enumerate().filter_map(|(i, f)| f.as_ref().map(|f| (i, f))).collect();
            if present.is_empty() {
                out.push_str("{}");
                return;
            }
            out.push('{');
            for (n, (i, x)) in present.iter().enumerate() {
                if n > 0 {
                    out.push_str(item_sep);
                }
                nl(out, level + 1);
                json_text(&ci.fields[*i].name, out);
                out.push_str(": ");
                to_json(vm, x, indent, level + 1, out);
            }
            nl(out, level);
            out.push('}');
        }
        Value::Closure(_) | Value::Agent(_) | Value::Proposal(_) | Value::Answer(_) => out.push_str("null"),
    }
}

// ---- files -------------------------------------------------------------------------------------

pub fn file_path(vm: &Vm, pos: u32, path: &str) -> String {
    let p = std::path::Path::new(path);
    if p.is_absolute() {
        return path.to_string();
    }
    let f = vm.file_of(pos);
    let base = std::path::Path::new(&f).parent().map(|b| b.to_path_buf()).unwrap_or_default();
    if base.as_os_str().is_empty() {
        path.to_string()
    } else {
        base.join(path).to_string_lossy().to_string()
    }
}

fn strerror(e: &std::io::Error) -> String {
    use std::io::ErrorKind::*;
    match e.kind() {
        NotFound => "No such file or directory".into(),
        PermissionDenied => "Permission denied".into(),
        _ => {
            let s = e.to_string();
            match s.find(" (os error") {
                Some(i) => s[..i].to_string(),
                None => s,
            }
        }
    }
}

pub fn read_text(vm: &Vm, pos: u32, path: &str) -> R<Value> {
    match std::fs::read(file_path(vm, pos, path)) {
        Ok(bytes) => {
            let s = String::from_utf8_lossy(&bytes);
            let s = s.strip_prefix('\u{feff}').unwrap_or(&s);
            Ok(Value::text(s))
        }
        Err(e) => mk_err("DataError", format!("cannot read {}: {}", path, strerror(&e)), pos),
    }
}

pub fn write_text(vm: &Vm, pos: u32, path: &str, content: &str, append: bool) -> R<Value> {
    use std::io::Write;
    let full = file_path(vm, pos, path);
    let r = std::fs::OpenOptions::new().write(true).create(true).append(append).truncate(!append).open(&full)
        .and_then(|mut f| f.write_all(content.as_bytes()));
    match r {
        Ok(()) => Ok(Value::None),
        Err(e) => mk_err("DataError", format!("cannot write {}: {}", path, strerror(&e)), pos),
    }
}

pub fn file_exists(vm: &Vm, pos: u32, path: &str) -> Value {
    Value::Bool(std::path::Path::new(&file_path(vm, pos, path)).exists())
}

// ---- HL7 v2 ------------------------------------------------------------------------------------

fn segments(msg: &str) -> Vec<String> {
    let t = msg.trim();
    let mut out = vec![];
    let mut cur = String::new();
    let mut it = t.chars().peekable();
    while let Some(c) = it.next() {
        if c == '\r' || c == '\n' {
            if c == '\r' && it.peek() == Some(&'\n') {
                it.next();
            }
            out.push(std::mem::take(&mut cur));
        } else {
            cur.push(c);
        }
    }
    out.push(cur);
    out.into_iter().filter(|s| !s.trim().is_empty()).collect()
}

fn separators(msg: &str) -> (String, String, String, String, String) {
    for seg in segments(msg) {
        let ch: Vec<char> = seg.chars().collect();
        if seg.starts_with("MSH") && ch.len() >= 8 {
            let enc: Vec<char> = ch[4..ch.len().min(8)].to_vec();
            let ss = if enc.len() > 3 { enc[3].to_string() } else { "&".into() };
            return (ch[3].to_string(), enc[0].to_string(), enc[1].to_string(), enc[2].to_string(), ss);
        }
    }
    ("|".into(), "^".into(), "~".into(), "\\".into(), "&".into())
}

fn unescape(text: &str, fs: &str, cs: &str, rs: &str, esc: &str, ss: &str) -> String {
    if !text.contains(esc) {
        return text.to_string();
    }
    let table: [(&str, &str); 6] = [("F", fs), ("S", cs), ("R", rs), ("E", esc), ("T", ss), (".br", "\n")];
    let mut out = String::new();
    let mut i = 0;
    while i < text.len() {
        let rest = &text[i..];
        let mut done = false;
        if rest.starts_with(esc) {
            for (code, rep) in table.iter() {
                let after = &rest[esc.len()..];
                if after.starts_with(code) && after[code.len()..].starts_with(esc) {
                    out.push_str(rep);
                    i += esc.len() * 2 + code.len();
                    done = true;
                    break;
                }
            }
        }
        if !done {
            let c = rest.chars().next().unwrap();
            out.push(c);
            i += c.len_utf8();
        }
    }
    out
}

pub fn hl7_segments(msg: &str, name: &str) -> Value {
    Value::list(segments(msg).into_iter().filter(|s| s.chars().take(3).collect::<String>() == name).map(|s| Value::text(&s)).collect())
}

fn parse_spec(spec: &str) -> Option<(String, usize, Option<usize>, Option<usize>)> {
    let b: Vec<char> = spec.chars().collect();
    if b.len() < 5 || !b[0].is_ascii_uppercase() || !(b[1].is_ascii_uppercase() || b[1].is_ascii_digit())
        || !(b[2].is_ascii_uppercase() || b[2].is_ascii_digit()) || b[3] != '-' {
        return None;
    }
    let name: String = b[..3].iter().collect();
    let rest: String = b[4..].iter().collect();
    let parts: Vec<&str> = rest.split('.').collect();
    if parts.is_empty() || parts.len() > 3 || parts.iter().any(|p| p.is_empty() || !p.chars().all(|c| c.is_ascii_digit())) {
        return None;
    }
    let n = parts[0].parse().ok()?;
    let c = parts.get(1).and_then(|p| p.parse().ok());
    let s = parts.get(2).and_then(|p| p.parse().ok());
    Some((name, n, c, s))
}

pub fn hl7_field(msg: &str, spec: &str, pos: u32) -> R<Value> {
    let (name, n, comp, sub) = match parse_spec(spec) {
        Some(x) => x,
        None => return mk_err("DataError", format!("'{}' is not an HL7 field like PID-5.1", spec), pos),
    };
    let (fs, cs, rs, esc, ss) = separators(msg);
    let found: Vec<String> = segments(msg).into_iter().filter(|s| s.chars().take(3).collect::<String>() == name).collect();
    if found.is_empty() {
        return Ok(Value::text(""));
    }
    let parts: Vec<&str> = found[0].split(fs.as_str()).collect();
    let idx = if name == "MSH" {
        if n == 1 {
            return Ok(Value::text(&fs));
        }
        if n == 2 {
            return Ok(Value::text(parts.get(1).copied().unwrap_or("")));
        }
        n - 1
    } else {
        n
    };
    if idx >= parts.len() || n < 1 {
        return Ok(Value::text(""));
    }
    let mut value = parts[idx].split(rs.as_str()).next().unwrap_or("").to_string();
    if let Some(c) = comp {
        let cp: Vec<&str> = value.split(cs.as_str()).collect();
        value = if c > 0 && c <= cp.len() { cp[c - 1].to_string() } else { String::new() };
        if let Some(sb) = sub {
            let sp: Vec<&str> = value.split(ss.as_str()).collect();
            value = if sb > 0 && sb <= sp.len() { sp[sb - 1].to_string() } else { String::new() };
        }
    }
    Ok(Value::text(&unescape(&value, &fs, &cs, &rs, &esc, &ss)))
}

// ---- pseudonyms (HMAC-SHA256, as the Python engine) ---------------------------------------------

pub fn pseudonym(text: &str) -> String {
    let key = std::env::var("PULSE_PSEUDONYM_KEY").unwrap_or_else(|_| "pulse-dev-key-not-for-production".into());
    let mut k = key.into_bytes();
    if k.len() > 64 {
        k = Sha256::digest(&k).to_vec();
    }
    k.resize(64, 0);
    let ipad: Vec<u8> = k.iter().map(|b| b ^ 0x36).collect();
    let opad: Vec<u8> = k.iter().map(|b| b ^ 0x5c).collect();
    let mut h = Sha256::new();
    h.update(&ipad);
    h.update(text.as_bytes());
    let inner = h.finalize();
    let mut h = Sha256::new();
    h.update(&opad);
    h.update(inner);
    let hex: String = h.finalize().iter().map(|b| format!("{:02x}", b)).collect();
    format!("anon-{}", &hex[..10])
}

// ---- sets and queues -------------------------------------------------------------------------------

pub fn new_set(vm: &Vm, items: Option<&Value>) -> Value {
    let mut out: Vec<Value> = vec![];
    if let Some(Value::List(l)) = items {
        for x in l.borrow().iter() {
            if !out.iter().any(|y| vm.eq(x, y)) {
                out.push(x.clone());
            }
        }
    }
    Value::Set(Rc::new(std::cell::RefCell::new(out)))
}

pub fn set_method(vm: &mut Vm, name: &str, s: &Rc<std::cell::RefCell<Vec<Value>>>, args: &[Value], pos: u32) -> R<Value> {
    match name {
        "add" => {
            let x = args[0].clone();
            let present = s.borrow().iter().any(|y| vm.eq(&x, y));
            if !present {
                s.borrow_mut().push(x);
            }
            Ok(Value::None)
        }
        "contains" => Ok(Value::Bool(s.borrow().iter().any(|y| vm.eq(&args[0], y)))),
        "remove" => {
            let keep: Vec<Value> = s.borrow().iter().filter(|y| !vm.eq(&args[0], y)).cloned().collect();
            *s.borrow_mut() = keep;
            Ok(Value::None)
        }
        "values" => Ok(Value::list(s.borrow().clone())),
        "is_empty" => Ok(Value::Bool(s.borrow().is_empty())),
        _ => mk_err("Unsupported", format!("set method {name}"), pos),
    }
}

pub fn queue_method(vm: &mut Vm, name: &str, q: &Rc<std::cell::RefCell<Vec<QEntry>>>, args: &[Value],
                    kw: &[(String, Value)], pos: u32) -> R<Value> {
    match name {
        "push" => {
            let (tier, key) = match kw.iter().find(|k| k.0 == "priority") {
                Some((_, p)) => match vm.enum_index(p) {
                    Some(i) => (0u8, i),
                    None => (0u8, match p { Value::Num(x, _) => *x, _ => 0.0 }),
                },
                None => (1u8, 0.0),
            };
            let seq = q.borrow().iter().map(|e| e.seq).max().unwrap_or(0) + 1;
            let mut b = q.borrow_mut();
            b.push(QEntry { tier, key, seq, value: args[0].clone() });
            b.sort_by(|a, c| (a.tier, a.key, a.seq).partial_cmp(&(c.tier, c.key, c.seq)).unwrap_or(std::cmp::Ordering::Equal));
            Ok(Value::None)
        }
        "pop" | "peek" => {
            if q.borrow().is_empty() {
                return crate::vm::mk_err_hint("IndexError", format!("{name}() of an empty queue"), pos, "check q.is_empty() first");
            }
            if name == "pop" {
                Ok(q.borrow_mut().remove(0).value)
            } else {
                Ok(q.borrow()[0].value.clone())
            }
        }
        "values" => Ok(Value::list(q.borrow().iter().map(|e| e.value.clone()).collect())),
        "is_empty" => Ok(Value::Bool(q.borrow().is_empty())),
        _ => mk_err("Unsupported", format!("queue method {name}"), pos),
    }
}

// ---- clinical codes ---------------------------------------------------------------------------------

fn full(pat: &str, t: &str) -> bool {
    regex::Regex::new(&format!("^(?:{pat})$")).map(|r| r.is_match(t)).unwrap_or(false)
}

fn luhn_digit(digits: &str) -> u32 {
    let mut total = 0;
    for (i, ch) in digits.chars().rev().enumerate() {
        let mut d = ch.to_digit(10).unwrap_or(0);
        if i % 2 == 0 {
            d *= 2;
            if d > 9 {
                d -= 9;
            }
        }
        total += d;
    }
    (10 - total % 10) % 10
}

const V_D: [[usize; 10]; 10] = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5], [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
    [3, 4, 0, 1, 2, 8, 9, 5, 6, 7], [4, 0, 1, 2, 3, 9, 5, 6, 7, 8], [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
    [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3], [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
    [9, 8, 7, 6, 5, 4, 3, 2, 1, 0]];
const V_P: [[usize; 10]; 8] = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4], [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
    [8, 9, 1, 6, 0, 4, 3, 5, 2, 7], [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
    [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 3, 2, 5, 8]];

fn verhoeff_ok(n: &str) -> bool {
    let mut c = 0;
    for (i, ch) in n.chars().rev().enumerate() {
        c = V_D[c][V_P[i % 8][ch.to_digit(10).unwrap_or(0) as usize]];
    }
    c == 0
}

const ICD10: &str = r"[A-Z][0-9][0-9A-Z](\.[0-9A-Z]{1,4})?";

fn code_problem(system: &str, t: &str) -> Option<String> {
    match system {
        "ICD10" => {
            if !full(ICD10, t) {
                return Some(format!("'{t}' is not an ICD-10 code (a letter, two characters, then an optional '.' part, e.g. J18.9)"));
            }
            None
        }
        "ICD11" => {
            let c = "[0-9A-HJ-NP-Z]";
            let stem = format!(r"{c}[A-HJ-NP-Z][0-9]{c}(\.{c}{{1,2}})?");
            let ext = format!(r"X[A-HJ-NP-Z]{c}{{1,4}}");
            if !full(&format!("{stem}([&/]({stem}|{ext}))*"), t) {
                let mut hint = if t.contains('I') || t.contains('O') { " (ICD-11 never uses the letters I or O)".to_string() } else { String::new() };
                if full(ICD10, t) {
                    hint = format!("; {t} looks like ICD-10: write ICD10(\"{t}\")");
                }
                return Some(format!("'{t}' is not an ICD-11 code (4 characters: a digit or letter, a letter, a digit, a digit or letter, then an optional '.' part, e.g. 1F40.0 or CA40){hint}"));
            }
            None
        }
        "LOINC" => {
            if !full(r"[0-9]{1,7}-[0-9]", t) {
                return Some(format!("'{t}' is not a LOINC code (digits, '-', check digit, e.g. 8310-5)"));
            }
            let (num, chk) = t.split_once('-').unwrap();
            let want = luhn_digit(num);
            if chk.parse::<u32>().ok() != Some(want) {
                return Some(format!("LOINC {t} has the wrong check digit (expected {num}-{want}): mistyped?"));
            }
            None
        }
        "SNOMED" => {
            if !full(r"[0-9]{6,18}", t) {
                return Some(format!("'{t}' is not a SNOMED CT identifier (6 to 18 digits, e.g. 38341003)"));
            }
            if !verhoeff_ok(t) {
                return Some(format!("SNOMED CT {t} fails its check digit: mistyped?"));
            }
            None
        }
        _ => Some(format!("unknown code system {system}")),
    }
}

pub fn make_code(system: &str, text: &str, pos: u32) -> R<Value> {
    let t = if system == "ICD10" || system == "ICD11" { text.trim().to_uppercase() } else { text.trim().to_string() };
    if let Some(why) = code_problem(system, &t) {
        return mk_err("DataError", why, pos);
    }
    Ok(Value::Code(Rc::from(system), Rc::from(t.as_str())))
}
