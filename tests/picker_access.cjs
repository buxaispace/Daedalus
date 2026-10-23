/**
 * Model picker access for every plan.
 * NODE_PATH=/path/to/node_modules node tests/picker_access.cjs http://127.0.0.1:8000
 */
const { chromium } = require("playwright");

const base = process.argv[2] || "http://127.0.0.1:8000";
const TABS = [
  ["#tab-1-0", "daedalus-1.0"],
  ["#tab-1-1v", "daedalus-1.1"],
  ["#tab-1-1", "daedalus-1.2"],
  ["#tab-sol", "daedalus-sol"],
  ["#tab-astra", "daedalus-astra"],
];
const ACCESS = {
  free: ["daedalus-1.0"],
  plus: ["daedalus-1.0", "daedalus-1.1"],
  premium: ["daedalus-1.0", "daedalus-1.1", "daedalus-1.2"],
  pilot: ["daedalus-1.0", "daedalus-1.1", "daedalus-1.2", "daedalus-sol"],
  commander: ["daedalus-1.0", "daedalus-1.1", "daedalus-1.2", "daedalus-sol", "daedalus-astra"],
};
const UPSELL = {
  "daedalus-1.1": /Plus/,
  "daedalus-1.2": /Premium/,
};
const PUBLIC_HIDDEN = ["daedalus-sol", "daedalus-astra"];

const failures = [];
function check(name, ok, detail) {
  if (!ok) failures.push(name + (detail ? ": " + detail : ""));
  console.log((ok ? "PASS" : "FAIL") + " " + name + (detail ? " — " + detail : ""));
}

(async () => {
  const browser = await chromium.launch({ headless: true });
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  try {
    await page.goto(base + "/", { waitUntil: "domcontentloaded" });
    await page.waitForSelector("#landing.open");
    await page.evaluate(() => {
      document.getElementById("landing").classList.remove("open");
      document.getElementById("auth-screen").style.display = "none";
      document.getElementById("chat-screen").style.display = "flex";
    });
    await page.waitForFunction(() => typeof window.__daedalusSetPlan === "function");
    for (const [plan, allowed] of Object.entries(ACCESS)) {
      await page.evaluate((name) => window.__daedalusSetPlan(name), plan);
      await page.evaluate(() => document.getElementById("plans-modal").classList.remove("open"));
      for (const [sel, slug] of TABS) {
        const state = await page.locator(sel).evaluate((el) => ({
          locked: el.classList.contains("locked"),
          hidden: getComputedStyle(el).display === "none",
        }));
        const shouldLock = allowed.indexOf(slug) === -1;
        check(plan + " " + slug + " lock", state.locked === shouldLock, "locked=" + state.locked);
        if (PUBLIC_HIDDEN.indexOf(slug) !== -1) {
          check(plan + " " + slug + " visibility", state.hidden === shouldLock, "hidden=" + state.hidden);
          if (state.hidden) continue;
        }
        await page.locator(sel).click();
        const modal = (await page.locator("#plans-modal.open").count()) > 0;
        if (shouldLock) {
          const text = modal ? await page.locator("#plans-upsell-banner").innerText() : "";
          check(plan + " " + slug + " upsell", modal && UPSELL[slug].test(text) && !/\$29/.test(text) && !/\$99/.test(text), text);
          await page.evaluate(() => document.getElementById("plans-modal").classList.remove("open"));
        } else {
          const active = await page.locator(sel).evaluate((el) => el.classList.contains("active") && !el.classList.contains("locked"));
          check(plan + " " + slug + " selects", !modal && active);
        }
      }
    }
  } catch (err) {
    failures.push(err.stack || err.message);
    console.error(err);
  } finally {
    await browser.close();
  }
  if (failures.length) {
    console.error("FAILED " + failures.length);
    process.exit(1);
  }
  console.log("picker access tests passed");
})();
