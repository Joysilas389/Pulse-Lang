//! Compile the exported (already checked) program into bytecode.

use crate::value::{UnitTable, Units, Value};
use serde_json::Value as J;
use std::collections::HashMap;
use std::rc::Rc;

#[derive(Clone, Copy, Debug, PartialEq)]
pub enum BinOp {
    Add,
    Sub,
    Mul,
    Div,
    Mod,
    Lt,
    Le,
    Gt,
    Ge,
    Eq,
    Ne,
}

#[derive(Clone, Copy, Debug)]
pub enum Op {
    Const(u32),
    Nil,
    True,
    False,
    Load(u16),
    Store(u16),
    Assign(u16),
    Global(u32),
    Coerce(u32),
    Pop,
    Bin(BinOp, u32),
    Neg,
    Not,
    ToBool,
    Jump(u32),
    JumpF(u32),
    JumpT(u32),
    Call(u32),
    CallMethod(u32),
    Builtin(u32),
    New(u32, u32),
    GetField(u32, u32),
    SetField(u32, u32),
    Index(u32),
    SetIndex(u32),
    MakeList(u32),
    MakeMap(u32),
    Concat(u32),
    Return,
    IterStart(u16, u32),
    IterNext(u16, u32),
    IterValue(u16),
    LoopCheck(u16, u32),
    MakeClosure(u32, u32),
    TryPush(u32),
    TryPop,
    Rethrow(u16),
    Throw(u32),
    AssertFail(u32),
    ExpectNone(u32, u32),
    SetGlobal(u32),
    Enum(u32, u32),
    Convert(u32),
    CheckLimit(u32, u32, u32),
    Unsupported(u32),
    MakeAgent(u32),
    Object,
    SetTrace,
    Emit(u32, u32),
    Consult(u32, u32),
    /// v2.7: stop with an error of the kind named by a text constant; the message is on the stack
    Raise(u32, u32),
}

#[derive(Clone)]
pub enum Handler {
    Catch { ip: u32, var: Option<u16> },
    Finally { ip: u32, slot: u16 },
    Expect { ip: u32, kind: String, pos: u32 },
}

#[allow(dead_code)] // name is kept for debugging and error reports
pub struct Func {
    pub name: String,
    pub code: Vec<Op>,
    pub nlocals: usize,
    pub nparams: usize,
    pub param_names: Vec<String>,
    pub param_types: Vec<Option<u32>>,
    pub defaults: Vec<Option<u32>>,
    pub ret: Option<u32>,
    pub handlers: Vec<Handler>,
    pub calls: Vec<u32>,
    pub unsupported: Vec<String>,
}

pub struct CallSite {
    pub target: u32,
    pub name: Rc<str>,
    pub npos: usize,
    pub kw: Vec<String>,
    pub pos: u32,
}

pub struct NumType {
    pub units: Units,
}

pub struct FieldInfo {
    pub ty: J,
    pub default: Option<u32>,
    pub name: String,
    pub confidential: bool,
    pub num: Option<u32>,
    pub limits: Option<u32>,
}

pub struct ClassInfo {
    pub name: String,
    pub fields: Vec<FieldInfo>,
    pub field_index: HashMap<String, usize>,
    pub methods: HashMap<String, u32>,
}

/// A constraint or review: a function (self, value, context...) and, for each agent action it
/// may check, the action inputs its context parameters bind to (None: it does not apply).
pub struct Check {
    pub name: String,
    pub num: Option<u32>,
    pub func: u32,
    pub bindings: HashMap<String, Option<Vec<String>>>,
}

pub struct AgentInfo {
    pub name: String,
    pub methods: HashMap<String, (u32, bool)>,
    pub constraints: Vec<Check>,
    pub reviews: Vec<Check>,
    pub signoff_roles: Vec<String>,
}

/// One 'on event(value, earlier) when cond { }' handler.
pub struct EventHandler {
    pub cond: Option<u32>,
    pub body: u32,
    pub nparams: usize,
}

pub struct Program {
    pub units: UnitTable,
    pub funcs: Vec<Func>,
    pub consts: Vec<Value>,
    pub callsites: Vec<CallSite>,
    pub numtypes: Vec<NumType>,
    pub unit_list: Vec<Units>,
    pub classes: Vec<ClassInfo>,
    pub class_ids: HashMap<String, u32>,
    pub enums: Vec<(String, Vec<String>)>,
    pub names: Vec<String>,
    pub positions: Vec<(u32, u32, u32)>,
    pub files: Vec<String>,
    pub global_names: Vec<String>,
    pub global_init: u32,
    pub main: u32,
    pub tests: Vec<(String, u32)>,
    pub unsupported_items: Vec<String>,
    pub code_names: HashMap<String, HashMap<String, String>>,
    pub types: Vec<J>,
    pub agents: Vec<AgentInfo>,
    pub agent_ids: HashMap<String, u32>,
    pub user: Option<(String, String)>,
    pub user_dept: String,
    pub events: Vec<(String, Vec<EventHandler>)>,
    pub departments: HashMap<String, Vec<String>>,
    pub host: bool,
    pub func_ids: HashMap<String, u32>,
}

impl Program {
    pub fn describe(&self, system: &str, code: &str) -> String {
        let table = match self.code_names.get(system) {
            Some(t) => t,
            None => return String::new(),
        };
        if let Some(n) = table.get(code) {
            return n.clone();
        }
        if system == "ICD11" {
            let stem = code.split(|c| c == '.' || c == '&' || c == '/').next().unwrap_or("");
            return table.get(stem).cloned().unwrap_or_default();
        }
        String::new()
    }
}

pub const BUILTINS: &[&str] = &[
    "print", "text", "round", "floor", "ceil", "abs", "min", "max", "sqrt", "pow", "ln", "exp", "log10", "erf",
    "lgamma", "range", "sum", "number", "is_number", "format", "sha256", "date", "today", "age_years",
    "age_months", "age_days", "random_seed", "random_int", "shuffle", "declassify", "log",
    "to_json", "write_json", "read_text", "write_text", "append_text", "file_exists", "set", "queue",
    "hl7_field", "hl7_segments", "pseudonymize", "ICD10", "ICD11", "LOINC", "SNOMED",
    "load", "from_json", "read_json", "now", "wait", "audit_log", "verify_audit",
    "panel", "resolve", "signoff", "administer", "doses_given", "total_given",
    "mentions", "redact", "extract",
    "alert", "clear_alert", "alerts", "refer", "handover", "inbox", "accept", "decline", "complete", "responsible",
    "records", "save", "find", "find_by_id", "versions_of", "id_of", "has_consent", "same_patient", "given_doses",
    "http_get", "http_post", "choose", "pick", "confirm", "form", "load_fhir", "export_fhir",
];

struct Loop {
    breaks: Vec<usize>,
    continues: Vec<usize>,
    handlers: usize,
}

struct FnState {
    code: Vec<Op>,
    scopes: Vec<HashMap<String, u16>>,
    nlocals: usize,
    loops: Vec<Loop>,
    handlers: Vec<Handler>,
    handler_depth: usize,
    finally_depth: usize,
    /// enclosing 'finally' blocks: (handler depth outside the try, the block), innermost last
    finals: Vec<(usize, J)>,
    owner: Option<String>,
    calls: Vec<u32>,
    unsupported: Vec<String>,
    agent: bool,
}

impl FnState {
    fn new(owner: Option<String>) -> FnState {
        FnState {
            code: vec![],
            scopes: vec![HashMap::new()],
            nlocals: 0,
            loops: vec![],
            handlers: vec![],
            handler_depth: 0,
            finally_depth: 0,
            finals: vec![],
            owner,
            calls: vec![],
            unsupported: vec![],
            agent: false,
        }
    }
}

pub struct Compiler<'a> {
    j: &'a J,
    pub p: Program,
    st: Vec<FnState>,
    func_ids: HashMap<String, u32>,
    method_ids: HashMap<(String, String), u32>,
    class_json: HashMap<String, &'a J>,
    enum_ids: HashMap<String, u32>,
    const_ids: HashMap<String, u32>,
    name_ids: HashMap<String, u32>,
    file_ids: HashMap<String, u32>,
    nominals: HashMap<String, Option<u32>>,
    text_consts: HashMap<String, u32>,
}

fn s<'b>(n: &'b J, k: &str) -> &'b str {
    n[k].as_str().unwrap_or("")
}

impl<'a> Compiler<'a> {
    pub fn new(j: &'a J) -> Compiler<'a> {
        let units = UnitTable::from_json(&j["units"]);
        Compiler {
            j,
            p: Program {
                units,
                funcs: vec![],
                consts: vec![],
                callsites: vec![],
                numtypes: vec![],
                unit_list: vec![],
                classes: vec![],
                class_ids: HashMap::new(),
                enums: vec![],
                names: vec![],
                positions: vec![],
                files: vec![],
                global_names: vec![],
                global_init: 0,
                main: 0,
                tests: vec![],
                unsupported_items: vec![],
                code_names: HashMap::new(),
                types: vec![],
                agents: vec![],
                agent_ids: HashMap::new(),
                user: None,
                user_dept: String::new(),
                events: vec![],
                departments: HashMap::new(),
                host: false,
                func_ids: HashMap::new(),
            },
            st: vec![],
            func_ids: HashMap::new(),
            method_ids: HashMap::new(),
            class_json: HashMap::new(),
            enum_ids: HashMap::new(),
            const_ids: HashMap::new(),
            name_ids: HashMap::new(),
            file_ids: HashMap::new(),
            nominals: HashMap::new(),
            text_consts: HashMap::new(),
        }
    }

    // ---- tables ------------------------------------------------------------------------------

    fn name_id(&mut self, n: &str) -> u32 {
        if let Some(&i) = self.name_ids.get(n) {
            return i;
        }
        let i = self.p.names.len() as u32;
        self.p.names.push(n.to_string());
        self.name_ids.insert(n.to_string(), i);
        i
    }

    fn pos(&mut self, n: &J) -> u32 {
        let file = n["file"].as_str().unwrap_or("");
        let fid = match self.file_ids.get(file) {
            Some(&f) => f,
            None => {
                let f = self.p.files.len() as u32;
                self.p.files.push(file.to_string());
                self.file_ids.insert(file.to_string(), f);
                f
            }
        };
        let i = self.p.positions.len() as u32;
        self.p.positions.push((n["line"].as_u64().unwrap_or(0) as u32, n["col"].as_u64().unwrap_or(0) as u32, fid));
        i
    }

    fn konst(&mut self, v: Value) -> u32 {
        self.p.consts.push(v);
        (self.p.consts.len() - 1) as u32
    }

    fn text_const(&mut self, t: &str) -> u32 {
        if let Some(&i) = self.text_consts.get(t) {
            return i;
        }
        let i = self.konst(Value::text(t));
        self.text_consts.insert(t.to_string(), i);
        i
    }

    fn numtype(&mut self, nt: &J) -> Option<u32> {
        if nt.is_null() {
            return None;
        }
        let units = self.p.units.parse(&nt["units"]);
        self.p.numtypes.push(NumType { units });
        Some((self.p.numtypes.len() - 1) as u32)
    }

    fn type_num(&mut self, t: &J) -> Option<u32> {
        if t.is_null() {
            return None;
        }
        let nt = &t["num"];
        self.numtype(nt)
    }

    fn emit(&mut self, op: Op) -> usize {
        let st = self.st.last_mut().unwrap();
        st.code.push(op);
        st.code.len() - 1
    }

    fn here(&self) -> u32 {
        self.st.last().unwrap().code.len() as u32
    }

    fn patch(&mut self, at: usize) {
        let target = self.here();
        let st = self.st.last_mut().unwrap();
        st.code[at] = match st.code[at] {
            Op::Jump(_) => Op::Jump(target),
            Op::JumpF(_) => Op::JumpF(target),
            Op::JumpT(_) => Op::JumpT(target),
            Op::IterNext(s, _) => Op::IterNext(s, target),
            other => other,
        };
    }

    fn unsupported(&mut self, what: &str) {
        let c = self.text_const(what);
        self.emit(Op::Unsupported(c));
        self.st.last_mut().unwrap().unsupported.push(what.to_string());
    }

    fn new_slot(&mut self) -> u16 {
        let st = self.st.last_mut().unwrap();
        st.nlocals += 1;
        (st.nlocals - 1) as u16
    }

    fn declare(&mut self, name: &str) -> u16 {
        if let Some(&s) = self.st.last().unwrap().scopes.last().unwrap().get(name) {
            return s;
        }
        let slot = self.new_slot();
        self.st.last_mut().unwrap().scopes.last_mut().unwrap().insert(name.to_string(), slot);
        slot
    }

    fn lookup(&self, name: &str) -> Option<u16> {
        for sc in self.st.last().unwrap().scopes.iter().rev() {
            if let Some(&s) = sc.get(name) {
                return Some(s);
            }
        }
        None
    }

    fn push_scope(&mut self) {
        self.st.last_mut().unwrap().scopes.push(HashMap::new());
    }

    fn pop_scope(&mut self) {
        self.st.last_mut().unwrap().scopes.pop();
    }

    // ---- program ------------------------------------------------------------------------------

    pub fn compile(mut self) -> Program {
        let j = self.j;
        self.p.host = j["host"].as_bool().unwrap_or(false);
        for item in j["unsupported"].as_array().into_iter().flatten() {
            self.p.unsupported_items.push(item.as_str().unwrap_or("").to_string());
        }
        for (system, table) in j["codes"].as_object().into_iter().flatten() {
            let t: HashMap<String, String> = table.as_object().into_iter().flatten()
                .map(|(k, v)| (k.clone(), v.as_str().unwrap_or("").to_string())).collect();
            self.p.code_names.insert(system.clone(), t);
        }
        for (name, vals) in j["enums"].as_object().into_iter().flatten() {
            self.enum_ids.insert(name.clone(), self.p.enums.len() as u32);
            let v = vals.as_array().unwrap().iter().map(|x| x.as_str().unwrap_or("").to_string()).collect();
            self.p.enums.push((name.clone(), v));
        }
        for (name, nt) in j["nominals"].as_object().into_iter().flatten() {
            let id = self.numtype(nt);
            self.nominals.insert(name.clone(), id);
        }
        for (i, c) in j["consts"].as_array().into_iter().flatten().enumerate() {
            self.const_ids.insert(s(c, "name").to_string(), i as u32);
            self.p.global_names.push(s(c, "name").to_string());
        }
        // reserve function ids: top-level functions, then every method once per owner
        let mut pending: Vec<(u32, &'a J, Option<String>)> = vec![];
        for (name, f) in j["functions"].as_object().into_iter().flatten() {
            let id = self.reserve(name);
            self.func_ids.insert(name.clone(), id);
            pending.push((id, f, None));
        }
        for (cname, c) in j["classes"].as_object().into_iter().flatten() {
            self.class_json.insert(cname.clone(), c);
            let cid = self.p.classes.len() as u32;
            self.p.class_ids.insert(cname.clone(), cid);
            let mut fields = vec![];
            let mut field_index = HashMap::new();
            for (i, f) in c["fields"].as_array().into_iter().flatten().enumerate() {
                field_index.insert(s(f, "name").to_string(), i);
                fields.push(FieldInfo {
                    ty: f["type"].clone(),
                    default: None,
                    name: s(f, "name").to_string(),
                    confidential: f["confidential"].as_bool().unwrap_or(false),
                    num: None,
                    limits: None,
                });
            }
            self.p.classes.push(ClassInfo { name: cname.clone(), fields, field_index, methods: HashMap::new() });
        }
        for (cname, c) in j["classes"].as_object().into_iter().flatten() {
            let cid = self.p.class_ids[cname] as usize;
            for (mname, m) in c["methods"].as_object().into_iter().flatten() {
                let owner = s(m, "owner").to_string();
                let key = (owner.clone(), mname.clone());
                let id = match self.method_ids.get(&key) {
                    Some(&id) => id,
                    None => {
                        let id = self.reserve(&format!("{owner}.{mname}"));
                        self.method_ids.insert(key, id);
                        pending.push((id, m, Some(owner.clone())));
                        id
                    }
                };
                self.p.classes[cid].methods.insert(mname.clone(), id);
            }
        }
        // agents: actions (self is the agent), constraints and reviews
        let mut agent_pending: Vec<(u32, &'a J, String)> = vec![];
        let mut check_pending: Vec<(u32, &'a J, String)> = vec![];
        if let Some(u) = j["user"].as_object() {
            let g = |k: &str| u.get(k).and_then(|x| x.as_str()).unwrap_or("").to_string();
            self.p.user = Some((g("name"), g("role")));
            self.p.user_dept = g("department");
        }
        for (dn, roles) in j["departments"].as_object().into_iter().flatten() {
            let r = roles.as_array().into_iter().flatten().map(|x| x.as_str().unwrap_or("").to_string()).collect();
            self.p.departments.insert(dn.clone(), r);
        }
        let mut handler_pending: Vec<(u32, Option<u32>, &'a J)> = vec![];
        for (ev, hs) in j["handlers"].as_object().into_iter().flatten() {
            let mut list = vec![];
            for h in hs.as_array().into_iter().flatten() {
                let body = self.reserve(&format!("on {ev}"));
                let cond = if h["cond"].is_null() { None } else { Some(self.reserve(&format!("on {ev} when"))) };
                let nparams = h["params"].as_array().map(|a| a.len()).unwrap_or(1);
                list.push(EventHandler { cond, body, nparams });
                handler_pending.push((body, cond, h));
            }
            self.p.events.push((ev.clone(), list));
        }
        for (aname, a) in j["agents"].as_object().into_iter().flatten() {
            let aid = self.p.agents.len() as u32;
            self.p.agent_ids.insert(aname.clone(), aid);
            let mut methods = HashMap::new();
            for (mname, m) in a["methods"].as_object().into_iter().flatten() {
                let id = self.reserve(&format!("{aname}.{mname}"));
                methods.insert(mname.clone(), (id, m["consult"].as_bool().unwrap_or(false)));
                agent_pending.push((id, m, aname.clone()));
            }
            let mut checks = |key: &str, c: &mut Self| -> Vec<Check> {
                let mut out = vec![];
                for cj in a[key].as_array().into_iter().flatten() {
                    let id = c.reserve(&format!("{aname}.{} {key}", s(cj, "name")));
                    let num = c.numtype(&cj["num"]);
                    let ctx: Vec<String> = cj["context"].as_array().into_iter().flatten()
                        .map(|x| x.as_str().unwrap_or("").to_string()).collect();
                    let mut bindings = HashMap::new();
                    for (mk, b) in cj["bindings"].as_object().into_iter().flatten() {
                        let v = b.as_object().map(|bm| {
                            ctx.iter().map(|n| bm.get(n).and_then(|x| x.as_str()).unwrap_or("").to_string()).collect()
                        });
                        bindings.insert(mk.clone(), v);
                    }
                    out.push(Check { name: s(cj, "name").to_string(), num, func: id, bindings });
                    check_pending.push((id, cj, aname.clone()));
                }
                out
            };
            let constraints = checks("constraints", &mut self);
            let reviews = checks("reviews", &mut self);
            let roles = a["signoff_roles"].as_array().into_iter().flatten()
                .map(|x| x.as_str().unwrap_or("").to_string()).collect();
            self.p.agents.push(AgentInfo { name: aname.clone(), methods, constraints, reviews, signoff_roles: roles });
        }
        // field types and limits
        for (cname, c) in j["classes"].as_object().into_iter().flatten() {
            let cid = self.p.class_ids[cname] as usize;
            for (i, f) in c["fields"].as_array().into_iter().flatten().enumerate() {
                let num = self.numtype(&f["num"]);
                self.p.classes[cid].fields[i].num = num;
                if !f["default"].is_null() {
                    let d = f["default"].clone();
                    let id = self.thunk(&format!("{cname}.{} default", s(f, "name")), |c| c.expr(&d));
                    self.p.classes[cid].fields[i].default = Some(id);
                }
                if !f["lo"].is_null() && !f["hi"].is_null() {
                    let id = self.thunk(&format!("{cname}.{} limits", s(f, "name")), |c| {
                        c.expr(&f["lo"]);
                        c.expr(&f["hi"]);
                        c.emit(Op::MakeList(2));
                    });
                    self.p.classes[cid].fields[i].limits = Some(id);
                }
            }
        }
        for (id, f, owner) in pending {
            self.function(id, f, owner);
        }
        self.p.func_ids = self.func_ids.clone();
        for (id, m, aname) in agent_pending {
            self.function_with(id, m, Some(aname.clone()), true);
            let aid = self.p.agent_ids[&aname] as usize;
            let cons: Vec<u32> = self.p.agents[aid].constraints.iter().map(|c| c.func).collect();
            self.p.funcs[id as usize].calls.extend(cons);
        }
        for (body, cond, h) in handler_pending {
            let params: Vec<J> = h["params"].as_array().into_iter().flatten()
                .map(|n| serde_json::json!({"name": n, "num": null, "default": null})).collect();
            let f = serde_json::json!({"params": params, "ret": null, "body": h["body"].clone()});
            self.function_with(body, &f, None, false);
            if let Some(c) = cond {
                let ret = serde_json::json!([{"t": "Return", "expr": h["cond"].clone(), "because": null}]);
                let f = serde_json::json!({"params": params, "ret": null, "body": ret});
                self.function_with(c, &f, None, false);
            }
        }
        for (id, cj, aname) in check_pending {
            let mut params = vec![serde_json::json!({"name": s(cj, "param"), "num": cj["num"].clone(), "default": null})];
            for n in cj["context"].as_array().into_iter().flatten() {
                params.push(serde_json::json!({"name": n, "num": null, "default": null}));
            }
            let f = serde_json::json!({"params": params, "ret": null, "body": cj["body"].clone()});
            self.function_with(id, &f, Some(aname), false);
        }
        // consts, main and tests
        let consts = &j["consts"];
        self.p.global_init = self.thunk("<consts>", |c| {
            for (i, item) in consts.as_array().into_iter().flatten().enumerate() {
                c.expr(&item["expr"]);
                if let Some(nt) = c.type_num(&item["type"]) {
                    c.emit(Op::Coerce(nt));
                }
                c.emit(Op::SetGlobal(i as u32));
            }
            c.emit(Op::Nil);
        });
        let main = &j["main"];
        self.p.main = self.thunk("<main>", |c| {
            c.block_flat(main);
            c.emit(Op::Nil);
        });
        let tests: Vec<(String, &J)> =
            j["tests"].as_array().into_iter().flatten().map(|t| (s(t, "name").to_string(), &t["body"])).collect();
        for (name, body) in tests {
            let id = self.thunk(&format!("test {name}"), |c| {
                c.block_flat(body);
                c.emit(Op::Nil);
            });
            self.p.tests.push((name, id));
        }
        self.p
    }

    fn reserve(&mut self, name: &str) -> u32 {
        self.p.funcs.push(Func {
            name: name.to_string(),
            code: vec![],
            nlocals: 0,
            nparams: 0,
            param_names: vec![],
            param_types: vec![],
            defaults: vec![],
            ret: None,
            handlers: vec![],
            calls: vec![],
            unsupported: vec![],
        });
        (self.p.funcs.len() - 1) as u32
    }

    fn finish(&mut self, id: u32, st: FnState) {
        let f = &mut self.p.funcs[id as usize];
        f.code = st.code;
        f.nlocals = st.nlocals;
        f.handlers = st.handlers;
        f.calls = st.calls;
        f.unsupported = st.unsupported;
    }

    /// A function with no parameters, compiled with no visible locals (defaults, limits, main).
    fn thunk(&mut self, name: &str, body: impl FnOnce(&mut Self)) -> u32 {
        let id = self.reserve(name);
        self.st.push(FnState::new(None));
        body(self);
        self.emit(Op::Return);
        let st = self.st.pop().unwrap();
        self.finish(id, st);
        id
    }

    fn function(&mut self, id: u32, f: &J, owner: Option<String>) {
        self.function_with(id, f, owner, false)
    }

    fn function_with(&mut self, id: u32, f: &J, owner: Option<String>, agent: bool) {
        let mut st = FnState::new(owner.clone());
        st.agent = agent;
        let mut names = vec![];
        if owner.is_some() {
            st.scopes[0].insert("self".into(), 0);
            st.nlocals = 1;
            names.push("self".to_string());
        }
        let params = f["params"].as_array().cloned().unwrap_or_default();
        for p in &params {
            let n = st.nlocals as u16;
            st.scopes[0].insert(s(p, "name").to_string(), n);
            st.nlocals += 1;
            names.push(s(p, "name").to_string());
        }
        let mut ptypes = vec![];
        let mut defaults = vec![];
        if owner.is_some() {
            ptypes.push(None);
            defaults.push(None);
        }
        for p in &params {
            ptypes.push(self.numtype(&p["num"]));
            if p["default"].is_null() {
                defaults.push(None);
            } else {
                let d = p["default"].clone();
                let tid = self.thunk(&format!("default {}", s(p, "name")), |c| c.expr(&d));
                defaults.push(Some(tid));
            }
        }
        let ret = self.numtype(&f["ret"]);
        self.st.push(st);
        self.block_flat(&f["body"]);
        self.emit(Op::Nil);
        if agent {
            self.emit(Op::Nil);
            self.emit(Op::SetTrace);
        }
        self.emit(Op::Return);
        let st = self.st.pop().unwrap();
        self.finish(id, st);
        let func = &mut self.p.funcs[id as usize];
        func.nparams = names.len();
        func.param_names = names;
        func.param_types = ptypes;
        func.defaults = defaults;
        func.ret = ret;
    }

    // ---- statements ---------------------------------------------------------------------------

    fn block_flat(&mut self, stmts: &J) {
        for st in stmts.as_array().into_iter().flatten() {
            self.stmt(st);
        }
    }

    fn block(&mut self, stmts: &J) {
        self.push_scope();
        self.block_flat(stmts);
        self.pop_scope();
    }

    fn stmt(&mut self, n: &J) {
        match s(n, "t") {
            "Let" => {
                self.expr(&n["expr"]);
                if let Some(nt) = self.type_num(&n["type"]) {
                    self.emit(Op::Coerce(nt));
                }
                let slot = self.declare(s(n, "name"));
                self.emit(Op::Store(slot));
            }
            "Assign" => self.assign(n),
            "ExprStmt" => {
                self.expr(&n["expr"]);
                self.emit(Op::Pop);
            }
            "If" => {
                self.expr(&n["cond"]);
                let jf = self.emit(Op::JumpF(0));
                self.block(&n["then"]);
                if n["els"].is_null() {
                    self.patch(jf);
                } else {
                    let j = self.emit(Op::Jump(0));
                    self.patch(jf);
                    self.block(&n["els"]);
                    self.patch(j);
                }
            }
            "While" => {
                let counter = self.new_slot();
                let zero = self.konst(Value::num(0.0));
                self.emit(Op::Const(zero));
                self.emit(Op::Store(counter));
                let top = self.here();
                self.expr(&n["cond"]);
                let jf = self.emit(Op::JumpF(0));
                let p = self.pos(n);
                self.emit(Op::LoopCheck(counter, p));
                self.enter_loop();
                self.block(&n["body"]);
                let lp = self.st.last_mut().unwrap().loops.pop().unwrap();
                for c in lp.continues {
                    self.set_jump(c, top);
                }
                self.emit(Op::Jump(top));
                self.patch(jf);
                for b in lp.breaks {
                    self.patch(b);
                }
            }
            "ForC" => {
                self.push_scope();
                if !n["init"].is_null() {
                    self.stmt(&n["init"]);
                }
                let counter = self.new_slot();
                let zero = self.konst(Value::num(0.0));
                self.emit(Op::Const(zero));
                self.emit(Op::Store(counter));
                let top = self.here();
                let mut jf = None;
                if !n["cond"].is_null() {
                    self.expr(&n["cond"]);
                    jf = Some(self.emit(Op::JumpF(0)));
                }
                let p = self.pos(n);
                self.emit(Op::LoopCheck(counter, p));
                self.enter_loop();
                self.block(&n["body"]);
                let lp = self.st.last_mut().unwrap().loops.pop().unwrap();
                for c in lp.continues {
                    self.patch(c);
                }
                if !n["update"].is_null() {
                    self.stmt(&n["update"]);
                }
                self.emit(Op::Jump(top));
                if let Some(jf) = jf {
                    self.patch(jf);
                }
                for b in lp.breaks {
                    self.patch(b);
                }
                self.pop_scope();
            }
            "For" => {
                self.expr(&n["iter"]);
                let it = self.new_slot();
                self.new_slot();
                self.new_slot();
                let p = self.pos(n);
                self.emit(Op::IterStart(it, p));
                let top = self.here();
                let jn = self.emit(Op::IterNext(it, 0));
                self.push_scope();
                let v = self.declare(s(n, "var"));
                self.emit(Op::Store(v));
                if let Some(vv) = n["value_var"].as_str() {
                    self.emit(Op::IterValue(it));
                    let vs = self.declare(vv);
                    self.emit(Op::Store(vs));
                }
                self.enter_loop();
                self.block_flat(&n["body"]);
                let lp = self.st.last_mut().unwrap().loops.pop().unwrap();
                self.pop_scope();
                for c in lp.continues {
                    self.set_jump(c, top);
                }
                self.emit(Op::Jump(top));
                self.patch(jn);
                for b in lp.breaks {
                    self.patch(b);
                }
            }
            "Break" | "Continue" => {
                let st = self.st.last().unwrap();
                let lp_handlers = match st.loops.last() {
                    Some(l) => l.handlers,
                    None => {
                        self.unsupported("break outside a loop");
                        return;
                    }
                };
                self.leave(lp_handlers);
                let j = self.emit(Op::Jump(0));
                let lp = self.st.last_mut().unwrap().loops.last_mut().unwrap();
                if s(n, "t") == "Break" {
                    lp.breaks.push(j);
                } else {
                    lp.continues.push(j);
                }
            }
            "Return" if !self.st.last().unwrap().finals.is_empty() => {
                // keep the value (and reason), run the finally blocks, then return
                if n["expr"].is_null() {
                    self.emit(Op::Nil);
                } else {
                    self.expr(&n["expr"]);
                }
                let val = self.new_slot();
                self.emit(Op::Store(val));
                let agent = self.st.last().unwrap().agent;
                let why = self.new_slot();
                if agent {
                    if n["because"].is_null() {
                        self.emit(Op::Nil);
                    } else {
                        self.expr(&n["because"]);
                    }
                    self.emit(Op::Store(why));
                } else if !n["because"].is_null() {
                    self.expr(&n["because"]);
                    self.emit(Op::Pop);
                }
                self.leave(0);
                self.emit(Op::Load(val));
                if agent {
                    self.emit(Op::Load(why));
                    self.emit(Op::SetTrace);
                }
                self.emit(Op::Return);
            }
            "Return" => {
                if n["expr"].is_null() {
                    self.emit(Op::Nil);
                } else {
                    self.expr(&n["expr"]);
                }
                if self.st.last().unwrap().agent {
                    if n["because"].is_null() {
                        self.emit(Op::Nil);
                    } else {
                        self.expr(&n["because"]);
                    }
                    self.emit(Op::SetTrace);
                } else if !n["because"].is_null() {
                    self.expr(&n["because"]);
                    self.emit(Op::Pop);
                }
                self.emit(Op::Return);
            }
            "Switch" => {
                self.expr(&n["subject"]);
                let tmp = self.new_slot();
                self.emit(Op::Store(tmp));
                let mut ends = vec![];
                for case in n["cases"].as_array().into_iter().flatten() {
                    let mut hits = vec![];
                    for lab in case[0].as_array().into_iter().flatten() {
                        self.emit(Op::Load(tmp));
                        self.expr(lab);
                        let p = self.pos(lab);
                        self.emit(Op::Bin(BinOp::Eq, p));
                        hits.push(self.emit(Op::JumpT(0)));
                    }
                    let skip = self.emit(Op::Jump(0));
                    for h in hits {
                        self.patch(h);
                    }
                    self.block(&case[1]);
                    ends.push(self.emit(Op::Jump(0)));
                    self.patch(skip);
                }
                if !n["default"].is_null() {
                    self.block(&n["default"]);
                }
                for e in ends {
                    self.patch(e);
                }
            }
            "Assert" => {
                self.expr(&n["cond"]);
                let ok = self.emit(Op::JumpT(0));
                if n["message"].is_null() {
                    let c = self.text_const("assertion failed");
                    self.emit(Op::Const(c));
                } else {
                    self.expr(&n["message"]);
                }
                let p = self.pos(n);
                self.emit(Op::AssertFail(p));
                self.patch(ok);
            }
            "AssertThrows" => {
                let p = self.pos(n);
                let h = self.st.last().unwrap().handlers.len() as u32;
                self.st.last_mut().unwrap().handlers.push(Handler::Expect { ip: 0, kind: s(n, "kind").to_string(), pos: p });
                self.emit(Op::TryPush(h));
                self.st.last_mut().unwrap().handler_depth += 1;
                self.block(&n["body"]);
                self.st.last_mut().unwrap().handler_depth -= 1;
                self.emit(Op::TryPop);
                let kc = self.text_const(s(n, "kind"));
                self.emit(Op::ExpectNone(kc, p));
                let here = self.here();
                if let Handler::Expect { ip, .. } = &mut self.st.last_mut().unwrap().handlers[h as usize] {
                    *ip = here;
                }
            }
            "Throw" => {
                self.expr(&n["expr"]);
                let p = self.pos(n);
                self.emit(Op::Throw(p));
            }
            "Try" => self.try_stmt(n),
            "Fail" => {
                self.expr(&n["message"]);
                let kc = self.text_const(s(n, "kind"));
                let p = self.pos(n);
                self.emit(Op::Raise(kc, p));
            }
            "Require" => {
                self.expr(&n["cond"]);
                let ok = self.emit(Op::JumpT(0));
                self.expr(&n["message"]);
                let p = self.pos(n);
                self.emit(Op::AssertFail(p | 0x8000_0000));
                self.patch(ok);
            }
            "Object" => {
                self.expr(&n["message"]);
                self.emit(Op::Object);
            }
            "Emit" => {
                self.expr(&n["expr"]);
                let ev = s(n, "event").to_string();
                let eid = match self.p.events.iter().position(|e| e.0 == ev) {
                    Some(i) => i,
                    None => {
                        self.p.events.push((ev, vec![]));
                        self.p.events.len() - 1
                    }
                };
                let ids: Vec<u32> = self.p.events[eid].1.iter().flat_map(|h| [Some(h.body), h.cond]).flatten().collect();
                self.st.last_mut().unwrap().calls.extend(ids);
                let p = self.pos(n);
                self.emit(Op::Emit(eid as u32, p));
            }
            other => self.unsupported(other),
        }
    }

    /// Leave try blocks down to a handler depth (for return, break, continue): run the
    /// finally blocks on the way out, each outside its own try, and drop the handlers.
    fn leave(&mut self, down_to: usize) {
        let (saved_depth, saved_fd, finals) = {
            let st = self.st.last().unwrap();
            (st.handler_depth, st.finally_depth, st.finals.clone())
        };
        let mut depth = saved_depth;
        for k in (0..finals.len()).rev() {
            let (d, body) = &finals[k];
            if *d < down_to {
                break;
            }
            for _ in *d..depth {
                self.emit(Op::TryPop);
            }
            depth = *d;
            {
                let st = self.st.last_mut().unwrap();
                st.handler_depth = *d;
                st.finally_depth = k;
                st.finals.truncate(k);
            }
            self.block(body);
        }
        for _ in down_to..depth {
            self.emit(Op::TryPop);
        }
        let st = self.st.last_mut().unwrap();
        st.handler_depth = saved_depth;
        st.finally_depth = saved_fd;
        st.finals = finals;
    }

    fn enter_loop(&mut self) {
        let depth = self.st.last().unwrap().handler_depth;
        self.st.last_mut().unwrap().loops.push(Loop { breaks: vec![], continues: vec![], handlers: depth });
    }

    fn set_jump(&mut self, at: usize, target: u32) {
        let st = self.st.last_mut().unwrap();
        st.code[at] = Op::Jump(target);
    }

    fn try_stmt(&mut self, n: &J) {
        let has_final = !n["final"].is_null();
        let has_handler = !n["handler"].is_null();
        let mut fin_h = 0u32;
        let mut err_slot = 0u16;
        if has_final {
            err_slot = self.new_slot();
            fin_h = self.st.last().unwrap().handlers.len() as u32;
            self.st.last_mut().unwrap().handlers.push(Handler::Finally { ip: 0, slot: err_slot });
            self.emit(Op::TryPush(fin_h));
            let st = self.st.last_mut().unwrap();
            st.finals.push((st.handler_depth, n["final"].clone()));
            st.handler_depth += 1;
            st.finally_depth += 1;
        }
        if has_handler {
            self.push_scope();
            let var = n["var"].as_str().map(|v| v.to_string());
            let var_slot = var.as_ref().map(|v| self.declare(v));
            self.pop_scope();
            let h = self.st.last().unwrap().handlers.len() as u32;
            self.st.last_mut().unwrap().handlers.push(Handler::Catch { ip: 0, var: var_slot });
            self.emit(Op::TryPush(h));
            self.st.last_mut().unwrap().handler_depth += 1;
            self.block(&n["body"]);
            self.st.last_mut().unwrap().handler_depth -= 1;
            self.emit(Op::TryPop);
            let skip = self.emit(Op::Jump(0));
            let here = self.here();
            if let Handler::Catch { ip, .. } = &mut self.st.last_mut().unwrap().handlers[h as usize] {
                *ip = here;
            }
            self.push_scope();
            if let (Some(v), Some(slot)) = (var, var_slot) {
                self.st.last_mut().unwrap().scopes.last_mut().unwrap().insert(v, slot);
            }
            self.block_flat(&n["handler"]);
            self.pop_scope();
            self.patch(skip);
        } else {
            self.block(&n["body"]);
        }
        if has_final {
            {
                let st = self.st.last_mut().unwrap();
                st.handler_depth -= 1;
                st.finally_depth -= 1;
                st.finals.pop();
            }
            self.emit(Op::TryPop);
            self.block(&n["final"]);
            let end = self.emit(Op::Jump(0));
            let here = self.here();
            if let Handler::Finally { ip, .. } = &mut self.st.last_mut().unwrap().handlers[fin_h as usize] {
                *ip = here;
            }
            self.block(&n["final"]);
            self.emit(Op::Rethrow(err_slot));
            self.patch(end);
        }
    }

    fn assign(&mut self, n: &J) {
        let target = &n["target"];
        match s(target, "t") {
            "Name" => {
                self.expr(&n["expr"]);
                match self.lookup(s(target, "name")) {
                    Some(slot) => {
                        self.emit(Op::Assign(slot));
                    }
                    None => self.unsupported("assignment to a name that is not a local variable"),
                }
            }
            "Index" => {
                self.expr(&n["expr"]);
                self.expr(&target["obj"]);
                self.expr(&target["index"]);
                let p = self.pos(target);
                self.emit(Op::SetIndex(p));
            }
            "Member" => {
                self.expr(&n["expr"]);
                self.expr(&target["obj"]);
                let name = self.name_id(s(target, "name"));
                let p = self.pos(n);
                self.emit(Op::SetField(name, p));
            }
            other => self.unsupported(&format!("assignment to {other}")),
        }
    }

    // ---- expressions --------------------------------------------------------------------------

    pub fn expr(&mut self, n: &J) {
        match s(n, "t") {
            "Num" => {
                let v = n["value"].as_f64().unwrap_or(0.0);
                let u = self.p.units.parse(&n["units"]);
                let c = self.konst(Value::Num(v, u));
                self.emit(Op::Const(c));
            }
            "Str" => {
                let c = self.text_const(s(n, "value"));
                self.emit(Op::Const(c));
            }
            "Bool" => {
                self.emit(if n["value"].as_bool().unwrap_or(false) { Op::True } else { Op::False });
            }
            "NoneLit" => {
                self.emit(Op::Nil);
            }
            "Name" => self.name(n),
            "SelfRef" => match self.lookup("self") {
                Some(slot) => {
                    self.emit(Op::Load(slot));
                }
                None => self.unsupported("self outside a method"),
            },
            "ListLit" => {
                let items = n["items"].as_array().cloned().unwrap_or_default();
                for x in &items {
                    self.expr(x);
                }
                self.emit(Op::MakeList(items.len() as u32));
            }
            "MapLit" => {
                let entries = n["entries"].as_array().cloned().unwrap_or_default();
                for e in &entries {
                    self.expr(&e[0]);
                    self.expr(&e[1]);
                }
                self.emit(Op::MakeMap(entries.len() as u32));
            }
            "Interp" => {
                let parts = n["parts"].as_array().cloned().unwrap_or_default();
                for p in &parts {
                    if let Some(t) = p.as_str() {
                        let c = self.text_const(t);
                        self.emit(Op::Const(c));
                    } else {
                        self.expr(p);
                    }
                }
                self.emit(Op::Concat(parts.len() as u32));
            }
            "Unary" => {
                self.expr(&n["expr"]);
                if s(n, "op") == "not" {
                    self.emit(Op::Not);
                } else {
                    self.emit(Op::Neg);
                }
            }
            "Binary" => self.binary(n),
            "Ternary" => {
                self.expr(&n["cond"]);
                let jf = self.emit(Op::JumpF(0));
                self.expr(&n["then"]);
                let j = self.emit(Op::Jump(0));
                self.patch(jf);
                self.expr(&n["els"]);
                self.patch(j);
            }
            "UnitConv" => {
                self.expr(&n["obj"]);
                let u = self.p.units.parse(&n["units"]);
                self.p.unit_list.push(u);
                let id = (self.p.unit_list.len() - 1) as u32;
                self.emit(Op::Convert(id));
            }
            "Member" => {
                let obj = &n["obj"];
                if s(obj, "t") == "Name" && self.lookup(s(obj, "name")).is_none() {
                    if let Some(&eid) = self.enum_ids.get(s(obj, "name")) {
                        let vals = &self.p.enums[eid as usize].1;
                        if let Some(i) = vals.iter().position(|v| v == s(n, "name")) {
                            self.emit(Op::Enum(eid, i as u32));
                            return;
                        }
                    }
                }
                self.expr(obj);
                let name = self.name_id(s(n, "name"));
                let p = self.pos(n);
                self.emit(Op::GetField(name, p));
            }
            "Index" => {
                self.expr(&n["obj"]);
                self.expr(&n["index"]);
                let p = self.pos(n);
                self.emit(Op::Index(p));
            }
            "Call" => self.call(n),
            "Match" => self.match_expr(n),
            "Lambda" => self.lambda(n),
            "Consult" => {
                self.expr(&n["prompt"]);
                // the AI may call the program's functions as tools
                let tools: Vec<u32> = n["tools"].as_array().into_iter().flatten()
                    .filter_map(|t| self.func_ids.get(s(t, "name")).copied()).collect();
                self.st.last_mut().unwrap().calls.extend(tools);
                let id = n["id"].as_u64().unwrap_or(0) as u32;
                let p = self.pos(n);
                self.emit(Op::Consult(id, p));
            }
            other => self.unsupported(other),
        }
    }

    fn name(&mut self, n: &J) {
        if let Some(ev) = n["enum_value"].as_array() {
            let en = ev[0].as_str().unwrap_or("");
            let vn = ev[1].as_str().unwrap_or("");
            if let Some(&eid) = self.enum_ids.get(en) {
                if let Some(i) = self.p.enums[eid as usize].1.iter().position(|v| v == vn) {
                    self.emit(Op::Enum(eid, i as u32));
                    return;
                }
            }
        }
        let name = s(n, "name");
        if let Some(slot) = self.lookup(name) {
            self.emit(Op::Load(slot));
        } else if let Some(&g) = self.const_ids.get(name) {
            self.emit(Op::Global(g));
        } else if name == "HIPAA_SAFE_HARBOR" || name == "GDPR" {
            let c = self.text_const(name);
            self.emit(Op::Const(c));
        } else {
            self.unsupported(&format!("name {name}"));
        }
    }

    fn binary(&mut self, n: &J) {
        let op = s(n, "op");
        if op == "and" || op == "or" {
            self.expr(&n["left"]);
            let j = if op == "and" { self.emit(Op::JumpF(0)) } else { self.emit(Op::JumpT(0)) };
            self.expr(&n["right"]);
            self.emit(Op::ToBool);
            let end = self.emit(Op::Jump(0));
            self.patch(j);
            self.emit(if op == "and" { Op::False } else { Op::True });
            self.patch(end);
            return;
        }
        let b = match op {
            "+" => BinOp::Add,
            "-" => BinOp::Sub,
            "*" => BinOp::Mul,
            "/" => BinOp::Div,
            "%" => BinOp::Mod,
            "<" => BinOp::Lt,
            "<=" => BinOp::Le,
            ">" => BinOp::Gt,
            ">=" => BinOp::Ge,
            "==" => BinOp::Eq,
            "!=" => BinOp::Ne,
            other => {
                self.unsupported(&format!("operator {other}"));
                return;
            }
        };
        self.expr(&n["left"]);
        self.expr(&n["right"]);
        let p = self.pos(n);
        self.emit(Op::Bin(b, p));
    }

    /// v2.7: match subject { patterns -> value ... else -> value }
    fn match_expr(&mut self, n: &J) {
        self.expr(&n["subject"]);
        let tmp = self.new_slot();
        self.emit(Op::Store(tmp));
        let mut ends = vec![];
        for arm in n["arms"].as_array().into_iter().flatten() {
            let mut hits = vec![];
            for pat in arm["patterns"].as_array().into_iter().flatten() {
                let p = self.pos(pat);
                match s(pat, "kind") {
                    "value" => {
                        self.emit(Op::Load(tmp));
                        self.expr(&pat["value"]);
                        self.emit(Op::Bin(BinOp::Eq, p));
                        hits.push(self.emit(Op::JumpT(0)));
                    }
                    "cmp" => {
                        let op = match s(pat, "op") {
                            "<" => BinOp::Lt,
                            "<=" => BinOp::Le,
                            ">" => BinOp::Gt,
                            _ => BinOp::Ge,
                        };
                        self.emit(Op::Load(tmp));
                        self.expr(&pat["value"]);
                        self.emit(Op::Bin(op, p));
                        hits.push(self.emit(Op::JumpT(0)));
                    }
                    _ => {
                        self.emit(Op::Load(tmp));
                        self.expr(&pat["lo"]);
                        self.emit(Op::Bin(BinOp::Ge, p));
                        let miss = self.emit(Op::JumpF(0));
                        self.emit(Op::Load(tmp));
                        self.expr(&pat["hi"]);
                        let op = if pat["open_hi"].as_bool().unwrap_or(false) { BinOp::Lt } else { BinOp::Le };
                        self.emit(Op::Bin(op, p));
                        hits.push(self.emit(Op::JumpT(0)));
                        self.patch(miss);
                    }
                }
            }
            let skip = self.emit(Op::Jump(0));
            for h in hits {
                self.patch(h);
            }
            self.expr(&arm["body"]);
            ends.push(self.emit(Op::Jump(0)));
            self.patch(skip);
        }
        if n["default"].is_null() {
            let pre = self.text_const("no arm of this match covers ");
            self.emit(Op::Const(pre));
            self.emit(Op::Load(tmp));
            self.emit(Op::Concat(2));
            let kc = self.text_const("MissingCase");
            let p = self.pos(n);
            self.emit(Op::Raise(kc, p));
        } else {
            self.expr(&n["default"]);
        }
        for e in ends {
            self.patch(e);
        }
    }

    fn lambda(&mut self, n: &J) {
        let params: Vec<String> =
            n["params"].as_array().into_iter().flatten().map(|p| p.as_str().unwrap_or("").to_string()).collect();
        let mut names = vec![];
        collect_names(&n["body"], &mut names);
        let mut caps: Vec<(String, u16)> = vec![];
        for nm in names {
            if params.contains(&nm) || caps.iter().any(|c| c.0 == nm) {
                continue;
            }
            if let Some(slot) = self.lookup(&nm) {
                caps.push((nm, slot));
            }
        }
        let id = self.reserve("<lambda>");
        let owner = self.st.last().unwrap().owner.clone();
        let mut st = FnState::new(owner);
        for (i, (nm, _)) in caps.iter().enumerate() {
            st.scopes[0].insert(nm.clone(), i as u16);
        }
        for (i, p) in params.iter().enumerate() {
            st.scopes[0].insert(p.clone(), (caps.len() + i) as u16);
        }
        st.nlocals = caps.len() + params.len();
        self.st.push(st);
        self.expr(&n["body"]);
        self.emit(Op::Return);
        let st = self.st.pop().unwrap();
        self.finish(id, st);
        {
            let f = &mut self.p.funcs[id as usize];
            f.nparams = caps.len() + params.len();
            f.param_types = vec![None; f.nparams];
            f.defaults = vec![None; f.nparams];
        }
        for (_, slot) in &caps {
            self.emit(Op::Load(*slot));
        }
        self.st.last_mut().unwrap().calls.push(id);
        self.emit(Op::MakeClosure(id, caps.len() as u32));
    }

    fn args(&mut self, n: &J) -> (usize, Vec<String>) {
        let args = n["args"].as_array().cloned().unwrap_or_default();
        for a in &args {
            self.expr(a);
        }
        let mut kw = vec![];
        for pair in n["kwargs"].as_array().into_iter().flatten() {
            kw.push(pair[0].as_str().unwrap_or("").to_string());
            self.expr(&pair[1]);
        }
        (args.len(), kw)
    }

    fn callsite(&mut self, target: u32, name: &str, npos: usize, kw: Vec<String>, n: &J) -> u32 {
        let pos = self.pos(n);
        self.p.callsites.push(CallSite { target, name: Rc::from(name), npos, kw, pos });
        (self.p.callsites.len() - 1) as u32
    }

    fn call(&mut self, n: &J) {
        let f = &n["func"];
        match s(f, "t") {
            "Member" => {
                let method = n["method"].as_str().unwrap_or(s(f, "name")).to_string();
                if s(&f["obj"], "t") == "SuperRef" {
                    let owner = self.st.last().unwrap().owner.clone().unwrap_or_default();
                    let parent = self.class_json.get(&owner).and_then(|c| c["parent"].as_str()).map(|x| x.to_string());
                    let target = parent.and_then(|p| self.p.class_ids.get(&p).copied())
                        .and_then(|cid| self.p.classes[cid as usize].methods.get(&method).copied());
                    match (target, self.lookup("self")) {
                        (Some(fid), Some(slot)) => {
                            self.emit(Op::Load(slot));
                            let (np, kw) = self.args(n);
                            let cs = self.callsite(fid, &method, np + 1, kw, n);
                            self.st.last_mut().unwrap().calls.push(fid);
                            self.emit(Op::Call(cs));
                        }
                        _ => self.unsupported("super call"),
                    }
                    return;
                }
                self.expr(&f["obj"]);
                let (np, kw) = self.args(n);
                let nid = self.name_id(&method);
                let cs = self.callsite(nid, &method, np, kw, n);
                // every method with this name may run
                let mut ids: Vec<u32> = self.p.classes.iter().filter_map(|c| c.methods.get(&method).copied()).collect();
                ids.extend(self.p.agents.iter().filter_map(|a| a.methods.get(&method).map(|m| m.0)));
                self.st.last_mut().unwrap().calls.extend(ids);
                self.emit(Op::CallMethod(cs));
            }
            "Name" => {
                let name = s(f, "name").to_string();
                if let Some(&cid) = self.p.class_ids.get(&name) {
                    self.construct(cid, n);
                } else if let Some(&aid) = self.p.agent_ids.get(&name) {
                    self.emit(Op::MakeAgent(aid));
                } else if let Some(nt) = self.nominals.get(&name).copied() {
                    let args = n["args"].as_array().cloned().unwrap_or_default();
                    if let Some(a) = args.first() {
                        self.expr(a);
                    } else {
                        self.emit(Op::Nil);
                    }
                    if let Some(nt) = nt {
                        self.emit(Op::Coerce(nt));
                    }
                } else if let Some(&fid) = self.func_ids.get(&name) {
                    let (np, kw) = self.args(n);
                    let cs = self.callsite(fid, &name, np, kw, n);
                    self.st.last_mut().unwrap().calls.push(fid);
                    self.emit(Op::Call(cs));
                } else if ["load", "from_json", "read_json", "extract", "find", "find_by_id", "form", "load_fhir"].contains(&name.as_str()) {
                    self.reader_call(&name, n);
                } else if let Some(bid) = BUILTINS.iter().position(|b| *b == name) {
                    let (np, kw) = self.args(n);
                    let cs = self.callsite(bid as u32, &name, np, kw, n);
                    if name == "sum" {
                        if let Some(u) = n.get("unit_hint") {
                            let units = self.p.units.parse(u);
                            self.p.unit_list.push(units);
                            let id = (self.p.unit_list.len() - 1) as u32;
                            self.p.callsites[cs as usize].kw.push(format!("#units{id}"));
                        }
                    }
                    if name == "panel" {
                        let ids: Vec<u32> = self.p.agents.iter().flat_map(|a| a.reviews.iter().map(|r| r.func)).collect();
                        self.st.last_mut().unwrap().calls.extend(ids);
                    }
                    self.emit(Op::Builtin(cs));
                } else {
                    self.unsupported(&format!("built-in {name}()"));
                }
            }
            other => self.unsupported(&format!("call of {other}")),
        }
    }

    /// load(Class, from: "file.csv"), from_json(text, as: Type), read_json(path, as: Type):
    /// the class or type is not a value, so it travels in the call site.
    fn reader_call(&mut self, name: &str, n: &J) {
        let bid = BUILTINS.iter().position(|b| *b == name).unwrap() as u32;
        let args = n["args"].as_array().cloned().unwrap_or_default();
        let kwargs: Vec<(String, J)> = n["kwargs"].as_array().into_iter().flatten()
            .map(|p| (p[0].as_str().unwrap_or("").to_string(), p[1].clone())).collect();
        let marker = if name != "from_json" && name != "read_json" {
            let cname = if name == "extract" {
                kwargs.iter().find(|k| k.0 == "as").map(|k| s(&k.1, "name").to_string()).unwrap_or_default()
            } else {
                args.first().map(|a| s(a, "name").to_string()).unwrap_or_default()
            };
            match self.p.class_ids.get(&cname) {
                Some(&cid) => format!("#class{cid}"),
                None => return self.unsupported(&format!("{name}() of something that is not a class")),
            }
        } else {
            match n.get("as_type") {
                Some(t) => {
                    self.p.types.push(t.clone());
                    format!("#type{}", self.p.types.len() - 1)
                }
                None => return self.unsupported(&format!("{name}() type")),
            }
        };
        let mut npos = 0;
        if name == "load" || name == "load_fhir" {
            match kwargs.iter().find(|k| k.0 == "from") {
                Some((_, e)) => self.expr(e),
                None => return self.unsupported("load() without from:"),
            }
            npos = 1;
        } else {
            let skip = if ["find", "find_by_id", "form"].contains(&name) { 1 } else { 0 };
            for a in args.iter().skip(skip) {
                self.expr(a);
                npos += 1;
            }
        }
        let cs = self.callsite(bid, name, npos, vec![marker], n);
        self.emit(Op::Builtin(cs));
    }

    fn construct(&mut self, cid: u32, n: &J) {
        let cname = self.p.classes[cid as usize].name.clone();
        let cj = self.class_json[&cname];
        let kwargs: HashMap<String, J> = n["kwargs"]
            .as_array()
            .into_iter()
            .flatten()
            .map(|p| (p[0].as_str().unwrap_or("").to_string(), p[1].clone()))
            .collect();
        let fields = cj["fields"].as_array().cloned().unwrap_or_default();
        for (i, fdef) in fields.iter().enumerate() {
            let fname = s(fdef, "name");
            let (src, at) = match kwargs.get(fname) {
                Some(e) => (e.clone(), e.clone()),
                None => (fdef["default"].clone(), n.clone()),
            };
            if src.is_null() {
                self.emit(Op::Nil);
            } else {
                self.expr(&src);
            }
            if let Some(nt) = self.p.classes[cid as usize].fields[i].num {
                self.emit(Op::Coerce(nt));
            }
            if self.p.classes[cid as usize].fields[i].limits.is_some() {
                let p = self.pos(&at);
                self.emit(Op::CheckLimit(cid, i as u32, p));
            }
        }
        let p = self.pos(n);
        self.emit(Op::New(cid, p));
        if cj["invariant"].as_bool().unwrap_or(false) {
            // v2.7: a new object must keep its class's invariants
            let tmp = self.new_slot();
            self.emit(Op::Store(tmp));
            self.emit(Op::Load(tmp));
            let nid = self.name_id("__invariant");
            let cs = self.callsite(nid, "__invariant", 0, vec![], n);
            if let Some(&fid) = self.p.classes[cid as usize].methods.get("__invariant") {
                self.st.last_mut().unwrap().calls.push(fid);
            }
            self.emit(Op::CallMethod(cs));
            self.emit(Op::Pop);
            self.emit(Op::Load(tmp));
        }
    }
}

fn collect_names(n: &J, out: &mut Vec<String>) {
    match n {
        J::Object(m) => {
            if m.get("t").and_then(|t| t.as_str()) == Some("Name") {
                if let Some(x) = m.get("name").and_then(|x| x.as_str()) {
                    out.push(x.to_string());
                }
            }
            if m.get("t").and_then(|t| t.as_str()) == Some("SelfRef") {
                out.push("self".to_string());
            }
            for (k, v) in m {
                if k != "t" {
                    collect_names(v, out);
                }
            }
        }
        J::Array(a) => {
            for x in a {
                collect_names(x, out);
            }
        }
        _ => {}
    }
}
