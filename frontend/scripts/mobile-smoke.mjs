// Optional real-engine smoke test. Run against a local or staging frontend.
// Install Playwright separately; it is not a runtime dependency of the app.
import assert from "node:assert/strict";
import { chromium, firefox, webkit } from "playwright";

const baseURL = process.env.SMOKE_BASE_URL || "http://localhost:3000";
const widths = [320, 360, 375, 390, 412, 430, 768, 1024];
const routes = ["/diag", "/login", "/forum", "/library"];
let failed = 0;

for (const [name, engine] of Object.entries({ chromium, firefox, webkit })) {
  const browser = await engine.launch();
  try {
    for (const width of widths) {
      const context = await browser.newContext({
        baseURL,
        viewport: { width, height: width >= 768 ? 1024 : 844 },
        hasTouch: true,
        ...(name === "firefox" ? {} : { isMobile: true }),
      });
      try {
        const page = await context.newPage();
        for (const route of routes) {
          try {
            const response = await page.goto(route, { waitUntil: "domcontentloaded" });
            assert.ok(response?.ok(), "HTTP " + response?.status());
            await page.locator("body").waitFor({ state: "visible" });
            if (route === "/diag") {
              const input = page.locator("#dg-keyboard-test");
              await input.scrollIntoViewIfNeeded();
              await input.focus();
              assert.equal(await input.evaluate(el => document.activeElement === el), true);
              await page.waitForFunction(() => document.querySelector(".dg-key")?.textContent?.match(/H [1-9]/));
              await input.blur();
            }
            const dimensions = await page.evaluate(() => ({
              content: document.documentElement.scrollWidth,
              viewport: document.documentElement.clientWidth,
            }));
            assert.ok(dimensions.content <= dimensions.viewport + 1, JSON.stringify(dimensions));
            console.log("PASS", name, width, route, new URL(page.url()).pathname);
          } catch (error) {
            failed++;
            console.error("FAIL", name, width, route, error.message);
          }
        }
      } finally {
        await context.close();
      }
    }
  } finally {
    await browser.close();
  }
}
if (failed) process.exitCode = 1;
