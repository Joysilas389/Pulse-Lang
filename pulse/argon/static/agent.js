// Argon: the coding agent panel (right side, "Agent" tab). Uses argon.js helpers.
"use strict";

(() => {
  const A = { id: null, next: 0, busy: false, providers: [], changes: [], polling: false, plan: null, toolRows: {} };
  const LS = "argon.agent.";
  const save = (k, v) => { try { localStorage.setItem(LS + k, v); } catch (e) { /* private mode */ } };
  const load = k => { try { return localStorage.getItem(LS + k); } catch (e) { return null; } };

  // ---- the Simulator / Agent switch --------------------------------------------------------
  function showRight(which) {
    $$("#right .rtabs button").forEach(b => b.classList.toggle("on", b.dataset.right === which));
    const agent = which === "agent", sim = which === "sim";
    $("#agent-view").classList.toggle("hidden", !agent);
    $("#preview-view").classList.toggle("hidden", which !== "preview");
    $("#sim-tabs").classList.toggle("hidden", !sim);
    $("#sim-body").classList.toggle("hidden", !sim);
    $("#sim-status").classList.toggle("hidden", !sim);
    $("#right").classList.toggle("agent-on", !sim);
    if (agent && !A.providers.length) loadProviders();
    if (agent && A.id) setTimeout(() => $("#ag-input").focus({ preventScroll: true }), 0);
  }

  // ---- setup -------------------------------------------------------------------------------
  async function loadProviders() {
    try {
      const r = await api("agent/providers", {});
      A.providers = r.providers;
      const sel = $("#ag-provider"); sel.innerHTML = "";
      for (const p of r.providers) {
        const tag = p.ready ? (p.local ? " (on this device)" : " ✓") : " (needs a key)";
        sel.append(el("option", { value: p.id, text: p.label.replace(" (on this device)", "") + tag }));
      }
      const first = r.providers.find(p => p.ready && !p.local) || r.providers[0];
      sel.value = load("provider") || (first && first.id) || "claude";
      providerChanged();
    } catch (e) { status(e.message); }
  }
  async function providerChanged() {
    const id = $("#ag-provider").value; save("provider", id);
    const p = A.providers.find(x => x.id === id) || {};
    const hint = $("#ag-keyhint");
    if (window.PulseWeb && p.key_env) {           // Argon in the browser: the user's own key, kept in this browser
      hint.innerHTML = "";
      const b = el("button", { class: "mini", text: p.has_key ? "Change key" : "Set key" });
      b.addEventListener("click", () => PulseWeb.keyDialog(p, loadProviders));
      hint.append(p.has_key ? `Using your ${p.key_env}, kept in this browser and sent only to the service. ` :
        `${p.label.replace(" (on this device)", "")} needs your API key. It stays in this browser. `, b);
    } else if (window.PulseWeb && p.local) hint.textContent = "Models on your own device can't be reached from this web page. Pick a service on the internet, or use Argon on your computer.";
    else if (p.key_env && !p.has_key) {
      hint.innerHTML = `Set the key in the terminal (never here), then restart Argon:<br><code>export ${esc(p.key_env)}=your-key</code>` +
        (p.needs_base ? `<br><code>export PULSE_AGENT_BASE_URL=https://.../v1</code>` : "");
    } else if (p.local) hint.textContent = "Runs on this device. Start it first (for Ollama: ollama serve), then pick a model you have pulled.";
    else if (p.needs_base && !p.base_set) hint.innerHTML = "Set the address in the terminal, then restart Argon:<br><code>export PULSE_AGENT_BASE_URL=https://.../v1</code>";
    else hint.textContent = p.key_env ? `Using ${p.key_env} from the terminal.` : "";
    $("#ag-model").value = load("model." + id) || p.default || "";
    const dl = $("#ag-models"); dl.innerHTML = "";
    (p.models || []).forEach(m => dl.append(el("option", { value: m })));
    $("#ag-model").placeholder = p.default ? p.default : "type or pick a model name";
    if (p.ready && !(p.models || []).length) {
      try {
        const r = await api("agent/models", { provider: id });
        if ($("#ag-provider").value !== id) return;
        r.models.forEach(m => dl.append(el("option", { value: m })));
        if (!$("#ag-model").value && r.models.length) $("#ag-model").value = r.models[0];
      } catch (e) { /* the list is a convenience */ }
    }
  }
  async function start() {
    const provider = $("#ag-provider").value, model = $("#ag-model").value.trim(), mode = $("#ag-mode").value;
    const task = $("#ag-task").value.trim();
    const budget = $("#ag-limit").value.trim();
    if (!task) { $("#ag-task").focus(); return status("Say what the agent should build"); }
    save("model." + provider, model); save("mode", mode); save("limit", budget);
    for (const x of S.tabs) if (x.kind === "file" && (editor && editor.tab === x ? editor.ta.value : x.content) !== x.saved) await saveTab(x);
    $("#ag-start").disabled = true;
    try {
      const r = await api("agent/start", { provider, model, mode, task, budget });
      $("#ag-task").value = "";
      openSession(r.id, `${r.label} · ${r.mode === "auto" ? "auto-apply" : "review"}`);
      watchAll();
    } catch (e) { status(e.message); alert(e.message); }
    finally { $("#ag-start").disabled = false; }
  }
  // ---- several agents ---------------------------------------------------------------------
  // ---- what the agent has spent ---------------------------------------------------------------
  const money = sp => {
    if (!sp) return "";
    const t = sp.tokens >= 1000 ? `${(sp.tokens / 1000).toFixed(1)}k tokens` : `${sp.tokens} tokens`;
    if (sp.cost == null) return t;
    return `$${sp.cost.toFixed(sp.cost < 1 ? 3 : 2)}${sp.budget ? " of $" + sp.budget.toFixed(2) : ""} · ${t}`;
  };
  function showSpend(sp) {
    A.spend = sp;
    const m = $("#ag-spend"); if (!m) return;
    m.textContent = money(sp);
    m.classList.toggle("near", !!(sp && sp.budget && sp.cost != null && sp.cost >= sp.budget * 0.8));
    m.title = sp && sp.cost == null ? "The price of this model is unknown: set PULSE_AGENT_PRICE=\"input,output\" (dollars per million tokens) to count it" :
      "What this agent has spent so far" + (sp && sp.budget ? "; it stops at the limit" : "");
  }
  async function raiseLimit(id, current) {
    const v = prompt("New spending limit in dollars (empty for no limit):", current ? (current * 2).toFixed(2) : "");
    if (v === null) return;
    try {
      const sp = await api("agent/budget", { id, budget: v.trim().replace(/^\$/, "") });
      if (id === A.id) { showSpend(sp); send("Continue where you stopped."); }
      else api("agent/send", { id, text: "Continue where you stopped." }).catch(() => {});
      refreshList();
    } catch (e) { status(e.message); alert(e.message); }
  }

  function openSession(id, label) {
    Object.assign(A, { id, next: 0, changes: [], plan: null, toolRows: {}, busy: false, spend: null });
    $("#ag-feed").innerHTML = ""; showSpend(null);
    $("#ag-label").textContent = label || "";
    $("#agent-setup").classList.add("hidden"); $("#agent-session").classList.remove("hidden");
    showRight("agent"); if (isMobile()) showView("agent");
    refreshChanges();
    poll(id);
  }
  function newAgent() {
    A.id = null; A.changes = []; setCount();
    $("#agent-session").classList.add("hidden"); $("#agent-setup").classList.remove("hidden");
    showRight("agent"); if (isMobile()) showView("agent");
    $("#ag-back").classList.toggle("hidden", !M.agents.length);
    setTimeout(() => $("#ag-task").focus(), 0);
  }
  async function endSession(id) {
    id = id || A.id; if (!id) return;
    const row = M.agents.find(r => r.id === id);
    const waiting = id === A.id ? A.changes.filter(c => c.status === "pending").length : (row ? row.pending : 0);
    if (waiting && !confirm(`${waiting} change(s) are still waiting for review and will be thrown away. End this agent?`)) return;
    await api("agent/close", { id }).catch(() => {});
    if (id === A.id) {
      A.id = null; A.changes = []; setCount();
      const next = M.agents.find(r => r.id !== id);
      if (next) openSession(next.id, next.label); else newAgent();
    }
    await refreshList();
  }

  // ---- the Agent Manager --------------------------------------------------------------------
  const M = { agents: [], needs: 0, timer: 0, open: false, overlaps: {}, knowledge: null };
  const STATE = { working: "Working", waiting: "Needs your answer", idle: "Waiting for you", done: "Done", error: "Stopped with an error" };
  async function refreshList() {
    try {
      const r = await api("agent/list", {});
      M.agents = r.agents; M.needs = r.needs_you; M.overlaps = r.overlaps; M.knowledge = r.knowledge; M.max = r.max; M.spent = r.spent;
      $("#btn-agents-n").textContent = M.needs || "";
      if (!A.busy) $("#agent-badge").textContent = M.needs || pendingCount() || "";
      if (M.open) renderManager();
    } catch (e) { /* Argon may be restarting */ }
  }
  function watchAll() {
    clearInterval(M.timer);
    M.timer = setInterval(() => { if (M.agents.length || A.id || M.open) refreshList(); }, M.open ? 1500 : 3000);
    refreshList();
  }
  const plainModal = showModal;
  showModal = (title, html) => { $("#modal").classList.remove("manager"); M.open = false; plainModal(title, html); };  // eslint-disable-line no-global-assign
  function openManager() {
    plainModal("Agent Manager", "");
    M.open = true;
    $("#modal").classList.add("manager");
    watchAll(); renderManager();
  }
  function closeManagerIfOpen() {
    if (M.open) { $("#modal").classList.add("hidden"); }
  }
  // The agent's last words on a manager card: escaped, with `code` styled and **bold** markers dropped.
  function lastLine(text) {
    const d = el("div", { class: "mg-last" });
    d.innerHTML = esc(text).replace(/\*\*([^*\n]+)\*\*/g, "$1").replace(/`([^`\n]+)`/g, "<code>$1</code>");
    return d;
  }
  function renderManager() {
    if ($("#modal").classList.contains("hidden") || !$("#modal").classList.contains("manager")) { M.open = false; $("#modal").classList.remove("manager"); watchAll(); return; }
    const body = $("#modal-body"); body.innerHTML = "";
    $("#modal-title").textContent = `Agent Manager (${M.agents.length} of ${M.max || 8})`;
    body.append(el("div", { class: "row mg-top" },
      el("button", { class: "primary", onclick: () => { closeManagerIfOpen(); newAgent(); } }, "+ New agent"),
      el("button", { onclick: editKnowledge, title: "The notes every agent reads first" }, M.knowledge ? `Project knowledge (${M.knowledge})` : "Write project knowledge (PULSE.md)")));
    body.append(el("p", { class: "muted mg-help", text: "Each agent works in its own private copy of the project, so several can work at once. Nothing reaches your files until you accept it." +
      (M.spent ? ` All open agents together have spent $${M.spent.toFixed(M.spent < 1 ? 3 : 2)}.` : "") }));
    // what needs the person
    const needs = [];
    for (const r of M.agents) {
      for (const w of r.waiting) needs.push(el("div", { class: "mg-need" }, el("b", { text: r.title }), el("span", { text: " asks: " + w.title }),
        el("span", { class: "spacer" }),
        el("button", { class: "primary mini", onclick: () => decideFor(r.id, w.id, true) }, "Approve"),
        el("button", { class: "mini", onclick: () => decideFor(r.id, w.id, false) }, "Decline")));
      if (r.pending && r.state !== "working") needs.push(el("div", { class: "mg-need" }, el("b", { text: r.title }),
        el("span", { text: ` has ${r.pending} change(s) to review` + (r.pending_errors ? ` (${r.pending_errors} with errors)` : "") }),
        el("span", { class: "spacer" }),
        el("button", { class: "primary mini", onclick: () => { closeManagerIfOpen(); openSession(r.id, r.label); setTimeout(openReview, 400); } }, "Review")));
    }
    if (needs.length) { body.append(el("div", { class: "group", text: "Needs you" })); needs.forEach(n => body.append(n)); }
    const overlaps = Object.entries(M.overlaps || {});
    if (overlaps.length) body.append(el("div", { class: "mg-warn" }, "Several agents changed the same file: ",
      ...overlaps.map(([f, ids]) => el("code", { text: `${f} (${ids.length})` })), ". Accept one, then ask the others to read it again."));
    body.append(el("div", { class: "group", text: "Agents" }));
    if (!M.agents.length) body.append(el("p", { class: "muted", text: "No agents yet. Start one with + New agent." }));
    for (const r of M.agents) {
      const card = el("div", { class: "mg-card " + r.state + (r.id === A.id ? " current" : "") },
        el("div", { class: "mg-line" }, el("span", { class: "mg-dot" }), el("b", { text: r.title }), el("span", { class: "spacer" }),
          el("span", { class: "mg-state", text: STATE[r.state] || r.state })),
        el("div", { class: "muted mg-meta", text: `${r.label} · ${r.mode === "auto" ? "auto-apply" : "review"}` +
          (r.plan[1] ? ` · plan ${r.plan[0]}/${r.plan[1]}` : "") + (r.pending ? ` · ${r.pending} to review` : "") + (r.accepted ? ` · ${r.accepted} accepted` : "") +
          (r.spend && r.spend.tokens ? ` · ${money(r.spend)}` : "") }),
        r.last ? lastLine(r.last) : null);
      const btns = el("div", { class: "row" },
        el("button", { class: "mini primary", onclick: () => { closeManagerIfOpen(); openSession(r.id, `${r.label} · ${r.mode === "auto" ? "auto-apply" : "review"}`); } }, r.id === A.id ? "Showing" : "Open"));
      if (r.state === "working") btns.append(el("button", { class: "mini", onclick: () => api("agent/stop", { id: r.id }).then(refreshList) }, "Stop"));
      if (r.spend && r.spend.budget && r.spend.cost != null && r.spend.cost >= r.spend.budget)
        btns.append(el("button", { class: "mini", onclick: () => raiseLimit(r.id, r.spend.budget) }, "Raise limit"));
      btns.append(el("button", { class: "mini", onclick: () => endSession(r.id) }, "End"));
      card.append(btns);
      body.append(card);
    }
  }
  async function decideFor(aid, did, approve) {
    try { await api("agent/decide", { id: aid, action: did, approve }); } catch (e) { status(e.message); }
    refreshList(); if (aid === A.id) refreshChanges();
  }
  async function editKnowledge() {
    try {
      const r = await api("agent/knowledge", {});
      closeManagerIfOpen();
      await loadTree();
      await openFile(r.path);
      status(r.created ? `Created ${r.path}: fill it in; every agent reads it first` : `Every agent reads ${r.path} first`);
    } catch (e) { status(e.message); }
  }

  // ---- the feed ------------------------------------------------------------------------------
  const feed = () => $("#ag-feed");
  function add(node) {
    const f = feed(); const atEnd = f.scrollHeight - f.scrollTop - f.clientHeight < 60;
    f.append(node); if (atEnd) f.scrollTop = f.scrollHeight;
    return node;
  }
  const TOOL_WORDS = {
    list_files: "Looked at the files", read_file: "Read", search: "Searched for", write_file: "Wrote", edit_file: "Edited",
    delete_file: "Deleted", check: "Checked", run_tests: "Ran tests in", simulate: "Simulated", debug: "Debugged",
    format: "Formatted", read_docs: "Read the docs:", update_plan: "Updated the plan", library_new: "Created library",
    library_check: "Checked library", library_install: "Install", library_remove: "Uninstall", library_publish: "Publish",
    library_retire: "Retire", git_status: "Looked at Git", git_commit: "Commit", finish: "Finished", preview: "Previewed",
  };
  function toolLine(ev) {
    const a = ev.args || {};
    const what = a.path || a.folder || a.spec || a.name || a.text || a.topic || "";
    const row = el("div", { class: "ag-tool run" }, el("span", { class: "ico" }), el("span", { text: `${TOOL_WORDS[ev.name] || ev.name} ` }),
      what ? el("code", { text: String(what) + (ev.name === "debug" && a.line ? `:${a.line}` : "") }) : null);
    row.addEventListener("click", () => { const d = row.querySelector(".detail"); if (d) d.classList.toggle("hidden"); });
    A.toolRows[ev.n] = row;
    return add(row);
  }
  async function event(ev) {
    switch (ev.type) {
      case "started": break;
      case "user": add(el("div", { class: "ag-msg user", text: ev.text })); break;
      case "assistant": { const d = el("div", { class: "ag-msg bot md" }); d.innerHTML = markdown(ev.text); add(d); break; }
      case "tool": toolLine(ev); break;
      case "tool_done": {
        const row = A.toolRows[ev.of]; if (!row) break;
        row.classList.remove("run"); row.classList.add(ev.ok ? "ok" : "bad");
        if (ev.summary) row.append(el("pre", { class: "detail hidden", text: ev.summary }));
        break;
      }
      case "plan": renderPlan(ev.steps); break;
      case "change": refreshChanges(); break;
      case "artifact": artifact(ev); break;
      case "action": actionCard(ev); break;
      case "action_done": {
        const card = document.getElementById("act-" + ev.id);
        if (card) { card.querySelectorAll("button").forEach(b => b.remove()); card.append(el("div", { class: "muted", text: ev.approved ? "Approved" : "Declined" })); }
        break;
      }
      case "note": add(el("div", { class: "ag-note", text: ev.text })); break;
      case "error": add(el("div", { class: "ag-note err", text: ev.text })); break;
      case "usage": showSpend(ev); break;
      case "limit": {
        const id = A.id;
        add(el("div", { class: "ag-card action" }, el("div", { class: "ag-card-title", text: ev.text }),
          el("div", { class: "row" }, el("button", { class: "primary", onclick: () => raiseLimit(id, ev.budget) }, "Raise the limit"))));
        break;
      }
      case "status":
        A.busy = ev.state === "working";
        $("#ag-stop").disabled = !A.busy;
        $("#right").classList.toggle("agent-busy", A.busy);
        $("#agent-badge").textContent = A.busy ? "…" : (pendingCount() || "");
        if (!A.busy) { refreshChanges(); loadTree(); }
        refreshList();
        break;
    }
  }
  function renderPlan(steps) {
    if (A.plan) A.plan.remove();
    const icon = { todo: "○", doing: "✱", done: "✓" };
    const card = el("div", { class: "ag-card plan" }, el("div", { class: "ag-card-title", text: "Plan" }));
    steps.forEach((s, i) => {
      const row = el("div", { class: "step " + s.status }, el("span", { class: "si", text: icon[s.status] || "○" }), el("span", { text: s.text }));
      const c = el("button", { class: "mini", title: "Comment on this step", text: "Comment" });
      c.addEventListener("click", () => {
        const t = prompt(`Your comment on step ${i + 1}: "${s.text}"`, "");
        if (t && t.trim()) send(`Comment on plan step ${i + 1} ("${s.text}"): ${t.trim()}`);
      });
      row.append(c); card.append(row);
    });
    A.plan = add(card);
  }
  function artifact(ev) {
    if (ev.kind === "walkthrough") {
      const body = el("div", { class: "md" }); body.innerHTML = markdown(ev.text || "");
      const card = el("div", { class: "ag-card walk" }, el("div", { class: "ag-card-title", text: "Walkthrough" }), body);
      if ((ev.changes || []).length) {
        const list = el("div", { class: "walk-files" });
        for (const c of ev.changes) list.append(el("div", {}, el("code", { text: c.path }), ` ${c.kind}, ${c.status}`,
          c.errors ? el("span", { class: "bad", text: ` · ${c.errors} error(s)` }) : el("span", { class: "good", text: " · passes Pulse's checks" })));
        card.append(list);
        if (ev.changes.some(c => c.status === "pending")) card.append(el("button", { class: "primary", onclick: openReview }, "Review changes"));
      }
      add(card); return;
    }
    const title = { tests: "Tests", simulation: "Simulation", library_check: "Library check", preview: "Preview" }[ev.kind] || ev.kind;
    const card = el("div", { class: "ag-card art " + (ev.ok ? "good" : "bad") },
      el("div", { class: "ag-card-title" }, `${ev.ok ? "✓" : "✗"} ${title}: `, el("code", { text: ev.path || "" })),
      el("pre", { class: "hidden", text: ev.text || "" }));
    card.addEventListener("click", () => card.querySelector("pre").classList.toggle("hidden"));
    add(card);
  }
  function actionCard(ev) {
    const card = el("div", { class: "ag-card action", id: "act-" + ev.id },
      el("div", { class: "ag-card-title", text: "The agent asks: " + ev.title }), el("div", { class: "muted", text: ev.detail || "" }));
    const yes = el("button", { class: "primary", text: "Approve" }), no = el("button", { text: "Decline" });
    yes.addEventListener("click", () => decide(ev.id, true));
    no.addEventListener("click", () => decide(ev.id, false));
    card.append(el("div", { class: "row" }, yes, no));
    add(card);
    status("The agent is waiting for your answer");
    if (isMobile()) showView("agent");
  }
  async function decide(id, approve) {
    try {
      const r = await api("agent/decide", { id: A.id, action: id, approve });
      if (r.error) status(r.error);
      refreshChanges(); refreshList();
    } catch (e) { status(e.message); }
  }

  async function poll(id) {
    while (A.id === id) {
      let r;
      try { r = await api("agent/poll", { id, since: A.next }); }
      catch (e) { if (A.id === id) { add(el("div", { class: "ag-note err", text: e.message })); } return; }
      if (A.id !== id) return;
      A.next = r.next;
      for (const ev of r.events) await event(ev);
    }
  }
  async function send(text) {
    text = (text || "").trim(); if (!text || !A.id) return;
    try { await api("agent/send", { id: A.id, text }); } catch (e) { status(e.message); }
  }

  // ---- reviewing changes ---------------------------------------------------------------------
  const pendingCount = () => A.changes.filter(c => c.status === "pending").length;
  function setCount() {
    const n = pendingCount();
    $("#ag-count").textContent = n || "";
    $("#agent-badge").textContent = A.busy ? "…" : (n || "");
  }
  let changesTimer = 0;
  function refreshChanges() {
    clearTimeout(changesTimer);
    changesTimer = setTimeout(async () => {
      if (!A.id) return;
      try { A.changes = (await api("agent/changes", { id: A.id })).changes; setCount(); if (!$("#modal").classList.contains("hidden") && $("#modal-title").textContent.startsWith("Agent changes")) renderReview(); }
      catch (e) { /* the session may have ended */ }
    }, 250);
  }
  function diffHtml(diff) {
    return diff.split("\n").filter(l => !l.startsWith("---") && !l.startsWith("+++")).map(l => {
      const c = l.startsWith("@@") ? "hunk" : l.startsWith("+") ? "add" : l.startsWith("-") ? "del" : "";
      return `<span class="${c}">${esc(l)}</span>`;
    }).join("\n");
  }
  function openReview() { showModal("Agent changes", ""); renderReview(); }
  function renderReview() {
    const body = $("#modal-body"); body.innerHTML = "";
    $("#modal-title").textContent = `Agent changes (${pendingCount()} waiting)`;
    if (!A.changes.length) { body.append(el("p", { class: "muted", text: "No changes yet." })); return; }
    if (pendingCount()) body.append(el("div", { class: "row ag-all" },
      el("button", { class: "primary", onclick: () => review("accept", "*") }, "Accept all that pass"),
      el("button", { onclick: () => { if (confirm("Reject every waiting change?")) review("reject", "*"); } }, "Reject all")));
    for (const c of A.changes) {
      const ck = c.checker || {};
      const badge = c.path.endsWith(".pulse") ? (ck.errors ? el("span", { class: "bad", text: `${ck.errors} error(s)` }) :
        el("span", { class: "good", text: ck.warnings ? `passes, ${ck.warnings} warning(s)` : "passes Pulse's checks" })) : null;
      const head = el("div", { class: "rv-head" }, el("code", { text: c.path }),
        el("span", { class: "muted", text: ` ${c.kind} +${c.added} −${c.removed} ` }), badge, el("span", { class: "spacer" }));
      if (c.status === "pending") {
        const acc = el("button", { class: "primary mini", text: "Accept" }), rej = el("button", { class: "mini", text: "Reject" });
        acc.addEventListener("click", async () => {
          if (ck.errors && !confirm(`${c.path} still has Pulse errors. Accept it anyway?`)) return;
          if (c.conflict && !confirm(`${c.path} was changed in the editor after the agent read it. Accepting replaces your edits. Continue?`)) return;
          review("accept", c.path, ck.errors > 0 || c.conflict);
        });
        rej.addEventListener("click", () => review("reject", c.path));
        head.append(acc, rej);
      } else head.append(el("span", { class: c.status === "accepted" ? "good" : "muted", text: c.status }));
      const box = el("div", { class: "rv-file " + c.status }, head);
      if (c.conflict) box.append(el("div", { class: "bad", text: "Changed in the editor since the agent read it." }));
      if (ck.problems && ck.problems.length) box.append(el("div", { class: "rv-probs" }, ...ck.problems.slice(0, 8).map(p =>
        el("div", { class: p.severity === "error" ? "bad" : "warn", text: `line ${p.line}: ${p.kind}: ${p.message}` }))));
      const pre = el("pre", { class: "diff" }); pre.innerHTML = c.diff ? diffHtml(c.diff) : "<span class='muted'>(no text changes)</span>";
      box.append(pre);
      body.append(box);
    }
  }
  async function review(action, path, force) {
    try {
      const r = await api("agent/" + action, { id: A.id, path, force: !!force });
      A.changes = r.changes; setCount();
      const errs = r.results.filter(x => x.error);
      if (errs.length) status(errs.map(x => `${x.path}: ${x.error}`).join("; "));
      else status(`${action === "accept" ? "Accepted" : "Rejected"} ${r.results.length} file(s)`);
      if (action === "accept") await reloadOpenTabs(r.results.filter(x => x.ok).map(x => x.path));
      loadTree();
      if (!$("#modal").classList.contains("hidden")) renderReview();
    } catch (e) { status(e.message); }
  }
  async function reloadOpenTabs(paths) {
    for (const p of paths) {
      const t = S.tabs.find(x => x.path === p); if (!t) continue;
      try {
        const d = await api("file?path=" + encodeURIComponent(p));
        t.saved = d.content; t.content = d.content;
        if (editor && editor.tab === t) { editor.ta.value = d.content; editor.render(); scheduleCheck(0); }
      } catch (e) { /* deleted */ }
    }
    renderTabs();
  }

  // ---- wiring ---------------------------------------------------------------------------------
  $$("#right .rtabs button").forEach(b => b.addEventListener("click", () => showRight(b.dataset.right)));
  $("#ag-provider").addEventListener("change", providerChanged);
  $("#ag-start").addEventListener("click", start);
  $("#ag-task").addEventListener("keydown", e => { if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); start(); } });
  $("#ag-send").addEventListener("click", () => { send($("#ag-input").value); $("#ag-input").value = ""; });
  $("#ag-input").addEventListener("keydown", e => { if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); $("#ag-send").click(); } });
  $("#ag-stop").addEventListener("click", () => A.id && api("agent/stop", { id: A.id }).catch(() => {}));
  $("#ag-new").addEventListener("click", newAgent);
  $("#ag-end").addEventListener("click", () => endSession());
  $("#ag-all").addEventListener("click", openManager);
  $("#ag-back").addEventListener("click", () => { const r = M.agents[0]; if (r) openSession(r.id, r.label); });
  $("#btn-agents").addEventListener("click", openManager);
  $("#modal-close").addEventListener("click", () => { $("#modal").classList.remove("manager"); M.open = false; watchAll(); });
  watchAll();
  $("#ag-review").addEventListener("click", openReview);
  const m = load("mode"); if (m) $("#ag-mode").value = m;
  const lim = load("limit"); $("#ag-limit").value = lim === null ? "1" : lim;
  window.AGENT = { show: () => showRight("agent"), hide: () => { if (!$("#preview-view").classList.contains("hidden")) return; showRight("sim"); }, showRight };
})();
