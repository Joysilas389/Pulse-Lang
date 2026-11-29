// Print one HTML file of the Pulse book to PDF with Playwright's Chromium.
//   node tools/book/print.cjs '{"html": "body.html", "pdf": "body.pdf", "footer": "Pulse Notes"}'
// With "footer", every page gets the footer text on the left and its page number on the right.
// Links inside the book become clickable, and every link target becomes a named destination,
// which tools/build_book.py reads back to put page numbers in the contents and the bookmarks.
const path = require("path");
const { chromium } = require("playwright");

(async () => {
  const opts = JSON.parse(process.argv[2]);
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage();
    await page.goto("file://" + path.resolve(opts.html), { waitUntil: "load" });
    await page.evaluate(() => document.fonts.ready);
    const pdf = { path: opts.pdf, format: "A4", printBackground: true, preferCSSPageSize: true };
    if (opts.footer) {
      pdf.displayHeaderFooter = true;
      pdf.headerTemplate = "<span></span>";
      pdf.footerTemplate =
        '<div style="width:100%;font-family:DejaVu Sans,Arial,sans-serif;font-size:7.5px;color:#6a737d;' +
        'padding:0 17mm;display:flex;justify-content:space-between;">' +
        "<span>" + opts.footer + '</span><span class="pageNumber"></span></div>';
    }
    await page.pdf(pdf);
  } finally {
    await browser.close();
  }
})().catch((e) => { console.error(e); process.exit(1); });
