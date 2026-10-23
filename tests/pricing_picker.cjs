/**
 * Public pricing and the model picker.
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
    await page.locator("#ld-pricing").scrollIntoViewIfNeeded();
    await page.screenshot({ path: "/opt/cursor/artifacts/pricing.png" });

    const pricing = await page.locator("#ld-pricing").innerText();
    const faq = await page.locator("#ld-faq").innerText();
    const html = await page.content();
    check("free plus premium remain", /\bFree\b/.test(pricing) && /\bPlus\b/.test(pricing) && /\bPremium\b/.test(pricing) && pricing.includes("$4") && pricing.includes("$8") && pricing.includes("$0"));
    check("premium is the top public paid tier", /top public paid plan/i.test(pricing) && !/\$29/.test(pricing) && !/\$99/.test(pricing));
    check("pilot and commander cards are gone", (await page.locator("#plan-pilot").count()) === 0 && (await page.locator("#plan-commander").count()) === 0 && !/GLM-5\.3/.test(pricing + faq));
    check("no stripe pay button", !/Pay with card/.test(html) && (await page.locator(".btn-stripe").count()) === 0 && (await page.locator("#stripe-note").count()) === 0);
    check("cash app remains", /Cash App/i.test(pricing) && (await page.locator("#cashapp-checkout-box").count()) === 1);

    await page.evaluate(() => {
      document.getElementById("landing").classList.remove("open");
      document.getElementById("auth-screen").style.display = "none";
      document.getElementById("chat-screen").style.display = "flex";
    });
    await page.locator("#tab-1-0").click();
    check("free 1.0 does not upsell", (await page.locator("#plans-modal.open").count()) === 0);

    check("sol and astra tabs stay hidden on the public picker", await page.locator("#tab-sol").evaluate((el) => getComputedStyle(el).display === "none") && await page.locator("#tab-astra").evaluate((el) => getComputedStyle(el).display === "none"));
    check("pilot and commander upgrade buttons are gone", (await page.locator("#btn-pilot").count()) === 0 && (await page.locator("#btn-commander").count()) === 0 && (await page.locator("#plan-box-pilot").count()) === 0);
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
