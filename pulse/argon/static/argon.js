/* Argon: the Pulse IDE (front end). Plain JavaScript, no downloads: works offline on Termux. */
"use strict";

// ---- token & API ---------------------------------------------------------------------
const TOKEN = (() => {
  const m = location.hash.match(/token=([\w-]+)/);
  if (m) { sessionStorage.setItem("argon-token", m[1]); history.replaceState(null, "", location.pathname); return m[1]; }
  return sessionStorage.getItem("argon-token") || "";
})();

async function api(route, body) {
  if (window.PulseWeb) return window.PulseWeb.call(route, body);    // Argon in the browser (web/shim.js)
  const opt = { method: body === undefined ? "GET" : "POST", headers: { "X-Argon-Token": TOKEN } };
  if (body !== undefined) { opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
  const r = await fetch("/api/" + route, opt);
  let data = {};
  try { data = await r.json(); } catch (e) { /* empty */ }
  if (!r.ok) throw new Error(data.error || ("HTTP " + r.status));
  return data;
}

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => Array.from(el.querySelectorAll(s));
const esc = s => String(s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
function el(tag, attrs = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") e.className = v; else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (k === "text") e.textContent = v; else e.setAttribute(k, v);
  }
  for (const k of kids) if (k != null) e.append(k.nodeType ? k : document.createTextNode(k));
  return e;
}
function status(msg) { $("#st-msg").textContent = msg; }
// Tell Argon this window is still open (an Argon started from its shortcut stops a few minutes after the last one).
setInterval(() => { api("ping").catch(() => {}); }, 60000);

// Copy a panel's text: the selected part if there is one inside it, else everything.
async function copyPane(sel, btn) {
  const box = $(sel), pick = window.getSelection();
  let text = "";
  if (pick && !pick.isCollapsed && box.contains(pick.anchorNode) && box.contains(pick.focusNode)) text = pick.toString();
  if (!text) text = box.innerText;
  text = text.replace(/\s+$/, "");
  if (!text) { status("Nothing to copy yet"); return; }
  let ok = false;
  try { if (navigator.clipboard && window.isSecureContext) { await navigator.clipboard.writeText(text); ok = true; } } catch (e) {}
  if (!ok) {
    const ta = document.createElement("textarea");
    ta.value = text; ta.setAttribute("readonly", ""); ta.style.position = "fixed"; ta.style.opacity = "0";
    document.body.append(ta); ta.select(); ta.setSelectionRange(0, text.length);
    try { ok = document.execCommand("copy"); } catch (e) {}
    ta.remove();
  }
  const lines = text.split("\n").length;
  status(ok ? `Copied ${lines} line${lines === 1 ? "" : "s"}` : "Copy failed: select the text and use your device's copy");
  if (btn && ok) { const old = btn.innerHTML; btn.textContent = "\u2713 Copied"; setTimeout(() => { btn.innerHTML = old; }, 1200); }
}

// ---- Pulse language data -------------------------------------------------------------
const KEYWORDS = ["import", "class", "inherits", "extends", "confidential", "limit", "action", "agent", "constraint",
  "require", "else", "let", "if", "for", "in", "return", "because", "true", "false", "and", "or", "not", "type",
  "self", "none", "while", "break", "continue", "review", "object", "function", "var", "foreach", "as", "try",
  "catch", "finally", "throw", "null", "this", "elseif", "const", "enum", "switch", "case", "default", "test",
  "assert", "throws", "department", "staff", "agents", "on", "when", "emit", "echo", "protocol", "interface",
  "follows", "implements", "private", "protected", "public", "api", "new", "signoff", "by", "fn",
  "requirement", "hazard", "satisfies", "verifies", "mitigated"];
const SAFETY = new Set(["confidential", "limit", "agent", "constraint", "require", "review", "object", "because", "signoff"]);
const TYPES = ["Number", "Text", "Bool", "String", "int", "double", "float", "boolean", "bool", "void", "List", "Map",
  "Set", "Queue", "ArrayList", "HashMap", "Date", "ICD10", "ICD11", "LOINC", "SNOMED", "Proposal", "Deidentified", "Answer", "Exception"];
const BUILTINS = ["print", "text", "round", "floor", "ceil", "min", "max", "abs", "consult", "panel", "resolve",
  "pseudonymize", "signoff", "administer", "audit_log", "verify_audit", "now", "wait", "doses_given", "total_given",
  "load", "form", "confirm", "load_fhir", "export_fhir", "same_patient", "extract", "mentions", "redact", "records",
  "save", "find", "id_of", "has_consent", "choose", "pick", "number", "is_number", "range", "sum", "sqrt", "pow",
  "read_text", "write_text", "append_text", "file_exists", "to_json", "from_json", "read_json", "write_json", "date",
  "today", "age_years", "age_months", "age_days", "refer", "handover", "inbox", "accept", "decline", "complete",
  "responsible", "find_by_id", "alert", "clear_alert", "alerts", "versions_of", "set", "queue", "format", "random_int",
  "shuffle", "random_seed", "log", "http_get", "http_post", "hl7_field", "hl7_segments", "deidentify", "filter", "map",
  "any", "all", "count", "sort_by", "matches", "find_all", "replace_all", "append", "contains", "length"];
const UNITS = ["mg", "g", "kg", "mcg", "ug", "ng", "lb", "mL", "L", "dL", "uL", "mmol", "umol", "mol", "mEq", "IU",
  "units", "unit", "h", "hour", "hours", "min", "minute", "minutes", "s", "sec", "seconds", "day", "days", "week",
  "weeks", "month", "months", "year", "years", "cm", "m", "mm", "in", "degC", "degF", "K", "bpm", "mmHg", "kPa",
  "percent", "breaths", "drops", "gtt", "m2", "cal", "kcal", "Cel"];
const KW = new Set(KEYWORDS), TY = new Set(TYPES), BI = new Set(BUILTINS), UN = new Set(UNITS);

// tokenizer for highlighting: returns html for a whole text
function highlight(src) {
  let out = "", i = 0; const n = src.length;
  let prevNum = false;
  const push = (cls, s) => { out += cls ? `<span class="${cls}">${esc(s)}</span>` : esc(s); };
  while (i < n) {
    const c = src[i];
    if (c === "/" && src[i + 1] === "/") {
      let j = src.indexOf("\n", i); if (j < 0) j = n;
      push(src[i + 2] === "/" ? "d" : "c", src.slice(i, j)); i = j; prevNum = false; continue;
    }
    if (c === "/" && src[i + 1] === "*") {
      let j = src.indexOf("*/", i + 2); j = j < 0 ? n : j + 2;
      push(src[i + 2] === "*" ? "d" : "c", src.slice(i, j)); i = j; prevNum = false; continue;
    }
    if (c === '"') {
      let j = i + 1, html = '<span class="s">"';
      while (j < n && src[j] !== '"' && src[j] !== "\n") {
        if (src[j] === "\\") { html += esc(src.slice(j, j + 2)); j += 2; continue; }
        if (src[j] === "{" && src[j + 1] !== "{" && !/^\{\d+(,\d*)?\}/.test(src.slice(j, j + 10))) {
          let k = src.indexOf("}", j); if (k < 0 || src.slice(j, k).includes("\n")) k = j;
          html += `<span class="i">${esc(src.slice(j, k + 1))}</span>`; j = k + 1; continue;
        }
        html += esc(src[j]); j++;
      }
      if (src[j] === '"') { html += '"'; j++; }
      out += html + "</span>"; i = j; prevNum = false; continue;
    }
    if (c === "'") {
      let j = i + 1;
      while (j < n && src[j] !== "'") { if (src[j] === "\\") j++; j++; }
      push("s", src.slice(i, Math.min(n, j + 1))); i = j + 1; prevNum = false; continue;
    }
    if (/[0-9]/.test(c)) {
      let j = i; while (j < n && /[0-9._]/.test(src[j])) j++;
      push("n", src.slice(i, j)); i = j; prevNum = true; continue;
    }
    if (/[A-Za-z_$]/.test(c)) {
      let j = i; while (j < n && /[A-Za-z0-9_$]/.test(src[j])) j++;
      const w = src.slice(i, j), bare = w.replace(/^\$/, "");
      let cls = "";
      if (prevNum && UN.has(w)) cls = "u";
      else if (w === "confidential") cls = "p";
      else if (SAFETY.has(w)) cls = "g";
      else if (KW.has(bare)) cls = "k";
      else if (TY.has(bare) || /^[A-Z][a-z0-9]+[A-Za-z0-9]*$/.test(bare) && src[j] !== "(") cls = "t";
      else if (src[j] === "(" ) cls = "f";
      else if (UN.has(w) && /[/*^]\s*$/.test(src.slice(Math.max(0, i - 3), i))) cls = "u";
      push(cls, w); i = j;
      prevNum = cls === "u" ? true : false;
      continue;
    }
    if (c === "/" && prevNum) { push("u", "/"); i++; continue; }
    if ("+-*/%=<>!&|?:^".includes(c)) { push("o", c); i++; if (c !== "^") prevNum = false; continue; }
    if (c === " " || c === "\t") { push("", c); i++; continue; }
    push("", c); i++; prevNum = false;
  }
  return out + "\n";
}

// ---- state ---------------------------------------------------------------------------
const S = {
  tabs: [],           // {path, kind:"file"|"doc", content, saved, problems, outline, sim, scroll, sel, title}
  active: null,
  tree: null,
  expanded: new Set([""]),
  live: true,
  simTab: "output",
  term: null, termNext: 0, termHist: [], termHistI: 0,
  info: null,
};
let editor = null;   // the one editor instance (re-pointed at the active tab)

// ---- editor ----------------------------------------------------------------------------
function makeEditor() {
  const host = $("#editor-host");
  const root = el("div", { class: "editor" });
  const gutter = el("div", { class: "gutter" });
  const box = el("div", { class: "codebox" });
  const layer = el("div", { class: "layer" });
  const cur = el("div", { class: "curline" });
  const marks = el("div");
  const pre = el("pre");
  const ta = el("textarea", { spellcheck: "false", autocapitalize: "off", autocomplete: "off", "aria-label": "Code editor" });
  ta.setAttribute("autocorrect", "off");
  layer.append(cur, marks, pre); box.append(layer, ta); root.append(gutter, box);
  host.append(root);
  const measure = el("span", { style: "position:absolute;visibility:hidden;white-space:pre;font:inherit" }, "MMMMMMMMMM");
  box.append(measure);
  const E = { root, gutter, box, layer, pre, ta, marks, cur, charW: 8, lineH: 20, tab: null };
  E.metrics = () => {
    E.charW = measure.getBoundingClientRect().width / 10 || 8;
    E.lineH = parseFloat(getComputedStyle(ta).lineHeight) || 20;
  };
  E.render = () => {
    pre.innerHTML = highlight(ta.value);
    const lines = ta.value.split("\n").length;
    if (E._lines !== lines) {
      E._lines = lines;
      let h = "";
      for (let k = 1; k <= lines; k++) h += `<div class="gl" data-l="${k}" style="top:${(k - 1) * E.lineH + 4}px">${k}</div>`;
      gutter.innerHTML = h;
    }
    E.renderMarks();
    E.sync();
  };
  E.renderMarks = () => {
    marks.innerHTML = "";
    $$(".gl.e, .gl.w", gutter).forEach(g => g.classList.remove("e", "w"));
    const tab = E.tab; if (!tab) return;
    const lines = ta.value.split("\n");
    for (const p of tab.problems || []) {
      if (!p.line || (p.file && p.file !== tab.path)) continue;
      const text = lines[p.line - 1] ?? "";
      const col = Math.max(1, p.col || 1);
      let end = col - 1; while (end < text.length && /[\w$.]/.test(text[end])) end++;
      const len = Math.max(1, end - (col - 1)) || Math.max(1, text.length - col + 1);
      const sev = p.severity === "warning" ? "w" : "e";
      marks.append(el("div", { class: "squig " + (sev === "w" ? "w" : ""),
        style: `top:${(p.line - 1) * E.lineH + 4}px;left:${(col - 1) * E.charW + 10}px;width:${len * E.charW}px` }));
      const g = gutter.querySelector(`.gl[data-l="${p.line}"]`); if (g) g.classList.add(sev);
    }
    for (const h of E.findHits || []) {
      marks.append(el("div", { class: "findhit", style: `top:${(h.line) * E.lineH + 4}px;left:${h.col * E.charW + 10}px;width:${h.len * E.charW}px` }));
    }
    if (window.IDE) IDE.marks(E, tab);
  };
  E.sync = () => {
    layer.style.transform = `translate(${-ta.scrollLeft}px, ${-ta.scrollTop}px)`;
    gutter.scrollTop = ta.scrollTop;
    $$(".gl", gutter).forEach(g => g.style.transform = `translateY(${-ta.scrollTop}px)`);
    const pos = E.pos();
    cur.style.top = ((pos.line - 1) * E.lineH + 4) + "px";
    $$(".gl.cur", gutter).forEach(g => g.classList.remove("cur"));
    const g = gutter.querySelector(`.gl[data-l="${pos.line}"]`); if (g) g.classList.add("cur");
    $("#st-pos").textContent = `Ln ${pos.line}, Col ${pos.col}`;
  };
  E.pos = (offset = ta.selectionStart) => {
    const before = ta.value.slice(0, offset);
    const line = before.split("\n").length;
    return { line, col: offset - before.lastIndexOf("\n") };
  };
  E.offsetOf = (line, col) => {
    const lines = ta.value.split("\n"); let o = 0;
    for (let k = 0; k < line - 1 && k < lines.length; k++) o += lines[k].length + 1;
    return o + Math.max(0, (col || 1) - 1);
  };
  E.goto = (line, col) => {
    const o = E.offsetOf(line, col);
    ta.focus(); ta.setSelectionRange(o, o);
    const top = (line - 1) * E.lineH;
    if (top < ta.scrollTop || top > ta.scrollTop + ta.clientHeight - 3 * E.lineH) ta.scrollTop = Math.max(0, top - ta.clientHeight / 3);
    E.sync();
  };
  E.insert = (text, selectInside = 0) => {
    ta.focus();
    const a = ta.selectionStart, b = ta.selectionEnd;
    ta.setRangeText(text, a, b, "end");
    if (selectInside) ta.setSelectionRange(a + selectInside, a + selectInside);
    ta.dispatchEvent(new Event("input"));
  };
  ta.addEventListener("scroll", E.sync);
  ta.addEventListener("input", () => { E.render(); onEdit(); completeUpdate(); if (window.AI) AI.typed(E); });
  ["click", "keyup", "select"].forEach(ev => ta.addEventListener(ev, () => { E.sync(); if (ev === "click") completeHide(); if (ev !== "keyup" && window.AI) AI.moved(E); infoSoon(); }));
  ta.addEventListener("keydown", e => editorKey(e, E));
  gutter.addEventListener("mousemove", e => {
    const g = e.target.closest(".gl"); const tab = E.tab;
    if (!g || !tab || !(g.classList.contains("e") || g.classList.contains("w"))) return tipHide();
    const l = +g.dataset.l;
    const msgs = (tab.problems || []).filter(p => p.line === l && (!p.file || p.file === tab.path));
    tipShow(e.clientX + 12, e.clientY + 12, msgs.map(p => `${p.kind}: ${p.message}${p.hint ? "\n" + p.hint : ""}`).join("\n\n"));
  });
  gutter.addEventListener("mouseleave", tipHide);
  new ResizeObserver(() => { E.metrics(); E._lines = -1; E.render(); }).observe(box);
  E.metrics();
  return E;
}

function lineStart(v, o) { return v.lastIndexOf("\n", o - 1) + 1; }

function editorKey(e, E) {
  const ta = E.ta, v = ta.value, a = ta.selectionStart, b = ta.selectionEnd;
  const mod = e.ctrlKey || e.metaKey;
  if (completeKey(e)) return;
  if (window.AI && AI.key(e, E)) return;
  if (window.IDE && IDE.key(e, E)) return;
  if (mod && e.key === "s") { e.preventDefault(); saveActive(); return; }
  if (mod && e.key === "Enter") { e.preventDefault(); runActive("run"); return; }
  if (mod && (e.key === " " || e.code === "Space")) { e.preventDefault(); completeUpdate(true); return; }
  if (mod && e.key === "f") { e.preventDefault(); openFind(); return; }
  if (mod && e.key === "/") {
    e.preventDefault();
    const s = lineStart(v, a), eol = v.indexOf("\n", b); const end = eol < 0 ? v.length : eol;
    const block = v.slice(s, end).split("\n");
    const all = block.every(l => /^\s*\/\//.test(l) || !l.trim());
    const nb = block.map(l => all ? l.replace(/^(\s*)\/\/ ?/, "$1") : (l.trim() ? l.replace(/^(\s*)/, "$1// ") : l)).join("\n");
    ta.setRangeText(nb, s, end, "select"); ta.dispatchEvent(new Event("input")); return;
  }
  if (e.key === "Tab") {
    e.preventDefault();
    if (a !== b && v.slice(a, b).includes("\n")) {
      const s = lineStart(v, a);
      const block = v.slice(s, b).split("\n");
      const nb = block.map(l => e.shiftKey ? l.replace(/^ {1,4}/, "") : "    " + l).join("\n");
      ta.setRangeText(nb, s, b, "select");
    } else if (e.shiftKey) {
      const s = lineStart(v, a); const m = v.slice(s).match(/^ {1,4}/);
      if (m) ta.setRangeText("", s, s + m[0].length, "end");
    } else ta.setRangeText("    ", a, b, "end");
    ta.dispatchEvent(new Event("input")); return;
  }
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    const s = lineStart(v, a); const indent = v.slice(s).match(/^[ \t]*/)[0];
    const prev = v.slice(s, a).trimEnd(), next = v[a];
    let ins = "\n" + indent;
    if (/[{(\[]$/.test(prev)) {
      ins += "    ";
      if ((next === "}" && prev.endsWith("{")) || (next === ")" && prev.endsWith("(")) || (next === "]" && prev.endsWith("["))) {
        ta.setRangeText(ins + "\n" + indent, a, b, "start"); ta.setSelectionRange(a + ins.length, a + ins.length);
        ta.dispatchEvent(new Event("input")); return;
      }
    }
    ta.setRangeText(ins, a, b, "end"); ta.dispatchEvent(new Event("input")); return;
  }
  const pairs = { "(": ")", "[": "]", "{": "}", '"': '"' };
  if (pairs[e.key] && !mod) {
    if (e.key === '"' && v[a] === '"' && a === b) { e.preventDefault(); ta.setSelectionRange(a + 1, a + 1); E.sync(); return; }
    if (a !== b) { e.preventDefault(); ta.setRangeText(e.key + v.slice(a, b) + pairs[e.key], a, b, "end"); ta.dispatchEvent(new Event("input")); return; }
    const nextCh = v[a] || "";
    if (/[\s)\]};,]|^$/.test(nextCh)) {
      e.preventDefault(); ta.setRangeText(e.key + pairs[e.key], a, b, "start"); ta.setSelectionRange(a + 1, a + 1);
      ta.dispatchEvent(new Event("input")); return;
    }
  }
  if ((e.key === ")" || e.key === "]" || e.key === "}") && v[a] === e.key && a === b) {
    e.preventDefault(); ta.setSelectionRange(a + 1, a + 1); E.sync(); return;
  }
  if (e.key === "}" ) {
    const s = lineStart(v, a);
    if (/^\s+$/.test(v.slice(s, a)) && a - s >= 4) { e.preventDefault(); ta.setRangeText("}", a - 4, b, "end"); ta.dispatchEvent(new Event("input")); return; }
  }
  if (e.key === "Backspace" && a === b && a > 0) {
    const pair = v.slice(a - 1, a + 1);
    if (["()", "[]", "{}", '""'].includes(pair)) { e.preventDefault(); ta.setRangeText("", a - 1, a + 1, "end"); ta.dispatchEvent(new Event("input")); }
  }
}

// ---- autocomplete ----------------------------------------------------------------------
let comp = { items: [], i: 0, start: 0, open: false };
function completeWords() {
  const tab = cur();
  const names = (tab && tab.outline && tab.outline.names) || [];
  const words = new Map();
  KEYWORDS.forEach(w => words.set(w, "keyword"));
  TYPES.forEach(w => words.set(w, "type"));
  BUILTINS.forEach(w => words.set(w, "built-in"));
  UNITS.forEach(w => words.has(w) || words.set(w, "unit"));
  (S.libNames || []).forEach(w => words.has(w) || words.set(w, "library"));
  names.forEach(w => words.set(w, "yours"));
  if (tab && tab.kind === "file") (tab.content.match(/[A-Za-z_][A-Za-z0-9_]{2,}/g) || []).forEach(w => words.has(w) || words.set(w, "in file"));
  return words;
}
let compSeq = 0;
function completeUpdate(force = false) {
  if (!editor || !editor.tab) return;
  const ta = editor.ta, a = ta.selectionStart;
  const before = ta.value.slice(0, a);
  const m = before.match(/[A-Za-z_$][A-Za-z0-9_]*$/);
  const word = m ? m[0].replace(/^\$/, "") : "";
  const inComment = /\/\/[^\n]*$/.test(before.slice(lineStart(ta.value, a)));
  if (inComment) return completeHide();
  // after a dot: ask Argon what this object, enum or library has
  if (/[A-Za-z0-9_)\]]\s*\.[A-Za-z0-9_]*$/.test(before) && !/\d\.\d*$/.test(before)) return completeDot();
  if (!force && word.length < 2) return completeHide();
  const words = completeWords();
  const lw = word.toLowerCase();
  const items = [...words.entries()].filter(([w]) => w !== word && w.toLowerCase().startsWith(lw))
    .sort((x, y) => (x[1] === "yours" ? -1 : 0) - (y[1] === "yours" ? -1 : 0) || x[0].length - y[0].length).slice(0, 40)
    .map(([w, kind]) => ({ label: w, insert: w, kind, detail: "", back: 0 }));
  completeShow(items, a - word.length, null);
}
// ---- info bar: what the word at the cursor is (type, units, confidential?) -----------------------
let infoTimer = null, infoSeq = 0;
function infoSoon() {
  clearTimeout(infoTimer);
  infoTimer = setTimeout(infoUpdate, 350);
}
function infoUpdate() {
  const bar = $("#infobar"); if (!bar) return;
  const ta = editor.ta, tab = editor.tab;
  if (!tab || !tab.path || !tab.path.endsWith(".pulse")) { bar.textContent = ""; bar.className = ""; return; }
  const seq = ++infoSeq, offset = ta.selectionStart;
  api("hover", { path: tab.path, content: ta.value, offset }).then(r => {
    if (seq !== infoSeq) return;
    const text = r.text || "";
    bar.textContent = text;
    bar.className = /confidential/.test(text) ? "phi" : "";
    bar.title = text;
  }).catch(() => {});
}

function completeDot() {
  const ta = editor.ta, tab = editor.tab, seq = ++compSeq;
  const offset = ta.selectionStart;
  api("complete", { path: tab.path, content: ta.value, offset }).then(r => {
    if (seq !== compSeq || editor.tab !== tab || ta.selectionStart !== offset) return;
    const typed = ta.value.slice(r.start, offset).split(".").pop();
    if (!r.items || !r.items.length || (r.items.length === 1 && r.items[0].label === typed)) return completeHide();
    completeShow(r.items, r.start, r);
  }).catch(() => completeHide());
}
function completeShow(items, start, info) {
  if (!items.length) return completeHide();
  const a = editor.ta.selectionStart;
  comp = { items, i: 0, start, open: true, info };
  const box = $("#complete");
  box.innerHTML = "";
  if (info && info.type) box.append(el("p", { class: "comp-head", text: info.lib ? `${info.lib} library${info.imported ? "" : " · adds import " + info.lib + ";"}` : info.type }));
  items.forEach((it, k) => box.append(el("div", { class: k === 0 ? "on" : "", title: it.detail || "", onmousedown: ev => { ev.preventDefault(); comp.i = k; completeAccept(); } },
    el("span", { text: it.label }), el("em", { text: it.detail || "" }), el("small", { text: it.kind }))));
  const p = editor.pos(a);
  const r = editor.box.getBoundingClientRect();
  const x = r.left + 10 + (p.col - 1) * editor.charW - editor.ta.scrollLeft;
  const y = r.top + 4 + p.line * editor.lineH - editor.ta.scrollTop;
  box.style.maxWidth = (innerWidth - 8) + "px";
  box.style.top = (y + 230 > innerHeight ? y - editor.lineH - Math.min(240, items.length * 20 + 24) : y) + "px";
  box.style.left = "0px";
  box.classList.remove("hidden");
  box.style.left = Math.max(4, Math.min(x, innerWidth - box.offsetWidth - 4)) + "px";
}
function completeHide() { comp.open = false; compSeq++; $("#complete").classList.add("hidden"); }
function completeAccept() {
  const it = comp.items[comp.i], info = comp.info;
  const ta = editor.ta;
  let start = comp.start, end = ta.selectionStart;
  let ins = it.insert;
  // don't double the brackets if they are already there
  if (ins.endsWith("()") && ta.value.slice(end, end + 1) === "(") ins = ins.slice(0, -2);
  ta.setRangeText(ins, start, end, "end");
  if (it.back && ins.endsWith(")")) ta.selectionStart = ta.selectionEnd = ta.selectionStart - it.back;
  if (info && info.lib && !info.imported) {
    const caret = ta.selectionStart;
    const imports = [...ta.value.matchAll(/^\s*import\s[^\n]*\n/gm)];
    const at = imports.length ? imports[imports.length - 1].index + imports[imports.length - 1][0].length : 0;
    const line = `import ${info.lib};\n` + (imports.length ? "" : "\n");
    ta.setRangeText(line, at, at, "preserve");
    ta.selectionStart = ta.selectionEnd = caret + line.length;
  }
  completeHide(); ta.dispatchEvent(new Event("input")); completeHide();
}
function completeKey(e) {
  if (!comp.open) return false;
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault();
    comp.i = (comp.i + (e.key === "ArrowDown" ? 1 : comp.items.length - 1)) % comp.items.length;
    $$("#complete div").forEach((d, k) => d.classList.toggle("on", k === comp.i));
    $$("#complete div")[comp.i].scrollIntoView({ block: "nearest" });
    return true;
  }
  if (e.key === "Enter" || e.key === "Tab") { e.preventDefault(); completeAccept(); return true; }
  if (e.key === "Escape") { e.preventDefault(); completeHide(); return true; }
  return false;
}

function tipShow(x, y, text) { const t = $("#tip"); t.textContent = text; t.style.left = Math.min(x, innerWidth - 430) + "px"; t.style.top = y + "px"; t.style.whiteSpace = "pre-wrap"; t.classList.remove("hidden"); }
function tipHide() { $("#tip").classList.add("hidden"); }

// ---- tabs ------------------------------------------------------------------------------
function cur() { return S.tabs.find(t => t.path === S.active) || null; }

async function openFile(path, line, col) {
  let tab = S.tabs.find(t => t.path === path);
  if (!tab) {
    let data;
    try { data = await api("file?path=" + encodeURIComponent(path)); }
    catch (e) { status(e.message); alert(e.message); return; }
    tab = { path, kind: "file", content: data.content, saved: data.content, problems: [], outline: null, sim: null, scroll: 0, sel: 0, title: path.split("/").pop() };
    S.tabs.push(tab);
  }
  activate(path);
  if (line) setTimeout(() => editor.goto(line, col), 0);
  showView("center");
}

function openDoc(id, title, markdown) {
  let tab = S.tabs.find(t => t.path === "doc:" + id);
  if (!tab) { tab = { path: "doc:" + id, kind: "doc", title, markdown }; S.tabs.push(tab); }
  else tab.markdown = markdown;
  activate(tab.path); showView("center");
}

function activate(path) {
  const prev = cur();
  if (prev && prev.kind === "file" && editor && editor.tab === prev) { prev.scroll = editor.ta.scrollTop; prev.sel = editor.ta.selectionStart; prev.content = editor.ta.value; }
  S.active = path;
  const tab = cur();
  $("#welcome").classList.add("hidden");
  $$(".docview").forEach(d => d.remove());
  if (tab.kind === "doc") {
    if (editor) editor.root.classList.add("hidden");
    $("#editor-host").append(el("div", { class: "docview md", html: "" }));
    $(".docview").innerHTML = markdown(tab.markdown);
  } else {
    if (!editor) { editor = makeEditor(); if (window.IDE) IDE.editor(editor); }
    editor.root.classList.remove("hidden");
    editor.tab = tab;
    editor.ta.value = tab.content;
    editor._lines = -1; editor.findHits = [];
    editor.render();
    editor.ta.scrollTop = tab.scroll || 0;
    editor.ta.setSelectionRange(tab.sel || 0, tab.sel || 0);
    editor.sync();
    editor.ta.focus({ preventScroll: true });
    if (tab.path.endsWith(".pulse")) { scheduleCheck(0); if (tab.sim) renderSim(tab.sim); else scheduleSim(0); }
    else { renderProblems(); $("#sim-body").innerHTML = '<p class="muted">The simulator runs Pulse files (.pulse).</p>'; $("#sim-status").textContent = ""; }
  }
  $("#crumbs").textContent = S.info ? `${S.info.name} / ${tab.kind === "doc" ? tab.title : tab.path}` : "";
  renderTabs(); renderTreeActive(); renderOutline(); renderProblems();
}

function renderTabs() {
  const bar = $("#tabs"); bar.innerHTML = "";
  for (const t of S.tabs) {
    const dirty = t.kind === "file" && t.content !== t.saved;
    const errs = (t.problems || []).some(p => p.severity !== "warning");
    const tab = el("div", { class: "tab" + (t.path === S.active ? " on" : "") + (dirty ? " dirty" : "") + (errs ? " haserr" : ""), role: "tab", title: t.path },
      el("span", { class: "dot" }), el("span", { class: "nm", text: t.title }),
      el("button", { class: "x", title: "Close", onclick: ev => { ev.stopPropagation(); closeTab(t.path); } }, "×"));
    tab.addEventListener("click", () => activate(t.path));
    tab.addEventListener("auxclick", ev => { if (ev.button === 1) closeTab(t.path); });
    bar.append(tab);
  }
}

async function closeTab(path) {
  const t = S.tabs.find(x => x.path === path); if (!t) return;
  if (editor && editor.tab === t) t.content = editor.ta.value;
  if (t.kind === "file" && t.content !== t.saved) {
    if (confirm(`Save changes to ${t.title}?`)) await saveTab(t);
  }
  const i = S.tabs.indexOf(t); S.tabs.splice(i, 1);
  if (S.active === path) {
    const next = S.tabs[Math.max(0, i - 1)];
    if (next) activate(next.path);
    else { S.active = null; if (editor) { editor.root.classList.add("hidden"); editor.tab = null; } $$(".docview").forEach(d => d.remove()); $("#welcome").classList.remove("hidden"); renderTabs(); renderProblems(); renderOutline(); }
  } else renderTabs();
}

async function saveTab(t) {
  if (!t || t.kind !== "file") return;
  if (editor && editor.tab === t) t.content = editor.ta.value;
  const content = t.content;
  try { await api("file", { path: t.path, content }); t.saved = content; status(`Saved ${t.title}`); }
  catch (e) { status("Save failed: " + e.message); alert("Could not save: " + e.message); }
  renderTabs();
}
function saveActive() { return saveTab(cur()); }

// ---- live checking & simulation --------------------------------------------------------
let checkTimer = 0, simTimer = 0, autosaveTimer = 0, checkSeq = 0, simSeq = 0;
function onEdit() {
  const t = editor.tab; if (!t) return;
  t.content = editor.ta.value;
  renderTabs();
  if (t.path.endsWith(".pulse")) { scheduleCheck(350); if (S.live) scheduleSim(900); }
  clearTimeout(autosaveTimer);
  autosaveTimer = setTimeout(() => { if (t.content !== t.saved) saveTab(t); }, 2500);
}
function scheduleCheck(ms) { clearTimeout(checkTimer); checkTimer = setTimeout(runCheck, ms); }
function scheduleSim(ms) { if (!S.live) return; clearTimeout(simTimer); simTimer = setTimeout(runSim, ms); }

async function runCheck() {
  const t = cur(); if (!t || t.kind !== "file" || !t.path.endsWith(".pulse")) return;
  const seq = ++checkSeq;
  try {
    const r = await api("check", { path: t.path, content: t.content });
    if (seq !== checkSeq) return;
    t.problems = r.problems; if (r.outline) t.outline = r.outline;
    if (editor.tab === t) editor.renderMarks();
    renderProblems(); renderTabs(); renderOutline();
    if (window.IDE) IDE.checked(t);
  } catch (e) { status("Check failed: " + e.message); }
}

async function runSim() {
  const t = cur(); if (!t || t.kind !== "file" || !t.path.endsWith(".pulse")) return;
  if ((t.problems || []).some(p => p.severity !== "warning" && (!p.file || p.file === t.path)) && t.problems.length) {
    setSimStatus("fix the errors to simulate", "bad"); return;
  }
  const seq = ++simSeq;
  setSimStatus("running…", "run");
  try {
    const r = await api("simulate", { path: t.path, content: t.content });
    if (seq !== simSeq) return;
    t.sim = r;
    if (cur() === t) renderSim(r);
  } catch (e) { setSimStatus("simulator error", "bad"); $("#sim-body").textContent = e.message; }
}
function setSimStatus(text, cls) { const s = $("#sim-status"); s.textContent = text; s.className = "status " + (cls || ""); }

function renderSim(r) {
  if (!r) return;
  if (r.problems && r.problems.some(p => p.severity !== "warning")) setSimStatus("does not compile", "bad");
  else if (r.stopped) setSimStatus(`stopped at line ${r.stopped.line || "?"} · ${r.ms} ms`, "bad");
  else setSimStatus(`✓ ran in ${r.ms} ms`, "ok");
  const body = $("#sim-body"); body.innerHTML = "";
  const counts = { output: r.output.length, variables: r.variables.length, alerts: r.alerts.length, doses: r.doses.length, files: r.files.length, audit: r.audit.length };
  $$("#sim-tabs button").forEach(b => { const k = b.dataset.sim; b.textContent = k[0].toUpperCase() + k.slice(1) + (counts[k] ? ` (${counts[k]})` : ""); });
  const tab = S.simTab;
  if (tab === "output") {
    if (!r.output.length && !r.stopped && !r.logs.length) body.append(el("p", { class: "muted", text: "The program printed nothing." }));
    for (const line of r.output) body.append(el("div", { class: "out-line" + (line.startsWith("ALERT") ? " alert" : ""), text: line }));
    for (const l of r.logs) body.append(el("div", { class: "out-line muted", text: `[${l.level.toUpperCase()}] ${l.message}` }));
    if (r.stopped) {
      const s = r.stopped;
      const note = /simulator|asks a person/.test(s.message || "");
      const box = el("div", { class: "stop" + (note ? " note" : ""), text: `${note ? "Simulator stopped here" : s.kind}${s.line ? " (line " + s.line + ")" : ""}: ${s.message}${s.hint ? "\n" + s.hint : ""}` });
      if (s.line) box.addEventListener("click", () => editor.goto(s.line, s.col));
      body.append(box);
      const fb = window.FRIEND && FRIEND.afterSim(r, cur()); if (fb) body.append(fb);
    }
  } else if (tab === "variables") {
    if (!r.variables.length) body.append(el("p", { class: "muted", text: "No top-level variables." }));
    const g = el("div", { class: "kv" });
    for (const v of r.variables) {
      g.append(el("div", {}, el("span", { class: "vn", text: v.name }), el("span", { class: "vt", text: v.type })));
      g.append(el("div", { class: "vv" + (v.value === "<confidential>" ? " secret" : ""), text: v.value === "<confidential>" ? "confidential (hidden)" : v.value }));
    }
    body.append(g);
  } else if (tab === "alerts") {
    if (!r.alerts.length) body.append(el("p", { class: "muted", text: "No alerts raised." }));
    for (const a of r.alerts) body.append(el("div", { class: "alertrow" }, el("span", { class: "lvl " + a.level, text: a.level }), ` ${a.message} `, el("span", { class: "muted", text: a.status })));
  } else if (tab === "doses") {
    if (!r.doses.length) body.append(el("p", { class: "muted", text: "No doses given (administer)." }));
    for (const d of r.doses) body.append(el("div", { class: "alertrow" }, el("b", { text: d.value }), ` from ${d.source || "?"}`, d.by ? el("div", { class: "muted", text: "signed off by " + d.by }) : null, d.trace ? el("div", { class: "muted", text: "because " + d.trace }) : null));
  } else if (tab === "files") {
    if (!r.files.length) body.append(el("p", { class: "muted", text: "The program wrote no files. (In the simulator, files are written to a throwaway folder.)" }));
    for (const f of r.files) body.append(el("div", { class: "filebox" }, el("div", { text: f.name + "  (not really written)" }), el("pre", { text: f.preview })));
  } else if (tab === "audit") {
    if (!r.audit.length) body.append(el("p", { class: "muted", text: "Nothing audited." }));
    for (const a of r.audit) {
      const { seq, event, line, ...rest } = a;
      const detail = Object.entries(rest).filter(([k]) => k !== "at" && k !== "time").map(([k, v]) => `${k}: ${typeof v === "object" ? JSON.stringify(v) : v}`).join(", ");
      body.append(el("div", { class: "audit" }, el("b", { text: event }), line ? ` line ${line}` : "", detail ? " · " + detail : ""));
    }
  }
}

function renderProblems() {
  const t = cur();
  const list = $("#problems"); list.innerHTML = "";
  const probs = (t && t.problems) || [];
  const errs = probs.filter(p => p.severity !== "warning").length, warns = probs.length - errs;
  $("#prob-count").textContent = errs ? errs : "";
  $("#st-problems").textContent = t && t.kind === "file" && t.path.endsWith(".pulse") ? (errs || warns ? `${errs} error(s), ${warns} warning(s)` : "✓ no problems") : "";
  if (!probs.length) { list.append(el("p", { class: "muted", style: "padding:6px 10px", text: t ? "No problems. Pulse checked units, privacy and safety." : "" })); return; }
  for (const p of probs) {
    const row = el("div", { class: "prob" }, el("span", { class: "sev" + (p.severity === "warning" ? " w" : "") }),
      el("span", { class: "loc", text: `${p.file && t && p.file !== t.path ? p.file + ":" : ""}${p.line}:${p.col}` }),
      el("span", {}, el("b", { text: p.kind + " " }), p.message, p.hint ? el("span", { class: "hint", text: p.hint }) : null));
    row.addEventListener("click", () => { if (!p.file || p.file === t.path) editor.goto(p.line, p.col); else openFile(p.file, p.line, p.col); });
    if (window.IDE) IDE.problemExtras(row, p, t);
    if (window.FRIEND) FRIEND.extras(row, p, t);
    list.append(row);
  }
}

function renderOutline() {
  const box = $("#outline"); box.innerHTML = "";
  const t = cur(); const o = t && t.outline;
  if (!o) { box.append(el("p", { class: "muted", style: "padding:6px 10px", text: t ? "The outline appears when the file has no errors." : "" })); return; }
  const go = line => () => { editor.goto(line, 1); showView("center"); };
  const group = (title, items, fmt) => { if (!items.length) return; box.append(el("div", { class: "group", text: title })); items.forEach(x => box.append(fmt(x))); };
  group("Classes", o.classes, c => el("div", { class: "item", onclick: go(c.line) }, el("b", { text: c.name }),
    el("small", {}, ...c.fields.map(f => el("span", {}, f.name + ": " + f.type, f.confidential ? el("span", { class: "phi", text: " confidential" }) : null, el("br"))))));
  group("Functions", o.functions, f => el("div", { class: "item", onclick: go(f.line) }, `${f.name}(${f.params.join(", ")})`, f.api ? el("small", { text: "api function" }) : null));
  group("Agents", o.agents, a => el("div", { class: "item", onclick: go(a.line) }, el("b", { text: a.name }), el("small", { text: a.actions.join(", ") })));
  group("Enums", o.enums, e => el("div", { class: "item", onclick: go(e.line) }, e.name, el("small", { text: e.values.join(", ") })));
  group("Protocols", o.protocols, p => el("div", { class: "item", onclick: go(p.line) }, p.name));
  if (!box.children.length) box.append(el("p", { class: "muted", style: "padding:6px 10px", text: "No declarations in this file." }));
}

// ---- project tree ----------------------------------------------------------------------
async function loadTree() {
  try { S.tree = await api("tree"); renderTree(); }
  catch (e) { $("#tree").textContent = e.message; if (/token/.test(e.message)) showTokenHelp(); }
}
function fileIcon(name, dir) {
  if (dir) return ["▸", "dir"];
  if (name.endsWith(".pulse")) return ["◆", "pulse"];
  if (name.endsWith(".md")) return ["¶", "md"];
  if (/\.(json|csv|db)$/.test(name)) return ["▤", "data"];
  return ["·", ""];
}
function renderTree() {
  const box = $("#tree"); box.innerHTML = "";
  const walk = (items, depth) => {
    for (const it of items) {
      const [ic, cls] = fileIcon(it.name, it.dir);
      const open = S.expanded.has(it.path);
      const row = el("div", { class: "node", "data-path": it.path, style: `padding-left:${8 + depth * 14}px` },
        el("span", { class: "tw", text: it.dir ? (open ? "▾" : "▸") : "" }),
        el("span", { class: "ic " + cls, text: it.dir ? "" : ic }),
        el("span", { class: "nm", text: it.name }),
        el("span", { class: "ops" },
          el("button", { title: "Rename", onclick: ev => { ev.stopPropagation(); renamePath(it.path); } }, "Rename"),
          el("button", { title: "Delete", onclick: ev => { ev.stopPropagation(); deletePath(it.path); } }, "Delete")));
      row.addEventListener("click", () => {
        if (it.dir) { open ? S.expanded.delete(it.path) : S.expanded.add(it.path); S.selectedDir = it.path; renderTree(); }
        else { S.selectedDir = it.path.includes("/") ? it.path.slice(0, it.path.lastIndexOf("/")) : ""; openFile(it.path); }
      });
      box.append(row);
      if (it.dir && open) walk(it.children || [], depth + 1);
    }
  };
  walk(S.tree.children, 0);
  if (!S.tree.children.length) box.append(el("p", { class: "muted", style: "padding:6px 10px", text: "Empty project. Create a file with + File." }));
  renderTreeActive();
}
function renderTreeActive() { $$(".node").forEach(n => n.classList.toggle("active", n.dataset.path === S.active)); }

async function newPath(kind) {
  const base = S.selectedDir ? S.selectedDir + "/" : "";
  const name = prompt(kind === "folder" ? "New folder name" : "New file name (e.g. ward.pulse)", base + (kind === "folder" ? "" : "untitled.pulse"));
  if (!name) return;
  try {
    const r = await api("new", { path: name, kind });
    const parts = r.path.split("/"); for (let k = 1; k < parts.length; k++) S.expanded.add(parts.slice(0, k).join("/"));
    await loadTree(); if (kind !== "folder") openFile(r.path);
  } catch (e) { alert(e.message); }
}
async function renamePath(path) {
  const to = prompt("Rename to", path); if (!to || to === path) return;
  try {
    await api("rename", { from: path, to });
    for (const t of S.tabs) if (t.path === path || t.path.startsWith(path + "/")) { t.path = to + t.path.slice(path.length); t.title = t.path.split("/").pop(); }
    if (S.active && (S.active === path || S.active.startsWith(path + "/"))) S.active = to + S.active.slice(path.length);
    await loadTree(); renderTabs();
  } catch (e) { alert(e.message); }
}
async function deletePath(path) {
  if (!confirm(`Delete ${path}? This cannot be undone.`)) return;
  try {
    await api("delete", { path });
    for (const t of [...S.tabs]) if (t.path === path || t.path.startsWith(path + "/")) { t.saved = t.content; await closeTab(t.path); }
    await loadTree();
  } catch (e) { alert(e.message); }
}

// ---- libraries & docs ------------------------------------------------------------------
async function loadLibs() {
  const box = $("#libs"); box.innerHTML = '<p class="muted" style="padding:6px 10px">Loading…</p>';
  let r; try { r = await api("libs"); } catch (e) { box.textContent = e.message; return; }
  S.libNames = r.names || [];
  box.innerHTML = "";
  box.append(el("p", { class: "muted", style: "padding:4px 10px;margin:0;font-size:12px", text: "Libraries are Pulse code, checked for units, privacy and safety before they are installed. Use one with: import name;" }));
  box.append(el("div", { class: "group", text: "Installed" }));
  const inst = Object.entries(r.installed);
  if (!inst.length) box.append(el("div", { class: "item muted", text: "none yet" }));
  for (const [n, m] of inst) box.append(el("div", { class: "item lib" }, el("div", {}, el("b", { text: n }), ` ${m.version || ""}`, el("small", { text: m.description || "" })),
    el("button", { onclick: () => libAction("remove", n) }, "Remove")));
  box.append(el("div", { class: "group", text: "Available" }));
  if (r.error) box.append(el("div", { class: "item muted", text: r.error }));
  for (const [n, p] of Object.entries(r.available)) {
    const have = r.installed[n];
    box.append(el("div", { class: "item lib" }, el("div", {}, el("b", { text: n }), ` ${p.latest}`, el("small", { text: p.description })),
      have && have.version === p.latest ? el("span", { class: "muted", text: "installed" }) : el("button", { onclick: () => libAction("install", n) }, have ? "Update" : "Install")));
  }
}
async function libAction(action, name) {
  status(`${action === "install" ? "Installing" : "Removing"} ${name}…`);
  try { const r = await api("libs/" + action, { name }); status(r.messages.join("; ")); termEcho(`# ${r.messages.join("\n# ")}\n`); }
  catch (e) { status(e.message); alert(e.message); }
  loadLibs(); loadTree(); loadDocs();
  const t = cur(); if (t) { scheduleCheck(0); scheduleSim(200); }
}
async function loadDocs() {
  const box = $("#docs"); box.innerHTML = "";
  let r; try { r = await api("docs"); } catch (e) { box.textContent = e.message; return; }
  let group = null;
  for (const d of r.docs) {
    if (d.group && d.group !== group) { group = d.group; box.append(el("div", { class: "group", text: group })); }
    box.append(el("div", { class: "item" + (d.group === "Guide" ? " chapter" : ""), title: d.title, onclick: () => openDocId(d.id, d.title) }, d.title));
  }
  if (!r.docs.length) box.append(el("p", { class: "muted", style: "padding:6px 10px", text: "No documents found." }));
}

async function openDocId(id, title) {
  try { const p = await api("docs/page", { id }); openDoc(id, title || p.markdown.split("\n")[0].replace(/^#+\s*/, ""), p.markdown); }
  catch (e) { status(e.message); }
}
const slug = s => s.toLowerCase().replace(/<[^>]+>/g, "").replace(/&[a-z]+;/g, "").replace(/[^a-z0-9 -]/g, "").trim().replace(/\s+/g, "-");
const DOC_CODE = [];   // code of the guide's examples, for the Copy and Try it buttons

// small, safe Markdown renderer (escape first, then add tags)
function markdown(src) {
  const lines = src.replace(/\r/g, "").split("\n");
  let html = "", i = 0;
  const inline = s => esc(s).replace(/`([^`]+)`/g, "<code>$1</code>").replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>")
    .replace(/(^|[\s(])\*([^*\s][^*]*)\*/g, "$1<i>$2</i>").replace(/\[([^\]]+)\]\((https?:[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>')
    .replace(/\[([^\]]+)\]\(([\w.-]+\.md)(#[\w-]+)?\)/g, '<a href="#" data-doc="$2" data-anchor="$3">$1</a>')
    .replace(/\[([^\]]+)\]\((#[\w-]+)\)/g, '<a href="#" data-anchor="$2">$1</a>');
  while (i < lines.length) {
    const l = lines[i];
    if (/^<!--.*-->\s*$/.test(l)) { i++; continue; }       // notes for the guide checker
    if (/^```/.test(l)) { let j = i + 1, code = []; while (j < lines.length && !/^```/.test(lines[j])) code.push(lines[j++]);
      const lang = l.slice(3).trim(), text = code.join("\n");
      if (lang === "pulse") {
        const k = DOC_CODE.push(text) - 1;
        html += `<div class="codebox"><div class="code-tools"><button data-copy="${k}" title="Copy this example">Copy</button>`
              + `<button data-try="${k}" title="Open this example as a new file you can run and change">Try it</button></div>`
              + `<pre><code>${highlight(text)}</code></pre></div>`;
      } else if (lang === "output") {
        html += `<pre class="out"><span class="out-label">Output</span><code>${esc(text)}</code></pre>`;
      } else html += `<pre><code>${esc(text)}</code></pre>`;
      i = j + 1; continue; }
    const h = l.match(/^(#{1,4})\s+(.*)/); if (h) { const inner = inline(h[2]); html += `<h${h[1].length} id="${slug(inner)}">${inner}</h${h[1].length}>`; i++; continue; }
    if (/^\|/.test(l)) { const rows = []; while (i < lines.length && /^\|/.test(lines[i])) rows.push(lines[i++]);
      const cells = r => r.replace(/^\||\|$/g, "").split("|").map(c => c.trim());
      html += "<table>"; rows.forEach((r, k) => { if (/^\|[\s:|-]+\|$/.test(r)) return; const tag = k === 0 ? "th" : "td"; html += "<tr>" + cells(r).map(c => `<${tag}>${inline(c)}</${tag}>`).join("") + "</tr>"; }); html += "</table>"; continue; }
    if (/^\s*([-*]|\d+\.)\s+/.test(l)) { const ordered = /^\s*\d+\./.test(l); html += ordered ? "<ol>" : "<ul>";
      while (i < lines.length && /^\s*([-*]|\d+\.)\s+/.test(lines[i])) { let item = lines[i].replace(/^\s*([-*]|\d+\.)\s+/, ""); i++;
        while (i < lines.length && /^\s{2,}\S/.test(lines[i]) && !/^\s*([-*]|\d+\.)\s+/.test(lines[i])) item += " " + lines[i++].trim();
        html += `<li>${inline(item)}</li>`; }
      html += ordered ? "</ol>" : "</ul>"; continue; }
    if (!l.trim()) { i++; continue; }
    let para = [l]; i++; while (i < lines.length && lines[i].trim() && !/^(#|```|\||\s*[-*]\s|\s*\d+\.\s)/.test(lines[i])) para.push(lines[i++]);
    html += `<p>${inline(para.join(" "))}</p>`;
  }
  return html;
}
// links, anchors and example buttons inside a document
document.addEventListener("click", async e => {
  const view = e.target.closest(".docview, #modal-body"); if (!view) return;
  const a = e.target.closest("a[data-doc], a[data-anchor]");
  if (a) {
    e.preventDefault();
    const file = a.dataset.doc, anchor = a.dataset.anchor;
    if (file) {
      const t = cur(), base = t && t.path.startsWith("doc:guide/") ? "guide/" : "docs/";
      await openDocId((file.match(/^\d\d-/) ? "guide/" : base) + file);
    }
    if (anchor) { const host = document.querySelector(".docview") || view; const target = host.querySelector(`[id="${anchor.slice(1)}"]`); if (target) target.scrollIntoView(); }
    return;
  }
  const copy = e.target.closest("[data-copy]");
  if (copy) {
    const text = DOC_CODE[+copy.dataset.copy];
    try { await navigator.clipboard.writeText(text); } catch (err) {
      const ta = el("textarea"); ta.value = text; document.body.append(ta); ta.select(); document.execCommand("copy"); ta.remove(); }
    copy.textContent = "\u2713 Copied"; setTimeout(() => { copy.textContent = "Copy"; }, 1200);
    return;
  }
  const tryIt = e.target.closest("[data-try]");
  if (tryIt) {
    const t = cur(), chapter = t && t.path.startsWith("doc:guide/") ? t.path.slice(10, 12) : "doc";
    const n = view.querySelectorAll("[data-try]");
    const idx = [...n].indexOf(tryIt) + 1;
    const path = `guide-examples/ch${chapter}-example${idx}.pulse`;
    try { await api("new", { path, kind: "file" }); await api("file", { path, content: DOC_CODE[+tryIt.dataset.try] + "\n" }); }
    catch (err) { /* already there: open the copy you may have changed */ }
    S.expanded.add("guide-examples"); await loadTree(); openFile(path);
    status(`Opened ${path}: press Run to try it`);
  }
});

function showModal(title, html) { $("#modal-title").textContent = title; $("#modal-body").innerHTML = html; $("#modal").classList.remove("hidden"); }

// ---- run / test / doc ------------------------------------------------------------------
// ---- Run window: only the program's output, like an IDE's Run tool window --------------
const R = { id: null, next: 0, last: null, text: "", body: null };
async function runActive(what) {
  const t = cur();
  if (!t || t.kind !== "file") { status("Open a Pulse file first"); return; }
  if (!t.path.endsWith(".pulse")) { status("Run works on .pulse files"); return; }
  await saveTab(t);
  startRun(t.path, what);
}
async function startRun(path, what) {
  if (R.id) { const old = R.id; R.id = null; await api("term/close", { id: old }).catch(() => {}); }
  showBottom("run"); showView("bottom");
  R.last = { path, what }; R.next = 0; R.text = "";
  const out = $("#run-out"); out.innerHTML = "";
  let r;
  try { r = await api("run/start", { path, what }); }
  catch (e) { out.append(el("span", { class: "fail", text: e.message })); return; }
  R.id = r.id;
  out.append(el("div", { class: "cmd", text: "\u25B6 " + r.command + "   " + new Date().toLocaleTimeString() }));
  R.body = el("span"); out.append(R.body);
  $("#run-stop").disabled = false; $("#run-line").classList.remove("hidden");
  const id = R.id;
  while (R.id === id) {
    let p;
    try { p = await api("term/read", { id, since: R.next }); } catch (e) { break; }
    if (R.id !== id) return;
    if (p.data) runEcho(p.data);
    R.next = p.next;
    if (p.closed) {
      const ok = p.code === 0;
      out.append(el("div", { class: ok ? "done" : "fail", text: `\nProcess finished with exit code ${p.code ?? "?"}` }));
      if (window.FRIEND) FRIEND.afterRun(path, R.text, p.code);
      out.scrollTop = out.scrollHeight;
      break;
    }
  }
  if (R.id === id) { R.id = null; $("#run-stop").disabled = true; $("#run-line").classList.add("hidden"); }
}
function runEcho(text) {
  const t = text.replace(ANSI, "").replace(/\r\n/g, "\n");
  let c = R.text;
  for (const ch of t) { if (ch === "\r") { c = c.slice(0, c.lastIndexOf("\n") + 1); continue; } if (ch === "\b") { c = c.slice(0, -1); continue; } c += ch; }
  R.text = c.length > 200000 ? c.slice(-150000) : c;
  const out = $("#run-out");
  const atBottom = out.scrollHeight - out.scrollTop - out.clientHeight < 40;
  R.body.textContent = R.text;
  if (atBottom) out.scrollTop = out.scrollHeight;
}
async function showDoc() {
  const t = cur(); if (!t || t.kind !== "file" || !t.path.endsWith(".pulse")) { status("Open a Pulse file first"); return; }
  try { const r = await api("doc", { path: t.path, content: t.content }); showModal("Clinical safety summary: " + t.title, markdown(r.markdown)); }
  catch (e) { alert(e.message); }
}

// ---- terminal --------------------------------------------------------------------------
const ANSI = /\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07]*(\x07|\x1b\\)|\x1b[()][A-Z0-9]|\x1b[=>]/g;
function termEcho(text) {
  const out = $("#term-out");
  let t = text.replace(ANSI, "").replace(/\r\n/g, "\n");
  let cur = out.textContent;
  for (const ch of t) {
    if (ch === "\r") { cur = cur.slice(0, cur.lastIndexOf("\n") + 1); continue; }
    if (ch === "\b") { cur = cur.slice(0, -1); continue; }
    if (ch === "\x07") continue;
    cur += ch;
  }
  if (cur.length > 200000) cur = cur.slice(-150000);
  const atBottom = out.scrollHeight - out.scrollTop - out.clientHeight < 40;
  out.textContent = cur;
  if (atBottom) out.scrollTop = out.scrollHeight;
}
async function termEnsure() {
  if (S.term) return;
  try { const r = await api("term/start", {}); S.term = r.id; S.termNext = 0; termPoll(); }
  catch (e) { termEcho("Terminal could not start: " + e.message + "\n"); }
}
async function termPoll() {
  while (S.term) {
    try {
      const r = await api("term/read", { id: S.term, since: S.termNext });
      if (r.data) termEcho(r.data);
      S.termNext = r.next;
      if (r.closed) { termEcho("\n[shell ended: type a command to start a new one]\n"); S.term = null; return; }
    } catch (e) { await new Promise(res => setTimeout(res, 1000)); if (/closed/.test(e.message)) { S.term = null; return; } }
  }
}
function termSend(data) { if (S.term) api("term/write", { id: S.term, data }).catch(() => {}); }

// ---- layout ----------------------------------------------------------------------------
function showPanel(name) {
  $$("#toolstrip button").forEach(b => b.classList.toggle("on", b.dataset.panel === name));
  $$("#left .panel").forEach(p => p.classList.toggle("hidden", p.id !== "panel-" + name));
  $$("#left .mtabs button").forEach(b => b.classList.toggle("on", b.dataset.panel === name));
  if (name === "libs") loadLibs();
  if (name === "docs") loadDocs();
  if (name === "git" && window.IDE) IDE.gitRefresh();
}
function showBottom(name) {
  S.bottom = name;
  $$("#bottom-tabs button[data-bottom]").forEach(b => b.classList.toggle("on", b.dataset.bottom === name));
  $$("#bottom .bottom-body").forEach(b => b.classList.toggle("hidden", b.id !== "bottom-" + name));
  $("#run-tools").classList.toggle("hidden", name !== "run");
  $("#term-tools").classList.toggle("hidden", name !== "terminal");
  const dt = $("#debug-tools"); if (dt) dt.classList.toggle("hidden", name !== "debug");
  if (name === "terminal") termEnsure();
}
function isMobile() { return matchMedia("(max-width: 820px)").matches; }
function showView(v) {
  if (!isMobile()) return;
  if (v === "agent") { if (window.AGENT) AGENT.show(); v = "right"; $$("#mobilenav button").forEach(b => b.classList.toggle("on", b.dataset.view === "agent")); ["left", "center", "right"].forEach(id => $("#" + id).classList.toggle("show", id === "right")); $("#app").classList.remove("view-bottom"); return; }
  if (v === "right" && window.AGENT) AGENT.hide();
  $$("#mobilenav button").forEach(b => b.classList.toggle("on", b.dataset.view === v));
  ["left", "center", "right"].forEach(id => $("#" + id).classList.toggle("show", id === v));
  $("#app").classList.toggle("view-bottom", v === "bottom");
  if (v === "center" && editor) { editor.metrics(); editor._lines = -1; editor.render(); }
  if (v === "bottom" && S.bottom === "terminal") termEnsure();
}

function setupSplitters() {
  $$(".splitter").forEach(sp => {
    sp.addEventListener("pointerdown", e => {
      const target = $("#" + sp.dataset.target); const horiz = sp.classList.contains("h");
      const start = horiz ? e.clientY : e.clientX; const size = horiz ? target.offsetHeight : target.offsetWidth;
      sp.setPointerCapture(e.pointerId);
      const move = ev => {
        const d = (horiz ? ev.clientY : ev.clientX) - start;
        const v = sp.dataset.target === "left" ? size + d : size - d;
        target.style[horiz ? "height" : "width"] = Math.max(120, Math.min(v, horiz ? innerHeight - 200 : innerWidth - 300)) + "px";
      };
      const up = () => { sp.removeEventListener("pointermove", move); sp.removeEventListener("pointerup", up); if (editor) { editor.metrics(); editor.render(); } };
      sp.addEventListener("pointermove", move); sp.addEventListener("pointerup", up);
    });
  });
}

// ---- find & replace --------------------------------------------------------------------
function openFind() {
  if (!editor || !editor.tab) return;
  $("#find").classList.remove("hidden");
  const sel = editor.ta.value.slice(editor.ta.selectionStart, editor.ta.selectionEnd);
  if (sel && !sel.includes("\n")) $("#find-q").value = sel;
  $("#find-q").focus(); $("#find-q").select(); findUpdate();
}
function findUpdate() {
  if (!editor) return;
  const q = $("#find-q").value; const hits = [];
  if (q) { const lines = editor.ta.value.split("\n"); lines.forEach((l, k) => { let i = -1; while ((i = l.indexOf(q, i + 1)) >= 0) hits.push({ line: k, col: i, len: q.length }); }); }
  editor.findHits = hits; editor.renderMarks();
  $("#find-count").textContent = q ? `${hits.length} found` : "";
}
function findNext() {
  const q = $("#find-q").value; if (!q) return;
  const ta = editor.ta; let i = ta.value.indexOf(q, ta.selectionEnd); if (i < 0) i = ta.value.indexOf(q);
  if (i >= 0) { ta.focus(); ta.setSelectionRange(i, i + q.length); const p = editor.pos(i); editor.goto(p.line, p.col); ta.setSelectionRange(i, i + q.length); }
}

function showTokenHelp() {
  showModal("Open Argon from its address", "<p>This page needs the secret address Argon printed when it started (it ends with <code>#token=…</code>). Copy it from the terminal where you ran <code>argon</code>.</p><p>The token keeps other web pages from using your files and terminal.</p>");
}

// ---- start -----------------------------------------------------------------------------
async function start() {
  if (!TOKEN && !window.PulseWeb) showTokenHelp();
  // mobile tabs for the left area
  const mt = el("div", { class: "subtabs mtabs" });
  [["project", "Files"], ["structure", "Outline"], ["libs", "Libraries"], ["docs", "Docs"], ["git", "Git"]].forEach(([p, label]) =>
    mt.append(el("button", { "data-panel": p, class: p === "project" ? "on" : "", onclick: () => showPanel(p) }, label)));
  $("#left").prepend(mt);
  if (!isMobile()) mt.classList.add("hidden");
  matchMedia("(max-width: 820px)").addEventListener("change", e => { mt.classList.toggle("hidden", !e.matches); if (!e.matches) ["left", "center", "right"].forEach(id => $("#" + id).classList.remove("show")); else showView("center"); });

  $$("#toolstrip button").forEach(b => b.addEventListener("click", () => showPanel(b.dataset.panel)));
  $$("#sim-tabs button").forEach(b => b.addEventListener("click", () => { S.simTab = b.dataset.sim; $$("#sim-tabs button").forEach(x => x.classList.toggle("on", x === b)); const t = cur(); if (t && t.sim) renderSim(t.sim); }));
  $$("#bottom-tabs button[data-bottom]").forEach(b => b.addEventListener("click", () => showBottom(b.dataset.bottom)));
  $$("#mobilenav button").forEach(b => b.addEventListener("click", () => showView(b.dataset.view)));
  $("#btn-save").addEventListener("click", saveActive);
  $("#btn-run").addEventListener("click", () => runActive("run"));
  $("#btn-test").addEventListener("click", () => runActive("test"));
  $("#btn-doc").addEventListener("click", showDoc);
  $("#live").addEventListener("change", e => { S.live = e.target.checked; if (S.live) scheduleSim(0); else setSimStatus("live simulation off", ""); });
  $("#new-file").addEventListener("click", () => newPath("file"));
  $("#new-folder").addEventListener("click", () => newPath("folder"));
  $("#refresh").addEventListener("click", loadTree);
  $("#libs-refresh").addEventListener("click", loadLibs);
  $("#modal-close").addEventListener("click", () => $("#modal").classList.add("hidden"));
  $("#modal").addEventListener("click", e => { if (e.target.id === "modal") $("#modal").classList.add("hidden"); });
  $("#term-int").addEventListener("click", () => S.term && api("term/interrupt", { id: S.term }));
  $("#term-copy").addEventListener("click", e => copyPane("#term-out", e.currentTarget));
  $("#run-copy").addEventListener("click", e => copyPane("#run-out", e.currentTarget));
  $("#term-clear").addEventListener("click", () => { $("#term-out").textContent = ""; });
  $("#term-in").addEventListener("keydown", async e => {
    const inp = e.target;
    if (e.key === "Enter") {
      await termEnsure();
      const v = inp.value; if (v.trim()) { S.termHist.push(v); } S.termHistI = S.termHist.length;
      termSend(v + "\n"); inp.value = "";
      if (/^\s*pulse\s+(install|remove)\b/.test(v)) setTimeout(() => { loadLibs(); loadTree(); }, 2500);
    } else if (e.key === "ArrowUp") { e.preventDefault(); if (S.termHistI > 0) inp.value = S.termHist[--S.termHistI]; }
    else if (e.key === "ArrowDown") { e.preventDefault(); if (S.termHistI < S.termHist.length - 1) inp.value = S.termHist[++S.termHistI]; else { S.termHistI = S.termHist.length; inp.value = ""; } }
    else if (e.key === "c" && e.ctrlKey && inp.selectionStart === inp.selectionEnd) { if (S.term) api("term/interrupt", { id: S.term }); }
  });
  $("#run-again").addEventListener("click", async () => {
    if (!R.last) return runActive("run");
    const t = S.tabs.find(x => x.path === R.last.path); if (t) await saveTab(t);
    startRun(R.last.path, R.last.what);
  });
  $("#run-stop").addEventListener("click", () => { if (R.id) api("term/interrupt", { id: R.id }).catch(() => {}); });
  $("#run-clear").addEventListener("click", () => { R.text = ""; $("#run-out").innerHTML = ""; R.body = el("span"); $("#run-out").append(R.body); });
  $("#run-in").addEventListener("keydown", e => {
    if (e.key === "Enter" && R.id) { api("term/write", { id: R.id, data: e.target.value + "\n" }).catch(() => {}); e.target.value = ""; }
    if (e.key === "c" && e.ctrlKey && R.id) api("term/interrupt", { id: R.id }).catch(() => {});
  });
  $("#run-out").addEventListener("click", () => { if (!getSelection().toString() && R.id) $("#run-in").focus(); });
  $("#term-out").addEventListener("click", () => { if (!getSelection().toString()) $("#term-in").focus(); });
  $("#find-q").addEventListener("input", findUpdate);
  $("#find-q").addEventListener("keydown", e => { if (e.key === "Enter") { e.preventDefault(); findNext(); } if (e.key === "Escape") $("#find-close").click(); });
  $("#find-next").addEventListener("click", findNext);
  $("#find-rep").addEventListener("click", () => { const q = $("#find-q").value, ta = editor.ta; if (q && ta.value.slice(ta.selectionStart, ta.selectionEnd) === q) { ta.setRangeText($("#find-r").value, ta.selectionStart, ta.selectionEnd, "end"); ta.dispatchEvent(new Event("input")); } findNext(); findUpdate(); });
  $("#find-all").addEventListener("click", () => { const q = $("#find-q").value; if (!q) return; const ta = editor.ta; const n = ta.value.split(q).length - 1; ta.value = ta.value.split(q).join($("#find-r").value); ta.dispatchEvent(new Event("input")); findUpdate(); status(`Replaced ${n}`); });
  $("#find-close").addEventListener("click", () => { $("#find").classList.add("hidden"); if (editor) { editor.findHits = []; editor.renderMarks(); editor.ta.focus(); } });
  $$("#symbar button").forEach(b => b.addEventListener("mousedown", e => {
    e.preventDefault(); if (!editor || !editor.tab) return;
    const s = b.textContent;
    const pair = { "(": ")", "[": "]", "{": "}", '"': '"' }[s];
    const next = editor.ta.value[editor.ta.selectionEnd] || "";
    if (s === "Tab") editor.insert("    ");
    else if (pair && /[\s)\]};,]|^$/.test(next)) editor.insert(s + pair, 1);
    else editor.insert(s);
  }));
  document.addEventListener("keydown", e => {
    if ((e.ctrlKey || e.metaKey) && e.key === "s") { e.preventDefault(); saveActive(); }
    if (e.key === "Escape") { $("#modal").classList.add("hidden"); completeHide(); }
  });
  window.addEventListener("beforeunload", e => { if (S.tabs.some(t => t.kind === "file" && (editor && editor.tab === t ? editor.ta.value : t.content) !== t.saved)) { e.preventDefault(); e.returnValue = ""; } });
  setupSplitters();
  try {
    S.info = await api("info"); $("#st-ver").textContent = "Pulse " + S.info.version; document.title = S.info.name + " · Argon";
    if (S.info.web) {
      document.body.classList.add("web"); document.title = "Argon · Pulse in your browser";
      const out = $('#mobilenav [data-view="bottom"]'); if (out) out.textContent = "Output";
    }
  }
  catch (e) { status(e.message); }
  await loadTree();
  api("libs").then(r => { S.libNames = r.names || []; }).catch(() => {});
  showView("center");
  const first = (S.tree && S.tree.children || []).find(x => !x.dir && x.name.endsWith(".pulse"));
  if (first) openFile(first.path);
  showBottom("run");
}
start();
