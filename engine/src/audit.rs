//! The audit log: the same entries and the same SHA-256 hash chain as the Python engine
//! (each hash covers the previous hash and the entry as json.dumps(sort_keys=True)).

use sha2::{Digest, Sha256};

/// A value as Python would hold it in an audit entry.
#[allow(dead_code)]
#[derive(Clone, Debug)]
pub enum Py {
    None,
    Bool(bool),
    Int(i64),
    Float(f64),
    Str(String),
    List(Vec<Py>),
}

impl Py {
    pub fn s(v: &str) -> Py {
        Py::Str(v.to_string())
    }

    pub fn to_json(&self) -> serde_json::Value {
        match self {
            Py::None => serde_json::Value::Null,
            Py::Bool(b) => serde_json::json!(b),
            Py::Int(i) => serde_json::json!(i),
            Py::Float(f) => serde_json::json!(f),
            Py::Str(s) => serde_json::json!(s),
            Py::List(l) => serde_json::Value::Array(l.iter().map(|x| x.to_json()).collect()),
        }
    }

    /// Python's str() of the value.
    pub fn py_str(&self) -> String {
        match self {
            Py::None => "None".into(),
            Py::Bool(b) => if *b { "True".into() } else { "False".into() },
            Py::Int(i) => i.to_string(),
            Py::Float(f) => crate::value::py_repr(*f),
            Py::Str(s) => s.clone(),
            Py::List(l) => format!("[{}]", l.iter().map(|x| x.py_repr()).collect::<Vec<_>>().join(", ")),
        }
    }

    /// Python's repr() (used for items inside a list).
    fn py_repr(&self) -> String {
        match self {
            Py::Str(s) => {
                let q = if s.contains('\'') && !s.contains('"') { '"' } else { '\'' };
                let mut out = String::new();
                out.push(q);
                for c in s.chars() {
                    match c {
                        '\\' => out.push_str("\\\\"),
                        '\n' => out.push_str("\\n"),
                        '\r' => out.push_str("\\r"),
                        '\t' => out.push_str("\\t"),
                        c if c == q => {
                            out.push('\\');
                            out.push(c);
                        }
                        c if (c as u32) < 0x20 || c as u32 == 0x7f => out.push_str(&format!("\\x{:02x}", c as u32)),
                        c => out.push(c),
                    }
                }
                out.push(q);
                out
            }
            other => other.py_str(),
        }
    }

    /// json.dumps with the default ensure_ascii=True.
    fn json(&self, out: &mut String) {
        match self {
            Py::None => out.push_str("null"),
            Py::Bool(b) => out.push_str(if *b { "true" } else { "false" }),
            Py::Int(i) => out.push_str(&i.to_string()),
            Py::Float(f) => out.push_str(&if f.is_nan() { "NaN".into() } else if f.is_infinite() {
                if *f > 0.0 { "Infinity".into() } else { "-Infinity".into() }
            } else { crate::value::py_repr(*f) }),
            Py::Str(s) => json_ascii(s, out),
            Py::List(l) => {
                out.push('[');
                for (i, x) in l.iter().enumerate() {
                    if i > 0 {
                        out.push_str(", ");
                    }
                    x.json(out);
                }
                out.push(']');
            }
        }
    }
}

fn json_ascii(s: &str, out: &mut String) {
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
            c if (c as u32) < 0x20 || (c as u32) >= 0x80 => {
                let mut buf = [0u16; 2];
                for u in c.encode_utf16(&mut buf) {
                    out.push_str(&format!("\\u{:04x}", u));
                }
            }
            c => out.push(c),
        }
    }
    out.push('"');
}

pub struct Entry {
    pub fields: Vec<(String, Py)>, // seq, event, detail..., prev (insertion order)
    pub hash: String,
}

#[derive(Default)]
pub struct Audit {
    pub entries: Vec<Entry>,
}

fn hash_of(prev: &str, fields: &[(String, Py)]) -> String {
    let mut sorted: Vec<&(String, Py)> = fields.iter().collect();
    sorted.sort_by(|a, b| a.0.cmp(&b.0));
    let mut body = String::from("{");
    for (i, (k, v)) in sorted.iter().enumerate() {
        if i > 0 {
            body.push_str(", ");
        }
        json_ascii(k, &mut body);
        body.push_str(": ");
        v.json(&mut body);
    }
    body.push('}');
    let mut h = Sha256::new();
    h.update(prev.as_bytes());
    h.update(body.as_bytes());
    h.finalize().iter().map(|b| format!("{:02x}", b)).collect()
}

impl Audit {
    pub fn record(&mut self, event: &str, detail: Vec<(&str, Py)>) {
        let prev = self.entries.last().map(|e| e.hash.clone()).unwrap_or_else(|| "0".repeat(64));
        let mut fields: Vec<(String, Py)> = vec![("seq".into(), Py::Int(self.entries.len() as i64 + 1)), ("event".into(), Py::s(event))];
        for (k, v) in detail {
            match fields.iter_mut().find(|f| f.0 == k) {
                Some(f) => f.1 = v,
                None => fields.push((k.to_string(), v)),
            }
        }
        fields.push(("prev".into(), Py::Str(prev.clone())));
        let hash = hash_of(&prev, &fields);
        self.entries.push(Entry { fields, hash });
    }

    /// The last entry as the records database keeps it (without seq, prev and hash).
    pub fn last_body(&self) -> serde_json::Map<String, serde_json::Value> {
        let mut m = serde_json::Map::new();
        if let Some(e) = self.entries.last() {
            for (k, v) in &e.fields {
                if !["seq", "prev", "hash"].contains(&k.as_str()) {
                    m.insert(k.clone(), v.to_json());
                }
            }
        }
        m
    }

    pub fn verify(&self) -> bool {
        let mut prev = "0".repeat(64);
        for e in &self.entries {
            let p = e.fields.iter().find(|f| f.0 == "prev").map(|f| f.1.py_str()).unwrap_or_default();
            if p != prev || hash_of(&prev, &e.fields) != e.hash {
                return false;
            }
            prev = e.hash.clone();
        }
        true
    }

    /// The lines audit_log() prints.
    pub fn lines(&self) -> Vec<String> {
        self.entries.iter().map(|e| {
            let get = |k: &str| e.fields.iter().find(|f| f.0 == k).map(|f| f.1.py_str()).unwrap_or_default();
            let detail: Vec<String> = e.fields.iter()
                .filter(|f| !["seq", "event", "prev", "hash"].contains(&f.0.as_str()))
                .map(|f| format!("{}={}", f.0, f.1.py_str())).collect();
            format!("  #{} {}: {}  [{}]", get("seq"), get("event"), detail.join(", "), &e.hash[..12])
        }).collect()
    }
}
