// Argon in the browser, the background half: Pulse (Python, via Pyodide) runs in this Web Worker,
// so a long check, a test run or a call to a model service never freezes the page. The page
// (shim.js) sends each API call here and gets the answer back.
"use strict";
importScripts("pyodide/pyodide.js");

const ROOT = "/home/pyodide/Pulse Projects";
let PY = null, WA = null, saving = null;
const step = text => postMessage({ type: "step", text });
const sync = populate => new Promise((ok, bad) => PY.FS.syncfs(populate, e => e ? bad(e) : ok()));

// The coding agent waits for the model without blocking: Python starts a request here and is
// called back with (status, text) when it ends; status 0 means it never got an answer.
self.pulseFetch = (url, method, headersJson, body, done) => {
  fetch(url, { method, headers: JSON.parse(headersJson), body: body === null || body === undefined ? undefined : body })
    .then(r => r.text().then(t => ({ status: r.status, t })))
    .then(({ status, t }) => { done(status, t); save(); },
          e => { done(0, "could not reach " + new URL(url).host + " from this browser (" + (e && e.message || e) + ")"); });
};

function save() {                    // write files to the browser's storage, soon after a change
  clearTimeout(saving);
  saving = setTimeout(() => sync(false).catch(() => {}), 300);
}

const ready = (async () => {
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
})();

onmessage = async e => {
  const m = e.data;
  if (m.type !== "call") return;
  try {
    await ready;
    const text = WA.handle(m.method, m.path, JSON.stringify(m.query || {}), JSON.stringify(m.body || {}));
    if (m.method === "POST") save();
    postMessage({ type: "reply", id: m.id, text });
  } catch (err) {
    postMessage({ type: "reply", id: m.id, text: JSON.stringify({ status: 500, data: { error: String(err && err.message || err) } }) });
  }
};
ready.then(() => postMessage({ type: "ready" }), err => postMessage({ type: "failed", text: String(err && err.message || err) }));
