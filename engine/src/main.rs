//! pulse-engine: runs a Pulse program that the Pulse front end has already checked.
//!
//!   python -m pulse run --engine rust file.pulse
//!
//! reads the exported program (JSON) on standard input. Exit codes: 0 finished, 2 runtime
//! error (JSON on standard error), 3 the program uses something this engine does not run yet
//! (nothing was executed, so the Python engine can run it instead).

mod agent;
mod audit;
mod builtins;
mod compile;
mod events;
mod extra;
mod host;
mod services;
mod nlp;
mod read;
mod value;
mod vm;

use std::collections::HashSet;
use std::io::{BufRead, Write};

fn reachable(p: &compile::Program, roots: &[u32]) -> HashSet<u32> {
    let mut seen = HashSet::new();
    let mut todo: Vec<u32> = roots.to_vec();
    for c in &p.classes {
        for f in &c.fields {
            if let Some(t) = f.limits {
                todo.push(t);
            }
            if let Some(t) = f.default {
                todo.push(t);
            }
        }
    }
    while let Some(f) = todo.pop() {
        if !seen.insert(f) {
            continue;
        }
        let func = &p.funcs[f as usize];
        todo.extend(func.calls.iter().copied());
        todo.extend(func.defaults.iter().flatten().copied());
    }
    seen
}

fn json_str(s: &str) -> String {
    serde_json::to_string(s).unwrap()
}

fn err_json(p: &compile::Program, e: &vm::PErr) -> String {
    let (line, col, file) = if (e.pos as usize) < p.positions.len() {
        let (l, c, f) = p.positions[e.pos as usize];
        (l, c, p.files[f as usize].clone())
    } else {
        (0, 0, String::new())
    };
    format!(
        "{{\"kind\":{},\"message\":{},\"line\":{},\"col\":{},\"file\":{},\"hint\":{}}}",
        json_str(&e.kind),
        json_str(&e.msg),
        line,
        col,
        json_str(&file),
        e.hint.as_ref().map(|h| json_str(h)).unwrap_or_else(|| "null".into())
    )
}

/// Messages for Pulse itself (errors, "unsupported") go to the file named by the second
/// argument when there is one, so the program's own standard error passes straight through.
fn report(msg: &str) {
    if let Some(path) = std::env::args().nth(2) {
        if std::fs::write(&path, format!("{msg}\n")).is_ok() {
            return;
        }
    }
    eprintln!("{msg}");
}

fn real_main() -> i32 {
    let mode = std::env::args().nth(1).unwrap_or_else(|| "run".into());
    // the program is the first line; in host mode the host's answers follow it
    let mut input = String::new();
    if std::io::stdin().lock().read_line(&mut input).is_err() {
        eprintln!("pulse-engine: cannot read the program");
        return 1;
    }
    let j: serde_json::Value = match serde_json::from_str(&input) {
        Ok(j) => j,
        Err(e) => {
            eprintln!("pulse-engine: bad program: {e}");
            return 1;
        }
    };
    if j["format"].as_u64() != Some(1) {
        report("unsupported: program format");
        return 3;
    }
    let p = compile::Compiler::new(&j).compile();
    if let Some(item) = p.unsupported_items.first() {
        report(&format!("unsupported: {item}"));
        return 3;
    }
    let mut roots = vec![p.global_init];
    if mode == "test" {
        roots.extend(p.tests.iter().map(|t| t.1));
    } else {
        roots.push(p.main);
    }
    let reach = reachable(&p, &roots);
    let mut ids: Vec<&u32> = reach.iter().collect();
    ids.sort();
    for f in ids {
        if let Some(u) = p.funcs[*f as usize].unsupported.first() {
            report(&format!("unsupported: {u}"));
            return 3;
        }
    }
    if mode == "compile" {
        return 0;
    }
    let stdout = std::io::stdout();
    let out: Box<dyn Write> = Box::new(std::io::BufWriter::with_capacity(1 << 16, stdout));
    let mut machine = vm::Vm::new(p, out);
    if let Err(e) = machine.init_globals() {
        let _ = machine.out.flush();
        report(&err_json(&machine.p, &e));
        return if e.kind == "Unsupported" { 3 } else { 2 };
    }
    if mode == "test" {
        machine.silent = true;
        let tests: Vec<(String, u32)> = machine.p.tests.clone();
        let mut lines = vec![];
        for (name, f) in tests {
            *machine.clock() = 0.0;
            machine.history.clear();
            let line = match machine.call(f, vec![]) {
                Ok(_) => format!("{{\"name\":{},\"error\":null}}", json_str(&name)),
                Err(e) => {
                    if e.kind == "Unsupported" || e.kind == "InternalError" {
                        report(&format!("unsupported: {}", e.msg));
                        return 3;
                    }
                    format!("{{\"name\":{},\"error\":{}}}", json_str(&name), err_json(&machine.p, &e))
                }
            };
            lines.push(line);
        }
        let mut so = std::io::stdout();
        for l in lines {
            let _ = writeln!(so, "{l}");
        }
        return 0;
    }
    let main = machine.p.main;
    let r = machine.call(main, vec![]);
    let _ = machine.out.flush();
    match r {
        Ok(_) => 0,
        Err(e) => {
            report(&err_json(&machine.p, &e));
            2
        }
    }
}

fn main() {
    // deep recursion in Pulse code needs a big stack
    let child = std::thread::Builder::new().stack_size(512 << 20).spawn(real_main).unwrap();
    let code = child.join().unwrap_or(1);
    std::process::exit(code);
}
