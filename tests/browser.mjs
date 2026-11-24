// Requires a running launcher at CLIPFLOW_URL (default localhost:8765).
import { chromium } from "../frontend/node_modules/playwright/index.mjs";
import assert from "node:assert/strict";
import { mkdirSync, existsSync, writeFileSync } from "node:fs";
const output = new URL(
  process.env.CLIPFLOW_SCREENSHOT_DIR || "../docs/screenshots/",
  import.meta.url,
);
mkdirSync(output, { recursive: true });
const cached =
  process.env.LOCALAPPDATA +
  "/ms-playwright/chromium-1255/chrome-win64/chrome.exe";
const browser = await chromium.launch({
  headless: true,
  ...(existsSync(cached) ? { executablePath: cached } : {}),
});
const page = await browser.newPage({
  viewport: { width: 1440, height: 1100 },
  reducedMotion: "reduce",
});
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
page.on("console", (m) => {
  if (m.type() === "error") errors.push(m.text());
});
let checks = 0;
async function check(name, fn) {
  await fn();
  checks++;
  console.log("PASS " + name);
}
const base = process.env.CLIPFLOW_URL || "http://127.0.0.1:8765";
try {
  await page.goto(base);
  await page
    .getByText("Connected to local workspace", { exact: true })
    .waitFor();
  await check("live overview has no fabricated footage", async () => {
    assert.equal(await page.locator(".metric>strong").first().innerText(), "0");
  });
  await page.screenshot({
    path: new URL("overview-desktop.png", output).pathname.replace(
      /^\/(\w:)/,
      "$1",
    ),
    fullPage: true,
  });
  const names = [
    "Streamers",
    "Discovered Clips",
    "Processing Queue",
    "Generated Videos",
    "Publishing Calendar",
    "Analytics",
    "Automation",
    "Settings",
    "System Logs",
    "Overview",
  ];
  for (const name of names)
    await check("navigation: " + name, async () => {
      await page
        .locator("nav")
        .getByRole("link", { name, exact: true })
        .click();
      await page
        .getByRole("heading", { name, exact: true, level: 1 })
        .waitFor();
    });
  await check("demo data explicitly labelled", async () => {
    await page.getByLabel("Synthetic demo view").check();
    await page.getByText(/Sample metrics and rows are illustrative/).waitFor();
    assert.equal(
      await page.locator(".metric>strong").first().innerText(),
      "128",
    );
    await page.screenshot({
      path: new URL("overview-demo.png", output).pathname.replace(
        /^\/(\w:)/,
        "$1",
      ),
      fullPage: true,
    });
    await page.getByLabel("Synthetic demo view").uncheck();
  });
  await check("start pause resume automation", async () => {
    await page
      .getByRole("button", { name: "Start automation", exact: true })
      .click();
    await page
      .getByRole("button", { name: "Pause automation", exact: true })
      .waitFor();
    await page
      .getByRole("button", { name: "Pause automation", exact: true })
      .click();
    await page
      .getByRole("button", { name: "Resume automation", exact: true })
      .waitFor();
    await page
      .getByRole("button", { name: "Resume automation", exact: true })
      .click();
    await page
      .getByRole("button", { name: "Pause automation", exact: true })
      .waitFor();
  });
  await check("actual worker completes a harmless job", async () => {
    await page
      .getByRole("button", { name: "Run demo job", exact: true })
      .click();
    await page
      .locator("tbody tr")
      .filter({ hasText: "Demo Success" })
      .first()
      .getByText("Completed", { exact: true })
      .waitFor({ timeout: 10000 });
  });
  await page
    .locator("nav")
    .getByRole("link", { name: "Processing Queue", exact: true })
    .click();
  await check("actual worker retries synthetic failure", async () => {
    await page.getByRole("button", { name: "Test retry", exact: true }).click();
    await page
      .locator("tr")
      .filter({ hasText: "Demo Fail Once" })
      .first()
      .getByText("Retry Scheduled", { exact: true })
      .waitFor({ timeout: 10000 });
    await page
      .locator("tr")
      .filter({ hasText: "Demo Fail Once" })
      .first()
      .getByText("Completed", { exact: true })
      .waitFor({ timeout: 15000 });
  });
  await page
    .locator("nav")
    .getByRole("link", { name: "Overview", exact: true })
    .click();
  await check("emergency stop confirmation and state", async () => {
    await page
      .getByRole("button", { name: "Emergency stop", exact: true })
      .click();
    await page.getByRole("dialog").waitFor();
    await page.getByRole("button", { name: "Confirm emergency stop" }).click();
    await page.getByText("Emergency Stopped", { exact: true }).waitFor();
  });
  await check("mobile navigation and no horizontal overflow", async () => {
    await page.setViewportSize({ width: 390, height: 844 });
    assert.equal(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
      true,
    );
    await page.screenshot({
      path: new URL("overview-mobile.png", output).pathname.replace(
        /^\/(\w:)/,
        "$1",
      ),
      fullPage: true,
    });
    await page.getByRole("button", { name: "Open navigation" }).click();
    await page
      .locator("nav")
      .getByRole("link", { name: "Settings", exact: true })
      .click();
    await page.getByRole("heading", { name: "Settings", level: 1 }).waitFor();
    assert.equal(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
      true,
    );
  });
  await check("no browser runtime or network console errors", async () =>
    assert.deepEqual(errors, []),
  );
  writeFileSync(
    new URL("../docs/browser-results.json", import.meta.url),
    JSON.stringify(
      { checks, passed: true, errors, viewports: ["1440x1100", "390x844"] },
      null,
      2,
    ),
  );
  console.log(`${checks} browser checks passed`);
} finally {
  await browser.close();
}
