// Argon: AI inside the editor (Ask AI, suggestions as you type) and the live Preview panel.
"use strict";

(() => {
  const LS = "argon.ai.";
  const save = (k, v) => { try { localStorage.setItem(LS + k, v); } catch (e) { /* private mode */ } };
  const load = k => { try { return localStorage.getItem(LS + k); } catch (e) { return null; } };
  const X = { providers: [], ghost: null, timer: 0, seq: 0, last: null };

  async function providers() {
    if (X.providers.length) return X.providers;
    try { X.providers = (await api("agent/providers", {})).providers; } catch (e) { status(e.message); }
    return X.providers;
  }
  function settings() {
    const ready = X.providers.find(p => p.ready && !p.local) || X.providers.find(p => p.ready) || X.providers[0] || {};
    return { provider: load("provider") || ready.id || "claude", model: load("model") || "", suggest: load("suggest") === "1" };
  }
  const money = c => "$" + (c || 0).toFixed((c || 0) < 1 ? 3 : 2);

  // ---- Ask AI ------------------------------------------------------------------------------
  async function openAsk() {
    const tab = cur();
    if (!tab || tab.kind !== "file" || !editor) return status("Open a file first, then select the code to change");
    await providers();
    const ta = editor.ta, start = ta.selectionStart, end = ta.selectionEnd;
    const st = settings();
    showModal("Ask AI", "");
    const body = $("#modal-body"); body.innerHTML = "";
    const sel = el("select", { id: "ai-provider" });
    for (const p of X.providers) sel.append(el("option", { value: p.id, text: p.label + (p.ready ? "" : " (needs a key)") }));
    sel.value = st.provider;
    const model = el("input", { id: "ai-model", placeholder: "default model", value: st.model, spellcheck: "false", autocomplete: "off", autocapitalize: "off" });
    const sug = el("input", { type: "checkbox", id: "ai-suggest" }); sug.checked = st.suggest;
    const what = start === end ? `at line ${editor.pos(start).line} (nothing selected: it will insert code there)`
      : `lines ${editor.pos(start).line} to ${editor.pos(end).line} (${end - start} characters selected)`;
    const ins = el("textarea", { id: "ai-ins", rows: "3", placeholder: "e.g. Add a check that the weight is between 2 kg and 150 kg" });
    const go = el("button", { class: "primary", text: "Ask" });
    const out = el("div", { id: "ai-out" });
    const spend = el("div", { class: "muted ai-spend" });
    body.append(
      el("p", { class: "muted", text: "Changes " + what + ". Pulse checks the result before you see it; nothing changes until you press Accept." }),
      el("label", {}, "What should change?", ins),
      el("div", { class: "row" }, go, el("span", { class: "spacer" })),
      out,
      el("details", { class: "ai-settings" }, el("summary", { text: "Model and suggestions" }),
        el("label", {}, "Model service ", sel), el("label", {}, "Model ", model),
        el("label", { class: "check" }, sug, " Suggest code as I type (grey text; Tab or the Accept button takes it). Each suggestion is a small paid call."),
        el("div", { class: "hint", text: "Keys are set in the terminal, never here. For Claude, suggestions use claude-haiku-5-5 (fast and cheap) unless you name a model." })),
      spend);
    const persist = () => { save("provider", sel.value); save("model", model.value.trim()); save("suggest", sug.checked ? "1" : "0"); if (!sug.checked) hideGhost(); };
    [sel, model, sug].forEach(x => x.addEventListener("change", persist));
    showUsage(spend);
    const text = ta.value, path = tab.path;
    const ask = async () => {
      const instruction = ins.value.trim(); if (!instruction) return ins.focus();
      persist(); go.disabled = true; out.innerHTML = ""; out.append(el("p", { class: "muted", text: "Asking the model..." }));
      try {
        const r = await api("ai/edit", { path, text, start, end, instruction, provider: sel.value, model: model.value.trim() });
        showResult(out, r, tab, text); showUsage(spend, r.usage);
      } catch (e) { out.innerHTML = ""; out.append(el("p", { class: "bad", text: e.message })); }
      finally { go.disabled = false; }
    };
    go.addEventListener("click", ask);
    ins.addEventListener("keydown", e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ask(); } });
    setTimeout(() => ins.focus(), 0);
  }
  function showResult(out, r, tab, sent) {
    out.innerHTML = "";
    const c = r.check;
    const verdict = !c ? el("p", { class: "muted", text: "Not a Pulse file: no checks." })
      : c.errors ? el("p", { class: "bad", text: `Pulse finds ${c.errors} error(s) in the file with this change` + (r.errors_before ? ` (${r.errors_before} before)` : "") + ":" })
      : el("p", { class: "good", text: "✓ The file passes Pulse's checks with this change" + (c.warnings ? ` (${c.warnings} warning(s))` : "") });
    out.append(verdict);
    if (c && c.errors) out.append(el("ul", {}, ...c.problems.filter(p => p.severity === "error").slice(0, 8)
      .map(p => el("li", { text: `line ${p.line}: ${p.kind}: ${p.message}` }))));
    if (r.retried) out.append(el("p", { class: "muted", text: "The first answer had errors, so the model was asked once more." }));
    const pre = el("pre", { class: "diff" });
    pre.innerHTML = r.diff ? r.diff.split("\n").filter(l => !l.startsWith("---") && !l.startsWith("+++")).map(l =>
      `<span class="${l.startsWith("@@") ? "hunk" : l.startsWith("+") ? "add" : l.startsWith("-") ? "del" : ""}">${esc(l)}</span>`).join("\n")
      : "<span class='muted'>(no change)</span>";
    out.append(pre);
    const yes = el("button", { class: "primary", text: c && c.errors ? "Accept anyway" : "Accept" });
    const no = el("button", { text: "Reject" });
    yes.addEventListener("click", () => {
      if (!editor || editor.tab !== tab) { activate(tab.path); }
      const ta = editor.ta;
      if (ta.value === sent) ta.setRangeText(r.replacement, r.start, r.end, "end");
      else if (ta.value.slice(r.start, r.end) === sent.slice(r.start, r.end)) ta.setRangeText(r.replacement, r.start, r.end, "end");
      else return status("The file changed since you asked: ask again");
      ta.dispatchEvent(new Event("input")); ta.focus();
      $("#modal").classList.add("hidden"); status("AI change applied: Save when you are happy (Ctrl+Z undoes it)");
    });
    no.addEventListener("click", () => { $("#modal").classList.add("hidden"); editor && editor.ta.focus(); });
    out.append(el("div", { class: "row" }, yes, no));
  }
  async function showUsage(node, u) {
    try { u = u || await api("ai/usage", {}); } catch (e) { return; }
    node.textContent = `Editor AI this session: ${u.editor.calls} call(s), ${money(u.editor.cost)}` +
      (u.editor.unpriced_calls ? ` (+${u.editor.unpriced_calls} with unknown price)` : "") +
      (u.agents.tokens ? ` · agents: ${money(u.agents.cost)}` : "");
  }

  // ---- suggestions as you type -------------------------------------------------------------
  function hideGhost() {
    clearTimeout(X.timer); X.seq++; X.pendingAt = null;
    if (X.ghost) { X.ghost.node.remove(); X.ghost = null; }
    $("#st-ai").classList.add("hidden");
  }
  function typed(E) {
    hideGhost();
    if (load("suggest") !== "1" || !E.tab || E.tab.kind !== "file") return;
    const ta = E.ta;
    if (ta.selectionStart !== ta.selectionEnd) return;
    const v = ta.value, o = ta.selectionStart;
    const eol = v.indexOf("\n", o); const rest = v.slice(o, eol < 0 ? v.length : eol);
    if (rest.trim()) return;                                   // only at the end of a line
    const lineText = v.slice(v.lastIndexOf("\n", o - 1) + 1, o);
    if (!lineText.trim() && !/[{;}]$/.test(v.slice(Math.max(0, o - 300), o).trimEnd())) return;   // a blank line: only after a statement
    const seq = ++X.seq; X.pendingAt = o;
    X.timer = setTimeout(async () => {
      const st = settings();
      try {
        const r = await api("ai/complete", { path: E.tab.path, text: v, offset: o, provider: st.provider, model: st.model });
        if (seq !== X.seq || ta.value !== v || ta.selectionStart !== o || !r.suggestion) return;
        showGhost(E, o, r.suggestion);
      } catch (e) { if (seq === X.seq) status("AI suggestion: " + e.message); }
    }, 900);
  }
  function showGhost(E, offset, text) {
    const p = E.pos(offset);
    const lineText = E.ta.value.slice(E.ta.value.lastIndexOf("\n", offset - 1) + 1, offset);
    const node = el("div", { class: "ai-ghost", style: `top:${(p.line - 1) * E.lineH + 4}px` },
      el("span", { class: "pad", text: lineText }), el("span", { class: "g", text }));
    E.layer.append(node);
    X.ghost = { node, offset, text, E };
    $("#st-ai").classList.remove("hidden");
  }
  // The cursor moved (a click, or a selection change): drop a suggestion that no longer fits.
  function moved(E) {
    const at = E.ta.selectionStart;
    if (E.ta.selectionStart !== E.ta.selectionEnd || (X.ghost ? at !== X.ghost.offset : X.pendingAt != null && at !== X.pendingAt)) hideGhost();
  }
  function acceptGhost() {
    const g = X.ghost; if (!g) return false;
    const ta = g.E.ta;
    if (ta.selectionStart !== g.offset) { hideGhost(); return false; }
    hideGhost();
    ta.focus(); ta.setRangeText(g.text, g.offset, g.offset, "end");
    X.seq++; ta.dispatchEvent(new Event("input")); hideGhost();
    return true;
  }
  function key(e, E) {
    if ((e.ctrlKey || e.metaKey) && (e.key === "k" || e.key === "K")) { e.preventDefault(); openAsk(); return true; }
    if (!X.ghost) return false;
    if (e.key === "Tab" && !e.shiftKey) { e.preventDefault(); return acceptGhost(); }
    if (e.key === "Escape") { hideGhost(); return true; }
    if (!["Shift", "Control", "Alt", "Meta"].includes(e.key)) hideGhost();
    return false;
  }

  // ---- Preview -----------------------------------------------------------------------------
  const P = { st: null };
  function guessMode() {
    const t = cur(); const text = t && editor && editor.tab === t ? editor.ta.value : (t && t.content) || "";
    return /\bapi\s+function\b/.test(text) ? "api" : "app";
  }
  function openPreview() {
    if (window.AGENT) AGENT.showRight("preview");
    if (isMobile()) { showView("right"); AGENT.showRight("preview"); }
    if (!P.st || !P.st.running) $("#pv-mode").value = guessMode();
  }
  async function startPreview() {
    const tab = cur();
    if (!tab || tab.kind !== "file" || !tab.path.endsWith(".pulse")) return status("Open a .pulse file to preview it");
    if ((editor && editor.tab === tab ? editor.ta.value : tab.content) !== tab.saved) await saveTab(tab);
    const mode = $("#pv-mode").value;
    $("#pv-start").disabled = true; $("#pv-info").textContent = `Starting ${tab.path}...`;
    try { showPreview(await api("preview/start", { path: tab.path, mode })); }
    catch (e) { $("#pv-info").textContent = e.message; $("#pv-info").classList.add("bad"); }
    finally { $("#pv-start").disabled = false; }
  }
  async function stopPreview() {
    try { await api("preview/stop", {}); } catch (e) { /* already stopped */ }
    showPreview({ running: false });
  }
  function showPreview(st) {
    P.st = st;
    const on = !!st.running;
    $("#pv-info").classList.remove("bad");
    $("#pv-stop").disabled = !on; $("#pv-open").disabled = !on; $("#pv-reload").disabled = !on || st.mode !== "app";
    $("#pv-start").innerHTML = on ? "&#8635; Restart" : "&#9654; Preview";
    $("#pv-frame").classList.toggle("hidden", !on || st.mode !== "app");
    $("#pv-api").classList.toggle("hidden", !on || st.mode !== "api");
    if (!on) { $("#pv-frame").src = "about:blank"; $("#pv-info").textContent = "Stopped."; return; }
    $("#pv-info").textContent = `${st.path} is running at ${st.url} (this device only). Edit, save and press Restart to see changes.`;
    if (st.mode === "app") $("#pv-frame").src = st.url;
    else renderApi();
  }
  async function renderApi() {
    const box = $("#pv-api"); box.innerHTML = "";
    let fns = [];
    try { fns = (await api("preview/list", {})).functions || []; } catch (e) { box.append(el("p", { class: "bad", text: e.message })); return; }
    if (!fns.length) { box.append(el("p", { class: "muted", text: "This file has no api functions. Mark a function `api` to offer it here, or preview it as a web page." })); return; }
    for (const f of fns) {
      const inputs = {};
      const card = el("div", { class: "pv-fn" }, el("div", { class: "pv-sig" }, el("b", { text: `POST ${f.url}` }), el("span", { class: "muted", text: ` → ${f.returns}` }),
        f.roles && f.roles.length ? el("span", { class: "phi", text: ` for ${f.roles.join(", ")}` }) : null));
      for (const [name, type] of Object.entries(f.params || {})) {
        inputs[name] = el("input", { placeholder: type, spellcheck: "false", autocomplete: "off", autocapitalize: "off" });
        card.append(el("label", {}, `${name} `, inputs[name]));
      }
      let user, pin;
      if (f.roles && f.roles.length) {
        user = el("input", { placeholder: "staff name" }); pin = el("input", { placeholder: "PIN", type: "password" });
        card.append(el("div", { class: "row" }, user, pin));
      }
      const res = el("pre", { class: "pv-reply hidden" });
      const btn = el("button", { class: "primary mini", text: "Call" });
      btn.addEventListener("click", async () => {
        const args = {};
        for (const [k, i] of Object.entries(inputs)) {
          const v = i.value.trim(); if (v === "") continue;
          args[k] = /^-?\d+(\.\d+)?$/.test(v) ? Number(v) : v === "true" ? true : v === "false" ? false : v;
        }
        btn.disabled = true;
        try {
          const r = await api("preview/call", { function: f.name, args, user: user ? user.value : "", pin: pin ? pin.value : "" });
          res.textContent = `HTTP ${r.status}\n` + (typeof r.reply === "string" ? r.reply : JSON.stringify(r.reply, null, 1));
          res.className = "pv-reply " + (r.status < 300 && r.reply && r.reply.ok !== false ? "good" : "bad");
        } catch (e) { res.textContent = e.message; res.className = "pv-reply bad"; }
        finally { btn.disabled = false; }
      });
      card.append(btn, res);
      box.append(card);
    }
  }

  // ---- wiring --------------------------------------------------------------------------------
  $("#btn-ai").addEventListener("click", openAsk);
  $("#btn-preview").addEventListener("click", () => { openPreview(); if (!P.st || !P.st.running) startPreview(); });
  $("#st-ai").addEventListener("click", () => acceptGhost());
  $("#pv-start").addEventListener("click", startPreview);
  $("#pv-stop").addEventListener("click", stopPreview);
  $("#pv-open").addEventListener("click", () => P.st && P.st.url && window.open(P.st.url, "_blank", "noopener"));
  $("#pv-reload").addEventListener("click", () => { if (P.st && P.st.mode === "app") $("#pv-frame").src = P.st.url; });
  $$("#right .rtabs button").forEach(b => b.addEventListener("click", () => {
    if (b.dataset.right === "preview" && (!P.st || !P.st.running)) $("#pv-mode").value = guessMode();
  }));
  api("preview/status", {}).then(st => { if (st.running) showPreview(st); }).catch(() => {});
  window.AI = { key, typed, moved, openAsk };
})();
