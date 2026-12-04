// ePart: the page. It talks only to the Pulse api functions in epart.pulse (POST /api/<name>);
// every value is checked by Pulse, units included, and every decision about the labour is made
// there. This file shows the ward, the partograph and the assistant, and replays sample labours.
"use strict";

(() => {
  const $ = (s) => document.querySelector(s);
  const v = (q) => (q && typeof q === "object" && "value" in q ? q.value : q);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const S = { user: "", pin: "", current: null, data: null, calls: [], seen: null, sim: null, busy: false, delay: 900 };
  const realClock = () => Math.floor(Date.now() / 60000);
  const clock = () => (S.sim !== null ? S.sim : realClock());
  const LEVEL_WORD = { danger: "Danger", alert: "Alert", watch: "Watch", normal: "Normal" };

  // ---- talking to Pulse --------------------------------------------------------------------
  async function api(fn, args) {
    const res = await fetch("/api/" + fn, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Pulse-User": S.user, "X-Pulse-Pin": S.pin },
      body: JSON.stringify(args || {}),
    });
    let body;
    try { body = await res.json(); } catch (e) { throw new Error("the Pulse server did not answer"); }
    if (!body.ok) {
      const err = new Error(body.message + (body.hint ? " (" + body.hint + ")" : ""));
      err.kind = body.error; err.status = res.status;
      throw err;
    }
    return body.result;
  }

  function hm(m) {
    m = Math.round(m);
    const sign = m < 0 ? "-" : "";
    m = Math.abs(m);
    const h = Math.floor(m / 60), r = m % 60;
    return sign + (h ? h + " h" + (r ? " " + r + " min" : "") : r + " min");
  }
  const clockAt = (labour, at) => Partograph.clockText(v(labour.admitted_at) + at);
  function toLocalInput(epochMin) {
    const d = new Date(epochMin * 60000);
    const p = (n) => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
  }
  const fromLocalInput = (s) => Math.floor(new Date(s).getTime() / 60000);

  // ---- signing in ----------------------------------------------------------------------------
  const signin = new bootstrap.Modal($("#signin-modal"));
  $("#signin-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    S.user = $("#si-name").value.trim();
    S.pin = $("#si-pin").value;
    try {
      await api("board", { clock: clock() });
      sessionStorage.setItem("epart", JSON.stringify({ user: S.user, pin: S.pin }));
      $("#si-error").classList.add("d-none");
      signin.hide();
      started();
    } catch (err) {
      $("#si-error").textContent = err.status === 401 ? "Name or PIN not recognised." : err.message;
      $("#si-error").classList.remove("d-none");
    }
  });
  $("#btn-signout").addEventListener("click", () => {
    sessionStorage.removeItem("epart");
    location.reload();
  });

  function started() {
    $("#who").textContent = "Signed in as " + S.user;
    $("#btn-signout").classList.remove("d-none");
    refresh(true);
  }

  // ---- the ward ------------------------------------------------------------------------------
  async function refreshBoard() {
    const rows = await api("board", { clock: clock() });
    const order = { danger: 0, alert: 1, watch: 2, normal: 3 };
    rows.sort((a, b) => (a.state !== "in_labour") - (b.state !== "in_labour") || order[a.level] - order[b.level] || a.bed.localeCompare(b.bed));
    const board = $("#board");
    if (!rows.length) {
      board.innerHTML = '<div class="list-group-item text-body-secondary small py-4 text-center">No women in labour yet. Admit one, or replay a sample.</div>';
      return;
    }
    board.innerHTML = rows.map((r) => `
      <button type="button" class="list-group-item list-group-item-action ep-bed lv-${r.level}${r.id === S.current ? " ep-active" : ""}" data-id="${esc(r.id)}">
        <div class="d-flex align-items-center gap-2">
          <span class="ep-dot bg-lv-${r.level}"></span>
          <span class="fw-semibold text-truncate flex-grow-1 ep-min0">${esc(r.bed)}</span>
          ${r.open_calls ? `<span class="badge rounded-pill text-bg-danger ms-auto flex-shrink-0">${r.open_calls} call${r.open_calls > 1 ? "s" : ""}</span>` : ""}
        </div>
        <div class="text-truncate">${esc(r.name)}</div>
        <div class="small text-body-secondary">G${r.gravida}P${r.para} &middot; ${r.state === "in_labour" ? esc(r.phase) + (v(r.dilatation) ? " &middot; " + v(r.dilatation) + " cm" : "") : esc(r.state)}</div>
        ${r.state === "in_labour" && r.level !== "normal" ? `<div class="small mt-1 ep-clamp">${esc(r.summary)}</div>` : ""}
      </button>`).join("");
    board.querySelectorAll(".ep-bed").forEach((b) => b.addEventListener("click", () => select(b.dataset.id, "all")));
  }

  // ---- one woman's partograph ------------------------------------------------------------------
  async function select(id, animate, upto) {
    S.current = id;
    const data = await api("chart", { labour: id, clock: upto !== undefined ? upto : clock() });
    if (upto !== undefined) data.obs = data.obs.filter((o) => v(o.at) <= upto - v(data.labour.admitted_at));
    S.data = data;
    const l = data.labour, r = data.report;
    $("#woman-title").innerHTML = `${esc(l.bed)}: ${esc(l.name)} <span class="text-body-secondary fw-normal small">${esc(l.hospital_number)}</span>`;
    const rom = data.obs.find((o) => o.liquor !== "not_noted" && o.liquor !== "intact");
    $("#woman-detail").textContent = `${l.age} years, G${l.gravida}P${l.para}, ${v(l.gestation)} weeks; admitted ${clockAt(l, 0)}`
      + (rom ? `; membranes ruptured ${clockAt(l, v(rom.at))}` : "") + (l.risks.length ? `; risks: ${l.risks.join(", ")}` : "")
      + (l.state !== "in_labour" ? ` (${l.state})` : "");
    // offer only the moves the Labour machine allows from her state
    const inLabour = l.state === "in_labour";
    document.querySelectorAll("[data-event]").forEach((b) => b.closest("li").classList.toggle("d-none", (b.dataset.event === "reopen") === inLabour));
    const badge = $("#phase-badge");
    badge.className = "badge rounded-pill bg-lv-" + r.level;
    badge.textContent = r.phase;
    ["#btn-record", "#btn-replay", "#btn-more"].forEach((s) => ($(s).disabled = S.sim !== null));
    const drawn = Partograph.render($("#partograph"), data, { clock: upto !== undefined ? upto : clock(), animate });
    const wrap = $("#chart-wrap");
    const scale = wrap.scrollWidth / drawn.width;
    const nowAt = drawn.scrollTo * scale;
    if (nowAt < wrap.scrollLeft + wrap.clientWidth * 0.2 || nowAt > wrap.scrollLeft + wrap.clientWidth * 0.95) {
      wrap.scrollLeft = nowAt > wrap.clientWidth * 0.9 ? Math.max(0, nowAt - wrap.clientWidth * 0.8) : 0;   // keep "now" in view
    }
    assistant(data);
    document.querySelectorAll(".ep-bed").forEach((b) => b.classList.toggle("ep-active", b.dataset.id === id));
  }

  function assistant(data) {
    const r = data.report, l = data.labour;
    const lag = r.lag_hours;
    const where = !r.active ? "" : lag <= 0.05 ? "on or left of the alert line" : lag >= 4 ? `${lag.toFixed(1)} h right of the alert line: at or past the action line`
      : `${lag.toFixed(1)} h right of the alert line`;
    const bad = r.findings.filter((f) => f.level !== "normal");
    const good = r.findings.filter((f) => f.level === "normal");
    const myCalls = data.calls.filter((c) => c.open);
    const card = (f) => `
      <div class="ep-finding lv-${f.level}">
        <div class="d-flex gap-2 align-items-start">
          <span class="badge bg-lv-${f.level}">${LEVEL_WORD[f.level]}</span>
          <span class="fw-semibold small flex-grow-1">${esc(f.title)}</span>
        </div>
        <dl>
          <dt>Seen</dt><dd>${esc(f.seen)}</dd>
          <dt>Expected</dt><dd>${esc(f.expected)}</dd>
          ${f.deviation !== "none" ? `<dt>Deviation</dt><dd>${esc(f.deviation)}</dd>` : ""}
          <dt>Since</dt><dd>${clockAt(l, v(f.since))}</dd>
        </dl>
        <div class="advice"><b>${esc(f.who)}:</b> ${esc(f.advice)}</div>
      </div>`;
    $("#assistant").innerHTML = `
      <div class="ep-banner lv-${r.level}">
        <div class="fw-semibold">${LEVEL_WORD[r.level]}${r.level === "danger" ? ": call the obstetrician" : ""}</div>
        <div class="small">${esc(r.summary)}</div>
      </div>
      <div class="row g-2 small mt-1 text-center">
        <div class="col-4"><div class="text-body-secondary">Phase</div><div class="fw-semibold">${esc(r.phase)}</div></div>
        <div class="col-4"><div class="text-body-secondary">Cervix</div><div class="fw-semibold">${v(r.dilatation)} cm</div></div>
        <div class="col-4"><div class="text-body-secondary">Rate</div><div class="fw-semibold">${data.obs.filter((o) => o.exam && v(o.dilatation) >= 4).length >= 2 ? v(r.rate) + " cm/h" : "&ndash;"}</div></div>
      </div>
      ${where ? `<div class="small text-center text-body-secondary mt-1">${where}</div>` : ""}
      ${myCalls.length ? `<div class="alert alert-danger py-2 px-2 small mt-2 mb-0"><b>Obstetrician called:</b> ${myCalls.map((c) => esc(c.title)).join("; ")}</div>` : ""}
      ${bad.map(card).join("")}
      <div class="mt-3 small fw-semibold">Due next</div>
      <ul class="small ep-due mb-1 ps-3">
        ${r.due.map((d) => `<li class="${d.overdue ? "overdue" : ""}">${esc(d.what)}: ${clockAt(l, v(d.at))}${d.overdue ? " (overdue)" : ""}</li>`).join("")}
      </ul>
      ${r.active && v(r.dilatation) < 10 ? `<div class="small text-body-secondary">Next examination ${clockAt(l, v(r.next_exam))}: the alert line expects ${v(r.expected_dilatation)} cm by then.</div>` : ""}
      ${good.length ? `<details class="mt-2"><summary class="small fw-semibold">What looks normal (${good.length})</summary>${good.map(card).join("")}</details>` : ""}`;
  }

  // ---- calls for the obstetrician ------------------------------------------------------------------
  async function refreshCalls(quiet) {
    const calls = await api("calls", { clock: clock() });
    const count = $("#calls-count");
    count.textContent = calls.length;
    count.classList.toggle("d-none", !calls.length);
    const fresh = S.seen ? calls.filter((c) => !S.seen.has(c.ref)) : [];
    S.seen = new Set(calls.map((c) => c.ref));
    if (!quiet) fresh.forEach(toast);
    S.calls = calls;
    $("#calls-body").innerHTML = calls.length ? calls.map((c) => `
      <div class="card border-danger mb-2"><div class="card-body p-2">
        <div class="d-flex"><b class="me-2">${esc(c.bed)}</b><span class="small text-body-secondary ms-auto">${Partograph.clockText(v(c.raised_at))}</span></div>
        <div class="fw-semibold text-danger small">${esc(c.title)}</div>
        <div class="small mt-1">${esc(c.advice)}</div>
        <div class="input-group input-group-sm mt-2">
          <input class="form-control" placeholder="What you did (optional)" data-note="${esc(c.ref)}">
          <button class="btn btn-outline-danger" type="button" data-ack="${esc(c.ref)}">Acknowledge</button>
        </div>
        <div class="small text-danger mt-1 d-none" data-err="${esc(c.ref)}"></div>
      </div></div>`).join("") : '<div class="text-body-secondary small">No open calls.</div>';
    $("#calls-body").querySelectorAll("[data-ack]").forEach((b) => b.addEventListener("click", async () => {
      const ref = b.dataset.ack;
      const note = $(`[data-note="${CSS.escape(ref)}"]`).value;
      try {
        await api("acknowledge", { call: ref, note });
        await refresh(false);
      } catch (err) {
        const box = $(`[data-err="${CSS.escape(ref)}"]`);
        box.textContent = err.status === 403 ? "Only an obstetrician can acknowledge a call. " + err.message : err.message;
        box.classList.remove("d-none");
      }
    }));
  }

  function toast(c) {
    const t = document.createElement("div");
    t.className = "toast ep-danger";
    t.setAttribute("role", "alert");
    t.innerHTML = `<div class="toast-header"><span class="ep-dot bg-lv-danger me-2"></span><strong class="me-auto">Obstetrician called: ${esc(c.bed)}</strong>
      <button type="button" class="btn-close" data-bs-dismiss="toast" aria-label="Close"></button></div>
      <div class="toast-body small"><b>${esc(c.title)}</b><br>${esc(c.advice)}</div>`;
    $("#toasts").appendChild(t);
    new bootstrap.Toast(t, { delay: 9000 }).show();
    beep();
  }

  function beep() {
    try {
      const ctx = beep.ctx || (beep.ctx = new (window.AudioContext || window.webkitAudioContext)());
      [0, 0.25].forEach((delay) => {
        const o = ctx.createOscillator(), gn = ctx.createGain();
        o.frequency.value = 880; gn.gain.value = 0.06;
        o.connect(gn).connect(ctx.destination);
        o.start(ctx.currentTime + delay); o.stop(ctx.currentTime + delay + 0.15);
      });
    } catch (e) { /* no sound on this device */ }
  }

  // ---- recording an assessment -------------------------------------------------------------------
  const recordModal = new bootstrap.Modal($("#record-modal"));
  document.querySelectorAll("[data-toggle]").forEach((box) => box.addEventListener("change", syncParts));
  function syncParts() {
    document.querySelectorAll("[data-toggle]").forEach((box) => {
      const name = box.dataset.toggle;
      const fields = document.querySelector(`[data-fields="${name}"]`) || box.closest(".ep-part").querySelector(".ep-fields");
      fields.classList.toggle("off", !box.checked);
    });
  }
  $("#btn-record").addEventListener("click", () => {
    const d = S.data;
    if (!d) return;
    const now = clock();
    $("#rc-time").value = toLocalInput(now);
    const rel = now - v(d.labour.admitted_at);
    const dueSoon = (what) => { const x = d.report.due.find((q) => q.what === what); return !x || v(x.at) <= rel + 10; };
    $("#pt-fetal").checked = true;
    $("#pt-ctx").checked = true;
    $("#pt-pulse").checked = true;
    $("#pt-exam").checked = dueSoon("vaginal examination");
    $("#pt-bp").checked = dueSoon("blood pressure");
    $("#pt-urine").checked = dueSoon("blood pressure");
    const last = (pred) => [...d.obs].reverse().find(pred);
    const lf = last((o) => o.fetal), le = last((o) => o.exam), lc = last((o) => o.contractions), lp = last((o) => o.pulse_taken);
    const lb = last((o) => o.bp), lo = last((o) => v(o.oxytocin) > 0);
    $("#pt-oxy").checked = !!lo;
    $("#rc-fhr").value = lf ? v(lf.fhr) : 140;
    $("#rc-liquor").value = (last((o) => o.liquor !== "not_noted") || {}).liquor || "intact";
    $("#rc-dil").value = le ? v(le.dilatation) : 4;
    $("#rc-descent").value = le ? le.descent : 5;
    $("#rc-moulding").value = le ? le.moulding : 0;
    $("#rc-per10").value = lc ? lc.per10 : 3;
    $("#rc-dur").value = lc ? v(lc.duration) : 40;
    $("#rc-oxy").value = lo ? v(lo.oxytocin) : 0;
    $("#rc-drops").value = lo ? v(lo.drops) : 0;
    $("#rc-drugs").value = "";
    $("#rc-pulse").value = lp ? v(lp.pulse) : 84;
    $("#rc-sys").value = lb ? v(lb.systolic) : 120;
    $("#rc-dia").value = lb ? v(lb.diastolic) : 80;
    $("#rc-temp").value = (last((o) => o.temp_taken) && v(last((o) => o.temp_taken).temp)) || 37;
    $("#rc-vol").value = 100;
    $("#rc-protein").value = "-";
    $("#rc-acetone").value = "-";
    $("#rc-due").innerHTML = d.report.due.filter((q) => q.overdue).map((q) => `<span class="text-danger">${esc(q.what)} overdue</span>`).join(", ") || "Nothing overdue.";
    $("#rc-error").classList.add("d-none");
    syncParts();
    recordModal.show();
  });

  $("#record-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const d = S.data;
    const num = (s) => Number($(s).value);
    const snap = { at: fromLocalInput($("#rc-time").value) - v(d.labour.admitted_at) };
    if ($("#pt-fetal").checked) Object.assign(snap, { fetal: true, fhr: num("#rc-fhr"), liquor: $("#rc-liquor").value });
    if ($("#pt-exam").checked) Object.assign(snap, { exam: true, dilatation: num("#rc-dil"), descent: num("#rc-descent"), moulding: num("#rc-moulding") });
    if ($("#pt-ctx").checked) Object.assign(snap, { contractions: true, per10: num("#rc-per10"), duration: num("#rc-dur") });
    if ($("#pt-oxy").checked) Object.assign(snap, { oxytocin: num("#rc-oxy"), drops: num("#rc-drops"), drugs: $("#rc-drugs").value.trim() });
    if ($("#pt-pulse").checked) Object.assign(snap, { pulse_taken: true, pulse: num("#rc-pulse") });
    if ($("#pt-bp").checked) Object.assign(snap, { bp: true, systolic: num("#rc-sys"), diastolic: num("#rc-dia"), temp_taken: true, temp: num("#rc-temp") });
    if ($("#pt-urine").checked) Object.assign(snap, { urine: true, urine_volume: num("#rc-vol"), protein: $("#rc-protein").value, acetone: $("#rc-acetone").value });
    try {
      await api("record", { labour: S.current, snapshot: snap, clock: clock() });
      recordModal.hide();
      await select(S.current, "last");
      await refreshBoard();
      await refreshCalls(false);
    } catch (err) {
      $("#rc-error").textContent = "Pulse refused it: " + err.message;
      $("#rc-error").classList.remove("d-none");
    }
  });

  // ---- admitting -----------------------------------------------------------------------------
  $("#admit-modal").addEventListener("show.bs.modal", () => { $("#ad-time").value = toLocalInput(realClock()); $("#ad-error").classList.add("d-none"); });
  $("#admit-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const labour = {
      name: $("#ad-name").value.trim(), hospital_number: $("#ad-hosp").value.trim(), bed: $("#ad-bed").value.trim(),
      age: Number($("#ad-age").value), gravida: Number($("#ad-g").value), para: Number($("#ad-p").value),
      gestation: Number($("#ad-ga").value), admitted_at: fromLocalInput($("#ad-time").value),
      risks: $("#ad-risks").value.split(",").map((s) => s.trim()).filter(Boolean),
    };
    try {
      const id = await api("admit", { labour });
      bootstrap.Modal.getInstance($("#admit-modal")).hide();
      $("#admit-form").reset();
      await refreshBoard();
      await select(id, "all");
    } catch (err) {
      $("#ad-error").textContent = "Pulse refused it: " + err.message;
      $("#ad-error").classList.remove("d-none");
    }
  });

  document.querySelectorAll("[data-event]").forEach((b) => b.addEventListener("click", async () => {
    try {
      await api("change_state", { labour: S.current, event: b.dataset.event });
    } catch (err) {
      window.alert("Pulse refused it: " + err.message);
    }
    await refresh(false);
  }));

  // ---- replaying: a sample labour recorded live, or this chart drawn again ------------------------
  async function replaySample(name) {
    if (S.busy) return;
    S.busy = true;
    try {
      const labour = await api("sample_labour", { name });
      const obs = await api("sample_assessments", { name });
      const last = Math.max(...obs.map((o) => v(o.at)));
      const start = realClock() - last - 2;
      labour.admitted_at = start;
      labour.bed = labour.bed + " (sample)";
      const id = await api("admit", { labour });
      S.sim = start;
      await refreshBoard();
      await select(id, "all");
      for (const o of obs) {
        S.sim = start + v(o.at) + 1;
        o.labour = id;
        await api("record", { labour: id, snapshot: o, clock: S.sim });
        await select(id, "last");
        await refreshCalls(false);
        await refreshBoard();
        await sleep(S.delay);
      }
    } finally {
      S.sim = null;
      S.busy = false;
      await refresh(false);
    }
  }

  $("#btn-replay").addEventListener("click", async () => {
    if (!S.data || S.busy) return;
    S.busy = true;
    const id = S.current, l = S.data.labour;
    const times = [...new Set(S.data.obs.map((o) => v(o.at)))].sort((a, b) => a - b);
    try {
      S.sim = v(l.admitted_at);
      for (const t of times) {
        S.sim = v(l.admitted_at) + t + 1;
        await select(id, "last", S.sim);
        await sleep(S.delay * 0.7);
      }
    } finally {
      S.sim = null;
      S.busy = false;
      await select(id, "");
    }
  });

  // ---- keeping everything live -------------------------------------------------------------------
  async function refresh(first) {
    try {
      await refreshBoard();
      await refreshCalls(first);
      if (S.current) await select(S.current, first ? "all" : "");
    } catch (err) {
      if (err.status === 401) { signin.show(); return; }
      console.warn(err);
    }
  }

  function tick() {
    $("#clock").textContent = Partograph.clockText(realClock());
  }

  async function boot() {
    tick();
    setInterval(tick, 15000);
    setInterval(() => { if (!S.busy && S.user && !document.querySelector(".modal.show")) refresh(false); }, 30000);
    try {
      const names = await api("sample_list", {});
      const words = { normal: "Normal labour", prolonged: "Prolonged, then obstructed", distress: "Fetal distress with meconium", maternal: "Pre-eclampsia and infection" };
      $("#sample-menu").insertAdjacentHTML("beforeend", names.map((n) => `<li><button class="dropdown-item" type="button" data-sample="${esc(n)}">${esc(words[n] || n)}</button></li>`).join(""));
      document.querySelectorAll("[data-sample]").forEach((b) => b.addEventListener("click", () => replaySample(b.dataset.sample)));
    } catch (err) { console.warn(err); }
    const saved = JSON.parse(sessionStorage.getItem("epart") || "null");
    if (saved) {
      S.user = saved.user; S.pin = saved.pin;
      try { await api("board", { clock: clock() }); started(); return; } catch (err) { /* sign in again */ }
    }
    signin.show();
  }

  window.ePart = { state: S, replaySample, select, refresh };
  boot();
})();
