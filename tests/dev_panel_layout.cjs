/**
 * Dev coding-providers panel stays inside the viewport and scrolls internally.
 *   NODE_PATH=/path/to/node_modules node tests/dev_panel_layout.cjs http://127.0.0.1:8000
 */
const { chromium } = require("playwright");

const base = process.argv[2] || "http://127.0.0.1:8000";
const failures = [];
const PROVIDERS = [
  { slug: "cursor", name: "Cursor Cloud Agents", connected: true, enabled: true, needs: "api_key",
    hint: "Cursor API key from cursor.com/settings. Launches a cloud agent that opens a pull request on a repo you own." },
  { slug: "copilot", name: "GitHub Copilot coding agent", connected: false, enabled: true, needs: "github_token",
    hint: "A GitHub token that can create issues on your repos. Copilot coding agent is assigned the issue and opens a PR. Never merges." },
  { slug: "jules", name: "Google Jules", connected: false, enabled: false, needs: "api_key",
    hint: "Disabled until the Jules API is confirmed." },
  { slug: "codex", name: "OpenAI Codex", connected: false, enabled: false, needs: "api_key",
    hint: "Disabled until the Codex cloud API is confirmed." },
  { slug: "devin", name: "Devin", connected: false, enabled: false, needs: "api_key",
    hint: "Disabled until the Devin API is confirmed." },
];
const VIEWPORTS = [
  { name: "1280x720", width: 1280, height: 720 },
  { name: "1366x768", width: 1366, height: 768 },
  { name: "1440x900", width: 1440, height: 900 },
  { name: "mobile", width: 390, height: 844 },
];

function check(name, ok, detail) {
  if (!ok) failures.push(name + (detail ? ": " + detail : ""));
  console.log((ok ? "PASS" : "FAIL") + " " + name + (detail ? " — " + detail : ""));
}

async function openPanel(page) {
  await page.evaluate(() => {
    document.getElementById("landing").classList.remove("open");
    document.getElementById("auth-screen").style.display = "none";
    document.getElementById("chat-screen").style.display = "flex";
    const user = document.getElementById("user-label");
    if (user) user.textContent = "Owner";
    window.__daedalusOwner = true;
    if (window.__daedalusSetPlan) window.__daedalusSetPlan("dev");
  });
  await page.route("**/dev/providers", (route) => route.fulfill({
    status: 200,
    contentType: "application/json",
    body: JSON.stringify({ providers: PROVIDERS }),
  }));
  await page.locator("#account-btn").click();
  await page.locator("#dev-btn").click({ force: true });
  await page.waitForSelector("#dev-modal.open");
  await page.waitForSelector("#dev-providers .provider-row");
}

(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    for (const vp of VIEWPORTS) {
      const page = await browser.newPage({ viewport: { width: vp.width, height: vp.height } });
      await page.goto(base + "/", { waitUntil: "domcontentloaded" });
      await openPanel(page);
      const metrics = await page.evaluate(() => {
        const modal = document.getElementById("dev-modal");
        const card = document.querySelector("#dev-modal .dev-sheet");
        const body = document.querySelector("#dev-modal .dev-sheet-body");
        const mr = modal.getBoundingClientRect();
        const r = card.getBoundingClientRect();
        const cs = getComputedStyle(card);
        const bs = getComputedStyle(body);
        return {
          vw: window.innerWidth,
          vh: window.innerHeight,
          modalOverflowX: modal.scrollWidth > modal.clientWidth + 1,
          cardTop: r.top,
          cardBottom: r.bottom,
          cardLeft: r.left,
          cardRight: r.right,
          cardMaxH: cs.maxHeight,
          cardOverflow: cs.overflow,
          bodyOverflowY: bs.overflowY,
          bodyOverflowX: bs.overflowX,
          bodyScrollable: body.scrollHeight > body.clientHeight + 1,
          title: (document.getElementById("dev-title") || {}).textContent || "",
          closeVisible: document.getElementById("dev-close").getBoundingClientRect().bottom <= window.innerHeight + 1,
          rows: document.querySelectorAll("#dev-providers .provider-row").length,
        };
      });
      check(vp.name + " stays inside viewport",
        metrics.cardTop >= -1 && metrics.cardBottom <= metrics.vh + 1 && metrics.cardLeft >= -1 && metrics.cardRight <= metrics.vw + 1,
        JSON.stringify(metrics));
      check(vp.name + " has no horizontal overflow",
        !metrics.modalOverflowX && metrics.bodyOverflowX === "hidden",
        JSON.stringify(metrics));
      check(vp.name + " body scrolls instead of growing",
        metrics.bodyOverflowY === "auto" && metrics.bodyScrollable && metrics.closeVisible,
        JSON.stringify(metrics));
      check(vp.name + " still renders providers and title",
        metrics.rows === 5 && metrics.title === "Coding providers");
      await page.close();
    }
  } finally {
    await browser.close();
  }
  if (failures.length) {
    console.error("FAILED:\n" + failures.join("\n"));
    process.exit(1);
  }
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
