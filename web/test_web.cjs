// Tests Argon in the browser in a real Chromium: Pulse loads inside a background worker, runs a
// program, checks code, keeps files after a reload, shows every button Argon has on a computer,
// and its AI and coding agent talk to the model service with a key typed into this browser
// (the service is a stand-in here: no key or network is needed).
//   node web/test_web.cjs http://127.0.0.1:8765/ [screenshot-folder]
const { chromium } = require("playwright");

const url = process.argv[2] || "http://127.0.0.1:8765/";
const shots = process.argv[3] || ".";
const fail = msg => { console.error("FAIL: " + msg); process.exitCode = 1; };

// A stand-in for api.anthropic.com: one reply per call, in order.
const CLAUDE = [];
const claudeReply = (content, stop) => JSON.stringify({ content, stop_reason: stop || "end_turn",
  usage: { input_tokens: 12, output_tokens: 6, cache_read_input_tokens: 0, cache_creation_input_tokens: 0 } });
const seenKeys = [];

(async () => {
  const browser = await chromium.launch();
  const context = await browser.newContext({ viewport: { width: 1280, height: 800 } });
  await context.route("https://api.anthropic.com/**", route => {
    if (route.request().method() === "OPTIONS") return route.fulfill({ status: 204, headers: cors });   // a CORS preflight carries no key
    const h = route.request().headers();
    seenKeys.push(h["x-api-key"] + "|" + h["anthropic-dangerous-direct-browser-access"]);
    const body = CLAUDE.shift() || claudeReply([{ type: "text", text: "(no more answers)" }]);
    route.fulfill({ status: 200, contentType: "application/json", headers: cors, body });
  });
  const cors = { "access-control-allow-origin": "*", "access-control-allow-headers": "*", "access-control-allow-methods": "POST, OPTIONS" };
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", e => errors.push(String(e)));
  page.on("console", m => { if (m.type() === "error") errors.push(m.text()); });
  const t0 = Date.now();
  await page.goto(url);
  await page.waitForFunction(() => window.PulseWeb && window.PulseWeb.loaded, null, { timeout: 180000 });
  console.log(`Pulse loaded in the browser in ${((Date.now() - t0) / 1000).toFixed(1)} s`);
  await page.locator("#tree").getByText("welcome.pulse").first().waitFor({ timeout: 30000 });
  if (!(await page.evaluate(() => document.body.classList.contains("web")))) fail("the page is not in browser mode");
  for (const sel of ["#btn-agents", "#btn-ai", "#btn-preview", "#btn-debug", "[data-bottom='terminal']", "[data-bottom='debug']",
    "[data-panel='git']", "[data-right='agent']", "[data-right='preview']"])
    if (!(await page.isVisible(sel))) fail(sel + " should be shown in the browser, as on a computer");

  // run the welcome program with the Run button
  await page.locator("#tree").getByText("welcome.pulse").first().click();
  await page.waitForTimeout(500);
  await page.click("#btn-run");
  await page.waitForFunction(() => /Paracetamol dose: 240 mg/.test(document.querySelector("#run-out").innerText),
    null, { timeout: 60000 }).catch(() => fail("Run did not print the dose: " + JSON.stringify(errors)));
  await page.screenshot({ path: `${shots}/web-run.png` });

  // the checker, tests and a file that stays after a reload
  const r = await page.evaluate(async () => {
    const api = window.PulseWeb.call;
    const check = await api("check", { path: "welcome.pulse", content: "kg x = 5 mL;\n" });
    await api("file", { path: "dose.pulse", content:
      'function dose(kg w): mg { return w * 15 mg/kg; }\ntest "16 kg" { assert dose(16 kg) == 240 mg; }\n' });
    const run = await api("run/start", { path: "dose.pulse", what: "test" });
    const out = await api("term/read", { id: run.id, since: 0 });
    const sim = await api("simulate", { path: "dose.pulse", content: "echo 2 kg + 500 g;\n" });
    const friend = await api("friend/explain", { path: "dose.pulse", content: "echo 5 seconds;\n", kind: "NameError",
      message: "'seconds' is not defined", line: 1, col: 8, hint: null });
    let blocked = "";
    try { await api("git/status", {}); } catch (e) { blocked = e.message; }
    const term = await api("term/start", {});
    await api("term/write", { id: term.id, data: "run dose.pulse\ntest dose.pulse\n" });
    const console_ = await api("term/read", { id: term.id, since: 0 });
    await api("file", { path: "api.pulse", content: "api function dose(kg w): mg { return w * 15 mg/kg; }\n" });
    await api("preview/start", { path: "api.pulse", mode: "api" });
    const pv = await api("preview/call", { function: "dose", args: { w: "16 kg" } });
    return { kinds: check.problems.map(p => p.kind), test: out.data, code: out.code, blocked, sim, friend, console: console_.data, pv };
  });
  if (!r.kinds.includes("UnitError")) fail("the checker did not find the unit error: " + JSON.stringify(r.kinds));
  if (!/1 passed, 0 failed/.test(r.test)) fail("pulse test did not pass in the browser: " + r.test);
  if (!(r.sim.ok && r.sim.output.join("\n").includes("2.5 kg")))
    fail("the simulator did not run in the browser: " + JSON.stringify(r.sim));
  if (!(r.friend.fixes || []).some(f => f.title === "Change 'seconds' to 's'"))
    fail("the coding friend did not offer the unit fix: " + JSON.stringify(r.friend));
  if (!/computer/.test(r.blocked)) fail("Git should explain it needs a computer: " + r.blocked);
  if (!/1 passed, 0 failed/.test(r.console)) fail("the Pulse console did not run pulse test: " + r.console);
  if (!(r.pv.status === 200 && r.pv.reply.result.value === 240)) fail("Preview did not call the api function: " + JSON.stringify(r.pv));
  console.log("checker, tests, the simulator, the Pulse console, the api preview and the Git message work");

  // the coding agent: set a key in the browser, start an agent, it writes a file through a tool
  await page.click("[data-right='agent']");
  await page.locator("#ag-provider").selectOption("claude");
  await page.locator("#ag-keyhint button", { hasText: "Set key" }).click();
  await page.fill("#web-key", "sk-ant-browser-test");
  await page.locator("#modal-body button", { hasText: "Save" }).click();
  await page.locator("#ag-keyhint", { hasText: "kept in this browser" }).waitFor({ timeout: 10000 })
    .catch(() => fail("the key was not taken"));
  if (await page.evaluate(() => document.body.innerText.includes("sk-ant-browser-test"))) fail("the key is shown on the page");
  CLAUDE.push(claudeReply([{ type: "text", text: "Writing it." }, { type: "tool_use", id: "tu1", name: "write_file",
    input: { path: "agent.pulse", content: "function twice(mg x): mg { return x * 2; }\n" } }], "tool_use"));
  CLAUDE.push(claudeReply([{ type: "text", text: "agent.pulse is ready for your review." }]));
  await page.fill("#ag-task", "Write agent.pulse");
  await page.click("#ag-start");
  await page.waitForFunction(() => /ready for your review/.test(document.querySelector("#agent-view").innerText), null, { timeout: 30000 })
    .then(() => console.log("the coding agent ran in the browser with a key kept in the browser"))
    .catch(async () => fail("the agent did not answer: " + (await page.locator("#agent-view").innerText()).slice(-600)));
  await page.screenshot({ path: `${shots}/web-agent.png` });
  if (!seenKeys.length || !seenKeys.every(k => k === "sk-ant-browser-test|true")) fail("the key or the browser header was not sent: " + JSON.stringify(seenKeys));

  // Ask AI: the editor's AI, through the same key
  CLAUDE.push(claudeReply([{ type: "text", text: "```pulse\nkg weight = 20 kg;\n```" }]));
  const ai = await page.evaluate(() => window.PulseWeb.call("ai/edit", { path: "welcome.pulse", text: "kg weight = 16 kg;\n",
    start: 0, end: 18, instruction: "make it 20 kg", provider: "claude", model: "" }));
  if (!/20 kg/.test(ai.text)) fail("Ask AI did not change the code: " + JSON.stringify(ai));
  else console.log("Ask AI works in the browser");

  await page.waitForTimeout(1000);          // let the files reach the browser's storage
  await page.reload();
  await page.waitForFunction(() => window.PulseWeb && window.PulseWeb.loaded, null, { timeout: 180000 });
  await page.locator("#tree").getByText("dose.pulse").first().waitFor({ timeout: 30000 })
    .then(() => console.log("files are kept after a reload"))
    .catch(() => fail("dose.pulse was not kept after a reload"));

  // a phone-sized screen
  const phone = await (await browser.newContext({ viewport: { width: 412, height: 915 }, deviceScaleFactor: 2, isMobile: true })).newPage();
  await phone.goto(url);
  await phone.waitForFunction(() => window.PulseWeb && window.PulseWeb.loaded, null, { timeout: 180000 });
  await phone.waitForTimeout(800);
  await phone.screenshot({ path: `${shots}/web-phone.png` });

  const real = errors.filter(e => !/favicon|serviceWorker|ERR_FAILED.*sw\.js/i.test(e));
  if (real.length) fail("errors in the page: " + JSON.stringify(real));
  await browser.close();
  if (!process.exitCode) console.log("Argon in the browser: all checks passed");
})().catch(e => { console.error(e); process.exit(1); });
