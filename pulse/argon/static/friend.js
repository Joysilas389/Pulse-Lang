// Argon: the coding friend. For any error it explains what happened in plain words, why Pulse
// stops it, what Pulse expects (with an example), and applies the fixes Pulse is certain of.
// It needs no AI, so it works the same in the browser; on a computer with an AI key it can
// also hand the error to the AI.
"use strict";

(() => {
  // "file.pulse:3:12: runtime error [IndexError] message" (and the hint line after it)
  const ERR_LINE = /:(\d+):(\d+): (?:runtime )?error \[(\w+)\] ([^\n]+)(?:\n(?:[^\n]*\n){0,3}?\s*= hint: ([^\n]+))?/;

  function firstError(t) {
    return ((t && t.problems) || []).find(p => p.severity !== "warning" && (!p.file || p.file === t.path));
  }

  function applyEdits(t, fix) {
    if (!editor || editor.tab !== t) activate(t.path);
    const ta = editor.ta;
    let text = ta.value;
    const lines = text.split("\n");
    const offset = (line, col) => { let o = 0; for (let i = 0; i < line - 1 && i < lines.length; i++) o += lines[i].length + 1; return o + col - 1; };
    // the edits come last-first, so earlier offsets stay right
    for (const e of fix.edits) {
      if (e.line === lines.length + 1) { text = text + (text.endsWith("\n") ? "" : "\n") + e.new; continue; }
      const a = offset(e.line, e.col), b = offset(e.line, e.end);
      text = text.slice(0, a) + e.new + text.slice(b);
    }
    const first = fix.edits[fix.edits.length - 1];
    ta.setRangeText(text, 0, ta.value.length, "preserve");
    ta.dispatchEvent(new Event("input"));
    if (first) editor.goto(first.line, first.col);
    status("Fixed: " + fix.title + " (Ctrl+Z undoes it)");
  }

  function section(title, body, cls) {
    return el("div", { class: "fr-sec " + (cls || "") }, el("div", { class: "fr-h", text: title }), body);
  }

  async function open(p, t) {
    t = t || cur();
    if (!t || t.kind !== "file") return status("Open a Pulse file first");
    if (!p) p = firstError(t);
    if (!p) return status("No errors: Pulse checked units, privacy and safety");
    showModal("Coding friend", "");
    const body = $("#modal-body"); body.innerHTML = "";
    body.append(el("p", { class: "muted", text: "Looking at line " + (p.line || "?") + "…" }));
    let h;
    try {
      h = await api("friend/explain", { path: t.path, content: t.content, kind: p.kind, message: p.message,
        line: p.line, col: p.col, hint: p.hint || null });
    } catch (e) { body.innerHTML = ""; body.append(el("p", { class: "bad", text: e.message })); return; }
    body.innerHTML = "";
    const box = el("div", { class: "friend" });
    box.append(el("div", { class: "fr-title" }, el("span", { class: "fr-icon", text: "💡" }), h.title));
    if (h.code) box.append(el("pre", { class: "fr-code" }, el("span", { class: "fr-ln", text: `line ${h.line}  ` }), h.code.trim()));
    box.append(section("What happened", el("p", { text: h.what })));
    if (h.hint && !h.fixes.length) box.append(section("Pulse's hint", el("p", { text: h.hint })));
    box.append(section("Why Pulse stops this", el("p", { text: h.why })));
    const exp = el("div", {}, el("p", { text: h.expected }));
    if (h.wrong) {
      exp.append(el("div", { class: "fr-ex" },
        el("div", {}, el("small", { text: "Instead of" }), el("pre", { class: "fr-wrong", text: h.wrong })),
        el("div", {}, el("small", { text: "write" }), el("pre", { class: "fr-right", text: h.right }))));
    }
    box.append(section("What Pulse expects", exp));
    const actions = el("div", { class: "fr-actions" });
    if (h.fixes.length) {
      box.append(section("Fix it for me", el("div", {}, ...h.fixes.map(f => {
        const b = el("button", { class: "primary fr-fix", text: "✓ " + f.title });
        b.addEventListener("click", () => { $("#modal").classList.add("hidden"); applyEdits(t, f); });
        return el("div", { class: "fr-fixrow" }, b,
          el("pre", { class: "fr-after" }, el("span", { class: "fr-wrong", text: "- " + f.before.trim() }), "\n",
            el("span", { class: "fr-right", text: "+ " + f.after.trim() })));
      }))));
    } else {
      box.append(el("p", { class: "muted", text: "This one needs a decision from you, so there is no automatic fix. The example above shows the shape Pulse expects." }));
    }
    if (p.line) {
      const go = el("button", { text: "Go to line " + p.line });
      go.addEventListener("click", () => { $("#modal").classList.add("hidden"); if (editor.tab !== t) activate(t.path); editor.goto(p.line, p.col || 1); showView("center"); });
      actions.append(go);
    }
    if (!window.PulseWeb && window.AI && AI.openAsk) {
      const ai = el("button", { text: "✦ Ask the AI to fix it" });
      ai.addEventListener("click", () => {
        $("#modal").classList.add("hidden");
        if (editor.tab !== t) activate(t.path);
        if (p.line) editor.goto(p.line, 1);
        AI.openAsk(`Fix this Pulse error on line ${p.line}: [${p.kind}] ${p.message}${p.hint ? " (hint: " + p.hint + ")" : ""}. Keep the rest of the code the same.`);
      });
      actions.append(ai);
    }
    const all = ((t.problems || []).filter(q => q.severity !== "warning")).length;
    if (all > 1) actions.append(el("span", { class: "muted", text: `${all} errors in this file; fix this one and the next appears.` }));
    box.append(actions);
    body.append(box);
    const fb = body.querySelector(".fr-fix"); if (fb) fb.focus();
  }

  // a "Explain" button on every error in the Problems list
  function extras(row, p, t) {
    if (p.severity === "warning") return;
    const b = el("button", { class: "fixbtn fr-btn", title: "Explain this error in plain words, and fix it", text: "💡 Explain" });
    b.addEventListener("click", ev => { ev.stopPropagation(); open(p, t); });
    let box = row.querySelector(".fixes");
    if (!box) { box = el("span", { class: "fixes" }); row.append(box); }
    box.prepend(b);
  }

  // after a run or test that stopped on an error: offer to explain it
  function afterRun(path, text, code) {
    if (code === 0) return;
    const m = ERR_LINE.exec(String(text).replace(/\r\n/g, "\n"));
    const t = S.tabs.find(x => x.path === path) || cur();
    const p = m ? { line: +m[1], col: +m[2], kind: m[3], message: m[4], hint: m[5] || null, severity: "error" } : firstError(t);
    if (!p) return;
    const b = el("button", { class: "primary fr-run", text: `💡 Explain this ${p.kind} and fix it` });
    b.addEventListener("click", () => open(p, t));
    $("#run-out").append(el("div", { class: "fr-runrow" }, b));
  }

  // the simulator stopped on an error
  function afterSim(r, t) {
    const s = r && (r.stopped || (r.problems || []).find(p => p.severity !== "warning"));
    if (!s || /simulator|asks a person/.test(s.message || "")) return null;
    const b = el("button", { class: "fixbtn fr-btn", text: `💡 Explain this ${s.kind}` });
    b.addEventListener("click", ev => { ev.stopPropagation(); open(Object.assign({ severity: "error" }, s), t); });
    return b;
  }

  // the "1 error(s)" note in the status bar opens the friend (handy on a phone)
  const st = $("#st-problems");
  if (st) {
    st.classList.add("fr-status");
    st.title = "Explain the first error in plain words";
    st.addEventListener("click", () => { if (firstError(cur())) open(); });
  }
  document.addEventListener("keydown", e => {
    if (e.key === "F1" && !e.ctrlKey && !e.metaKey) { e.preventDefault(); open(); }
  });

  window.FRIEND = { open, extras, afterRun, afterSim, firstError };
})();
