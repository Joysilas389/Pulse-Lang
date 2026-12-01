// Take the pictures of Argon for the Pulse book, from the real Argon.
//   node tools/book/shots.cjs '{"out": "shots", "python": "python3", "root": "/path/to/Pulse-Lang"}'
// It copies tools/book/demo/ to a new folder, starts `pulse argon` on it, and saves one JPEG per
// picture the Argon tour asks for (![caption](shot:NAME) in docs/book/argon-tour.md), and one of
// ePart, the live partograph use case, served by `pulse serve` with its own pages.
// A picture that fails is left out with a warning, so the book still builds.
const fs = require("fs");
const os = require("os");
const path = require("path");
const { spawn } = require("child_process");
const { chromium } = require("playwright");

const opts = JSON.parse(process.argv[2]);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function startArgon(project, registry) {
  return new Promise((resolve, reject) => {
    const port = String(7900 + Math.floor(Math.random() * 90));
    const env = Object.assign({}, process.env, {
      PYTHONPATH: opts.root + path.delimiter + (process.env.PYTHONPATH || ""),
      PULSE_REGISTRY: registry, PYTHONUNBUFFERED: "1",
    });
    delete env.ANTHROPIC_API_KEY;
    const child = spawn(opts.python, ["-m", "pulse", "argon", project, "--port", port, "--no-browser"],
      { env, stdio: ["ignore", "pipe", "pipe"] });
    let seen = "";
    const timer = setTimeout(() => reject(new Error("Argon did not start: " + seen)), 30000);
    const look = (d) => {
      seen += d.toString();
      const m = seen.match(/http:\/\/127\.0\.0\.1:\d+\/#token=[\w-]+/);
      if (m) { clearTimeout(timer); resolve({ child, url: m[0] }); }
    };
    child.stdout.on("data", look);
    child.stderr.on("data", look);
    child.on("exit", (code) => reject(new Error("Argon stopped (" + code + "): " + seen)));
  });
}

function copyDir(from, to) {
  fs.mkdirSync(to, { recursive: true });
  for (const f of fs.readdirSync(from)) {
    const a = path.join(from, f), b = path.join(to, f);
    if (fs.statSync(a).isDirectory()) copyDir(a, b);
    else if (!f.endsWith(".db")) fs.copyFileSync(a, b);
  }
}

function startEPart(registry) {
  return new Promise((resolve, reject) => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "epart-book-"));
    copyDir(path.join(opts.root, "examples", "usecases", "epart"), dir);
    const port = String(7990 + Math.floor(Math.random() * 9));
    const env = Object.assign({}, process.env, { PYTHONPATH: opts.root + path.delimiter + (process.env.PYTHONPATH || ""),
      PULSE_REGISTRY: registry, PYTHONUNBUFFERED: "1" });
    delete env.ANTHROPIC_API_KEY;
    const child = spawn(opts.python, ["-m", "pulse", "serve", "epart.pulse", "--staff", "staff.csv", "--port", port],
      { cwd: dir, env, stdio: ["ignore", "pipe", "pipe"] });
    let seen = "";
    const timer = setTimeout(() => reject(new Error("ePart did not start: " + seen)), 30000);
    const look = (d) => {
      seen += d.toString();
      if (/Your pages/.test(seen)) { clearTimeout(timer); resolve({ child, dir, url: "http://127.0.0.1:" + port + "/" }); }
    };
    child.stdout.on("data", look);
    child.stderr.on("data", look);
    child.on("exit", (code) => reject(new Error("ePart stopped (" + code + "): " + seen)));
  });
}

async function openArgon(browser, url, viewport) {
  // bypassCSP: Argon's page forbids eval, which older Playwrights use for waitForFunction
  const ctx = await browser.newContext(viewport.isMobile
    ? { viewport: { width: viewport.width, height: viewport.height }, deviceScaleFactor: 2, isMobile: true, hasTouch: true, bypassCSP: true }
    : { viewport, deviceScaleFactor: 2, bypassCSP: true });
  const page = await ctx.newPage();
  await page.goto(url);
  await page.locator("#tree").getByText("ward.pulse").first().waitFor({ state: "attached", timeout: 30000 });
  await page.waitForTimeout(800);
  return page;
}

async function openFile(page, name) {
  await page.evaluate((n) => openFile(n), name);
  await page.waitForTimeout(1800);           // the check and the live simulator run after a pause
}

async function main() {
  fs.mkdirSync(opts.out, { recursive: true });
  const project = fs.mkdtempSync(path.join(os.tmpdir(), "argon-book-"));
  const registry = fs.mkdtempSync(path.join(os.tmpdir(), "argon-book-reg-"));
  const demo = path.join(opts.root, "tools", "book", "demo");
  for (const f of fs.readdirSync(demo)) fs.copyFileSync(path.join(demo, f), path.join(project, f));

  const { child, url } = await startArgon(project, registry);
  const browser = await chromium.launch(process.env.PULSE_BOOK_CHROMIUM ? { executablePath: process.env.PULSE_BOOK_CHROMIUM } : {});
  let failed = 0;
  const shot = async (name, fn) => {
    try { await fn(); console.log("shots: " + name); }
    catch (e) { failed++; console.warn("shots: could not take " + name + ": " + String(e).split("\n")[0]); }
  };
  const save = (name) => path.join(opts.out, name + ".jpg");   // JPEG keeps the PDF small
  try {
    const page = await openArgon(browser, url, { width: 1280, height: 800 });

    await shot("editor", async () => {
      await openFile(page, "ward.pulse");
      await page.click("#btn-run");
      await page.waitForFunction(() => /Kojo/.test(document.querySelector("#run-out").innerText), null, { timeout: 20000 });
      await page.waitForTimeout(400);
      await page.screenshot({ path: save("editor"), type: "jpeg", quality: 82 });
    });
    await shot("run", async () => {
      await page.locator("#bottom").screenshot({ path: save("run"), type: "jpeg", quality: 82 });
    });
    await shot("simulator", async () => {
      await page.click('[data-sim="variables"]');
      await page.waitForTimeout(500);
      await page.locator("#right").screenshot({ path: save("simulator"), type: "jpeg", quality: 82 });
    });
    await shot("test", async () => {
      await page.click("#btn-test");
      await page.waitForFunction(() => /passed/.test(document.querySelector("#run-out").innerText), null, { timeout: 20000 });
      await page.waitForTimeout(300);
      await page.locator("#bottom").screenshot({ path: save("test"), type: "jpeg", quality: 82 });
    });
    await shot("outline", async () => {
      await page.evaluate(() => showPanel("structure"));
      await page.waitForTimeout(400);
      await page.locator("#left").screenshot({ path: save("outline"), type: "jpeg", quality: 82 });
    });
    await shot("safety", async () => {
      await page.click("#btn-doc");
      await page.locator("#modal").waitFor({ state: "visible", timeout: 15000 });
      await page.waitForTimeout(500);
      await page.screenshot({ path: save("safety"), type: "jpeg", quality: 82 });
      await page.click("#modal-close");
    });
    await shot("debugger", async () => {
      await page.evaluate(() => showPanel("project"));
      await page.locator('#editor-host .gl[data-l="19"]').first().click();
      await page.click("#btn-debug");
      await page.waitForFunction(() => document.querySelector("#editor-host .gl.dl"), null, { timeout: 20000 });
      await page.waitForTimeout(600);
      await page.screenshot({ path: save("debugger"), type: "jpeg", quality: 82 });
      await page.click("#dbg-stop").catch(() => {});
      await page.waitForTimeout(500);
    });
    await shot("problems", async () => {
      await openFile(page, "oops.pulse");
      await page.evaluate(() => showBottom("problems"));
      await page.locator("#problems .fr-btn").first().waitFor({ timeout: 15000 });
      await page.waitForTimeout(300);
      await page.locator("#bottom").screenshot({ path: save("problems"), type: "jpeg", quality: 82 });
    });
    await shot("friend", async () => {
      await page.locator("#problems .fr-btn").first().click();
      await page.locator("#modal .friend").waitFor({ timeout: 15000 });
      await page.waitForTimeout(500);
      await page.screenshot({ path: save("friend"), type: "jpeg", quality: 82 });
      await page.click("#modal-close");
    });
    await shot("docs", async () => {
      await page.evaluate(() => showPanel("docs"));
      await page.waitForTimeout(800);
      const first = page.locator("#docs a, #docs .doc, #docs li, #docs button").first();
      if (await first.count()) { await first.click(); await page.waitForTimeout(800); }
      await page.screenshot({ path: save("docs"), type: "jpeg", quality: 82 });
    });

    const phone = await openArgon(browser, url, { width: 412, height: 915, isMobile: true });
    await shot("phone", async () => {
      await openFile(phone, "ward.pulse");
      await phone.evaluate(() => showView("center"));
      await phone.waitForTimeout(600);
      await phone.screenshot({ path: save("phone"), type: "jpeg", quality: 82 });
    });
    // ePart, the live partograph use case: its own pages, served by `pulse serve`
    await shot("epart", async () => {
      const ep = await startEPart(registry);
      try {
        const pg = await (await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2, bypassCSP: true })).newPage();
        await pg.goto(ep.url);
        await pg.fill("#si-name", "Akua");
        await pg.fill("#si-pin", "1111");
        await pg.click("#signin-form button[type=submit]");
        await pg.waitForFunction(() => window.ePart && window.ePart.state.user, null, { timeout: 15000 });
        await pg.evaluate(() => { window.ePart.state.delay = 40; return window.ePart.replaySample("prolonged"); });
        await pg.waitForTimeout(2500);
        await pg.evaluate(() => document.querySelectorAll(".toast").forEach((t) => t.remove()));
        await pg.screenshot({ path: save("epart"), type: "jpeg", quality: 82 });
      } finally {
        ep.child.kill();
        fs.rmSync(ep.dir, { recursive: true, force: true });
      }
    });
  } finally {
    await browser.close();
    child.kill();
    fs.rmSync(project, { recursive: true, force: true });
    fs.rmSync(registry, { recursive: true, force: true });
  }
  if (failed) console.warn((process.env.GITHUB_ACTIONS ? "::warning title=Pulse book::" : "shots: ") + failed + " Argon picture(s) left out of the book");
}

main().catch((e) => { console.error(e); process.exit(1); });
