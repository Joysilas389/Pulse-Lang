// Argon: go to definition, find uses, rename, quick fixes, the debugger and the Git panel.
// Loaded after argon.js and uses its helpers ($, el, api, cur, editor, openFile, showBottom...).
"use strict";

(() => {
  // ---- shared helpers -------------------------------------------------------------------
  const pulseTab = () => { const t = cur(); return t && t.kind === "file" && t.path.endsWith(".pulse") ? t : null; };
  const here = () => { const t = pulseTab(); if (!t || !editor) return null; const p = editor.pos(); return { path: t.path, content: editor.ta.value, line: p.line, col: p.col }; };
  const back = [];   // where you were before each jump, for Alt+Left

  function remember() {
    const t = cur(); if (!t || !editor || t.kind !== "file") return;
    const p = editor.pos(); back.push({ path: t.path, line: p.line, col: p.col });
    if (back.length > 50) back.shift();
  }
  function goBack() {
    const b = back.pop(); if (!b) return status("Nothing to go back to");
    if (b.path === S.active) editor.goto(b.line, b.col); else openFile(b.path, b.line, b.col);
  }
  async function jump(loc, select = true) {
    if (loc.outside) { status(`That is defined in ${loc.file}, outside this project folder`); return; }
    remember();
    const pick = () => {
      editor.goto(loc.line, loc.col);
      if (select) { const a = editor.offsetOf(loc.line, loc.col); editor.ta.setSelectionRange(a, a + (loc.end - loc.col)); }
    };
    if (loc.file === S.active) pick();
    else { await openFile(loc.file); setTimeout(pick, 30); }
  }
  // Replace the whole text but keep Ctrl+Z working where the browser allows it.
  function setText(ta, text) {
    if (ta.value === text) return;
    const keep = ta.selectionStart;
    ta.focus(); ta.select();
    let ok = false;
    try { ok = document.execCommand("insertText", false, text); } catch (e) { ok = false; }
    if (!ok || ta.value !== text) ta.value = text;
    ta.setSelectionRange(Math.min(keep, text.length), Math.min(keep, text.length));
    ta.dispatchEvent(new Event("input"));
  }
  function replaceRange(ta, a, b, text) {
    ta.focus(); ta.setSelectionRange(a, b);
    let ok = false;
    try { ok = document.execCommand("insertText", false, text); } catch (e) { ok = false; }
    if (!ok) ta.setRangeText(text, a, b, "end");
    ta.dispatchEvent(new Event("input"));
  }

  // ---- go to definition, find uses, rename ------------------------------------------------
  async function goDefinition() {
    const h = here(); if (!h) return status("Open a Pulse file first");
    try {
      const r = await api("nav/definition", h);
      if (r.error) return status(r.error);
      await jump(r.loc);
      status(`Definition: ${r.loc.file}:${r.loc.line}`);
    } catch (e) { status(e.message); }
  }

  let useHits = [];   // {path, line, col, end} highlighted in the editor
  async function findUses() {
    const h = here(); if (!h) return status("Open a Pulse file first");
    try {
      const r = await api("nav/references", h);
      const box = $("#uses"); box.innerHTML = "";
      if (r.error) { status(r.error); box.append(el("p", { class: "muted", style: "padding:6px 10px", text: r.error })); useHits = []; editor.renderMarks(); return; }
      useHits = r.refs.filter(x => x.file === h.path);
      editor.renderMarks();
      const files = new Set(r.refs.map(x => x.file));
      box.append(el("div", { class: "group", text: `${r.kind} ${r.name}: ${r.refs.length} place${r.refs.length === 1 ? "" : "s"} in ${files.size} file${files.size === 1 ? "" : "s"}` }));
      let last = null;
      for (const ref of r.refs) {
        if (ref.file !== last) { box.append(el("div", { class: "group file", text: ref.file })); last = ref.file; }
        const row = el("div", { class: "item use" + (ref.decl ? " decl" : "") },
          el("span", { class: "loc", text: `${ref.line}:${ref.col}` }),
          el("code", { text: ref.text }), ref.decl ? el("small", { class: "tag", text: "defined here" }) : null);
        row.addEventListener("click", () => jump(ref));
        box.append(row);
      }
      showBottom("uses");
      status(`${r.refs.length} use${r.refs.length === 1 ? "" : "s"} of ${r.name}`);
    } catch (e) { status(e.message); }
  }

  function wordAt(text, offset) {
    let a = offset, b = offset;
    while (a > 0 && /[\w$]/.test(text[a - 1])) a--;
    while (b < text.length && /[\w]/.test(text[b])) b++;
    return text.slice(a, b).replace(/^\$/, "");
  }

  async function renameSymbol() {
    const h = here(); if (!h) return status("Open a Pulse file first");
    const old = wordAt(h.content, editor.ta.selectionStart);
    if (!old) return status("Put the cursor on a name to rename it");
    const name = prompt(`Rename '${old}' everywhere it is used. New name:`, old);
    if (name === null || name.trim() === "" || name.trim() === old) return;
    try {
      const r = await api("nav/rename", Object.assign({}, h, { name: name.trim() }));
      if (r.error) { status(r.error); alert(r.error); return; }
      const paths = Object.keys(r.files);
      for (const path of paths) {
        const text = r.files[path];
        const tab = S.tabs.find(t => t.path === path);
        if (tab && editor && editor.tab === tab) setText(editor.ta, text);
        else if (tab) { tab.content = text; await saveTab(tab); }
        else await api("file", { path, content: text });
      }
      renderTabs();
      status(`Renamed '${r.name}' to '${r.new}' in ${r.count} place${r.count === 1 ? "" : "s"}${paths.length > 1 ? ` across ${paths.length} files` : ""}`);
    } catch (e) { status(e.message); alert(e.message); }
  }

  // ---- quick fixes ----------------------------------------------------------------------------
  let fixSeq = 0;
  async function loadFixes(t) {
    if (!t || !(t.problems || []).length) return;
    const seq = ++fixSeq, content = t.content;
    try {
      const r = await api("nav/fixes", { path: t.path, content });
      if (seq !== fixSeq || t.content !== content) return;
      for (const p of t.problems) {
        const m = r.problems.find(q => q.line === p.line && q.col === p.col && q.message === p.message);
        p.fixes = m ? m.fixes : [];
      }
      if (cur() === t) { renderProblems(); if (editor) editor.renderMarks(); }
    } catch (e) { /* fixes are optional */ }
  }

  function applyFix(fx) {
    const t = cur(); if (!t || !editor) return;
    const a = editor.offsetOf(fx.line, fx.col), b = editor.offsetOf(fx.line, fx.end);
    replaceRange(editor.ta, a, b, fx.new);
    status("Applied: " + fx.title);
  }

  function fixesOnLine(line) {
    const t = cur(); if (!t) return [];
    const out = [];
    for (const p of t.problems || []) if (p.line === line && (!p.file || p.file === t.path)) for (const f of p.fixes || []) out.push(f);
    return out;
  }

  function quickFixMenu() {
    if (!editor || !editor.tab) return;
    const line = editor.pos().line;
    let fixes = fixesOnLine(line);
    if (!fixes.length) {   // nothing here: offer the nearest line that has a fix
      const t = cur();
      const all = (t.problems || []).filter(p => (p.fixes || []).length).sort((x, y) => Math.abs(x.line - line) - Math.abs(y.line - line));
      if (all.length) fixes = all[0].fixes;
    }
    if (!fixes.length) return status("No quick fix here");
    const items = fixes.map(f => [f.title + (f.preferred ? "  ★" : ""), () => applyFix(f)]);
    menuAtCursor(items);
  }

  // ---- a small menu ---------------------------------------------------------------------------
  function menu(x, y, items) {
    const m = $("#ctxmenu"); m.innerHTML = "";
    for (const [label, fn, disabled] of items) {
      if (label === "-") { m.append(el("div", { class: "sep" })); continue; }
      const b = el("button", { text: label }); if (disabled) b.disabled = true;
      b.addEventListener("mousedown", e => e.preventDefault());
      b.addEventListener("click", () => { hideMenu(); fn(); });
      m.append(b);
    }
    m.classList.remove("hidden");
    const r = m.getBoundingClientRect();
    m.style.left = Math.max(4, Math.min(x, innerWidth - r.width - 6)) + "px";
    m.style.top = Math.max(4, Math.min(y, innerHeight - r.height - 6)) + "px";
    const first = m.querySelector("button:not([disabled])"); if (first) first.focus();
  }
  function hideMenu() { $("#ctxmenu").classList.add("hidden"); }
  function menuAtCursor(items) {
    const p = editor.pos(), box = editor.box.getBoundingClientRect();
    menu(box.left + 10 + (p.col - 1) * editor.charW - editor.ta.scrollLeft, box.top + 4 + p.line * editor.lineH - editor.ta.scrollTop, items);
  }
  function actionsMenu() {
    if (!editor || !editor.tab) return status("Open a Pulse file first");
    const line = editor.pos().line;
    menuAtCursor([
      ["Go to definition (F12)", goDefinition],
      ["Find uses (Shift+F12)", findUses],
      ["Rename (F2)", renameSymbol],
      ["Quick fix (Ctrl+.)", quickFixMenu, !fixesOnLine(line).length && !(cur().problems || []).some(p => (p.fixes || []).length)],
      ["Go back (Alt+Left)", goBack, !back.length],
      ["-"],
      [(bps(S.active).has(line) ? "Remove" : "Add") + " breakpoint on line " + line, () => toggleBreakpoint(line)],
      [D.id ? "Continue (F5)" : "Debug this file (F5)", debugGo],
    ]);
  }

  // ---- breakpoints ----------------------------------------------------------------------------
  const BP = (() => { try { const o = JSON.parse(localStorage.getItem("argon.breakpoints") || "{}"); for (const k in o) o[k] = new Set(o[k]); return o; } catch (e) { return {}; } })();
  function bps(path) { return BP[path] || (BP[path] = new Set()); }
  function saveBps() {
    const o = {}; for (const k in BP) if (BP[k].size) o[k] = [...BP[k]];
    try { localStorage.setItem("argon.breakpoints", JSON.stringify(o)); } catch (e) { /* private mode */ }
  }
  function toggleBreakpoint(line) {
    const t = cur(); if (!t || t.kind !== "file") return;
    const s = bps(t.path);
    if (s.has(line)) s.delete(line); else s.add(line);
    saveBps(); if (editor) editor.renderMarks();
    if (D.id && !D.closed) api("debug/cmd", { id: D.id, cmd: "breakpoints", lines: [...s], file: t.path }).catch(() => {});
    status(s.has(line) ? `Breakpoint on line ${line}` : `Breakpoint removed from line ${line}`);
  }
  // keep breakpoints on the same code when lines are added or removed above them
  function shiftBreakpoints(E) {
    const t = E.tab; if (!t) return;
    const n = E.ta.value.split("\n").length, before = E._bpLines;
    E._bpLines = n;
    if (before === undefined || before === n || !BP[t.path] || !BP[t.path].size) return;
    const delta = n - before, line = E.pos().line, start = delta > 0 ? line - delta : line;
    const next = new Set();
    for (const b of BP[t.path]) {
      if (b <= start) next.add(b);
      else if (delta < 0 && b <= start - delta) continue;   // its line was deleted
      else next.add(b + delta);
    }
    BP[t.path] = next; saveBps();
  }

  // ---- the debugger ---------------------------------------------------------------------------
  const D = { id: null, next: 0, file: null, stopped: null, closed: true };

  function dbgButtons() {
    const live = !!D.id && !D.closed, paused = live && !!D.stopped;
    $("#dbg-go").innerHTML = !live ? "&#9654; Start" : paused ? "&#9654; Continue" : "&#10074;&#10074; Pause";
    $("#dbg-go").title = !live ? "Start debugging this file (F5)" : paused ? "Continue to the next breakpoint (F5)" : "Pause where the program is now";
    ["#dbg-next", "#dbg-in", "#dbg-stepout"].forEach(s => { $(s).disabled = !paused; });
    $("#dbg-stop").disabled = !live;
    $("#btn-debug").classList.toggle("on", live);
  }
  function dbgPrint(text, cls) {
    const out = $("#dbg-out");
    out.append(el("span", { class: cls || "", text: text + "\n" }));
    out.scrollTop = out.scrollHeight;
  }
  async function debugGo() {
    if (D.id && !D.closed) {
      if (D.stopped) return dbgCmd("continue");
      return api("debug/cmd", { id: D.id, cmd: "pause" }).catch(e => status(e.message));
    }
    const t = pulseTab(); if (!t) return status("Open a Pulse file to debug it");
    for (const x of S.tabs) if (x.kind === "file" && (editor && editor.tab === x ? editor.ta.value : x.content) !== x.saved) await saveTab(x);
    $("#dbg-out").innerHTML = ""; $("#dbg-stack").innerHTML = ""; $("#dbg-vars").innerHTML = "";
    showBottom("debug"); if (isMobile()) showView("bottom");
    try {
      const r = await api("debug/start", { path: t.path, breakpoints: [...bps(t.path)] });
      Object.assign(D, { id: r.id, next: 0, file: t.path, stopped: null, closed: false });
      for (const path in BP) if (path !== t.path && BP[path].size) api("debug/cmd", { id: D.id, cmd: "breakpoints", lines: [...BP[path]], file: path }).catch(() => {});
      dbgPrint(`Debugging ${t.path}. ${bps(t.path).size ? "It will stop at your breakpoints." : "No breakpoints: tap a line number to add one, or press Pause."}`, "muted");
      dbgButtons(); status("Debugging " + t.path);
      dbgPoll(r.id);
    } catch (e) { status(e.message); dbgPrint(e.message, "err"); }
  }
  async function dbgCmd(cmd, extra) {
    if (!D.id || D.closed) return;
    if (["continue", "next", "step", "out"].includes(cmd)) { D.stopped = null; setDebugLine(null); dbgButtons(); }
    try { await api("debug/cmd", Object.assign({ id: D.id, cmd }, extra || {})); } catch (e) { status(e.message); }
  }
  async function debugStop() {
    if (!D.id) return;
    const id = D.id;
    await api("debug/stop", { id }).catch(() => {});
    dbgFinished();
  }
  function dbgFinished() {
    D.closed = true; D.stopped = null; D.id = null;
    setDebugLine(null); dbgButtons();
  }
  async function dbgPoll(id) {
    while (D.id === id) {
      let r;
      try { r = await api("debug/poll", { id, since: D.next }); }
      catch (e) { if (D.id === id) { dbgPrint(e.message, "err"); dbgFinished(); } return; }
      if (D.id !== id) return;
      D.next = r.next;
      for (const ev of r.events) await dbgEvent(ev);
      if (r.closed) { if (D.id === id) dbgFinished(); return; }
    }
  }
  async function dbgEvent(ev) {
    switch (ev.event) {
      case "started":
        if (D.file && ev.breakpoints) { BP[D.file] = new Set(ev.breakpoints); saveBps(); if (editor) editor.renderMarks(); }
        break;
      case "stopped": {
        D.stopped = ev;
        const why = { breakpoint: "breakpoint", step: "step", pause: "paused", entry: "start" }[ev.reason] || ev.reason;
        status(`Paused at line ${ev.line} (${why})`);
        if (ev.file && !ev.file.startsWith("/")) {
          if (ev.file !== S.active) await openFile(ev.file);
          setDebugLine({ path: ev.file, line: ev.line });
          setTimeout(() => editor && editor.goto(ev.line, 1), 30);
        }
        renderStack(ev.frames || []); renderVars(ev.scopes || []);
        dbgButtons();
        break;
      }
      case "output": dbgPrint(ev.text); break;
      case "value": dbgPrint(`${ev.expr} = ${ev.value}`, "val"); break;
      case "ask": await dbgAsk(ev.kind, ev.spec || {}); break;
      case "error":
        if (ev.problems) { dbgPrint("The program has errors, so it can't be debugged yet. See Problems.", "err"); for (const p of ev.problems) dbgPrint(`  line ${p.line}: ${p.kind}: ${p.message}`, "err"); }
        else { dbgPrint(`${ev.kind} at line ${ev.line}: ${ev.message}${ev.hint ? "\n  " + ev.hint : ""}`, "err"); if (ev.line && D.file) setDebugLine({ path: D.file, line: ev.line, error: true }); }
        break;
      case "exited":
        dbgPrint(ev.code === 0 ? "Program finished." : `Program stopped (code ${ev.code}).`, "muted");
        status("Debugging finished");
        D.closed = true; D.stopped = null; setDebugLine(null); dbgButtons();
        break;
    }
  }
  async function dbgAsk(kind, spec) {
    let value;
    if (kind === "form") {
      value = {};
      for (const f of spec.fields || []) {
        const v = prompt(`New ${spec.class}: ${f.name}${f.unit ? " (" + f.unit + ")" : ""}${f.optional ? " (optional)" : ""}`, "");
        if (v === null) return debugStop();
        value[f.name] = v;
      }
    } else if (kind === "choose" || kind === "pick") {
      const opts = spec.options || [];
      const v = prompt(`${spec.question}\n` + opts.map((o, i) => `${i + 1}. ${o}`).join("\n") + "\n\nType a number:", "1");
      if (v === null) return debugStop();
      const i = Math.max(0, Math.min(opts.length - 1, (parseInt(v, 10) || 1) - 1));
      value = kind === "choose" ? opts[i] : String(i);
    } else if (kind === "confirm") {
      const ok = confirm(`${spec.role}: please review\nProposed: ${spec.value}\nReason: ${spec.trace || ""}\n\nOK to approve, Cancel to reject.`);
      const name = spec.user ? "" : (prompt("Your name", "") || "");
      const note = ok ? "" : (prompt("Why are you rejecting it?", "") || "");
      value = { approve: ok, name, note };
    } else {
      const v = prompt(spec.question || `The program asks (${kind})`, "");
      if (v === null) return debugStop();
      value = v;
    }
    await api("debug/cmd", { id: D.id, cmd: "answer", value }).catch(e => status(e.message));
  }
  let debugLine = null;
  function setDebugLine(dl) { debugLine = dl; if (editor) editor.renderMarks(); }
  function renderStack(frames) {
    const box = $("#dbg-stack"); box.innerHTML = "";
    frames.forEach((f, i) => {
      const row = el("div", { class: "item" + (i === 0 ? " on" : "") }, el("b", { text: f.name }), el("small", { text: `${f.file || ""}:${f.line}` }));
      row.addEventListener("click", () => { if (f.file && !f.file.startsWith("/")) jump({ file: f.file, line: f.line, col: 1, end: 1 }, false); });
      box.append(row);
    });
  }
  function renderVars(scopes) {
    const box = $("#dbg-vars"); box.innerHTML = "";
    for (const s of scopes) {
      box.append(el("div", { class: "group", text: s.scope }));
      if (!s.variables.length) box.append(el("div", { class: "item muted", text: "(none)" }));
      for (const v of s.variables) {
        const row = el("div", { class: "item var" }, el("span", { class: "nm", text: v.name }), el("span", { class: "eq", text: " = " }),
          el("span", { class: "vv" + (/hidden|confidential/i.test(v.value) ? " phi" : ""), text: v.value }));
        row.title = "Tap to watch it in the Output box";
        row.addEventListener("click", () => { if (D.stopped) dbgCmd("evaluate", { expr: v.name }); });
        box.append(row);
      }
    }
  }

  // ---- Git panel -------------------------------------------------------------------------------
  const G = { busy: false, status: null };
  async function gitRefresh(quiet) {
    try {
      const st = await api("git/status", {});
      G.status = st;
      const n = st.repo ? st.files.length : 0;
      $("#git-count").textContent = n ? n : "";
      if (!quiet || !$("#panel-git").classList.contains("hidden")) renderGit(st);
    } catch (e) {
      if (!quiet) { $("#git").innerHTML = ""; $("#git").append(el("p", { class: "muted", style: "padding:6px 10px", text: e.message })); }
    }
  }
  let gitTimer = 0;
  function gitSoon() { clearTimeout(gitTimer); gitTimer = setTimeout(() => gitRefresh(true), 600); }
  const LETTER = { M: "modified", A: "added", D: "deleted", R: "renamed", C: "copied", U: "conflict", "?": "new" };
  async function renderGit(st) {
    const seq = G.seq = (G.seq || 0) + 1;
    const box = $("#git"); box.innerHTML = "";
    $("#git-branch").textContent = "";
    if (!st.repo) {
      box.append(el("p", { class: "muted", style: "padding:6px 10px", text: "This folder is not a Git repository yet. Git keeps a history of your changes and lets you push them to GitHub." }));
      box.append(el("div", { style: "padding:4px 10px" }, el("button", { class: "primary", onclick: () => gitDo("git/init", {}, "Started a Git repository") }, "Start a repository")));
      return;
    }
    const sync = st.upstream ? `${st.ahead ? "↑" + st.ahead + " " : ""}${st.behind ? "↓" + st.behind : ""}` : "not pushed yet";
    $("#git-branch").textContent = ` ${st.branch} ${sync}`.trimEnd();
    const staged = st.files.filter(f => f.staged), changed = st.files.filter(f => f.changed || f.untracked);
    const msg = el("textarea", { id: "git-msg", rows: "2", placeholder: staged.length ? "Commit message: what did you change?" : "Commit message (all changes are committed if none are staged)", spellcheck: "true" });
    msg.value = G.draft || "";
    msg.addEventListener("input", () => { G.draft = msg.value; });
    msg.addEventListener("keydown", e => { if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); gitCommit(); } });
    box.append(el("div", { class: "git-commit" }, msg,
      el("button", { class: "primary", onclick: gitCommit, title: "Commit (Ctrl+Enter)" }, staged.length ? `Commit ${staged.length} file${staged.length === 1 ? "" : "s"}` : "Commit all")));
    const section = (title, files, isStaged) => {
      if (!files.length) return;
      box.append(el("div", { class: "group git-group" }, el("span", { text: `${title} (${files.length})` }),
        el("button", { class: "mini", title: isStaged ? "Unstage all" : "Stage all", onclick: () => gitDo(isStaged ? "git/unstage" : "git/stage", { paths: files.map(f => f.path) }) }, isStaged ? "− all" : "+ all")));
      for (const f of files) {
        const letter = isStaged ? f.index : (f.untracked ? "?" : f.work);
        const row = el("div", { class: "item gitfile" },
          el("span", { class: "gl-" + (letter === "?" ? "N" : letter), title: LETTER[letter] || letter, text: letter === "?" ? "N" : letter }),
          el("span", { class: "nm", text: f.path.split("/").pop() }), el("small", { class: "dir", text: f.path.includes("/") ? f.path.slice(0, f.path.lastIndexOf("/")) : "" }),
          el("button", { class: "mini", title: "Open the file", onclick: ev => { ev.stopPropagation(); if (letter !== "D") openFile(f.path); } }, "Open"),
          el("button", { class: "mini", title: isStaged ? "Unstage" : "Stage", onclick: ev => { ev.stopPropagation(); gitDo(isStaged ? "git/unstage" : "git/stage", { paths: [f.path] }); } }, isStaged ? "−" : "+"));
        row.addEventListener("click", () => gitDiff(f.path, isStaged));
        box.append(row);
      }
    };
    section("Staged changes", staged, true);
    section("Changes", changed, false);
    if (!st.files.length) box.append(el("p", { class: "muted", style: "padding:6px 10px", text: "No changes since the last commit." }));
    try {
      const log = await api("git/log", {});
      if (seq !== G.seq) return;
      if (log.commits.length) {
        box.append(el("div", { class: "group", text: "Recent commits" }));
        for (const c of log.commits.slice(0, 15)) box.append(el("div", { class: "item commit" }, el("code", { text: c.hash }), " ", c.subject, el("small", { text: `${c.author}, ${c.when}` })));
      }
    } catch (e) { /* the list is a nice-to-have */ }
  }
  async function gitDo(route, body, done) {
    if (G.busy) return; G.busy = true;
    try {
      const r = await api(route, body);
      const st = r.status || r; if (st && st.repo !== undefined) { G.status = st; renderGit(st); $("#git-count").textContent = st.files && st.files.length ? st.files.length : ""; }
      if (done) status(done);
      return r;
    } catch (e) { status(e.message); showModal("Git", `<pre class="gitmsg">${esc(e.message)}</pre>`); }
    finally { G.busy = false; }
  }
  async function gitCommit() {
    const msg = ($("#git-msg") || {}).value || "";
    if (!msg.trim()) { status("Write a commit message first"); $("#git-msg") && $("#git-msg").focus(); return; }
    for (const x of S.tabs) if (x.kind === "file" && (editor && editor.tab === x ? editor.ta.value : x.content) !== x.saved) await saveTab(x);
    const st = G.status || {};
    if (st.files && !st.files.some(f => f.staged)) {
      if (!st.files.length) return status("Nothing to commit");
      await gitDo("git/stage", { paths: st.files.map(f => f.path) });
    }
    const r = await gitDo("git/commit", { message: msg.trim() });
    if (r) { G.draft = ""; if ($("#git-msg")) $("#git-msg").value = ""; status("Committed " + r.committed); }
  }
  async function gitDiff(path, staged) {
    try {
      const r = await api("git/diff", { path, staged });
      const lines = (r.diff || "").split("\n");
      const html = lines.map(l => {
        const c = l.startsWith("+++") || l.startsWith("---") || l.startsWith("diff ") || l.startsWith("index ") || l.startsWith("new file") ? "meta"
          : l.startsWith("@@") ? "hunk" : l.startsWith("+") ? "add" : l.startsWith("-") ? "del" : "";
        return `<span class="${c}">${esc(l)}</span>`;
      }).join("\n");
      showModal(`${path} ${staged ? "(staged)" : "(changes)"}`, r.diff ? `<pre class="diff">${html}</pre>` : "<p class='muted'>No text changes to show.</p>");
    } catch (e) { status(e.message); }
  }
  async function gitPush() {
    status("Pushing…");
    const r = await gitDo("git/push", {}, "Pushed");
    if (r && r.output) showModal("Push", `<pre class="gitmsg">${esc(r.output)}</pre>`);
  }
  async function gitPull() {
    for (const x of S.tabs) if (x.kind === "file" && (editor && editor.tab === x ? editor.ta.value : x.content) !== x.saved) await saveTab(x);
    status("Pulling…");
    const r = await gitDo("git/pull", {}, "Pulled");
    if (!r) return;
    // reload open files that changed on disk
    for (const t of S.tabs) {
      if (t.kind !== "file") continue;
      try {
        const d = await api("file?path=" + encodeURIComponent(t.path));
        if (d.content !== t.saved) { t.saved = d.content; if (editor && editor.tab === t) setText(editor.ta, d.content); else t.content = d.content; }
      } catch (e) { /* the file may have been removed */ }
    }
    loadTree(); renderTabs();
    if (r.output) showModal("Pull", `<pre class="gitmsg">${esc(r.output)}</pre>`);
  }

  // ---- hooks called by argon.js --------------------------------------------------------------
  window.IDE = {
    editor(E) {
      E._bpLines = undefined;
      E.ta.addEventListener("input", () => { shiftBreakpoints(E); if (useHits.length) { useHits = []; } });
      E.gutter.addEventListener("click", e => {
        const g = e.target.closest(".gl"); if (!g) return;
        toggleBreakpoint(+g.dataset.l);
      });
      E.ta.addEventListener("mouseup", e => { if ((e.ctrlKey || e.metaKey) && E.ta.selectionStart === E.ta.selectionEnd) { e.preventDefault(); goDefinition(); } });
    },
    marks(E, tab) {
      if (!tab) return;
      if (E._bpLines === undefined) E._bpLines = E.ta.value.split("\n").length;
      $$(".gl.bp, .gl.dl", E.gutter).forEach(g => g.classList.remove("bp", "dl"));
      for (const l of BP[tab.path] || []) { const g = E.gutter.querySelector(`.gl[data-l="${l}"]`); if (g) g.classList.add("bp"); }
      if (debugLine && debugLine.path === tab.path) {
        E.marks.append(el("div", { class: "dbgline" + (debugLine.error ? " err" : ""), style: `top:${(debugLine.line - 1) * E.lineH + 4}px` }));
        const g = E.gutter.querySelector(`.gl[data-l="${debugLine.line}"]`); if (g) g.classList.add("dl");
      }
      for (const h of useHits) if (h.file === tab.path)
        E.marks.append(el("div", { class: "usehit" + (h.decl ? " decl" : ""), style: `top:${(h.line - 1) * E.lineH + 4}px;left:${(h.col - 1) * E.charW + 10}px;width:${(h.end - h.col) * E.charW}px` }));
      for (const p of tab.problems || []) if ((p.fixes || []).length && (!p.file || p.file === tab.path)) {
        const g = E.gutter.querySelector(`.gl[data-l="${p.line}"]`); if (g) g.title = "Quick fix available: Ctrl+. or the ⋯ button";
      }
    },
    key(e, E) {
      const mod = e.ctrlKey || e.metaKey;
      if (e.key === "F12" && !e.shiftKey) { e.preventDefault(); goDefinition(); return true; }
      if (e.key === "F12" && e.shiftKey) { e.preventDefault(); findUses(); return true; }
      if (e.key === "F2") { e.preventDefault(); renameSymbol(); return true; }
      if (mod && e.key === ".") { e.preventDefault(); quickFixMenu(); return true; }
      if (mod && (e.key === "b" || e.key === "B") && !e.shiftKey) { e.preventDefault(); goDefinition(); return true; }
      if (e.altKey && e.key === "ArrowLeft") { e.preventDefault(); goBack(); return true; }
      if (e.key === "F9") { e.preventDefault(); toggleBreakpoint(E.pos().line); return true; }
      return false;
    },
    checked(t) { loadFixes(t); },
    problemExtras(row, p, t) {
      if (!(p.fixes || []).length) return;
      const box = el("span", { class: "fixes" });
      for (const f of p.fixes) {
        const b = el("button", { class: "fixbtn", title: "Apply this fix", text: "Fix: " + f.title });
        b.addEventListener("click", ev => { ev.stopPropagation(); if (S.active !== t.path) activate(t.path); applyFix(f); });
        box.append(b);
      }
      row.append(box);
    },
    gitRefresh() { gitRefresh(false); },
    gitSoon,
  };

  // ---- wire up the page --------------------------------------------------------------------------
  const realSave = saveTab;
  saveTab = async t => { await realSave(t); gitSoon(); };   // eslint-disable-line no-global-assign

  $("#btn-debug").addEventListener("click", debugGo);
  $("#dbg-go").addEventListener("click", debugGo);
  $("#dbg-next").addEventListener("click", () => dbgCmd("next"));
  $("#dbg-in").addEventListener("click", () => dbgCmd("step"));
  $("#dbg-stepout").addEventListener("click", () => dbgCmd("out"));
  $("#dbg-stop").addEventListener("click", debugStop);
  $("#dbg-eval").addEventListener("keydown", e => {
    if (e.key !== "Enter") return;
    const v = e.target.value.trim(); if (!v) return;
    if (!D.stopped) { status("Values can be checked while the program is paused"); return; }
    dbgCmd("evaluate", { expr: v }); e.target.value = "";
  });
  $("#git-refresh").addEventListener("click", () => gitRefresh(false));
  $("#git-push").addEventListener("click", gitPush);
  $("#git-pull").addEventListener("click", gitPull);
  const more = el("button", { title: "Code actions: definition, uses, rename, quick fix, breakpoint", text: "⋯" });
  more.addEventListener("mousedown", e => { e.preventDefault(); actionsMenu(); });
  $("#symbar").prepend(more);

  document.addEventListener("keydown", e => {
    if (e.key === "F5" && !e.shiftKey) { e.preventDefault(); debugGo(); }
    else if (e.key === "F5" && e.shiftKey && D.id) { e.preventDefault(); debugStop(); }
    else if (e.key === "F10" && D.stopped) { e.preventDefault(); dbgCmd("next"); }
    else if (e.key === "F11" && D.stopped) { e.preventDefault(); dbgCmd(e.shiftKey ? "out" : "step"); }
    else if (e.key === "Escape") hideMenu();
  });
  document.addEventListener("mousedown", e => { if (!e.target.closest("#ctxmenu")) hideMenu(); });
  window.addEventListener("focus", () => gitSoon());
  dbgButtons();
  setTimeout(() => gitRefresh(true), 800);
})();
