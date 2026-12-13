import { chromium } from "@playwright/test";
const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 1440, height: 900 } });
const errs = []; p.on("console", (m) => m.type() === "error" && errs.push(m.text())); p.on("pageerror", (e) => errs.push(e.message));
await p.goto("http://localhost:3000/experiments/" + process.argv[2]); await p.getByRole("tab", { name: "Comparison" }).click();
await p.waitForTimeout(3000); await p.screenshot({ path: "../shot-cmp.png", fullPage: true });
console.log("canvases:", await p.locator("canvas").count()); console.log(errs.join("\n") || "no errors"); await b.close();
