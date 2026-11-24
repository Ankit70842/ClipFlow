import { chromium } from "../frontend/node_modules/playwright/index.mjs";
import assert from "node:assert/strict";
import { existsSync, mkdirSync, writeFileSync } from "node:fs";
const output = new URL("../docs/screenshots/step2/", import.meta.url);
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
const base = process.env.CLIPFLOW_URL || "http://127.0.0.1:8765";
let checks = 0;
const shot = async (name) =>
  page.screenshot({
    path: new URL(name, output).pathname.replace(/^\/(\w:)/, "$1"),
    fullPage: true,
  });
const check = async (name, fn) => {
  await fn();
  checks++;
  console.log("PASS " + name);
};
const nav = async (name) => {
  await page.locator("nav").getByRole("link", { name, exact: true }).click();
  await page.getByRole("heading", { name, level: 1, exact: true }).waitFor();
};
try {
  await page.request.post(base + "/api/automation/emergency_stop", {
    headers: { "X-ClipFlow-Request": "1" },
  });
  await page.goto(base);
  await nav("Discovered Clips");
  await check("autonomous discovery populates rankings", async () => {
    const start = page.getByRole("button", {
      name: "Start discovery automation",
      exact: true,
    });
    if (await start.count()) await start.click();
    await page
      .locator(".discovery-table tbody tr")
      .first()
      .waitFor({ timeout: 12000 });
    assert.ok((await page.locator(".discovery-table tbody tr").count()) > 0);
    await page
      .getByRole("button", { name: "Discover now", exact: true })
      .click();
    await page
      .getByRole("status")
      .filter({ hasText: "Request saved" })
      .waitFor();
  });
  await check(
    "score explanations expose missing metrics and rights",
    async () => {
      await page
        .getByRole("button", { name: "Explain score", exact: true })
        .first()
        .click();
      await page.getByRole("dialog").waitFor();
      await page
        .getByText(/Velocity: (lifetime average proxy|observed delta)/)
        .waitFor();
      await page.getByText(/entertainment heuristic/).waitFor();
      await shot("score-explanation.png");
      await page
        .getByRole("button", { name: "Close explanation", exact: true })
        .click();
    },
  );
  await check("clip search and category language filters", async () => {
    await page.getByLabel("Search discovery").fill("moment 0001");
    await page.waitForFunction(
      () => document.querySelectorAll(".discovery-table tbody tr").length === 1,
    );
    await page.getByLabel("Search discovery").fill("");
    await page.getByLabel("Category filter").selectOption("gaming");
    await page.getByLabel("Language filter").selectOption("en");
    await page.waitForFunction(() =>
      [...document.querySelectorAll(".discovery-table tbody tr")].every(
        (r) => r.textContent.includes("Gaming") && r.textContent.includes("en"),
      ),
    );
    assert.ok((await page.locator(".discovery-table tbody tr").count()) > 0);
    await page.getByLabel("Category filter").selectOption("");
    await page.getByLabel("Language filter").selectOption("");
  });
  await check("rights and candidate filters", async () => {
    await page.getByLabel("Rights filter").selectOption("authorized");
    await page.getByLabel("Candidate filter").selectOption("queued");
    await page.waitForFunction(
      () =>
        document.querySelectorAll(".discovery-table tbody tr").length > 0 &&
        [...document.querySelectorAll(".discovery-table tbody tr")].every(
          (r) =>
            r.textContent.includes("Authorized") &&
            r.textContent.includes("Queued"),
        ),
    );
    await shot("ranked-clips.png");
    await page.getByLabel("Rights filter").selectOption("");
    await page.getByLabel("Candidate filter").selectOption("");
  });
  await check("provider health and discovery history", async () => {
    await page.getByRole("tab", { name: "Providers & history" }).click();
    await page
      .getByRole("heading", { name: "Provider health and schedule" })
      .waitFor();
    assert.equal(await page.locator(".provider-card").count(), 6);
    assert.equal(
      await page
        .getByRole("button", { name: "Save Twitch", exact: true })
        .isDisabled(),
      true,
    );
    await shot("providers-history.png");
  });
  await check("discovery preferences persist", async () => {
    await page
      .getByRole("tab", { name: "Discovery settings", exact: true })
      .click();
    await page.getByLabel("Minimum score", { exact: true }).fill("46");
    await page.getByRole("button", { name: "Save discovery settings" }).click();
    await page.getByText("Discovery settings saved", { exact: true }).waitFor();
    await page.getByRole("tab", { name: "Rankings", exact: true }).click();
    await page
      .getByRole("tab", { name: "Discovery settings", exact: true })
      .click();
    await page.getByLabel("Minimum score", { exact: true }).waitFor();
    assert.equal(
      await page.getByLabel("Minimum score", { exact: true }).inputValue(),
      "46",
    );
  });
  await nav("Streamers");
  await check("creator discovery and permission editing", async () => {
    await page.locator(".discovery-table tbody tr").first().waitFor();
    await page.getByLabel("Rights filter").selectOption("unknown");
    await page.waitForFunction(
      () =>
        document.querySelectorAll(".discovery-table tbody tr").length > 0 &&
        [...document.querySelectorAll(".discovery-table tbody tr")].every((r) =>
          r.textContent.includes("Unknown"),
        ),
    );
    await page
      .getByRole("button", { name: "Manage permission", exact: true })
      .first()
      .click();
    await page
      .getByLabel("Rights status", { exact: true })
      .selectOption("permission_requested");
    await page
      .getByRole("button", { name: "Save permission", exact: true })
      .click();
    await page.getByRole("dialog").waitFor({ state: "hidden" });
    await page.getByLabel("Rights filter").selectOption("permission_requested");
    await page.locator(".badge.permission_requested").first().waitFor();
    await shot("creator-permissions.png");
  });
  await check("outreach remains draft-only", async () => {
    await page
      .getByRole("tab", { name: "Outreach drafts", exact: true })
      .click();
    await page
      .getByRole("heading", { name: "Creator outreach candidates" })
      .waitFor();
    await page.locator(".outreach-list article").first().waitFor();
    assert.ok(
      (await page
        .getByText(
          "Not sent · Review and contact the creator through an authorized channel yourself.",
          { exact: true },
        )
        .count()) > 0,
    );
  });
  await check("mobile filters and navigation fit viewport", async () => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.getByRole("tab", { name: "Creators", exact: true }).click();
    assert.equal(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
      true,
    );
    await shot("creators-mobile.png");
    await page.getByRole("button", { name: "Open navigation" }).click();
    await nav("Discovered Clips");
    await page.locator(".discovery-table tbody tr").first().waitFor();
    assert.equal(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
      true,
    );
    await shot("rankings-mobile.png");
  });
  await check("emergency stop prevents manual discovery", async () => {
    await page.getByRole("button", { name: "Open navigation" }).click();
    await nav("Overview");
    await page
      .getByRole("button", { name: "Emergency stop", exact: true })
      .click();
    await page.getByRole("button", { name: "Confirm emergency stop" }).click();
    await page.getByText("Emergency Stopped", { exact: true }).waitFor();
    await page.getByRole("button", { name: "Open navigation" }).click();
    await nav("Discovered Clips");
    await page.waitForFunction(
      () =>
        [...document.querySelectorAll("button")].find((b) =>
          b.textContent.includes("Discover now"),
        )?.disabled === true,
    );
  });
  await check("zero browser runtime and network errors", async () =>
    assert.deepEqual(errors, []),
  );
  writeFileSync(
    new URL("../docs/browser-step2-results.json", import.meta.url),
    JSON.stringify(
      { checks, passed: true, errors, viewports: ["1440x1100", "390x844"] },
      null,
      2,
    ),
  );
  console.log(checks + " Step 2 browser checks passed");
} finally {
  await browser.close();
}
