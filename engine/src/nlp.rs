//! Medical text tools, ported from pulse/nlp.py with the same regular expressions:
//! extract() measurements, mentions() with negation, and redact().

use crate::value::{py_g, py_repr, py_round};
use regex::{Captures, Regex};
use std::sync::OnceLock;

const NUM: &str = r"(\d+(?:\.\d+)?)";

fn measures() -> &'static Vec<(&'static str, Vec<Regex>)> {
    static M: OnceLock<Vec<(&'static str, Vec<Regex>)>> = OnceLock::new();
    M.get_or_init(|| {
        let r = |p: String| Regex::new(&format!("(?i){p}")).unwrap();
        vec![
            ("temperature", vec![r(format!(r"\b(?:t|temp|temperature)\b[\s:=]*(?:of\s+)?{NUM}\s*(°?\s?[cf]|deg\s?[cf]|celsius|fahrenheit)?\b"))]),
            ("heart_rate", vec![r(format!(r"\b(?:hr|heart\s+rate|pulse|p)\b[\s:=]*(?:of\s+)?{NUM}\s*(bpm|/min|beats/min)?"))]),
            ("resp_rate", vec![r(format!(r"\b(?:rr|resp(?:iratory)?(?:\s+rate)?|resps)\b[\s:=]*(?:of\s+)?{NUM}\s*(/min|breaths/min|bpm)?"))]),
            ("spo2", vec![r(format!(r"\b(?:spo2|sp02|sats?|o2\s+sats?|oxygen\s+saturation|saturation)\b[\s:=]*(?:of\s+)?{NUM}\s*(%)?"))]),
            ("weight", vec![r(format!(r"\b(?:wt|weight|weighs|weighing)\b[\s:=]*(?:of\s+)?{NUM}\s*(kg|g|lb|lbs)\b"))]),
            ("height", vec![r(format!(r"\b(?:ht|height|length)\b[\s:=]*(?:of\s+)?{NUM}\s*(cm|m)\b"))]),
            ("glucose", vec![r(format!(r"\b(?:rbs|fbs|glucose|blood\s+sugar|bg)\b[\s:=]*(?:of\s+)?{NUM}\s*(mmol/l|mg/dl)?"))]),
            ("age", vec![
                r(format!(r"\b{NUM}\s*(?:-|\s)?(?:year|yr)s?(?:\s|-)?old\b")),
                r(format!(r"\b{NUM}\s*(?:yo|y/o|yrs?)\b")),
                r(format!(r"\baged?\s+{NUM}\b")),
            ]),
            ("age_months", vec![
                r(format!(r"\b{NUM}\s*(?:-|\s)?(?:month|mo)s?(?:\s|-)?old\b")),
                r(format!(r"\b{NUM}\s*(?:mo|mos|months?)\b")),
            ]),
        ]
    })
}

fn bp() -> &'static Regex {
    static R: OnceLock<Regex> = OnceLock::new();
    R.get_or_init(|| Regex::new(r"(?i)\b(?:bp|blood\s+pressure)\b[\s:=]*(?:of\s+)?(\d{2,3})\s*/\s*(\d{2,3})").unwrap())
}

fn unit_text(u: &str) -> String {
    match u {
        "c" | "°c" | "° c" | "degc" | "deg c" | "celsius" => "degC",
        "f" | "°f" | "° f" | "degf" | "deg f" | "fahrenheit" => "degF",
        "bpm" | "/min" | "beats/min" | "breaths/min" => "bpm",
        "%" => "percent",
        "lb" | "lbs" => "lb",
        "mmol/l" => "mmol/L",
        "mg/dl" => "mg/dL",
        other => other,
    }
    .to_string()
}

/// The first value for a field in the text, as Pulse text like "38.9 degC".
pub fn measurement(text: &str, field: &str) -> Option<String> {
    let key = match field {
        "pulse" => "heart_rate",
        "respiratory_rate" => "resp_rate",
        "systolic_bp" => "systolic",
        "diastolic_bp" => "diastolic",
        "oxygen_saturation" | "sats" => "spo2",
        other => other,
    };
    if key == "systolic" || key == "diastolic" {
        let m = bp().captures(text)?;
        return Some(format!("{} mmHg", &m[if key == "systolic" { 1 } else { 2 }]));
    }
    let pats = measures().iter().find(|(k, _)| *k == key)?;
    for re in &pats.1 {
        let m = match re.captures(text) {
            Some(m) => m,
            None => continue,
        };
        let value: f64 = m[1].parse().unwrap_or(0.0);
        let unit = m.get(2).map(|u| u.as_str().trim().to_lowercase()).unwrap_or_default();
        let unit = unit_text(&unit);
        if unit == "degF" || (key == "temperature" && unit.is_empty() && value > 45.0) {
            return Some(format!("{} degC", py_repr(py_round((value - 32.0) * 5.0 / 9.0, 2))));
        }
        if unit == "lb" {
            return Some(format!("{} kg", py_repr(py_round(value * 0.45359237, 3))));
        }
        if unit == "mg/dL" && key == "glucose" {
            return Some(format!("{} mmol/L", py_repr(py_round(value / 18.016, 2))));
        }
        if key == "age" || key == "age_months" {
            return Some(py_g(value, 6));
        }
        return Some(format!("{} {}", py_g(value, 6), unit).trim().to_string());
    }
    None
}

const NEG_BEFORE: &str = r"(?:no|not|denies|denied|deny|without|negative\s+for|absence\s+of|free\s+of|ruled\s+out|rules\s+out|r/o|nil|never|resolved)";
const NEG_AFTER: &str = r"(?:absent|denied|ruled\s+out|not\s+present|negative|resolved)";

fn neg_res() -> &'static (Regex, Regex, Regex) {
    static R: OnceLock<(Regex, Regex, Regex)> = OnceLock::new();
    R.get_or_init(|| {
        (
            Regex::new(r"(?i)[.;\n]|\bbut\b|\bhowever\b|\bexcept\b").unwrap(),
            Regex::new(&format!(r"(?i)\b{NEG_BEFORE}\b(?:[\s,/]+(?:or|nor|and)?[\s,]*[\w-]+){{0,5}}[\s,/]*$")).unwrap(),
            Regex::new(&format!(r"(?i)^\s*(?:is|was|are|were)?\s*{NEG_AFTER}\b")).unwrap(),
        )
    })
}

/// "present", "absent" or "not mentioned" for a finding in free text.
pub fn mentions(text: &str, term: &str) -> String {
    let t = regex::escape(term.trim()).replace(' ', r"\s+");
    let re = match Regex::new(&format!(r"(?i)\b{t}\b")) {
        Ok(r) => r,
        Err(_) => return "not mentioned".into(),
    };
    let (split, before_re, after_re) = neg_res();
    let mut found = false;
    for sentence in split.split(text) {
        for m in re.find_iter(sentence) {
            found = true;
            let before = &sentence[..m.start()];
            let after = &sentence[m.end()..];
            if before_re.is_match(before) || after_re.is_match(after) {
                continue;
            }
            return "present".into();
        }
    }
    if found { "absent".into() } else { "not mentioned".into() }
}

const TITLES: &str = r"(?:Mr|Mrs|Ms|Miss|Mx|Dr|Prof|Master|Madam|Nurse|Sister|Auntie|Uncle|Baby|Mother|Father)";

fn patterns() -> &'static Vec<(&'static str, Regex)> {
    static P: OnceLock<Vec<(&'static str, Regex)>> = OnceLock::new();
    P.get_or_init(|| {
        vec![
            ("EMAIL", Regex::new(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b").unwrap()),
            ("PHONE", Regex::new(r"(?:\+\d{1,3}[\s-]?)?(?:(?:\(\d{2,4}\)|\d{2,4})[\s-]?){2,4}\d{3,4}\b").unwrap()),
            ("DATE", Regex::new(concat!(
                r"(?i)\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}\b|",
                r"\b\d{1,2}(?:st|nd|rd|th)?\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+\d{2,4}\b|",
                r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{2,4}\b")).unwrap()),
            ("ID", Regex::new(r"(?i)\b(?:MRN|NHIS|ID|Folder|Hosp(?:ital)?\s*(?:No|Number))\s*(?:no\.?|number|#)?\s*[:#]?\s*[A-Z0-9-]{3,}\b").unwrap()),
            ("ID", Regex::new(r"\b[A-Z]{2,6}-\d{3,}\b").unwrap()),
            ("NAME", Regex::new(&format!(r"\b{TITLES}\.?\s+[A-Z][a-z]+(?:[\s-][A-Z][a-z]+)?")).unwrap()),
            ("NAME", Regex::new(r"\b(?:named|called|name\s+is|patient\s+is)\s+[A-Z][a-z]+(?:\s[A-Z][a-z]+)?").unwrap()),
        ]
    })
}

fn bump(counts: &mut Vec<(String, usize)>, label: &str, k: usize) {
    if k == 0 {
        return;
    }
    match counts.iter_mut().find(|c| c.0 == label) {
        Some(c) => c.1 += k,
        None => counts.push((label.to_string(), k)),
    }
}

/// Free text with identifying details replaced by [NAME], [PHONE], ...; plus counts.
pub fn redact(text: &str, names: &[String]) -> (String, Vec<(String, usize)>) {
    let mut counts = vec![];
    let mut out = text.to_string();
    for name in names {
        let mut parts = vec![name.clone()];
        parts.extend(name.split_whitespace().filter(|p| p.chars().count() > 2).map(|p| p.to_string()));
        for part in parts {
            let re = match Regex::new(&format!(r"(?i)\b{}\b", regex::escape(&part))) {
                Ok(r) => r,
                Err(_) => continue,
            };
            let k = re.find_iter(&out).count();
            out = re.replace_all(&out, "[NAME]").into_owned();
            bump(&mut counts, "NAME", k);
        }
    }
    let lead = Regex::new(r"(?i)^(?:named|called|name\s+is|patient\s+is)").unwrap();
    let tail = Regex::new(r"\s+[A-Z][a-z]+(?:\s[A-Z][a-z]+)?$").unwrap();
    for (label, pat) in patterns() {
        let mut k = 0;
        let replaced = pat.replace_all(&out, |m: &Captures| {
            k += 1;
            let g = &m[0];
            if *label == "NAME" && !g.chars().next().map(|c| c.is_uppercase()).unwrap_or(false) && g.contains(' ') {
                let keep = g.split_whitespace().next().unwrap_or("");
                return format!("{keep} [NAME]");
            }
            if *label == "NAME" && lead.is_match(g) {
                return tail.replace(g, " [NAME]").into_owned();
            }
            format!("[{label}]")
        });
        out = replaced.into_owned();
        bump(&mut counts, label, k);
    }
    (out, counts)
}
