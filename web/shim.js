// Argon in the browser: runs the real Pulse (Python) inside this page with Pyodide, so the editor's
// API calls are answered here instead of by a server. Files are kept in this browser (IndexedDB).
"use strict";
window.PulseWeb = (() => {
  const ROOT = "/home/pyodide/Pulse Projects";
  const overlay = document.createElement("div");
  overlay.id = "web-loading";
  overlay.innerHTML = '<div class="web-box"><div class="web-logo"></div><h1>Argon</h1>' +
    '<p id="web-step">Loading Pulse into your browser…</p><p class="web-small">The first time takes a little ' +
    "while (about 15 MB); after that it opens straight away, even offline.</p></div>";
  const step = text => { const e = overlay.querySelector("#web-step"); if (e) e.textContent = text; };
  const show = () => document.body ? document.body.append(overlay) : document.addEventListener("DOMContentLoaded", show);
  show();

  const sync = (populate) => new Promise((ok, bad) => PY.FS.syncfs(populate, e => e ? bad(e) : ok()));
  let PY = null, WA = null, saving = null;

  const ready = (async () => {
    const { loadPyodide } = await import("./pyodide/pyodide.mjs");
    PY = await loadPyodide({ indexURL: new URL("pyodide/", location.href).href });
    step("Opening your files…");
    PY.FS.mkdirTree(ROOT);
    PY.FS.mount(PY.FS.filesystems.IDBFS, {}, ROOT);
    await sync(true);
    step("Starting Pulse…");
    const zip = await (await fetch("pulse-bundle.zip")).arrayBuffer();
    PY.unpackArchive(zip, "zip", { extractDir: "/lib/pulse-lang" });
    PY.runPython([
      "import os, sys",
      "sys.path.insert(0, '/lib/pulse-lang')",
      "os.environ['PULSE_REGISTRY'] = '/lib/pulse-lang/registry'",
      "os.environ['HOME'] = '/home/pyodide'",
    ].join("\n"));
    WA = PY.pyimport("pulse.argon.webapp");
    WA.start(ROOT);
    await sync(false);
    overlay.remove();
    window.PulseWeb.loaded = true;
  })().catch(e => {
    step("Argon could not start in this browser: " + (e && e.message ? e.message : e));
    throw e;
  });

  function save() {                       // write files to the browser's storage, soon after a change
    clearTimeout(saving);
    saving = setTimeout(() => sync(false).catch(() => {}), 300);
  }

  async function call(route, body) {
    await ready;
    const method = body === undefined ? "GET" : "POST";
    let path = route, query = {};
    const q = route.indexOf("?");
    if (q >= 0) { path = route.slice(0, q); query = Object.fromEntries(new URLSearchParams(route.slice(q + 1))); }
    const r = JSON.parse(WA.handle(method, path, JSON.stringify(query), JSON.stringify(body || {})));
    if (method === "POST") save();
    if (r.status >= 400) throw new Error(r.data.error || ("HTTP " + r.status));
    return r.data;
  }

  if ("serviceWorker" in navigator && location.protocol === "https:") {
    navigator.serviceWorker.register("sw.js").catch(() => {});   // works offline and can be installed
  }
  return { call, ready, loaded: false };
})();
