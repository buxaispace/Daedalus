/**
 * Pricing view and model picker for Pilot and Commander.
 * Run against a local server:
 *   NODE_PATH=/path/to/node_modules node tests/pricing_picker.cjs http://127.0.0.1:8000
 */
const { chromium } = require("playwright");

const base = process.argv[2] || "http://127.0.0.1:8000";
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
    await page.waitForSelector("#landing.open", { timeout: 15000 });
    await page.locator("#plan-pilot").scrollIntoViewIfNeeded();
    await page.screenshot({ path: "/opt/cursor/artifacts/pricing.png" });

    const pilot = await page.locator("#plan-pilot").innerText();
    const commander = await page.locator("#plan-commander").innerText();
    const pricing = await page.locator("#ld-pricing").innerText();
    check("pilot price and model", pilot.includes("$29") && pilot.includes("openai/gpt-6.1-sol"), pilot.split("\n").slice(0, 4).join(" | "));
    check("commander price and model", commander.includes("$99") && commander.includes("openai/gpt-6-astra"), commander.split("\n").slice(0, 4).join(" | "));
    check("free plus premium remain", /\bFree\b/.test(pricing) && /\bPlus\b/.test(pricing) && /\bPremium\b/.test(pricing) && pricing.includes("$4") && pricing.includes("$8") && pricing.includes("$0"));
    check("pilot computer use copy", /desktop computer use/i.test(pilot));
    check("pilot includes premium models", /Daedalus 1\.0, 1\.1, and 1\.2/.test(pilot) && /GLM-5\.3 Flash/.test(pilot));
    check("commander includes pilot models", /Everything in Pilot/.test(commander) && /1\.0, 1\.1, 1\.2, and Sol/.test(commander) && /GLM-5\.3 Flash/.test(commander));

    await page.evaluate(() => {
      document.getElementById("landing").classList.remove("open");
      document.getElementById("auth-screen").style.display = "none";
      document.getElementById("chat-screen").style.display = "flex";
    });
    await page.locator("#tab-1-0").click();
    check("free 1.0 does not upsell", (await page.locator("#plans-modal.open").count()) === 0);

    await page.locator("#tab-sol").click();
    await page.waitForSelector("#plans-modal.open");
    const solUpsell = await page.locator("#plans-upsell-banner").innerText();
    const pilotBox = await page.locator("#plan-box-pilot").innerText();
    check("pilot tab opens plans", /\$29/.test(solUpsell) && /gpt-6\.1-sol/.test(pilotBox), solUpsell);
    await page.screenshot({ path: "/opt/cursor/artifacts/model-picker-pilot.png" });
    await page.locator("#plans-close").click();
    await page.waitForFunction(() => !document.getElementById("plans-modal").classList.contains("open"));

    await page.locator("#tab-astra").click();
    await page.waitForSelector("#plans-modal.open");
    const astraUpsell = await page.locator("#plans-upsell-banner").innerText();
    const commanderBox = await page.locator("#plan-box-commander").innerText();
    check("commander tab opens plans", /\$99/.test(astraUpsell) && /gpt-6-astra/.test(commanderBox), astraUpsell);

    await page.locator("#plans-close").click();
    await page.waitForFunction(() => !document.getElementById("plans-modal").classList.contains("open"));
    await page.locator("#tab-1-1v").click();
    await page.waitForSelector("#plans-modal.open");
    const plusUpsell = await page.locator("#plans-upsell-banner").innerText();
    check("1.1 still upsells plus", /Plus/.test(plusUpsell) && /\$4/.test(plusUpsell), plusUpsell);
    await page.locator("#plans-close").click();
    await page.waitForFunction(() => !document.getElementById("plans-modal").classList.contains("open"));
    await page.locator("#tab-1-1").click();
    await page.waitForSelector("#plans-modal.open");
    const premiumUpsell = await page.locator("#plans-upsell-banner").innerText();
    check("1.2 still upsells premium", /Premium/.test(premiumUpsell) && /\$8/.test(premiumUpsell), premiumUpsell);

    const shell = await browser.newPage({ viewport: { width: 1100, height: 760 } });
    await shell.goto("file://" + require("path").resolve(__dirname, "../desktop/ui/shell.html"));
    check("desktop shell title", (await shell.locator("h1").innerText()) === "Daedalus by AstroVectAI");
    check("stop starts disabled", await shell.locator("#stop").isDisabled());
    check("step log is present", await shell.locator("#log").isVisible());
    check("confirm dialog starts closed", (await shell.locator("#confirm.open").count()) === 0);
    const shellStatus = await shell.locator("#status").innerText();
    check("shell needs the app bridge", /Open this window from the Daedalus app/.test(shellStatus), shellStatus);
    await shell.screenshot({ path: "/opt/cursor/artifacts/desktop-shell.png" });
    await shell.close();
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
  console.log("pricing picker tests passed");
})();
