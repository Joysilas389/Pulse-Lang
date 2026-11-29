//! The virtual machine: runs bytecode with the same results and errors as the Python engine.

use crate::compile::{BinOp, Handler, Op, Program};
use crate::value::*;
use indexmap::IndexMap;
use std::cell::RefCell;
use std::collections::HashMap;
use std::io::Write;
use std::rc::Rc;

pub const MAX_LOOP: f64 = 10_000_000.0;
const MAX_DEPTH: usize = 201; // the main program + 200 nested calls, as in the Python engine (MAX_CALL_DEPTH)
const CATCHABLE: &[&str] = &["Thrown", "DataError", "KeyError", "IndexError", "ArithmeticError", "ModelError", "TransitionError"];

pub struct PErr {
    pub kind: String,
    pub msg: String,
    pub pos: u32,
    pub hint: Option<String>,
}

type R<T> = Result<T, PErr>;

fn err<T>(kind: &str, msg: String, pos: u32) -> R<T> {
    Err(PErr { kind: kind.into(), msg, pos, hint: None })
}

fn err_hint<T>(kind: &str, msg: String, pos: u32, hint: &str) -> R<T> {
    Err(PErr { kind: kind.into(), msg, pos, hint: Some(hint.into()) })
}

fn internal<T>(msg: &str) -> R<T> {
    Err(PErr { kind: "InternalError".into(), msg: msg.into(), pos: u32::MAX, hint: None })
}

pub struct Rng {
    s: [u64; 4],
}

impl Rng {
    pub fn new(seed: u64) -> Rng {
        let mut r = Rng { s: [0; 4] };
        r.seed(seed);
        r
    }
    pub fn seed(&mut self, seed: u64) {
        let mut x = seed;
        for i in 0..4 {
            x = x.wrapping_add(0x9E3779B97F4A7C15);
            let mut z = x;
            z = (z ^ (z >> 30)).wrapping_mul(0xBF58476D1CE4E5B9);
            z = (z ^ (z >> 27)).wrapping_mul(0x94D049BB133111EB);
            self.s[i] = z ^ (z >> 31);
        }
    }
    fn next64(&mut self) -> u64 {
        let s = &mut self.s;
        let result = s[1].wrapping_mul(5).rotate_left(7).wrapping_mul(9);
        let t = s[1] << 17;
        s[2] ^= s[0];
        s[3] ^= s[1];
        s[1] ^= s[2];
        s[0] ^= s[3];
        s[2] ^= t;
        s[3] = s[3].rotate_left(45);
        result
    }
    fn below(&mut self, n: u64) -> u64 {
        let limit: u128 = (1u128 << 64) - ((1u128 << 64) % n as u128);
        loop {
            let r = self.next64();
            if (r as u128) < limit {
                return r % n;
            }
        }
    }
}

pub struct Vm {
    pub p: Program,
    globals: Vec<Value>,
    stack: Vec<Value>,
    pub out: Box<dyn Write>,
    pub silent: bool,
    rng: Rng,
    limits: HashMap<(u32, u32), (Value, Value)>,
    depth: usize,
    clock: f64,
    pub audit: crate::audit::Audit,
    uid: u64,
    pub last_trace: Value,
    pub violations: Option<Vec<Value>>,
    pub current: Option<(String, Units)>,
    pub history: Vec<Dose>,
    pub event_values: Vec<Vec<Value>>,
    pub emit_depth: usize,
    pub alerts: Vec<Value>,
    pub referrals: Vec<Value>,
    pub store_open: bool,
    /// The time of the last FHIR bundle of patients loaded (clock zero for export_fhir).
    pub fhir_base: Option<String>,
    /// When the run started: whole seconds since 1970 (UTC), as in Python.
    pub started: f64,
}

/// A dose that was given: which agent action proposed it, for whom, how much, and when.
pub struct Dose {
    pub source: String,
    pub patient: Option<u64>,
    pub rid: Option<String>,
    pub value: Value,
    pub time: f64,
    pub by: Option<String>,
    pub trace: Option<String>,
}

impl Vm {
    pub fn new(p: Program, out: Box<dyn Write>) -> Vm {
        let n = p.global_names.len();
        let seed = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_nanos() as u64).unwrap_or(1);
        Vm { p, globals: vec![Value::None; n], stack: Vec::with_capacity(1024), out, silent: false, rng: Rng::new(seed), limits: HashMap::new(), depth: 0, clock: 0.0, audit: Default::default(),
             uid: 0, last_trace: Value::None, violations: None, current: None, history: vec![],
             event_values: vec![], emit_depth: 0, alerts: vec![], referrals: vec![], store_open: false, fhir_base: None,
             started: std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs() as f64).unwrap_or(0.0) }
    }

    pub fn next_uid(&mut self) -> u64 {
        self.uid += 1;
        self.uid
    }

    pub fn init_globals(&mut self) -> R<()> {
        let gi = self.p.global_init;
        self.call(gi, vec![])?;
        Ok(())
    }

    // ---- printing --------------------------------------------------------------------------

    pub fn fmt(&self, v: &Value) -> String {
        match v {
            Value::None => "none".into(),
            Value::Bool(b) => if *b { "true".into() } else { "false".into() },
            Value::Num(x, u) => {
                let us = self.p.units.format(u);
                if us.is_empty() { fmt_num(*x) } else { format!("{} {}", fmt_num(*x), us).trim_end().to_string() }
            }
            Value::Text(s) => s.to_string(),
            Value::List(l) => format!("[{}]", l.borrow().iter().map(|x| self.fmt(x)).collect::<Vec<_>>().join(", ")),
            Value::Map(m) => format!(
                "{{{}}}",
                m.borrow().iter().map(|(k, x)| format!("{}: {}", self.fmt_key(k), self.fmt(x))).collect::<Vec<_>>().join(", ")
            ),
            Value::Obj(o) => {
                let ci = &self.p.classes[o.class as usize];
                let fields = o.fields.borrow();
                let mut parts = vec![];
                for (i, f) in ci.fields.iter().enumerate() {
                    if let Some(Some(val)) = fields.get(i) {
                        parts.push(format!("{}: {}", f.name, if f.confidential { "<redacted>".to_string() } else { self.fmt(val) }));
                    }
                }
                let prefix = if o.deid { format!("Deidentified<{}>", ci.name) } else { ci.name.clone() };
                format!("{}({})", prefix, parts.join(", "))
            }
            Value::Enum(e, i) => self.p.enums[*e as usize].1[*i as usize].clone(),
            Value::Closure(_) => "<function>".into(),
            Value::Date(d) => fmt_date(*d),
            Value::Set(x) => format!("{{{}}}", x.borrow().iter().map(|v| self.fmt(v)).collect::<Vec<_>>().join(", ")),
            Value::Code(_, c) => c.to_string(),
            Value::Queue(q) => format!("Queue[{}]", q.borrow().iter().map(|e| self.fmt(&e.value)).collect::<Vec<_>>().join(", ")),
            Value::Agent(a) => format!("<agent {}>", self.p.agents[*a as usize].name),
            Value::Answer(a) => format!("ModelAnswer({}, reason: \"{}\")", self.fmt(&a.0), a.1),
            Value::Proposal(p) => {
                let p = p.borrow();
                let mut s = format!("Proposal({}, status: {}, because: \"{}\"", self.fmt(&p.value), p.status, self.trace_str(&p.trace));
                if !p.violations.is_empty() {
                    s.push_str(&format!(", violations: [{}]", p.violations.join(", ")));
                }
                if !p.conflicts.is_empty() {
                    s.push_str(&format!(", conflicts: [{}]", p.conflicts.join(", ")));
                }
                s.push(')');
                s
            }
        }
    }

    fn fmt_key(&self, k: &Key) -> String {
        match k {
            Key::Num(b) => py_repr(f64::from_bits(*b)),
            other => self.fmt(&other.unkey()),
        }
    }

    // ---- equality and arithmetic ------------------------------------------------------------

    pub fn si(&self, v: f64, u: &Units) -> f64 {
        if u.is_none() { v } else { v * self.p.units.scale_of(u) }
    }

    pub fn equal(&self, a: &Value, b: &Value) -> bool {
        match (a, b) {
            (Value::Num(x, ux), Value::Num(y, uy)) => {
                let (x, y) = (self.si(*x, ux), self.si(*y, uy));
                (x - y).abs() <= 1e-12 * x.abs().max(y.abs())
            }
            _ => self.py_eq(a, b),
        }
    }

    /// Python == (used inside lists and maps: numbers must match exactly, with the same units).
    fn py_eq(&self, a: &Value, b: &Value) -> bool {
        match (a, b) {
            (Value::None, Value::None) => true,
            (Value::Bool(x), Value::Bool(y)) => x == y,
            (Value::Num(x, ux), Value::Num(y, uy)) => x == y && same_units(ux, uy),
            (Value::Text(x), Value::Text(y)) => x == y,
            (Value::List(x), Value::List(y)) => {
                Rc::ptr_eq(x, y) || {
                    let (x, y) = (x.borrow(), y.borrow());
                    x.len() == y.len() && x.iter().zip(y.iter()).all(|(p, q)| self.py_eq(p, q))
                }
            }
            (Value::Map(x), Value::Map(y)) => {
                Rc::ptr_eq(x, y) || {
                    let (x, y) = (x.borrow(), y.borrow());
                    x.len() == y.len() && x.iter().all(|(k, v)| y.get(k).map(|w| self.py_eq(v, w)).unwrap_or(false))
                }
            }
            (Value::Obj(x), Value::Obj(y)) => Rc::ptr_eq(x, y),
            (Value::Enum(a1, b1), Value::Enum(a2, b2)) => a1 == a2 && b1 == b2,
            (Value::Date(x), Value::Date(y)) => x == y,
            (Value::Closure(x), Value::Closure(y)) => Rc::ptr_eq(x, y),
            (Value::Set(x), Value::Set(y)) => Rc::ptr_eq(x, y),
            (Value::Code(a, b), Value::Code(c, d)) => a == c && b == d,
            (Value::Queue(x), Value::Queue(y)) => Rc::ptr_eq(x, y),
            (Value::Agent(x), Value::Agent(y)) => x == y,
            (Value::Answer(x), Value::Answer(y)) => Rc::ptr_eq(x, y),
            (Value::Proposal(x), Value::Proposal(y)) => Rc::ptr_eq(x, y),
            _ => false,
        }
    }

    fn convert(&self, v: f64, from: &Units, to: &Units, pos: u32) -> R<f64> {
        self.p.units.convert(v, from, to).or_else(|m| err("UnitError", m, pos))
    }

    fn binop(&mut self, op: BinOp, a: Value, b: Value, pos: u32) -> R<Value> {
        // fast path: plain numbers
        if let (Value::Num(x, None), Value::Num(y, None)) = (&a, &b) {
            let (x, y) = (*x, *y);
            return Ok(match op {
                BinOp::Add => Value::num(x + y),
                BinOp::Sub => Value::num(x - y),
                BinOp::Mul => Value::num(x * y),
                BinOp::Div => {
                    if y == 0.0 {
                        return err("ArithmeticError", "division by zero".into(), pos);
                    }
                    Value::num(x / y)
                }
                BinOp::Mod => {
                    if y == 0.0 {
                        return err("ArithmeticError", "remainder by zero".into(), pos);
                    }
                    Value::num(py_mod(x, y))
                }
                BinOp::Eq | BinOp::Ne => {
                    let same = (x - y).abs() <= 1e-12 * x.abs().max(y.abs());
                    Value::Bool(if op == BinOp::Eq { same } else { !same })
                }
                _ => {
                    let same = (x - y).abs() <= 1e-12 * x.abs().max(y.abs());
                    Value::Bool(match op {
                        BinOp::Lt => x < y && !same,
                        BinOp::Le => x <= y || same,
                        BinOp::Gt => x > y && !same,
                        _ => x >= y || same,
                    })
                }
            });
        }
        match op {
            BinOp::Eq => return Ok(Value::Bool(self.equal(&a, &b))),
            BinOp::Ne => return Ok(Value::Bool(!self.equal(&a, &b))),
            _ => {}
        }
        if let (Value::Text(x), Value::Text(y)) = (&a, &b) {
            match op {
                BinOp::Lt => return Ok(Value::Bool(x < y)),
                BinOp::Le => return Ok(Value::Bool(x <= y)),
                BinOp::Gt => return Ok(Value::Bool(x > y)),
                BinOp::Ge => return Ok(Value::Bool(x >= y)),
                _ => {}
            }
        }
        if matches!(a, Value::Text(_)) || matches!(b, Value::Text(_)) {
            let mut s = self.fmt(&a);
            s.push_str(&self.fmt(&b));
            return Ok(Value::Text(Rc::from(s)));
        }
        if matches!(a, Value::Date(_)) || matches!(b, Value::Date(_)) {
            if let (Value::Date(x), Value::Date(y)) = (&a, &b) {
                return Ok(match op {
                    BinOp::Sub => {
                        let days = self.p.units.ids.get("days").copied();
                        Value::Num((*x - *y) as f64, days.map(|d| Rc::new(vec![(d, 1i8)])))
                    }
                    BinOp::Lt => Value::Bool(x < y),
                    BinOp::Le => Value::Bool(x <= y),
                    BinOp::Gt => Value::Bool(x > y),
                    BinOp::Ge => Value::Bool(x >= y),
                    _ => return internal("date operator"),
                });
            }
            let (d, q) = if let Value::Date(d) = a { (d, b) } else if let Value::Date(d) = b { (d, a) } else { unreachable!() };
            let (qv, qu) = match &q {
                Value::Num(v, u) => (*v, u.clone()),
                _ => return internal("date arithmetic"),
            };
            let days_u: Units = self.p.units.ids.get("days").map(|&d| Rc::new(vec![(d, 1i8)]));
            let days = self.convert(qv, &qu, &days_u, pos)?;
            if days != days.trunc() {
                return err("ArithmeticError", format!("dates move in whole days, not {}", self.fmt(&q)), pos);
            }
            let nd = if op == BinOp::Add { d as i64 + days as i64 } else { d as i64 - days as i64 };
            if !(-719162..=2932896).contains(&nd) {
                return err("ArithmeticError", "date out of range".into(), pos);
            }
            return Ok(Value::Date(nd as i32));
        }
        let (x, ux, y, uy) = match (&a, &b) {
            (Value::Num(x, ux), Value::Num(y, uy)) => (*x, ux.clone(), *y, uy.clone()),
            _ => return internal("operands are not numbers"),
        };
        match op {
            BinOp::Add | BinOp::Sub | BinOp::Mod | BinOp::Lt | BinOp::Le | BinOp::Gt | BinOp::Ge => {
                let y2 = self.convert(y, &uy, &ux, pos)?;
                match op {
                    BinOp::Add => Ok(Value::Num(x + y2, ux)),
                    BinOp::Sub => Ok(Value::Num(x - y2, ux)),
                    BinOp::Mod => {
                        if y2 == 0.0 {
                            return err("ArithmeticError", "remainder by zero".into(), pos);
                        }
                        Ok(Value::Num(py_mod(x, y2), ux))
                    }
                    _ => {
                        let same = (x - y2).abs() <= 1e-12 * x.abs().max(y2.abs());
                        Ok(Value::Bool(match op {
                            BinOp::Lt => x < y2 && !same,
                            BinOp::Le => x <= y2 || same,
                            BinOp::Gt => x > y2 && !same,
                            _ => x >= y2 || same,
                        }))
                    }
                }
            }
            BinOp::Mul => {
                let (u, f) = self.p.units.combine(&ux, &uy, 1);
                Ok(Value::Num(x * y * f, u))
            }
            BinOp::Div => {
                if y == 0.0 {
                    return err("ArithmeticError", "division by zero".into(), pos);
                }
                let (u, f) = self.p.units.combine(&ux, &uy, -1);
                Ok(Value::Num(x / y * f, u))
            }
            _ => internal("operator"),
        }
    }

    pub fn coerce(&self, v: Value, nt: u32) -> R<Value> {
        let to = &self.p.numtypes[nt as usize].units;
        match v {
            Value::Num(x, u) if to.is_some() => {
                let y = self.convert(x, &u, to, u32::MAX)?;
                Ok(Value::Num(y, to.clone()))
            }
            other => Ok(other),
        }
    }

    // ---- calls ------------------------------------------------------------------------------

    pub fn bind(&mut self, fid: u32, mut pos_args: Vec<Value>, kw: &[(String, Value)]) -> R<Vec<Value>> {
        let n = self.p.funcs[fid as usize].nparams;
        if pos_args.len() == n && kw.is_empty() {
            return Ok(pos_args);
        }
        let mut out: Vec<Option<Value>> = vec![None; n];
        for (i, v) in pos_args.drain(..).enumerate() {
            if i < n {
                out[i] = Some(v);
            }
        }
        for (k, v) in kw {
            if let Some(i) = self.p.funcs[fid as usize].param_names.iter().position(|p| p == k) {
                if out[i].is_none() {
                    out[i] = Some(v.clone());
                }
            }
        }
        let mut res = Vec::with_capacity(n);
        for (i, slot) in out.into_iter().enumerate() {
            match slot {
                Some(v) => res.push(v),
                None => match self.p.funcs[fid as usize].defaults[i] {
                    Some(t) => res.push(self.call(t, vec![])?),
                    None => res.push(Value::None),
                },
            }
        }
        Ok(res)
    }

    pub fn call(&mut self, fid: u32, mut args: Vec<Value>) -> R<Value> {
        if self.depth >= MAX_DEPTH {
            return err("RecursionLimit", "too many nested calls".into(), u32::MAX);
        }
        self.depth += 1;
        let f = &self.p.funcs[fid as usize];
        for (i, t) in f.param_types.iter().enumerate() {
            if let (Some(t), Some(v)) = (t, args.get(i)) {
                if let Value::Num(..) = v {
                    let v = std::mem::replace(&mut args[i], Value::None);
                    args[i] = self.coerce(v, *t)?;
                }
            }
        }
        let n = self.p.funcs[fid as usize].nlocals.max(args.len());
        args.resize(n, Value::None);
        let r = self.run(fid, args);
        self.depth -= 1;
        let v = r?;
        match self.p.funcs[fid as usize].ret {
            Some(t) => self.coerce(v, t),
            None => Ok(v),
        }
    }

    fn call_closure(&mut self, c: &Value, x: Value) -> R<Value> {
        match c {
            Value::Closure(clo) => {
                let mut args = clo.captured.clone();
                args.push(x);
                let f = clo.func;
                self.call(f, args)
            }
            _ => internal("not a function"),
        }
    }

    fn run(&mut self, fid: u32, mut locals: Vec<Value>) -> R<Value> {
        let base = self.stack.len();
        let mut handlers: Vec<(u32, usize)> = vec![];
        let mut ip: usize = 0;
        loop {
            let op = self.p.funcs[fid as usize].code[ip];
            ip += 1;
            let res: R<()> = (|| -> R<()> {
                match op {
                    Op::Const(c) => self.stack.push(self.p.consts[c as usize].clone()),
                    Op::Nil => self.stack.push(Value::None),
                    Op::True => self.stack.push(Value::Bool(true)),
                    Op::False => self.stack.push(Value::Bool(false)),
                    Op::Load(s) => self.stack.push(locals[s as usize].clone()),
                    Op::Store(s) => locals[s as usize] = self.stack.pop().unwrap(),
                    Op::Assign(s) => {
                        let v = self.stack.pop().unwrap();
                        let v = match (&locals[s as usize], v) {
                            (Value::Num(_, ou), Value::Num(x, u)) if ou.is_some() => {
                                let ou = ou.clone();
                                Value::Num(self.convert(x, &u, &ou, u32::MAX)?, ou)
                            }
                            (_, v) => v,
                        };
                        locals[s as usize] = v;
                    }
                    Op::Global(g) => self.stack.push(self.globals[g as usize].clone()),
                    Op::SetGlobal(g) => self.globals[g as usize] = self.stack.pop().unwrap(),
                    Op::Coerce(t) => {
                        let v = self.stack.pop().unwrap();
                        let v = self.coerce(v, t)?;
                        self.stack.push(v);
                    }
                    Op::Pop => {
                        self.stack.pop();
                    }
                    Op::Bin(b, pos) => {
                        let y = self.stack.pop().unwrap();
                        let x = self.stack.pop().unwrap();
                        let v = self.binop(b, x, y, pos)?;
                        self.stack.push(v);
                    }
                    Op::Neg => match self.stack.pop().unwrap() {
                        Value::Num(x, u) => self.stack.push(Value::Num(-x, u)),
                        _ => return internal("negating a value that is not a number"),
                    },
                    Op::Not => {
                        let v = self.stack.pop().unwrap();
                        self.stack.push(Value::Bool(!v.truthy()));
                    }
                    Op::ToBool => {
                        let v = self.stack.pop().unwrap();
                        self.stack.push(Value::Bool(v.truthy()));
                    }
                    Op::Jump(t) => ip = t as usize,
                    Op::JumpF(t) => {
                        if !self.stack.pop().unwrap().truthy() {
                            ip = t as usize;
                        }
                    }
                    Op::JumpT(t) => {
                        if self.stack.pop().unwrap().truthy() {
                            ip = t as usize;
                        }
                    }
                    Op::Call(cs) => {
                        let (target, npos, nkw) = {
                            let c = &self.p.callsites[cs as usize];
                            (c.target, c.npos, c.kw.len())
                        };
                        let kwv = self.stack.split_off(self.stack.len() - nkw);
                        let posv = self.stack.split_off(self.stack.len() - npos);
                        let args = if nkw == 0 {
                            self.bind(target, posv, &[])?
                        } else {
                            let kw: Vec<(String, Value)> =
                                self.p.callsites[cs as usize].kw.iter().cloned().zip(kwv.into_iter()).collect();
                            self.bind(target, posv, &kw)?
                        };
                        let v = self.call(target, args).map_err(|mut e| {
                            if e.pos == u32::MAX {
                                e.pos = self.p.callsites[cs as usize].pos;
                            }
                            e
                        })?;
                        self.stack.push(v);
                    }
                    Op::CallMethod(cs) => {
                        let (npos, nkw) = {
                            let c = &self.p.callsites[cs as usize];
                            (c.npos, c.kw.len())
                        };
                        let kwv = self.stack.split_off(self.stack.len() - nkw);
                        let posv = self.stack.split_off(self.stack.len() - npos);
                        let obj = self.stack.pop().unwrap();
                        let v = self.method(cs, obj, posv, kwv)?;
                        self.stack.push(v);
                    }
                    Op::Builtin(cs) => {
                        let (npos, nkw) = {
                            let c = &self.p.callsites[cs as usize];
                            (c.npos, c.kw.iter().filter(|k| !k.starts_with('#')).count())
                        };
                        let kwv = self.stack.split_off(self.stack.len() - nkw);
                        let posv = self.stack.split_off(self.stack.len() - npos);
                        let v = self.builtin(cs, posv, kwv)?;
                        self.stack.push(v);
                    }
                    Op::New(cid, _pos) => {
                        let n = self.p.classes[cid as usize].fields.len();
                        let vals = self.stack.split_off(self.stack.len() - n);
                        let uid = self.next_uid();
                        let o = Obj { uid, class: cid, fields: RefCell::new(vals.into_iter().map(Some).collect()), deid: false, rid: RefCell::new(None) };
                        self.stack.push(Value::Obj(Rc::new(o)));
                    }
                    Op::GetField(name, pos) => {
                        let obj = self.stack.pop().unwrap();
                        let v = self.get_field(obj, name, pos)?;
                        self.stack.push(v);
                    }
                    Op::SetField(name, pos) => {
                        let obj = self.stack.pop().unwrap();
                        let v = self.stack.pop().unwrap();
                        self.set_field(obj, name, v, pos)?;
                    }
                    Op::Index(pos) => {
                        let i = self.stack.pop().unwrap();
                        let c = self.stack.pop().unwrap();
                        let v = self.index(c, i, pos)?;
                        self.stack.push(v);
                    }
                    Op::SetIndex(pos) => {
                        let k = self.stack.pop().unwrap();
                        let c = self.stack.pop().unwrap();
                        let v = self.stack.pop().unwrap();
                        match c {
                            Value::List(l) => {
                                let len = l.borrow().len();
                                let ok = matches!(k, Value::Num(x, _) if x == x.trunc() && x >= 0.0 && (x as usize) < len);
                                if !ok {
                                    let ks = match &k { Value::Num(x, _) => py_repr(*x), other => self.fmt(other) };
                                    return err("IndexError", format!("index {ks} out of range for list of length {len}"), pos);
                                }
                                if let Value::Num(x, _) = k {
                                    l.borrow_mut()[x as usize] = v;
                                }
                            }
                            Value::Map(m) => {
                                m.borrow_mut().insert(k.key(), v);
                            }
                            _ => return internal("assigning into a value that is not a list or map"),
                        }
                    }
                    Op::MakeList(n) => {
                        let v = self.stack.split_off(self.stack.len() - n as usize);
                        self.stack.push(Value::list(v));
                    }
                    Op::MakeMap(n) => {
                        let v = self.stack.split_off(self.stack.len() - 2 * n as usize);
                        let mut m = IndexMap::new();
                        let mut it = v.into_iter();
                        while let (Some(k), Some(x)) = (it.next(), it.next()) {
                            m.insert(k.key(), x);
                        }
                        self.stack.push(Value::Map(Rc::new(RefCell::new(m))));
                    }
                    Op::Concat(n) => {
                        let v = self.stack.split_off(self.stack.len() - n as usize);
                        let mut s = String::new();
                        for x in &v {
                            match x {
                                Value::Text(t) => s.push_str(t),
                                other => s.push_str(&self.fmt(other)),
                            }
                        }
                        self.stack.push(Value::Text(Rc::from(s)));
                    }
                    Op::Return => {}
                    Op::IterStart(slot, _pos) => {
                        let seq = self.stack.pop().unwrap();
                        let items: Vec<Value> = match &seq {
                            Value::List(l) => l.borrow().clone(),
                            Value::Map(m) => m.borrow().keys().map(|k| k.unkey()).collect(),
                            Value::Text(t) => t.chars().map(|c| Value::text(&c.to_string())).collect(),
                            Value::Set(x) => x.borrow().clone(),
                            Value::Queue(q) => q.borrow().iter().map(|e| e.value.clone()).collect(),
                            _ => return internal("for over a value that is not a list"),
                        };
                        locals[slot as usize] = Value::list(items);
                        locals[slot as usize + 1] = Value::num(0.0);
                        locals[slot as usize + 2] = seq;
                    }
                    Op::IterNext(slot, end) => {
                        let i = match locals[slot as usize + 1] { Value::Num(x, _) => x as usize, _ => 0 };
                        let item = match &locals[slot as usize] {
                            Value::List(l) => l.borrow().get(i).cloned(),
                            _ => None,
                        };
                        match item {
                            Some(v) => {
                                locals[slot as usize + 1] = Value::num((i + 1) as f64);
                                self.stack.push(v);
                            }
                            None => ip = end as usize,
                        }
                    }
                    Op::IterValue(slot) => {
                        let i = match locals[slot as usize + 1] { Value::Num(x, _) => x as usize, _ => 1 } - 1;
                        let k = match &locals[slot as usize] { Value::List(l) => l.borrow()[i].key(), _ => Key::None };
                        let v = match &locals[slot as usize + 2] {
                            Value::Map(m) => m.borrow().get(&k).cloned(),
                            _ => None,
                        };
                        match v {
                            Some(v) => self.stack.push(v),
                            None => return err("KeyError", "key is not in the map".into(), u32::MAX),
                        }
                    }
                    Op::LoopCheck(slot, pos) => {
                        let c = match locals[slot as usize] { Value::Num(x, _) => x, _ => 0.0 } + 1.0;
                        if c > MAX_LOOP {
                            return err_hint("LoopLimit", "loop ran more than 10,000,000 times".into(), pos,
                                            "clinical code must terminate; check the loop condition");
                        }
                        locals[slot as usize] = Value::num(c);
                    }
                    Op::MakeClosure(f, n) => {
                        let captured = self.stack.split_off(self.stack.len() - n as usize);
                        self.stack.push(Value::Closure(Rc::new(Closure { func: f, captured })));
                    }
                    Op::TryPush(h) => handlers.push((h, self.stack.len())),
                    Op::TryPop => {
                        handlers.pop();
                    }
                    Op::Rethrow(slot) => {
                        if let Value::List(l) = &locals[slot as usize] {
                            let l = l.borrow();
                            let get = |i: usize| match &l[i] { Value::Text(t) => t.to_string(), _ => String::new() };
                            let pos = match &l[2] { Value::Num(x, _) => *x as u32, _ => u32::MAX };
                            let hint = match &l[3] { Value::Text(t) => Some(t.to_string()), _ => None };
                            return Err(PErr { kind: get(0), msg: get(1), pos, hint });
                        }
                    }
                    Op::Throw(pos) => {
                        let v = self.stack.pop().unwrap();
                        return err("Thrown", self.fmt(&v), pos);
                    }
                    Op::Raise(kc, pos) => {
                        let v = self.stack.pop().unwrap();
                        let k = self.fmt(&self.p.consts[kc as usize]);
                        return err(&k, self.fmt(&v), pos);
                    }
                    Op::AssertFail(pos) => {
                        let v = self.stack.pop().unwrap();
                        if pos & 0x8000_0000 != 0 {
                            if let Some(list) = self.violations.as_mut() {
                                list.push(v);
                                return Ok(());
                            }
                            return err("SafetyViolation", format!("require failed: {}", self.fmt(&v)), pos & 0x7fff_ffff);
                        }
                        return err("AssertionFailed", self.fmt(&v), pos);
                    }
                    Op::ExpectNone(kc, pos) => {
                        let k = self.fmt(&self.p.consts[kc as usize]);
                        return err("AssertionFailed", format!("expected {k}, but nothing went wrong"), pos);
                    }
                    Op::Enum(e, i) => self.stack.push(Value::Enum(e, i)),
                    Op::Convert(u) => {
                        let v = self.stack.pop().unwrap();
                        let to = self.p.unit_list[u as usize].clone();
                        match v {
                            Value::Num(x, from) => {
                                let y = self.convert(x, &from, &to, u32::MAX)?;
                                self.stack.push(Value::Num(y, to));
                            }
                            _ => return internal("converting a value that is not a number"),
                        }
                    }
                    Op::CheckLimit(cid, fi, pos) => {
                        let v = self.stack.last().unwrap().clone();
                        self.check_limit(cid, fi, &v, pos)?;
                    }
                    Op::MakeAgent(a) => self.stack.push(Value::Agent(a)),
                    Op::Object => {
                        let v = self.stack.pop().unwrap();
                        match self.violations.as_mut() {
                            Some(list) => list.push(v),
                            None => return internal("object outside a review"),
                        }
                    }
                    Op::SetTrace => self.last_trace = self.stack.pop().unwrap(),
                    Op::Consult(id, pos) => {
                        let prompt = self.stack.pop().unwrap();
                        let v = self.consult(id, prompt, pos)?;
                        self.stack.push(v);
                    }
                    Op::Emit(ev, pos) => {
                        let v = self.stack.pop().unwrap();
                        self.emit_event(ev, v, pos)?;
                    }
                    Op::Unsupported(c) => {
                        let what = self.fmt(&self.p.consts[c as usize]);
                        return err("Unsupported", what, u32::MAX);
                    }
                }
                Ok(())
            })();
            if let Err(e) = res {
                // find a handler in this frame
                let mut e = e;
                loop {
                    let (h, depth) = match handlers.pop() {
                        Some(x) => x,
                        None => {
                            self.stack.truncate(base);
                            return Err(e);
                        }
                    };
                    let handler = self.p.funcs[fid as usize].handlers[h as usize].clone();
                    match &handler {
                        Handler::Catch { ip: hip, var } => {
                            if !CATCHABLE.contains(&e.kind.as_str()) {
                                continue;
                            }
                            self.stack.truncate(depth);
                            let line = self.line_of(e.pos);
                            self.audit_rec("error_caught", vec![("kind", crate::audit::Py::s(&e.kind)), ("line", crate::audit::Py::Int(line))]);
                            if let Some(v) = var {
                                locals[*v as usize] = Value::Text(Rc::from(e.msg.as_str()));
                            }
                            ip = *hip as usize;
                            break;
                        }
                        Handler::Finally { ip: hip, slot } => {
                            self.stack.truncate(depth);
                            locals[*slot as usize] = Value::list(vec![
                                Value::text(&e.kind),
                                Value::text(&e.msg),
                                Value::num(e.pos as f64),
                                e.hint.as_ref().map(|h| Value::text(h)).unwrap_or(Value::None),
                            ]);
                            ip = *hip as usize;
                            break;
                        }
                        Handler::Expect { ip: hip, kind, pos } => {
                            if e.kind == "Unsupported" || e.kind == "InternalError" {
                                continue;
                            }
                            if &e.kind != kind {
                                e = PErr {
                                    kind: "AssertionFailed".into(),
                                    msg: format!("expected {}, got {}: {}", kind, e.kind, e.msg),
                                    pos: *pos,
                                    hint: None,
                                };
                                continue;
                            }
                            self.stack.truncate(depth);
                            let line = self.line_of(*pos);
                            self.audit_rec("expected_error", vec![("kind", crate::audit::Py::s(&e.kind)), ("line", crate::audit::Py::Int(line))]);
                            ip = *hip as usize;
                            break;
                        }
                    }
                }
                continue;
            }
            if let Op::Return = op {
                let v = if self.stack.len() > base { self.stack.pop().unwrap() } else { Value::None };
                self.stack.truncate(base);
                return Ok(v);
            }
        }
    }

    fn check_limit(&mut self, cid: u32, fi: u32, v: &Value, pos: u32) -> R<()> {
        let (x, u) = match v {
            Value::Num(x, u) => (*x, u.clone()),
            _ => return Ok(()),
        };
        let (lo, hi) = match self.limits.get(&(cid, fi)) {
            Some(p) => p.clone(),
            None => {
                let t = self.p.classes[cid as usize].fields[fi as usize].limits.unwrap();
                let l = self.call(t, vec![])?;
                let pair = match &l {
                    Value::List(l) => (l.borrow()[0].clone(), l.borrow()[1].clone()),
                    _ => return internal("limits"),
                };
                self.limits.insert((cid, fi), pair.clone());
                pair
            }
        };
        let (lv, lu, hv, hu) = match (&lo, &hi) {
            (Value::Num(a, au), Value::Num(b, bu)) => (*a, au.clone(), *b, bu.clone()),
            _ => return Ok(()),
        };
        let (ls, hs, vs) = (self.si(lv, &lu), self.si(hv, &hu), self.si(x, &u));
        let tol = 1e-12 * 1f64.max(ls.abs()).max(hs.abs()).max(vs.abs());
        if !(ls - tol <= vs && vs <= hs + tol) {
            let ci = &self.p.classes[cid as usize];
            return err("PhysiologicalLimit", format!("{}.{} = {} is outside the allowed range {} .. {}",
                ci.name, ci.fields[fi as usize].name, self.fmt(v), self.fmt(&lo), self.fmt(&hi)), pos);
        }
        Ok(())
    }

    fn get_field(&self, obj: Value, name: u32, pos: u32) -> R<Value> {
        let n = &self.p.names[name as usize];
        match &obj {
            Value::Obj(o) => {
                let ci = &self.p.classes[o.class as usize];
                match ci.field_index.get(n).and_then(|&i| o.fields.borrow().get(i).cloned().flatten()) {
                    Some(v) => Ok(v),
                    None => err("KeyError", format!("{} has no field '{}'", ci.name, n), pos),
                }
            }
            Value::Date(d) => {
                let (y, m, dd) = civil_from_days(*d);
                match n.as_str() {
                    "year" => Ok(Value::num(y as f64)),
                    "month" => Ok(Value::num(m as f64)),
                    "day" => Ok(Value::num(dd as f64)),
                    _ => internal("date member"),
                }
            }
            Value::Code(sys, code) => match n.as_str() {
                "code" => Ok(Value::Text(code.clone())),
                "system" => Ok(Value::Text(sys.clone())),
                "display" => Ok(Value::text(&self.p.describe(sys, code))),
                _ => internal("code member"),
            },
            Value::Answer(a) => match n.as_str() {
                "value" => Ok(a.0.clone()),
                _ => Ok(Value::text(&a.1)),
            },
            Value::Proposal(p) => {
                let p = p.borrow();
                let texts = |l: &Vec<String>| Value::list(l.iter().map(|x| Value::text(x)).collect());
                match n.as_str() {
                    "value" => Ok(p.value.clone()),
                    "trace" => Ok(p.trace.clone()),
                    "status" => Ok(Value::text(&p.status)),
                    "approved" => Ok(Value::Bool(p.status == "approved")),
                    "violations" => Ok(texts(&p.violations)),
                    "conflicts" => Ok(texts(&p.conflicts)),
                    "reviews" => Ok(texts(&p.reviews)),
                    _ => internal("proposal member"),
                }
            }
            _ if n == "length" => Ok(Value::num(self.len(&obj) as f64)),
            _ => internal(&format!("member {n}")),
        }
    }

    fn len(&self, v: &Value) -> usize {
        match v {
            Value::List(l) => l.borrow().len(),
            Value::Map(m) => m.borrow().len(),
            Value::Text(t) => t.chars().count(),
            Value::Set(x) => x.borrow().len(),
            Value::Queue(q) => q.borrow().len(),
            _ => 0,
        }
    }

    fn set_field(&mut self, obj: Value, name: u32, v: Value, pos: u32) -> R<()> {
        let o = match obj {
            Value::Obj(o) => o,
            _ => return internal("setting a field of a value that is not a record"),
        };
        let n = self.p.names[name as usize].clone();
        let (i, num, has_limits) = {
            let ci = &self.p.classes[o.class as usize];
            let i = match ci.field_index.get(&n) {
                Some(&i) => i,
                None => return internal("unknown field"),
            };
            (i, ci.fields[i].num, ci.fields[i].limits.is_some())
        };
        let v = match num {
            Some(t) => self.coerce(v, t)?,
            None => v,
        };
        if has_limits {
            self.check_limit(o.class, i as u32, &v, pos)?;
        }
        let conf = self.p.classes[o.class as usize].fields[i].confidential;
        let red = "<redacted>".to_string();
        let old = o.fields.borrow()[i].clone();
        let olds = if conf { red.clone() } else { old.map(|x| self.fmt(&x)).unwrap_or_else(|| "none".into()) };
        let news = if conf { red } else { self.fmt(&v) };
        let cname = self.p.classes[o.class as usize].name.clone();
        o.fields.borrow_mut()[i] = Some(v);
        use crate::audit::Py;
        self.record("field_update", vec![("object", Py::Str(cname)), ("field", Py::Str(n.clone())),
            ("old", Py::Str(olds)), ("new", Py::Str(news))], pos);
        Ok(())
    }

    fn index(&self, c: Value, i: Value, pos: u32) -> R<Value> {
        match &c {
            Value::Map(m) => {
                let k = i.key();
                match m.borrow().get(&k) {
                    Some(v) => Ok(v.clone()),
                    None => err_hint("KeyError", format!("key {} is not in the map", self.fmt(&k.unkey())), pos,
                                     "check with .has(key) or use .get(key, default)"),
                }
            }
            _ => {
                let x = match i { Value::Num(x, _) => x, _ => return internal("index is not a number") };
                let len = self.len(&c);
                if x != x.trunc() || x < 0.0 || x as usize >= len {
                    return err("IndexError", format!("index {} out of range for list of length {}", fmt_num(x), len), pos);
                }
                match &c {
                    Value::List(l) => Ok(l.borrow()[x as usize].clone()),
                    Value::Text(t) => Ok(Value::text(&t.chars().nth(x as usize).unwrap().to_string())),
                    _ => internal("indexing a value that is not a list"),
                }
            }
        }
    }

    // ---- methods ----------------------------------------------------------------------------

    fn method(&mut self, cs: u32, obj: Value, args: Vec<Value>, kwv: Vec<Value>) -> R<Value> {
        let name = self.p.callsites[cs as usize].name.clone();
        let pos = self.p.callsites[cs as usize].pos;
        if let Value::Agent(aid) = obj {
            let kw: Vec<(String, Value)> = self.p.callsites[cs as usize].kw.iter().cloned().zip(kwv.into_iter()).collect();
            return self.call_agent(aid, &name, args, kw, pos);
        }
        if let Value::Obj(o) = &obj {
            if &*name == "deidentify" {
                let ki = self.p.callsites[cs as usize].kw.iter().position(|k| k == "standard");
                let std = ki.and_then(|i| kwv.get(i)).map(|v| self.fmt(v)).unwrap_or_else(|| "HIPAA_SAFE_HARBOR".into());
                let cname = self.p.classes[o.class as usize].name.clone();
                self.record("deidentify", vec![("object", crate::audit::Py::Str(cname)), ("standard", crate::audit::Py::Str(std))], pos);
                let ci = &self.p.classes[o.class as usize];
                let fields: Vec<Option<Value>> = o.fields.borrow().iter().enumerate()
                    .map(|(i, v)| if ci.fields[i].confidential { None } else { v.clone() }).collect();
                return Ok(Value::Obj(Rc::new(Obj { uid: o.uid, class: o.class, fields: RefCell::new(fields), deid: true, rid: RefCell::new(o.rid.borrow().clone()) })));
            }
            let fid = match self.p.classes[o.class as usize].methods.get(&*name) {
                Some(&f) => f,
                None => return internal(&format!("no method {name}")),
            };
            let mut posv = vec![obj.clone()];
            posv.extend(args);
            let kw: Vec<(String, Value)> = self.p.callsites[cs as usize].kw.iter().cloned().zip(kwv.into_iter()).collect();
            let a = self.bind(fid, posv, &kw)?;
            return self.call(fid, a).map_err(|mut e| {
                if e.pos == u32::MAX {
                    e.pos = pos;
                }
                e
            });
        }
        let kw: Vec<(String, Value)> = self.p.callsites[cs as usize].kw.iter().cloned().zip(kwv.into_iter()).collect();
        crate::builtins::std_method(self, &name, obj, args, kw, pos)
    }

    pub fn enum_index(&self, v: &Value) -> Option<f64> {
        match v {
            Value::Enum(_, i) => Some(*i as f64),
            _ => None,
        }
    }

    pub fn line_of(&self, pos: u32) -> i64 {
        self.p.positions.get(pos as usize).map(|p| p.0 as i64).unwrap_or(0)
    }

    pub fn record(&mut self, event: &str, mut detail: Vec<(&str, crate::audit::Py)>, pos: u32) {
        detail.push(("line", crate::audit::Py::Int(self.line_of(pos))));
        self.audit_rec(event, detail);
    }

    /// Add an audit entry; with records() open, the database keeps a copy too.
    pub fn audit_rec(&mut self, event: &str, detail: Vec<(&str, crate::audit::Py)>) {
        self.audit.record(event, detail);
        if self.store_open {
            let mut body = self.audit.last_body();
            if self.p.user.is_some() {
                body.insert("user".into(), serde_json::json!(self.who()));
            }
            let req = serde_json::json!({"op": "store", "method": "append_audit", "args": [body]});
            let _ = self.host(req, u32::MAX);
        }
    }

    pub fn file_of(&self, pos: u32) -> String {
        if (pos as usize) < self.p.positions.len() {
            self.p.files[self.p.positions[pos as usize].2 as usize].clone()
        } else {
            String::new()
        }
    }

    pub fn closure(&mut self, c: &Value, x: Value) -> R<Value> {
        self.call_closure(c, x)
    }

    fn builtin(&mut self, cs: u32, args: Vec<Value>, kwv: Vec<Value>) -> R<Value> {
        let c = &self.p.callsites[cs as usize];
        let name = c.name.clone();
        let pos = c.pos;
        let mut unit_hint: Units = None;
        let mut marker: Option<String> = None;
        let mut kw: Vec<(String, Value)> = vec![];
        let mut it = kwv.into_iter();
        for k in c.kw.clone() {
            if let Some(id) = k.strip_prefix("#units") {
                unit_hint = self.p.unit_list[id.parse::<usize>().unwrap()].clone();
            } else if k.starts_with('#') {
                marker = Some(k.clone());
            } else if let Some(v) = it.next() {
                kw.push((k, v));
            }
        }
        if let Some(m) = marker {
            return crate::read::call(self, &name, &m, args, pos);
        }
        if crate::services::NAMES.contains(&&*name) {
            return crate::services::call(self, &name, args, &kw, pos);
        }
        if crate::events::NAMES.contains(&&*name) {
            return crate::events::call(self, &name, args, &kw, pos);
        }
        if crate::agent::NAMES.contains(&&*name) {
            return crate::agent::call(self, &name, args, &kw, pos);
        }
        crate::builtins::call(self, &name, args, kw, unit_hint, pos)
    }

    pub fn clock(&mut self) -> &mut f64 {
        &mut self.clock
    }

    pub fn limit_check(&mut self, cid: u32, fi: u32, v: &Value, pos: u32) -> R<()> {
        self.check_limit(cid, fi, v, pos)
    }

    pub fn print(&mut self, s: &str) {
        if !self.silent {
            let _ = writeln!(self.out, "{s}");
        }
    }

    pub fn rng(&mut self) -> &mut Rng {
        &mut self.rng
    }

    pub fn below(&mut self, n: u64) -> u64 {
        self.rng.below(n)
    }

    pub fn units(&self) -> &UnitTable {
        &self.p.units
    }

    pub fn conv(&self, v: f64, from: &Units, to: &Units, pos: u32) -> R<f64> {
        self.convert(v, from, to, pos)
    }

    pub fn eq(&self, a: &Value, b: &Value) -> bool {
        self.equal(a, b)
    }
}

pub fn py_mod(a: f64, b: f64) -> f64 {
    let m = a % b;
    if m != 0.0 && ((b < 0.0) != (m < 0.0)) {
        m + b
    } else if m == 0.0 {
        0.0f64.copysign(b)
    } else {
        m
    }
}

pub fn mk_err<T>(kind: &str, msg: String, pos: u32) -> R<T> {
    err(kind, msg, pos)
}

pub fn mk_err_hint<T>(kind: &str, msg: String, pos: u32, hint: &str) -> R<T> {
    err_hint(kind, msg, pos, hint)
}
