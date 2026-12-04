// ePart: the WHO modified partograph, drawn in SVG with plain JavaScript.
//
// The layout follows the paper chart: fetal heart rate, liquor and moulding at the top; the
// cervicogram (cervix X, descent O, the alert and action lines) with hours and clock time; the
// contractions; oxytocin, drugs and fluids; the mother's pulse and blood pressure, temperature
// and urine. Every column is half an hour. Pulse (epart.pulse) decides what everything means;
// this file only draws, and animates the tracing so a new assessment draws itself in.
"use strict";

const Partograph = (() => {
  const NS = "http://www.w3.org/2000/svg";
  const L = 150;          // the label column
  const COL = 30;         // one column: half an hour
  const v = (q) => (q && typeof q === "object" && "value" in q ? q.value : q);

  function el(tag, attrs, parent, text) {
    const e = document.createElementNS(NS, tag);
    for (const k in attrs || {}) e.setAttribute(k, attrs[k]);
    if (text !== undefined) e.textContent = text;
    if (parent) parent.appendChild(e);
    return e;
  }

  function clockText(epochMin) {
    const d = new Date(epochMin * 60000);
    return String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0");
  }

  // ---- the frame of one section: a grid with a label column ------------------------------------
  function section(g, top, height, cols, label, sub) {
    el("rect", { x: 0, y: top, width: L, height, class: "labelcol" }, g);
    el("rect", { x: L, y: top, width: cols * COL, height, class: "section-bg" }, g);
    el("text", { x: 6, y: top + 13, class: "label-strong" }, g, label);
    if (sub) el("text", { x: 6, y: top + 25, class: "tick" }, g, sub);
    for (let c = 0; c <= cols; c++) {
      el("line", { x1: L + c * COL, y1: top, x2: L + c * COL, y2: top + height, class: c % 2 === 0 ? "grid-major" : "grid" }, g);
    }
    el("rect", { x: 0, y: top, width: L + cols * COL, height, class: "frame" }, g);
  }

  function rowCells(g, top, cols, label, values, bad) {
    section(g, top, 16, cols, label);
    for (const [col, text] of values) {
      if (col < 0 || col >= cols || text === "" || text === undefined) continue;
      el("text", { x: L + col * COL + COL / 2, y: top + 12, class: "cell" + (bad && bad(text) ? " cell-bad" : "") }, g, String(text));
    }
    return top + 16;
  }

  function scaleLines(g, top, cols, lo, hi, step, px, major, fmt) {
    for (let val = lo; val <= hi; val += step) {
      const y = top + (hi - val) / step * px;
      el("line", { x1: L, y1: y, x2: L + cols * COL, y2: y, class: major(val) ? "grid-major" : "grid" }, g);
      if (fmt(val) !== null && val !== lo) el("text", { x: L - 4, y: y + 3, class: "tick", "text-anchor": "end" }, g, fmt(val));
    }
  }

  function polyline(g, pts, cls) {
    if (pts.length < 2) return null;
    return el("polyline", { points: pts.map((p) => p[0].toFixed(1) + "," + p[1].toFixed(1)).join(" "), class: "trace " + cls }, g);
  }

  // ---- the whole chart -----------------------------------------------------------------------
  // data: the reply of the api function chart(); opts.clock: minutes since 1970; opts.animate:
  // "all" (draw everything in), "last" (only the newest assessment), or "" (no animation).
  function render(svg, data, opts) {
    opts = opts || {};
    while (svg.firstChild) svg.removeChild(svg.firstChild);
    const report = data.report;
    const labour = data.labour;
    const zero = v(report.chart_zero);                      // minutes after admission at hour 0
    const admitted = v(labour.admitted_at);
    const nowRel = opts.clock !== undefined ? opts.clock - admitted : null;
    const obs = data.obs.map((o) => Object.assign({}, o, { x: v(o.at) - zero })).filter((o) => o.x >= 0);
    const lastX = Math.max(0, ...obs.map((o) => o.x), nowRel !== null ? nowRel - zero : 0);
    const nextX = report.active && v(report.dilatation) < 10 ? v(report.next_exam) - zero + 150 : 0;   // room for "expected"
    const cols = Math.max(24, Math.ceil(Math.max(lastX + 90, nextX) / COL / 2) * 2);
    const W = L + cols * COL + 12;
    const X = (m) => L + (m / 30) * COL;
    const colOf = (o) => Math.floor(o.x / 30);
    const g = el("g", {}, svg);
    const defs = el("defs", {}, svg);
    const dots = el("pattern", { id: "ep-dots", width: 4, height: 4, patternUnits: "userSpaceOnUse" }, defs);
    el("circle", { cx: 2, cy: 2, r: 0.9, fill: "#333" }, dots);
    const hatch = el("pattern", { id: "ep-hatch", width: 4, height: 4, patternUnits: "userSpaceOnUse", patternTransform: "rotate(45)" }, defs);
    el("rect", { x: 0, y: 0, width: 1.4, height: 4, fill: "#333" }, hatch);

    const animated = [];            // [element, order] to animate
    const newest = obs.length ? Math.max(...obs.map((o) => v(o.at))) : -1;
    const isNew = (o) => opts.animate === "last" && v(o.at) === newest;
    let y = 8;

    // fetal heart rate
    const fTop = y, fH = 120;
    section(g, fTop, fH, cols, "Fetal heart rate", "bpm, every 30 min");
    const fy = (b) => fTop + (200 - b) / 10 * 10;
    el("rect", { x: L, y: fy(160), width: cols * COL, height: fy(110) - fy(160), class: "band-normal" }, g);
    scaleLines(g, fTop, cols, 80, 200, 10, 10, (b) => b === 110 || b === 160, (b) => (b % 20 === 0 ? String(b) : null));
    const fhr = obs.filter((o) => o.fetal);
    const fPts = fhr.map((o) => [X(o.x), fy(Math.max(80, Math.min(200, v(o.fhr))))]);
    trace(fPts, "trace-fhr", fhr);
    fhr.forEach((o, i) => {
      const bad = v(o.fhr) < 110 || v(o.fhr) > 160;
      point(el("circle", { cx: fPts[i][0], cy: fPts[i][1], r: 3, class: bad ? "pt-bad" : "pt-fhr" }), o, bad);
    });
    y = fTop + fH;

    // liquor and moulding: the chart shows the letters I, C, M, B, A
    const LETTER = { intact: "I", clear: "C", meconium: "M", blood: "B", absent: "A" };
    const exams = obs.filter((o) => o.exam);
    y = rowCells(g, y, cols, "Amniotic fluid", obs.filter((o) => LETTER[o.liquor]).map((o) => [colOf(o), LETTER[o.liquor]]), (t) => "MBA".includes(t));
    y = rowCells(g, y, cols, "Moulding", exams.map((o) => [colOf(o), o.moulding ? o.moulding + "+" : "0"]), (t) => t === "3+");
    y += 8;

    // the cervicogram
    const cTop = y, cH = 240;
    section(g, cTop, cH, cols, "Cervix (cm)  [plot X]", "Descent of head [plot O]");
    el("text", { x: 6, y: cTop + cH - 8, class: "tick" }, g, "active phase from 4 cm");
    const cy = (cm) => cTop + (10 - cm) * 24;
    scaleLines(g, cTop, cols, 0, 10, 1, 24, (c) => c === 4 || c === 10, (c) => String(c));
    // zones and the two lines: alert from 4 cm at 0 h to 10 cm at 6 h; action 4 h to the right
    const zone = (dx, cls) => el("polygon", { points: [[X(dx), cy(4)], [X(dx + 360), cy(10)], [X(cols * 30), cy(10)], [X(cols * 30), cy(4)]]
      .map((p) => p.join(",")).join(" "), class: cls }, g);
    zone(0, "zone-alert");
    zone(240, "zone-action");
    el("line", { x1: X(0), y1: cy(4), x2: X(360), y2: cy(10), class: "line-alert" }, g);
    el("line", { x1: X(240), y1: cy(4), x2: X(600), y2: cy(10), class: "line-action" }, g);
    el("text", { x: X(150), y: cy(6.9), class: "line-text", fill: "#b36b00", transform: `rotate(-38.7 ${X(150)} ${cy(6.9)})` }, g, "Alert");
    el("text", { x: X(390), y: cy(6.9), class: "line-text", fill: "#b0151f", transform: `rotate(-38.7 ${X(390)} ${cy(6.9)})` }, g, "Action");
    const ex = exams.map((o) => [X(o.x), cy(v(o.dilatation))]);
    const dy = exams.map((o) => [X(o.x), cy(o.descent)]);
    trace(dy, "trace-desc", exams);
    trace(ex, "trace-dil", exams);
    exams.forEach((o, i) => {
      const dil = v(o.dilatation);
      const lag = report.active && dil >= 4 ? o.x / 60 - (dil - 4) : -1;
      const cls = "mark-x" + (lag >= 4 ? " very-late" : lag > 0.05 ? " late" : "");
      const gx = el("g", {}, g);
      const [px, py] = ex[i];
      el("line", { x1: px - 5, y1: py - 5, x2: px + 5, y2: py + 5, class: cls }, gx);
      el("line", { x1: px - 5, y1: py + 5, x2: px + 5, y2: py - 5, class: cls }, gx);
      point(gx, o, lag >= 4);
      point(el("circle", { cx: dy[i][0], cy: dy[i][1], r: 4.5, class: "mark-o" }), o, false);
    });
    // what is expected next: at least 1 cm per hour until the next examination
    if (report.active && exams.length) {
      const last = exams[exams.length - 1];
      const dil = v(last.dilatation);
      if (dil < 10) {
        const nx = v(report.next_exam) - zero;
        const want = Math.min(10, dil + (nx - last.x) / 60);
        el("line", { x1: X(last.x), y1: cy(dil), x2: X(nx), y2: cy(want), class: "expect" }, g);
        el("circle", { cx: X(nx), cy: cy(want), r: 5, class: "expect-dot" }, g);
        el("text", { x: X(nx) + 7, y: cy(want) + 3, class: "tick", fill: "#0b6b61" }, g,
          `expected ≥ ${+want.toFixed(1)} cm at ${clockText(admitted + zero + nx)}`);
      }
    }
    y = cTop + cH;

    // hours and clock time
    section(g, y, 16, cols, "Hours");
    for (let h = 1; h <= cols / 2; h++) el("text", { x: X(h * 60) - COL, y: y + 12, class: "cell" }, g, String(h));
    y += 16;
    section(g, y, 16, cols, "Time");
    for (let h = 0; h < cols / 2; h++) el("text", { x: X(h * 60) + COL, y: y + 12, class: "cell tick" }, g, clockText(admitted + zero + h * 60));
    y += 24;

    // contractions per 10 minutes: one square per contraction, shaded by how long each lasted
    const kTop = y, kH = 60;
    section(g, kTop, kH, cols, "Contractions", "per 10 min");
    for (let r = 1; r < 5; r++) el("line", { x1: L, y1: kTop + r * 12, x2: L + cols * COL, y2: kTop + r * 12, class: "grid" }, g);
    for (let r = 1; r <= 5; r++) el("text", { x: L - 4, y: kTop + kH - (r - 1) * 12 - 3, class: "tick", "text-anchor": "end" }, g, String(r));
    for (const o of obs.filter((q) => q.contractions)) {
      const d = v(o.duration);
      const cls = d < 20 ? "ctx-dots" : d <= 40 ? "ctx-hatch" : "ctx-solid";
      const gc = el("g", {}, g);
      for (let k = 0; k < Math.min(5, o.per10); k++) {
        el("rect", { x: L + colOf(o) * COL + 1, y: kTop + kH - (k + 1) * 12 + 1, width: COL - 2, height: 10, class: cls + " ctx-cell" }, gc);
      }
      point(gc, o, o.per10 > 5);
    }
    y = kTop + kH;

    // oxytocin, drugs and fluids
    const oxy = obs.filter((o) => v(o.oxytocin) > 0 || v(o.drops) > 0);
    y = rowCells(g, y, cols, "Oxytocin IU/L", oxy.map((o) => [colOf(o), v(o.oxytocin) || ""]));
    y = rowCells(g, y, cols, "drops/min", oxy.map((o) => [colOf(o), v(o.drops) || ""]));
    section(g, y, 18, cols, "Drugs and IV fluids");
    let lastDrug = "";
    for (const o of obs) {
      if (o.drugs && o.drugs !== lastDrug) {
        const t = el("text", { x: L + colOf(o) * COL + 3, y: y + 13, class: "tick" }, g, o.drugs.length > 18 ? o.drugs.slice(0, 17) + "…" : o.drugs);
        el("title", {}, t, o.drugs);
        lastDrug = o.drugs;
      }
    }
    y += 26;

    // pulse and blood pressure
    const pTop = y, pH = 108;
    section(g, pTop, pH, cols, "Pulse • and", "blood pressure ↕");
    const py = (b) => pTop + (180 - b) / 10 * 9;
    scaleLines(g, pTop, cols, 60, 180, 10, 9, (b) => b === 100 || b === 140, (b) => (b % 20 === 0 ? String(b) : null));
    const pulses = obs.filter((o) => o.pulse_taken);
    const pPts = pulses.map((o) => [X(o.x), py(Math.max(60, Math.min(180, v(o.pulse))))]);
    trace(pPts, "trace-pulse", pulses);
    pulses.forEach((o, i) => point(el("circle", { cx: pPts[i][0], cy: pPts[i][1], r: 2.6, class: v(o.pulse) > 100 ? "pt-bad" : "pt-pulse" }), o, v(o.pulse) > 120));
    for (const o of obs.filter((q) => q.bp)) {
      const sys = v(o.systolic), dia = v(o.diastolic);
      const bad = sys >= 140 || dia >= 90 || sys < 90;
      const xx = X(o.x), ys = py(Math.min(180, sys)), yd = py(Math.max(60, dia));
      const gb = el("g", { class: bad ? "bp bp-bad" : "bp" }, g);
      el("polyline", { points: `${xx - 4},${ys - 6} ${xx},${ys} ${xx + 4},${ys - 6}` }, gb);
      el("line", { x1: xx, y1: ys, x2: xx, y2: yd }, gb);
      el("polyline", { points: `${xx - 4},${yd + 6} ${xx},${yd} ${xx + 4},${yd + 6}` }, gb);
      el("title", {}, gb, `${sys}/${dia} mmHg`);
      point(gb, o, sys >= 160 || dia >= 110);
    }
    y = pTop + pH;

    // temperature and urine
    y = rowCells(g, y, cols, "Temp °C", obs.filter((o) => o.temp_taken).map((o) => [colOf(o), v(o.temp)]), (t) => +t >= 38);
    const ur = obs.filter((o) => o.urine);
    y = rowCells(g, y, cols, "Urine: protein", ur.map((o) => [colOf(o), o.protein]), (t) => t.length >= 2 && t !== "-");
    y = rowCells(g, y, cols, "acetone", ur.map((o) => [colOf(o), o.acetone]), (t) => t.length >= 2 && t !== "-");
    y = rowCells(g, y, cols, "volume mL", ur.map((o) => [colOf(o), v(o.urine_volume)]));
    y += 6;

    // now: a red line across the whole chart, moving with the clock
    if (nowRel !== null && nowRel - zero >= 0) {
      const nx = X(nowRel - zero);
      const gn = el("g", { class: "sweep" }, g);
      el("line", { x1: nx, y1: 4, x2: nx, y2: y, class: "now-line" }, gn);
      el("polygon", { points: `${nx - 5},0 ${nx + 5},0 ${nx},7`, class: "now-head" }, gn);
      el("text", { x: nx + 6, y: 9, class: "now-text" }, gn, "now " + clockText(opts.clock));
    }

    svg.setAttribute("viewBox", `0 0 ${W} ${y}`);
    svg.style.minWidth = Math.max(680, W * 0.68) + "px";

    // ---- animation --------------------------------------------------------------------------
    for (const [node, order, kind] of animated) {
      if (kind === "line") {
        const len = node.getTotalLength ? node.getTotalLength() : 1500;
        node.style.setProperty("--len", Math.ceil(len) + 1);
        node.style.setProperty("--dur", (opts.animate === "all" ? 1.6 : 0.7) + "s");
        node.classList.add("draw");
      } else {
        node.style.animationDelay = (opts.animate === "all" ? order * 0.05 : 0.45) + "s";
        node.classList.add("pop");
      }
    }
    return { width: W, height: y, scrollTo: nowRel !== null ? X(Math.max(0, nowRel - zero)) : X(lastX) };

    // a trace: in "all" mode it draws itself; in "last" mode the old part is still and the newest segment draws
    function trace(pts, cls, items) {
      if (pts.length < 2) return;
      if (opts.animate === "last" && isNew(items[items.length - 1])) {
        polyline(g, pts.slice(0, -1), cls);
        const seg = polyline(g, pts.slice(-2), cls);
        if (seg) animated.push([seg, 0, "line"]);
      } else {
        const line = polyline(g, pts, cls);
        if (line && opts.animate === "all") animated.push([line, 0, "line"]);
      }
    }
    function point(node, o, danger) {
      if (!node.parentNode) g.appendChild(node);
      if (opts.animate === "all") animated.push([node, obs.indexOf(o), "pt"]);
      else if (isNew(o)) {
        animated.push([node, 0, "pt"]);
        const cx = node.getAttribute("cx"), cyy = node.getAttribute("cy");
        if (cx !== null) el("circle", { cx, cy: cyy, r: 7, class: "ring" + (danger ? " ring-danger" : "") }, g);
      }
    }
  }

  return { render, clockText };
})();
