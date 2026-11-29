// The pulse serve explorer: a form for every api function, calling it as any program would.
"use strict";
(() => {
  const $ = (s, r = document) => r.querySelector(s);
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const value = v => {
    if (/^[\[{]/.test(v)) { try { return JSON.parse(v); } catch (e) { return v; } }
    return /^-?\d+(\.\d+)?$/.test(v) ? Number(v) : v === "true" ? true : v === "false" ? false : v;
  };
  // a record (or a wrapper such as Deidentified<Child>) is sent as a JSON object
  const isRecord = t => /^[A-Z]/.test(t) && !/^(String|Text)$/.test(t);

  async function load() {
    const box = $("#functions");
    let fns = [];
    try { fns = (await (await fetch("/api", { headers: { Accept: "application/json" } })).json()).pulse_api || []; }
    catch (e) { box.append(el("div", "alert alert-danger", "Could not read GET /api: " + e.message)); return; }
    $("#count").textContent = fns.length === 1 ? "1 function" : `${fns.length} functions`;
    if (!fns.length) { box.append(el("div", "alert alert-info", "This program has no api functions. Mark a top-level function api to offer it here.")); return; }
    const needsRoles = fns.some(f => f.roles && f.roles.length);
    $("#signin").classList.toggle("d-none", !needsRoles);
    for (const f of fns) box.append(card(f));
  }

  function card(f) {
    const c = el("div", "card shadow-sm border-0 mb-3");
    const h = el("div", "card-header bg-body d-flex flex-wrap align-items-center gap-2");
    h.append(el("span", "badge text-bg-success", "POST"), el("code", "fw-semibold", f.url), el("span", "text-body-secondary small", "returns " + f.returns));
    if (f.roles && f.roles.length) h.append(el("span", "badge text-bg-warning ms-auto", "for " + f.roles.join(", ")));
    const body = el("div", "card-body");
    const form = el("form");
    const inputs = {};
    for (const [name, type] of Object.entries(f.params || {})) {
      const id = `p_${f.name}_${name}`;
      const g = el("div", "mb-3");
      const lab = el("label", "form-label fw-semibold", name); lab.htmlFor = id;
      const inp = el(isRecord(type) ? "textarea" : "input", "form-control" + (isRecord(type) ? " font-monospace" : ""));
      inp.id = id; inp.placeholder = `e.g. ${example(type)}`; inp.autocomplete = "off";
      if (isRecord(type)) inp.rows = 3;
      const grp = el("div", "input-group"); grp.append(inp, el("span", "input-group-text", type));
      g.append(lab, grp); form.append(g); inputs[name] = inp;
    }
    const btn = el("button", "btn btn-primary", "Call " + f.name); btn.type = "submit";
    const out = el("pre", "api-reply border rounded p-2 mt-3 mb-0 d-none");
    form.append(btn, out);
    form.addEventListener("submit", async ev => {
      ev.preventDefault();
      const args = {};
      for (const [k, i] of Object.entries(inputs)) if (i.value.trim() !== "") args[k] = value(i.value.trim());
      const headers = { "Content-Type": "application/json" };
      const user = $("#user").value.trim(), pin = $("#pin").value;
      if (user) { headers["X-Pulse-User"] = user; headers["X-Pulse-Pin"] = pin; }
      btn.disabled = true;
      try {
        const r = await fetch("/api/" + encodeURIComponent(f.name), { method: "POST", headers, body: JSON.stringify(args) });
        const j = await r.json().catch(() => null);
        out.textContent = `HTTP ${r.status}\n` + (j ? JSON.stringify(j, null, 1) : "");
        out.className = "api-reply border rounded p-2 mt-3 mb-0 " + (r.ok && j && j.ok ? "border-success bg-success-subtle" : "border-danger bg-danger-subtle");
      } catch (e) { out.textContent = e.message; out.className = "api-reply border rounded p-2 mt-3 mb-0 border-danger"; }
      finally { btn.disabled = false; }
    });
    body.append(form); c.append(h, body);
    return c;
  }
  function example(type) {
    if (/^(int|float|number)$/.test(type)) return "12";
    if (type === "bool") return "true";
    if (/^(String|Text)$/.test(type)) return "some text";
    if (isRecord(type)) return '{"field": value, ...} as JSON';
    return "16 " + type;
  }
  load();
})();
