//! Run-time values, units and the text form of values (exactly as the Python engine prints them).

use indexmap::IndexMap;
use std::cell::RefCell;
use std::collections::HashMap;
use std::rc::Rc;

/// Units of a number in written order, e.g. mL/kg/h = [(mL, 1), (kg, -1), (h, -1)].
/// `None` means a plain number.
pub type Units = Option<Rc<Vec<(u16, i8)>>>;

#[derive(Clone)]
pub struct Obj {
    pub uid: u64,
    pub class: u32,
    pub fields: RefCell<Vec<Option<Value>>>,
    pub deid: bool,
    /// The saved record's id (Referral/1, Child/3, ...), once it has one.
    pub rid: RefCell<Option<Rc<str>>>,
}

pub struct Closure {
    pub func: u32,
    pub captured: Vec<Value>,
}

#[derive(Clone)]
pub enum Value {
    None,
    Bool(bool),
    Num(f64, Units),
    Text(Rc<str>),
    List(Rc<RefCell<Vec<Value>>>),
    Map(Rc<RefCell<IndexMap<Key, Value>>>),
    Obj(Rc<Obj>),
    Enum(u32, u32),
    Closure(Rc<Closure>),
    Date(i32),
    Set(Rc<RefCell<Vec<Value>>>),
    Queue(Rc<RefCell<Vec<QEntry>>>),
    Code(Rc<str>, Rc<str>),
    Agent(u32),
    Proposal(Rc<RefCell<Proposal>>),
    /// consult(): the model's answer, its reason, and the model's name.
    Answer(Rc<(Value, String, String)>),
}

/// What an agent proposes; it waits inside the safety cage until a clinician signs it off.
pub struct Proposal {
    pub value: Value,
    pub trace: Value,
    pub source: String,
    pub status: String,
    pub violations: Vec<String>,
    pub signed_by: Option<String>,
    pub inputs: Vec<(String, Value)>,
    pub method: Option<String>,
    pub conflicts: Vec<String>,
    pub reviews: Vec<String>,
}

/// A queue entry: priority tier (0 with a priority, 1 without), priority, order added, value.
#[derive(Clone)]
pub struct QEntry {
    pub tier: u8,
    pub key: f64,
    pub seq: u64,
    pub value: Value,
}

/// Map keys: numbers by value (plain numbers only), text as it is.
#[derive(Clone, PartialEq, Eq, Hash)]
pub enum Key {
    None,
    Bool(bool),
    Num(u64),
    Text(Rc<str>),
    Enum(u32, u32),
    Date(i32),
    Code(Rc<str>, Rc<str>),
    Other(usize),
}

impl Value {
    pub fn num(v: f64) -> Value {
        Value::Num(v, None)
    }
    pub fn text(s: &str) -> Value {
        Value::Text(Rc::from(s))
    }
    pub fn list(v: Vec<Value>) -> Value {
        Value::List(Rc::new(RefCell::new(v)))
    }
    pub fn truthy(&self) -> bool {
        match self {
            Value::None => false,
            Value::Bool(b) => *b,
            Value::Num(v, _) => *v != 0.0,
            Value::Text(s) => !s.is_empty(),
            Value::List(l) => !l.borrow().is_empty(),
            Value::Map(m) => !m.borrow().is_empty(),
            Value::Set(x) => !x.borrow().is_empty(),
            Value::Queue(q) => !q.borrow().is_empty(),
            _ => true,
        }
    }
    pub fn key(&self) -> Key {
        match self {
            Value::None => Key::None,
            Value::Bool(b) => Key::Bool(*b),
            Value::Num(v, _) => Key::Num(if *v == 0.0 { 0f64.to_bits() } else { v.to_bits() }),
            Value::Text(s) => Key::Text(s.clone()),
            Value::Enum(a, b) => Key::Enum(*a, *b),
            Value::Date(d) => Key::Date(*d),
            Value::List(l) => Key::Other(Rc::as_ptr(l) as *const u8 as usize),
            Value::Map(m) => Key::Other(Rc::as_ptr(m) as *const u8 as usize),
            Value::Obj(o) => Key::Other(Rc::as_ptr(o) as *const u8 as usize),
            Value::Closure(c) => Key::Other(Rc::as_ptr(c) as *const u8 as usize),
            Value::Set(x) => Key::Other(Rc::as_ptr(x) as *const u8 as usize),
            Value::Queue(q) => Key::Other(Rc::as_ptr(q) as *const u8 as usize),
            Value::Code(a, b) => Key::Code(a.clone(), b.clone()),
            Value::Agent(a) => Key::Other(*a as usize),
            Value::Proposal(p) => Key::Other(Rc::as_ptr(p) as *const u8 as usize),
            Value::Answer(a) => Key::Other(Rc::as_ptr(a) as *const u8 as usize),
        }
    }
}

impl Key {
    pub fn unkey(&self) -> Value {
        match self {
            Key::None | Key::Other(_) => Value::None,
            Key::Bool(b) => Value::Bool(*b),
            Key::Num(b) => Value::num(f64::from_bits(*b)),
            Key::Text(s) => Value::Text(s.clone()),
            Key::Enum(a, b) => Value::Enum(*a, *b),
            Key::Date(d) => Value::Date(*d),
            Key::Code(a, b) => Value::Code(a.clone(), b.clone()),
        }
    }
}

// ---- units -----------------------------------------------------------------------------------

pub struct UnitTable {
    pub names: Vec<String>,
    pub ids: HashMap<String, u16>,
    pub scale: Vec<f64>,
    pub dims: Vec<Vec<(String, i32)>>,
}

impl UnitTable {
    pub fn from_json(j: &serde_json::Value) -> UnitTable {
        let mut t = UnitTable { names: vec![], ids: HashMap::new(), scale: vec![], dims: vec![] };
        if let Some(m) = j.as_object() {
            for (name, v) in m {
                let id = t.names.len() as u16;
                t.names.push(name.clone());
                t.ids.insert(name.clone(), id);
                t.scale.push(v[0].as_f64().unwrap_or(1.0));
                let mut d = vec![];
                if let Some(dm) = v[1].as_object() {
                    for (b, e) in dm {
                        d.push((b.clone(), e.as_i64().unwrap_or(0) as i32));
                    }
                }
                t.dims.push(d);
            }
        }
        t
    }

    pub fn parse(&self, j: &serde_json::Value) -> Units {
        let arr = j.as_array()?;
        if arr.is_empty() {
            return None;
        }
        let mut out = vec![];
        for p in arr {
            let name = p[0].as_str().unwrap_or("");
            let id = *self.ids.get(name)?;
            out.push((id, p[1].as_i64().unwrap_or(0) as i8));
        }
        Some(Rc::new(out))
    }

    pub fn dims_of(&self, u: &Units) -> Vec<(String, i32)> {
        let mut acc: Vec<(String, i32)> = vec![];
        if let Some(u) = u {
            for &(id, e) in u.iter() {
                for (b, be) in &self.dims[id as usize] {
                    if let Some(x) = acc.iter_mut().find(|x| &x.0 == b) {
                        x.1 += be * e as i32;
                    } else {
                        acc.push((b.clone(), be * e as i32));
                    }
                }
            }
        }
        acc.retain(|x| x.1 != 0);
        acc.sort();
        acc
    }

    pub fn scale_of(&self, u: &Units) -> f64 {
        let mut s = 1.0;
        if let Some(u) = u {
            for &(id, e) in u.iter() {
                s *= self.scale[id as usize].powi(e as i32);
            }
        }
        s
    }

    /// Convert a value from one unit to another of the same dimension.
    pub fn convert(&self, v: f64, from: &Units, to: &Units) -> Result<f64, String> {
        if same_units(from, to) {
            return Ok(v);
        }
        if self.dims_of(from) != self.dims_of(to) {
            return Err("incompatible units".into());
        }
        Ok(v * self.scale_of(from) / self.scale_of(to))
    }

    pub fn format(&self, u: &Units) -> String {
        let u = match u {
            None => return String::new(),
            Some(u) => u,
        };
        let part = |items: &Vec<(u16, i8)>| -> String {
            items
                .iter()
                .map(|&(n, e)| {
                    if e == 1 {
                        self.names[n as usize].clone()
                    } else {
                        format!("{}^{}", self.names[n as usize], e)
                    }
                })
                .collect::<Vec<_>>()
                .join("*")
        };
        let num: Vec<(u16, i8)> = u.iter().filter(|x| x.1 > 0).cloned().collect();
        let den: Vec<(u16, i8)> = u.iter().filter(|x| x.1 < 0).map(|&(n, e)| (n, -e)).collect();
        if num.is_empty() && den.is_empty() {
            return String::new();
        }
        if den.is_empty() {
            return part(&num);
        }
        let mut s = if num.is_empty() { "1".to_string() } else { part(&num) };
        for (n, e) in den {
            s.push('/');
            if e == 1 {
                s.push_str(&self.names[n as usize]);
            } else {
                s.push_str(&format!("{}^{}", self.names[n as usize], e));
            }
        }
        s
    }

    /// Multiply (sign 1) or divide (sign -1) units: the simplified units and a factor.
    pub fn combine(&self, a: &Units, b: &Units, sign: i32) -> (Units, f64) {
        if a.is_none() && b.is_none() {
            return (None, 1.0);
        }
        let empty: Vec<(u16, i8)> = vec![];
        let av = a.as_deref().unwrap_or(&empty);
        let bv = b.as_deref().unwrap_or(&empty);
        let mut out: Vec<(u16, i32)> = av.iter().map(|&(n, e)| (n, e as i32)).collect();
        for &(n, e) in bv {
            if let Some(x) = out.iter_mut().find(|x| x.0 == n) {
                x.1 += sign * e as i32;
            } else {
                out.push((n, sign * e as i32));
            }
        }
        out.retain(|x| x.1 != 0);
        let get = |v: &[(u16, i8)], n: u16| v.iter().find(|x| x.0 == n).map(|x| x.1 as i32).unwrap_or(0);
        let mut factor = 1.0;
        loop {
            let mut changed = false;
            let pos: Vec<u16> = out.iter().filter(|x| x.1 > 0).map(|x| x.0).collect();
            let neg: Vec<u16> = out.iter().filter(|x| x.1 < 0).map(|x| x.0).collect();
            'outer: for &p in &pos {
                for &q in &neg {
                    let same_side = (get(av, p) > 0 && get(av, q) < 0) || (sign * get(bv, p) > 0 && sign * get(bv, q) < 0);
                    if self.dims[p as usize] == self.dims[q as usize] && !same_side {
                        let op = out.iter().find(|x| x.0 == p).unwrap().1;
                        let oq = out.iter().find(|x| x.0 == q).unwrap().1;
                        let k = op.min(-oq);
                        factor *= (self.scale[p as usize] / self.scale[q as usize]).powi(k);
                        for x in out.iter_mut() {
                            if x.0 == p {
                                x.1 -= k;
                            } else if x.0 == q {
                                x.1 += k;
                            }
                        }
                        out.retain(|x| x.1 != 0);
                        changed = true;
                        break 'outer;
                    }
                }
            }
            if !changed {
                break;
            }
        }
        if out.is_empty() {
            (None, factor)
        } else {
            (Some(Rc::new(out.into_iter().map(|(n, e)| (n, e as i8)).collect())), factor)
        }
    }
}

pub fn same_units(a: &Units, b: &Units) -> bool {
    match (a, b) {
        (None, None) => true,
        (Some(x), Some(y)) => {
            Rc::ptr_eq(x, y) || (x.len() == y.len() && x.iter().all(|p| y.contains(p)))
        }
        _ => false,
    }
}

// ---- numbers as text --------------------------------------------------------------------------

/// Shortest round-trip digits and decimal exponent: 0.0125 -> ("125", -2).
fn shortest(v: f64) -> (String, i32) {
    let s = format!("{:e}", v.abs());
    let (mant, exp) = s.split_once('e').unwrap();
    (mant.replace('.', ""), exp.parse().unwrap())
}

/// Python's repr() of a float: 1.0, 0.1, 1e-05, 1e+16.
pub fn py_repr(v: f64) -> String {
    if v.is_nan() {
        return "nan".into();
    }
    if v.is_infinite() {
        return if v > 0.0 { "inf".into() } else { "-inf".into() };
    }
    let sign = if v.is_sign_negative() { "-" } else { "" };
    if v == 0.0 {
        return format!("{sign}0.0");
    }
    let (digits, exp) = shortest(v);
    if (-4..16).contains(&exp) {
        let n = digits.len() as i32;
        let body = if exp >= 0 {
            if n <= exp + 1 {
                format!("{}{}.0", digits, "0".repeat((exp + 1 - n) as usize))
            } else {
                format!("{}.{}", &digits[..(exp + 1) as usize], &digits[(exp + 1) as usize..])
            }
        } else {
            format!("0.{}{}", "0".repeat((-exp - 1) as usize), digits)
        };
        format!("{sign}{body}")
    } else {
        let m = if digits.len() > 1 { format!("{}.{}", &digits[..1], &digits[1..]) } else { digits };
        format!("{sign}{m}e{}{:02}", if exp < 0 { '-' } else { '+' }, exp.abs())
    }
}

/// Python's format(v, ".{p}g").
pub fn py_g(v: f64, p: usize) -> String {
    if v.is_nan() {
        return "nan".into();
    }
    if v.is_infinite() {
        return if v > 0.0 { "inf".into() } else { "-inf".into() };
    }
    if v == 0.0 {
        return if v.is_sign_negative() { "-0".into() } else { "0".into() };
    }
    let p = p.max(1);
    let s = format!("{:.*e}", p - 1, v);
    let (mant, exp) = s.split_once('e').unwrap();
    let exp: i32 = exp.parse().unwrap();
    let strip = |m: &str| -> String {
        if m.contains('.') {
            m.trim_end_matches('0').trim_end_matches('.').to_string()
        } else {
            m.to_string()
        }
    };
    if exp >= -4 && exp < p as i32 {
        let decimals = (p as i32 - 1 - exp).max(0) as usize;
        strip(&format!("{:.*}", decimals, v))
    } else {
        format!("{}e{}{:02}", strip(mant), if exp < 0 { '-' } else { '+' }, exp.abs())
    }
}

/// Python's round(v, n) (correctly rounded).
pub fn py_round(v: f64, n: usize) -> f64 {
    format!("{:.*}", n, v).parse().unwrap_or(v)
}

/// How Pulse prints a number: whole numbers without a point, others to 4 decimals.
pub fn fmt_num(v: f64) -> String {
    // drop float noise (0.0012499999999 is 0.00125), as the Python engine does
    let v = if v.is_finite() && v != 0.0 { format!("{:.11e}", v).parse::<f64>().unwrap_or(v) } else { v };
    let r = v.round();
    // float noise: 1000088.0000000001 is 1000088 (the same rule as the Python engine)
    let v = if v.is_finite() && r != v && (v - r).abs() <= 1e-9 * v.abs() { r } else { v };
    if v.is_finite() && v == v.trunc() && v.abs() < 1e15 {
        return format!("{}", v as i64);
    }
    if v.abs() < 1e-3 || v.abs() >= 1e6 {
        py_g(v, 4)
    } else {
        py_g(py_round(v, 4), 6)
    }
}

/// Round half up on the shortest decimal form, as people do on paper (2.5 -> 3, -2.5 -> -3).
pub fn round_half_up(v: f64, digits: i32) -> f64 {
    if !v.is_finite() || v == 0.0 {
        return v;
    }
    let neg = v < 0.0;
    let (ds, exp) = shortest(v);
    // value = 0.d1d2d3... * 10^(exp+1); keep digits up to position `digits` after the point
    let keep = exp + 1 + digits; // number of digits to keep
    let bytes: Vec<u8> = ds.bytes().map(|b| b - b'0').collect();
    if keep < 0 {
        return if neg { -0.0 } else { 0.0 };
    }
    let keep = keep as usize;
    if keep >= bytes.len() {
        return v;
    }
    let mut kept: Vec<u8> = bytes[..keep].to_vec();
    let mut e10 = exp + 1 - keep as i32; // value of last kept digit's place
    if bytes[keep] >= 5 {
        let mut i = kept.len();
        loop {
            if i == 0 {
                kept.insert(0, 1);
                break;
            }
            i -= 1;
            if kept[i] == 9 {
                kept[i] = 0;
            } else {
                kept[i] += 1;
                break;
            }
        }
    }
    if kept.is_empty() {
        return if neg { -0.0 } else { 0.0 };
    }
    let mut s: String = kept.iter().map(|d| (d + b'0') as char).collect();
    if s.is_empty() {
        s.push('0');
        e10 = 0;
    }
    let r: f64 = format!("{}e{}", s, e10).parse().unwrap_or(v);
    if neg {
        -r
    } else {
        r
    }
}

// ---- dates ------------------------------------------------------------------------------------

pub fn days_from_civil(y: i64, m: i64, d: i64) -> i32 {
    let y = if m <= 2 { y - 1 } else { y };
    let era = if y >= 0 { y } else { y - 399 } / 400;
    let yoe = y - era * 400;
    let mp = (m + 9) % 12;
    let doy = (153 * mp + 2) / 5 + d - 1;
    let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    (era * 146097 + doe - 719468) as i32
}

pub fn civil_from_days(z: i32) -> (i64, i64, i64) {
    let z = z as i64 + 719468;
    let era = if z >= 0 { z } else { z - 146096 } / 146097;
    let doe = z - era * 146097;
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    (if m <= 2 { y + 1 } else { y }, m, d)
}

/// Parse YYYY-MM-DD (as Python's date.fromisoformat does for this form).
pub fn parse_date(s: &str) -> Option<i32> {
    let b = s.as_bytes();
    let ok = |r: std::ops::Range<usize>| b[r].iter().all(|c| c.is_ascii_digit());
    let (y, m, d) = if b.len() == 10 && b[4] == b'-' && b[7] == b'-' && ok(0..4) && ok(5..7) && ok(8..10) {
        (s[0..4].parse::<i64>().ok()?, s[5..7].parse::<i64>().ok()?, s[8..10].parse::<i64>().ok()?)
    } else if b.len() == 8 && ok(0..8) {
        (s[0..4].parse::<i64>().ok()?, s[4..6].parse::<i64>().ok()?, s[6..8].parse::<i64>().ok()?)
    } else {
        return None;
    };
    if y < 1 || !(1..=12).contains(&m) || d < 1 || d > days_in_month(y, m) {
        return None;
    }
    Some(days_from_civil(y, m, d))
}

pub fn days_in_month(y: i64, m: i64) -> i64 {
    match m {
        1 | 3 | 5 | 7 | 8 | 10 | 12 => 31,
        4 | 6 | 9 | 11 => 30,
        _ => {
            if (y % 4 == 0 && y % 100 != 0) || y % 400 == 0 {
                29
            } else {
                28
            }
        }
    }
}

pub fn fmt_date(z: i32) -> String {
    let (y, m, d) = civil_from_days(z);
    format!("{:04}-{:02}-{:02}", y, m, d)
}
