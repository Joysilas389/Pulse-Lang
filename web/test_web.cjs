// Tests Argon in the browser in a real Chromium: Pulse loads inside the page, runs a program,
// checks code, keeps files after a reload, and hides what needs a computer.
//   node web/test_web.cjs http://127.0.0.1:8765/ [screenshot-folder]
const { chromium } = require("playwright");

const url = process.argv[2] || "http://127.0.0.1:8765/";
const shots = process.argv[3] || ".";
const fail = msg => { console.error("FAIL: " + msg); process.exitCode = 1; };

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
  const errors = [];
  page.on("pageerror", e => errors.push(String(e)));
  page.on("console", m => { if (m.type() === "error") errors.push(m.text()); });
  const t0 = Date.now();
  await page.goto(url);
  await page.waitForFunction(() => window.PulseWeb && window.PulseWeb.loaded, null, { timeout: 180000 });
  console.log(`Pulse loaded in the browser in ${((Date.now() - t0) / 1000).toFixed(1)} s`);
  await page.locator("#tree").getByText("welcome.pulse").first().waitFor({ timeout: 30000 });
  if (!(await page.evaluate(() => document.body.classList.contains("web")))) fail("the page is not in browser mode");
  if (await page.isVisible("#btn-agents")) fail("the Agents button should be hidden in the browser");
  if (await page.isVisible("[data-bottom='terminal']")) fail("the Terminal tab should be hidden in the browser");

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
    try { await api("term/start", {}); } catch (e) { blocked = e.message; }
    return { kinds: check.problems.map(p => p.kind), test: out.data, code: out.code, blocked, sim, friend };
  });
  if (!r.kinds.includes("UnitError")) fail("the checker did not find the unit error: " + JSON.stringify(r.kinds));
  if (!/1 passed, 0 failed/.test(r.test)) fail("pulse test did not pass in the browser: " + r.test);
  if (!(r.sim.ok && r.sim.output.join("\n").includes("2.5 kg")))
    fail("the simulator did not run in the browser: " + JSON.stringify(r.sim));
  if (!(r.friend.fixes || []).some(f => f.title === "Change 'seconds' to 's'"))
    fail("the coding friend did not offer the unit fix: " + JSON.stringify(r.friend));
  if (!/computer/.test(r.blocked)) fail("the terminal should explain it needs a computer: " + r.blocked);
  console.log("checker, tests, the simulator and the terminal message work");

  await page.waitForTimeout(1000);          // let the files reach the browser's storage
  await page.reload();
  await page.waitForFunction(() => window.PulseWeb && window.PulseWeb.loaded, null, { timeout: 180000 });
  await page.locator("#tree").getByText("dose.pulse").first().waitFor({ timeout: 30000 })
    .then(() => console.log("files are kept after a reload"))
    .catch(() => fail("dose.pulse was not kept after a reload"));

  // a phone-sized screen
  const phone = await browser.newPage({ viewport: { width: 412, height: 915 }, deviceScaleFactor: 2, isMobile: true });
  await phone.goto(url);
  await phone.waitForFunction(() => window.PulseWeb && window.PulseWeb.loaded, null, { timeout: 180000 });
  await phone.waitForTimeout(800);
  await phone.screenshot({ path: `${shots}/web-phone.png` });

  const real = errors.filter(e => !/favicon|serviceWorker|ERR_FAILED.*sw\.js/i.test(e));
  if (real.length) fail("errors in the page: " + JSON.stringify(real));
  await browser.close();
  if (!process.exitCode) console.log("Argon in the browser: all checks passed");
})().catch(e => { console.error(e); process.exit(1); });
