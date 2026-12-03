// Argon in the browser: runs the real Pulse (Python) with Pyodide in a background worker
// (worker.js), so the editor's API calls are answered here instead of by a server, and the page
// never freezes. Files are kept in this browser (IndexedDB).
//
// Keys for the model services (Ask AI, the coding agent) are typed into this browser by the user.
// They are kept for this tab only (sessionStorage), or on this device if the user ticks
// "Remember" (localStorage). They go to the worker, and from there only to the model service.
"use strict";
window.PulseWeb = (() => {
  const overlay = document.createElement("div");
  overlay.id = "web-loading";
  overlay.innerHTML = '<div class="web-box"><div class="web-logo"></div><h1>Argon</h1>' +
    '<p id="web-step">Loading Pulse into your browser…</p><p class="web-small">The first time takes a little ' +
    "while (about 15 MB); after that it opens straight away, even offline.</p></div>";
  const step = text => { const e = overlay.querySelector("#web-step"); if (e) e.textContent = text; };
  const show = () => document.body ? document.body.append(overlay) : document.addEventListener("DOMContentLoaded", show);
  show();

  const worker = new Worker("worker.js");
  const waiting = new Map();
  let seq = 0, started, failed;
  const ready = new Promise((ok, bad) => { started = ok; failed = bad; });
  worker.onmessage = e => {
    const m = e.data;
    if (m.type === "step") step(m.text);
    else if (m.type === "ready") started();
    else if (m.type === "failed") failed(new Error(m.text));
    else if (m.type === "reply") { const w = waiting.get(m.id); waiting.delete(m.id); if (w) w(JSON.parse(m.text)); }
  };
  worker.onerror = e => failed(new Error(e.message || "the worker could not start"));

  function raw(method, path, query, body) {
    return new Promise(res => { const id = ++seq; waiting.set(id, res); worker.postMessage({ type: "call", id, method, path, query, body }); });
  }
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const POLLS = new Set(["term/read", "agent/poll", "debug/poll"]);   // asked again and again by the page

  async function call(route, body) {
    await booted;
    const method = body === undefined ? "GET" : "POST";
    let path = route, query = {};
    const q = route.indexOf("?");
    if (q >= 0) { path = route.slice(0, q); query = Object.fromEntries(new URLSearchParams(route.slice(q + 1))); }
    const r = await raw(method, path, query, body || {});
    if (r.status >= 400) throw new Error(r.data.error || ("HTTP " + r.status));
    const d = r.data;           // nothing new yet: wait a little before the page asks again
    if (POLLS.has(path) && !(d.events && d.events.length) && !d.data && !d.closed) await sleep(300);
    return d;
  }

  // ---- keys for the model services ----------------------------------------------------------
  const KP = "argon.key.";
  const stores = () => [sessionStorage, localStorage];
  function storedKeys() {
    const out = {};
    for (const st of stores()) {
      try { for (let i = 0; i < st.length; i++) { const k = st.key(i); if (k.startsWith(KP)) out[k.slice(KP.length)] = st.getItem(k); } }
      catch (e) { /* storage is off */ }
    }
    return out;
  }
  async function setKey(env, value, remember) {
    for (const st of stores()) { try { st.removeItem(KP + env); } catch (e) { /* storage is off */ } }
    if (value) { try { (remember ? localStorage : sessionStorage).setItem(KP + env, value); } catch (e) { /* kept in memory only */ } }
    return call("web/keys", { env, value: value || "" });
  }
  const remembered = env => { try { return localStorage.getItem(KP + env) !== null; } catch (e) { return false; } };
  const hostOf = p => ({ claude: "api.anthropic.com", openai: "api.openai.com", gemini: "generativelanguage.googleapis.com",
    openrouter: "openrouter.ai", groq: "api.groq.com", deepseek: "api.deepseek.com", mistral: "api.mistral.ai",
    together: "api.together.xyz" })[p.id] || "the address you give";

  // The dialog to type a key. p is one entry of agent/providers.
  function keyDialog(p, done) {
    showModal("Key for " + p.label, "");
    const body = document.querySelector("#modal-body"); body.innerHTML = "";
    const key = el("input", { type: "password", id: "web-key", placeholder: p.key_env ? "paste your " + p.key_env : "",
      autocomplete: "off", spellcheck: "false", autocapitalize: "off" });
    const base = el("input", { id: "web-base", placeholder: "https://example.com/v1", spellcheck: "false", autocapitalize: "off" });
    const keep = el("input", { type: "checkbox", id: "web-remember" }); keep.checked = remembered(p.key_env);
    const save = el("button", { class: "primary", text: "Save" });
    const forget = el("button", { text: "Forget the key" });
    const msg = el("p", { class: "muted" });
    body.append(
      el("p", {}, "Your key stays in this browser. Argon sends it only to " + hostOf(p) +
        " when you use the AI. It is never sent to Pulse, GitHub or anyone else, and never shown here again."),
      p.key_env ? el("label", {}, p.key_env + " ", key) : el("span"),
      p.needs_base ? el("label", {}, "Service address (PULSE_AGENT_BASE_URL) ", base) : el("span"),
      el("label", { class: "check" }, keep, " Remember on this device (otherwise it is forgotten when you close this tab)"),
      el("div", { class: "row" }, save, forget, el("span", { class: "spacer" })), msg,
      el("p", { class: "hint", text: "Each model call is billed to your account by the service. Argon shows what each call cost." }));
    save.addEventListener("click", async () => {
      try {
        if (p.needs_base && base.value.trim()) await setKey("PULSE_AGENT_BASE_URL", base.value.trim(), true);
        if (p.key_env && key.value.trim()) await setKey(p.key_env, key.value.trim(), keep.checked);
        key.value = "";
        document.querySelector("#modal").classList.add("hidden");
        if (done) done();
      } catch (e) { msg.textContent = e.message; }
    });
    forget.addEventListener("click", async () => {
      if (p.key_env) await setKey(p.key_env, "", false);
      document.querySelector("#modal").classList.add("hidden");
      if (done) done();
    });
    setTimeout(() => key.focus(), 0);
  }

  const booted = ready.then(async () => {           // the keys this browser keeps, before the first call
    for (const [env, value] of Object.entries(storedKeys())) await raw("POST", "web/keys", {}, { env, value });
    overlay.remove();
    window.PulseWeb.loaded = true;
  });
  booted.catch(e => step("Argon could not start in this browser: " + (e && e.message ? e.message : e)));

  if ("serviceWorker" in navigator && location.protocol === "https:") {
    navigator.serviceWorker.register("sw.js").catch(() => {});   // works offline and can be installed
  }
  return { call, ready: booted, keyDialog, setKey, loaded: false };
})();
