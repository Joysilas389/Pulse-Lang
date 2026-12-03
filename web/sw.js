// Keeps Argon's files in the browser so it opens offline and can be installed as an app.
// The build replaces BUILD with a new value each time, so an update replaces the old copy.
const CACHE = "argon-BUILD";

self.addEventListener("install", e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(["./", "index.html", "shim.js", "worker.js", "web.css", "argon.css",
    "argon.js", "ide.js", "agent.js", "ai.js", "friend.js", "manifest.json", "pulse-bundle.zip", "icon-192.png", "icon-512.png",
    "pyodide/pyodide.js", "pyodide/pyodide.mjs", "pyodide/pyodide.asm.js", "pyodide/pyodide.asm.wasm", "pyodide/python_stdlib.zip",
    "pyodide/pyodide-lock.json"])).then(() => self.skipWaiting()));
});

self.addEventListener("activate", e => {
  e.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(k => k !== CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});

self.addEventListener("fetch", e => {
  if (e.request.method !== "GET" || new URL(e.request.url).origin !== location.origin) return;
  e.respondWith(caches.match(e.request).then(hit => hit || fetch(e.request).then(res => {
    if (res.ok) { const copy = res.clone(); caches.open(CACHE).then(c => c.put(e.request, copy)); }
    return res;
  })));
});
