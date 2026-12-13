// Opens every page and reports Content Security Policy violations and console errors.
// Usage: node scripts/csp-check.mjs [baseUrl] [screenshotOfSettings.png]
import { chromium } from "@playwright/test";

const base = process.argv[2] ?? "http://localhost:3000";
const shot = process.argv[3];
const pages = ["/", "/experiments", "/experiments/new", "/live", "/playground", "/agents", "/benchmarks", "/evaluations",
  "/costs", "/traces", "/failures", "/roi", "/reports", "/summary", "/optimization", "/autonomous", "/integrations", "/settings"];

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
const problems = [];
page.on("console", (m) => {
  if (m.type() === "error" || /Content Security Policy/i.test(m.text())) problems.push(`${page.url()}: ${m.text()}`);
});
page.on("pageerror", (e) => problems.push(`${page.url()}: ${e.message}`));
for (const p of pages) {
  await page.goto(base + p);
  await page.waitForLoadState("networkidle");
}
if (shot) {
  await page.goto(base + "/settings");
  await page.waitForLoadState("networkidle");
  await page.getByText("Product analytics").first().scrollIntoViewIfNeeded();
  await page.screenshot({ path: shot, fullPage: true });
}
await browser.close();
console.log(problems.length ? problems.join("\n") : `no CSP violations or console errors on ${pages.length} pages`);
process.exit(problems.length ? 1 : 0);
